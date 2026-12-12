import base64
import contextlib
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from game_edit.catalog import Catalog, RevisionConflict, default_dataset, digest
from game_edit.cli import main
from game_edit.intent import edit_intent, parse_bar_intent, resolve_target, verify_case


class IntentTests(unittest.TestCase):
    def test_english_instructions_preserve_targets_and_numeric_guards(self):
        for english, chinese in (
            ("Set health to 65%", "把血量改为65%"),
            ("Set the selected character's health to 65%", "把选中角色的血量改为65%"),
            ("Increase the leftmost energy bar from 20% to 45%", "把最左的能量条从20%升到45%"),
            ("Change Unit-A's health from 70% to 80%", "把Unit-A的血量从70%改为80%"),
        ):
            with self.subTest(english=english):
                self.assertEqual(parse_bar_intent(english), parse_bar_intent(chinese))
        with self.assertRaises(ValueError):
            parse_bar_intent("Set health to 101%")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict("os.environ", {"RAZERIMAGELAB_SETTINGS_DIR": str(Path(tmp.name) / "settings")}))
        self.catalog = Catalog(default_dataset(), Path(tmp.name))

    def linked_source(self):
        return self.catalog.hud_edit(
            {
                "case_id": "game-dock-01",
                "frame": "after",
                "owner_id": "robot-1",
                "hp": 18,
                "x": 442,
                "y": 214,
                "width": 104,
            }
        )

    def test_update_keeps_existing_owner_and_geometry_and_persists_actual_changes(self):
        parent = self.linked_source()
        original = self.catalog.get(parent["id"]).asset("after").read_bytes()
        saved = edit_intent(
            self.catalog,
            {
                "case_id": parent["id"],
                "target_id": "robot-1",
                "instruction": "请把选中角色的血量从18％改为百分之六十五",
                "annotation_revision": None,
                "after_sha256": digest(original),
            },
        )
        observed = verify_case(self.catalog, saved["id"])
        self.assertEqual(
            (observed["target_id"], observed["owner_id"]), ("hud-1", "robot-1")
        )
        self.assertEqual(
            (observed["filled_pixels"], observed["capacity_pixels"]), (65, 100)
        )
        self.assertEqual(observed["changed_bbox_xyxy"], [462, 216, 509, 224])
        self.assertEqual(saved["objects"][0]["bbox_xyxy"], [442, 214, 546, 226])
        self.assertEqual(saved["objects"][0]["attributes"]["hp"], 65)
        self.assertEqual(saved["target_ids"], ["hud-1"])
        self.assertEqual(
            self.catalog.get(parent["id"]).asset("after").read_bytes(), original
        )
        same = edit_intent(
            self.catalog, {"case_id": saved["id"], "instruction": "把血量设为65%"}
        )
        self.assertEqual(same["operation"], "no_change")
        self.assertEqual(same["target_ids"], [])
        self.assertIsNone(verify_case(self.catalog, same["id"])["changed_bbox_xyxy"])

    def test_rejects_wrong_source_version_direction_ownership_and_unsupported_commands(
        self,
    ):
        parent = self.linked_source()
        for text in (
            "把血量从50%改为65%",
            "把血量降到65%",
            "不要把血量设为0%",
            "把血量改成65%再把能量改成20%",
            "加一个65%的血条",
            "把血量设为-3%",
            "把血量设为101%",
            "把血量设为6.5%",
            "把能量条改为65%",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                edit_intent(
                    self.catalog, {"case_id": parent["id"], "instruction": text}
                )
        for key, stale in (("after_sha256", "x"), ("annotation_revision", "v99")):
            with self.subTest(key=key), self.assertRaises(RevisionConflict):
                edit_intent(
                    self.catalog,
                    {
                        "case_id": parent["id"],
                        "instruction": "把血量设为65%",
                        key: stale,
                    },
                )
        self.assertEqual(len(list(self.catalog.imports.glob("*/case.json"))), 1)

    def test_resolves_explicit_ids_and_rejects_ambiguous_or_conflicting_selection(self):
        actor = {"id": "robot-1", "category": "robot"}
        bar = {
            "id": "a",
            "category": "health_bar",
            "owner_id": "robot-1",
            "bbox_xyxy": [2, 2, 16, 9],
        }
        second = {**bar, "id": "b", "bbox_xyxy": [20, 2, 34, 9]}
        objects = [actor, bar, second]
        self.assertEqual(
            resolve_target(parse_bar_intent("把最右侧的血量改到50%"), objects, None)[0][
                "id"
            ],
            "b",
        )
        self.assertEqual(
            resolve_target(parse_bar_intent("把 a 的血量改到0%"), objects, "robot-1")[
                0
            ]["id"],
            "a",
        )
        for text, selected in (
            ("把血量改为50%", None),
            ("把选中角色的血量改为65%", "robot-1"),
            ("把 a 的血量改为65%", "b"),
            ("把最上方的血量改为0%", None),
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                resolve_target(parse_bar_intent(text), objects, selected)

    def test_unannotated_upload_discovers_spatial_target_without_inventing_owner(self):
        first = self.linked_source()
        second = self.catalog.hud_edit(
            {
                "case_id": first["id"],
                "frame": "after",
                "hp": 100,
                "width": 104,
                "x": 8,
                "y": 5,
            }
        )
        raw = self.catalog.get(second["id"]).asset("after").read_bytes()
        upload = {
            "frame": "upload",
            "source_image": "data:image/png;base64," + base64.b64encode(raw).decode(),
        }
        with self.assertRaisesRegex(ValueError, "多个候选"):
            edit_intent(self.catalog, {**upload, "instruction": "把血量改为65%"})
        result = edit_intent(
            self.catalog, {**upload, "instruction": "把最左侧的血量改为65%"}
        )
        self.assertEqual(result["verification"]["bbox_xyxy"], [8, 5, 112, 17])
        self.assertIsNone(result["intent_plan"]["owner_id"])
        self.assertEqual(result["intent_plan"]["target_basis"], "pixel_template")
        self.assertTrue(
            verify_case(self.catalog, result["id"])["outside_fill_unchanged"]
        )

    def test_changed_annotation_fails_separate_reverification(self):
        parent = self.linked_source()
        saved = edit_intent(
            self.catalog, {"case_id": parent["id"], "instruction": "把血条改到50%"}
        )
        items = deepcopy(saved["objects"])
        items[0]["bbox_xyxy"][0] -= 1
        self.catalog.annotate(
            {"case_id": saved["id"], "objects": items, "annotation_revision": None}
        )
        with self.assertRaises(ValueError):
            verify_case(self.catalog, saved["id"])

    def test_cli_persists_pack_scoped_energy_and_rechecks(self):
        if not (default_dataset() / "packs/stunt-rally/pairs.json").is_file():
            self.skipTest("Requires the optional Stunt Rally fixture pack")
        opts = ["--runs-dir", str(self.catalog.runs), "--pack", "stunt-rally"]
        reply = [{"type": "text", "text": '{"operation":"set_energy","requested_percent":65}'}]
        with (contextlib.redirect_stdout(io.StringIO()),
              patch.dict("os.environ", {"GEMINI_API_KEY": "intent-fixture", "GEMINI_PLANNER_MODEL": "gemini-test-planner"}),
              patch("game_edit.gemini.interact", return_value=reply) as planner):
            self.assertEqual(
                main(
                    [
                        "intent",
                        "sr3-aln1-alienbase",
                        "--intent",
                        "把能量条改为65%",
                        *opts,
                    ]
                ),
                0,
            )
        planner.assert_called_once()
        rally = self.catalog.select_pack("stunt-rally")
        case = next(
            p
            for p in rally.entries().values()
            if p.data.get("source_kind") == "local_intent"
        )
        self.assertEqual(case.data["objects"][0]["attributes"]["percent"], 65)
        self.assertEqual(case.data["model_inference"]["model"], "gemini-test-planner")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["verify-intent", case.data["id"], *opts]), 0)
        self.assertEqual(json.loads(output.getvalue())["status"], "pass")
        self.assertNotIn(case.data["id"], self.catalog.entries())

    def test_cli_rules_mode_skips_model_inference(self):
        if not (default_dataset() / "packs/stunt-rally/pairs.json").is_file():
            self.skipTest("Requires the optional Stunt Rally fixture pack")
        with contextlib.redirect_stdout(io.StringIO()), patch("game_edit.gemini.interact") as planner:
            self.assertEqual(main(["intent", "sr3-aln1-alienbase", "--pack", "stunt-rally", "--rules",
                                   "--intent", "把能量条改为65%", "--runs-dir", str(self.catalog.runs)]), 0)
        planner.assert_not_called()
        [case] = [p for p in self.catalog.select_pack("stunt-rally").entries().values()
                  if p.data.get("source_kind") == "local_intent"]
        self.assertNotIn("model_inference", case.data)

    def test_later_hud_insertions_keep_existing_visible_owner_and_bar_as_context(self):
        first = self.linked_source()
        second = self.catalog.hud_edit(
            {
                "case_id": first["id"],
                "frame": "after",
                "hp": 90,
                "width": 104,
                "x": 4,
                "y": 4,
            }
        )
        self.assertEqual(len(second["target_ids"]), 1)
        kept = {o["id"]: o for o in second["objects"]}
        self.assertEqual(kept["hud-1"]["owner_id"], "robot-1")
        with self.assertRaisesRegex(ValueError, "多个"):
            edit_intent(
                self.catalog, {"case_id": second["id"], "instruction": "把血量改为50%"}
            )
        updated = edit_intent(
            self.catalog,
            {
                "case_id": second["id"],
                "target_id": "robot-1",
                "instruction": "把选中角色的血量改为50%",
            },
        )
        self.assertEqual(updated["intent_plan"]["target_id"], "hud-1")
        self.assertEqual(verify_case(self.catalog, updated["id"])["filled_pixels"], 50)
        # A user's partial reference contains only the right bar. Resolve a spatial
        # instruction against the pixels too, without assigning that owner to the left bar.
        self.catalog.annotate(
            {"case_id": second["id"], "objects": [kept["robot-1"], kept["hud-1"]]}
        )
        left = edit_intent(
            self.catalog,
            {"case_id": second["id"], "instruction": "把最左侧的血量改为35%"},
        )
        self.assertEqual(left["verification"]["bbox_xyxy"][:2], [4, 4])
        self.assertIsNone(left["intent_plan"]["owner_id"])
