import hashlib
import io
import json
import os
import socket
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing, nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from game_edit import (PRODUCT_NAME, split_registry, storage_path, tasks, training_export,
                      training_jobs, workspace_backup as wb, workspace_id)
from game_edit.catalog import Catalog
from game_edit.job_queue import JobQueue
from game_edit.workspace_lock import workspace_lock


class WorkspaceBackupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runs = self.root / "runs"
        self.datasets = self.root / "datasets"
        self.snapshot = self.root / "snapshot"
        self.restored = self.root / "restored"
        self.datasets.mkdir()
        (self.datasets / "pairs.json").write_text('{"cases":[]}')
        (self.runs / "unused").mkdir(parents=True)
        self.asset = self.runs / "original.png"
        self.asset.write_bytes(b"original")
        self.args = [self.runs, self.datasets, self.snapshot]

    def test_transient_windows_lock_retries_without_overwriting_destination(self):
        stage = self.root / "verified"
        stage.mkdir()
        original = Path.rename
        busy = PermissionError("busy")
        busy.winerror = 32
        attempts = []

        def once(current, target):
            attempts.append(current)
            if len(attempts) == 1:
                raise busy
            return original(current, target)

        with patch.object(Path, "rename", once), patch.object(wb.time, "sleep"):
            wb._publish_folder(stage, self.snapshot)
        self.assertEqual(len(attempts), 2)
        self.assertTrue(self.snapshot.is_dir())
        with self.assertRaises(FileExistsError):
            wb._publish_folder(stage, self.snapshot)

    def test_offline_round_trip_with_database_pauses_and_task_versions(self):
        source = "local-" + "b" * 32
        stamp = "2026-01-01T08:00:00Z"
        task = "task-" + source[6:]
        (self.runs / "tasks").mkdir()
        (self.runs / "tasks" / (task + ".json")).write_text(json.dumps(
            {"id": task, "title": "demo", "created_at": stamp}))
        for cid, parent in ((source, None), ("local-child", source)):
            folder = self.runs / "pairs" / cid
            folder.mkdir(parents=True)
            (folder / "case.json").write_text(json.dumps(
                {"id": cid, "parent_case_id": parent, "created_at": stamp}))
        before = tasks.list_tasks(Catalog(self.datasets, self.runs))
        queue = JobQueue(self.runs)
        queue.pause("annotations", True)
        report = wb.backup(*self.args)
        self.assertEqual(report["databases"]["runs/task-index.sqlite3"]["versions"], 2)
        self.assertEqual(report["databases"]["runs/work-queue.sqlite3"]["paused"], 1)
        self.assertNotIn("runs/.workspace.lock", (self.snapshot / wb.MANIFEST).read_text())
        self.assertEqual(wb.verify(self.snapshot)["files"], report["files"])
        wb.restore(self.snapshot, self.restored, expected=report["manifest_sha256"])
        self.assertTrue((self.restored / "runs/unused").is_dir())
        reread = Catalog(self.restored / "datasets", self.restored / "runs")
        self.assertEqual(tasks.list_tasks(reread), before)
        self.assertEqual(before[0]["case_ids"], [source, "local-child"])
        self.assertTrue(JobQueue(reread.runs).snapshot()["annotations"]["paused"])
        self.assertEqual(self.asset.read_bytes(), (reread.runs / "original.png").read_bytes())

    def test_plan_is_read_only_and_low_space_blocks_backup_and_restore(self):
        with patch.object(wb.shutil, "disk_usage", return_value=SimpleNamespace(free=1)):
            self.assertFalse(wb.backup(*self.args, plan=True)["fits"])
            self.assertFalse((self.runs / wb.LOCK).exists())
            with self.assertRaisesRegex(OSError, "space"):
                wb.backup(*self.args)
            self.assertFalse(self.snapshot.exists())
        wb.backup(*self.args)
        with (patch.object(wb.shutil, "disk_usage", return_value=SimpleNamespace(free=1)),
              self.assertRaisesRegex(OSError, "space")):
            wb.restore(self.snapshot, self.restored)
        self.assertFalse(self.restored.exists())

    def test_base_and_pack_release_history_and_exported_bytes_survive_restore(self):
        source = Catalog(self.datasets, self.runs)
        pack_data = self.datasets / "packs/demo"
        pack_data.mkdir(parents=True)
        rows = []
        for cid, color in zip("abc", ["red", "blue", "green"], strict=True):
            filename = cid + ".png"
            for base in (self.datasets, pack_data):
                Image.new("RGB", (16, 16), color).save(base / filename)
            rows.append({"id": cid, "source_kind": "screenshot", "after": filename, "before": filename,
                         "after_sha256": hashlib.sha256((pack_data / filename).read_bytes()).hexdigest(),
                         "width": 16, "height": 16, "has_object_reference": True,
                         "objects": [{"category": "player", "id": "p1", "bbox_xyxy": [2, 3, 6, 7]}]})
        for base in (self.datasets, pack_data):
            (base / "pairs.json").write_text(json.dumps({"version": 1, "cases": rows}))
        captured = []
        for catalog in (source, source.select_pack("demo")):
            query = {"scope": "pack", "purpose": "detection"}
            key = training_export.preflight(catalog, query)["preflight_id"]
            training_jobs.submit(catalog, {**query, "preflight_id": key})
            folder = catalog.runs / "training-exports" / key
            with (patch.object(training_jobs.resource_scheduler, "reserve", return_value=nullcontext(True)),
                  patch.object(training_jobs.resource_scheduler, "disk_snapshot",
                               return_value={"disk_available_mb": 512, "disk_reserve_mb": 1})):
                training_jobs._process(catalog, folder, threading.Event())
            self.assertEqual(training_jobs.status(catalog, key)["state"], "ready")
            captured.append((key, split_registry.history(catalog), (folder / "1.zip").read_bytes()))
        result = wb.backup(*self.args)
        for prefix in ("runs", "runs/packs/demo"):
            registry = result["databases"][prefix + "/" + split_registry.DATABASE]
            self.assertEqual(registry["releases"], 1)
            self.assertGreaterEqual(registry["assignments"], 3)
        wb.restore(self.snapshot, self.restored)
        new = Catalog(self.restored / "datasets", self.restored / "runs")
        for catalog, (key, history, payload) in zip((new, new.select_pack("demo")), captured, strict=True):
            self.assertEqual(split_registry.history(catalog), history)
            stream, size, _ = training_jobs.download(catalog, key, 1)
            with stream:
                self.assertEqual(size, len(payload))
                self.assertEqual(stream.read(), payload)
            training_export.verify_archive(payload)
            with ZipFile(io.BytesIO(payload)) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(json.loads(archive.read("manifest.json"))["samples"],
                                 split_registry.manifest(catalog, 1)["samples"])
        with closing(sqlite3.connect(self.runs / split_registry.DATABASE)) as db, db:
            db.execute("UPDATE releases SET manifest=x'1234'")
        with self.assertRaisesRegex(ValueError, "摘要"):
            wb.backup(self.runs, self.datasets, self.root / "invalid-registry")

    def test_active_server_denied_with_shared_lock_or_old_version_marker(self):
        with workspace_lock(self.runs, exclusive=False), self.assertRaises(OSError):
            wb.backup(*self.args)
        self.assertFalse(self.snapshot.exists())
        (self.runs / ".workbench-port").write_text("8795")
        with patch.object(wb.http.client, "HTTPConnection") as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(
                {"app": PRODUCT_NAME, "workspace_id": workspace_id(self.runs)}).encode()
            with self.assertRaisesRegex(OSError, "running workbench"):
                wb.backup(*self.args)
            conn.return_value.request.assert_called_once_with("GET", "/api/health")
            self.assertFalse(self.snapshot.exists())
            conn.return_value.request.side_effect = ConnectionRefusedError
            wb.backup(*self.args)
        self.assertTrue(self.snapshot.is_dir())

    def test_closed_workbench_port_allows_backup_but_unknown_service_fails_closed(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            (self.runs / ".workbench-port").write_text(str(server.getsockname()[1]))
        with patch.object(wb.http.client, "HTTPConnection") as conn:
            conn.return_value.request.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                wb.backup(*self.args)
            self.assertFalse(self.snapshot.exists())
        wb.backup(*self.args)
        self.assertTrue(self.snapshot.is_dir())

    def test_offline_wal_readback_preserves_uncheckpointed_rows_and_original_bytes(self):
        queue = JobQueue(self.runs)
        with queue.connect() as db:
            db.execute("PRAGMA wal_autocheckpoint=0")
            db.execute("INSERT INTO paused VALUES('render')")
            wal = self.runs / "work-queue.sqlite3-wal"
            self.assertGreater(wal.stat().st_size, 0)
            existing = wal.read_bytes()
            result = wb.backup(*self.args)
            self.assertEqual(result["databases"]["runs/work-queue.sqlite3"]["paused"], 1)
            self.assertEqual(wal.read_bytes(), existing)
        wb.restore(self.snapshot, self.restored)
        self.assertTrue(JobQueue(self.restored / "runs").snapshot()["render"]["paused"])
        self.assertEqual((self.snapshot / "runs" / wal.name).read_bytes(), existing)

    def test_reject_invalid_sqlite_even_if_source_digest_matches(self):
        database = self.runs / "task-index.sqlite3"
        database.write_bytes(b"wrong contents" * 120)
        with self.assertRaises((ValueError, sqlite3.Error)):
            wb.backup(*self.args)
        self.assertFalse(self.snapshot.exists())
        database.unlink()
        with closing(sqlite3.connect(database)) as db:
            db.execute("CREATE TABLE not_an_index (x)")
        with self.assertRaisesRegex(ValueError, "schema"):
            wb.backup(*self.args)
        self.assertFalse(self.snapshot.exists())
        self.assertEqual(list(self.root.glob(".imagelab-*")), [])

    def test_mid_copy_mutation_does_not_publish_a_torn_backup(self):
        copy = wb._copy

        def change(*args):
            result = copy(*args)
            self.asset.write_bytes(b"later revision")
            return result

        with patch.object(wb, "_copy", side_effect=change), self.assertRaisesRegex(ValueError, "changed"):
            wb.backup(*self.args)
        self.assertFalse(self.snapshot.exists())
        self.assertFalse(list(self.root.glob(".imagelab-*")))

    def test_reject_ambiguous_destination_and_never_overwrite(self):
        for path in (self.runs, self.datasets, self.runs / "nested", self.datasets / "nested"):
            with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                wb.backup(self.runs, self.datasets, path)
        wb.backup(*self.args)
        with self.assertRaises(FileExistsError):
            wb.backup(*self.args)
        with self.assertRaises(FileExistsError):
            wb.restore(self.snapshot, self.runs)
        with self.assertRaises(ValueError):
            wb.restore(self.snapshot, self.snapshot / "nested")
        with self.assertRaises(ValueError):
            wb.restore(self.snapshot, self.runs / "nested")
        self.assertEqual(self.asset.read_bytes(), b"original")

    def test_same_length_damage_stray_files_or_manifest_change_are_detected(self):
        wb.backup(*self.args)
        extra = self.snapshot / "runs/extra.png"
        extra.write_bytes(b"extra")
        with self.assertRaises(ValueError):
            wb.verify(self.snapshot)
        extra.unlink()
        copied = self.snapshot / "runs/original.png"
        copied.write_bytes(b"x" * len(copied.read_bytes()))
        for action in (wb.verify, lambda p: wb.restore(p, self.restored)):
            with self.assertRaisesRegex(ValueError, "checksum"):
                action(self.snapshot)
        self.assertFalse(self.restored.exists())
        (self.snapshot / wb.MANIFEST).write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "Manifest checksum"):
            wb.verify(self.snapshot)

    def test_forged_manifest_cannot_drive_path_traversal(self):
        original = wb.backup(*self.args)["manifest_sha256"]
        index = self.snapshot / wb.MANIFEST
        manifest = json.loads(index.read_bytes())
        manifest["files"]["../../outside"] = [1, "0" * 64]
        index.write_bytes(json.dumps(manifest).encode())
        digest = hashlib.sha256(index.read_bytes()).hexdigest()
        (self.snapshot / wb.CHECKSUM).write_text(f"{digest}  {wb.MANIFEST}\n")
        with self.assertRaisesRegex(ValueError, "Manifest checksum"):
            wb.verify(self.snapshot, expected=original)
        with self.assertRaisesRegex(ValueError, "manifest differ"):
            wb.restore(self.snapshot, self.restored)
        self.assertFalse(self.restored.exists())
        self.assertFalse((self.root / "outside").exists())

    def test_link_to_external_assets_is_rejected(self):
        link = self.runs / "external"
        try:
            link.symlink_to(self.datasets, target_is_directory=True)
        except OSError:
            # Some Windows test accounts lack permission to create a symlink.
            probe = SimpleNamespace(st_mode=0o100600, st_file_attributes=0x400)
            with patch.object(Path, "lstat", return_value=probe), self.assertRaisesRegex(ValueError, "junction"):
                wb._stat(link)
            return
        with self.assertRaisesRegex(ValueError, "link"):
            wb.backup(*self.args)
        self.assertFalse(self.snapshot.exists())

    def test_long_windows_paths_and_unicode_round_trip(self):
        nested = Path("感知") / ("a" * 80) / ("b" * 80) / ("c" * 80) / "类别.png"
        dest = storage_path(self.runs) / nested
        dest.parent.mkdir(parents=True)
        dest.write_bytes(b"mask")
        try:
            wb.backup(*self.args)
            wb.restore(self.snapshot, self.restored)
            self.assertEqual((storage_path(self.restored / "runs") / nested).read_bytes(), b"mask")
        finally:
            if os.name == "nt":
                for base in (self.runs, self.snapshot / "runs", self.restored / "runs"):
                    file = storage_path(base) / nested
                    if file.is_file():
                        file.unlink()
                        for folder in list(file.parents)[:4]:
                            folder.rmdir()

    def test_machine_readable_cli_and_exit_codes(self):
        args = ["--runs", str(self.runs), "--dataset", str(self.datasets), str(self.snapshot)]
        for cmd in (["plan", *args], ["backup", *args], ["verify", str(self.snapshot)],
                    ["restore", str(self.snapshot), str(self.restored)]):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(wb.main(cmd), 0)
            self.assertEqual(json.loads(output.getvalue())["action"], cmd[0])
        with redirect_stderr(io.StringIO()):
            self.assertEqual(wb.main(["restore", str(self.snapshot), str(self.restored)]), 1)
