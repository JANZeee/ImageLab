"""Workstation jobs: exercise real receipts, SQL generations, HTTP and cancellation."""

import json
import os
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from game_edit import frame_annotations as labels
from game_edit import hud_digit_audit as digits
from game_edit import job_center as center
from game_edit import job_progress, job_scheduler, perception, resource_scheduler, tasks
from game_edit.catalog import Catalog, RevisionConflict
from game_edit.job_queue import JobQueue
from game_edit.lab import LabServer


class JobCenterTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings")}))
        (self.root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.c = Catalog(self.root, self.root / "runs")
        self.q = self.c.job_queue
        self.task = tasks.create(self.c, {"request_id": "demo", "title": "A & B"})
        stream = BytesIO()
        Image.new("RGB", (120, 64), "gray").save(stream, "PNG")
        self.image = stream.getvalue()
        case = self.c.save(self.image, self.image, {"source_kind": "screenshot", "objects": [],
            "instruction": "not-in-the-response"}, case_id="local-" + self.task["id"][5:])
        self.args = (self.c, case["id"], case["after_sha256"])

    def step(self, lane="annotations"):
        return next(r for r in center.overview(self.c)["jobs"] if r["lane"] == lane)

    def action(self, action, row):
        center.control(self.c, {"action": action, "id": row["id"]})

    def test_paused_cancel_is_immediate_durable_and_stale_ids_cannot_target_retry(self):
        labels.enqueue(*self.args)
        perception.enqueue(*self.args)
        self.q.pause("annotations")
        old = self.step()
        self.assertEqual((old["title"], old["version"], old["reason"]), ("A & B", 1, "paused"))
        self.action("cancel", old)
        self.assertEqual(labels.status(*self.args)["status"], "cancelled")
        job_scheduler.reconcile(self.c, "annotations")
        self.assertEqual(JobQueue(self.c.runs).snapshot()["annotations"]["counts"], {"cancelled": 1})
        self.assertEqual(self.step("perception")["state"], "queued")
        self.action("retry", self.step())
        self.assertNotEqual(self.step()["id"], old["id"])
        for action in ("retry", "cancel"):
            with self.assertRaises(RevisionConflict):
                self.action(action, old)
        self.assertIsNone(self.q.claim("annotations"))

    def test_running_cancel_waits_for_checkpoint_and_skips_next_stage(self):
        labels.enqueue(*self.args)
        started, release, second = (threading.Event() for _ in range(3))

        def work(*_):
            job_progress.checkpoint("ocr", 1, 4)
            started.set()
            if not release.wait(6):
                raise RuntimeError("timeout")
            job_progress.checkpoint("people", 2, 4)
            second.set()

        with patch.object(labels, "process", side_effect=work), ThreadPoolExecutor(1) as pool:
            future = pool.submit(job_scheduler.dispatch, self.c, self.q.claim("annotations"))
            try:
                self.assertTrue(started.wait(5))
                row = self.step()
                self.assertEqual((row["stage"], row["done"], row["total"]), ("ocr", 1, 4))
                self.action("cancel", row)
                self.assertEqual(self.step()["state"], "cancelling")
            finally:
                release.set()
            future.result()
        self.assertFalse(second.is_set())
        self.assertEqual(self.step()["state"], "cancelled")
        self.assertEqual(resource_scheduler.snapshot(self.c.runs)["active"], 0)
        self.assertEqual(self.c.get(self.args[1]).asset("after").read_bytes(), self.image)

    def test_crash_after_cancellation_never_restarts_inference(self):
        perception.enqueue(*self.args)
        self.q.claim("perception")
        self.action("cancel", self.step("perception"))
        self.q.recover("perception")
        with patch.object(perception, "process") as process:
            job_scheduler.dispatch(self.c, self.q.claim("perception"))
            process.assert_not_called()
        self.assertEqual(self.step("perception")["state"], "cancelled")
        perception.enqueue(*self.args)
        self.assertEqual(perception.status(*self.args)["status"], "cancelled")
        self.action("retry", self.step("perception"))
        self.assertEqual(self.step("perception")["state"], "queued")

    def test_failed_branch_retry_uses_cache_and_skips_other_lanes(self):
        labels.enqueue(*self.args)
        ocr = {"recipe": labels.OCR_RECIPE, "words": [], "numeric_checks": []}
        people = {"recipe": labels.PLAYER_RECIPE, "objects": [], "coverage": "supported"}
        with (patch.object(labels, "_ocr", return_value=ocr) as read,
              patch.object(labels, "_gemini_words", return_value={"words": []}),
              patch.object(labels, "_players", side_effect=[ValueError("private"), people]) as detect):
            job_scheduler.dispatch(self.c, self.q.claim("annotations"))
            row = self.step()
            self.assertEqual(row["state"], "partial")
            self.assertEqual(row["missing"], ["people"])
            self.action("retry", row)
            with patch.object(perception, "enqueue") as downstream:
                job_scheduler.dispatch(self.c, self.q.claim("annotations"))
                downstream.assert_not_called()
            self.assertEqual(self.step()["state"], "ready")
            self.assertEqual(detect.call_count, 2)
            read.assert_called_once()

    def test_digit_resume_from_cancelled_marker(self):
        self.c.save(self.image, self.image, {"source_kind": "generated_scene", "objects": []})
        self.action("cancel", self.step("digits"))
        self.action("retry", self.step("digits"))
        with patch.object(digits, "_locate", return_value=("other_or_unknown", [], False)) as locate:
            job_scheduler.dispatch(self.c, self.q.claim("digits"))
            locate.assert_called_once()
        self.assertEqual(self.step("digits")["state"], "ready")

    def test_no_cross_pack_control_or_retry_of_modified_pixels(self):
        labels.enqueue(*self.args)
        pack = self.root / "packs" / "other"
        pack.mkdir(parents=True)
        (pack / "pairs.json").write_text('{"version":1,"cases":[]}')
        other = self.c.select_pack("other")
        self.assertEqual(center.overview(other)["jobs"], [])
        with self.assertRaises(RevisionConflict):
            center.control(other, {"action": "cancel", "id": self.step()["id"]})
        self.action("cancel", self.step())
        self.c.get(self.args[1]).asset("after").write_bytes(b"changed")
        with self.assertRaises(RevisionConflict):
            self.action("retry", self.step())

    def test_resource_deferral_and_cancel_during_wait(self):
        labels.enqueue(*self.args)

        @contextmanager
        def busy(*_):
            yield "low_memory"

        with patch.object(resource_scheduler, "try_reserve", busy), patch.object(labels, "process") as process:
            job_scheduler.dispatch(self.c, self.q.claim("annotations"))
            row = self.step()
            self.assertEqual((row["state"], row["reason"]), ("queued", "low_memory"))
            self.action("cancel", row)
            process.assert_not_called()
        self.assertEqual(self.step()["state"], "cancelled")

    def test_v1_queue_migration_preserves_existing_jobs(self):
        v1 = self.root / "legacy"
        v1.mkdir()
        with closing(sqlite3.connect(v1 / "work-queue.sqlite3")) as db, db:
            db.executescript("""
                CREATE TABLE jobs (id INTEGER PRIMARY KEY, lane TEXT, pack TEXT, cid TEXT, sha TEXT,
                  marker TEXT, revision TEXT, state TEXT, token TEXT, due REAL, updated REAL, claims INTEGER,
                  waits INTEGER, reason TEXT, UNIQUE(lane,pack,cid,sha));
                CREATE TABLE paused(lane TEXT PRIMARY KEY);
                INSERT INTO paused VALUES ('annotations');
                INSERT INTO jobs VALUES(1,'annotations','base','local-old','sha','pending.json','rev','queued',
                  NULL,0,0,0,0,NULL);
                PRAGMA user_version=1;""")
        new = JobQueue(v1)
        first = new.rows("base")[0]
        self.assertEqual(len(first["run_id"]), 32)
        self.assertEqual(first["run_id"], JobQueue(v1).rows("base")[0]["run_id"])
        self.assertTrue(new.snapshot()["annotations"]["paused"])
        self.assertEqual(new.snapshot()["annotations"]["counts"], {"queued": 1})

    def test_browser_routes_scoped_and_no_private_fields(self):
        labels.enqueue(*self.args)
        with LabServer(0, self.c) as server:
            base = f"http://127.0.0.1:{server.server_port}"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urlopen(base + "/api/jobs", timeout=5) as reply:
                    raw = reply.read()
                self.assertNotIn(b"not-in-the-response", raw)
                self.assertNotIn(b'"token"', raw)
                self.assertNotIn(b'"sha"', raw)
                row = json.loads(raw)["jobs"][0]
                def post(payload, origin=base):
                    req = Request(base + "/api/jobs/control", json.dumps(payload).encode(),
                                  {"Content-Type": "application/json", "Origin": origin})
                    with urlopen(req, timeout=5) as reply:
                        return json.load(reply)
                with self.assertRaises(HTTPError) as err:
                    post({"action": "cancel", "id": row["id"]}, "https://example.com")
                self.assertEqual(err.exception.code, 403)
                err.exception.close()
                self.assertTrue(post({"action": "mode", "mode": "eco"})["ok"])
                self.assertEqual(center.overview(self.c)["resources"]["limit"], 1)
                self.assertTrue(post({"action": "cancel", "id": row["id"]})["ok"])
                self.assertEqual(self.step()["state"], "cancelled")
                with self.assertRaises(HTTPError) as err:
                    post({"action": "retry", "id": row["id"], "pack": "wrong"})
                self.assertEqual(err.exception.code, 400)
                err.exception.close()
            finally:
                server.shutdown()
                thread.join(2)
