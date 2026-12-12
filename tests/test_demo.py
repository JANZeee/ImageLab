import unittest
from io import BytesIO

from PIL import Image

from game_edit.demo import DEMO_INTENT, demo_edit, demo_review, demo_source


def as_png(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


class OfflineDemoTests(unittest.TestCase):
    def setUp(self):
        self.source = demo_source()
        self.output = demo_edit(self.source, "image/png", DEMO_INTENT)

    def test_review_returns_bounds_and_owner_based_on_pixels(self):
        report = demo_review(self.source, self.output, DEMO_INTENT)
        self.assertEqual(report["status"], "pass")
        self.assertEqual(report["source"], "deterministic_pixels")
        self.assertEqual(report["image_size"], [640, 360])
        actor, bar = report["annotations"]
        self.assertEqual(bar["owner_id"], actor["id"])
        self.assertEqual(bar["attributes"], {"hp": 65, "max_hp": 100})
        with Image.open(BytesIO(self.output)) as output:
            changed = output.crop(bar["bbox_xyxy"])
            self.assertEqual(changed.size, (104, 12))
            self.assertEqual(changed.getpixel((66, 4)), (85, 227, 134, 255))
            self.assertEqual(changed.getpixel((67, 4)), (82, 93, 103, 255))

    def test_review_detects_mutation_inside_and_outside_bar(self):
        for point, check in [((280, 170), "intent_match"), ((320, 206), "scene_preserved")]:
            with self.subTest(point=point), Image.open(BytesIO(self.output)) as dirty:
                dirty.putpixel(point, (255, 0, 255, 255))
                report = demo_review(self.source, as_png(dirty), DEMO_INTENT)
                self.assertEqual(report["status"], "fail")
                self.assertEqual(report["checks"][check], "fail")
                self.assertEqual(report["annotations"], [])

    def test_review_detects_wrong_fill_value_and_empty_or_full_bars(self):
        for hp in (0, 100):
            with self.subTest(hp=hp):
                intent = DEMO_INTENT.replace("65", str(hp))
                edited = demo_edit(self.source, "image/png", intent)
                self.assertEqual(demo_review(self.source, edited, intent)["status"], "pass")
                self.assertEqual(demo_review(self.source, edited, DEMO_INTENT)["status"], "fail")

    def test_detects_changed_dimensions_and_unreadable_candidate(self):
        unknown = as_png(Image.new("RGB", (10, 10)))
        for data in (unknown, b"invalid"):
            with self.subTest(length=len(data)):
                self.assertEqual(demo_review(self.source, data, DEMO_INTENT)["status"], "fail")

    def test_limited_editor_and_reviewer_flag_unsupported_input(self):
        other = as_png(Image.new("RGB", (640, 360)))
        for source, intent in [
            (other, DEMO_INTENT), (self.source, "把机器人改为蓝色。"),
            (self.source, DEMO_INTENT.replace("65", "140")),
        ]:
            with self.subTest(intent=intent):
                with self.assertRaises(ValueError):
                    demo_edit(source, "image/png", intent)
                report = demo_review(source, self.output, intent)
                self.assertEqual(report["status"], "needs_review")
                self.assertEqual(report["annotations"], [])


if __name__ == "__main__":
    unittest.main()
