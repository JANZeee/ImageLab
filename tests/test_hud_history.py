import unittest
from copy import deepcopy

from PIL import Image

from game_edit.cs2_page_audit import claim
from game_edit.hud_history import reusable_checks


class HudHistoryTests(unittest.TestCase):
    def setUp(self):
        self.parent = Image.new("RGB", (1280, 720), "#1c2537")
        self.image = self.parent.copy()
        self.lap = {"key": "lap", "owner": "player", "label": "Lap", "region_id": "progress", "region": "top_left",
                        "field_type": "ratio", "raw_text": "2/3", "value": 2, "status": "observed",
                        "bbox_xyxy": [35, 36, 95, 56], "evidence_type": "text"}
        self.speed = {"key": "race_speed", "owner": "player", "label": "Speed", "region_id": "dashboard",
                          "region": "bottom_right", "field_type": "number", "raw_text": "146", "value": 146, "unit": "km/h",
                          "status": "observed", "bbox_xyxy": [1170, 620, 1230, 645], "evidence_type": "text"}
        self.fields = [self.lap, self.speed]
        self.ocr = {
            "data_engine": {"signature": "policy-v1", "subtype": "racing_gameplay"},
            "hud": {"fields": deepcopy(self.fields), "regions": [
                {"id": "progress", "bbox_xyxy": [8, 3, 130, 70]},
                {"id": "dashboard", "bbox_xyxy": [775, 460, 1280, 700]}]},
            "numeric_checks": [
                {"index": i, "claim": deepcopy(claim(f)), "status": "supported", "judge_decision": "supported",
                     "literal_match": True, "observed_literal": f["raw_text"], "visible_owner": "player",
                     "evidence": "Caption above the readout"}
                for i, f in enumerate(self.fields)]}

    def run_history(self, **kwargs):
        return reusable_checks(self.image, self.parent, {"ocr": self.ocr}, self.fields,
                               kwargs.get("subtype", "racing_gameplay"), signature=kwargs.get("signature", "policy-v1"))

    def test_reorders_checks_without_copying_removed_fields_or_mutating_parent(self):
        original = deepcopy(self.ocr)
        self.fields = [self.speed]
        self.image.putpixel((60, 44), (230, 222, 121))
        result = self.run_history()
        self.assertEqual(result, {0: {**original["numeric_checks"][1], "index": 0}})
        result[0]["claim"][3][0] = 0
        self.assertEqual(self.ocr, original)

    def test_changed_glyph_caption_or_distant_widget_pixels_require_fresh_judgment(self):
        for pt in [(1178, 637), (1191, 609), (779, 476)]:
            with self.subTest(pt=pt):
                self.image = self.parent.copy()
                self.image.putpixel(pt, (0, 0, 0))
                self.assertEqual(list(self.run_history()), [0])

    def test_any_change_to_the_claim_or_semantics_requires_fresh_review(self):
        for attr, value in (("bbox_xyxy", [34, 36, 95, 56]), ("region_id", "other"), ("region", "middle_left"),
                            ("owner", "rival"), ("label", "Stage"), ("raw_text", "2/2"), ("value", 3),
                            ("unit", "laps"), ("status", "unreadable"), ("binding_status", "needs_review"),
                            ("field_type", "timer"), ("key", "stage"), ("evidence_type", "icon")):
            with self.subTest(attr=attr):
                self.fields = [{**self.lap, attr: value}]
                self.assertEqual(self.run_history(), {})

    def test_weak_receipts_and_duplicate_verdicts_cannot_support_reuse(self):
        self.fields = [self.speed]
        check = self.ocr["numeric_checks"][1]
        for attr, value in (("literal_match", 1), ("observed_literal", "145"), ("index", -1),
                            ("evidence", "   "), ("visible_owner", ""), ("judge_decision", "uncertain"),
                            ("status", "wrong_owner"), ("claim", claim(self.lap))):
            with self.subTest(attr=attr):
                self.ocr["numeric_checks"][1] = {**check, attr: value}
                self.assertEqual(self.run_history(), {})
        self.ocr["numeric_checks"] = [check, check]
        self.assertEqual(self.run_history(), {})

    def test_repeated_or_ambiguous_ownership_blocks_reuse_on_either_side(self):
        for target in [self.fields, self.ocr["hud"]["fields"]]:
            for extra in [{**self.speed, "bbox_xyxy": [640, 638, 698, 654], "owner": "rival"},
                          {**self.speed, "key": "gear", "bbox_xyxy": [1175, 621, 1220, 645]}]:
                target.append(extra)
                self.assertEqual(list(self.run_history()), [0])
                target.pop()

    def test_dynamic_fields_and_unknown_layouts_are_never_auto_accepted(self):
        self.assertEqual(self.run_history(signature="changed"), {})
        self.assertEqual(self.run_history(subtype="gameplay"), {})
        for subtype in ("shop", "unclassified", "scoreboard"):
            self.ocr["data_engine"]["subtype"] = subtype
            self.assertEqual(self.run_history(subtype=subtype), {})
        self.ocr["data_engine"]["subtype"] = "gameplay"
        self.speed["key"] = self.ocr["hud"]["fields"][1]["key"] = "item_price"
        self.ocr["numeric_checks"][1]["claim"] = claim(self.speed)
        self.assertEqual(list(self.run_history(subtype="gameplay")), [0])

    def test_legacy_partial_and_size_mismatched_records_fall_back(self):
        self.image = self.image.resize((640, 360))
        self.assertEqual(self.run_history(), {})
        self.image = self.parent.copy()
        self.ocr["hud"]["detail_status"] = "partial"
        self.assertEqual(self.run_history(), {})
        self.ocr["hud"].pop("detail_status")
        self.ocr.pop("data_engine")
        self.assertEqual(self.run_history(), {})
