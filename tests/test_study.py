import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from game_edit.catalog import Catalog
from game_edit.study import run_study


class StudyTests(unittest.TestCase):
    def test_dev_selection_is_on_disk_before_any_test_evaluation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            catalog = Catalog(root, root / "runs")
            (root / "pairs.json").write_text(
                '{"version":1,"cases":[]}', encoding="utf-8"
            )
            observed_splits = []

            def evaluate(data, runs, strategy, split, *, params_override):
                observed_splits.append(split)
                if split == "test":
                    (path,) = (runs / "studies").glob("*/study.json")
                    frozen = json.loads(path.read_text(encoding="utf-8"))
                    self.assertEqual(frozen["status"], "selection_frozen")
                    self.assertEqual(frozen["selected"]["strategy"], strategy)
                    self.assertEqual(strategy, "components")
                return {
                    "id": split + strategy,
                    "input_sha256": "data-" + split,
                    "strategy": strategy,
                    "params": params_override or {},
                    "aggregate": {
                        "reference_count": 1,
                        "f1": 0.9 if strategy == "components" else 0.75,
                        "mean_iou": 0.8,
                    },
                }

            with patch("game_edit.study.run_experiment", side_effect=evaluate):
                study = run_study(
                    catalog, [{"strategy": "diff-envelope"}, {"strategy": "components"}]
                )
            self.assertEqual(observed_splits, ["dev", "dev", "test"])
            self.assertEqual(study["status"], "completed")
