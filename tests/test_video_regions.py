"""Cold, resumed and changed frames must all use current visual evidence."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from unittest.mock import patch

import numpy as np
from PIL import Image

from game_edit import local_ppocr, video_ocr


def hit(text, box=(30, 12, 51, 30)):
    return {"text": text, "score": .99, "bbox_xyxy": list(box)}


class SplitWords(unittest.TestCase):
    def test_fresh_line_and_unambiguous_geometry_required(self):
        anchors = [hit("42", [5, 12, 23, 30]), hit("LAPS", [31, 12, 71, 30])]
        now = hit("42 LAPS", [3, 10, 74, 32])
        def split(current, prior):
            return list(video_ocr._split_lines([current], prior))
        self.assertEqual(split(now, anchors), anchors)
        # A changing score, nearby duplicated anchor or a new location cannot
        # inherit geometry from the previous timestamp.
        for row, reference in [
            ({**now, "text": "41 LAPS"}, anchors),
            ({**now, "score": .81}, anchors),
            (now, [*anchors, anchors[0]]),
            (hit("42 LAPS", [80, 10, 151, 32]), anchors),
        ]:
            self.assertEqual(split(row, reference), [row])


@unittest.skipUnless(find_spec("cv2"), "OpenCV is optional for local PP-OCR")
class Regions(unittest.TestCase):
    def setUp(self):
        self.pool = self.enterContext(ThreadPoolExecutor(1))
        self.full = self.enterContext(patch.object(local_ppocr, "read", return_value=[hit("42")]))
        self.roi = self.enterContext(patch.object(local_ppocr, "read_regions", return_value=[hit("41")]))
        self.tracker = video_ocr.RegionTracker(24)
        self.gray = np.zeros((64, 100), np.uint8)
        self.gray[12:30, 30:51] = np.random.default_rng(8).integers(0, 256, (18, 21), dtype=np.uint8)

    def frame(self, index, pixels, system=None):
        item = {}
        words, engine = video_ocr.read(
            Image.fromarray(pixels).convert("RGB"), self.pool, lambda _: system, ".",
            tracker=self.tracker, index=index, gray=pixels, record=item)
        item.update(words=words, engine=engine)
        self.tracker.remember(pixels, item)
        return item

    def test_recognizes_current_crop_and_refreshes_after_scene_cut(self):
        a = self.frame(0, self.gray)
        self.assertEqual(a["ocr_scan"], "full")
        b = self.frame(1, self.gray)
        self.assertEqual(b["ocr_scan"], "regions")
        self.assertEqual([w["text"] for w in b["words"]], ["41"])
        self.assertEqual(self.roi.call_count, 1)
        self.assertEqual(self.frame(8, self.gray)["ocr_scan"], "full")
        self.assertEqual(self.frame(9, 255-self.gray)["ocr_scan"], "full")
        self.assertEqual(self.full.call_count, 3)

    def test_motion_and_checkpoint_replay(self):
        first = self.frame(0, self.gray)
        shifted = np.roll(self.gray, 3, axis=1)
        expected = self.tracker.proposals(1, shifted)
        self.assertEqual(expected, [[33,12,54,30]])
        resumed = video_ocr.RegionTracker(24)
        resumed.remember(self.gray, first)
        self.assertEqual(resumed.proposals(1, shifted), expected)
        self.assertIsNone(resumed.proposals(2, np.zeros_like(shifted)))

    def test_lost_regions_trigger_detection_or_windows_fallback(self):
        self.frame(0, self.gray)
        self.roi.return_value = []
        self.assertEqual(self.frame(1, self.gray)["ocr_scan"], "full")
        self.roi.side_effect = RuntimeError("local recognizer unavailable")
        current = self.frame(2, self.gray, [hit("40")])
        self.assertEqual((current["engine"], current["ocr_scan"]), (video_ocr.WINDOWS, "fallback"))
        self.assertEqual([w["text"] for w in current["words"]], ["40"])
        self.assertEqual(self.frame(3, self.gray)["ocr_scan"], "full")


@unittest.skipUnless(find_spec("cv2"), "OpenCV is optional for local PP-OCR")
class RegionInputs(unittest.TestCase):
    def test_region_inference_rejects_invalid_and_duplicate_boxes(self):
        image = Image.new("RGB", (100, 64))
        with patch.object(local_ppocr, "_models", return_value=(None,None,None)), \
                patch.object(local_ppocr, "_recognize", return_value=[]) as recognize:
            self.assertEqual(local_ppocr.read_regions(image, ".", [[-1,2,3,4],[2,6,2,9]]), [])
            recognize.assert_not_called()
            local_ppocr.read_regions(image, ".", [[1,1,10,22]] * 3)
            self.assertEqual(recognize.call_args.args[1], [(1,1,10,22)])
