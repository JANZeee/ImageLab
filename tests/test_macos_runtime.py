"""Portable defaults work with spaces, legacy homes and CPU-only ONNX builds."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from game_edit import desktop, inference_runtime as runtime, model_cache, settings_store


class MacPaths(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Mac Test ")))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.object(sys, "platform", "darwin"))
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def test_native_dirs(self):
        root = self.home / "Library/Application Support/RAZERImageLab"
        self.assertEqual(desktop.user_runs(), root / "runs")
        self.assertEqual(settings_store.directory(), root / "settings")
        self.assertEqual(model_cache.cached_file("ocr"), root / "models/ocr")

    def test_existing_source_paths_do_not_move(self):
        paths = [self.home / folder / "RAZERImageLab" / name for folder, name in
                 [(".local/share", "runs"), (".config", "settings"), (".cache", "models")]]
        for path in paths:
            path.mkdir(parents=True)
        self.assertEqual(desktop.user_runs(), paths[0])
        self.assertEqual(settings_store.directory(), paths[1])
        self.assertEqual(model_cache.cached_file("people.onnx").parent, paths[2])

    def test_isolation(self):
        os.environ.update(RAZERIMAGELAB_DATA_DIR=str(self.home / "data"),
                          RAZERIMAGELAB_SETTINGS_DIR=str(self.home / "config"),
                          XDG_CACHE_HOME=str(self.home / "weights"))
        self.assertEqual(desktop.user_runs(), self.home / "data/runs")
        self.assertEqual(settings_store.directory(), (self.home / "config").resolve())
        self.assertEqual(model_cache.cached_file("x"), self.home / "weights/RAZERImageLab/models/x")


class CoreMLTests(unittest.TestCase):
    def test_explicit_only_and_failover(self):
        ort = Mock()
        ort.get_available_providers.return_value = [runtime.COREML, runtime.CPU]
        core, cpu = Mock(), Mock()
        core.get_providers.return_value = [runtime.COREML, runtime.CPU]
        core.run.side_effect = RuntimeError("unsupported operation")
        ort.InferenceSession.side_effect = [core, cpu]
        with patch.dict(os.environ, {}, clear=True), patch.dict(runtime._ACTIVE, {}, clear=True):
            self.assertEqual(runtime._choose(ort, "depth"), runtime.CPU)
            os.environ["IMAGELAB_DEVICE_DEPTH"] = "coreml"
            model = runtime.session(ort, "model.onnx", "depth")
            self.assertEqual(ort.InferenceSession.call_args.kwargs["providers"], [runtime.COREML, runtime.CPU])
            with self.assertLogs(runtime.LOG, level="WARNING"):
                model.run([], {})
            cpu.run.assert_called_once_with([], {})
            self.assertEqual(runtime.providers()["depth"], runtime.CPU)
