import base64
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image

from game_edit.catalog import Catalog


def png(color, *, mode="RGB", compress_level=6):
    output = BytesIO()
    Image.new(mode, (32, 24), color).save(output, "PNG", compress_level=compress_level)
    return output.getvalue()


def data_url(image):
    return "data:image/png;base64," + base64.b64encode(image).decode()


class ImportIsolationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.catalog = Catalog(self.root, self.root / "runs")
        self.cases = []

    def add_case(self, cid, group, split, before, after):
        row = {
            "id": cid,
            "title": cid,
            "scene_group": group,
            "group": "public",
            "split": split,
            "license": "fixture license",
            "before": f"{cid}-before.png",
            "after": f"{cid}-after.png",
        }
        (self.root / row["before"]).write_bytes(before)
        (self.root / row["after"]).write_bytes(after)
        self.cases.append(row)
        (self.root / "pairs.json").write_text(
            json.dumps({"version": 1, "cases": self.cases}), encoding="utf-8"
        )

    def import_pair(self, before, after):
        return self.catalog.import_pair(
            {
                "title": "import",
                "instruction": "edit",
                "before": data_url(before),
                "after": data_url(after),
            }
        )

    def test_each_side_keeps_all_matching_scene_and_split_constraints(self):
        self.add_case("dev-one", "forest", "dev", png("red"), png("green"))
        self.add_case("test-one", "lake", "test", png("blue"), png("yellow"))
        self.add_case("dev-two", "dock", "dev", png("black"), png("white"))
        for color in ("yellow", "white"):
            with (
                self.subTest(color=color),
                self.assertRaisesRegex(ValueError, "多个场景"),
            ):
                self.import_pair(png("red"), png(color))
        self.assertFalse(self.catalog.imports.exists())

    def test_one_frame_already_in_conflicting_groups_is_rejected(self):
        self.add_case("a", "forest", "dev", png("red"), png("green"))
        self.add_case("b", "forest", "test", png("blue"), png("red"))
        with self.assertRaisesRegex(ValueError, "多个场景"):
            self.import_pair(png("red"), png("orange"))

    def test_ambiguous_screenshot_can_be_edited_outside_benchmark_splits(self):
        self.add_case("a", "forest", "dev", png("red"), png("green"))
        self.add_case("b", "lake", "test", png("blue"), png("red"))
        source = self.catalog.import_screenshot({"title": "shot", "source_image": data_url(png("red"))})
        self.assertEqual(source["source_case_ids"], ["a", "b"])
        self.assertEqual(source["split"], "unassigned")
        self.assertFalse(source["has_object_reference"])
        edited = self.catalog.hud_edit({"case_id": source["id"], "x": 2, "y": 2, "width": 12, "hp": 75})
        self.assertEqual(edited["split"], "unassigned")
        with self.catalog.snapshot() as snap:
            rows = json.loads((snap / "pairs.json").read_text(encoding="utf-8"))["cases"]
        self.assertEqual({row["id"] for row in rows}, {"a", "b"})

    def test_single_image_lookup_matches_either_role_and_handles_unknown_input(self):
        self.add_case("a", "track", "test", png("red"), png("green"))
        self.assertEqual(self.catalog.known_origin((png("orange"),)), {})
        origin = self.catalog.known_origin((png("green", mode="RGBA"),))
        self.assertEqual((origin["scene_group"], origin["split"]), ("track", "test"))

    def test_equivalent_pixels_keep_all_source_ids_and_test_assignment(self):
        self.add_case("a", "track", "test", png("red", compress_level=0), png("green"))
        self.add_case("b", "track", "test", png("blue"), png("red"))
        row = self.import_pair(png("red", mode="RGBA", compress_level=9), png("orange"))
        self.assertEqual(
            (row["group"], row["scene_group"], row["split"]),
            ("public", "track", "test"),
        )
        self.assertEqual(row["source_case_ids"], ["a", "b"])
        self.assertEqual(row["license"], "fixture license")
        hud = self.catalog.hud_edit(
            {"case_id": row["id"], "x": 2, "y": 2, "width": 12, "hp": 60}
        )
        self.assertEqual(
            (hud["group"], hud["scene_group"], hud["split"]),
            ("public", "track", "test"),
        )

    def test_hidden_color_of_transparent_pixels_does_not_create_a_new_scene(self):
        self.add_case(
            "a", "track", "test", png((255, 0, 0, 0), mode="RGBA"), png("red")
        )
        row = self.import_pair(png((0, 255, 0, 0), mode="RGBA"), png("blue"))
        self.assertEqual((row["scene_group"], row["split"]), ("track", "test"))
