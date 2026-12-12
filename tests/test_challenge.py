import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from game_edit.catalog import Catalog
from game_edit.challenge import (
    latest_challenge,
    paired_scene_interval,
    run_challenge,
    summarize,
)


class ChallengeTests(unittest.TestCase):
    def test_missing_reference_and_labeled_negatives_have_distinct_denominators(self):
        def row(scene, a, b):
            def score(values):
                return dict(zip(("tp", "fp", "fn"), values)) if values else None

            return {"scene_group": scene, "baseline": score(a), "candidate": score(b)}

        rows = [
            row("a", (0, 0, 1), (1, 0, 0)),
            row("a", (0, 1, 0), (0, 0, 0)),
            row("b", (1, 0, 0), (1, 0, 0)),
            row("c", None, None),
        ]
        summary = summarize(rows, "candidate")
        self.assertEqual(
            (summary["cases"], summary["scored"], summary["negative_cases"]), (4, 3, 1)
        )
        self.assertEqual(
            summarize(rows, "baseline")["negative_cases_with_false_alarms"], 1
        )
        uncertainty = paired_scene_interval(rows, draws=500)
        self.assertEqual(uncertainty["groups"], 2)
        self.assertEqual(uncertainty, paired_scene_interval(rows, draws=500))
        self.assertEqual(uncertainty["percentile_95_delta_f1"], [0, 1])

    def test_challenge_uses_published_references_even_after_local_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = Image.new("RGB", (40, 40))
            image.save(root / "before.png")
            ImageDraw.Draw(image).rectangle((10, 10, 19, 19), fill="white")
            image.save(root / "after.png")
            case = {
                "id": "car",
                "title": "car",
                "instruction": "add car",
                "width": 40,
                "height": 40,
                "group": "game",
                "split": "test",
                "scene_group": "track",
                "before": "before.png",
                "after": "after.png",
                "has_object_reference": True,
                "objects": [
                    {"id": "1", "category": "car", "bbox_xyxy": [10, 10, 20, 20]}
                ],
            }
            (root / "pairs.json").write_text(
                json.dumps({"version": 1, "cases": [case]}), encoding="utf-8"
            )
            catalog = Catalog(root, root / "runs")
            catalog.annotate({"case_id": "car", "objects": []})
            self.assertFalse(catalog.entries()["car"].data["objects"])
            path, result = run_challenge(catalog)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), result)
            self.assertEqual(result["summary"]["candidate"]["reference_count"], 1)
            self.assertEqual(result["summary"]["baseline"]["tp"], 1)
            self.assertIsNone(result["paired_bootstrap"]["percentile_95_delta_f1"])
            legacy = json.loads(path.read_bytes())
            del legacy["comparison_id"]
            path.write_text(json.dumps(legacy), encoding="utf-8")
            _, newer = run_challenge(catalog, comparison="v2-v3")
            self.assertEqual(
                newer["methods"]["candidate"]["strategy"], "object-regions"
            )
            self.assertEqual(newer["input_sha256"], result["input_sha256"])
            self.assertEqual(latest_challenge(catalog, "v2-v3")["id"], newer["id"])
            self.assertEqual(latest_challenge(catalog, "v1-v2")["id"], result["id"])
