import json
import unittest
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw

from game_edit.bar_pixels import edit_bar_pixels, find_known_bars, verify_bar_pixels
from game_edit.catalog import default_dataset
from game_edit.demo import DEMO_INTENT, demo_edit, demo_source


def png(image, **options):
    stream = BytesIO()
    image.save(stream, "PNG", **options)
    return stream.getvalue()


class BarPixelsTests(unittest.TestCase):
    def test_rally_update_matches_frozen_source_and_target_for_every_update_pair(self):
        data = default_dataset() / "packs" / "stunt-rally"
        if not (data / "pairs.json").is_file():
            self.skipTest("Requires the optional Stunt Rally fixture pack")
        cases = json.loads((data / "pairs.json").read_bytes())["cases"]
        cases = [case for case in cases if case["task_scope"] == "energy_update"]
        self.assertGreater(len(cases), 0)
        for case in cases:
            with self.subTest(case=case["id"]):
                obj = case["objects"][0]
                box, hp = obj["bbox_xyxy"], obj["attributes"]["percent"]
                before = (data / case["before"]).read_bytes()
                self.assertEqual(
                    find_known_bars(before),
                    [
                        {
                            "bbox_xyxy": box,
                            "kind": "energy",
                            "style": "stunt_rally_energy",
                        }
                    ],
                )
                result = edit_bar_pixels(before, box, hp)
                expected = Image.open(data / case["after"]).convert("RGBA")
                actual = Image.open(BytesIO(result.after_png)).convert("RGBA")
                self.assertEqual(actual.tobytes(), expected.tobytes())
                evidence = result.verification
                self.assertEqual(evidence["style"], "stunt_rally_energy")
                self.assertEqual(evidence["bbox_xyxy"], box)
                self.assertNotEqual(evidence["changed_bbox_xyxy"], box)
                self.assertTrue(evidence["outside_fill_unchanged"])
                l, t, r, b = evidence["fill_bbox_xyxy"]
                mask = Image.open(BytesIO(result.mask_png))
                self.assertEqual(mask.getbbox(), (l, t, r, b))
                self.assertEqual(mask.histogram()[255], (r - l) * (b - t))
                self.assertLessEqual(
                    abs(evidence["observed_percent"] - hp),
                    evidence["percent_per_pixel"] / 2 + 1e-10,
                )
                self.assertEqual(
                    edit_bar_pixels(result.after_png, box, hp).verification[
                        "changed_bbox_xyxy"
                    ],
                    None,
                )

    def test_local_short_track_empty_full_and_pixel_quantization(self):
        # Eight-pixel local bars only have four columns in their track.
        image = Image.new("RGBA", (20, 20))
        draw = ImageDraw.Draw(image)
        draw.rectangle((4, 5, 11, 10), fill="#101918")
        draw.rectangle((6, 7, 9, 8), fill="#45504c")
        box = [4, 5, 12, 11]
        zero = edit_bar_pixels(png(image), box, 0)
        self.assertIsNone(zero.verification["changed_bbox_xyxy"])
        full = edit_bar_pixels(zero.after_png, box, 100)
        self.assertEqual(full.verification["filled_pixels"], 4)
        self.assertEqual(full.verification["changed_bbox_xyxy"], [6, 7, 10, 9])
        partial = edit_bar_pixels(full.after_png, box, 65)
        self.assertEqual(partial.verification["observed_percent"], 75)
        self.assertEqual(partial.verification["requested_percent"], 65)
        same = edit_bar_pixels(partial.after_png, box, 70)
        self.assertIsNone(same.verification["changed_bbox_xyxy"])
        back = edit_bar_pixels(same.after_png, box, 0)
        self.assertEqual(Image.open(BytesIO(back.after_png)).tobytes(), image.tobytes())

    def test_hud_with_printed_numeric_readout_is_rejected_as_a_different_style(self):
        root = default_dataset()
        case = next(
            c
            for c in json.loads((root / "pairs.json").read_bytes())["cases"]
            if c["id"] == "game-apex-03"
        )
        with self.assertRaisesRegex(ValueError, "无法识别"):
            edit_bar_pixels(
                (root / case["after"]).read_bytes(), case["objects"][0]["bbox_xyxy"], 65
            )

    def test_outlined_white_gauge_extends_only_existing_native_texture(self):
        source = Image.new("RGB", (80, 22), "#424951")
        box = [5, 6, 67, 14]
        source.paste("#858585", box)
        source.paste("#28241e", (6, 7, 66, 13))
        for x in range(6, 42):
            for y in range(7, 13):
                level = 218 + (x + y) % 30
                source.putpixel((x, y), (level, level, level))
        before = png(source)
        edited = edit_bar_pixels(before, box, 95)
        evidence = edited.verification
        self.assertEqual(evidence["style"], "outlined_white_track")
        self.assertEqual(evidence["previous_filled_pixels"], 36)
        self.assertEqual(evidence["filled_pixels"], 57)
        self.assertEqual(evidence["changed_bbox_xyxy"], [42, 7, 63, 13])
        actual = Image.open(BytesIO(edited.after_png)).convert("RGB")
        self.assertEqual(actual.getpixel((42, 12)), source.getpixel((41, 12)))
        self.assertEqual(actual.getpixel((62, 8)), source.getpixel((21, 8)))
        self.assertIsNone(edit_bar_pixels(edited.after_png, box, 95).verification["changed_bbox_xyxy"])
        impure = actual.copy()
        impure.putpixel((42, 12), (245, 245, 245))
        with self.assertRaisesRegex(ValueError, "纹理"):
            verify_bar_pixels(before, png(impure), box, 95)
        # An opaque fill has hidden the original dark background; a contraction
        # needs a different tool. An occluded/segmented bar is also ineligible.
        with self.assertRaises(ValueError):
            edit_bar_pixels(before, box, 40)
        source.putpixel((24, 8), (0, 0, 0))
        with self.assertRaises(ValueError):
            edit_bar_pixels(png(source), box, 95)
        # A still-bright mutation in the original fill must fail verification.
        actual.putpixel((10, 8), (225, 225, 225))
        with self.assertRaises(ValueError):
            verify_bar_pixels(before, png(actual), box, 95)

    def test_discovery_returns_all_valid_bars_and_ignores_occluded_colour_lookalikes(
        self,
    ):
        image = Image.new("RGBA", (72, 36), "navy")
        draw = ImageDraw.Draw(image)
        left, right, broken = (0, 0), (58, 30), (20, 18)
        for x, y in (left, right, broken):
            draw.rectangle((x, y, x + 13, y + 5), fill="#101918")
            draw.rectangle(
                (x + 2, y + 2, x + 11, y + 3),
                fill="#45504c" if (x, y) == left else "#a3ff49",
            )
        draw.point((28, 21), "white")
        draw.rectangle((20, 5, 40, 7), fill="#a3ff49")
        self.assertEqual(
            find_known_bars(png(image)),
            [
                {"bbox_xyxy": [0, 0, 14, 6], "kind": "health", "style": "framelab_hud"},
                {
                    "bbox_xyxy": [58, 30, 72, 36],
                    "kind": "health",
                    "style": "framelab_hud",
                },
            ],
        )
        demo = demo_edit(demo_source(), "image/png", DEMO_INTENT)
        self.assertEqual(
            find_known_bars(demo),
            [
                {
                    "bbox_xyxy": [268, 167, 372, 179],
                    "kind": "health",
                    "style": "demo_hud",
                }
            ],
        )

    def test_discovery_abstains_on_excessive_false_candidates_or_larger_canvas(self):
        # Tiny repeated red-channel runs are hard negatives for the cheap prefilter.
        top = (bytes((16, 1, 1)) * 3 + bytes(3)) * 256
        middle = (bytes((69, 1, 1)) * 3 + bytes(3)) * 256
        blank = bytes(len(top))
        crowded = Image.frombytes(
            "RGB", (1024, 640), (top + blank + middle + blank) * 160
        )
        with self.assertRaisesRegex(ValueError, "纹理过多"):
            find_known_bars(png(crowded))
        with self.assertRaisesRegex(ValueError, "1600 万像素"):
            find_known_bars(png(Image.new("L", (4001, 4000))))

    def test_normalizes_display_orientation_and_supports_robot_demo(self):
        frame = demo_edit(demo_source(), "image/png", DEMO_INTENT)
        source = Image.open(BytesIO(frame))
        stored = source.transpose(Image.Transpose.ROTATE_90)
        exif = Image.Exif()
        exif[274] = 6
        result = edit_bar_pixels(png(stored, exif=exif), [268, 167, 372, 179], 0)
        actual = Image.open(BytesIO(result.after_png))
        self.assertEqual(actual.size, source.size)
        self.assertEqual(result.verification["previous_filled_pixels"], 65)
        self.assertEqual(result.verification["observed_percent"], 0)
        again = edit_bar_pixels(result.after_png, [268, 167, 372, 179], 65)
        self.assertIsNone(
            ImageChops.difference(source, Image.open(BytesIO(again.after_png))).getbbox(
                alpha_only=False
            )
        )

    def test_rejects_bad_boxes_broken_frame_occlusion_and_tampered_result(self):
        before = demo_edit(demo_source(), "image/png", DEMO_INTENT)
        box = [268, 167, 372, 179]
        for bad in (
            [267, 167, 371, 179],
            [269, 167, 372, 179],
            [-1, 1, 5, 5],
            [1, True, 8, 9],
        ):
            with self.subTest(box=bad), self.assertRaises(ValueError):
                edit_bar_pixels(before, bad, 10)
        for hp in (-1, 101, 1.2, True):
            with self.subTest(hp=hp), self.assertRaises(ValueError):
                edit_bar_pixels(before, box, hp)
        result = edit_bar_pixels(before, box, 55)
        for point in [(269, 167), (300, 170), (15, 16)]:
            with self.subTest(point=point):
                broken = Image.open(BytesIO(result.after_png))
                broken.putpixel(point, (204, 16, 37, 255))
                with self.assertRaises(ValueError):
                    verify_bar_pixels(before, png(broken), box, 55)
        with self.assertRaises(ValueError):
            verify_bar_pixels(before, result.after_png, box, 66)
