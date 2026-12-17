"""Exercise the macOS local-only OCR path on each CI operating system."""

import json
import os
import tempfile
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg as ff
from PIL import Image

from game_edit import annotation_policy as policy, hud_ocr, local_ppocr, video_frames, video_ocr


def word(text, confidence=.99):
    return {"text": text, "score": confidence, "bbox_xyxy": [6, 4, 40, 18]}


class MacLocalOCR(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(policy, "has_windows_ocr", return_value=False))
        self.enterContext(patch.dict(os.environ, {
            "RAZERIMAGELAB_SETTINGS_DIR": str(self.base / "settings"),
            "RAZERIMAGELAB_DEFAULT_OCR": "ppocr",
        }))
        self.folder = self.enterContext(patch.object(policy, "model_dir", return_value=None))
        self.windows = self.enterContext(patch.object(video_frames.video_windows_ocr, "Reader"))

    def install(self):
        self.folder.return_value = self.base
        for name in policy.MODEL_FILES:
            path = self.base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.enterContext(patch.object(policy, "find_spec", return_value=True))

    def test_no_paid_default_before_install_and_explicit_choice_survives_install(self):
        prefs = policy.defaults()
        self.assertEqual(prefs["ocr_engine"], "ppocr")
        self.assertEqual(prefs["available_ocr"], ["vlm"])
        with self.assertRaises(RuntimeError):
            policy.local_words(Image.new("RGB", (64, 48)), prefs["ocr_engine"])
        with self.assertRaises(RuntimeError):
            policy.local_words(Image.new("RGB", (64, 48)), "windows")
        policy.save_defaults({"ocr_engine": "vlm", "targets": "none", "revision": "initial"})
        self.install()
        self.assertEqual(policy.defaults()["ocr_engine"], "vlm")
        self.assertEqual(policy.available(), ["ppocr", "vlm"])

    def test_reuse_correct_frame_and_only_confident_pp_anchors(self):
        self.install()
        frame = Image.new("RGB", (64, 48))
        words = [word("42"), word("24", .50), dict(word("17"), cross_view={"status": "conflict"})]
        future = Future()
        with patch.object(local_ppocr, "read", return_value=words) as read:
            engine = policy.defaults()["ocr_engine"]
            future.set_result((engine, {"words": policy.local_words(frame, engine)}))
            with hud_ocr.share_local_words(frame, future):
                self.assertEqual(hud_ocr.evidence(frame.copy()), [[{"text": "42", "box": [6, 4, 40, 18]}]])
                self.assertEqual(hud_ocr.evidence(frame, alternate_scale=True), [])
                read.assert_called_once()
                read.return_value = [word("99")]
                self.assertEqual(hud_ocr.evidence(Image.new("RGB", frame.size, "white"))[0][0]["text"], "99")
            self.assertEqual(hud_ocr.evidence(frame)[0][0]["text"], "99")
            self.assertEqual(read.call_count, 3)

    def test_missing_then_installed_retries_without_windows_or_cloud(self):
        def decode(*args, **kwargs):
            yield {"size": (64, 48), "fps": 12}
            yield bytes(64 * 48 * 3)

        self.enterContext(patch.object(ff, "read_frames", side_effect=decode))
        self.enterContext(patch.object(ff, "count_frames_and_secs", return_value=(1, 1/12)))
        infer = self.enterContext(patch.object(local_ppocr, "read", return_value=[word("42")]))
        cache = self.base / "checkpoints"

        def run():
            video_frames.analyze("fixture.mp4", cache, lambda *_: None, ["ocr"])
            return json.loads((cache / "0000.json").read_bytes())

        missing = run()
        self.assertIsNone(missing["ocr_engine"])
        self.assertIsNone(missing["words"])
        self.assertNotIn("windows", missing["ocr_recipe"].lower())
        infer.assert_not_called()
        self.install()
        with patch.object(video_frames, "_ocr", side_effect=AssertionError("unexpected Windows OCR")):
            found = run()
            self.assertEqual(found["ocr_engine"], "PP-OCR")
            self.assertEqual(found["words"][0]["text"], "42")
            self.assertIn("/local-only/", found["ocr_recipe"])
            run()
            infer.assert_called_once()
        self.windows.assert_not_called()

    def test_no_false_cross_engine_agreement_or_fallback(self):
        self.install()
        with patch.dict(os.environ, {"IMAGELAB_HARNESS": "legacy"}):
            self.assertEqual(video_ocr.profile()[0], self.base)
        repeated = video_ocr._merge(None, [word("30/140"), word("30/140")])
        self.assertEqual([w["source"] for w in repeated], ["PP-OCR"])
        with patch.object(local_ppocr, "read", side_effect=RuntimeError("model unavailable")):
            self.assertEqual(video_ocr.read(None, None, None, self.base), (None, None))
            self.assertEqual(hud_ocr.evidence(Image.new("RGB", (64, 48))), [])
