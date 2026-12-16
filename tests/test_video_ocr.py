"""Local OCR regression tests, with no dependency on an installed model or credentials."""
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg as ff
import numpy as np

from game_edit import video_frames, video_labels, video_ocr


def word(text, box=(4, 4, 24, 16), **other):
    return dict(text=text, bbox_xyxy=list(box), **other)


class LocalVideoOCR(unittest.TestCase):
    def test_discover_and_correct_never_propagates_across_change(self):
        rows = []
        for value in ("73", "73", "72", None, "73"):
            system = [word("8B4")]
            local = [word("834", score=.99)]
            if value:
                local.append(word(value, (36, 6, 50, 18), score=.99))
            rows.append({"words": video_ocr._merge(system, local)})
        accepted = [[w["text"] for w in row["words"] if video_labels._supported(
            w, video_labels._neighbors(rows, i, 2))] for i, row in enumerate(rows)]
        self.assertEqual(accepted, [["834", "73"], ["834", "73"], ["834"], ["834"], ["834"]])
        self.assertEqual(rows[0]["words"][0]["review_reason"], "ocr_conflict")
        self.assertNotIn("73", [w["text"] for w in rows[2]["words"]])
        self.assertNotIn("73", [w["text"] for w in rows[3]["words"]])

    def test_do_not_promote_numeric_conflicts_or_overwrite_alphanumeric_ids(self):
        for system, extra in [("15", "18"), ("F23", "123"), ("8B4", "974")]:
            rows = video_ocr._merge([word(system)], [word(extra, score=.99)])
            self.assertEqual([r["review_reason"] for r in rows], ["ocr_conflict", "ocr_conflict"])
            self.assertFalse(any(video_labels._supported(w, [{"words": rows}]) for w in rows))

    def test_consensus_keeps_original_word_geometry_and_separate_instances(self):
        system = [word("45"), word("45", (28, 4, 48, 16)), word("时间", (52, 4, 72, 16))]
        rows = video_ocr._merge(system, [word("45", (3, 3, 25, 17), score=.98),
                                         word("4545", (3, 3, 49, 17), score=.99)])
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["bbox_xyxy"], system[0]["bbox_xyxy"])
        self.assertIn("PP-OCR", rows[0]["source"])
        self.assertFalse(any(r.get("review_reason") for r in rows))
        self.assertFalse(video_labels._supported(word("12"), [{"words": [word("12", (24, 4, 44, 16))]}]))

    def test_weak_or_unreadable_neighbors_do_not_validate_a_number(self):
        weak = video_ocr._merge([], [word("49", score=.83)])
        strong = video_ocr._merge([], [word("49", score=.94, cross_view={"status":"supported"})])
        self.assertFalse(video_labels._supported(strong[0], [{"words": weak}]))
        self.assertTrue(video_labels._supported(strong[0], [{"words": strong}]))
        self.assertFalse(video_labels._supported(word("2D3", (1, 1, 15, 9)),
                                                 [{"words": [word("2D3", (1, 1, 15, 8))]}]))

    def test_no_install_and_platform_fallback(self):
        with ThreadPoolExecutor(1) as pool, patch.object(video_ocr.local_ppocr, "read") as infer:
            system = lambda image: [word("14")]
            baseline = ([word("14")], video_ocr.WINDOWS)
            self.assertEqual(video_ocr.read(None, pool, system, None), baseline)
            infer.assert_not_called()
            infer.side_effect = RuntimeError("unavailable")
            self.assertEqual(video_ocr.read(None, pool, system, Path(".")), baseline)
            self.assertEqual(video_ocr.read(None, pool, lambda _: None, Path(".")), (None, None))
            infer.side_effect = None
            infer.return_value = [word("READY", score=.99)]
            words, engine = video_ocr.read(None, pool, lambda _: None, Path("."))
            self.assertEqual((words[0]["text"], engine), ("READY", video_ocr.PP))

    def test_resume_invalidates_ocr_and_segmentation_independently(self):
        cache = Path(self.enterContext(tempfile.TemporaryDirectory()))

        def frames(*args, **kwargs):
            yield dict(size=(64, 48), fps=24)
            yield bytes(64*48*3)

        self.enterContext(patch.object(ff, "read_frames", side_effect=frames))
        self.enterContext(patch.object(ff, "count_frames_and_secs", return_value=(1, 1/24)))
        profile = self.enterContext(patch.object(video_ocr, "profile", return_value=(None,"new")))
        depth = self.enterContext(patch.object(video_frames.perception_models, "depth",
                                              return_value=np.ones((48,64))))
        mask = np.zeros((48, 64), dtype=np.uint8)
        segment = self.enterContext(patch.object(video_frames, "_features", return_value=(
            mask, mask, [], {1:"person"})))
        self.enterContext(patch.object(video_frames.people_detector, "install_model"))
        detect = self.enterContext(patch.object(video_frames, "_detect", return_value=[]))
        system = self.enterContext(patch.object(video_frames, "_ocr", return_value=[word("45")]))
        video_frames.analyze("clip", cache/"depth", lambda *_: None, ["depth"])
        profile.assert_not_called()
        system.assert_not_called()
        depth.reset_mock()
        for _ in range(2):
            video_frames.analyze("clip", cache, lambda *_: None)
        self.assertEqual((depth.call_count, system.call_count), (1,1))
        path = cache/"0000.json"
        maps = cache/"0000.npz"
        before = maps.stat()
        record = json.loads(path.read_bytes())
        record.pop("ocr_recipe")
        record["words"] = [word("75")]
        path.write_text(json.dumps(record))
        video_frames.analyze("clip", cache, lambda *_: None)
        self.assertEqual((depth.call_count, system.call_count), (1,2))
        self.assertEqual((segment.call_count, detect.call_count), (1,1))
        self.assertEqual((maps.stat().st_ino, maps.stat().st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.assertEqual(json.loads(path.read_bytes())["words"][0]["text"], "45")
        segment.return_value = (mask + 1, mask, [], {1:"person"})
        with patch.object(video_frames.perception_models, "SEGMENT_RECIPE", "changed"):
            for _ in range(2):
                video_frames.analyze("clip", cache, lambda *_: None)
        self.assertEqual(json.loads(path.read_bytes())["segment_recipe"], "changed")
        self.assertEqual((segment.call_count, depth.call_count, detect.call_count, system.call_count),
                         (2, 1, 1, 2))
        with np.load(maps, allow_pickle=False) as data:
            np.testing.assert_array_equal(data["depth"], np.ones((48,64)))
            np.testing.assert_array_equal(data["semantic"], mask + 1)
