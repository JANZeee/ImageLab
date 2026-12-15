"""Check the saved original-scene studies without using credentials or model calls."""
import csv
import hashlib
import json
from pathlib import Path
import re
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "experiments/game-coverage-20/original-studies"
BENCH = ROOT / "benchmarks"
HISTORY = json.loads((BENCH / "original-studies.json").read_bytes())


def hit(check, labels):
    """Use the original check point and 3 px tolerance, independent of any later renders."""
    def normalize(text):
        return re.sub(r"[,\s，]", "", text).casefold().replace("：", ":")

    x, y = int(check["x"]), int(check["y"])
    value = re.escape(normalize(check["expected"]))
    return any(
        left - 3 <= x < right + 3 and top - 3 <= y < bottom + 3
        and re.search(r"(?<![0-9])" + value + r"(?![0-9])", normalize(text))
        for text, left, top, right, bottom, *_ in labels
    )


class OriginalStudies(unittest.TestCase):
    def test_prompt_identity_and_selection(self):
        select = runpy.run_path(str(STUDY / "replay.py"))["select"]
        self.assertEqual(len(select("six", None)), 6)
        self.assertEqual(len(select("eight", None)), 8)
        self.assertEqual(select(None, "01-sunfold")[0]["game"], "Sunfold")
        with self.assertRaises(ValueError):
            select("six", "01-sunfold")
        inputs = {row["id"]: row for row in select(None, None)}
        text = (STUDY / "prompts.md").read_text(encoding="utf-8")
        self.assertEqual(set(inputs), {r["id"] for r in HISTORY["records"]})
        self.assertEqual(len({r["image_sha256"] for r in HISTORY["records"]}), 14)
        for result in HISTORY["records"]:
            with self.subTest(scene=result["id"]):
                entry = inputs[result["id"]]
                self.assertEqual(entry["suite"], result["suite"])
                self.assertIn(entry["prompt"], text)
                prompt = HISTORY["model_prefix"] + entry["prompt"] + result.get("model_suffix", "")
                self.assertEqual(hashlib.sha256(prompt.encode()).hexdigest(), result["model_prompt_sha256"])

    def test_digit_checks(self):
        frames = {r["id"]: r for r in HISTORY["records"] if r["suite"] == "six"}
        with (BENCH / "original-spot-checks.csv").open(encoding="utf-8", newline="") as stream:
            checks = list(csv.DictReader(stream))
        for scene in frames:
            self.assertEqual(sum(c["game"] == scene for c in checks), 6)
        for name, expected in (("ocr", 33), ("hud", 29)):
            total = 0
            for check in checks:
                result = hit(check, frames[check["game"]][name])
                self.assertEqual(str(result), check[name], (name, check["game"], check["field"]))
                total += result
            self.assertEqual(total, expected)

    def test_first_pass_and_diagnostics_are_separate(self):
        six = [r for r in HISTORY["records"] if r["suite"] == "six"]
        eight = [r for r in HISTORY["records"] if r["suite"] == "eight"]
        self.assertEqual(sum(r["archive_readback"] for r in six), 6)
        self.assertEqual(sum(r["annotation_integrity"] == "review" for r in six), 6)
        self.assertEqual(sum(r["visual_review"] == "pass" for r in eight), 7)
        self.assertEqual({r["id"] for r in eight if not r["archive_readback"]},
                         {"05-the-white-between", "07-moire-brood"})
        self.assertEqual(sum("diagnostic_only" in r for r in six), 2)
        for row in six:
            status = "insufficient_evidence" if "diagnostic_only" in row else "available"
            self.assertEqual(set(row["first_pass_layers"].values()), {status})
