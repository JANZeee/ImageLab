import hashlib
import json
import unittest
from pathlib import Path

from PIL import Image, ImageChops

DATA = Path(__file__).resolve().parents[1] / "datasets"


class PairedCorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = json.loads((DATA / "pairs.json").read_text(encoding="utf-8"))[
            "cases"
        ]

    def test_hashes_sizes_and_split_groups(self):
        ids = set()
        group_splits = {}
        for case in self.cases:
            with self.subTest(case=case["id"]):
                self.assertNotIn(case["id"], ids)
                ids.add(case["id"])
                self.assertEqual(
                    group_splits.setdefault(case["scene_group"], case["split"]),
                    case["split"],
                )
                for field in ("before", "after", "mask"):
                    path = (DATA / case[field]).resolve()
                    self.assertTrue(path.is_relative_to(DATA))
                    self.assertEqual(
                        hashlib.sha256(path.read_bytes()).hexdigest(),
                        case[field + "_sha256"],
                    )
                    with Image.open(path) as im:
                        self.assertEqual(im.size, (case["width"], case["height"]))
                        im.load()
                self.assertNotEqual(case["before_sha256"], case["after_sha256"])

    def test_game_changes_respect_predeclared_masks_and_instances(self):
        for c in (entry for entry in self.cases if entry["group"] == "game"):
            with (
                self.subTest(case=c["id"]),
                Image.open(DATA / c["before"]) as before,
                Image.open(DATA / c["after"]) as after,
                Image.open(DATA / c["mask"]) as mask,
            ):
                self.assertTrue(c["has_object_reference"])
                self.assertEqual(c["mask_evidence"], "predeclared_region")
                self.assertEqual(c["target_ids"], [obj["id"] for obj in c["objects"]])
                pixels = ImageChops.difference(
                    before.convert("RGB"), after.convert("RGB")
                )
                protected = Image.composite(Image.new("RGB", before.size), pixels, mask)
                self.assertIsNone(protected.getbbox())
                for obj in c["objects"]:
                    x0, y0, x1, y1 = obj["bbox_xyxy"]
                    self.assertTrue(
                        0 <= x0 < x1 <= before.width and 0 <= y0 < y1 <= before.height
                    )
                    self.assertIsNotNone(pixels.crop((x0, y0, x1, y1)).getbbox())
                    self.assertEqual(
                        mask.crop((x0, y0, x1, y1)).getextrema(), (255, 255)
                    )
                if c["task_scope"] == "multi_instance_stress":
                    self.assertEqual(len(c["objects"]), 2)
                    a, b = (o["bbox_xyxy"] for o in c["objects"])
                    self.assertLess(a[2], b[0])
                    self.assertEqual(
                        mask.getpixel(((a[2] + b[0]) // 2, (a[1] + a[3]) // 2)), 0
                    )

    def test_public_references_are_labeled_and_independent(self):
        public = [entry for entry in self.cases if entry["group"] == "public"]
        for c in public:
            self.assertFalse(c["has_object_reference"])
            self.assertEqual(c["objects"], [])
            self.assertEqual(c["turn_index"], 1)
            self.assertEqual(c["upstream_split"], c["split"])
            self.assertEqual(len(c["upstream_asset_sha256"]), 3)
        self.assertEqual(len(public), len({entry["coco_id"] for entry in public}))
