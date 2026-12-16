import base64
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops

from game_edit.catalog import Catalog, RevisionConflict
from game_edit.point_removal import propose
from game_edit.removal import _png, remove_object


class PointRemovalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        source = _png(Image.new("RGB", (30, 22), "#923183"))
        self.case = self.catalog.save(
            source,
            source,
            {"title": "test", "group": "game", "split": "test", "scene_group": "test"},
        )
        self.req = {"frame": "before", "case_id": self.case["id"], "point_xy": [12, 8]}
        self.body = Image.new("L", (30, 22))
        self.body.paste(255, (9, 4, 17, 18))
        self.shadow = Image.new("L", self.body.size)
        self.shadow.paste(255, (4, 16, 13, 20))

    def preview(self):
        with (
            patch(
                "game_edit.point_removal.segment_person",
                return_value=(self.body, self.shadow, {
                    "provider": "gemini", "subject_model": "gemini-test",
                    "shadow_method": "gemini_segmentation", "shadow_details": {},
                }),
            ),
            patch("game_edit.gemini.edit_with_mask_reference") as paint,
        ):
            value = propose(self.catalog, self.req)
            paint.assert_not_called()
        return value

    def confirm(self, proposal, selected, include_shadow=True, **overrides):
        data = {k: proposal[k] for k in ("proposal_id", "point_xy", "source_sha256")}
        img = "data:image/png;base64," + base64.b64encode(_png(selected)).decode(
            "ascii"
        )
        request = {
            **self.req,
            "provider": "gemini", "mask_image": img,
            "point_selection": {**data, "include_shadow": include_shadow},
            **overrides,
        }
        with patch(
            "game_edit.gemini.edit_with_mask_reference",
            return_value=(_png(Image.new("RGB", (1024, 1024), "gray")), {}),
        ):
            return remove_object(self.catalog, request, api_key="test-key", model="gemini-test")

    def test_preview_disjoint_and_read_only(self):
        proposal = self.preview()
        self.assertEqual(len(self.catalog.entries()), 1)
        first, second = [
            Image.open(BytesIO(base64.b64decode(proposal[k].split(",")[1]))).convert(
                "L"
            )
            for k in ("subject_mask", "shadow_mask")
        ]
        self.assertFalse(ImageChops.multiply(first, second).getbbox())
        self.assertEqual(first.histogram()[255], proposal["subject_pixels"])
        self.assertEqual(second.histogram()[255], proposal["shadow_pixels"])
        with self.assertRaises(ValueError):
            propose(self.catalog, {**self.req, "point_xy": [30, 0]})
        with self.assertRaises(ValueError):
            propose(self.catalog, {**self.req, "point_xy": [True, 6]})

    def test_preview_forwards_the_operators_equipment_description(self):
        instruction = "Remove the person and their backpack, keep the overhead marker."
        with patch("game_edit.point_removal.segment_person", return_value=(self.body, self.shadow, {})) as segment:
            proposal = propose(self.catalog, {**self.req, "instruction": instruction})
            self.assertEqual(segment.call_args.kwargs, {"instruction": instruction})
            self.assertEqual(proposal["selection_instruction"], instruction)
            with self.assertRaises(ValueError):
                propose(self.catalog, {**self.req, "instruction": ["backpack"]})
            self.assertEqual(segment.call_count, 1)

    def test_optional_contact_shadow_is_in_preview_and_never_reapplied_on_confirm(self):
        refined = ImageChops.subtract(self.shadow, self.body)
        refined.paste(255, (17, 17, 20, 19))
        with patch("game_edit.point_removal.refine_contact_shadow", return_value=refined) as refine:
            proposal = self.preview()
            self.assertEqual(proposal["contact_shadow_added_pixels"], 6)
            combined = ImageChops.lighter(self.body, refined)
            cases = [(combined, True, False), (self.body, False, False),
                     (ImageChops.lighter(self.body, self.shadow), True, True)]
            for mask, include, adjusted in cases:
                saved = self.confirm(proposal, mask, include)
                self.assertEqual(saved["pixel_checks"]["allowed_pixels"], mask.histogram()[255])
                self.assertEqual(saved["pixel_checks"]["outside_changed_pixels"], 0)
                receipt = saved["removal"]["geometry"]["point_selection"]
                self.assertEqual(receipt["adjusted"], adjusted)
            refine.assert_called_once()

    def test_confirm_uses_edited_mask_and_detects_changes_independent_of_client(self):
        p = self.preview()
        for selection, include, edited in (
            (self.body, False, False),
            (ImageChops.lighter(self.body, self.shadow), True, False),
            (self.body, True, True),
        ):
            with self.subTest(include=include, edited=edited):
                case = self.confirm(p, selection, include)
                result = case["removal"]["geometry"]["point_selection"]
                self.assertEqual(result["adjusted"], edited)
                self.assertEqual(result["include_shadow"], include)
                self.assertEqual(
                    case["pixel_checks"]["allowed_pixels"], selection.histogram()[255]
                )
                self.assertEqual(case["pixel_checks"]["outside_changed_pixels"], 0)

    def test_receipt_bound_to_frame_image_and_session(self):
        p = self.preview()
        for invalid in (
            {"source_sha256": "x"},
            {"proposal_id": "missing"},
            {"point_xy": [1, 2]},
        ):
            with self.assertRaises(RevisionConflict):
                self.confirm({**p, **invalid}, self.body)
        with self.assertRaises(RevisionConflict):
            self.confirm(p, self.body, frame="after")
        self.assertEqual(len(self.catalog.entries()), 1)
