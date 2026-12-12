import base64
import json
import unittest
from io import BytesIO
from unittest.mock import patch

from PIL import Image

from game_edit import hud_reader
from game_edit.gemini import GeminiError


def row(key, text="", *, status="observed", region="top_center", evidence="text", icon="", owner=""):
    return {"key": key, "raw_text": text, "status": status, "region": region,
            "evidence_type": evidence, "icon_label": icon, "owner": owner}


def extracted(*overrides):
    assigned = {x["key"] for x in overrides}
    empty = [row(key, status="not_visible", region="none", evidence="none")
             for key in (*hud_reader.CORE_FIELDS, *hud_reader._SURVEY_FIELDS) if key not in assigned]
    return hud_reader._normalize({"readings": [*empty, *overrides]})


class HudReaderTests(unittest.TestCase):
    def test_native_plate_is_frame_relative_and_extra_value_comes_from_pixels(self):
        rows = [row(k,status="not_visible",region="none",evidence="none") for k in
                (*hud_reader.CORE_FIELDS,*hud_reader._SURVEY_FIELDS)]
        new = row("combo_tier","NICE") | {"box_2d":[100,100,150,200],
            "panel_outline_yx":[[80,80],[80,220],[165,205],[165,65]]}
        label = hud_reader._normalize({"readings":[*rows,new]},(1000,500),extra_keys=("combo_tier",))[-1]
        self.assertEqual(label["value"],"NICE")
        self.assertEqual(label["bbox_xyxy"],[100,50,200,75])
        self.assertEqual(len(label["panel_outline_xy"]),4)
        from game_edit.human_review import _check_hud
        _check_hud(label,(1000,500))
        new["panel_outline_yx"] = [[900,900],[900,995],[995,995]]
        label = hud_reader._normalize({"readings":[*rows,new]},(1000,500),extra_keys=("combo_tier",))[-1]
        self.assertNotIn("panel_outline_xy",label)
    def test_racing_profile_keeps_complete_strings_and_distinct_frame_regions(self):
        from game_edit.human_review import _check_hud

        reads = [row("race_timer", "02:15.64", region="top_right"),
                 row("race_position", "4/8"), row("race_speed", "178"), row("speed_unit", "MPH"),
                 row("drift_bonus", "+250", owner="marker_1"),
                 row("rival_distance", "45m", owner="marker_1") | {"box_2d": [400, 420, 435, 450]},
                 row("rival_distance", "45m", owner="marker_2") | {"box_2d": [400, 500, 435, 530]}]
        keys = {f["key"] for f in reads}
        empty = [row(k, status="not_visible", region="none", evidence="none")
                 for k in hud_reader._RACE_SURVEY if k not in keys]
        fields = hud_reader._normalize({"readings": reads + empty}, (1000, 500), racing=True)
        self.assertEqual([f["value"] for f in fields[:5]], [135.64, 4, 178, "MPH", 250])
        self.assertEqual([f["bbox_xyxy"] for f in fields[-2:]], [[420,200,450,218], [500,200,530,218]])
        for field in fields:
            _check_hud(field, (1000, 500))
        with self.assertRaises(GeminiError):
            hud_reader._normalize({"readings": reads}, racing=True)
        self.assertIsNone(hud_reader._number("race_timer", "02:65.64"))
        self.assertIsNone(hud_reader._number("race_position", "9/8"))
        self.assertTrue(hud_reader.racing_context({"generation": {"prompt": "给我生成一个极品飞车的游戏画面"}}))

    def test_typed_values_keep_raw_timer_currency_weapon_and_individual_scores(self):
        result = extracted(row("round_timer", "01:02"), row("money", "$1,750"), row("score_left", "0"),
                           row("score_right", "13"), row("active_weapon", "XM1014", region="bottom_right"),
                           row("player_score", "9", owner="Alice"), row("player_score", "10", owner="Bob"),
                           row("round_number", "ROUND 12"))
        self.assertEqual([r["key"] for r in result[:9]], list(hud_reader.CORE_FIELDS))
        self.assertEqual([(r["owner"], r["value"]) for r in result if "owner" in r], [("Alice", 9), ("Bob", 10)])
        by_key = {r["key"]: r for r in result}
        self.assertEqual(by_key["round_number"]["value"], 12)
        self.assertEqual((by_key["round_timer"]["value"], by_key["round_timer"]["unit"]), (62, "s"))
        self.assertEqual((by_key["money"]["raw_text"], by_key["money"]["value"]), ("$1,750", 1750))
        self.assertEqual(by_key["score_left"]["value"], 0)
        self.assertEqual(by_key["active_weapon"]["value"], "XM1014")

    def test_illegible_digits_absence_and_icon_observations_have_distinct_evidence(self):
        labels = extracted(row("money", "$I5?"), row("round_timer", "1:88"), row("health", "9?", status="unreadable"),
                           row("armor", "888", status="not_visible"), row("score_left", "", evidence="icon", icon="3"),
                           row("active_weapon", evidence="icon", icon="Knife", region="bottom_right"))
        by_key = {r["key"]: r for r in labels}
        for key in ("money", "round_timer", "health", "score_left"):
            self.assertEqual((by_key[key]["status"], by_key[key]["value"]), ("unreadable", None))
        self.assertEqual(by_key["money"]["raw_text"], "$I5?")
        self.assertEqual([by_key["armor"][k] for k in ("status", "value", "raw_text", "region", "evidence_type")],
                         ["not_visible", None, "", None, None])
        self.assertEqual(by_key["active_weapon"]["value"], "Knife")
        self.assertEqual(by_key["active_weapon"]["raw_text"], "")

    def test_incomplete_duplicate_or_unattributed_observations_are_rejected(self):
        with self.assertRaises(GeminiError):
            hud_reader._normalize({"readings": [row("health", "50")]})
        for invalid in ((row("money", "0"), row("money", "0")), (row("player_score", "0"),),
                        (row("money", "0", region="elsewhere"),), (row("nonsense", "34"),)):
            with self.subTest(invalid=invalid), self.assertRaises(GeminiError):
                extracted(*invalid)

    def test_read_uses_only_final_frame_and_open_schema_in_one_request(self):
        png = BytesIO()
        Image.new("RGB", (160, 100), "green").save(png, format="PNG")
        output = [{"type": "text", "text": json.dumps({"screen_type": "unknown", "regions": []})}]
        with patch.object(hud_reader.gemini, "interact", return_value=output) as model:
            labels = hud_reader.read_hud(png.getvalue(), model="fixture", api_key="test",
                                         racing=True, extra_keys=("fabricated_field",))
        model.assert_called_once()
        self.assertEqual(labels, [])
        kwargs = model.call_args.kwargs
        self.assertEqual(kwargs["model"], "fixture")
        schema = kwargs["response_format"]["schema"]
        field_schema = schema["properties"]["regions"]["items"]["properties"]["fields"]["items"]
        self.assertNotIn("enum", field_schema["properties"]["key"])
        self.assertNotIn("fabricated_field", kwargs["parts"][0]["text"])
        images = [Image.open(BytesIO(base64.b64decode(p["data"]))) for p in kwargs["parts"] if p["type"] == "image"]
        self.assertEqual(images[0].size, (160, 100))
        self.assertEqual(len(images), 1)
        self.assertTrue(all(im.getpixel((0, 0)) == (0, 128, 0) for im in images))
        for im in images:
            im.close()
        with patch.object(hud_reader.gemini, "interact", return_value=[{"type": "text", "text": "invalid"}]):
            with self.assertRaises(GeminiError):
                hud_reader.read_hud(png.getvalue(), model="fixture", api_key="test")

    def test_round_and_location_are_individually_checked_and_only_published_when_visible(self):
        fields = [row(key, status="not_visible", region="none", evidence="none") for key in hud_reader.CORE_FIELDS]
        with self.assertRaises(GeminiError):
            hud_reader._normalize({"readings": [*fields, row("round_number", "Round 7")]})
        labels = extracted(row("map_location", "Platform", region="top_left"), row("round_number", "Round 7"))
        self.assertEqual([(label["key"], label["value"]) for label in labels[9:]],
                         [("map_location", "Platform"), ("round_number", 7)])
        self.assertEqual(len(extracted()), len(hud_reader.CORE_FIELDS))

    def test_match_counters_presence_and_duplicate_roster_names(self):
        result = extracted(row("alive_total", "ALIVE: 23"), row("local_kills", "4 KILLS"),
                           row("minimap", evidence="icon", icon="map", region="top_right"),
                           row("health_bar", evidence="icon", icon="health", region="bottom_center"),
                           row("health", status="unreadable", evidence="icon", icon="bar"),
                           row("squad_member", "Sam", owner="roster_row_2"),
                           row("squad_member", "Sam", owner="roster_row_3"))
        labels = {r["key"]: r for r in result}
        self.assertEqual((labels["alive_total"]["value"], labels["local_kills"]["value"]), (23, 4))
        self.assertIs(labels["minimap"]["value"], True)
        self.assertIs(labels["health_bar"]["value"], True)
        self.assertIsNone(labels["health"]["value"])
        self.assertEqual([r["owner"] for r in result if r["key"] == "squad_member"], ["roster_row_2", "roster_row_3"])
        self.assertEqual(extracted(row("minimap", "100"))[-1]["status"], "unreadable")
        with self.assertRaises(GeminiError):
            extracted(row("squad_member", "Sam", owner=""))


