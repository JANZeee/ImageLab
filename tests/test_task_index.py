import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from game_edit import tasks
from game_edit.catalog import Catalog, RevisionConflict


class TaskIndexTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runs = self.root / "runs"
        self.catalog = Catalog(self.root, self.runs)
        self.index = self.runs / "task-index.sqlite3"
        self.tid = "task-" + "a" * 32
        self.source = "local-" + "a" * 32

    @staticmethod
    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def task(self, tid=None, title=None):
        tid = tid or self.tid
        return self.write(self.runs / "tasks" / (tid + ".json"),
                          {"id": tid, "created_at": "2026-01-01T00:00:00+00:00", "title": title})

    def case(self, cid, parent=None, minute=0, folder=None):
        return self.write(self.catalog.imports / (folder or cid) / "case.json", {
            "id": cid, "parent_case_id": parent, "title": "Scene",
            "created_at": f"2026-01-01T00:{minute:02d}:00+00:00",
            "generation": {"prompt": "private-model-payload"},
        })

    def test_legacy_import_rebuild_and_warm_reads_without_json_parsing(self):
        self.task()
        self.case(self.source)
        self.case("left", self.source, 1, "local-old-import")
        self.case("right", self.source, 1, "local-right")
        self.case("final", "left", 2, "local-final")
        views = tasks.list_tasks(self.catalog)
        self.assertEqual(views[0]["case_ids"], [self.source, "left", "right", "final"])
        self.assertEqual(views[0]["title"], "Scene")
        with closing(sqlite3.connect(self.index)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT parent_case_id FROM versions WHERE id='final'").fetchone(),
                             ("left",))
        self.assertNotIn(b"private-model-payload", self.index.read_bytes())
        reopened = Catalog(self.root, self.runs)
        with (patch.object(Path, "read_bytes", side_effect=AssertionError("unexpected archive read")),
              patch("game_edit.task_index.os.scandir", side_effect=AssertionError("unexpected directory scan"))):
            self.assertEqual(tasks.list_tasks(reopened), views)
            self.assertEqual(tasks.get(reopened, self.tid), views[0])
        self.index.unlink()
        self.assertEqual(tasks.list_tasks(reopened), views)
        self.assertTrue(self.index.is_file())

    def test_external_publish_remove_restore_and_orphan_handling(self):
        path = self.task()
        self.assertEqual(tasks.get(self.catalog, self.tid)["status"], "draft")
        self.case(self.source)
        self.assertEqual(tasks.get(self.catalog, self.tid)["case_ids"], [self.source])
        child = self.case("local-child", self.source, 1)
        self.case("local-edit", "local-child", 2)
        chain = [self.source, "local-child", "local-edit"]
        self.assertEqual(tasks.get(self.catalog, self.tid)["case_ids"], chain)
        child.unlink()
        self.assertEqual(tasks.get(self.catalog, self.tid)["case_ids"], [self.source])
        self.case("local-child", self.source, 1)
        self.assertEqual(tasks.get(self.catalog, self.tid)["case_ids"], chain)
        extra = self.task("task-" + "b" * 32, "Other")
        self.assertEqual(len(tasks.list_tasks(self.catalog)), 2)
        path.unlink()
        self.assertEqual([row["id"] for row in tasks.list_tasks(self.catalog)], [extra.stem])
        with self.assertRaises(FileNotFoundError):
            tasks.get(self.catalog, self.tid)

    def test_damaged_files_never_poison_neighbors_or_return_stale_metadata(self):
        self.task()
        self.case(self.source)
        child = self.case("local-child", self.source, 1)
        bad = self.task("task-" + "b" * 32, "Bad")
        bad_video = self.task("task-" + "c" * 32, "Video")
        self.assertEqual(len(tasks.list_tasks(self.catalog)), 3)
        child.write_bytes(b"{")
        bad.write_bytes(b"[]")
        self.write(self.runs / "videos" / bad_video.stem / "video.json", {})
        with self.assertLogs("game_edit", level="WARNING"):
            views = tasks.list_tasks(self.catalog)
            with self.assertRaises(ValueError):
                tasks.get(self.catalog, bad.stem)
            with self.assertRaises(ValueError):
                tasks.get(self.catalog, bad_video.stem)
        self.assertEqual([row["case_ids"] for row in views], [[self.source]])
        self.case("local-child", self.source, 1)
        self.assertEqual(tasks.get(self.catalog, self.tid)["latest_case_id"], "local-child")

    def test_pack_isolation_and_concurrent_idempotent_create(self):
        self.write(self.root / "packs" / "other" / "pairs.json", {"version": 1, "cases": []})
        other = self.catalog.select_pack("other")
        payload = {"request_id": "parallel", "title": "Base"}
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: tasks.create(Catalog(self.root, self.runs), payload), range(18)))
        self.assertTrue(all(row == results[0] for row in results))
        with self.assertRaises(RevisionConflict):
            tasks.create(self.catalog, {**payload, "title": "Duplicate"})
        second = tasks.create(other, {**payload, "title": "Other"})
        self.assertEqual(results[0]["id"], second["id"])
        self.assertEqual(tasks.list_tasks(self.catalog), [results[0]])
        self.assertEqual(tasks.list_tasks(other), [second])
        self.assertTrue((other.runs / self.index.name).is_file())
        with closing(sqlite3.connect(self.index)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone(), (1,))
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def test_unknown_schema_or_corrupt_index_falls_back_without_overwrite(self):
        self.task()
        self.case(self.source)
        expected = tasks.list_tasks(self.catalog)
        with closing(sqlite3.connect(self.index)) as db:
            db.execute("PRAGMA user_version=123")
        with self.assertLogs("game_edit.task_index", level="WARNING"):
            self.assertEqual(tasks.list_tasks(self.catalog), expected)
        with closing(sqlite3.connect(self.index)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (123,))
        self.index.write_bytes(b"broken SQLite file")
        with self.assertLogs("game_edit.task_index", level="WARNING"):
            self.assertEqual(tasks.list_tasks(self.catalog), expected)
        self.assertEqual(self.index.read_bytes(), b"broken SQLite file")

    def test_interrupted_reconciliation_rolls_back_and_replays_archives(self):
        self.task(title="Original")
        self.case(self.source)
        tasks.list_tasks(self.catalog)
        self.task(title="Recovered name")
        self.case("local-next", self.source, 2)
        with (patch("game_edit.task_index._sync_version", side_effect=RuntimeError("simulated interruption")),
              self.assertRaises(RuntimeError)):
            tasks.list_tasks(self.catalog)
        with closing(sqlite3.connect(self.index)) as db:
            self.assertEqual(db.execute("SELECT title FROM tasks").fetchone(), ("Original",))
            self.assertEqual(db.execute("SELECT count(*) FROM versions").fetchone(), (1,))
        recovered = tasks.get(Catalog(self.root, self.runs), self.tid)
        self.assertEqual(recovered["title"], "Recovered name")
        self.assertEqual(recovered["case_ids"], [self.source, "local-next"])

    def test_video_registration_uses_live_receipt_and_never_indexes_private_operation(self):
        self.task()
        path = self.runs / "videos" / self.tid / "video.json"
        receipt = {"title": "Race", "updated_at": "2026-01-01T00:00:00+00:00", "status": "running"}
        self.write(path, receipt)
        self.write(path.parent / "operation.json", {"name": "private-operation-id"})
        row = tasks.get(self.catalog, self.tid)
        self.assertEqual(row["video"]["status"], "running")
        self.assertNotIn("private-operation-id", json.dumps(row))
        self.assertNotIn(b"private-operation-id", self.index.read_bytes())
        self.write(path, {**receipt, "status": "failed", "error": "offline"})
        self.assertEqual(tasks.list_tasks(self.catalog)[0]["video"]["error"], "offline")
