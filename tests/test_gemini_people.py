import base64
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops

from game_edit import gemini_people as vision
from game_edit.catalog import Catalog
from game_edit.gemini import GeminiError
from game_edit.people_annotations import annotate_people, public_with_people
from game_edit.removal import _png


def mask(label="selected_person", box=(200, 100, 800, 400)):
    top, left, bottom, right = box
    points = [(left, top), (right-1, top), (right-1, bottom-1), (left, bottom-1)]
    return {"label": label, "box_2d": list(box), "outline_xy": [{"x": x, "y": y} for x, y in points]}


class GeminiPeopleTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("game_edit.settings_store.read", return_value={}))
        self.key = self.enterContext(patch.object(vision, "gemini_key", return_value="fake"))
        self.api = self.enterContext(patch.object(vision.gemini, "interact"))
        self.image = Image.new("RGB", (40, 20), "blue")

    def answer(self, value):
        self.api.return_value = [{"type": "text", "text": json.dumps(value)}]

    def segmentation(self, items, status="none", point=(7, 5), subject_status="selected"):
        self.answer({"subject_status": subject_status, "shadow_status": status, "masks": items})
        return vision.segment_person(self.image, point)

    def test_masks_use_full_frame_polygons_and_preserve_model_identity(self):
        with patch.dict("os.environ", {"GEMINI_PLANNER_MODEL": "gemini-selected-planner"}):
            person, shadow, meta = self.segmentation(
                [mask("its_cast_shadow", (750, 250, 860, 730)), mask()], "clear")
        self.assertEqual(person.getbbox(), (4, 4, 16, 16))
        self.assertEqual(shadow.getbbox(), (10, 15, 30, 18))
        self.assertIsNone(ImageChops.multiply(person, shadow).getbbox())
        self.assertEqual(self.api.call_args.kwargs["model"], "gemini-selected-planner")
        self.assertEqual(meta["subject_model"], "gemini-selected-planner")
        self.assertEqual(meta["subject_method"], "gemini_normalized_polygon")
        self.assertNotIn("subject_weights_sha256", meta)
        self.assertEqual(self.api.call_args.kwargs["response_format"]["mime_type"], "application/json")
        self.assertEqual(self.api.call_count, 1)

    def test_wrong_subject_invalid_geometry_and_unreadable_mask_are_rejected(self):
        for layers, point in [
            ([], (6, 7)), ([mask()], (0, 4)), ([mask(), mask()], (6, 7)),
            ([mask("person")], (6, 7)), ([mask(box=(1001, 0, 1000, 100))], (6, 7)),
            ([mask(box=(0, 0, 1000, 1000))], (6, 7)),
        ]:
            with self.subTest(layers=layers, point=point), self.assertRaises(GeminiError):
                self.segmentation(layers, point=point)
        with self.assertRaises(GeminiError):
            self.segmentation([mask()], subject_status="ambiguous")

    def test_invalid_contour_uses_only_the_reported_click_covering_box_and_flags_review(self):
        invalid = {**mask(), "outline_xy": [{"x": True, "y": 6}] * 4}
        body, shadow, meta = self.segmentation([invalid], point=(6, 7))
        self.assertEqual(body.getbbox(), (4, 4, 16, 16))
        self.assertIsNone(shadow.getbbox())
        self.assertTrue(meta["needs_manual_refinement"])
        self.assertEqual(meta["subject_method"], "gemini_coarse_box")
        with self.assertRaises(GeminiError):
            self.segmentation([invalid], point=(0, 0))
        bad_shadow = {**mask("its_cast_shadow"), "outline_xy": []}
        body, shadow, meta = self.segmentation([mask(), bad_shadow], status="clear")
        self.assertFalse(meta["needs_manual_refinement"])
        self.assertEqual(meta["shadow_details"]["decision"], "invalid_shadow_outline")
        self.assertIsNone(shadow.getbbox())

    def test_ambiguous_overlapping_or_unrelated_shadows_are_omitted(self):
        for status, box in [("ambiguous", (700, 200, 900, 500)), ("none", (700, 200, 900, 500)),
                            ("clear", (200, 100, 800, 400)), ("clear", (100, 800, 500, 1000))]:
            with self.subTest(status=status, box=box):
                body, shadow, details = self.segmentation([mask(), mask("its_cast_shadow", box)], status)
                self.assertIsNotNone(body.getbbox())
                self.assertIsNone(shadow.getbbox())
                self.assertEqual(details["shadow_details"]["reported_status"], status)

    def test_detection_binds_normalized_geometry_to_oriented_input_without_inventing_scores(self):
        stream = BytesIO()
        exif = self.image.getexif()
        exif[274] = 6
        self.image.save(stream, "JPEG", exif=exif)
        self.answer({"people": [{"label": "person", "box_2d": [125, 50, 1000, 201]}]})
        result = vision.detect_people(stream.getvalue(), model="gemini-review-test")
        self.assertEqual(result, [{"category": "people", "bbox_xyxy": [1, 5, 5, 40]}])
        data = self.api.call_args.kwargs["parts"][1]["data"]
        with Image.open(BytesIO(base64.b64decode(data))) as sent:
            self.assertEqual(sent.size, (20, 40))
        person = {"label": "person", "box_2d": [0, 0, 1000, 1000]}
        for items in ([{**person, "label": "dog"}], [{**person, "box_2d": [0, False, 12, 14]}],
                      [{**person, "box_2d": [40, 10, 20, 100]}], [person, person]):
            self.answer({"people": items})
            with self.subTest(items=items), self.assertRaises(GeminiError):
                vision.detect_people(stream.getvalue(), model="gemini-review-test")
        self.answer({"people": []})
        self.assertEqual(vision.detect_people(stream.getvalue(), model="gemini-review-test"), [])

    def test_missing_key_and_invalid_responses_do_not_fall_back_to_local_models(self):
        self.key.return_value = ""
        with self.assertRaisesRegex(GeminiError, "Key"):
            vision.detect_people(_png(self.image), model="gemini-review-test")
        self.api.assert_not_called()
        self.key.return_value = "fake"
        for blocks in ([], [{"type": "text", "text": "oops"}], [{"type": "text", "text": "{}"}]):
            self.api.return_value = blocks
            with self.assertRaises(GeminiError):
                vision.detect_people(_png(self.image), model="gemini-review-test")

    def test_historical_reports_remain_readable_and_model_changes_get_independent_bundles(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
        catalog = Catalog(root, root / "runs")
        raw = _png(self.image)
        case = catalog.save(raw, raw, {"has_object_reference": False, "title": "test", "group": "game",
                                       "split": "test", "scene_group": "scene"})
        pair = catalog.get(case["id"])
        old_model = "opencv-zoo-yolox-s-2022nov-people-v1"
        history = catalog.runs / "detections" / old_model / case["id"] / case["after_sha256"]
        history.mkdir(parents=True)
        historical = {"model": old_model, "image_sha256": case["after_sha256"],
                      "objects": [{"score": 0.123}]}
        (history / "annotations.json").write_text(json.dumps(historical), encoding="utf-8")
        self.assertEqual(public_with_people(catalog, pair)["people_detection"], historical)
        self.answer({"people": []})
        for i, model in enumerate(("gemini-first", "gemini-second", "gemini-first")):
            with patch.dict("os.environ", {"GEMINI_REVIEW_MODEL": model}):
                result = annotate_people(catalog, {"case_id": case["id"]})
                self.assertEqual(result["people_detection"]["model"], model)
                self.assertFalse(result["has_object_reference"])
                self.assertEqual(self.api.call_count, min(i + 1, 2))
        self.assertEqual(json.loads((history / "annotations.json").read_bytes()), historical)
