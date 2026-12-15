"""Real ZIP files and loopback HTTP. Isolate scheduling from the test machine's resource load."""

import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from game_edit import resource_scheduler, split_registry, training_export as export, training_jobs as jobs
from game_edit.catalog import Catalog, RevisionConflict, digest
from game_edit.lab import LabServer


class TrainingJobsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings")}))
        self.enterContext(patch.object(resource_scheduler, "reserve", side_effect=lambda *a, **kw: nullcontext(True)))
        self.disk = {"disk_available_mb": 4096, "disk_reserve_mb": 1024}
        self.enterContext(patch.object(resource_scheduler, "disk_snapshot", return_value=self.disk))
        self.catalog = Catalog(self.root, self.root / "runs")
        self.cases = []
        for i, name in enumerate("ABC"):
            path = self.root / f"{name}.png"
            Image.new("RGB", (16, 16), (i * 50, 50, 100)).save(path)
            self.cases.append({"id": name, "source_kind": "screenshot", "before": path.name, "after": path.name,
                               "after_sha256": digest(path.read_bytes()), "width": 16, "height": 16,
                               "has_object_reference": True, "objects": []})
        self.save_cases()
        self.selection = {"purpose": "detection", "scope": "pack"}
        original = export.preflight(self.catalog, self.selection)
        self.limit = max(row["asset_bytes"] for row in original["rows"])
        self.enterContext(patch.object(export, "MAX_EXPORT_BYTES", self.limit))
        self.plan = export.preflight(self.catalog, self.selection)
        self.key = self.plan["preflight_id"]
        self.params = dict(self.selection, preflight_id=self.key)
        self.folder = self.catalog.runs / "training-exports" / self.key
        self.assertEqual(len(self.plan["volumes"]), 3)

    def save_cases(self):
        (self.root / "pairs.json").write_text(json.dumps({"version": 1, "cases": self.cases}))

    def process(self):
        jobs._process(self.catalog, self.folder, threading.Event())
        return jobs.status(self.catalog, self.key)

    def test_http_submit_cancel_retry_worker_download_and_history(self):
        with LabServer(0, self.catalog) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"

            def request(route, data=None, status=200, origin=base):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
                try:
                    connection.request("POST" if data is not None else "GET", "/api/training/" + route,
                                       None if data is None else json.dumps(data).encode(),
                                       {"Origin": origin, "Content-Type": "application/json"})
                    reply = connection.getresponse()
                    raw = reply.read()
                    self.assertEqual(reply.status, status, raw[:150])
                    if status == 200 and route.endswith((".zip", ".json")):
                        self.assertEqual(int(reply.getheader("Content-Length")), len(raw))
                        self.assertIn("attachment", reply.getheader("Content-Disposition"))
                        return raw
                    return json.loads(raw)
                finally:
                    connection.close()

            route = "jobs/" + self.key
            try:
                request("jobs", self.params, 403, "https://example.invalid")
                self.assertEqual(request("preflight", self.selection), self.plan)
                self.assertEqual(request("jobs", self.params, 202)["id"], self.key)
                self.assertEqual(request("jobs/control", {"id": self.key, "action": "cancel"})["state"], "cancelled")
                self.assertEqual(request("releases")["history"], [])
                request(route + "/1.zip", status=404)
                self.assertEqual(request("jobs/control", {"id": self.key, "action": "retry"})["state"], "queued")
                worker = jobs.start_worker(self.catalog)
                try:
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        state = request(route)
                        if state["state"] not in jobs.ACTIVE:
                            break
                        time.sleep(.05)
                    self.assertEqual(state["state"], "ready", state)
                finally:
                    worker.set()
                self.assertEqual(state["done"], 3)
                history = request("releases")
                self.assertEqual(history["history"], [dict(state["release"], parts=state["parts"])])
                self.assertEqual(history["jobs"][0]["id"], self.key)
                receipt = request("releases/1.json")
                self.assertEqual(digest(receipt), state["release"]["manifest_sha256"])
                members = []
                for spec in state["parts"]:
                    raw = request(route + f"/{spec['number']}.zip")
                    self.assertEqual((len(raw), digest(raw)), (spec["size"], spec["sha256"]))
                    self.assertEqual(export.verify_archive(raw)["samples"], 1)
                    with ZipFile(BytesIO(raw)) as archive:
                        item = json.loads(archive.read("manifest.json"))
                        self.assertEqual(item["volume_count"], 3)
                        members.extend(item["samples"])
                self.assertEqual(members, json.loads(receipt)["samples"])
                request(route + "/4.zip", status=404)
                part = self.folder / "1.zip"
                blob = bytearray(part.read_bytes())
                blob[20] ^= 1
                part.write_bytes(blob)
                request(route + "/1.zip", status=409)
                self.assertEqual(request(route)["state"], "failed")
                request("jobs/control", {"id": self.key, "action": "retry"})
                rebuilt = self.process()
                self.assertEqual(rebuilt["state"], "ready")
                self.assertEqual([p["reused"] for p in rebuilt["parts"]], [False, True, True])
                self.assertEqual(rebuilt["parts"][0]["sha256"], state["parts"][0]["sha256"])
                self.assertEqual(rebuilt["release"], state["release"])
                self.assertEqual(len(request("releases")["history"]), 1)
                self.assertEqual(digest(request(route + "/1.zip")), rebuilt["parts"][0]["sha256"])
            finally:
                server.shutdown()
                thread.join(2)

    def test_invalid_replay_preserves_published_release_and_download(self):
        jobs.submit(self.catalog, self.params)
        ready = self.process()
        self.assertEqual(ready["state"], "ready")
        self.assertEqual(jobs.submit(self.catalog, self.params), ready)
        with self.assertRaises(RevisionConflict):
            jobs.submit(self.catalog, {"preflight_id": self.key, "purpose": "detection", "case_ids": ["A"]})
        self.cases[0]["has_object_reference"] = False
        self.save_cases()
        with self.assertRaises(RevisionConflict):
            jobs.submit(self.catalog, self.params)
        self.assertEqual(jobs.status(self.catalog, self.key), ready)
        self.assertEqual(json.loads((self.folder / "selection.json").read_bytes()), self.params)
        self.assertEqual(split_registry.history(self.catalog), [ready["release"]])
        stream, size, _ = jobs.download(self.catalog, self.key, 1)
        with stream:
            raw = stream.read()
        self.assertEqual(size, len(raw))
        self.assertEqual(digest(raw), ready["parts"][0]["sha256"])

    def test_crash_after_first_volume_resumes_from_disk(self):
        jobs.submit(self.catalog, self.params)
        original = jobs._volume

        def crash(folder, number, *args):
            if number == 2:
                raise SystemExit("simulate worker exit")
            return original(folder, number, *args)

        with patch.object(jobs, "_volume", side_effect=crash), self.assertRaises(SystemExit):
            self.process()
        self.assertEqual(jobs.status(self.catalog, self.key)["done"], 1)
        self.assertEqual(split_registry.history(self.catalog), [])
        self.catalog = Catalog(self.root, self.root / "runs")
        self.assertEqual([p for _, p in jobs._candidates(self.catalog)], [self.folder])
        with patch.object(export, "write_volume", wraps=export.write_volume) as write:
            restored = self.process()
        self.assertEqual(restored["state"], "ready", restored)
        self.assertEqual(write.call_count, 2)
        self.assertEqual([p["reused"] for p in restored["parts"]], [True, False, False])
        self.assertEqual(len(split_registry.history(self.catalog)), 1)

    def test_running_cancel_and_corrupt_checkpoint_gets_rebuilt(self):
        jobs.submit(self.catalog, self.params)
        original = jobs._volume

        def cancel_after_one(*args):
            part = original(*args)
            jobs.control(self.catalog, {"id": self.key, "action": "cancel"})
            return part

        with patch.object(jobs, "_volume", side_effect=cancel_after_one):
            self.assertEqual(self.process()["state"], "cancelled")
        self.assertEqual(split_registry.history(self.catalog), [])
        (self.folder / "1.zip").write_bytes(b"invalid checkpoint")
        jobs.control(self.catalog, {"id": self.key, "action": "retry"})
        finished = self.process()
        self.assertEqual(finished["state"], "ready", finished)
        self.assertFalse(finished["parts"][0]["reused"])

    def test_oversized_sample_is_excluded_before_packaging(self):
        first = self.plan["rows"][0]
        params = {"purpose": "detection", "case_ids": [first["case_id"]]}
        with patch.object(export, "MAX_EXPORT_BYTES", first["asset_bytes"] - 1):
            report = export.preflight(self.catalog, params)
            self.assertEqual((report["accepted"], report["volumes"]), (0, []))
            self.assertIn("单个样本", report["rows"][0]["reasons"][0])
            with self.assertRaises(ValueError):
                export.build(self.catalog, dict(params, preflight_id=report["preflight_id"]))
        self.assertEqual(split_registry.history(self.catalog), [])

    def test_changed_inputs_before_and_during_packing_never_publish(self):
        jobs.submit(self.catalog, self.params)
        self.cases[-1]["has_object_reference"] = False
        self.save_cases()
        self.assertEqual(self.process()["state"], "stale")
        self.assertFalse(list(self.folder.glob("*.zip")))
        self.cases[-1]["has_object_reference"] = True
        self.save_cases()
        jobs.submit(self.catalog, self.params)
        original = jobs._volume

        def mutate(folder, number, *args):
            result = original(folder, number, *args)
            if number == 3:
                self.cases[0]["has_object_reference"] = False
                self.save_cases()
            return result

        with patch.object(jobs, "_volume", side_effect=mutate):
            self.assertEqual(self.process()["state"], "stale")
        self.assertEqual(split_registry.history(self.catalog), [])
        with self.assertRaises(KeyError):
            jobs.download(self.catalog, self.key, 1)
        with self.assertRaises(RevisionConflict):
            jobs.control(self.catalog, {"id": self.key, "action": "retry"})

    def test_insufficient_space_fails_and_retry_recovers(self):
        jobs.submit(self.catalog, self.params)
        self.disk["disk_available_mb"] = self.disk["disk_reserve_mb"]
        with self.assertLogs(jobs.LOG, level="WARNING"):
            self.assertEqual(self.process()["state"], "failed")
        self.assertEqual(split_registry.history(self.catalog), [])
        self.disk["disk_available_mb"] = 4096
        jobs.control(self.catalog, {"id": self.key, "action": "retry"})
        self.assertEqual(self.process()["state"], "ready")
