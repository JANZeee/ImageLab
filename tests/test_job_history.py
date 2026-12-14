"""History backfill must be metadata-only and must never claim work."""

import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from game_edit import frame_annotations, hud_digit_audit, job_history, perception
from game_edit.catalog import FRAME_REQUEST, Catalog


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf8")
    return path


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        _write(self.root / "pairs.json", {"version": 1, "cases": []})
        self.catalog = Catalog(self.root, self.root / "runs")
        self.queue = self.catalog.job_queue
        self.cid, self.sha = "local-sample", "a" * 64
        self.case = {"id": self.cid, "after_sha256": self.sha}
        self.bound = {"case_id": self.cid, "image_sha256": self.sha}
        self.pair = self.catalog.imports / self.cid
        _write(self.pair / "case.json", self.case)
        self.annotations = self.catalog.runs / frame_annotations.DIRECTORY / self.cid / self.sha
        self.depth = self.catalog.runs / perception.DIRECTORY / self.cid / self.sha
        self.digits = hud_digit_audit._path(self.catalog, self.cid, self.sha)

    def archive(self, **changes):
        self.depth.mkdir(parents=True, exist_ok=True)
        with ZipFile(self.depth / "perception.zip", "w") as archive:
            archive.writestr("manifest.json", json.dumps({"case_id": self.cid, "after_sha256": self.sha,
                                                         "status": "ready", **changes}))
            archive.writestr("rgb.png", b"never load me")

    def test_first_read_imports_receipts_once_without_opening_pixels(self):
        _write(self.digits, {**self.bound, "status": "needs_review"})
        _write(self.annotations / "report.json", {**self.bound, "status": "partial"})
        self.archive()
        read = ZipFile.read
        entries = []

        def manifest_only(archive, name):
            entries.append(name)
            return read(archive, name)

        with (patch.object(Catalog, "get", side_effect=AssertionError("image lookup")),
              patch.object(ZipFile, "read", manifest_only)):
            self.assertEqual(job_history.import_once(self.catalog), 3)
            self.assertEqual(job_history.import_once(self.catalog), 0)
        self.assertEqual(entries, ["manifest.json"])
        rows = self.queue.rows("base")
        self.assertEqual({r["lane"]: r["state"] for r in rows},
                         {"annotations": "partial", "perception": "ready", "digits": "needs_review"})
        for row in rows:
            self.assertRegex(row["run_id"], "^[0-9a-f]{32}$")
            self.assertIsNone(self.queue.claim(row["lane"]))

    def test_missing_binding_corruption_and_unknown_status_are_isolated(self):
        _write(self.annotations / "report.json", {**self.bound, "status": "ready", "image_sha256": "b"*64})
        _write(self.digits, {**self.bound, "status": "running"})
        self.archive(case_id="another")
        _write(self.catalog.imports / "local-mismatch" / "case.json", self.case)
        _write(self.catalog.imports / "local-damaged" / "case.json", "placeholder").write_bytes(b"{")
        self.assertEqual(job_history.import_once(self.catalog), 0)

    def test_pending_requests_and_existing_records_always_win(self):
        _write(self.digits, {**self.bound, "status": "checked"})
        _write(self.annotations / "report.json", {**self.bound, "status": "ready"})
        _write(self.annotations / "pending.json", self.bound)
        self.archive()
        marker = _write(self.depth / "pending.json", self.bound)
        self.queue.put("perception", "base", self.cid, self.sha, marker)
        job = self.queue.claim("perception")
        self.queue.finish(job, "cancelled")
        marker.unlink()
        (self.pair / hud_digit_audit.PENDING).write_text(self.sha)
        self.assertEqual(job_history.import_once(self.catalog), 0)
        self.assertEqual([(r["run_id"], r["state"]) for r in self.queue.rows("base")], [(job.run_id, "cancelled")])

    def test_recovery_selection_suppresses_old_report_and_zip(self):
        _write(self.annotations / "report.json", {**self.bound, "status": "ready"})
        self.archive()
        (self.pair / FRAME_REQUEST).write_text(self.sha)
        self.assertEqual(job_history.import_once(self.catalog), 0)

    def test_v4_labels_and_v3_memory_audit_are_compatible(self):
        _write(self.pair / "case.json", {**self.case, "generation": {"game_memory": {"id": "test"}}})
        _write(hud_digit_audit._path(self.catalog, self.cid, self.sha, True, revision=3),
               {**self.bound, "status": "error"})
        _write(self.catalog.runs / "frame-labels-v4" / self.cid / self.sha / "report.json",
               {**self.bound, "status": "ready"})
        _write(self.depth / "perception.zip", "corrupt")
        self.assertEqual(job_history.import_once(self.catalog), 2)
        self.assertEqual({r["marker"]: r["state"] for r in self.queue.rows("base")},
                         {hud_digit_audit.MEMORY_PENDING: "failed", "pending.json": "ready"})

    def test_concurrent_open_and_pack_isolation(self):
        _write(self.annotations / "failure.json", {"job": "failed"})
        _write(self.depth / "failure.json", {"bundle": "cancelled", "cancelled": True})
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(job_history.import_once, [self.catalog] * 8)), 2)
        self.assertEqual({r["state"] for r in self.queue.rows("base")}, {"failed", "cancelled"})
        _write(self.root / "packs" / "sample" / "pairs.json", {"version": 1, "cases": [self.case]})
        pack = self.catalog.select_pack("sample")
        _write(pack.runs / frame_annotations.DIRECTORY / self.cid / self.sha / "report.json",
               {**self.bound, "status": "ready"})
        self.assertEqual(job_history.import_once(pack), 1)
        self.assertEqual([r["state"] for r in self.queue.rows("sample")], ["ready"])

    def test_interrupted_import_is_replayable(self):
        _write(self.annotations / "report.json", {**self.bound, "status": "ready"})
        self.archive()
        with self.queue.connect() as db:
            db.execute("""CREATE TRIGGER crash BEFORE INSERT ON jobs WHEN NEW.lane='perception'
                          BEGIN SELECT RAISE(ABORT, 'simulate interruption'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            job_history.import_once(self.catalog)
        self.assertEqual(self.queue.rows("base"), [])
        with self.queue.connect() as db:
            db.execute("DROP TRIGGER crash")
        self.assertEqual(job_history.import_once(self.catalog), 2)
