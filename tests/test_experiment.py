import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from game_edit.experiment import (
    get_experiment,
    list_experiments,
    run_experiment,
    score_boxes,
)
from game_edit.grounding import component_boxes


class GroundingExperimentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.data = self.root / "data"
        self.runs = self.root / "runs"
        self.data.mkdir()
        source = Image.new("RGB", (100, 60), "#202225")
        source.save(self.data / "source.png")
        edited = source.copy()
        draw = ImageDraw.Draw(edited)
        draw.rectangle((10, 15, 24, 29), fill="#a84444")
        draw.rectangle((65, 10, 79, 34), fill="#4466ac")
        draw.point((90, 50), fill="white")
        edited.save(self.data / "edited.png")
        mask = Image.new("L", source.size)
        ImageDraw.Draw(mask).rectangle((5, 5, 82, 38), fill=255)
        mask.save(self.data / "allowed.png")
        self.game = {
            "id": "game-1", "title": "插入两块方形目标", "instruction": "添加两件物品", "group": "game",
            "scene_group": "track", "split": "dev", "before": "source.png", "after": "edited.png",
            "width": 100, "height": 60, "mask": "allowed.png", "mask_evidence": "predeclared_region",
            "has_object_reference": True,
            "objects": [{"id": "a", "bbox_xyxy": [10, 15, 25, 30]}, {"id": "b", "bbox_xyxy": [65, 10, 80, 35]}],
        }
        self.public = dict(self.game, id="public-1", group="public", split="test", scene_group="studio",
                           has_object_reference=False, mask_evidence="derived_from_difference", objects=[])
        self.save()

    def save(self):
        manifest = {"version": 1, "cases": [self.game, self.public]}
        (self.data / "pairs.json").write_text(json.dumps(manifest), encoding="utf-8")

    def run_strategy(self, name="components", split="all"):
        return run_experiment(self.data, self.runs, name, split)

    def test_known_boxes_outside_drift_and_unlabeled_pairs(self):
        envelope = self.run_strategy("diff-envelope")
        self.assertEqual(envelope["aggregate"]["tp"], 0)
        report = self.run_strategy()
        metrics = report["aggregate"]
        self.assertEqual((metrics["case_count"], metrics["scored_cases"], metrics["masked_cases"]), (2, 1, 1))
        self.assertEqual((metrics["tp"], metrics["fp"], metrics["fn"]), (2, 0, 0))
        self.assertEqual(metrics["f1"], 1.0)
        self.assertEqual(metrics["mean_iou"], 1.0)
        self.assertAlmostEqual(metrics["background_preservation"], 1 - 1 / metrics["protected_pixels"])
        self.assertIsNone(report["per_case"][1]["metrics"])
        self.assertIsNone(report["per_case"][1]["reference_boxes_xyxy"])
        self.assertIsNone(report["per_case"][1]["background_preservation"])
        self.assertEqual(report["comparison"]["baseline_id"], envelope["id"])
        self.assertEqual(report["comparison"]["deltas"]["f1"], 1.0)
        self.assertEqual(get_experiment(self.runs, report["id"]), report)
        history = list_experiments(self.runs)
        self.assertEqual(history[0]["id"], report["id"])
        self.assertNotIn("per_case", history[0])
        self.assertEqual((report["model_calls"], report["api_cost_usd"]), (0, 0))

    def test_comparison_requires_same_split_content_and_labels(self):
        first = self.run_strategy("diff-envelope", "dev")
        other_split = self.run_strategy("components", "test")
        self.assertIsNone(other_split["comparison"])
        self.assertIsNone(other_split["aggregate"]["precision"])
        self.game["target_ids"] = ["a"]
        self.save()
        changed_gold = self.run_strategy(split="dev")
        self.assertNotEqual(changed_gold["input_sha256"], first["input_sha256"])
        self.assertIsNone(changed_gold["comparison"])
        self.assertEqual(changed_gold["aggregate"]["fp"], 1)
        prior = get_experiment(self.runs, first["id"])["per_case"][0]
        self.assertEqual(prior["reference_boxes_xyxy"], [[10, 15, 25, 30], [65, 10, 80, 35]])
        self.assertEqual(prior["annotation_source"], "dataset_reference")
        self.assertNotEqual(prior["label_revision"], changed_gold["per_case"][0]["label_revision"])
        with Image.open(self.data / "edited.png") as img:
            updated = img.copy()
        updated.putpixel((95, 52), (1, 2, 3))
        updated.save(self.data / "edited.png")
        changed_pair = self.run_strategy(split="dev")
        self.assertNotEqual(changed_pair["input_sha256"], changed_gold["input_sha256"])
        self.assertIsNone(changed_pair["comparison"])

    def test_curated_generated_source_is_excluded_when_running_on_a_raw_manifest(self):
        self.public.update(source_kind="generated_scene", before="source.png", after="source.png",
                           split="unassigned", has_object_reference=True, objects=self.game["objects"])
        self.save()
        report = self.run_strategy()
        self.assertEqual([r["case_id"] for r in report["per_case"]], [self.game["id"]])

    def test_single_prediction_cannot_satisfy_two_labels(self):
        metrics = score_boxes([(0, 0, 10, 10)], [(0, 0, 10, 10), (1, 0, 11, 10)])
        self.assertEqual((metrics["tp"], metrics["fn"], metrics["fp"]), (1, 1, 0))
        self.assertEqual(metrics["matched_ious"], [1.0])
        self.assertEqual(score_boxes([], [])["matches"], [])

    def test_matcher_optimizes_threshold_cardinality_before_iou_with_sparse_noise(self):
        references = [(20, 20, 30, 30), (24, 20, 34, 30)]
        # The first candidate prefers reference 0 but is the only valid match for reference 1.
        predictions = [(21, 20, 31, 30), (18, 20, 28, 30)]
        predictions.extend((2*x, 2*y, 2*x+1, 2*y+1) for x in range(200) for y in range(200))
        metrics = score_boxes(predictions, references)
        self.assertEqual([(m["reference_index"], m["prediction_index"]) for m in metrics["matches"]], [(0, 1), (1, 0)])
        self.assertEqual((metrics["tp"], metrics["fp"]), (2, 40_000))

    def test_component_merge_across_rows_and_retirement_of_isolated_noise(self):
        mask = Image.new("L", (320, 128))
        draw = ImageDraw.Draw(mask)
        for x in range(3, 320, 4):
            for y in range(60, 128, 4):
                draw.point((x, y), fill=255)
        draw.rectangle((5, 3, 10, 40), fill=255)
        draw.rectangle((18, 3, 22, 40), fill=255)
        draw.line((8, 40, 20, 40), fill=255)
        draw.point((23, 41), fill=255)
        self.assertEqual(component_boxes(mask, min_area=5), [(5, 3, 24, 42)])

    def test_hysteresis_joins_contrast_fragments_and_rejects_seedless_changes(self):
        base = Image.new("RGB", (100, 60), (50, 50, 50))
        edited = base.copy()
        draw = ImageDraw.Draw(edited)
        draw.rectangle((8, 10, 22, 28), fill=(60, 50, 50))
        draw.rectangle((8, 10, 22, 14), fill=(110, 50, 50))
        draw.rectangle((8, 24, 22, 28), fill=(110, 50, 50))
        draw.rectangle((60, 15, 76, 27), fill=(60, 50, 50))
        base.save(self.data / "source.png")
        edited.save(self.data / "edited.png")
        overrides = {"channel_threshold": 24, "closing_window": 1, "min_area_px": 10}
        prior = run_experiment(self.data, self.runs, "components", "dev", params_override=overrides)
        report = run_experiment(self.data, self.runs, "hysteresis-components", "dev", params_override=overrides)
        self.assertEqual(len(prior["per_case"][0]["predictions"]), 2)
        self.assertEqual(report["per_case"][0]["predictions"], [{"bbox_xyxy": [8, 10, 23, 29]}])
        self.assertEqual(report["params"]["low_threshold"], 4)
        for low in (0, 25, True, 4.5):
            with self.subTest(low=low), self.assertRaises(ValueError):
                run_experiment(self.data, self.runs, "hysteresis-components", "dev",
                               params_override={**overrides, "low_threshold": low})

    def test_seed_inside_a_bounding_box_must_belong_to_the_component(self):
        weak = Image.new("L", (32, 32))
        draw = ImageDraw.Draw(weak)
        draw.rectangle((1, 1, 23, 23), outline=255)
        draw.rectangle((8, 8, 11, 11), fill=255)
        seeds = Image.new("L", weak.size)
        seeds.putpixel((9, 9), 255)
        self.assertEqual(component_boxes(weak, 2, seeds), [(8, 8, 12, 12)])

    def test_mismatched_dimensions_cannot_receive_a_perfect_localization_score(self):
        Image.new("RGB", (50, 30)).save(self.data / "source.png")
        report = self.run_strategy(split="dev")
        self.assertEqual(report["aggregate"]["incompatible_cases"], 1)
        self.assertEqual(report["aggregate"]["fn"], 2)
        self.assertIsNone(report["aggregate"]["background_preservation"])
        self.assertEqual(report["aggregate"]["recall"], 0.0)

    def test_inputs_are_checked_before_a_report_is_published(self):
        for patch in ({"before": "../outside.png"}, {"after_sha256": "invalid"},
                      {"target_ids": ["missing"]}, {"objects": [{"id": "a", "bbox_xyxy": [0, 0, 101, 60]}]}):
            original = self.game
            self.game = dict(original, **patch)
            self.save()
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.run_strategy()
            self.game = original
        self.public.update(group=self.game["group"], scene_group=self.game["scene_group"])
        self.save()
        with self.assertRaises(ValueError):
            self.run_strategy()
        self.assertEqual(list_experiments(self.runs), [])
        with self.assertRaises(ValueError):
            get_experiment(self.runs, "../private")

    def test_background_is_independent_of_predictions_and_explicit_labels_required(self):
        del self.game["has_object_reference"]
        self.save()
        report = self.run_strategy(split="dev")
        self.assertIsNone(report["per_case"][0]["metrics"])
        self.assertIsNone(report["aggregate"]["f1"])
        self.assertEqual(report["aggregate"]["masked_cases"], 1)

    def test_external_predictions_share_scoring_but_do_not_claim_inference_cost(self):
        baseline = self.run_strategy(split="dev")
        digest = hashlib.sha256((self.data / "edited.png").read_bytes()).hexdigest()
        path = self.root / "predictions.json"
        item = {"case_id": "game-1", "after_sha256": digest, "predictions": [{"bbox_xyxy": [10, 15, 25, 30]}]}
        batch = {"version": 1, "method": "manual-model-v1", "cases": [item]}
        path.write_text(json.dumps(batch), encoding="utf-8")
        run = run_experiment(self.data, self.runs, "external", "dev", predictions_file=path)
        self.assertEqual(run["input_sha256"], baseline["input_sha256"])
        self.assertEqual((run["aggregate"]["tp"], run["aggregate"]["fn"]), (1, 1))
        self.assertEqual(run["predictions_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(run["method"], batch["method"])
        self.assertEqual(run["comparison"]["baseline_id"], baseline["id"])
        self.assertIsNone(run["api_cost_usd"])
        self.assertIsNone(run["model_calls"])
        self.assertEqual(run["scoring_api_calls"], 0)
        self.assertEqual(run["per_case"][0]["prediction_status"], "provided")
        bad_cases = [
            [], [item, item], [dict(item, after_sha256="0" * 64)], [dict(item, case_id="unknown")],
            [dict(item, predictions=[{"bbox_xyxy": [0, 0, 101, 12]}])],
        ]
        for items in bad_cases:
            with self.subTest(items=items):
                path.write_text(json.dumps(dict(batch, cases=items)), encoding="utf-8")
                with self.assertRaises(ValueError):
                    run_experiment(self.data, self.runs, "external", "dev", predictions_file=path)

    def test_explicit_hyperparameters_are_validated_used_and_logged(self):
        run = run_experiment(self.data, self.runs, "components", "dev", params_override={"min_area_px": 1000})
        self.assertEqual(run["aggregate"]["fn"], 2)
        self.assertEqual(run["params"]["min_area_px"], 1000)
        self.assertEqual(run["params"]["channel_threshold"], 16)
        default = self.run_strategy(split="dev")
        self.assertEqual(default["aggregate"]["fn"], 0)
        self.assertEqual(default["params"]["min_area_px"], 12)
        for config in ({"score_threshold": 1}, {"closing_window": 2}, {"closing_window": 9},
                       {"min_area_px": 0}, {"channel_threshold": 256}, {"channel_threshold": True}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                run_experiment(self.data, self.runs, "components", "dev", params_override=config)
