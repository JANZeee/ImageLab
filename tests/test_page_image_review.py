from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from game_edit import page_image_review as review, page_plan
from game_edit.catalog import Catalog, RevisionConflict, digest


class PagePixelReviewTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        self.enterContext(patch.object(review, "gemini_key", return_value="test-key"))
        self.enterContext(patch.object(review, "vision_model", return_value="review-model"))
        self.issue = {"kind":"duplicate_control", "evidence":"Two exit actions in one panel",
                      "locations":[[10,10,30,30],[900,900,940,940]], "correction":"Use one exit action"}
        self.png = self.make_png("navy")
        self.ref = self.make_png("gray")
        self.case = self.catalog.save(self.png, self.png, {
            "source_kind":"generated_scene", "source":"gemini-test", "title":"results",
            "generation":{"provider":"gemini","model":"gemini-test","prompt":"Kart standings",
                          "model_prompt":"Plan: Kart standings","aspect_ratio":"16:9","page_plan":{"page_type":"results"},
                          "reference":{"sha256":digest(self.ref),"frame":"upload"}},
            "objects":[], "target_ids":[]}, attachments={"reference.png":self.ref})

    def make_png(self, color):
        stream = BytesIO()
        Image.new("RGB", (160,90), color).save(stream, format="PNG")
        return stream.getvalue()

    def diagnosis(self, issues):
        blocks = [{"type":"text","text":json.dumps({"issues":issues})}]
        with patch.object(review.gemini, "interact", return_value=blocks) as call:
            report = review.inspect(self.catalog, self.case["id"], self.case["after_sha256"])
            self.assertEqual(report, review.inspect(self.catalog, self.case["id"], self.case["after_sha256"]))
            call.assert_called_once()
            return report

    def test_requires_independent_locations_and_honours_bounds(self):
        for boxes in ([[0,0,20,20]], [[0,0,20,20],[10,10,18,18]], [[0,0,10,10],[4,999,10,1002]]):
            self.assertEqual([], review.grounded({"issues":[{**self.issue,"locations":boxes}]}, (120,80)))
        self.assertEqual([[1,0,4,3], [108,72,113,76]], review.grounded({"issues":[self.issue]}, (120,80))[0]["bbox_xyxy"])
        self.assertIn("single control", page_plan.draw_guidance({"page_type":"results","fields":[]}))
        self.assertNotIn("standings columns", page_plan.draw_guidance({"page_type":"shop","fields":[]}))

    def test_replays_the_same_draw_and_relabels_the_child_separately(self):
        report = self.diagnosis([self.issue])
        self.assertEqual("needs_review", review.attach_results_evidence(self.catalog, {
            **self.case,"review_status":"pass"})["review_status"])
        draw = self.enterContext(patch.object(review.gemini, "generate_from_reference_with_details",
                              return_value=(self.make_png("green"), {"model":"gemini-test"})))
        child = review.repair_once(self.catalog, self.case["id"], self.case["after_sha256"], report)
        replay = review.repair_once(self.catalog, self.case["id"], self.case["after_sha256"], report)
        self.assertEqual(replay["id"], child["id"])
        self.assertEqual(child["parent_case_id"], self.case["id"])
        self.assertEqual(child["objects"], [])
        self.assertEqual(child["generation"]["prompt"], self.case["generation"]["prompt"])
        self.assertEqual(child["reference_sha256"], self.case["reference_sha256"])
        self.assertEqual(draw.call_args.args[:2], (self.ref, "image/png"))
        self.assertIn(self.issue["correction"], draw.call_args.args[2])
        self.assertIn(review.KEEP_ONE_CONTROL, draw.call_args.args[2])
        self.assertEqual(review.REPAIR_RECIPE, child["generation"]["page_pixel_repair"]["recipe"])
        self.assertEqual(draw.call_args.kwargs["model"], "gemini-test")
        draw.assert_called_once()
        with self.assertRaises(RevisionConflict):
            review.repair_once(self.catalog, self.case["id"], self.case["after_sha256"], {**report,"issues":[]})
        with self.assertRaises(RevisionConflict):
            review.repair_once(self.catalog, self.case["id"], "stale", report)
        with self.assertRaises(ValueError):
            review.repair_once(self.catalog, child["id"], child["after_sha256"], report)

    def test_no_unguarded_draw_or_retry(self):
        report = self.diagnosis([])
        with self.assertRaises(ValueError):
            review.repair_once(self.catalog, self.case["id"], self.case["after_sha256"], report)

    def test_missing_response_cannot_purchase_a_second_draw(self):
        report = self.diagnosis([self.issue])
        with patch.object(review.gemini, "generate_from_reference_with_details", side_effect=OSError("timeout")) as draw:
            with self.assertRaises(OSError):
                review.repair_once(self.catalog, self.case["id"], self.case["after_sha256"], report)
            with self.assertRaises(RevisionConflict):
                review.repair_once(self.catalog, self.case["id"], self.case["after_sha256"], report)
            draw.assert_called_once()

    def test_retention_guidance_applies_only_to_duplicate_controls_and_new_purchases(self):
        gen = {"model_prompt":"Original recipe"}
        self.assertNotIn(review.KEEP_ONE_CONTROL,review._repair_prompt(gen, [self.issue],retain_one=False))
        other = {**self.issue,"kind":"spurious_chrome"}
        self.assertNotIn(review.KEEP_ONE_CONTROL,review._repair_prompt(gen,[other],retain_one=True))
