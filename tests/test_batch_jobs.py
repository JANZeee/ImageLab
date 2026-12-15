"""Queue admission, restart and spend guards. No model or external requests."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image

from game_edit import batch_jobs as batches, batch_meter, model_policy, render_jobs as renders
from game_edit.catalog import Catalog, RevisionConflict
from game_edit.job_queue import JobQueue
from game_edit.lab import LabServer


class BatchQueueTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings")}))
        self.models = dict(generation="fixture", edit="fixture", review="fixture")
        self.config = self.enterContext(patch.object(model_policy, "agent_models", return_value=self.models))
        self.key = self.enterContext(patch.object(model_policy, "model_key", return_value="offline-stub"))
        self.quote = dict(models=self.models, priced_at="test", assumptions={},
                          generate_nano=100_000_000, edit_nano=200_000_000)
        self.enterContext(patch.object(batch_meter, "quote", return_value=self.quote))
        Image.new("RGB", (48, 32), "blue").save(self.root / "one.png")
        row = dict(id="one", before="one.png", after="one.png", width=48, height=32, objects=[])
        (self.root / "pairs.json").write_text(json.dumps(dict(version=1, cases=[row])))
        self.c = Catalog(self.root, self.root / "runs")
        self.q = self.c.job_queue
        self.data = {"source": {"prompt": "Private racing screen", "count": 2}}

    def payload(self, **opts):
        data = {**self.data, **opts}
        return dict(data, request_id="b"*32, preview_id=batches.preview(self.c, data)["preview_id"])

    def create(self, **opts):
        self.bid = batches.create(self.c, self.payload(**opts))["id"]
        return self.detail()

    def detail(self):
        return batches.detail(self.c, self.bid)

    def action(self, action, **opts):
        return batches.control(self.c, dict(id=self.bid, action=action, **opts))

    def claim(self):
        self.assertTrue(batches.schedule(self.c))
        row = renders._claim(self.q)
        self.assertIsNotNone(row)
        return row

    def settle(self, row, *, receipt=75_000_000, integrity="passed"):
        # Simulate a terminal image and readback, with a deterministic image receipt.
        if receipt is not None:
            with batch_meter.track(self.q, row["id"]):
                batch_meter.record("event-"+row["id"], "image", receipt, 42, 1)
        renders._finish(self.q, row, "ready")
        with self.q.connect() as db:
            db.execute("UPDATE renders SET cid=?,sha='sha' WHERE id=?", (row["id"], row["id"]))
            if integrity:
                db.execute("INSERT INTO integrity_reports VALUES (?,?,?,?,?)",
                           (row["pack"], row["id"], "sha", time.time()+1, integrity))

    def test_preview_cannot_dispatch_or_leak_keys(self):
        preview = batches.preview(self.c, self.data)
        self.assertEqual(preview["estimated_usd"], .2)
        self.assertTrue(preview["can_start"])
        self.assertNotIn("offline-stub", str(preview))
        self.assertFalse((self.c.runs / "batch-plans").exists())
        self.assertFalse(batches.schedule(self.c))
        self.key.return_value = ""
        self.assertFalse(batches.preview(self.c, self.data)["can_start"])
        with self.assertRaises(ValueError):
            self.create()

    def test_preview_rejects_invalid_caps_missing_prices_and_modified_input(self):
        for bad in ({"max_draws": True}, {"max_draws": 301}, {"budget_usd": -1}, {"budget_usd": 1e-10},
                    {"budget_usd": float("nan")}, {"reference_policy": "invalid"}, {"name": "bad\0title"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                batches.preview(self.c, {**self.data, **bad})
        data = self.payload()
        self.quote["generate_nano"] = None
        with self.assertRaises(RevisionConflict):
            batches.create(self.c, data)
        with self.assertRaises(ValueError):
            self.create(budget_usd=100)
        self.assertIsNone(self.create()["estimated_usd"])

    def test_duplicate_submissions_and_pack_isolation(self):
        payload = self.payload()
        with ThreadPoolExecutor(4) as pool:
            ids = list(pool.map(lambda _: batches.create(self.c, payload)["id"], range(8)))
        self.assertEqual(len(set(ids)), 1)
        files = list((self.c.runs / "batch-plans").glob("*.json"))
        self.assertEqual(len(files), 1)
        self.assertNotIn("offline-stub", files[0].read_text(encoding="utf8"))
        self.assertNotIn("Private", str(batches.list_batches(self.c)))
        with self.assertRaises(RevisionConflict):
            batches.create(self.c, dict(payload, name="conflicting"))
        folder = self.root / "packs" / "test"
        folder.mkdir(parents=True)
        (folder / "pairs.json").write_text('{"version":1,"cases":[]}')
        other = self.c.select_pack("test")
        self.assertEqual(batches.list_batches(other), [])
        with self.assertRaises(KeyError):
            batches.control(other, {"id": ids[0], "action": "cancel"})
        with self.assertRaises(KeyError):
            batches.detail(other, ids[0])
        with self.assertRaises(RevisionConflict):
            batches.create(other, payload)

    def test_pause_and_worker_recovery(self):
        self.create()
        self.q.pause("render")
        self.assertFalse(batches.schedule(self.c))
        self.q.pause("render", False)
        self.assertTrue(batches.schedule(self.c))
        self.action("pause")
        self.q = self.c._queue = JobQueue(self.c.runs)
        self.assertIsNone(renders._claim(self.q))
        self.action("resume")
        row = renders._claim(self.q)
        self.assertTrue(row)
        self.assertFalse(batches.schedule(self.c))
        self.assertEqual(self.detail()["draws"], 1)
        self.assertIsNone(renders._claim(self.q))

    def test_upgrade_from_v3_keeps_old_queue_and_integrity_records(self):
        self.q.pause("render")
        with self.q.connect() as db:
            db.executescript("""
                DROP TABLE batch_steps;
                DROP TABLE batches;
                DROP TABLE batch_usage;
                DROP INDEX render_pixels;
                INSERT INTO renders(id,pack,lane,fingerprint,state,stage,cid,sha,updated,due)
                    VALUES('old','base','image_edit','prior','ready','publishing','one','pixels',1,1);
                INSERT INTO integrity_reports VALUES('base','one','pixels',2,'passed');
                PRAGMA user_version=3;
            """)
        self.q = self.c._queue = JobQueue(self.c.runs)
        self.create()
        with self.q.connect() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 4)
            self.assertEqual(db.execute("SELECT cid FROM renders WHERE id='old'").fetchone()[0], "one")
            self.assertEqual(db.execute("SELECT status FROM integrity_reports").fetchone()[0], "passed")
        self.assertFalse(batches.schedule(self.c))
        self.q.pause("render", False)
        self.assertNotEqual(self.claim()["id"], "old")

    def test_offline_snapshot_restores_batch_plans_receipts_and_pause(self):
        from game_edit import workspace_backup
        with tempfile.TemporaryDirectory() as external:
            snapshot = Path(external) / "snapshot"
            restore = Path(external) / "restored"
            dataset = self.root / "assets"
            dataset.mkdir()
            (dataset / "pairs.json").write_bytes((self.root / "pairs.json").read_bytes())
            (dataset / "one.png").write_bytes((self.root / "one.png").read_bytes())
            self.c = Catalog(dataset, self.c.runs)
            self.q = self.c.job_queue
            self.create()
            self.settle(self.claim())
            expected = self.action("pause")
            summary = workspace_backup.backup(self.c.runs, dataset, snapshot)
            workspace_backup.restore(snapshot, restore, expected=summary["manifest_sha256"])
            copied = Catalog(restore / "datasets", restore / "runs")
            self.assertEqual(batches.detail(copied, self.bid), expected)
            self.assertFalse(batches.schedule(copied))
            batches.control(copied, {"id": self.bid, "action": "resume"})
            self.assertTrue(batches.schedule(copied))
            self.assertEqual(self.detail()["state"], "paused")

    def test_cancel_between_claim_and_resource_check(self):
        self.create()
        row = self.claim()
        self.action("cancel")
        self.assertFalse(batches.check_dispatch(self.c, self.bid, row["id"]))
        renders._finish(self.q, row, "queued", "paused")
        self.assertEqual([s["state"] for s in self.detail()["steps"]], ["cancelled"]*2)
        self.assertFalse(batches.schedule(self.c))
        self.assertIsNone(renders._claim(self.q))

    def test_cancel_after_claim_survives_restart(self):
        self.create()
        self.claim()
        self.action("cancel")
        stop = threading.Event()
        stop.set()
        renders._drain(self.c, "render", stop)
        self.assertEqual(self.detail()["steps"][0]["state"], "cancelled")
        self.assertIsNone(renders._claim(self.q))

    def test_preflight_failure_retries_once_in_original_slot(self):
        self.create(max_draws=1, budget_usd=.10)
        row = self.claim()
        renders._finish(self.q, row, "failed", "preflight_failed")
        self.assertFalse(batches.schedule(self.c))
        status = self.detail()
        self.assertEqual(status["reason"], "max_draws")
        self.assertEqual(status["unpriced"], 0)
        self.assertTrue(status["steps"][0]["can_retry"])
        with self.assertRaises(RevisionConflict):
            renders.control(self.c, row["id"], "retry")
        self.action("retry", item=1, step=1)
        retry = renders._claim(self.q)
        self.assertEqual((retry["id"], retry["attempts"]), (row["id"], 1))
        self.settle(retry)
        self.assertEqual(self.detail()["draws"], 1)
        self.assertFalse(batches.schedule(self.c))
        self.assertEqual(self.detail()["reason"], "max_draws")

    def test_unknown_result_never_redrawn_or_charged_as_zero(self):
        self.create(source={"prompt": "race", "count": 2, "edits": ["reduce speed"]}, budget_usd=1)
        row = self.claim()
        with self.q.connect() as db:
            db.execute("UPDATE renders SET stage='drawing' WHERE id=?", (row["id"],))
        renders._finish(self.q, row, "failed", "uncertain_result")
        self.assertFalse(batches.schedule(self.c))
        status = self.detail()
        self.assertEqual((status["state"], status["reason"], status["unpriced"]), ("budget", "missing_price", 1))
        self.assertEqual(status["steps"][1]["reason"], "dependency")
        self.assertFalse(status["steps"][0]["can_retry"])
        with self.assertRaises(RevisionConflict):
            self.action("retry", item=1, step=1)
        self.action("limits", budget_usd=None)
        self.action("resume")
        self.assertNotEqual(self.claim()["id"], row["id"])

    def test_budget_waits_for_settlement_and_uses_receipt(self):
        self.create(budget_usd=.16)
        row = self.claim()
        self.assertEqual(self.detail()["reserved_usd"], .1)
        with self.assertRaises(ValueError):
            self.action("limits", budget_usd=.09)
        self.settle(row, receipt=65_000_000, integrity=None)
        self.assertFalse(batches.schedule(self.c))
        self.assertEqual(self.detail()["steps"][0]["state"], "checking")
        with self.q.connect() as db:
            db.execute("INSERT INTO integrity_reports VALUES (?,?,?,?,?)",
                       ("base", row["id"], "sha", time.time()+1, "passed"))
        self.assertFalse(batches.schedule(self.c))
        self.assertEqual(self.detail()["reason"], "budget_usd")
        self.action("limits", budget_usd=.165)
        self.assertFalse(batches.schedule(self.c))
        self.action("resume")
        self.settle(self.claim(), receipt=70_000_000, integrity="failed")
        self.assertFalse(batches.schedule(self.c))
        status = self.detail()
        self.assertEqual((status["done"], status["review"], status["state"]), (2, 1, "attention"))
        self.assertEqual((status["draws"], status["used_usd"], status["tokens"]), (2, .135, 84))

    def test_missing_receipts_stop_next_admission(self):
        self.create(budget_usd=1)
        self.settle(self.claim(), receipt=None)
        self.assertFalse(batches.schedule(self.c))
        self.assertEqual(self.detail()["reason"], "missing_price")

    def test_model_change_after_enqueue_attaches_no_new_cost(self):
        self.create()
        row = self.claim()
        self.config.return_value = dict(self.models, edit="different")
        self.assertFalse(batches.check_dispatch(self.c, self.bid, row["id"]))
        renders._finish(self.q, row, "queued", "paused")
        self.assertEqual(self.detail()["reason"], "models_changed")
        self.assertEqual(self.detail()["calls"], 0)

    def test_changed_ocr_engine_requires_restore_before_next_image(self):
        first = self.create()
        changed = dict(first["annotations"], ocr_engine="windows")
        with patch.object(batches, "_annotation_defaults", return_value=changed):
            self.assertFalse(batches.schedule(self.c))
            self.assertEqual(self.detail()["reason"], "annotations_changed")
            self.assertEqual(self.detail()["draws"], 0)
        self.action("resume")
        self.assertTrue(batches.schedule(self.c))

    def test_damaged_plan_is_viewable_but_cannot_start(self):
        self.create()
        batches._path(self.c, self.bid).write_text('{"modified":true}')
        self.assertFalse(batches.schedule(self.c))
        result = self.detail()
        self.assertEqual((result["state"], result["reason"]), ("paused", "plan_unavailable"))
        self.assertEqual(result["steps"][0]["prompt"], "")
        self.assertEqual(self.action("cancel")["state"], "cancelled")

    def test_source_pixels_are_frozen_at_preview_and_again_at_execution(self):
        opts = {"source": {"items": [{"case_id":"one", "edits":["change time"]}]}}
        payload = self.payload(**opts)
        Image.new("RGB", (48, 32), "red").save(self.root / "one.png")
        with self.assertRaises(RevisionConflict):
            batches.create(self.c, payload)
        self.create(**opts)
        Image.new("RGB", (48, 32), "green").save(self.root / "one.png")
        self.assertFalse(batches.schedule(self.c))
        self.assertEqual(self.detail()["steps"][0]["reason"], "source_unavailable")
        self.assertEqual(self.detail()["draws"], 0)

    def test_batch_routes_enforce_local_origin(self):
        with LabServer(0, self.c) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
            thread.start()
            try:
                for method, route in [("POST", "/api/batches/preview"), ("POST", "/api/batches"),
                                      ("POST", "/api/batches/control"), ("GET", "/api/batches")]:
                    with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                        conn.request(method, route, b"{}", {"Origin":"https://other.invalid",
                                                           "Content-Type":"application/json"})
                        self.assertEqual(conn.getresponse().status, 403)
            finally:
                server.shutdown()
                thread.join()
