import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, PngImagePlugin

from scripts import judge_multigen_fidelity as scoring


def png(path, color, comment=""):
    path.parent.mkdir(exist_ok=True, parents=True)
    tags = PngImagePlugin.PngInfo()
    tags.add_text("generator", comment)
    Image.new("RGB", (96, 64), color).save(path, pnginfo=tags)
    return hashlib.sha256(path.read_bytes()).hexdigest()


class BlindScoringTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = {"slug": "test", "title": "Test racer", "genre": "racing", "prompt": "An original track."}
        self.src = self.root / "sources/test"
        metadata = {"sources": [{"role": role, "sha256": png(self.src / (role + ".png"), color),
                                "source_url": "https://example.org/" + role}
                      for role, color in zip(("input", "audit", "holdout"), ("cyan", "green", "yellow"))]}
        (self.src / "metadata.json").write_text(json.dumps(metadata))
        self.arm("reference", "red", "red")
        self.arm("no_reference", "navy", "blue")
        self.ask = self.enterContext(patch.object(scoring.gemini, "interact", side_effect=self.response))
        self.enterContext(patch.object(scoring, "vision_model", return_value="fixture-recheck"))
        self.enterContext(patch.object(scoring, "gemini_key", return_value="fixture"))

    def arm(self, arm, before, after, status="audit_complete"):
        directory = self.root / "outputs/test" / arm
        obj = {"arm": arm, "status": status, "game": "test",
               "before_sha256": png(directory / "before.png", before, "secret arm"),
               "after_sha256": png(directory / "after.png", after, "secret result")}
        (directory / "result.json").write_text(json.dumps(obj))

    def response(self, **kwargs):
        labels = [p["text"][-1] for p in kwargs["parts"] if p["type"] == "text" and p["text"].startswith("Candidate ")]
        return [{"type": "text", "text": json.dumps({"holdout_usable": True, "holdout_observation": "Driving.",
                "ratings": [{"id": label, "dimensions": dict.fromkeys(scoring.AXES, 66),
                             "evidence": dict.fromkeys(scoring.AXES, "Visible")} for label in labels]})}]

    def test_same_pixels_share_anonymous_score_even_with_different_metadata(self):
        record = scoring.judge(self.root, self.game)
        self.assertEqual(record["status"], "complete")
        self.assertEqual(len(record["blind_order"]), 3)
        self.assertEqual(record["scores"]["reference.before"], record["scores"]["reference.after"])
        self.assertEqual(record["comparisons"]["audit_effect_reference"]["delta"], 0)
        parts = self.ask.call_args.kwargs["parts"]
        self.assertEqual(sum(p["type"] == "image" for p in parts), 4)
        prompt = " ".join(p["text"] for p in parts if p["type"] == "text")
        for secret in ("no_reference", "secret arm", "sha256", "reference.before", "reference.after"):
            self.assertNotIn(secret, prompt)
        self.assertEqual(scoring.judge(self.root, self.game), record)
        self.ask.assert_called_once()

    def test_partial_failure_excludes_failed_final_and_keeps_its_valid_baseline(self):
        self.arm("reference", "red", "red", "error")
        result = scoring.judge(self.root, self.game)
        self.assertEqual(result["status"], "partial")
        self.assertIn("reference.before", result["scores"])
        self.assertNotIn("reference.after", result["scores"])
        self.assertEqual(result["comparisons"]["audit_effect_reference"]["verdict"], "unavailable")

    def test_unusable_holdout_and_failed_response_are_preserved_without_rebilling(self):
        self.ask.side_effect = None
        self.ask.return_value = [{"type": "text", "text": json.dumps({"holdout_usable": False,
                                  "holdout_observation": "A menu", "ratings": []})}]
        first = scoring.judge(self.root, self.game)
        self.assertEqual(first["status"], "unavailable")
        self.assertFalse(first["scores"])
        self.arm("reference", "green", "blue")
        self.ask.return_value = [{"type": "text", "text": "{}"}]
        failed = scoring.judge(self.root, self.game)
        self.assertEqual(failed["status"], "error")
        self.assertEqual(scoring.judge(self.root, self.game), failed)
        self.assertEqual(self.ask.call_count, 2)
        self.assertEqual(len(list((self.root / "judgments/receipts/test").glob("*.json"))), 2)

    def test_source_hash_mismatch_blocks_the_call(self):
        png(self.src / "holdout.png", "blue")
        with self.assertRaisesRegex(ValueError, "provenance mismatch"):
            scoring.judge(self.root, self.game)
        self.ask.assert_not_called()

    def test_control_is_blinded_once_without_exposing_the_perturbation(self):
        directory = self.root / "control"
        directory.mkdir()
        clean = (self.root / "outputs/test/no_reference/before.png").read_bytes()
        (directory / "clean.png").write_bytes(clean)
        hashes = {"clean_sha256": hashlib.sha256(clean).hexdigest(), "degraded_sha256": png(directory / "degraded.png", "red"),
                  "final_sha256": png(directory / "final.png", "red", "fallback")}
        (directory / "result.json").write_text(json.dumps(hashes))
        report = scoring.judge(self.root, self.game, control=True)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["usage"]["calls"], 1)
        self.assertEqual(len(report["blind_order"]), 2)
        self.assertEqual(report["comparisons"]["audit_effect"]["delta"], 0)
        prompt = " ".join(p["text"] for p in self.ask.call_args.kwargs["parts"] if p["type"] == "text")
        self.assertFalse(any(s in prompt.lower() for s in ("degrad", "corrupt", "calibrat")))
        self.assertEqual(scoring.judge(self.root, self.game, control=True), report)
        hashes["final_sha256"] = png(directory / "final.png", "pink")
        (directory / "result.json").write_text(json.dumps(hashes))
        with self.assertRaisesRegex(ValueError, "single inference budget"):
            scoring.judge(self.root, self.game, control=True)
        self.ask.assert_called_once()

    def test_score_margin_is_inclusive_and_missing_comparisons_stay_empty(self):
        scores = {"reference.before": {"total": 78}, "no_reference.before": {"total": 75}}
        result = scoring.comparisons(scores)
        self.assertEqual(result["reference_effect_before"]["verdict"], "tie")
        self.assertIsNone(result["reference_effect_after"]["delta"])
        scores["reference.before"]["total"] = 78.25
        self.assertEqual(scoring.comparisons(scores)["reference_effect_before"]["verdict"], "left")
