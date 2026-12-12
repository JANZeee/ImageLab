import base64
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from game_edit.gemini import GeminiError
from game_edit.review import DEFAULT_REVIEW_MODEL, review_edit
from game_edit.case_review import check_case, public_reviews
from game_edit.catalog import Catalog, default_dataset, digest
from game_edit.intent import edit_intent


def picture(fmt, color):
    stream = io.BytesIO()
    Image.new("RGB", (100, 60), color).save(stream, format=fmt)
    return stream.getvalue()


def report():
    return {
        "checks": {"intent_match": "pass", "scene_preserved": "pass"},
        "reasons": ["右侧角色头顶出现红色血条，原有角色位置保持一致。"],
        "annotations": [
            {"id": "hp", "category": "health_bar", "box_2d": [70, 655, 150, 889],
             "attributes": {"hp_percent": 65}, "owner_id": "character_2"},
            {"id": "character_2", "category": "character", "box_2d": [167, 600, 1000, 950],
             "attributes": {}},
        ],
    }


class ReviewTests(unittest.TestCase):
    def test_previous_geometry_pass_is_not_current_after_label_revision(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        catalog = Catalog(default_dataset(), root)
        case = {"id": "example", "before_sha256": "11" * 32, "after_sha256": "22" * 32,
                "source_kind": "layout_edit", "label_revision": "new"}
        folder = root / "semantic-reviews" / case["id"] / case["after_sha256"]
        folder.mkdir(parents=True)
        receipt = {"before_sha256": case["before_sha256"], "after_sha256": case["after_sha256"],
                   "status": "pass", "reasons": [], "checked_label_revision": "old"}
        (folder / "review.json").write_text(json.dumps(receipt), encoding="utf-8")
        view = public_reviews(catalog, case)
        self.assertEqual(view["review_status"], "needs_review")
        self.assertEqual(view["semantic_review"]["status"], "pass")
        self.assertFalse(view["semantic_review"]["geometry_labels_current"])

    def setUp(self):
        self.before = picture("JPEG", "gray")
        self.after = picture("PNG", "red")
        self.intent = "给右侧角色添加 65% 血条"
        mock = patch("game_edit.review.interact")
        self.addCleanup(mock.stop)
        self.request = mock.start()

    def review(self, body):
        self.request.return_value = [{"type": "text", "text": json.dumps(body, ensure_ascii=False)}]
        return review_edit(
            self.before, "image/jpeg", self.after, self.intent,
            api_key="offline-test", model=DEFAULT_REVIEW_MODEL,
        )

    def test_compares_original_and_final_in_order_and_labels_estimates(self):
        result = self.review(report())
        args = self.request.call_args.kwargs
        self.assertEqual(args["model"], DEFAULT_REVIEW_MODEL)
        images = [part for part in args["parts"] if part["type"] == "image"]
        self.assertEqual([p["mime_type"] for p in images], ["image/jpeg", "image/png"])
        self.assertEqual([base64.b64decode(p["data"]) for p in images], [self.before, self.after])
        self.assertIn(self.intent, args["parts"][0]["text"])
        self.assertEqual(args["response_format"]["mime_type"], "application/json")
        self.assertEqual((result["status"], result["image_size"]), ("pass", [100, 60]))
        self.assertEqual(result["annotations"][0]["owner_id"], "character_2")
        self.assertEqual(result["annotations"][0]["bbox_xyxy"], [65, 4, 89, 9])
        self.assertEqual(result["annotations"][0]["source"], "vlm_estimate")
        self.assertEqual(result["source"], "vlm_estimate")

    def test_uncertain_and_failed_judgments_survive_with_empty_annotations(self):
        body = report()
        body["annotations"] = []
        body["checks"]["intent_match"] = "needs_review"
        self.assertEqual(self.review(body)["status"], "needs_review")
        body["checks"]["scene_preserved"] = "fail"
        self.assertEqual(self.review(body)["status"], "fail")

    def test_invalid_reports_fail_validation(self):
        for changes in [{"reasons": []}, {"checks": {"intent_match": "pass"}},
                        {"checks": {"intent_match": True, "scene_preserved": "pass"}},
                        {"annotations": {}}, {"status": "pass"}]:
            with self.subTest(changes=changes), self.assertRaises(GeminiError):
                self.review(dict(report(), **changes))

    def test_rejects_out_of_bounds_boxes_bad_attributes_and_broken_links(self):
        for change in [{"box_2d": [0, 0, 1001, 60]}, {"box_2d": [1, 2, 1, 3]},
                       {"box_2d": [False, 1, 2, 3]}, {"attributes": {"hp_percent": 101}},
                       {"owner_id": "missing"}, {"owner_id": "hp"}, {"id": "character_2"}]:
            body = report()
            body["annotations"][0].update(change)
            with self.subTest(change=change), self.assertRaises(GeminiError):
                self.review(body)

    def test_reports_invalid_json_from_model(self):
        self.request.return_value = [{"type": "text", "text": "unparseable model output"}]
        with self.assertRaises(GeminiError):
            review_edit(
                self.before, "image/jpeg", self.after, self.intent,
                api_key="offline-test", model=DEFAULT_REVIEW_MODEL,
            )

    def test_registered_removal_pair_uses_same_coordinates_and_preserves_verdict_if_annotation_is_invalid(self):
        body = report()
        body["checks"]["intent_match"] = "fail"
        body["reasons"] = ["The distant accessory remains."]
        body["annotations"][0]["box_2d"] = [900, 200, 900, 500]
        self.request.return_value = [{"type": "text", "text": json.dumps(body)}]
        record = review_edit(self.before, "image/jpeg", self.after, "Remove the hat.",
                             api_key="fixture", model=DEFAULT_REVIEW_MODEL,
                             focus={"kind": "removal", "bbox_xyxy": [20, 15, 55, 59]})
        images = [base64.b64decode(p["data"]) for p in self.request.call_args.kwargs["parts"] if p["type"] == "image"]
        self.assertEqual(images[:2], [self.before, self.after])
        self.assertEqual(len(images), 4)
        for view, content in zip(record["registered_views"], images[2:], strict=True):
            self.assertEqual(view["sha256"], digest(content))
            self.assertEqual(view["bbox_xyxy"], [8, 3, 67, 60])
            self.assertEqual(view["size"], [236, 228])
        self.assertEqual(record["status"], "fail")
        self.assertEqual(record["reasons"], body["reasons"])
        self.assertEqual(record["annotations"], [])
        self.assertIn("annotation_issue", record)

    def test_native_review_binds_request_and_bytes_and_never_promotes_visual_failure(self):
        temp = self.enterContext(TemporaryDirectory())
        catalog = Catalog(default_dataset(), Path(temp))
        bar = catalog.hud_edit({"case_id": "game-dock-01", "frame": "after", "owner_id": "robot-1",
                                "hp": 18, "x": 442, "y": 214, "width": 104})
        case = edit_intent(catalog, {"case_id": bar["id"], "target_id": "robot-1",
                                   "instruction": "Set the selected character's health to 65%"})
        body = report()
        body["checks"]["intent_match"] = "fail"
        body["reasons"] = ["Wrong owner visible."]
        self.request.return_value = [{"type": "text", "text": json.dumps(body)}]
        receipt = check_case(catalog, case, "recheck")["semantic_recheck"]
        self.assertEqual(receipt["model_status"], receipt["status"])
        self.assertEqual(receipt["status"], "fail")
        self.assertEqual(receipt["model_reasons"], body["reasons"])
        self.assertEqual(receipt["annotations"], [])
        self.assertTrue(receipt["model_annotations"])
        self.assertEqual(receipt["annotation_scope_xyxy"], [442, 214, 546, 226])
        evidence = receipt["focus"]["pixel_evidence"]
        self.assertEqual(evidence["status"], "pass")
        self.assertEqual(evidence["after_sha256"], case["after_sha256"])
        self.assertEqual(evidence["observed_percent"], 65)
        self.assertEqual(check_case(catalog, case, "recheck")["semantic_recheck"], receipt)
        self.assertEqual(self.request.call_count, 1)

        # An altered request must neither reuse the receipt nor trust the stored measurements.
        pair = catalog.get(case["id"])
        metadata = pair.root / "case.json"
        data = json.loads(metadata.read_bytes())
        data["instruction"] = "Set the selected character's health to 95%"
        metadata.write_text(json.dumps(data), encoding="utf-8")
        stale = public_reviews(catalog, catalog.get(case["id"]).public())
        self.assertEqual(stale["review_status"], "needs_review")
        self.assertFalse(stale["semantic_recheck"]["request_current"])
        self.request.return_value = [{"type": "text", "text": json.dumps(report())}]
        revised = check_case(catalog, case, "recheck")["semantic_recheck"]
        self.assertEqual(revised["focus"]["pixel_evidence"]["status"], "unverified")
        self.assertEqual((revised["model_status"], revised["status"]), ("pass", "needs_review"))
        self.assertNotEqual(receipt["review_request_sha256"], revised["review_request_sha256"])
        archive = next((catalog.runs / "semantic-reviews").rglob(revised["previous_receipt"]))
        self.assertEqual(json.loads(archive.read_bytes()), receipt)

    def test_bright_but_wrong_new_texture_cannot_pass_an_otherwise_positive_review(self):
        catalog = Catalog(default_dataset(), Path(self.enterContext(TemporaryDirectory())))
        image = Image.new("RGB", (80, 22), "navy")
        box = [5, 6, 67, 14]
        image.paste("#858585", box)
        image.paste("#28241e", (6, 7, 66, 13))
        image.paste("#eeeeee", (6, 7, 42, 13))
        stream = io.BytesIO()
        image.save(stream, "PNG")
        before = stream.getvalue()
        source = catalog.save(before, before, {"title": "native HUD",
                              "objects": [{"id": "hp", "category": "health_bar", "bbox_xyxy": box, "attributes": {}}]})
        case = edit_intent(catalog, {"case_id": source["id"], "target_id": "hp",
                                    "instruction": "Increase the selected health bar to 95%"})
        pair = catalog.get(case["id"])
        with Image.open(pair.asset("after")) as frame:
            impure = frame.copy()
        impure.putpixel((44, 8), (226, 226, 226, 255))
        impure.save(pair.asset("after"), "PNG")
        sha = digest(pair.asset("after").read_bytes())
        data = pair.data
        data["after_sha256"] = sha
        data["verification"].update(after_sha256=sha, image_sha256=sha)
        (pair.root / "case.json").write_text(json.dumps(data), encoding="utf-8")
        self.request.return_value = [{"type": "text", "text": json.dumps(report())}]
        receipt = check_case(catalog, catalog.get(case["id"]).public(), "recheck")["semantic_recheck"]
        self.assertEqual((receipt["model_status"], receipt["status"]), ("pass", "needs_review"))
        self.assertEqual(receipt["focus"]["pixel_evidence"]["status"], "unverified")
        self.assertIn("纹理", receipt["focus"]["pixel_evidence"]["reason"])
        self.assertEqual(receipt["after_sha256"], sha)


if __name__ == "__main__":
    unittest.main()
