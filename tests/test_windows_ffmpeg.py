import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.build_windows import FFMPEG_SOURCES, ROOT, stage_ffmpeg
from scripts.desktop_entry import prepare_desktop, select_video_helper


class PortableVideoTests(unittest.TestCase):
    def test_desktop_does_not_override_an_explicit_blas_limit(self):
        with patch.object(sys, "platform", "win32"), patch.object(sys, "frozen", True, create=True), \
                patch.dict(os.environ, IMAGEIO_FFMPEG_EXE="chosen"):
            os.environ.pop("OPENBLAS_NUM_THREADS", None)
            prepare_desktop()
            self.assertEqual(os.environ["OPENBLAS_NUM_THREADS"], "1")
            os.environ["OPENBLAS_NUM_THREADS"] = "2"
            prepare_desktop()
            self.assertEqual(os.environ["OPENBLAS_NUM_THREADS"], "2")
            self.assertEqual(os.environ["IMAGEIO_FFMPEG_EXE"], "chosen")

    def test_frozen_app_avoids_path_and_preserves_explicit_user_choice(self):
        internal = Path.cwd() / "App with spaces" / "_internal"
        with patch.object(sys, "platform", "win32"), patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "_MEIPASS", str(internal), create=True), patch.dict(os.environ, PATH="other"):
            os.environ.pop("IMAGEIO_FFMPEG_EXE", None)
            select_video_helper()
            self.assertEqual(os.environ["IMAGEIO_FFMPEG_EXE"], str(internal / "ffmpeg/ffmpeg.exe"))
            os.environ["IMAGEIO_FFMPEG_EXE"] = "my custom ffmpeg.exe"
            select_video_helper()
            self.assertEqual(os.environ["IMAGEIO_FFMPEG_EXE"], "my custom ffmpeg.exe")

    def test_source_runs_keep_imageio_default(self):
        with patch.object(sys, "frozen", False, create=True), patch.dict(os.environ):
            os.environ.pop("IMAGEIO_FFMPEG_EXE", None)
            select_video_helper()
            self.assertNotIn("IMAGEIO_FFMPEG_EXE", os.environ)

    def test_sources_match_recipe_and_corrupt_binary_never_runs(self):
        recipe = (ROOT / "scripts/build_ffmpeg_windows.sh").read_text(encoding="utf-8")
        for archive, sha in FFMPEG_SOURCES.items():
            self.assertIn(archive, recipe)
            self.assertIn(sha, recipe)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "ffmpeg.exe").write_bytes(b"invalid")
            (root / "ffmpeg.sha256").write_text(f"{'0' * 64}  ffmpeg.exe\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "changed after compilation"):
                stage_ffmpeg(root, root / "app")
