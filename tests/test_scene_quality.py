import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import case_review, review, scene_generation, scene_quality
from game_edit.catalog import Catalog
from game_edit.gemini import GeminiError


def png(color):
    buffer = BytesIO()
    Image.new("RGB", (100, 60), color).save(buffer, format="PNG")
    return buffer.getvalue()


def reply(checks):
    body = {"checks": {"intent_match": "pass", "scene_preserved": "pass"},
            "reasons": ["场景视角合理"], "annotations": [], "scene_checks": checks}
    return [{"type": "text", "text": json.dumps(body)}]


def hud_report(readings):
    return {"hud_layout": {"status": "pass", "evidence": "顶部单条，底部一条。"},
            "hud_text": {"status": "pass", "evidence": "读取可见状态文字。", "readings": readings}}


class SceneQualityTests(unittest.TestCase):
    def test_reference_generation_and_independent_recheck_preserve_evidence_and_enforce_spelling(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(root, root / "runs")
        self.enterContext(patch("game_edit.settings_store.read", return_value={}))
        self.enterContext(patch.object(scene_generation, "gemini_key", return_value="fixture"))
        self.enterContext(patch.object(case_review, "gemini_key", return_value="fixture"))
        self.enterContext(patch.object(scene_generation, "image_model", return_value="draw"))
        self.enterContext(patch.object(case_review, "vision_model", side_effect=lambda role: "vlm-" + role))
        model_image = png("green")
        draw = self.enterContext(patch.object(scene_generation.gemini, "generate_from_reference_with_details",
                                              return_value=(model_image, {})))
        ref = catalog.save(png("red"), png("red"), {"title": "source", "objects": []})
        prompt = "An isometric transport-management game with controls labeled TRACK and ROAD."
        case = scene_generation.generate(catalog, {"prompt": prompt, "request_id": "test-transport",
                                         "reference": {"case_id": ref["id"], "frame": "before"}})
        self.assertEqual(case["generation"]["quality_profile"], "transport_hud")
        self.assertIn("after the map", draw.call_args.args[2])
        self.assertTrue(draw.call_args.args[2].endswith(prompt))
        partial = hud_report([{"requested": "TRACK", "observed": "TRACK"}])
        misspelled = hud_report([{"requested": "TRACK", "observed": "TRACK"}, {"requested": "ROAD", "observed": "RODA"}])
        with patch.object(review, "interact", side_effect=[reply(partial), reply(misspelled)]) as vlm:
            first = case_review.check_case(catalog, case, "review")["semantic_review"]
            cached = case_review.check_case(catalog, case, "review")["semantic_review"]
            second = case_review.check_case(catalog, case, "recheck")["semantic_recheck"]
        self.assertEqual(first, cached)
        self.assertEqual((first["status"], second["status"]), ("needs_review", "fail"))
        self.assertIn("ROAD", first["scene_checks"]["hud_text"]["evidence"])
        self.assertIn("RODA", second["scene_checks"]["hud_text"]["evidence"])
        self.assertEqual([v["bbox_xyxy"] for v in first["scene_detail_views"]], [[0, 0, 100, 12], [0, 48, 100, 60]])
        self.assertEqual(draw.call_count, 1)
        self.assertEqual(vlm.call_count, 2)
        for call in vlm.call_args_list:
            parts = call.kwargs["parts"]
            self.assertEqual(sum(p["type"] == "image" for p in parts), 4)
            self.assertNotIn("RODA", parts[0]["text"])
            self.assertIn("scene_checks", call.kwargs["response_format"]["schema"]["required"])

    def test_grounded_crate_and_ambiguous_outline_are_independent(self):
        intent = "Luanti 体素洞穴，地面放一个木箱。"
        profile = scene_quality.profile_for(intent)
        self.assertEqual(profile, "voxel_crate")
        checks = {"crate_contact": {"status": "needs_review", "evidence": "底边疑似选中框，不能确认空隙。"},
                  "crate_shadow": {"status": "pass", "evidence": "短暗部接触地砖。"}}
        with patch.object(review, "interact", return_value=reply(checks)) as vlm:
            record = review.review_edit(None, "image/png", png("red"), intent,
                                        api_key="fixture", model="judge", scene_profile=profile)
        self.assertEqual(record["status"], "needs_review")
        self.assertEqual(record["scene_checks"], checks)
        self.assertIn("单凭描边不能判定悬浮", vlm.call_args.kwargs["parts"][0]["text"])
        self.assertNotIn("scene_detail_views", record)
        vlm.assert_called_once()

    def test_specialist_receipt_cannot_pass_with_missing_schema(self):
        missing = json.loads(reply({})[0]["text"])
        del missing["scene_checks"]
        with patch.object(review, "interact", return_value=[{"type": "text", "text": json.dumps(missing)}]):
            with self.assertRaises(GeminiError):
                review.review_edit(None, "image/png", png("red"), "OpenTTD",
                                   api_key="fixture", model="judge", scene_profile="transport_hud")

    def test_explicit_literals_and_unrelated_briefs(self):
        self.assertEqual(scene_quality.expected_labels("The HUD is in English. Show a status strip reading PAUSED."), ["PAUSED"])
        self.assertEqual(scene_quality.expected_labels("工具栏按钮文字为“开始模拟”和“继续”"), ["开始模拟", "继续"])
        self.assertEqual(scene_quality.expected_labels("Hide the HUD labeled SCORE."), [])
        self.assertIsNone(scene_quality.profile_for("Platformer with a wooden crate and a HUD"))
        self.assertIsNone(scene_quality.profile_for("A voxel landscape with a river."))
        self.assertEqual(scene_quality.profile_for("等距运输经营图，隐藏界面"), "transport_hud")
        optional = hud_report([])
        optional["hud_text"]["status"] = "not_applicable"
        scene_quality.validate("transport_hud", optional, "等距运输经营图，隐藏界面")
        self.assertEqual(optional["hud_text"]["status"], "not_applicable")

    def test_status_decoration_spelling_and_explicit_punctuation(self):
        cases = [
            ("PAUSED", "** PAUSED **", "pass"), ("PAUSED", "*PAUSED*", "pass"),
            ("PAUSED", "** PUASED **", "fail"), ("PAUSED", "** PA USED **", "fail"),
            ("PAUSED", "** PAUSED *", "fail"), ("PAUSED", "*PAUSED**", "fail"),
            ("PAUSED", "** PAUSED PAUSED **", "fail"), ("PAUSED", "PAUSED!", "fail"),
            ("PAUSED", "Paused", "fail"), ("PAUSED", "", "needs_review"),
            ("** PAUSED **", "** PAUSED **", "pass"), ("** PAUSED **", "PAUSED", "fail"),
            ("PAUSED!", "PAUSED", "fail"), ("PAUSED!", "PAUSED!", "pass"),
        ]
        for label, observed, status in cases:
            with self.subTest(label=label, observed=observed):
                prompt = f'Show a status bar reading "{label}".'
                checks = hud_report([{"requested": label, "observed": observed}])
                scene_quality.validate("transport_hud", checks, prompt)
                self.assertEqual(checks["hud_text"]["status"], status)
                self.assertEqual(checks["hud_text"]["readings"][0]["observed"], observed)
        self.assertEqual(scene_quality.expected_labels("Status strip reading ** PAUSED **."), ["** PAUSED **"])

    def test_only_declared_labels_can_fail_literal_readback_and_visual_defects_survive(self):
        prompt = 'Show the HUD of a running simulation, with controls labeled TRACK and ROAD, each once.'
        readings = [{"requested": "HUD", "observed": "HVD"}, {"requested": "ROAD", "observed": "ROAD"},
                    {"requested": "TRACK", "observed": "TRACK"}]
        for visual in ("pass", "fail", "needs_review"):
            checks = hud_report(readings)
            checks["hud_text"]["status"] = visual
            checks["hud_layout"]["status"] = "fail"
            scene_quality.validate("transport_hud", checks, prompt)
            self.assertEqual(checks["hud_text"]["status"], visual)
            self.assertEqual(checks["hud_layout"]["status"], "fail")
        swapped = hud_report([{"requested": "ROAD", "observed": "TRACK"}, {"requested": "TRACK", "observed": "ROAD"}])
        scene_quality.validate("transport_hud", swapped, prompt)
        self.assertEqual(swapped["hud_text"]["status"], "fail")
        self.assertEqual(swapped["hud_text"]["visual_status"], "pass")
        self.assertEqual(swapped["hud_text"]["visual_evidence"], "读取可见状态文字。")
        absent = hud_report([{"requested": "HUD", "observed": "HVD"}])
        scene_quality.validate("transport_hud", absent, prompt)
        self.assertEqual(absent["hud_text"]["status"], "needs_review")
        duplicates = hud_report([*readings, {"requested": "TRACK", "observed": "TRACK"}])
        scene_quality.validate("transport_hud", duplicates, prompt)
        self.assertEqual(duplicates["hud_text"]["status"], "needs_review")
        allowed = hud_report([*readings, {"requested": "TRACK", "observed": "TRACK"}])
        scene_quality.validate("transport_hud", allowed, prompt.replace(", each once", " in two rows"))
        self.assertEqual(allowed["hud_text"]["status"], "pass")

    def test_old_review_is_archived_on_versioned_recheck_without_drawing(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        catalog = Catalog(root, root / "runs")
        self.enterContext(patch("game_edit.settings_store.read", return_value={}))
        self.enterContext(patch.object(case_review, "gemini_key", return_value="fixture"))
        self.enterContext(patch.object(case_review, "vision_model", return_value="judge"))
        frame = png("green")
        case = catalog.save(frame, frame, {"title": "source", "source_kind": "generated_scene",
                            "generation": {"prompt": "OpenTTD reading PAUSED"}, "objects": []})
        checks = hud_report([{"requested": "PAUSED", "observed": "** PAUSED **"}])
        with patch.object(review, "interact", return_value=reply(checks)) as vlm:
            with patch.object(scene_quality, "VERSION", "gameplay-detail-v1"):
                first = case_review.check_case(catalog, case, "recheck")["semantic_recheck"]
            next_review = case_review.check_case(catalog, case, "recheck", retry=True)["semantic_recheck"]
            self.assertEqual(case_review.check_case(catalog, case, "recheck")["semantic_recheck"], next_review)
        self.assertNotEqual(first["review_request_sha256"], next_review["review_request_sha256"])
        self.assertIn("previous_receipt", next_review)
        self.assertEqual(vlm.call_count, 2)