def discovered(key, field_type, raw_text, box, **attributes):
    return {"key": key, "label": key.replace("_", " ").title(), "field_type": field_type,
            "raw_text": raw_text, "box_2d": box, "status": "observed", **attributes}


class HudDiscoveryTests(unittest.TestCase):
    def screen(self, screen_type, *fields):
        return {"screen_type": screen_type, "screen_label": "Item Shop", "screen_label_zh": "道具商店",
                "regions": [{"id": "product_grid", "label": "Products", "label_zh": "商品",
                             "box_2d": [100, 100, 950, 900], "fields": list(fields)}]}

    def test_open_screen_schema_preserves_individual_shop_fields_and_semantic_regions(self):
        fields = [
            discovered("product_name", "text", "铁盾", [225, 195, 254, 287], owner="card_1"),
            discovered("item_price", "number", "￥1,200", [255, 195, 280, 275], owner="card_1", unit="￥"),
            discovered("product_name", "text", "净化", [225, 405, 254, 470], owner="card_2"),
            discovered("item_price", "number", "￥1,200", [255, 405, 280, 485], owner="card_2", unit="￥"),
            discovered("discount", "number", "－12.5%", [550, 405, 580, 485], unit="%", label_zh="折扣"),
        ]
        screen = self.screen("item_shop", *fields)
        png = BytesIO()
        Image.new("RGB", (3000, 1500)).save(png, "PNG")
        discovery = [{"type":"text", "text":json.dumps(screen)}]
        detail = [{"type":"text", "text":json.dumps({"details": [], "additional_regions":[]})}]
        with (patch.object(hud_reader.gemini, "interact", side_effect=[discovery, detail]) as model,
              patch.object(hud_reader.hud_ocr, "evidence", return_value=[]),
              patch.object(hud_reader.hud_ocr, "refine_boxes")):
            report = hud_reader.read_hud(png.getvalue(), model="fixture", api_key="test", include_screen=True)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(report["screen_type"], "item_shop")
        self.assertEqual(report["screen_label_zh"], "道具商店")
        self.assertEqual(report["regions"], [{"id": "product_grid", "label": "Products", "label_zh": "商品",
                                             "bbox_xyxy": [300, 150, 2700, 1425]}])
        self.assertEqual([(f["key"], f["value"]) for f in report["fields"]],
                         [("product_name", "铁盾"), ("item_price", 1200), ("product_name", "净化"),
                          ("item_price", 1200), ("discount", -12.5)])
        self.assertEqual([f.get("owner") for f in report["fields"]], ["card_1","card_1","card_2","card_2",None])
        self.assertTrue(all(f["region_id"] == "product_grid" for f in report["fields"]))
        self.assertEqual(report["fields"][2]["bbox_xyxy"], [1215,337,1410,381])
        self.assertEqual(report["fields"][-1]["label_zh"], "折扣")

    def test_scoreboard_and_gauges_keep_typed_evidence_and_unreadable_rows(self):
        fields = [
            discovered("team_score", "number", "0", [180, 180, 200, 195], owner="Red"),
            discovered("team_score", "number", "42", [210, 185, 230, 205], owner="Blue"),
            discovered("objective_time", "timer", "1:23.45", [250, 180, 290, 300]),
            discovered("objectives_captured", "ratio", "3/12", [350, 180, 390, 300]),
            discovered("shield_gauge", "component", "", [400, 180, 450, 420]),
            discovered("supply", "number", "9?", [500, 180, 550, 205]),
            discovered("player_name", "text", "Al", [600, 180, 640, 250], status="unreadable", owner="row_1"),
        ]
        report = hud_reader.hud_discovery.normalize(self.screen("scoreboard", *fields), (1000, 1000))
        rows = report["fields"]
        self.assertEqual([(f["key"], f.get("owner")) for f in rows[:2]], [("team_score","Red"),("team_score","Blue")])
        self.assertEqual([f["value"] for f in rows], [0, 42, 83.45, 3, True, None, None])
        self.assertEqual((rows[2]["raw_text"], rows[2]["unit"], rows[3]["raw_text"]), ("1:23.45", "s", "3/12"))
        self.assertEqual((rows[4]["evidence_type"], rows[4]["raw_text"]), ("icon", ""))
        self.assertEqual([f["status"] for f in rows[-2:]], ["unreadable", "unreadable"])

    def test_repeated_owners_in_distinct_rows_stay_addressable(self):
        fields = [
            discovered("player_kills", "number", "2", [380, 400, 407, 426], owner="Lex"),
            discovered("player_kills", "number", "2", [320, 400, 347, 426], owner="Lex"),
        ]
        first, second = hud_reader.hud_discovery.normalize(self.screen("scoreboard", *fields), (1000, 500))["fields"]
        self.assertEqual((first["owner"], second["owner"]), ("Lex #2", "Lex #1"))
        self.assertNotEqual(first["bbox_xyxy"], second["bbox_xyxy"])

    def test_ammunition_requires_a_distinct_nearby_ammunition_cue(self):
        base = discovered("ammo_clip", "number", "30", [700, 680, 740, 730])
        good = {"context_kind":"ammo_icon", "context_text":"three cartridge glyphs", "context_box_2d":[706,645,733,675]}
        for cue in ({}, good | {"context_box_2d":[100,100,150,150]}, good | {"context_box_2d":base["box_2d"]},
                    good | {"context_text":"rifle slot"}, good | {"context_kind":"ammo_caption","context_text":"1"}):
            with self.subTest(cue=cue):
                field, = hud_reader.hud_discovery.normalize(self.screen("gameplay", base | cue), (1000,1000))["fields"]
                self.assertEqual((field["status"], field["value"]), ("unreadable", None))
        field, = hud_reader.hud_discovery.normalize(self.screen("gameplay", base | good), (1000,1000))["fields"]
        self.assertEqual((field["status"], field["value"], field["context_bbox_xyxy"]),
                         ("observed", 30, [645,706,675,733]))

    def test_invalid_evidence_never_becomes_a_region_level_or_guessed_field(self):
        for box in (None, [20,40,20,45], [999,460,1001,500], [10,20,30,"40"]):
            with self.subTest(box=box), self.assertRaises(GeminiError):
                field = discovered("menu_tab", "text", "talents", box)
                hud_reader.hud_discovery.normalize(self.screen("hero_selection", field), (1000, 500))

    def test_focused_pass_transforms_field_and_cue_boxes_and_discovers_new_regions(self):
        first = self.screen("shop", discovered("unselected_price", "number", "435", [500,500,525,540]))
        first["regions"][0]["box_2d"] = [400, 300, 700, 700]
        initial = hud_reader.hud_discovery.normalize(first, (1000,1000))
        views = {"product_grid":[200,300,800,800]}
        field = discovered("component_price", "number", "435", [400,500,450,567], owner="row_1_col_1")
        other = discovered("component_price", "number", "435", [400,740,450,807], owner="row_1_col_2")
        ammo = discovered("ammo_clip", "number", "8", [700,670,740,700],
                          context_kind="ammo_caption", context_text="AMMO", context_box_2d=[700,600,740,660])
        new = {"id":"status_strip", "label":"Status", "box_2d":[0,800,50,1000],
               "fields":[discovered("match_clock","timer","16:59",[1,945,45,998])]}
        detail = {"details":[{"region_id":"product_grid", "fields":[field,other,ammo]}], "additional_regions":[new]}
        merged = hud_reader.hud_detail.merge(initial, detail, views, (1000, 1000))
        self.assertEqual([f["key"] for f in merged["fields"]], ["component_price", "component_price",
                                                                 "ammo_clip", "match_clock"])
        self.assertEqual([f["bbox_xyxy"] for f in merged["fields"][:2]], [[500,500,541,525],[644,500,685,525]])
        self.assertEqual(merged["fields"][2]["context_bbox_xyxy"], [560,650,596,670])
        self.assertEqual(merged["fields"][-1]["value"], 1019)

    def test_focus_selection_depends_on_discovered_density_and_widget_positions(self):
        frame = {"screen_type":"unknown", "regions":[{"id":"progress","box_2d":[700,70,820,400],
                 "label":"Progress", "fields":[discovered("progress","number","50%",[730,90,764,125])]}]}
        size = 1000, 1000
        report = hud_reader.hud_discovery.normalize(frame, size)
        self.assertEqual(hud_reader.hud_detail.choose_views(report, frame["regions"], size), {})
        frame["regions"][0]["needs_detail"] = True
        box = hud_reader.hud_detail.choose_views(report, frame["regions"], size)["progress"]
        self.assertLess(box[0], 70)
        self.assertGreater(box[1], 600)
        self.assertGreater(box[2], 400)
        self.assertGreater(box[3], 820)

    def test_printed_toggle_decimal_comma_and_visible_multiplier(self):
        fields = [discovered("survey_state","component","Off",[500,500,525,540]),
                  discovered("accuracy","number","59,78%",[540,500,565,540]),
                  discovered("combo","number","16x",[570,500,595,540]),
                  discovered("score","number","39,046",[600,500,625,540])]
        actual = hud_reader.hud_discovery.normalize(self.screen("settings", *fields), (1000,1000))["fields"]
        self.assertEqual([(f["value"],f["field_type"],f["unit"]) for f in actual],
                         [("Off","text",None),(59.78,"number","%"),(16,"number","x"),(39046,"number",None)])

    def test_malformed_detail_row_keeps_valid_crop_and_full_frame_fields(self):
        initial = hud_reader.hud_discovery.normalize(self.screen("shop", discovered(
            "currency", "number", "500", [750,800,790,850])), (1000,1000))
        good = discovered("selected_product", "text", "盾", [100,400,200,500])
        detail = {"details":[{"region_id":"product_grid", "fields":[good, {**good, "box_2d":None}]}],
                  "additional_regions":[{}]}
        report = hud_reader.hud_detail.merge(initial, detail, {"product_grid":[0,0,700,500]}, (1000,1000))
        self.assertEqual(report["detail_status"], "partial")
        self.assertEqual([f["value"] for f in report["fields"]], ["盾",500])

    def test_repeated_cell_table_uses_actual_row_and_column_and_retains_identical_prices(self):
        initial = hud_reader.hud_discovery.normalize(self.screen("shop"), (1000,1000))
        table = {"id":"display_grid", "key":"item_price", "label":"Price", "field_type":"number", "cells":[
            {"box_2d":[100,640,150,700], "raw_text":"435"},
            {"box_2d":[100,240,150,300], "raw_text":"435"},
            {"box_2d":[500,240,550,300], "raw_text":"350"}]}
        detail = {"details":[{"region_id":"product_grid_detail_1", "fields":[], "tables":[table]}], "additional_regions":[]}
        report = hud_reader.hud_detail.merge(initial, detail, {"product_grid_detail_1":[100,100,600,600]}, (1000,1000))
        self.assertEqual([f["owner"] for f in report["fields"]],
                         ["display_grid row_1_col_2", "display_grid row_1_col_1", "display_grid row_2_col_1"])
        self.assertEqual([f["region_id"] for f in report["fields"]], ["product_grid"]*3)
        self.assertEqual(report["fields"][1]["bbox_xyxy"], [220,150,250,175])
        self.assertNotIn("detail_status", report)

    def test_cross_pass_tab_offsets_collapse_while_distinct_evidence_survives(self):
        initial = hud_reader.hud_discovery.normalize(self.screen("settings", discovered(
            "tab_sound", "text", "Sound", [180,300,210,400])), (1000,1000))
        detail = {"details":[{"region_id":"product_grid", "fields":[discovered(
            "sound_tab", "text", "Sound", [130,300,160,400])]}], "additional_regions":[]}
        report = hud_reader.hud_detail.merge(initial, detail, {"product_grid":[0,0,1000,1000]}, (1000,1000))
        self.assertEqual(len(report["fields"]), 1)
        first = report["fields"][0]
        rows = hud_reader.hud_detail.deduplicate_pixels([first, {**first, "key":"other"}, {**first, "bbox_xyxy":[1,2,3,4]}])
        self.assertEqual(len(rows), 2)

    def test_unknown_optical_cluster_requires_visual_region_and_field_confirmation(self):
        frame = self.screen("settings", discovered("price","number","50",[510,500,530,550]))
        frame["regions"][0]["box_2d"] = [400,400,600,600]
        report = hud_reader.hud_discovery.normalize(frame, (1000,1000))
        lines = [[{"text":"BUY", "box":[800,150,830,164]}, {"text":"now", "box":[840,151,875,163]}]]
        views = hud_reader.hud_detail.choose_views(report, frame["regions"], (1000,1000), lines)
        self.assertIn("additional_text_1", views)
        check = {"details":[{"region_id":"additional_text_1", "label":"Purchase actions", "fields":[
            discovered("purchase_button","text","BUY",[300,100,500,350])]},
                            {"region_id":"product_grid","fields":[]}], "additional_regions":[]}
        merged = hud_reader.hud_detail.merge(report, check, views, (1000,1000))
        self.assertEqual([(f["key"],f["raw_text"]) for f in merged["fields"]], [("purchase_button","BUY"),("price","50")])
        self.assertEqual(merged["regions"][-1]["label"], "Purchase actions")
        self.assertNotIn("detail_status", merged)

    def test_numbered_player_columns_link_to_named_row_and_conflicting_gauges_abstain(self):
        initial = hud_reader.hud_discovery.normalize(self.screen("results", discovered(
            "player_1_score","number","39,046",[400,100,430,180]), discovered(
            "hp","ratio","12/19",[600,400,630,490])), (1000,1000))
        reads = [discovered("player_1_name","text","Alice",[300,100,330,180]),
                 discovered("player_1_score","number","39,046",[368,100,398,180]),
                 discovered("health_ratio","ratio","12/18",[638,400,665,490])]
        detail = {"details":[{"region_id":"product_grid","fields":reads}], "additional_regions":[]}
        rows = hud_reader.hud_detail.merge(initial, detail, {"product_grid":[0,0,1000,1000]}, (1000,1000))["fields"]
        self.assertEqual([(f["key"],f.get("owner"),f["value"]) for f in rows],
                         [("player_name","Alice","Alice"),("player_score","Alice",39046),("health_ratio",None,None)])
        self.assertEqual(rows[-1]["status"], "unreadable")

    def test_finalization_can_reconcile_a_saved_receipt_without_another_provider_call(self):
        fields = [discovered("player_name_2","text","B",[550,450,570,480]),
                  discovered("player_score_2","number","24",[585,450,605,480]),
                  discovered("accuracy","ratio","59,78%",[620,450,640,510])]
        report = hud_reader.hud_discovery.normalize(self.screen("ranking", *fields), (1000,1000))
        saved = report["fields"][-1]
        saved.update(status="unreadable", value=None, field_type="ratio", unit=None)
        lines = [[{"text":"59,78%", "box":[450,620,510,640]}]]
        with patch.object(hud_reader.gemini, "interact", side_effect=AssertionError("unexpected model call")):
            hud_reader.finalize(report, Image.new("RGB", (1000,1000)), lines)
        self.assertEqual([(r["key"], r.get("owner"), r["value"]) for r in report["fields"]],
                         [("player_name","B","B"),("player_score","B",24),("accuracy",None,59.78)])
        self.assertEqual(saved["field_type"], "number")

    def test_multiple_optical_price_rows_signal_missing_coverage_without_inventing_readings(self):
        report = hud_reader.hud_discovery.normalize(self.screen("shop",
            discovered("item_price","number","200",[130,300,160,355])), (1000,1000))
        lines = [[{"text":"200","box":[left,top,left+30,top+15]}
                  for left in (190,350,510,690)] for top in (155,250,350)]
        hud_reader.hud_detail.mark_sparse_grids(report, lines)
        self.assertEqual(report["detail_status"], "partial")
        self.assertEqual(len(report["fields"]), 1)
