import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

from game_edit import hud_annotations
from game_edit.catalog import Catalog, RevisionConflict, digest
from game_edit.hud_glyph_edit import _png, repair
from game_edit.human_review import get_review


class HudGlyphEditTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        self.image = Image.new("RGBA", (130, 100), (38, 47, 54, 255))
        draw = ImageDraw.Draw(self.image)
        draw.rectangle((12, 70, 33, 94), fill=(167, 138, 52, 255))
        draw.line((18, 77, 26, 86), fill="#FAF9F5", width=3)
        self.image.putpixel((2, 2), (4, 14, 110, 0))
        self.raw = _png(self.image)
        self.case = self.catalog.save(self.raw, self.raw, {
            "title": "source", "source_kind": "model_edit", "objects": [
                {"id": "actor", "bbox_xyxy": [45, 20, 62, 50], "category": "person", "source": "human_local"},
                {"id": "maybe", "bbox_xyxy": [65, 20, 80, 34], "category": "HUD", "source": "vlm_estimate"},
                {"id": "occluded", "bbox_xyxy": [15, 73, 31, 90], "category": "number", "source": "human_local"},
                {"id": "orphan", "bbox_xyxy": [65, 58, 71, 69], "category": "HUD", "owner_id": "occluded"},
            ], "has_object_reference": True, "semantic_review": {"status": "pass"},
        })
        self.region = {"id": "slot_1", "kind": "squad_slot", "bbox_xyxy": [15, 73, 31, 91], "text": "1"}
        self.payload = {"case_id": self.case["id"], "after_sha256": self.case["after_sha256"],
                        "annotation_revision": None, "regions": [self.region]}

    def test_pixel_and_label_evidence_are_bound_to_child_and_preserved_pixels(self):
        saved = repair(self.catalog, self.payload)
        self.assertEqual(saved["parent_case_id"], self.case["id"])
        self.assertEqual(saved["parent_frame"], "after")
        self.assertEqual(saved["before_sha256"], self.case["after_sha256"])
        self.assertNotIn("semantic_review", saved)
        edit = saved["hud_glyph_edit"]
        self.assertEqual(edit["image_sha256"], saved["after_sha256"])
        self.assertEqual(edit["verification"]["outside_changed_pixels"], 0)
        self.assertEqual(edit["verification"]["text_readback"], "pending")
        self.assertEqual(saved["reference_object_ids"], ["actor", "glyph-slot_1"])
        self.assertEqual(set(x["id"] for x in saved["objects"]), {"actor", "maybe", "glyph-slot_1"})
        glyph = next(x for x in saved["objects"] if x["category"] == "hud_text")
        region = edit["regions"][0]
        self.assertEqual(region["color"], "#FAFAFA")
        self.assertEqual(glyph["bbox_xyxy"], region["ink_bbox_xyxy"])
        self.assertEqual(glyph["attributes"]["text"], "1")
        child = self.catalog.get(saved["id"])
        with Image.open(child.asset("after")) as after, Image.open(child.asset("mask")) as allowed:
            # Verify all channels, including hidden RGB in transparent pixels.
            diff = ImageChops.difference(after, self.image)
            diff.paste((0, 0, 0, 0), mask=allowed)
            self.assertIsNone(diff.getbbox(alpha_only=False))
            roi = region["bbox_xyxy"]
            self.assertEqual(digest(after.crop(roi).tobytes()), region["after_crop_rgba_sha256"])
            self.assertNotEqual(region["before_crop_rgba_sha256"], region["after_crop_rgba_sha256"])
        self.assertEqual(get_review(self.catalog, saved["id"])["status"], "pending")

    def test_hud_readings_across_frames_retain_only_disjoint_evidence_and_bind_new_hash(self):
        info = {"case_id": self.case["id"], "image_sha256": self.case["after_sha256"], "image_size": [130, 100],
                "model": "example", "fields": [{"key": "local_kills", "region": "top_right"},
                          {"key": "health", "region": "bottom_left"},
                          {"key": "alive_total", "region": None},
                          {"key": "ammo_clip", "bbox_xyxy": [37, 77, 41, 88], "region": "bottom_left"}]}
        with patch("game_edit.hud_glyph_edit.hud_annotations.with_saved", return_value={"hud_readings": info}):
            saved = repair(self.catalog, self.payload)
        hud = saved["hud_readings"]
        self.assertEqual([f["key"] for f in hud["fields"]], ["local_kills", "ammo_clip"])
        self.assertEqual((hud["case_id"], hud["image_sha256"]), (saved["id"], saved["after_sha256"]))
        self.assertEqual(hud["source"], "unchanged_pixels")
        self.assertEqual(hud_annotations.report_for(self.catalog, saved["id"]), hud)

    def test_identical_request_across_retry_and_race_saves_a_single_version(self):
        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(lambda _: repair(self.catalog, self.payload), range(2))
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(repair(self.catalog, self.payload)["after_sha256"], first["after_sha256"])
        self.assertEqual(len(self.catalog.entries()), 2)

    def test_conflicting_geometry_unknown_glyph_invisible_text_and_stale_source_do_not_commit(self):
        with self.assertRaises(RevisionConflict):
            repair(self.catalog, {**self.payload, "after_sha256": "0" * 64})
        with self.assertRaises(RevisionConflict):
            repair(self.catalog, {**self.payload, "annotation_revision": "newer"})
        for bad in ({"text": "９"}, {"text": ""}, {"text": "5"}, {"bbox_xyxy": [2, 5, 3, 7]},
                    {"bbox_xyxy": [0, 80, 150, 91]}, {"color": "undefined"},
                    {"text": "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "kind": "equipment_key"},
                    {"text": "0123456789", "kind": "hud_text", "bbox_xyxy": [10, 10, 18, 18]},
                    {"color": "#262F36", "bbox_xyxy": [70, 60, 82, 75]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                repair(self.catalog, {**self.payload, "regions": [{**self.region, **bad}]})
        with self.assertRaises(ValueError):
            repair(self.catalog, {**self.payload, "regions": [self.region, {**self.region, "id": "overlap"}]})
        self.assertEqual(len(self.catalog.entries()), 1)


if __name__ == "__main__":
    unittest.main()
