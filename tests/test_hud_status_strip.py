import copy
import unittest

from PIL import Image, ImageDraw

from game_edit.hud_ocr import refine_status_strip


class BottomStripGeometryTest(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (560, 300), (27, 64, 35))
        draw = ImageDraw.Draw(self.image)
        draw.rectangle((40, 284, 520, 299), fill=(126, 126, 126))
        # Two separate runs of glyph stems on the visible scan line.
        for origin, count, color in ((75, 10, "white"), (425, 9, (92, 230, 79))):
            for i in range(count):
                x = origin + i * 6
                draw.rectangle((x, 287, x + 3, 296), fill=color)
        self.report = {
            "regions": [{"id": "bottom_status_bar", "bbox_xyxy": [40, 279, 520, 297]}],
            "fields": [
                self.field("date", "12 Jun 2055", [98, 274, 151, 276]),
                self.field("balance", "£12345678", [397, 275, 462, 277]),
                {**self.field("location", "Platform", [88, 247, 143, 250]),
                 "region_id": "map_labels"},
            ],
        }

    @staticmethod
    def field(key, text, box):
        return {"key": key, "raw_text": text, "value": text,
                "bbox_xyxy": box, "region_id": "bottom_status_bar",
                "evidence_type": "text", "status": "observed"}

    def test_observed_pixels_restore_original_frame_coordinates(self):
        before = copy.deepcopy(self.report["fields"])
        self.assertEqual(refine_status_strip(self.image, self.report), 2)
        rows = self.report["fields"]
        self.assertEqual([f["bbox_xyxy"] for f in rows[:2]],
                         [[75, 287, 133, 297], [425, 287, 477, 297]])
        for old, new in zip(before[:2], rows[:2]):
            self.assertEqual(new["model_bbox_xyxy"], old["bbox_xyxy"])
            self.assertEqual(new["bbox_source"], "status_strip_glyphs")
            self.assertEqual([new[k] for k in ["key", "value", "raw_text", "status"]],
                             [old[k] for k in ["key", "value", "raw_text", "status"]])
        self.assertEqual(before[2], rows[2])
        self.assertEqual(refine_status_strip(self.image, self.report), 0)

    def test_contested_readout_is_not_placed(self):
        self.report["fields"].append(self.field("funds", "£12445678", [398, 275, 462, 277]))
        before = copy.deepcopy(self.report["fields"])
        self.assertEqual(refine_status_strip(self.image, self.report), 1)
        self.assertEqual(self.report["fields"][1:], before[1:])

    def test_no_visual_band_or_non_bottom_panel_leaves_report_untouched(self):
        before = copy.deepcopy(self.report)
        flat = Image.new("RGB", self.image.size, "black")
        self.assertEqual(refine_status_strip(flat, self.report), 0)
        self.assertEqual(self.report, before)
        self.report["regions"][0]["bbox_xyxy"] = [40, 53, 520, 70]
        self.assertEqual(refine_status_strip(self.image, self.report), 0)
