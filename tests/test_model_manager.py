import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

from game_edit import model_manager as manager, model_packages as packs
from game_edit.agent_settings import SettingsConflict


def sha(data):
    return hashlib.sha256(data).hexdigest()


class LocalModelsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {
            "RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings"),
            "LOCALAPPDATA": str(self.root), "XDG_CACHE_HOME": str(self.root),
            "RAZERIMAGELAB_OCR_MODELS": "", "RAZERIMAGELAB_PEOPLE_MODEL": "", "GAME_EDIT_PEOPLE_MODEL": "",
        }))
        self.enterContext(patch.object(manager, "_JOB", None))
        self.model = self.root / "private.onnx"
        self.model.write_bytes(b"123")
        self.probe = self.enterContext(patch.object(manager.model_compat, "validate"))
        self.url = self.enterContext(patch.object(packs.urllib.request, "urlopen",
                                                  side_effect=AssertionError("unexpected download")))

    def wait(self, success=True):
        limit = time.monotonic() + 10
        while manager.snapshot()["job"]["state"] == "running":
            self.assertLess(time.monotonic(), limit)
            time.sleep(.01)
        status = manager.snapshot()
        self.assertEqual(status["job"]["state"], "succeeded" if success else "failed", status["job"])
        return status

    def operation(self, action, success=True, **opts):
        manager.submit(dict(revision=manager.snapshot()["revision"], action=action, **opts))
        return self.wait(success)

    def test_register_select_delete_and_stale_writer(self):
        options = dict(role="depth", path=str(self.model), name="Depth B")
        self.operation("register", False, **options, sha256="a" * 64)
        self.probe.assert_not_called()
        state = self.operation("register", **options, sha256=sha(b"123"))
        self.assertNotIn(str(self.root), json.dumps(state))
        self.assertNotIn(self.model.name, json.dumps(state))
        self.probe.assert_called_once_with("depth", self.model)
        selected = manager.active("depth")
        self.assertEqual(selected["sha256"], sha(b"123"))
        profile = dict(role="depth", profile=selected["id"])
        self.operation("remove", False, **profile)
        self.operation("select", role="depth", profile="builtin")
        self.assertIsNone(manager.active("depth"))
        with self.assertRaises(SettingsConflict):
            manager.submit(dict(revision=state["revision"], action="select", **profile))
        self.operation("select", **profile)
        self.model.write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            manager.active("depth")
        self.operation("verify", False, role="all")
        self.operation("select", role="depth", profile="builtin")
        self.operation("remove", **profile)
        self.assertTrue(self.model.exists())

    def test_rejected_model_and_failed_probe_keep_previous_selection(self):
        options = dict(role="people", path=str(self.model))
        self.operation("register", name="A", **options)
        self.probe.side_effect = ValueError("incompatible")
        self.operation("register", False, name="B", **options)
        self.assertEqual(manager.active("people")["name"], "A")
        self.assertEqual(len(manager.snapshot()["models"][0]["profiles"]), 1)

    def test_ocr_dictionary_is_part_of_the_identity(self):
        for name in packs.OCR_FILES:
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"123")
        self.operation("register", name="OCR", role="ocr", path=str(self.root))
        self.assertEqual(len(manager.active("ocr")["files"]), 3)
        (self.root / "en_dict.txt").unlink()
        with self.assertRaises(ValueError):
            manager.active("ocr")

    def test_busy_rejects_second_submission(self):
        entered, release = threading.Event(), threading.Event()

        def block(*args):
            entered.set()
            release.wait(5)
        self.probe.side_effect = block
        request = dict(revision="0", action="register", name="A", role="people", path=str(self.model))
        manager.submit(request)
        try:
            self.assertTrue(entered.wait(3))
            with self.assertRaises(SettingsConflict):
                manager.submit(request)
        finally:
            release.set()
        self.wait()

    def test_local_only_requests(self):
        for fields in (dict(action="install", role="other"), dict(action="import", path="a.zip"),
                       dict(action="import", path="//share/model.zip"),
                       dict(action="import", path="https://model.test/pack.zip"),
                       dict(action="install", role="all", url="http://example.test/"),
                       dict(action="register", role="ocr", path=str(self.root), name="")):
            with self.assertRaises(ValueError):
                manager.submit(dict(revision="0", **fields))

    def test_streamed_download_integrity_skip_and_repair(self):
        artifact = packs.Artifact("tiny.onnx", 3, sha(b"123"), "https://example.test/model")
        manifest = packs.catalog()
        manifest["depth"] = ("Tiny", "1", [artifact])
        self.enterContext(patch.object(packs, "catalog", return_value=manifest))
        self.url.side_effect = [io.BytesIO(b"456"), io.BytesIO(b"123")]
        target = packs.path_for("depth", artifact.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"existing")
        self.operation("install", False, role="depth")
        self.assertEqual(target.read_bytes(), b"existing")
        self.operation("install", role="depth")
        self.operation("install", role="depth")
        self.assertEqual(target.read_bytes(), b"123")
        self.assertEqual(self.url.call_count, 2)

    def test_pack_rejects_untrusted_paths_and_mismatched_hashes_before_publishing(self):
        manifest = packs.catalog()
        manifest["ocr"] = ("test", "1", [packs.Artifact(name, 3, sha(b"123")) for name in packs.OCR_FILES])
        self.enterContext(patch.object(packs, "catalog", return_value=manifest))
        package = self.root / "pack.zip"
        opts = dict(path=str(package))

        def make(extra=False, bad=False):
            with zipfile.ZipFile(package, "w") as z:
                z.writestr("model-pack.json", json.dumps({"roles": ["ocr"], "schema": 1}))
                for name in packs.OCR_FILES:
                    z.writestr("models/ocr/" + name, b"456" if bad and name == "en_dict.txt" else b"123")
                if extra:
                    z.writestr("../extra", b"")
        make(extra=True)
        self.operation("import", False, **opts)
        make(bad=True)
        self.operation("import", False, **opts)
        self.assertFalse((packs.managed_ocr() / packs.OCR_FILES[0]).exists())
        make()
        self.operation("import", False, sha256="0"*64, **opts)
        self.operation("import", sha256=sha(package.read_bytes()), **opts)
        self.assertEqual(manager.builtin_ocr_dir(), packs.managed_ocr())
        self.url.assert_not_called()
        with patch.dict(os.environ, RAZERIMAGELAB_OCR_MODELS=str(self.root)):
            self.operation("import", False, **opts)
            self.assertEqual(manager.builtin_ocr_dir(), self.root)
            self.assertFalse((self.root / "en_dict.txt").exists())

    def test_bundled_dictionary_matches_public_ocr_manifest(self):
        item = packs.catalog()["ocr"][2][-1]
        with packs._open(item) as src:
            self.assertEqual(sha(src.read()), item.sha)

    def test_transient_windows_registry_lock_does_not_drop_the_selected_model(self):
        self.operation("register", name="local", role="depth", path=str(self.model))
        raw = manager._file().read_text("utf-8")
        with patch.object(Path, "read_text", side_effect=[PermissionError(), raw]):
            self.assertEqual(manager.active("depth")["name"], "local")

    def test_broken_managed_ocr_does_not_switch_to_paid_ocr(self):
        from game_edit import annotation_policy
        root = packs.managed_ocr()
        root.mkdir(parents=True)
        (root / "en_dict.txt").write_bytes(b"wrong")
        self.assertEqual(annotation_policy.defaults()["ocr_engine"], "ppocr")
        self.assertNotIn("ppocr", annotation_policy.available())
