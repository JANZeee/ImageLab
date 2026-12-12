import unittest
from unittest.mock import patch

from PIL import Image

from game_edit import hud_ocr


class HudOcrTests(unittest.TestCase):
    def test_compounds_are_matched_as_full_readouts_including_split_punctuation(self):
        def words(tokens, y):
            return [{"text": token, "box": [i*12, y, i*12+10, y+12]} for i,token in enumerate(tokens)]
        lines = [words(["21"], 0), words(["15","：","21"], 30), words(["61","/","61"], 50),
                 words(["Dungeon",":","7"], 70), words(["5", "0"], 100)]
        result = hud_ocr.local_candidates(lines, ["21","15:21","61","61/61","Dungeon:7","50"])
        self.assertEqual(result["21"], {(0,0,10,12)})
        self.assertEqual(result["15:21"], {(0,30,34,42)})
        self.assertEqual(result["61/61"], {(0,50,34,62)})
        self.assertEqual(result["Dungeon:7"], {(0,70,34,82)})
        self.assertFalse(result["61"])
        self.assertFalse(result["50"])

    def test_repeated_values_bind_to_their_visible_captions_over_wrong_model_boxes(self):
        lines = [[{"text": name, "box": [5,y,68,y+14]}] for name,y in (
            ("FILTER",30), ("REVERB",60), ("BOOST",90))]
        lines.extend([
            [{"text": "ANTI-LOCK", "box": [115,8,189,22]}, {"text":"ON","box":[192,8,212,22]}],
            *[[{"text":"ON","box":[168,y,190,y+14]}] for y in (30,60,90)],
        ])
        fields = [
            {"key": key, "label": key.capitalize(), "region_id": "controls", "raw_text": "ON",
             "evidence_type": "text", "bbox_xyxy": guessed, "status": "observed"}
            for key,guessed in [("filter",[168,60,190,74]),("reverb",[168,30,190,44]),("boost",[116,88,137,101])]
        ]
        report = {"fields":fields, "regions":[{"id":"controls","bbox_xyxy":[0,0,215,110]}]}
        hud_ocr.refine_boxes(Image.new("RGB",(250,130)),report,lines=lines)
        self.assertEqual([f["bbox_xyxy"][1] for f in fields], [30,60,90])
        self.assertEqual(fields[0]["model_bbox_xyxy"], [168,60,190,74])
        for f in fields:
            self.assertEqual(f["bbox_evidence"]["caption"].casefold(),f["key"])

    def test_cropped_word_boxes_are_returned_in_original_pixels(self):
        panel=[160,28,199,110]
        field={"key":"cooldown","status":"observed","raw_text":"0/56","region_id":"stats",
               "evidence_type":"text","bbox_xyxy":[156,63,176,76]}
        report={"regions":[{"id":"stats","bbox_xyxy":panel}],"fields":[field]}
        def read(image, fields, **options):
            if image.size==(39,82):
                return [[{"text":"0/56","box":[3,40,32,52]}]]
            return []
        with patch.object(hud_ocr,"_words",side_effect=read):
            hud_ocr.refine_boxes(Image.new("RGB",(210,160)),report,
                                 lines=[[{"text":"MENU","box":[3,3,40,17]}]])
        self.assertEqual(field["bbox_xyxy"],[163,68,192,80])
        self.assertEqual(field["raw_text"],"0/56")

    def test_single_visible_price_cannot_be_assigned_to_two_named_products(self):
        rows = [
            {"key":"item_price", "owner":owner, "region_id":"shop", "raw_text":"435",
             "evidence_type":"text", "status":"observed", "bbox_xyxy":box}
            for owner,box in (("Wand",[25,25,48,38]), ("Boots",[95,25,118,38]))
        ]
        report = {"fields":rows, "regions":[{"id":"shop","bbox_xyxy":[0,0,220,110]}]}
        hud_ocr.refine_boxes(Image.new("RGB",(240,130)),report,
                             lines=[[{"text":"435","box":[24,25,47,38]}]])
        self.assertEqual(rows[0]["bbox_xyxy"],[24,25,47,38])
        self.assertEqual(rows[1]["bbox_xyxy"],[95,25,118,38])

    def test_matches_exact_words_near_the_readout_without_assigning_values(self):
        def field(text, box):
            return {"raw_text": text, "bbox_xyxy": box, "evidence_type": "text", "status": "observed"}

        settings = field("Every 30 minutes", [10, 50, 240, 67])
        ambiguous = field("435", [10, 10, 100, 24])
        wrong_line = field("435", [10, 80, 100, 95])
        uncertain = {**field("30", [10, 50, 240, 67]), "status": "unreadable"}
        with_cue = {**field("30", [30, 50, 85, 67]), "context_bbox_xyxy": [12, 50, 24, 62]}
        fields = [settings, ambiguous, wrong_line, uncertain, with_cue]
        lines = [
            [{"text": "Every", "box": [12, 52, 38, 64]}, {"text": "30", "box": [42, 52, 58, 64]},
             {"text": "minutes", "box": [62, 52, 110, 64]}],
            [{"text": "435", "box": [11, 13, 34, 23]}, {"text": "435", "box": [61, 13, 84, 23]}],
        ]
        with patch.object(hud_ocr, "_words", return_value=lines):
            hud_ocr.refine_boxes(Image.new("RGB", (250, 100)), {"fields": fields})
        self.assertEqual(settings["bbox_xyxy"], [12, 52, 110, 64])
        self.assertEqual(settings["model_bbox_xyxy"], [10, 50, 240, 67])
        self.assertEqual(settings["region"], "middle_left")
        for f in fields[1:]:
            self.assertNotIn("bbox_source", f)

    def test_native_ocr_unavailable_preserves_readings(self):
        fields = [{"raw_text": "Play", "bbox_xyxy": [0, 0, 10, 10], "evidence_type": "text", "status": "observed"}]
        with patch.object(hud_ocr, "_words", side_effect=OSError("not installed")):
            hud_ocr.refine_boxes(Image.new("RGB", (40, 40)), {"fields": fields})
        self.assertNotIn("bbox_source", fields[0])
