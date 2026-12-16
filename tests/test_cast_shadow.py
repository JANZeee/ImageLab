import importlib.util
import unittest

from PIL import Image, ImageChops, ImageDraw

from game_edit.cast_shadow import propose_shadow, refine_contact_shadow


def fixture(dx=1, dy=1, shadow=True):
    image = Image.new("RGB", (170, 126), (162, 146, 105))
    subject = Image.new("L", image.size)
    ImageDraw.Draw(subject).rectangle((76, 19, 94, 77), fill=255)
    actual = Image.new("L", image.size)
    if shadow:
        shape = [
            (85 + dx * x, 76 + dy * y)
            for x, y in [(0, -3), (8, -4), (39, 10), (44, 14), (37, 19), (0, 4)]
        ]
        ImageDraw.Draw(actual).polygon(shape, fill=255)
        image.paste((75, 69, 52), mask=actual)
    image.paste((59, 36, 104), mask=subject)
    return image, subject, ImageChops.subtract(actual, subject)


def overlap(first, second):
    intersection = ImageChops.multiply(first, second).histogram()[255]
    union = ImageChops.lighter(first, second).histogram()[255]
    return intersection / union


@unittest.skipUnless(
    importlib.util.find_spec("numpy"), "Requires the local segmentation extra"
)
class CastShadowTests(unittest.TestCase):
    def test_split_contact_shadow_stays_in_footprint_and_ignores_separate_markings(self):
        image = Image.new("RGB", (180, 108), (161, 162, 165))
        actor = Image.new("L", image.size)
        actor.paste(255, (30, 15, 150, 65))
        image.paste((128, 20, 10), mask=actor)
        # Three contacts separated by a differently colored sign and light ground.
        for x in (36, 84, 122):
            image.paste((60, 62, 63), (x, 65, x + 22, 75))
        image.paste((16, 24, 150), (59, 65, 76, 78))
        image.paste((55, 55, 55), (20, 82, 160, 84))
        seed = Image.new("L", image.size)
        seed.paste(255, (86, 65, 104, 74))
        original = seed.tobytes()
        result = refine_contact_shadow(image, actor, seed)
        self.assertEqual(seed.tobytes(), original)
        self.assertIsNone(ImageChops.multiply(actor, result).getbbox())
        self.assertIsNone(ImageChops.subtract(seed, result).getbbox())
        self.assertEqual(result.getpixel((43, 70)), 255)
        self.assertEqual(result.getpixel((130, 70)), 255)
        self.assertEqual(result.getpixel((67, 70)), 0)
        self.assertEqual(result.getpixel((43, 82)), 0)
        self.assertIsNone(result.crop((0, 65, 30, 108)).getbbox())

    def test_contact_extension_abstains_without_evidence(self):
        image = Image.new("RGB", (180, 108), "silver")
        actor = Image.new("L", image.size)
        actor.paste(255, (30, 15, 150, 65))
        image.paste((72, 72, 72), (30, 65, 150, 75))
        absent = Image.new("L", image.size)
        self.assertIsNone(refine_contact_shadow(image, actor, absent).getbbox())
        detached = absent.copy()
        detached.paste(255, (43, 90, 86, 96))
        self.assertEqual(refine_contact_shadow(image, actor, detached).tobytes(), detached.tobytes())
        bottom = (0, 0, 180, 78)
        seed = absent.copy()
        seed.paste(255, (80, 65, 100, 74))
        clipped = seed.crop(bottom)
        self.assertEqual(refine_contact_shadow(image.crop(bottom), actor.crop(bottom), clipped).tobytes(),
                         clipped.tobytes())

    def test_shadows_can_project_to_either_side_in_front_or_behind(self):
        for dx in (-1, 1):
            for dy in (-1, 1):
                with self.subTest(dx=dx, dy=dy):
                    image, actor, actual = fixture(dx, dy)
                    selected, meta = propose_shadow(image, actor)
                    self.assertGreater(overlap(selected, actual), 0.80)
                    self.assertEqual(selected.mode, "L")
                    self.assertIsNone(ImageChops.multiply(selected, actor).getbbox())
                    self.assertEqual(meta["status"], "proposed")
                    self.assertEqual(
                        actual.getpixel(tuple(meta["shadow_seed_xy"])), 255
                    )

    def test_flat_ground_or_absent_subject_does_not_prompt_model(self):
        image, actor, _ = fixture(shadow=False)
        for mask in (
            actor,
            Image.new("L", image.size),
            Image.new("L", image.size, 255),
        ):
            selected, meta = propose_shadow(
                image, mask, segment_at=lambda x, y: self.fail("unexpected prompt")
            )
            self.assertIsNone(selected.getbbox())
            self.assertEqual(meta["status"], "no_attached_shadow_evidence")
        with self.assertRaisesRegex(ValueError, "dimensions"):
            propose_shadow(image, Image.new("L", (10, 11)))

    def test_disconnected_marking_and_thin_texture_bridge_do_not_extend_shadow(self):
        image, actor, actual = fixture()
        draw = ImageDraw.Draw(image)
        draw.rectangle((141, 82, 155, 100), fill=(75, 69, 52))
        draw.line((125, 90, 145, 90), fill=(75, 69, 52), width=1)
        selected, _ = propose_shadow(image, actor)
        self.assertGreater(overlap(selected, actual), 0.83)
        self.assertIsNone(selected.crop((138, 81, 160, 102)).getbbox())

    def test_nearby_dark_object_or_unrelated_saturated_color_is_excluded(self):
        image, actor, _ = fixture(shadow=False)
        draw = ImageDraw.Draw(image)
        draw.rectangle((107, 75, 122, 92), fill=(75, 69, 52))
        draw.rectangle((78, 78, 96, 89), fill=(5, 15, 103))
        selected, _ = propose_shadow(image, actor)
        self.assertIsNone(selected.getbbox())

    def test_model_agreement_uses_interior_seed_and_rejects_wrong_owners(self):
        image, actor, actual = fixture()
        prompted = []

        def segment_at(x, y):
            prompted.append((x, y))
            return [
                (0.99, Image.new("L", image.size, 255)),
                (0.92, actor),
                (0.79, actual),
            ]

        result, meta = propose_shadow(image, actor, segment_at=segment_at)
        self.assertEqual(prompted, [tuple(meta["shadow_seed_xy"])])
        self.assertEqual(meta["refinement"], "model_agreed")
        self.assertEqual(meta["model_predicted_iou"], 0.79)
        self.assertGreater(overlap(result, actual), 0.85)
        self.assertIsNone(ImageChops.multiply(result, actor).getbbox())
        fallback, rejected = propose_shadow(
            image, actor, segment_at=lambda x, y: [(0.99, actor)]
        )
        self.assertEqual(rejected["refinement"], "no_agreeing_model_mask")
        self.assertIsNone(
            ImageChops.difference(fallback, propose_shadow(image, actor)[0]).getbbox()
        )

    def test_clipped_subject_and_shadow_are_in_frame(self):
        image, actor, actual = fixture()
        crop = (85, 0, 119, 105)
        result, _ = propose_shadow(image.crop(crop), actor.crop(crop))
        self.assertEqual(result.size, (34, 105))
        self.assertGreater(overlap(result, actual.crop(crop)), 0.75)


if __name__ == "__main__":
    unittest.main()
