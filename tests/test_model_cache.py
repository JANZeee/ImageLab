import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from game_edit import inpaint_engine, local_scene, model_cache, people_detector, point_segmenter
from game_edit.catalog import digest


class ModelCacheTests(unittest.TestCase):
    def test_historical_scene_runtime_reuses_hashes_and_rechecks_replaced_weights(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            engine = root / f"sdcpp-{local_scene.RUNTIME}"
            engine.mkdir()
            files = {}
            for index in range(27):
                name = f"runtime-{index}.dll"
                raw = f"runtime fixture {index}".encode()
                (engine / name).write_bytes(raw)
                files[name] = digest(raw)
            weights = root / (local_scene.MODEL + ".gguf")
            weights.write_bytes(b"weights-a")
            with (
                patch.object(local_scene, "_supported", return_value=True),
                patch.object(local_scene, "model_home", return_value=root),
                patch.object(local_scene, "_runtime_files", return_value=files),
                patch.object(local_scene, "MODEL_SHA", digest(b"weights-a")),
                patch.object(model_cache, "checksum", wraps=model_cache.checksum) as check,
            ):
                self.assertTrue(local_scene.available())
                self.assertEqual(check.call_count, 28)
                check.reset_mock()
                for _ in range(3):
                    self.assertTrue(local_scene.available())
                check.assert_not_called()
                # Preserve size and mtime to exercise replacement identity, including on Windows.
                previous = weights.stat()
                replacement = root / "download.tmp"
                replacement.write_bytes(b"weights-b")
                os.utime(replacement, ns=(previous.st_atime_ns, previous.st_mtime_ns))
                replacement.replace(weights)
                self.assertFalse(local_scene.available())
                check.assert_called_once_with(weights)

    def test_local_scene_is_unavailable_when_account_has_no_home_directory(self):
        with (
            patch.object(local_scene, "_supported", return_value=True),
            patch.dict(os.environ, {}, clear=True),
            patch.object(Path, "home", side_effect=RuntimeError("Could not determine home directory.")),
        ):
            self.assertFalse(local_scene.available())

    def test_existing_weights_and_install_overrides_survive_rebrand(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            env = {"LOCALAPPDATA": str(root), "XDG_CACHE_HOME": str(root)}
            with patch.dict(os.environ, env, clear=True):
                candidates = [
                    (inpaint_engine.model_path, "LAMA_MODEL", "FRAMELAB_LAMA_MODEL"),
                    (people_detector.model_path, "PEOPLE_MODEL", "GAME_EDIT_PEOPLE_MODEL"),
                    (lambda: point_segmenter.model_paths()[0], "MOBILESAM_DIR", "FRAMELAB_MOBILESAM_DIR"),
                ]
                for get_path, key, old_key in candidates:
                    with self.subTest(key=key):
                        fresh = get_path()
                        suffix = fresh.relative_to(root / "RAZERImageLab")
                        legacy = root / "game-edit-harness" / suffix
                        legacy.parent.mkdir(parents=True, exist_ok=True)
                        legacy.write_bytes(b"legacy")
                        self.assertEqual(get_path(), legacy)
                        fresh.parent.mkdir(parents=True, exist_ok=True)
                        fresh.write_bytes(b"new")
                        self.assertEqual(get_path(), fresh)
                        extra = Path(fresh.name) if key.endswith("_DIR") else Path()
                        with patch.dict(os.environ, {old_key: str(root / "old-setting")}):
                            self.assertEqual(get_path(), root / "old-setting" / extra)
                            with patch.dict(os.environ, {"RAZERIMAGELAB_" + key: str(root / "setting")}):
                                self.assertEqual(get_path(), root / "setting" / extra)

    def test_only_verified_installed_weights_can_reuse_warmed_session(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lama.onnx"
            with (
                patch.object(inpaint_engine, "model_path", return_value=path),
                patch.object(inpaint_engine, "MODEL_SHA256", digest(b"installed")),
                patch.object(inpaint_engine, "_load_session", return_value="session") as load,
                patch.object(inpaint_engine.urllib.request, "urlopen") as network,
            ):
                self.assertFalse(inpaint_engine.model_cached())
                path.write_bytes(b"installed")
                self.assertTrue(inpaint_engine.model_cached())
                self.assertEqual(inpaint_engine._runtime(path), "session")
                path.write_bytes(b"corrupt")
                self.assertFalse(inpaint_engine.model_cached())
                with self.assertRaises(inpaint_engine.InpaintError):
                    inpaint_engine._runtime(path)
                path.unlink()
                with self.assertRaises(inpaint_engine.InpaintError):
                    inpaint_engine._runtime(path)
                load.assert_called_once()
                network.assert_not_called()

    def test_portable_setup_hint_and_missing_native_libraries(self):
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(model_cache.install_command("inpaint", "inpaint_engine"),
                             r".\RAZERImageLab.exe --install-models")
        with patch.object(model_cache.importlib, "import_module", side_effect=OSError("DLL missing")):
            self.assertFalse(model_cache.cpu_runtime_available())
