import random
import unittest
from io import BytesIO

from PIL import Image, ImageDraw

from game_edit.experiment import score_boxes
from game_edit.grounding import STRATEGIES


def predict(before, after):
    method = STRATEGIES["object-regions"]
    return method.predict(before, after, method.params)


class ObjectRegionTests(unittest.TestCase):
    def test_reads_complete_preexisting_indicator_independent_of_palette(self):
        for border, track, ink in [
            ("navy", "silver", "purple"),
            ("lime", "maroon", "orange"),
        ]:
            before = Image.new("RGB", (130, 80), "gray")
            draw = ImageDraw.Draw(before)
            draw.rectangle((10, 15, 94, 28), fill=track, outline=border)
            draw.rectangle((12, 19, 40, 24), fill=ink)
            after = before.copy()
            ImageDraw.Draw(after).rectangle((41, 19, 69, 24), fill=ink)
            self.assertEqual(predict(before, after), [(10, 15, 95, 29)])

    def test_separate_objects_do_not_become_one_large_detection(self):
        before = Image.new("RGB", (150, 100), "black")
        after = before.copy()
        draw = ImageDraw.Draw(after)
        draw.rectangle((10, 55, 20, 62), fill="white")
        draw.rectangle((29, 55, 39, 62), fill="white")
        self.assertEqual(predict(before, after), [(10, 55, 21, 63), (29, 55, 40, 63)])

    def test_compressed_negative_and_compressed_insertion(self):
        w, h = 240, 160
        texture = random.Random(83).randbytes(w * h)
        before = Image.frombytes("L", (w, h), texture).convert("RGB")
        draw = ImageDraw.Draw(before)
        draw.rectangle((84, 61, 148, 116), fill=(116, 155, 187))
        draw.line((0, 0, 230, 90), fill=(152, 114, 65), width=2)

        def transmit(image):
            buffer = BytesIO()
            image.save(buffer, "JPEG", quality=61)
            buffer.seek(0)
            with Image.open(buffer) as encoded:
                return encoded.convert("RGB")

        self.assertEqual(predict(before, transmit(before)), [])
        edited = before.copy()
        ImageDraw.Draw(edited).rectangle((97, 76, 139, 104), fill=(200, 47, 144))
        scores = score_boxes(predict(before, transmit(edited)), [(97, 76, 140, 105)])
        self.assertEqual((scores["tp"], scores["fp"], scores["fn"]), (1, 0, 0))

    def test_large_coherent_color_change_retains_imagewide_evidence(self):
        before = Image.new("RGB", (100, 80), (60, 90, 50))
        after = Image.new("RGB", before.size, (105, 90, 50))
        self.assertEqual(predict(before, after), [(0, 0, 100, 80)])
