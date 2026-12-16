"""Video HUD counters must keep punctuation and come from current pixels."""
import unittest
from unittest.mock import patch

import numpy as np

from game_edit import video_labels, video_ocr


def hit(text, x, r, **extra):
    return dict(text=text, bbox_xyxy=[x, 8, r, 28], **extra)


class VideoFields(unittest.TestCase):
    def test_padded_counter_fragment_must_match_side_and_value(self):
        counter = hit("12:48", 10, 65, score=.99)
        raw = [hit("48", 43, 70), hit("48", 72, 99)]
        raw[0]["bbox_xyxy"] = [43, 5, 70, 31]
        words = video_ocr._merge(raw, [counter])
        self.assertEqual(sorted(w["text"] for w in words), ["12:48", "48"])
        self.assertIn([72, 8, 99, 28], [w["bbox_xyxy"] for w in words])
        raw[0]["text"] = "12"
        self.assertEqual(len(video_ocr._merge(raw, [counter])), 3)

    def test_counter_is_one_reading_with_its_separator(self):
        raw = [hit("42", 11, 34), hit("：", 34, 39), hit("05", 40, 63)]
        words = video_ocr._merge(raw, [hit("42 : 05", 9, 66, score=.99)])
        self.assertEqual([w["text"] for w in words], ["42:05"])
        self.assertEqual(words[0]["bbox_xyxy"], [9, 8, 66, 28])
        self.assertFalse(video_labels._supported(words[0], []))
        self.assertTrue(video_labels._supported(words[0], [{"words": words}]))
        self.assertFalse(video_labels._supported(words[0], [{"words": [hit("42:06", 9, 66)]}]))
        self.assertNotIn("source", raw[0])

    def test_visible_windows_separator_works_when_pp_misses(self):
        raw = [hit("00", 10, 30), hit("：", 29, 36), hit("48", 36, 56)]
        self.assertEqual(video_ocr._merge(raw, []),
                         [hit("00:48", 10, 56, source=video_ocr.WINDOWS)])
        self.assertEqual(len(video_ocr._merge([raw[0], raw[2]], [])), 2)
        self.assertEqual(len(video_ocr._merge(raw + [raw[0]], [])), 4)
        self.assertEqual(len(video_ocr._merge([*raw[:2], hit("48", 60, 80)], [])), 3)

    def test_no_separator_guessed_or_unrelated_text_overwritten(self):
        raw = [hit("A12", 10, 40)]
        self.assertEqual([w["text"] for w in video_ocr._merge(raw,
                         [hit("1/2", 10, 40, score=.99)])], ["A12"])
        for literal in ("12 34", "ID:3", "10/20 30", "0:"):
            self.assertFalse(video_ocr._merge([], [hit(literal, 10, 50, score=.99)]))
        self.assertFalse(video_ocr._merge([], [hit("1/2", 10, 50, score=.8)]))

    def test_separate_instances_and_non_ascii_slash(self):
        words = video_ocr._merge([], [hit("2／9", 10, 45, score=.99),
                                      hit("2/9", 90, 125, score=.99)])
        self.assertEqual([w["text"] for w in words], ["2/9", "2/9"])
        self.assertFalse(video_labels._supported(words[0], [{"words": [words[1]]}]))

    def test_disagreement_needs_new_crop_and_temporal_support(self):
        words = video_ocr._merge([hit("1:54", 10, 50)], [hit("1:51", 10, 50, score=.99)])
        self.assertTrue(all(w.get("review_reason") for w in words))
        with patch.object(video_ocr.local_ppocr, "read_regions", return_value=[
                dict(text="1:54", bbox_xyxy=[11,9,49,27], score=.99)]):
            video_ocr._verify_counters(words, None, ".")
        self.assertTrue(all(w.get("review_reason") for w in words))
        with patch.object(video_ocr.local_ppocr, "read_regions", return_value=[
                dict(text="1:51", bbox_xyxy=[11,9,49,27], score=.99)]):
            video_ocr._verify_counters(words, None, ".")
        self.assertEqual(words[0]["review_reason"], "ocr_conflict")
        self.assertIn("region_check", words[1])
        self.assertFalse(video_labels._supported(words[1], []))
        self.assertTrue(video_labels._supported(words[1], [{"words":[hit("1:51", 10, 50)]}]))

    def test_stopwatch_shape_only_flagged_next_to_clock(self):
        words = video_ocr._merge([hit("0", 10, 29), hit("0", 125, 145)],
                                 [hit("08:42", 38, 102, score=.99)])
        self.assertEqual(words[0]["review_reason"], "possible_timer_icon")
        self.assertNotIn("review_reason", words[1])
        self.assertNotIn("review_reason", video_ocr._merge([hit("0",10,29)], [])[0])

    def test_refined_geometry_does_not_change_tracking_proposals(self):
        gray = np.zeros((36, 80), np.uint8)
        gray[10:25, 15:45:2] = 230
        candidate = hit("2/9", 10, 50, score=.99)
        words = video_ocr._merge([], [candidate])
        video_ocr._tighten(words, gray)
        self.assertEqual(words[0]["bbox_xyxy"], [15,10,44,25])
        self.assertEqual(candidate["bbox_xyxy"], [10,8,50,28])
