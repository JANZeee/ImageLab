import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg

from game_edit import model_cache, model_packages, people_detector, settings_store, windows_setup
from game_edit.catalog import Catalog
from game_edit.lab import LabServer


class WindowsSetupTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder)
        self.settings = self.root / "settings"
        self.runs = self.root / "runs"
        self.cache = self.root / "models"
        self.enterContext(patch.dict(os.environ, {settings_store.SETTINGS_DIR_ENV: str(self.settings)}))
        for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", *windows_setup.EXTERNAL.values(),
                     "RAZERIMAGELAB_PEOPLE_MODEL", "GAME_EDIT_PEOPLE_MODEL", "RAZERIMAGELAB_OCR_MODELS"):
            os.environ.pop(name, None)
        self.enterContext(patch.object(model_cache, "cached_file", side_effect=lambda name: self.cache / name))
        self.enterContext(patch.object(people_detector, "cached_file", model_cache.cached_file))
        self.enterContext(patch.object(windows_setup, "enabled", return_value=True))

    def _start(self):
        self.server = LabServer(0, Catalog(self.root, self.runs))
        self.addCleanup(self.server.server_close)
        worker = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)
        self.headers = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.server.server_port}"}

    def _call(self, path="/api/setup", data=None, headers=None):
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as conn:
            if data is None:
                conn.request("GET", path, headers=headers or {})
            else:
                conn.request("POST", path, json.dumps(data), self.headers if headers is None else headers)
            response = conn.getresponse()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, json.load(response)

    def test_first_launch_does_no_inference_download_or_key_reads(self):
        self._start()
        self.assertTrue(self._call("/api/config")[1]["windows_setup_available"])
        self.settings.mkdir(exist_ok=True)
        (self.settings / "api-usage.sqlite").touch()
        (self.runs / ".workbench-port").touch()
        (self.runs / "tasks").mkdir(exist_ok=True)
        with patch.object(settings_store, "read", side_effect=AssertionError), \
                patch.object(windows_setup, "check", side_effect=AssertionError), \
                patch.object(model_packages, "install", side_effect=AssertionError):
            self.assertEqual(self._call(), (200, {"enabled": True, "auto_show": True, "state": "new"}))
            self.assertEqual(self._call(data={"action": "skip"})[1]["state"], "skipped")
            self.assertFalse(self._call()[1]["auto_show"])
            self.assertEqual(self._call(data={"action": "complete"})[1]["state"], "completed")
            self.assertEqual(self._call()[1], {"enabled": True, "auto_show": False, "state": "completed"})
        with patch.dict(os.environ, {settings_store.SETTINGS_DIR_ENV: str(self.root / "other")}):
            self.assertTrue(self._call()[1]["auto_show"])

    def test_settings_publish_retries_transient_windows_lock(self):
        real_replace = os.replace
        locked = PermissionError("temporarily busy")
        locked.winerror = 5
        attempts = []

        def publish(source, target):
            attempts.append(Path(target).name)
            if len(attempts) == 1:
                raise locked
            return real_replace(source, target)

        with patch.object(os, "replace", side_effect=publish):
            settings_store.write({"revision": "saved-once"})
        self.assertEqual(attempts, ["agents.json", "agents.json"])
        self.assertEqual(json.loads((self.settings / "agents.json").read_bytes()), {"revision": "saved-once"})

    def test_existing_users_keep_settings_models_and_work(self):
        for file in (self.settings / "agents.json", self.settings / "annotation-defaults.json",
                     self.settings / "local-models.json", self.root / "workbench.json",
                     self.runs / "tasks/task-a.json", self.runs / "pairs/local-abc/case.json",
                     self.runs / "imported-datasets/data-123/pairs.json", self.cache / "people.onnx"):
            with self.subTest(file=file):
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(b"sensitive")
                result = windows_setup.status(self.runs)
                self.assertEqual(result, {"enabled": True, "auto_show": False, "state": "existing"})
                self.assertEqual(file.read_bytes(), b"sensitive")
                file.unlink()
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sensitive"}):
            self.assertEqual(windows_setup.status(self.runs)["state"], "existing")
        (self.settings / "windows-setup.json").write_bytes(b"{bad")
        self.assertTrue(windows_setup.status(self.runs)["auto_show"])

    def test_no_cross_site_writes_checks_or_parameters(self):
        self._start()
        action = {"action": "complete"}
        self.assertEqual(self._call(data=action, headers={"Content-Type": "application/json"})[0], 403)
        self.assertEqual(self._call(data=action, headers={**self.headers, "Origin": "https://example.org"})[0], 403)
        self.assertEqual(self._call(data=action, headers={**self.headers, "Content-Type": "text/plain"})[0], 415)
        for path in ("/api/setup", "/api/setup/check"):
            self.assertEqual(self._call(path, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
            self.assertEqual(self._call(path + "?test=1")[0], 400)
        self.assertEqual(self._call("/api/setup?test=1", action)[0], 400)
        for data in ({}, {"action": []}, {"action": "other"}, {**action, "api_key": "sensitive"}):
            status, result = self._call(data=data)
            self.assertEqual(status, 400)
            self.assertNotIn("sensitive", json.dumps(result))
        self.assertTrue(self._call()[1]["auto_show"])

    def test_checks_explicit_and_serialized(self):
        self._start()
        with patch.object(windows_setup, "check", return_value={"ok": True, "checks": []}) as check:
            with self.server.setup_slot:
                self.assertEqual(self._call("/api/setup/check")[0], 409)
                check.assert_not_called()
            self.assertEqual(self._call("/api/setup/check"), (200, check.return_value))
            check.assert_called_once_with(self.server.catalog.runs)

    def test_non_desktop_does_not_offer_setup(self):
        self._start()
        with patch.object(windows_setup, "enabled", return_value=False):
            self.assertFalse(self._call("/api/config")[1]["windows_setup_available"])
            self.assertEqual(self._call()[1], {"enabled": False, "auto_show": False, "state": "disabled"})
            self.assertEqual(self._call("/api/setup/check")[0], 404)
            self.assertEqual(self._call(data={"action": "skip"})[0], 404)

    def test_roundtrip_and_disk_estimate(self):
        binary = Path(imageio_ffmpeg.get_ffmpeg_exe()).resolve()
        with patch.object(sys, "_MEIPASS", str(binary.parent), create=True):
            report = windows_setup.check(self.runs)
        self.assertNotIn(str(self.root), json.dumps(report))
        checks = {item["id"]: item for item in report["checks"]}
        self.assertEqual(set(checks), {"workspace", "inference", "ffmpeg", "disk"})
        self.assertTrue(checks["workspace"]["ok"])
        self.assertTrue(checks["ffmpeg"]["ok"])
        self.assertTrue(checks["ffmpeg"]["bundled"])
        self.assertTrue(windows_setup.status(self.runs)["auto_show"])
        size = sum(item.size for _, _, files in model_packages.catalog().values() for item in files)
        self.assertEqual(checks["disk"]["required_bytes"], size)
        with patch("shutil.disk_usage") as usage:
            usage.return_value.free = 1
            self.assertEqual(windows_setup._disk()["detail"], "insufficient")

    def test_failures_are_local_and_do_not_expose_stderr(self):
        with patch.object(imageio_ffmpeg, "get_ffmpeg_exe", return_value=sys.executable), \
                patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("secret", 5)) as run, \
                patch.dict(sys.modules, {"cv2": None}):
            report = windows_setup.check(self.runs)
            self.assertEqual(run.call_args.kwargs["timeout"], 5)
        self.assertNotIn("secret", json.dumps(report))
        self.assertFalse(report["ok"])
        self.assertEqual(report["checks"][1]["detail"], "timeout")
        self.assertEqual(report["checks"][2]["detail"], "runtime_missing")
        self.assertTrue(report["checks"][0]["ok"])
