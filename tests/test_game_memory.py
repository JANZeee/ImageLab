import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import game_memory as memory
from game_edit import hud_digit_audit, pixel_labels, scene_generation
from game_edit.catalog import Catalog, RevisionConflict, digest


class GameMemoryTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        out = BytesIO()
        Image.new("RGB", (320, 180), "#547290").save(out, "PNG")
        self.raw = out.getvalue()
        self.meta = {
            "sha256": digest(self.raw),
            "source_url": "https://example.org/screenshots",
            "game": "pubg",
            "provider": "project_gallery",
        }
        self.ref = self.enterContext(patch.object(memory, "_sources", return_value=[(self.meta, self.raw)]))
        self.enterContext(patch.object(memory, "gemini_key", return_value="unit-test"))
        self.reader = self.enterContext(patch.object(memory, "_ask"))
        self.row = {
            "gameplay": True,
            "camera": "third_person",
            "typography": "sans",
            "panels": "transparent_overlay",
            "density": "moderate",
            "widgets": [{"widget": "ammo", "region": "bottom_center", "readout": "numeric_pair"}],
        }
        self.reader.return_value = self.row

    def test_two_independent_reads_only_store_common_closed_vocabulary_and_cache(self):
        first = {
            **self.row,
            "widgets": [*self.row["widgets"], {"widget": "score", "region": "top_left", "readout": "digits"}],
            "health_value": "75",
            "text": "24 COMBO",
        }
        self.reader.side_effect = [first, {**self.row, "density": "dense"}]
        result = memory.learn(self.catalog, "pubg")
        obs = result["observations"][0]
        self.assertEqual(obs["traits"]["widgets"], self.row["widgets"])
        self.assertEqual(obs["traits"]["density"], "unknown")
        self.assertNotIn("24 COMBO", json.dumps(obs))
        self.assertNotIn("health_value", obs["traits"])
        self.assertEqual(memory.learn(self.catalog, "pubg")["added"], 0)
        self.assertEqual(self.reader.call_count, 2)
        self.assertEqual(memory.reference(self.catalog, "pubg", obs["sha256"]), self.raw)
        self.assertIsNotNone(memory.recall(self.catalog, "PUBG 第三人称", 16 / 9))
        memory.enable(self.catalog, "pubg", obs["sha256"], False)
        self.assertIsNone(memory.recall(self.catalog, "PUBG", 16 / 9))
        memory.enable(self.catalog, "pubg", obs["sha256"], True)
        restarted = Catalog(self.catalog.dataset, self.catalog.runs)
        self.assertEqual(memory.recall(restarted, "PUBG", 16 / 9)["source_hashes"], [obs["sha256"]])

    def test_game_view_aspect_and_hidden_hud_are_scoped(self):
        memory.learn(self.catalog, "pubg")
        for prompt in (
            "Xonotic",
            "PUBG and Apex",
            "PUBG first person",
            "PUBG without any HUD",
            "绝地求生 隐藏界面",
        ):
            self.assertIsNone(memory.recall(self.catalog, prompt, 16 / 9), prompt)
        self.assertEqual(memory.detect_game("a crawl through a cave"), None)
        other = memory.recall(self.catalog, "绝地求生 第三人称", 4 / 3)
        self.assertEqual(other["anchors"], [])
        self.assertEqual(other["style"]["typography"], "sans")
        self.assertEqual(other["watch"], ["ammo"])

    def test_non_gameplay_and_changed_reference_cannot_be_used(self):
        self.reader.side_effect = [self.row, {**self.row, "gameplay": False}]
        obs = memory.learn(self.catalog, "pubg")["observations"][0]
        self.assertFalse(obs["enabled"])
        with self.assertRaises(ValueError):
            memory.enable(self.catalog, "pubg", obs["sha256"], True)
        self.ref.return_value = [({**self.meta, "sha256": "f" * 64}, self.raw)]
        with self.assertRaises(RevisionConflict):
            memory.learn(self.catalog, "pubg")

    def test_user_check_remembers_field_and_problem_without_reusing_the_failed_value(self):
        c = self.catalog.save(
            self.raw,
            self.raw,
            {
                "title": "StepMania",
                "source_kind": "generated_scene",
                "generation": {"prompt": "StepMania song"},
                "objects": [],
            },
        )
        rows = [
            {
                "field": "combo_counter",
                "status": "needs_review",
                "bbox_xyxy": [12, 12, 42, 66],
                "legibility": "ambiguous",
                "candidate": "24 COMBO",
                "observed_text": "",
            }
        ]
        with patch.object(pixel_labels, "report", return_value={"rows": rows}):
            memory.remember_check(self.catalog, "stepmania", c["id"], c["after_sha256"])
            with self.assertRaises(ValueError):
                memory.remember_check(self.catalog, "xonotic", c["id"], c["after_sha256"])
        profile = memory.recall(self.catalog, "StepMania", 16 / 9)
        self.assertEqual(profile["cautions"], [{"field": "combo", "reason": "incomplete_reading"}])
        self.assertEqual(profile["anchors"], [])
        self.assertNotIn("24", memory.guidance(profile))
        memory.enable(self.catalog, "stepmania", c["after_sha256"], False, "check")
        self.assertIsNone(memory.recall(self.catalog, "StepMania", 16 / 9))

    def test_normal_generation_replay_opt_out_and_blind_audit_boundary(self):
        memory.learn(self.catalog, "pubg")
        with (
            patch.object(scene_generation, "gemini_key", return_value="test"),
            patch.object(
                scene_generation.gemini, "generate_image_with_details", return_value=(self.raw, {})
            ) as draw,
        ):
            request = {
                "request_id": "job",
                "reference_policy": "none",
                "aspect_ratio": "16:9",
                "prompt": "PUBG third person",
            }
            c = scene_generation.generate(self.catalog, request)
            recipe = c["generation"]
            self.assertIn("ammo (bottom_center", recipe["model_prompt"])
            memory.enable(self.catalog, "pubg", digest(self.raw), False)
            self.assertEqual(scene_generation.generate(self.catalog, request)["generation"], recipe)
            self.assertEqual(draw.call_count, 1)
            memory.enable(self.catalog, "pubg", digest(self.raw), True)
            off = scene_generation.generate(
                self.catalog, {**request, "request_id": "off", "use_game_memory": False}
            )
            self.assertNotIn("game_memory", off["generation"])
            verbatim = scene_generation.generate(
                self.catalog, {**request, "request_id": "base"}, verbatim_prompt=True
            )
            self.assertEqual(verbatim["generation"]["model_prompt"], request["prompt"])
        regions = [{"id": "ammo_1", "kind": "ammo", "bbox_xyxy": [100, 60, 130, 75]}]
        with (
            patch.object(
                hud_digit_audit, "_locate", return_value=("other_or_unknown", regions, False)
            ) as locate,
            patch.object(
                hud_digit_audit,
                "_read_regions",
                return_value=[{"legibility": "clear", "observed_text": "17"}],
            ) as blind,
        ):
            report = hud_digit_audit.run(self.catalog, c["id"], c["after_sha256"])
        self.assertEqual(locate.call_args.args[2], recipe["game_memory"])
        self.assertEqual(len(blind.call_args.args), 3)
        self.assertEqual(blind.call_args.args[1], [[100, 60, 130, 75]])
        self.assertEqual(report["regions"][0]["observed_text"], "17")
        self.assertEqual(report["memory_source_hashes"], [digest(self.raw)])
