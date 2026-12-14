"""One-shot generation planning, with no network calls or model credentials."""

import json
import tempfile
from zipfile import ZipFile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import frame_annotations as fa, people_plan, scene_generation
from game_edit.catalog import Catalog, RevisionConflict


class PeoplePlanTests(unittest.TestCase):
    prompt = ("Cyberpunk 2077 gameplay in Night City. Exactly four clearly visible pedestrians "
              "walk along a wet street. Two vehicles pass by. HUD shows 180/240.")

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        self.enterContext(patch("game_edit.settings_store.active", return_value={}))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("offline test")))
        self.enterContext(patch.object(scene_generation, "gemini_key", return_value="fixture"))
        image = BytesIO()
        # A blank output must never acquire labels just because the plan asked for people.
        Image.new("RGB", (320, 180), "navy").save(image, format="PNG")
        self.draw = self.enterContext(patch.object(scene_generation.gemini, "generate_image_with_details",
                                                   return_value=(image.getvalue(), {})))

    def preview(self, prompt, **options):
        return scene_generation.plan_preview(self.catalog, {"prompt": prompt, "aspect_ratio": "16:9",
                                                            **options})["people_plan"]

    def generate(self, **options):
        return scene_generation.generate(self.catalog, {
            "prompt": self.prompt, "aspect_ratio": "16:9", "reference_policy": "none",
            "use_game_memory": False, **options})

    def test_preview_uses_explicit_counts_and_categories(self):
        for prompt, count, category in (
            ("Gameplay with one player", 1, "player"),
            ("游玩画面，有两名行人走在路上", 2, "pedestrian"),
            ("战场上有3名玩家", 3, "player"),
            (self.prompt, 4, "pedestrian"),
            ("Five people walking along a river", 5, "person"),
            ("Gameplay with six pedestrians", 6, "pedestrian"),
            ("Gameplay with 7 players", 7, "player"),
            ("游玩画面中有八个人", 8, "person"),
        ):
            with self.subTest(prompt=prompt):
                plan = self.preview(prompt)
                self.assertEqual(plan["source"], "auto")
                targets = plan["targets"]
                self.assertEqual(len(targets), count)
                for i, row in enumerate(targets, 1):
                    self.assertEqual((row["id"], row["category"]), (f"person-{i}", category))
                    x, y, r, b = row["bbox_xyxy"]
                    self.assertTrue(all(type(v) is int for v in (x, y, r, b)))
                    self.assertTrue(0 <= x < r <= 1000 and 0 <= y < b <= 1000)
                    self.assertGreaterEqual(r - x, 24)
                    self.assertGreaterEqual(b - y, 55)
        self.draw.assert_not_called()

    def test_menu_and_hud_counts_do_not_create_targets(self):
        for prompt in ("PUBG gameplay HUD with 37 players remaining", "Gameplay, no pedestrians",
                       "Main menu showing 3 players", "结算页面有三名玩家", "Gameplay with 2 cars"):
            with self.subTest(prompt=prompt):
                self.assertIsNone(self.preview(prompt))
        self.assertIsNone(self.preview(self.prompt, page_plan_override={"page_type": "settings"}))
        self.draw.assert_not_called()

    def test_preview_matches_one_draw_and_persisted_plan_without_fake_labels(self):
        plan = self.preview(self.prompt)
        self.assertIsNotNone(plan)
        self.draw.assert_not_called()
        case = self.generate()
        self.draw.assert_called_once()
        sent = self.draw.call_args.args[0]
        saved = self.catalog.get(case["id"]).data
        self.assertEqual(saved["generation"]["people_plan"], plan)
        self.assertEqual(saved["generation"]["model_prompt"], sent)
        self.assertEqual(saved["generation"]["prompt"], self.prompt)
        for target in plan["targets"]:
            for value in target["bbox_xyxy"]:
                self.assertRegex(sent, rf"(?<!\d){value}(?!\d)")
        self.assertFalse(saved["has_object_reference"])
        self.assertEqual(saved["objects"], [])

    def test_explicit_layout_is_idempotent_and_distinct_from_auto_and_disabled(self):
        row = {"category": "pedestrian", "bbox_xyxy": [132, 304, 237, 795]}
        payload = {"request_id": "manual-plan", "people_layout": [row]}
        case = self.generate(**payload)
        plan = case["generation"]["people_plan"]
        self.assertEqual(plan["source"], "manual")
        self.assertEqual(plan["targets"], [{"id": "person-1", **row}])
        self.assertEqual(case["id"], self.generate(**payload)["id"])
        for change in ({}, {"people_layout": []},
                       {"people_layout": [{**row, "bbox_xyxy": [133, 304, 237, 795]}]}):
            with self.subTest(change=change), self.assertRaises(RevisionConflict):
                self.generate(request_id="manual-plan", **change)
        self.draw.assert_called_once()
        disabled = self.generate(people_layout=[])
        self.assertIsNone(disabled["generation"].get("people_plan"))
        self.assertEqual(self.draw.call_count, 2)

    def test_guide_is_conditioning_input_for_a_single_render_and_checked_on_replay(self):
        with patch.object(scene_generation.gemini, "generate_with_people_guide",
                          return_value=self.draw.return_value) as guided:
            saved = self.generate(people_guide=True, request_id="with-guide")
            self.assertEqual(self.generate(people_guide=True, request_id="with-guide")["id"], saved["id"])
            guided.assert_called_once()
        self.draw.assert_not_called()
        pair = self.catalog.get(saved["id"])
        path = pair.asset("people-guide")
        self.assertEqual(path.read_bytes(), guided.call_args.args[0])
        self.assertEqual(pair.asset("after").read_bytes(), self.draw.return_value[0])
        self.assertEqual(guided.call_args.args[1], saved["generation"]["model_prompt"])
        self.assertIsNone(guided.call_args.kwargs["reference"])
        path.write_bytes(b"changed")
        with self.assertRaises(RevisionConflict):
            self.generate(people_guide=True, request_id="with-guide")
        with self.assertRaises(ValueError):
            self.generate(people_guide=True, people_layout=[])
        with self.assertRaises(ValueError):
            self.generate(people_guide=1)

    def test_verification_is_one_to_one_and_does_not_silently_move_the_target(self):
        request = [{"category":"player","bbox_xyxy":[100,200,200,600]},
                   {"category":"pedestrian","bbox_xyxy":[210,200,310,600]},
                   {"category":"person","bbox_xyxy":[600,200,700,600]}]
        plan = people_plan.prepare("test", {"page_type":"gameplay"}, "16:9", request)
        objects = [{"id":"A","category":"pedestrian","status":"supported","bbox_xyxy":[50,50,100,150]},
                   {"id":"B","category":"player","status":"supported","bbox_xyxy":[320,50,370,150]},
                   {"id":"C","category":"pedestrian","status":"needs_review","bbox_xyxy":[105,50,155,150]}]
        check = people_plan.compare(plan, (500,250), objects)
        self.assertEqual([r["status"] for r in check["checks"]], ["wrong_category","unconfirmed","offset"])
        self.assertEqual(check["checks"][2]["planned_xyxy"],[300,50,350,150])
        self.assertEqual(check["checks"][2]["observed_xyxy"],[320,50,370,150])
        self.assertEqual(check["matched"],0)
        one = [{"id":"D","category":"player","status":"supported","bbox_xyxy":[60,50,145,150]}]
        result = people_plan.compare(plan, (500,250), one)
        self.assertEqual(sum("observed_id" in r for r in result["checks"]),1)

    def test_recovery_uses_planned_crops_and_exports_only_measured_people(self):
        saved = self.generate(people_layout=[{"category":"pedestrian","bbox_xyxy":[100,200,200,800]}])
        pair = self.catalog.get(saved["id"])
        box = [35,39,66,147]
        found = {"id":"R","category":"people","bbox_xyxy":box}
        checks = [{"objects":[], "coverage":"supported", "coverage_evidence":"empty"},
                  {"objects":[{**found,"category":"pedestrian","status":"supported"}], "coverage":"supported"}]
        with (patch.object(fa,"annotate_people",return_value={"people_detection":{"objects":[]}}),
              patch.object(fa,"_verify_players",side_effect=checks) as verify,
              patch.object(fa,"_recover_players",return_value=[found]) as recover):
            people = fa._players(self.catalog, pair, Image.new("RGB",(320,180)))
        recover.assert_called_once()
        self.assertEqual(recover.call_args.kwargs["regions"],[[32,36,64,144]])
        self.assertEqual(verify.call_count,2)
        self.assertEqual(people["layout_check"]["matched"],1)
        report = {"players":people,"image_size":[320,180],"ocr":{},"status":"ready"}
        with patch.object(fa, "status", return_value=report):
            raw = fa.export(self.catalog,saved["id"],saved["after_sha256"])
        with ZipFile(BytesIO(raw)) as bundle:
            detail = json.loads(bundle.read("people-layout.json"))
            self.assertEqual(detail["verified_people"][0]["bbox_xyxy"],box)
            self.assertNotIn("yolo/labels/image.txt",bundle.namelist())
            self.assertEqual(bundle.read("people_yolo/labels/image.txt").split()[1],b"0.15781250")
        people["coverage"]="possibly_missing"
        with patch.object(fa, "status", return_value=report):
            with ZipFile(BytesIO(fa.export(self.catalog,saved["id"],saved["after_sha256"]))) as bundle:
                self.assertNotIn("people_yolo/labels/image.txt",bundle.namelist())

    def test_malformed_or_ineligible_layout_never_reaches_provider(self):
        row = {"category": "player", "bbox_xyxy": [100, 200, 200, 400]}
        bad_boxes = ([0, 0, 23, 150], [0, 0, 51, 54], [0, 0, 1, 2, 3], [-1, 0, 50, 100],
                     [0, 0, 200, 1001], [0, 0, 40.0, 100], [False, 0, 40, 100], [100, 0, 45, 200])
        invalid = [None, False, row, [None], [{**row, "id": "forged"}], [{**row, "category": "vehicle"}],
                   [row, {**row, "bbox_xyxy": [140, 200, 240, 400]}],
                   [{**row, "bbox_xyxy": [110, 210, 150, 270]}, row],
                   [{**row, "bbox_xyxy": [100*i, 0, 100*i+50, 200]} for i in range(9)]]
        invalid.extend([{**row, "bbox_xyxy": box}] for box in bad_boxes)
        for layout in invalid:
            with self.subTest(layout=layout), self.assertRaises(ValueError):
                self.generate(people_layout=layout)
        with self.assertRaises(ValueError):
            self.generate(people_layout=[row], page_plan_override={"page_type": "main_menu"})
        self.draw.assert_not_called()
