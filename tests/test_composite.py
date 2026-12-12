import base64
import hashlib
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops

from game_edit.catalog import Catalog
from game_edit.composite import compose_asset, plan_composite


def png(img, **options):
    stream = BytesIO()
    img.save(stream, format="PNG", **options)
    return stream.getvalue()


def url(blob):
    return "data:image/png;base64," + base64.b64encode(blob).decode()


class CompositeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)
        (path / "pairs.json").write_text(json.dumps({"version": 1, "cases": []}))
        self.catalog = Catalog(path, path / "runs")
        self.before = Image.new("RGB", (12, 10), (60, 40, 20))
        self.sprite = Image.new("RGBA", (5, 4))
        self.sprite.putpixel((1, 1), (220, 140, 100, 128))
        self.sprite.putpixel((3, 2), (220, 140, 100, 255))
        self.asset = png(self.sprite)
        self.req = {
            "frame": "upload",
            "source_image": url(png(self.before)),
            "category": "vehicle",
            "asset_image": url(self.asset),
            "x": 2,
            "y": 3,
            "width": 5,
        }

    def submit(self, **overrides):
        return compose_asset(self.catalog, {**self.req, **overrides})

    def test_soft_alpha_reference_matches_placement_and_protected_pixels(self):
        result = self.submit()
        pair = self.catalog.get(result["id"])
        obj = result["objects"][0]
        self.assertEqual(obj["bbox_xyxy"], [3, 4, 6, 6])
        self.assertEqual(result["target_ids"], [obj["id"]])
        self.assertEqual(obj["category"], "vehicle")
        self.assertEqual(result["annotation_source"], "asset_alpha")
        self.assertEqual(pair.asset("asset").read_bytes(), self.asset)
        self.assertEqual(result["asset_sha256"], hashlib.sha256(self.asset).hexdigest())
        self.assertEqual(result["placement"]["asset_display_size"], [5, 4])
        with (
            Image.open(pair.asset("mask")) as support,
            Image.open(pair.asset("alpha")) as matte,
            Image.open(pair.asset("after")) as after,
        ):
            self.assertEqual(matte.getpixel((3, 4)), 128)
            self.assertEqual(matte.getpixel((5, 5)), 255)
            self.assertEqual(support.histogram()[255], 2)
            self.assertEqual(support.getbbox(), tuple(obj["bbox_xyxy"]))
            self.assertEqual(after.getpixel((3, 4)), (140, 90, 60, 255))
            for y in range(after.height):
                for x in range(after.width):
                    if not support.getpixel((x, y)):
                        self.assertEqual(
                            after.getpixel((x, y))[:3], self.before.getpixel((x, y))
                        )
        child = self.submit(frame="after", case_id=pair.data["id"], x=5)
        self.assertEqual(child["parent_frame"], "after")
        self.assertEqual(child["scene_group"], result["scene_group"])

    def test_scale_and_exif_apply_to_sprite_and_source_before_half_open_boxes(self):
        # EXIF 6 rotates the stored frame and sprite 90 degrees clockwise for display.
        exif = Image.Exif()
        exif[274] = 6
        source = url(png(self.before, exif=exif))
        sprite = url(png(self.sprite, exif=exif))
        result = self.submit(source_image=source, asset_image=sprite, width=8, x=2, y=1)
        self.assertEqual((result["width"], result["height"]), (10, 12))
        self.assertEqual(result["placement"]["asset_display_size"], [4, 5])
        self.assertEqual(result["placement"]["height"], 10)
        with Image.open(self.catalog.get(result["id"]).asset("alpha")) as alpha:
            expected = self.sprite.transpose(Image.Transpose.ROTATE_270).resize(
                (8, 10), Image.Resampling.LANCZOS
            )
            placed = Image.new("L", (10, 12))
            placed.paste(expected.getchannel("A"), (2, 1))
            self.assertIsNone(ImageChops.difference(alpha, placed).getbbox())
            self.assertEqual(list(placed.getbbox()), result["objects"][0]["bbox_xyxy"])

    def test_rejects_invalid_geometry_files_animation_and_invisible_placement(self):
        identical = Image.new("RGBA", (5, 4), (*self.before.getpixel((0, 0)), 128))
        apng = png(self.sprite, save_all=True, append_images=[identical], duration=100)
        invalid = [
            {"x": -1},
            {"width": False},
            {"width": 0},
            {"width": 13},
            {"y": 7},
            {"category": " "},
            {"asset_image": url(png(identical))},
            {"asset_image": url(png(Image.new("RGBA", (3, 3))))},
            {"asset_image": url(png(self.before))},
            {"asset_image": url(b"broken")},
            {"asset_image": url(apng)},
            {"asset_image": "data:image/jpeg;base64,YQ=="},
        ]
        for changes in invalid:
            with self.subTest(changes=list(changes)), self.assertRaises(ValueError):
                self.submit(**changes)
        with patch("game_edit.composite.MAX_UPLOAD", 4), self.assertRaises(ValueError):
            self.submit()
        with patch("game_edit.composite.MAX_PIXELS", 5), self.assertRaises(ValueError):
            self.submit()
        self.assertFalse(self.catalog.entries())

    def test_intent_uses_real_sizes_and_exports_pixel_aligned_alpha_and_verbatim_instruction(
        self,
    ):
        data = {k: v for k, v in self.req.items() if k not in ("x", "y")}
        instruction = "把上传的车辆素材放在右侧。"
        published = compose_asset(
            self.catalog,
            {
                **data,
                "instruction": instruction,
                "canvas_size": [800, 800],
                "asset_size": [100, 100],
            },
        )
        preview = plan_composite(
            {
                "instruction": instruction,
                "category": "vehicle",
                "width": 5,
                "canvas_size": [12, 10],
                "asset_size": [5, 4],
            }
        )
        self.assertEqual(published["instruction"], instruction)
        self.assertEqual(published["layout_plan"], preview)
        self.assertEqual((preview["x"], preview["y"]), (7, 3))
        self.assertEqual(published["objects"][0]["bbox_xyxy"], [8, 4, 11, 6])
        pair = self.catalog.get(published["id"])
        with Image.open(pair.asset("alpha")) as alpha:
            self.assertEqual(alpha.getbbox(), (8, 4, 11, 6))
        child = compose_asset(
            self.catalog,
            {
                **data,
                "frame": "after",
                "case_id": published["id"],
                "instruction": "将素材放到左上角",
            },
        )
        self.assertEqual(child["target_ids"], ["inserted-2"])
        self.assertEqual(
            {o["id"] for o in child["objects"]}, {"inserted-1", "inserted-2"}
        )

    def test_english_commands_share_placement_geometry_and_category_validation(self):
        req = {"canvas_size": [100, 60], "asset_size": [10, 10], "width": 20, "category": "vehicle"}
        for en, zh in (("Place the uploaded vehicle on the right", "把上传的车辆素材放在右侧"),
                       ("Put the asset in the top-left corner", "将素材放到左上角")):
            self.assertEqual(plan_composite({**req, "instruction": en}), plan_composite({**req, "instruction": zh}))
        with self.assertRaises(ValueError):
            plan_composite({**req, "instruction": "Place the robot on the right"})

    def test_placement_plan_rejects_ambiguous_relative_and_conflicting_inputs(self):
        request = {
            "canvas_size": [64, 40],
            "asset_size": [11, 9],
            "width": 11,
            "category": "vehicle",
        }
        for raw, expected in [
            ("请把汽车素材放在画面的左下角", (3, 29)),
            ("将素材放置在右上方", (50, 2)),
            ("把上传的车辆放在正中央", (26, 15)),
            ("把素材放在上方", (26, 2)),
        ]:
            with self.subTest(raw=raw):
                plan = plan_composite({**request, "instruction": raw})
                self.assertEqual((plan["x"], plan["y"]), expected)
        for raw in [
            "把车辆素材放在右侧或左侧",
            "把机器人素材放在右侧",
            "把车辆素材放在车的右侧",
            "把上传的车辆素材放在右侧，再旋转",
            "不要把车辆素材放在右侧",
            "向左移动",
        ]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                plan_composite({**request, "instruction": raw})
        with self.assertRaisesRegex(ValueError, "同时"):
            self.submit(instruction="把车辆素材放在右侧")
        with self.assertRaisesRegex(ValueError, "占满"):
            plan_composite(
                {**request, "canvas_size": [11, 10], "instruction": "把素材放在右侧"}
            )
