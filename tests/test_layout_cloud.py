import base64
import json
import os
import tempfile
import unittest
from email.message import Message
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.response import addinfourl

from PIL import Image, ImageDraw

from game_edit import gemini, layout_cloud
from game_edit.catalog import digest


def png(image):
    stream = BytesIO()
    image.save(stream, "PNG")
    return stream.getvalue()


def sheet_with_people(count):
    sheet = Image.new("RGBA", (50 * count, 70))
    draw = ImageDraw.Draw(sheet)
    for index in range(count):
        x = 25 + index * 50
        color = (20 + index * 30, 80, 125, 255)
        draw.ellipse((x - 4, 5, x + 4, 14), fill=color)
        draw.polygon([(x - 6, 14), (x + 6, 14), (x + 9, 45),
                      (x + 5, 64), (x + 2, 64), (x, 47),
                      (x - 3, 64), (x - 6, 64)], fill=color)
        draw.point((x + 5, 10), fill=(*color[:3], 64))
    return sheet


class CloudSpriteTests(unittest.TestCase):
    def test_tiny_faint_isolated_corner_band_is_not_a_second_person(self):
        sheet = sheet_with_people(1)
        clean = layout_cloud.split_layout_sheet(png(sheet), ["courier"])
        ImageDraw.Draw(sheet).rectangle((47, 67, 49, 69), fill=(255, 0, 241, 58))
        actual = layout_cloud.split_layout_sheet(png(sheet), ["courier"])
        self.assertEqual(actual, clean)

    def setUp(self):
        settings = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": settings}))
        self.source = png(Image.new("RGB", (320, 100), "#425758"))
        self.transport = self.enterContext(patch("urllib.request.HTTPSHandler.https_open"))

    def plan(self, count):
        return {
            "source_sha256": digest(self.source), "canvas_size": [320, 100], "instruction": "道路旁观赛",
            "objects": [{"category": "people", "id": f"spectator-{i}",
                         "bbox_xyxy": [i * 45, 20, i * 45 + 25, 80], "description": f"球迷 {i}"}
                        for i in range(count)],
        }

    def response(self, image, status=200):
        inline = {"mimeType": "image/png", "data": base64.b64encode(png(image)).decode()}
        data = json.dumps({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"inlineData": inline}]}}]}).encode()
        response = addinfourl(BytesIO(data), Message(), "https://generativelanguage.googleapis.com", status)
        response.msg = "fixture"
        self.transport.return_value = response

    def generate(self, plan, **options):
        return layout_cloud.generate_layout_sprites(
            self.source, plan, api_key="test-token", model="gemini-test-image", **options)

    def test_one_source_conditioned_request_returns_ordered_transparent_pngs(self):
        for count in (1, 2, 6):
            with self.subTest(count=count):
                self.transport.reset_mock()
                self.response(sheet_with_people(count))
                plan = self.plan(count)
                sprites = self.generate(plan)
                self.transport.assert_called_once()
                request = self.transport.call_args.args[0]
                self.assertEqual(request.full_url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-test-image:generateContent")
                body = json.loads(request.data)
                parts = body["contents"][0]["parts"]
                inputs = [p["inlineData"] for p in parts if "inlineData" in p]
                self.assertEqual(len(inputs), 1)
                self.assertEqual(inputs[0]["mimeType"], "image/png")
                self.assertEqual(base64.b64decode(inputs[0]["data"]), self.source)
                self.assertEqual(body["generationConfig"]["responseModalities"], ["IMAGE"])
                self.assertEqual(body["generationConfig"]["imageConfig"]["aspectRatio"], "2:3" if count == 1 else "3:2")
                prompt = next(p["text"] for p in parts if "text" in p)
                self.assertIn(plan["instruction"], prompt)
                self.assertIn("#FF00FF", prompt)
                self.assertEqual(list(sprites), [obj["id"] for obj in plan["objects"]])
                for i, obj in enumerate(plan["objects"]):
                    self.assertIn(obj["description"], prompt)
                    self.assertIn(str(obj["bbox_xyxy"]), prompt)
                    with Image.open(BytesIO(sprites[obj["id"]])) as result:
                        alpha = result.getchannel("A")
                        self.assertEqual(alpha.getbbox(), (1, 1, result.width - 1, result.height - 1))
                        self.assertGreater(alpha.histogram()[64], 0)
                        color = result.getpixel((result.width // 2, result.height // 2))
                        self.assertEqual(color, (20 + i * 30, 80, 125, 255))

    def test_separates_shifted_sprites_by_real_gutters(self):
        # First sprite extends across the nominal halfway cut. Its complete shoe survives.
        sheet = Image.new("RGBA", (110, 70), (12, 12, 12, 2))
        one = sheet_with_people(1)
        sheet.alpha_composite(one, (34, 0))
        sheet.alpha_composite(one, (68, 0))
        sprites = layout_cloud.split_layout_sheet(png(sheet), ["left", "right"])
        self.assertEqual(sprites["left"], sprites["right"])
        with Image.open(BytesIO(sprites["left"])) as person:
            self.assertEqual(person.size, (18, 62))

    def test_unsupported_model_or_unusable_response_never_issues_a_second_request(self):
        self.response(sheet_with_people(1), 400)
        with self.assertRaisesRegex(gemini.GeminiError, "400"):
            self.generate(self.plan(1))
        self.transport.assert_called_once()
        self.transport.reset_mock()
        opaque = Image.new("RGB", (50, 70), "#808080")
        self.response(opaque)
        returned = []
        with self.assertRaisesRegex(ValueError, "透明"):
            self.generate(self.plan(1), sheet_sink=returned.append)
        self.transport.assert_called_once()
        self.assertEqual(returned, [png(opaque)])

    def test_flattens_only_certified_chroma_and_unmixes_antialiased_edges(self):
        for key in ((255, 0, 255), (240, 12, 236)):
            with self.subTest(key=key):
                backing = Image.new("RGBA", (100, 70), (*key, 255))
                layer = sheet_with_people(2)
                draw = ImageDraw.Draw(layer)
                draw.rectangle((21, 22, 28, 26), fill="white")
                draw.rectangle((71, 22, 78, 26), fill="black")
                draw.rectangle((21, 36, 28, 40), fill="#875539")
                # Compare a known antialiased pixel against a black reference composite.
                backing.alpha_composite(layer)
                self.response(backing.convert("RGB"))
                sprites = self.generate(self.plan(2))
                for index, sprite in enumerate(sprites.values()):
                    with Image.open(BytesIO(sprite)) as result:
                        part = layer.crop((50 * index, 0, 50 * (index + 1), 70))
                        x0, y0, x1, y1 = part.getchannel("A").getbbox()
                        self.assertEqual(result.size, (x1 - x0 + 2, y1 - y0 + 2))
                        self.assertEqual(result.getpixel((26 - x0, 25 - y0)),
                                         (255, 255, 255, 255) if index == 0 else (0, 0, 0, 255))
                        if index == 0:
                            self.assertEqual(result.getpixel((26 - x0, 39 - y0)), (135, 85, 57, 255))
                        edge = result.getpixel((31 - x0, 11 - y0))
                        self.assertLess(abs(edge[3] - 64), 7)
                        self.assertLess(max(abs(a - b) for a, b in zip(edge[:3], (20 + index * 30, 80, 125))), 12)

    def test_opaque_scenery_and_scenery_with_a_magenta_frame_are_rejected(self):
        path = Path(__file__).resolve().parents[1] / "datasets/packs/stunt-rally/upstream/Can1-Hairpins.jpg"
        if not path.is_file():
            self.skipTest("Requires the optional Stunt Rally scenery fixture")
        with Image.open(path) as source:
            scene = source.convert("RGB").resize((256, 256))
        framed = Image.new("RGB", (276, 276), "#ff00ff")
        framed.paste(scene, (10, 10))
        for image in (scene, framed):
            with self.subTest(size=image.size), self.assertRaisesRegex(ValueError, "品红"):
                layout_cloud.split_layout_sheet(png(image), ["walker"])

    def test_chroma_specks_in_gutters_and_corners_preserve_figures_and_count(self):
        ids = ["a", "b", "c"]
        for count in (3, 4):
            backing = Image.new("RGBA", (50 * count, 70), (252, 4, 251, 255))
            backing.alpha_composite(sheet_with_people(count))
            if count == len(ids):
                clean = layout_cloud.split_layout_sheet(png(backing.convert("RGB")), ids)
            specks = ImageDraw.Draw(backing)
            specks.point((0, 69), fill=(239, 36, 241))
            specks.point((50 * count - 1, 69), fill=(243, 30, 240))
            specks.rectangle((50, 10, 51, 11), fill=(239, 36, 241))
            if count == len(ids):
                self.assertEqual(clean, layout_cloud.split_layout_sheet(png(backing.convert("RGB")), ids))
            else:
                with self.assertRaisesRegex(ValueError, "4 个前景"):
                    layout_cloud.split_layout_sheet(png(backing.convert("RGB")), ids)

    def test_invalid_frozen_inputs_rejected_before_provider(self):
        valid = self.plan(2)
        for plan in (valid | {"source_sha256": "00"}, valid | {"canvas_size": [99, 80]},
                     valid | {"objects": []}, valid | {"objects": [valid["objects"][0]] * 2}):
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                self.generate(plan)
        self.transport.assert_not_called()

    def test_refuses_clipped_unseparated_empty_extra_or_rectangular_foregrounds(self):
        clipped = sheet_with_people(1).crop((0, 5, 50, 70))
        joined = sheet_with_people(2)
        ImageDraw.Draw(joined).line((25, 25, 75, 25), fill="red")
        rectangle = Image.new("RGBA", (50, 70))
        ImageDraw.Draw(rectangle).rectangle((10, 10, 40, 60), fill="blue")
        stacked = Image.new("RGBA", (50, 155))
        stacked.alpha_composite(sheet_with_people(1), (0, 0))
        stacked.alpha_composite(sheet_with_people(1), (0, 80))
        for sheet, count in ((clipped, 1), (joined, 2), (sheet_with_people(2), 1),
                             (Image.new("RGBA", (10, 20)), 1), (rectangle, 1), (stacked, 1)):
            with self.subTest(size=sheet.size, count=count), self.assertRaises(ValueError):
                layout_cloud.split_layout_sheet(png(sheet), [str(i) for i in range(count)])


if __name__ == "__main__":
    unittest.main()
