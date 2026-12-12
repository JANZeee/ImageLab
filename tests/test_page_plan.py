from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from game_edit import case_review, gameplay_fidelity, page_plan, reference_library, scene_generation
from game_edit.catalog import Catalog, RevisionConflict, digest


class PagePlanTests(unittest.TestCase):
    def test_type_and_modalities_from_the_prompt(self):
        for brief, game, page, depth, semantic in (
            ("OpenTTD 车辆采购窗口", "openttd", "shop", "not_applicable", "visible_world"),
            ("OpenTTD settings window", "openttd", "settings", "not_applicable", "not_applicable"),
            ("Wesnoth recruit units dialog", "wesnoth", "shop", "not_applicable", "visible_world"),
            ("韦诺之战 对战", "wesnoth", "gameplay", "not_applicable", "scene"),
            ("SuperTuxKart main menu with a settings button", "supertuxkart", "main_menu", "not_applicable", "not_applicable"),
            ("SuperTuxKart race results over the track", "supertuxkart", "results", "visible_world", "visible_world"),
            ("STK active race, no results screen", "supertuxkart", "gameplay", "scene", "scene"),
            ("英雄联盟全屏商城", "lol", "shop", "not_applicable", "not_applicable"),
            ("An unfamiliar puzzle game settings page", None, "settings", "not_applicable", "not_applicable"),
            ("PUBG loading page", "pubg", "unknown", "not_applicable", "not_applicable"),
            ("SuperTuxKart 刚冲线，屏幕列出每位车手的名次和总用时", "supertuxkart","results","not_applicable","not_applicable"),
            ("OpenTTD 在机库里选择准备购买的机车，旁边有造价和年费", "openttd","shop","not_applicable","visible_world"),
            ("Wesnoth pause page", "wesnoth","unknown","not_applicable","not_applicable"),
        ):
            with self.subTest(brief=brief):
                p = page_plan.classify(brief)
                self.assertEqual((p["game"], p["page_type"], p["modalities"]["depth"], p["modalities"]["semantic"]),
                                 (game, page, depth, semantic))
        self.assertIn("available_gold", page_plan.classify("Wesnoth 招募")["fields"])
        for no_hud in ("SuperTuxKart gameplay with the HUD hidden", "游玩画面，无 HUD"):
            plan = page_plan.classify(no_hud)
            self.assertIn("world_object", plan["fields"])
            self.assertNotIn("native_readout", page_plan.reader_guidance(plan))
        p = page_plan.classify("OpenTTD train purchase: 43,500")
        self.assertIn("purchase_cost", page_plan.reader_guidance(p))
        self.assertNotIn("43,500", page_plan.reader_guidance(p))
        self.assertEqual(page_plan.classify("深海远航商城", registered_games={"deep-voyage":["深海远航"]})["game"],
                         "deep-voyage")

    def test_automatic_reference_is_same_game_and_page_with_identical_preview(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(root, root / "runs")
        folder = root / "reference-library/pages"
        (folder / "frames").mkdir(parents=True)
        frames = []
        for game, page, color in (("openttd","gameplay","green"), ("openttd","settings","blue"), ("wesnoth","settings","red")):
            buf = BytesIO()
            Image.new("RGB",(64,48),color).save(buf,format="PNG")
            raw = buf.getvalue()
            fid = game + "-" + page
            name = "frames/" + fid + ".png"
            (folder / name).write_bytes(raw)
            frames.append({"game":game, "page_type":page, "id":fid, "file":name, "size":[64,48],
                           "sha256":digest(raw), "source_url":"https://example.org/test", "license":"fixture",
                           "attribution":"fixture", "title":fid})
        (folder / "catalog.json").write_text(json.dumps({"library_version":"test", "frames":frames}))
        brief = "OpenTTD settings page"
        preview = scene_generation.reference_preview(catalog, {"prompt":brief})
        self.assertEqual(preview["selection"]["pool"], ["openttd-settings"])
        self.assertEqual(reference_library.select_reference(root, "OpenTTD title screen", "auto")[1]["status"],"no_match")
        self.assertIsNone(reference_library.select_reference(root, "PUBG loading page", "auto")[0])
        self.enterContext(patch("game_edit.settings_store.read", return_value={}))
        self.enterContext(patch.object(scene_generation, "gemini_key", return_value="fixture"))
        draw = self.enterContext(patch.object(scene_generation.gemini,"generate_from_reference_with_details",return_value=(raw,{})))
        result = scene_generation.generate(catalog, {"prompt":brief})
        recipe = result["generation"]
        self.assertEqual(recipe["reference_selection"], preview["selection"])
        self.assertEqual(recipe["page_plan"], preview["page_plan"])
        self.assertEqual(draw.call_args.args[0], (folder / frames[1]["file"]).read_bytes())
        self.assertIn("settings", recipe["model_prompt"])
        self.assertNotIn("playable area", recipe["model_prompt"])
        with patch("game_edit.gameplay_sources.search_gameplay", side_effect=AssertionError("wrong page")):
            audit = gameplay_fidelity.run(catalog, {"case_id":result["id"], "after_sha256":result["after_sha256"],
                                                    "game":"openttd","repair":True})["report"]
        self.assertEqual((audit["status"], sum(audit["usage"].values())), ("insufficient_evidence", 0))

        correction = {"game":"The Battle for Wesnoth", "page_type":"settings"}
        spec = {"prompt":"OpenTTD gameplay", "page_plan_override":correction}
        with patch("game_edit.reference_library.select_reference", side_effect=AssertionError("plan preview read pixels")):
            plan = scene_generation.plan_preview(catalog, spec)["page_plan"]
        self.assertEqual((plan["game"], plan["page_type"]), ("wesnoth", "settings"))
        ref_preview = scene_generation.reference_preview(catalog, spec)
        self.assertEqual(ref_preview["page_plan"], plan)
        self.assertEqual(ref_preview["selection"]["selected_id"], "wesnoth-settings")
        payload = {**spec, "request_id":"corrected"}
        corrected = scene_generation.generate(catalog, payload)
        record = corrected["generation"]
        self.assertEqual(record["page_plan"], plan)
        self.assertEqual(record["page_plan_override"], correction)
        self.assertEqual(record["reference_selection"], ref_preview["selection"])
        self.assertEqual(record["prompt"], "OpenTTD gameplay")
        self.assertIn(record["effective_brief"], record["model_prompt"])
        self.assertEqual(case_review._intent(corrected), record["effective_brief"])
        self.assertEqual(catalog.generation_origin(catalog.get(corrected["id"]))["page_plan"], plan)
        self.assertEqual(scene_generation.generate(catalog, payload)["id"], corrected["id"])
        with self.assertRaises(RevisionConflict):
            scene_generation.generate(catalog, {**payload, "page_plan_override":{"page_type":"shop"}})

    def test_preview_can_correct_unregistered_game_and_rejects_observation_injection(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(root, root / "runs")
        brief = "a screen after a race"
        corrections = {"game":"Forza Horizon 5", "page_type":"settings"}
        plan = scene_generation.plan_preview(catalog, {"prompt":brief,"page_plan_override":corrections})["page_plan"]
        self.assertEqual((plan["game"], plan["fields"], plan["modalities"]["depth"]),
                         ("fh5", ["option_label","option_value","selected_tab"], "not_applicable"))
        self.assertEqual(page_plan.classify(brief, override={"game":"My Game","page_type":"gameplay"})["game"], "My Game")
        for invalid in (None, {}, {"page_type":"other"}, {"game":"../fixtures"}, {"fields":["ON"]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                scene_generation.plan_preview(catalog, {"prompt":brief,"page_plan_override":invalid})


if __name__ == "__main__":
    unittest.main()
