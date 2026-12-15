"""Integration checks for SQLite dispatch, with no model or network dependencies."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from PIL import Image

from game_edit import frame_annotations as labels
from game_edit import hud_digit_audit as audit
from game_edit import job_scheduler as scheduler
from game_edit import jobs, perception, tasks
from game_edit.catalog import FRAME_REQUEST, Catalog
from game_edit.job_queue import JobQueue
from game_edit.lab import LabServer
from game_edit.workflow import write_json


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings"),
                                                 "RAZERIMAGELAB_OCR_MODELS": ""}))
        (self.root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(self.root, self.root / "runs")
        image = BytesIO()
        Image.new("RGB", (64, 32), "gray").save(image, format="PNG")
        self.image = image.getvalue()
        self.queue = self.catalog.job_queue

    def case(self, catalog=None, case_id=None, **meta):
        c = (catalog or self.catalog).save(self.image, self.image, {"source_kind": "screenshot",
                                          "objects": [], **meta}, case_id=case_id)
        return c["id"], c["after_sha256"]

    def marker(self, cid, sha):
        return self.catalog.runs / labels.DIRECTORY / cid / sha / "pending.json"

    def counts(self, lane="annotations"):
        return self.queue.snapshot()[lane]["counts"]

    def wait(self, check, timeout=8):
        until = time.monotonic() + timeout
        while not check():
            if time.monotonic() >= until:
                self.fail(str(self.queue.snapshot()))
            time.sleep(.04)

    def run_worker(self, catalog=None):
        worker = labels.start_worker(catalog or self.catalog)
        self.addCleanup(worker.set)
        return worker

    def fake_models(self):
        def mock(module, name, result):
            return self.enterContext(patch.object(module, name, return_value=result))
        self.ocr = mock(labels, "_ocr", {"recipe": labels.OCR_RECIPE, "words": [], "numeric_checks": []})
        self.words = mock(labels, "_gemini_words", {"words": []})
        self.people = mock(labels, "_players", {"recipe": labels.PLAYER_RECIPE, "objects": [], "coverage": "supported"})
        self.audit = mock(audit, "_locate", ("other_or_unknown", [], False))
        mock(perception.pixel_labels, "report", {"rows": []})
        self.depth = mock(perception.models, "depth", np.arange(2048, dtype=np.float32).reshape(32, 64))
        region = np.ones((32, 64), np.uint16)
        self.panoptic = mock(perception.models, "panoptic", (region, region.copy(), {1: (1, .98)}, {1: "person"}))
        mock(perception.perception_review, "review", {"status": "reviewed", "rows": [
            {"id": 1, "status": "supported", "evidence": "visible"}]})

    def test_atomic_concurrent_submission_claim_and_stale_completion(self):
        cid, sha = self.case()
        marker = self.marker(cid, sha)
        marker.parent.mkdir(parents=True)
        write_json(marker, {"case_id": cid, "image_sha256": sha})
        def put(_):
            return self.queue.put("annotations", "base", cid, sha, marker)
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(put, range(32))), 1)
            jobs = list(filter(None, pool.map(self.queue.claim, ["annotations"] * 16)))
        self.assertEqual(len(jobs), 1)
        self.assertFalse(put(0))
        write_json(marker, {"case_id": cid, "image_sha256": sha, "retry": True})
        self.assertTrue(put(0))
        newer = self.queue.claim("annotations")
        self.assertFalse(self.queue.finish(jobs[0], "ready"))
        self.assertTrue(self.queue.finish(newer, "partial"))
        self.assertEqual(self.counts(), {"partial": 1})

    def test_isolation_persistent_pause_and_recovery_fence(self):
        root = self.root / "packs" / "sample"
        root.mkdir(parents=True)
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        packed = self.catalog.select_pack("sample")
        cid, sha = self.case()
        self.case(packed, case_id=cid)
        labels.enqueue(self.catalog, cid, sha)
        labels.enqueue(packed, cid, sha)
        perception.enqueue(packed, cid, sha)
        self.queue.pause("annotations")
        reopened = JobQueue(self.catalog.runs)
        self.assertIsNone(reopened.claim("annotations"))
        other = reopened.claim("perception")
        reopened.pause("annotations", False)
        first = self.queue.claim("annotations")
        second = reopened.claim("annotations")
        self.assertEqual({first.pack, second.pack}, {"base", "sample"})
        self.assertEqual(reopened.recover("annotations"), 2)
        self.assertFalse(self.queue.finish(second, "ready"))
        self.assertTrue(self.queue.finish(other, "ready"))

    def test_process_exit_after_claim_and_second_server_do_not_double_run(self):
        self.fake_models()
        args = self.case()
        labels.enqueue(self.catalog, *args)
        # Real child process terminates without worker cleanup or job acknowledgement.
        code = """
