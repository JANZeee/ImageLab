import hashlib
import unittest
from io import BytesIO
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw, ImageOps

from game_edit.layout_render import render_layout


def png(image, **kwargs):
    stream = BytesIO()
    image.save(stream, format="PNG", **kwargs)
    return stream.getvalue()


def obj(oid, box):
    return {"id": oid, "category": "people", "bbox_xyxy": box}


class LayoutRenderTests(unittest.TestCase):
    def setUp(self):
        self.scene = Image.new("RGBA", (18, 12), (37, 43, 52, 255))
        self.scene.putpixel((0, 0), (20, 30, 40, 0))
        self.scene.putpixel((2, 3), (34, 19, 71, 0))
        self.source = png(self.scene)
        self.material = Image.new("RGBA", (7, 9), (0, 255, 0, 0))
        draw = ImageDraw.Draw(self.material)
        draw.rectangle((3, 1, 3, 6), fill=(207, 54, 24, 255))
        draw.line((1, 3, 4, 3), fill=(207, 54, 24, 96))
        self.sprite = png(self.material)
        self.plan = {
            "canvas_size": [18, 12],
            "objects": [obj("people-1", [2, 3, 6, 9]), obj("people-2", [6, 0, 14, 12])],
        }
        self.sprites = {item["id"]: self.sprite for item in self.plan["objects"]}

    def test_exact_instance_extents_are_measurable_on_the_finished_png(self):
        result, evidence = render_layout(self.source, self.plan, self.sprites)
        self.assertEqual(evidence["image_sha256"], hashlib.sha256(result).hexdigest())
        self.assertEqual(
            evidence["source_sha256"], hashlib.sha256(self.source).hexdigest()
        )
        self.assertEqual(evidence["target_ids"], ["people-1", "people-2"])
        self.assertEqual(evidence["outside_changed_pixels"], 0)
        with Image.open(BytesIO(result)) as final:
            # Check each exported label using independent full-frame measurements.
            for expected, measured in zip(
                self.plan["objects"], evidence["objects"], strict=True
            ):
                box = expected["bbox_xyxy"]
                instance = self.scene.copy()
                instance.paste(final.crop(box), box)
                bbox = ImageChops.difference(self.scene, instance).getbbox(
                    alpha_only=False
                )
                self.assertEqual(list(bbox), box)
                self.assertEqual(measured["id"], expected["id"])
                self.assertEqual(measured["bbox_xyxy"], list(bbox))
                self.assertEqual(measured["alpha_bbox_xyxy"], list(bbox))
                self.assertGreater(measured["changed_pixels"], 0)
            self.assertEqual(final.getpixel((2, 5)), (101, 47, 41, 255))
            self.assertEqual(final.getpixel((0, 0)), (20, 30, 40, 0))
            self.assertEqual(final.getpixel((2, 3)), (34, 19, 71, 0))
            # Green hidden in transparent material should never contaminate resized edges.
            self.assertLessEqual(
                final.crop((6, 0, 14, 12)).getchannel("G").getextrema()[1], 55
            )

    def test_orientation_and_alpha_only_changes(self):
        exif = Image.Exif()
        exif[274], exif[315] = 6, "FrameLab"
        stored = Image.new("RGBA", (6, 4), (200, 30, 50, 96))
        stored.putpixel((0, 0), (70, 60, 80, 0))
        # The added cutout has exactly the background RGB values.
        layer = Image.new("RGBA", (6, 4))
        ImageDraw.Draw(layer).rectangle((1, 1, 4, 2), fill=(200, 30, 50, 128))
        plan = {"canvas_size": [4, 6], "objects": [obj("p", [1, 1, 3, 5])]}
        result, report = render_layout(
            png(stored, exif=exif), plan, {"p": png(layer, exif=exif)}
        )
        self.assertEqual(report["objects"][0]["changed_pixels"], 8)
        with Image.open(BytesIO(result)) as final:
            self.assertEqual(final.size, (4, 6))
            self.assertEqual(final.getexif().get(274, 1), 1)
            self.assertEqual(final.getexif()[315], "FrameLab")
            self.assertEqual(
                ImageOps.exif_transpose(final).getpixel((3, 0)), (70, 60, 80, 0)
            )
            self.assertEqual(final.getpixel((1, 1)), (200, 30, 50, 176))

    def test_jpeg_scene_is_decoded_before_protecting_its_background(self):
        stream = BytesIO()
        self.scene.convert("RGB").save(stream, format="JPEG", quality=91)
        result, _ = render_layout(stream.getvalue(), self.plan, self.sprites)
        with Image.open(stream) as jpeg, Image.open(BytesIO(result)) as final:
            self.assertEqual(jpeg.getpixel((0, 0)), final.getpixel((0, 0))[:3])

    def test_rejects_invisible_instance_and_an_edge_that_matches_the_background(self):
        plan = {**self.plan, "objects": [obj("p", [8, 4, 11, 7])]}
        invisible = Image.new("RGBA", (5, 5))
        draw = ImageDraw.Draw(invisible)
        draw.rectangle((1, 1, 3, 3), fill=self.scene.getpixel((8, 4)))
        with self.assertRaisesRegex(ValueError, "没有可见变化"):
            render_layout(self.source, plan, {"p": png(invisible)})
        draw.rectangle((2, 1, 3, 3), fill="#ef3542")
        with self.assertRaisesRegex(ValueError, "可见范围"):
            render_layout(self.source, plan, {"p": png(invisible)})

    def test_misplaced_render_and_background_drift_are_detected_from_final_pixels(self):
        # Simulate a broken compositor that shifts the instance or touches a
        # protected pixel. A validator which simply re-emits the plan would pass.
        plan = {**self.plan, "objects": self.plan["objects"][:1]}
        composite = Image.Image.alpha_composite
        for error, message in [
            ("shift", "可见范围"),
            ("hole", "透明区域"),
            ("outside", "框以外"),
        ]:

            def faulty(canvas, layer, dest, error=error):
                if error == "shift":
                    dest = (dest[0] + 1, dest[1])
                composite(canvas, layer, dest)
                if error == "outside":
                    canvas.putpixel((0, 0), (23, 30, 40, 0))
                if error == "hole":
                    canvas.putpixel((2, 3), (23, 19, 71, 0))

            with (
                self.subTest(error=error),
                patch.object(Image.Image, "alpha_composite", faulty),
                self.assertRaisesRegex(ValueError, message),
            ):
                render_layout(self.source, plan, {"people-1": self.sprite})

    def test_rejects_invalid_geometry_and_inconsistent_ids(self):
        o = self.plan["objects"][0]
        invalid = [
            {**self.plan, "canvas_size": [17, 12]},
            {**self.plan, "objects": []},
            {**self.plan, "objects": [o, o]},
            {**self.plan, "objects": [o, obj("people-2", [5, 0, 10, 4])]},
            {**self.plan, "objects": [obj("people-1", [0, -1, 2, 2])]},
            {**self.plan, "objects": [obj("people-1", [0, 0, 0, 5])]},
            {**self.plan, "objects": [obj("people-1", [0, 0, 2, True])]},
            {**self.plan, "objects": [{**o, "category": "vehicle"}]},
            {**self.plan, "objects": [obj("people-3", [2, 3, 6, 9])]},
        ]
        for plan in invalid:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                render_layout(self.source, plan, self.sprites)
        for sprites in [{}, {**self.sprites, "unused": self.sprite}]:
            with self.subTest(keys=sprites.keys()), self.assertRaises(ValueError):
                render_layout(self.source, self.plan, sprites)

    def test_actor_contract_uses_visible_soles_preserves_aspect_and_keeps_protected_pixels(self):
        frame = Image.new("RGBA", (80, 64), "#546033")
        material = Image.new("RGBA", (21, 24))
        draw = ImageDraw.Draw(material)
        draw.rectangle((9, 2, 12, 19), fill="#b54b39")
        draw.rectangle((2, 8, 12, 9), fill="#b54b39")
        draw.rectangle((10, 18, 14, 21), fill="#4b2420")
        contract = {"foot_region_xyxy": [51, 46, 54, 48], "height_range_px": [39, 41],
                    "protected_boxes": [[0, 0, 5, 64]]}
        person = {**obj("p", [5, 2, 76, 60]), "actor_geometry": contract}
        plan = {"canvas_size": list(frame.size), "objects": [person]}
        attachments = {}
        output, report = render_layout(png(frame), plan, {"p": png(material)}, mask_sink=attachments.update)
        bound = report["objects"][0]
        geometry = bound["actor_geometry"]
        self.assertEqual(bound["planned_bbox_xyxy"], person["bbox_xyxy"])
        self.assertEqual(geometry["transform"]["resized_layer_size"], [26, 40])
        self.assertEqual(geometry["visible_height_px"], 40)
        self.assertEqual(geometry["foot_center_xy"], [52, 46])
        self.assertEqual(geometry["semantic_status"], "requires_visual_review")
        with Image.open(BytesIO(output)) as final, Image.open(BytesIO(attachments["alpha.png"])) as alpha:
            self.assertEqual(bound["bbox_xyxy"], list(ImageChops.difference(final, frame).getbbox(alpha_only=False)))
            self.assertEqual(bound["alpha_bbox_xyxy"], list(alpha.getbbox()))
            self.assertEqual(final.crop(contract["protected_boxes"][0]).tobytes(),
                             frame.crop(contract["protected_boxes"][0]).tobytes())
        # A noncentered stance puts its sole several pixels to the right of the box center.
        l, _, r, _ = bound["bbox_xyxy"]
        self.assertLess((l + r) // 2, 51)
        contract["protected_boxes"] = [bound["bbox_xyxy"]]
        with self.assertRaisesRegex(ValueError, "保护区"):
            render_layout(png(frame), plan, {"p": png(material)})
        contract["protected_boxes"] = []
        with self.assertRaisesRegex(ValueError, "保护区"):
            render_layout(png(frame), {**plan, "context_objects": [obj("existing", bound["bbox_xyxy"])]},
                          {"p": png(material)})
        # A proposed sprite can have a valid alpha and still be invisible on the source.
        for color in ["#546033", "#556033"]:
            material.paste(Image.new("RGBA", material.size, color), mask=material.getchannel("A"))
            with self.assertRaises(ValueError):
                render_layout(png(frame), plan, {"p": png(material)})

    def test_actor_contract_rejects_unusable_geometry_and_ambiguous_material(self):
        frame = Image.new("RGB", (70, 80), "white")
        sprite = Image.new("RGBA", (14, 32))
        draw = ImageDraw.Draw(sprite)
        draw.rectangle((1, 4, 12, 26), fill="red")
        contract = {"foot_region_xyxy": [30, 49, 45, 56], "height_range_px": [33, 38]}
        actor = {**obj("p", [20, 5, 53, 58]), "actor_geometry": contract}
        plan = {"canvas_size": list(frame.size), "objects": [actor]}
        with self.assertRaisesRegex(ValueError, "矩形"):
            render_layout(png(frame), plan, {"p": png(sprite)})
        draw.rectangle((2, 26, 5, 28), fill="red")
        sprite.putpixel((1, 30), (255, 0, 0, 255))
        with self.assertRaisesRegex(ValueError, "轮廓"):
            render_layout(png(frame), plan, {"p": png(sprite)})
        for bad in [{"height_range_px": [True, 39]}, {"height_range_px": [65, 70]},
                    {"foot_region_xyxy": [5, 2, 7, 10]}, {"protected_boxes": [[1, 2, 3, 85]]}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                render_layout(png(frame), {**plan, "objects": [{**actor, "actor_geometry": {**contract, **bad}}]},
                              {"p": png(sprite)})

    def test_bad_material_never_publishes_a_partial_scene(self):
        pinhole = Image.new("RGBA", (100, 100), "white")
        pinhole.putpixel((0, 0), (0, 0, 0, 0))
        faint = Image.new("RGBA", (8, 8))
        faint.putpixel((1, 1), (255, 255, 255, 1))
        animated = png(
            self.material,
            save_all=True,
            append_images=[self.material.transpose(Image.Transpose.FLIP_LEFT_RIGHT)],
            duration=100,
        )
        for bad in [
            b"invalid",
            png(pinhole),
            png(faint),
            animated,
            png(Image.new("RGB", (8, 8))),
            png(Image.new("RGBA", (8, 8))),
            png(Image.new("RGBA", (8, 8), (150, 80, 255, 200))),
        ]:
            with self.subTest(size=len(bad)), self.assertRaises(ValueError):
                render_layout(self.source, self.plan, {**self.sprites, "people-2": bad})
