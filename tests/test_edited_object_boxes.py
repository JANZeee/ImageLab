import io
import json
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from game_edit.edited_object_boxes import refine_insertions
from game_edit.review import review_edit


def png(frame):
    buf = io.BytesIO()
    frame.save(buf, format="PNG")
    return buf.getvalue()


class EditedObjectBoxTests(unittest.TestCase):
    def setUp(self):
        self.before = Image.new("RGB", (200, 100), "black")
        self.after = self.before.copy()
        ImageDraw.Draw(self.after).rectangle([62, 37, 82, 53], fill="white")
        self.raw_box = [59, 32, 89, 56]
        self.obj = {"id": "coin", "category": "coin", "source": "vlm_estimate", "bbox_xyxy": self.raw_box}
        self.enterContext(patch("game_edit.point_segmenter.is_available", return_value=True))
        self.segment = self.enterContext(patch("game_edit.point_segmenter.segment_candidates",
                                               side_effect=lambda im, pt: [(0.9, im.convert("L"))]))

    def test_edit_review_uses_native_final_pixels_and_keeps_provenance(self):
        reply = {"checks": {"intent_match": "pass", "scene_preserved": "pass"}, "reasons": ["Visible coin."],
                 "annotations": [{"id": "coin", "category": "coin", "attributes": {},
                                  "box_2d": [320, 295, 560, 445]}]}
        with patch("game_edit.review.interact", return_value=[{"type": "text", "text": json.dumps(reply)}]):
            data = review_edit(png(self.before), "image/png", png(self.after), "Add a coin.",
                               api_key="fixture", model="fixture")
        self.assertEqual(data["annotations"][0]["bbox_xyxy"], [62, 37, 83, 54])
        self.assertEqual(data["annotations"][0]["source"], "vlm_estimate")
        self.assertEqual(data["object_localization"][0]["original_bbox_xyxy"], self.raw_box)
        self.assertEqual(data["object_localization"][0]["status"], "localized")

    def test_resized_recropped_or_absent_target_remains_unresolved(self):
        for prior, reason in [(self.before.resize((300, 150)), "unregistered_frames"),
                              (Image.new("RGB", self.after.size, "white"), "unregistered_frames"),
                              (self.after, "insufficient_change")]:
            with self.subTest(reason=reason):
                rows, evidence = refine_insertions(png(prior), png(self.after), "Add a coin.", [self.obj])
                self.assertEqual(rows, [self.obj])
                self.assertEqual(evidence[0]["reason"], reason)
        self.segment.assert_not_called()

    def test_duplicate_identity_cannot_take_nearby_box(self):
        duplicate = {**self.obj, "id": "another", "bbox_xyxy": [60, 33, 88, 55]}
        rows, evidence = refine_insertions(png(self.before), png(self.after), "Add two coins.", [self.obj, duplicate])
        self.assertEqual(rows, [self.obj, duplicate])
        self.assertEqual([item["reason"] for item in evidence], ["ambiguous_identity"] * 2)

    def test_optional_model_failure_keeps_original_candidate(self):
        from game_edit.point_segmenter import PointSegmenterError

        self.segment.side_effect = PointSegmenterError("Inference unavailable")
        rows, evidence = refine_insertions(png(self.before), png(self.after), "Add a coin.", [self.obj])
        self.assertEqual(rows[0]["bbox_xyxy"], self.raw_box)
        self.assertEqual(evidence[0]["reason"], "segmenter_failed")
        with patch("game_edit.point_segmenter.is_available", return_value=False):
            rows, evidence = refine_insertions(png(self.before), png(self.after), "Add a coin.", [self.obj])
        self.assertEqual(rows, [self.obj])
        self.assertEqual(evidence[0]["reason"], "segmenter_unavailable")

    def test_human_coordinates_hud_owners_and_removals_are_preserved(self):
        for intent, obj in [("Remove the coin.", self.obj), ("Add a coin.", {**self.obj, "source": "human"}),
                            ("Add a health bar.", {**self.obj, "category": "health_bar"}),
                            ("Add a coin.", {**self.obj, "owner_id": "player"})]:
            self.assertEqual(refine_insertions(b"", b"", intent, [obj]), ([obj], []))
        self.segment.assert_not_called()
