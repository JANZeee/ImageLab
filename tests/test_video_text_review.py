import unittest
from contextlib import nullcontext
from unittest.mock import patch

import numpy as np

from game_edit import video_text_review as review


class VideoTextReviewTests(unittest.TestCase):
    def setUp(self):
        self.pixels = np.zeros((40, 80, 3), dtype=np.uint8)
        for x in range(10, 42, 10):
            self.pixels[10:30, x:x+3] = 220
            self.pixels[10:14, x:x+8] = 220
            self.pixels[18:21, x:x+9] = 170

    def word(self, text="OPEN"):
        return {"text": text, "bbox_xyxy": [10, 10, 50, 30], "source": "windows"}

    def process(self, row, frame=None, text="OPEN"):
        anchors = [{"ocr": [self.word(text)], "ocr_review": [], "ocr_available": True}
                   for _ in range(4)]
        frames = [self.pixels.tobytes()] * 5
        if frame is not None:
            frames[2] = frame.tobytes()
        anchors.insert(2, row)
        with patch.object(review.video_preview, "decode", return_value=nullcontext(frames)):
            return review.review(anchors, None, (80, 40))

    def test_fraction_requires_both_sides_and_current_pixels(self):
        row = {"ocr": [], "ocr_review": [], "ocr_available": True}
        changed = self.pixels.copy()
        changed[10:30, 10:24] = 0
        self.assertEqual(self.process(row, changed, "2/8")["matched"], 0)
        self.assertEqual(self.process(row, text="2/8")["matched"], 1)
        left, right = row["ocr"][0]["temporal"]["frames"]
        self.assertLess(left, 2)
        self.assertGreater(right, 2)
        row["ocr"] = [self.word("3/8")]
        self.assertEqual(self.process(row, text="2/8")["matched"], 0)

    def test_fraction_is_not_extrapolated_or_copied_across_a_value_change(self):
        for texts in ((None, "3/5", "3/5", "3/5"),
                      ("3/5", "3/5", "3/5", None),
                      ("2/5", "2/5", "2/5", None, "3/5", "3/5", "3/5")):
            rows = [{"ocr": [self.word(text)] if text else [], "ocr_review": [], "ocr_available": True}
                    for text in texts]
            frames = [self.pixels.tobytes()] * len(rows)
            with patch.object(review.video_preview, "decode", return_value=nullcontext(frames)):
                self.assertEqual(review.review(rows, None, (80, 40))["matched"], 0)
            self.assertFalse(rows[texts.index(None)]["ocr"])

    def test_partial_word_must_match_every_band(self):
        word = {"text": "EN", "bbox_xyxy": [30, 10, 50, 30]}
        row = {"ocr": [word], "ocr_review": [], "ocr_available": True}
        changed = self.pixels.copy()
        changed[10:30, 10:20] = 0
        self.process(row, changed)
        self.assertEqual(row["ocr"], [word])
        stats = self.process(row)
        self.assertEqual(stats["matched"], 1)
        self.assertEqual(stats["rejected"], 1)
        self.assertEqual(row["ocr"][0]["source"], "local_glyph_match")
        self.assertEqual(row["ocr"][0]["text"], "OPEN")
        self.assertEqual(row["ocr_review"][0]["review_reason"], "partial_word")

    def test_reconfirm_weak_counter_and_keep_provenance(self):
        weak = {**self.word("250"), "review_reason": "weak_read", "score": .82}
        row = {"ocr": [], "ocr_review": [weak], "ocr_available": True}
        self.assertEqual(self.process(row, text="250")["verified"], 1)
        self.assertEqual(row["ocr"][0]["temporal"]["previous_reason"], "weak_read")
        self.assertEqual(row["ocr"][0]["score"], .82)
        self.assertFalse(row["ocr_review"])

    def test_no_invention_across_absence_conflict_or_scene_cut(self):
        for available, candidate, frame in [
            (False, None, self.pixels),
            (True, self.word("238"), self.pixels),
            (True, {**self.word("230"), "review_reason": "ocr_conflict"}, self.pixels),
            (True, None, np.zeros_like(self.pixels)),
        ]:
            row = {"ocr": [], "ocr_review": [candidate] if candidate else [], "ocr_available": available}
            self.process(row, frame, "230")
            self.assertFalse(row["ocr"])
        cut = np.full_like(self.pixels, 255)
        cut[10:30, 10:50] = self.pixels[10:30, 10:50]
        row = {"ocr": [], "ocr_review": [], "ocr_available": True}
        self.process(row, cut)
        self.assertFalse(row["ocr"])

    def test_solid_grid_suppressed_but_actual_digit_holes_preserved(self):
        image = np.zeros_like(self.pixels)
        for x in [12, 32]:
            image[12:28, x:x+16] = 255
        row = {"ocr": [self.word("00")], "ocr_review": [], "ocr_available": True}
        self.process(row, image)
        self.assertFalse(row["ocr"])
        self.assertEqual(row["ocr_review"][0]["review_reason"], "solid_cells")
        for x in [16, 36]:
            image[16:24, x:x+8] = 0
        self.assertFalse(review._pane(self.word("00"), image[..., 0]))