import os,sys
from pathlib import Path
from game_edit.job_queue import JobQueue
from game_edit.layout import _render_lock
runs = Path(sys.argv[1])
with _render_lock(runs / 'worker-locks' / 'annotations.lock'):
    assert JobQueue(runs).claim('annotations')
    os._exit(31)
"""
        result = subprocess.run([sys.executable, "-c", code, str(self.catalog.runs)], timeout=20, check=False)
        self.assertEqual(result.returncode, 31)
        self.assertEqual(self.counts(), {"running": 1})
        self.run_worker()
        self.run_worker(Catalog(self.root, self.catalog.runs))
        self.wait(lambda: self.counts() == {"ready": 1})
        self.ocr.assert_called_once()
        self.people.assert_called_once()
        with self.queue.connect() as db:
            self.assertEqual(db.execute("SELECT claims FROM jobs WHERE lane='annotations'").fetchone()[0], 2)

    def test_job_completed_before_ack_is_never_resubmitted(self):
        self.fake_models()
        args = self.case()
        labels.enqueue(self.catalog, *args)
        self.queue.claim("annotations")
        labels.process(self.catalog, *args)
        with patch.object(labels, "process") as process:
            worker = self.run_worker()
            self.wait(lambda: self.counts() == {"ready": 1})
            worker.set()
            process.assert_not_called()

    def test_missing_index_notification_and_malformed_job_do_not_starve_next_image(self):
        self.fake_models()
        bad, good = self.case(), self.case()
        with patch.object(self.queue, "put", side_effect=sqlite3.OperationalError("locked")):
            for args in (bad, good):
                labels.enqueue(self.catalog, *args)
        self.assertEqual(self.counts(), {})
        write_json(self.marker(*bad), {"case_id": good[0], "image_sha256": good[1]})
        self.run_worker()
        self.wait(lambda: self.counts() == {"failed": 1, "ready": 1})
        self.assertEqual(labels.status(self.catalog, *bad)["status"], "failed")
        self.assertEqual(labels.status(self.catalog, *good)["status"], "ready")
        self.ocr.assert_called_once()

    def test_changed_pixels_block_old_work(self):
        self.fake_models()
        args = self.case()
        labels.enqueue(self.catalog, *args)
        self.catalog.get(args[0]).asset("after").write_bytes(b"modified")
        self.run_worker()
        self.wait(lambda: self.counts() == {"superseded": 1})
        self.ocr.assert_not_called()
        self.assertFalse(self.marker(*args).exists())
        self.assertTrue(self.marker(*args).with_name("failure.json").exists())

    def test_fresh_workspace_starts_and_closes_once(self):
        fresh = Catalog(self.root, self.root / "new" / "runs")
        with LabServer(0, fresh) as lab:
            lab.start_workers()
            lab.start_workers()
            self.assertEqual(len(lab._workers), 7)  # Four image lanes, two video services, training exports.
            leaders = [w for w in lab._workers if isinstance(w, scheduler.Worker)]
            self.wait(lambda: all(w.wake is not None for w in leaders))
            self.assertTrue(fresh.job_queue.path.is_file())
        self.assertTrue(all(not w.thread.is_alive() for w in leaders))

    def test_stale_digit_job_retires_marker_without_model_call(self):
        cid, _ = self.case(source_kind="generated_scene")
        self.catalog.get(cid).asset("after").write_bytes(b"changed")
        with patch.object(audit, "run") as run:
            scheduler.dispatch(self.catalog, self.queue.claim("digits"))
            run.assert_not_called()
        self.assertFalse((self.catalog.imports / cid / audit.PENDING).exists())
        self.assertEqual(self.counts("digits"), {"superseded": 1})

    def test_selected_frame_recovers_missing_stage_without_scheduling_unselected_versions(self):
        upload = self.case(task_input_sha256="1" * 64)
        intermediate = self.case(source_kind="generated_scene")
        selected = self.case(parent_case_id=intermediate[0], parent_frame="after")
        scheduler.remember_selection(self.catalog, *selected)
        labels.enqueue(self.catalog, *selected)
        scheduler.reconcile(self.catalog, "annotations")
        scheduler.reconcile(self.catalog, "annotations")
        self.assertEqual(self.counts(), {"queued": 2})
        self.assertEqual(self.counts("perception"), {"queued": 2})
        for args in (upload, selected):
            self.assertTrue(self.marker(*args).is_file())
            self.assertFalse((self.catalog.imports / args[0] / FRAME_REQUEST).exists())
        self.assertFalse(self.marker(*intermediate).exists())

    def test_controls_and_verified_online_backup(self):
        tasks.create(self.catalog, {"request_id": "snapshot"})
        labels.enqueue(self.catalog, *self.case())
        prefix = ["--runs", str(self.root / "runs")]
        dest = self.root / "database copy"
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(jobs.main(prefix + ["pause", "annotations"]), 0)
            self.assertTrue(self.queue.snapshot()["annotations"]["paused"])
            with self.queue.connect() as connection:
                connection.execute("BEGIN")
                connection.execute("SELECT id FROM jobs").fetchall()
                self.assertEqual(jobs.main(prefix + ["backup", str(dest)]), 0)
            self.assertEqual(jobs.main(prefix + ["resume", "annotations"]), 0)
            self.assertEqual(jobs.main(prefix + ["backup", str(dest)]), 1)
            self.assertEqual(jobs.main(prefix + ["check"]), 0)
            self.assertEqual(jobs.main(prefix + ["status"]), 0)
        self.assertFalse(self.queue.snapshot()["annotations"]["paused"])
        self.assertTrue(JobQueue(dest).snapshot()["annotations"]["paused"])
        self.assertEqual(jobs.inspect(dest)["task-index.sqlite3"]["rows"]["tasks"], 1)

    def test_backup_rejects_damaged_database_and_preserves_existing_files(self):
        dest = self.root / "broken copy"
        path = self.catalog.runs / "task-index.sqlite3"
        path.write_bytes(b"corrupt")
        with redirect_stdout(StringIO()):
            self.assertEqual(jobs.main(["--runs", str(self.root / "runs"), "backup", str(dest)]), 1)
        self.assertFalse(dest.exists())
        self.assertEqual(path.read_bytes(), b"corrupt")

    def test_parent_wait_yields_queue_and_retry_only_reruns_failed_branch(self):
        self.fake_models()
        parent = self.case()
        child = self.case(parent_case_id=parent[0], parent_frame="after", parent_image_sha256=parent[1])
        labels.enqueue(self.catalog, *child)
        labels.enqueue(self.catalog, *parent)
        job = self.queue.claim("annotations")
        scheduler.dispatch(self.catalog, job)
        self.assertEqual(job.cid, child[0])
        self.ocr.assert_not_called()
        self.people.side_effect = [RuntimeError("offline"), self.people.return_value, self.people.return_value]
        scheduler.dispatch(self.catalog, self.queue.claim("annotations"))
        self.assertEqual(labels.status(self.catalog, *parent)["status"], "partial")
        labels.enqueue(self.catalog, *parent, retry=True)
        self.run_worker()
        self.wait(lambda: self.counts() == {"ready": 2})
        self.assertEqual(self.ocr.call_count, 2)
        self.assertEqual(self.people.call_count, 3)

    def test_lab_restart_drains_all_lanes_and_exports_original_image(self):
        self.fake_models()
        args = self.case(source_kind="generated_scene", generation={"hud_plan": {"fields": []}})
        labels.enqueue(self.catalog, *args)
        perception.enqueue(self.catalog, *args)
        self.queue.pause("annotations")
        with LabServer(0, Catalog(self.root, self.catalog.runs)) as lab:
            lab.start_workers()
            lab.start_workers()
            self.wait(lambda: self.counts("digits") == {"ready": 1})
            self.assertEqual(self.counts(), {"queued": 1})
            self.depth.assert_not_called()
            self.queue.pause("annotations", False)
            self.wait(lambda: self.counts() == {"ready": 1} and self.counts("perception") == {"ready": 1})
        self.audit.assert_called_once()
        self.depth.assert_called_once()
        self.panoptic.assert_called_once()
        with ZipFile(BytesIO(labels.export(self.catalog, *args))) as z:
            self.assertEqual(z.read("image.png"), self.image)
        with ZipFile(BytesIO(perception.artifact(self.catalog, *args, "perception.zip"))) as z:
            self.assertEqual(json.loads(z.read("manifest.json"))["after_sha256"], args[1])
            self.assertEqual(np.load(BytesIO(z.read("depth.npy")), allow_pickle=False).shape, (32, 64))
