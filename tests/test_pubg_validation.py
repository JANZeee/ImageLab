import json
import tempfile
import unittest
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import gemini, pubg_validation as audit
from game_edit.catalog import Catalog, RevisionConflict, digest


def png(color):
    out = BytesIO()
    Image.new("RGB", (90, 48), color).save(out, "PNG")
    return out.getvalue()


def answer():
    evidence = {"component": "部件", "observation": "这个部件只出现一次", "region": "右侧",
                "box_1000": [660, 700, 985, 985]}
    return {"intent": {"status": "pass", "reason": "可见要求的动作。"},
            "checks": {k: {"status": "pass", "reason": "位置与机位一致。", "evidence": [deepcopy(evidence)]} for k in audit.CHECKS}}


class PubgValidationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.catalog = Catalog(self.root, self.root / "runs")
        self.image = png("green")
        (self.root / "source.png").write_bytes(self.image)
        self.ref_root = self.root / "reference-library/pubg/validation"
        (self.ref_root / "frames").mkdir(parents=True)
        ref = png("gray")
        (self.ref_root / "frames/ref.png").write_bytes(ref)
        self.ref = {"id": "room", "title": "独立室内录像", "scene": "indoor", "file": "frames/ref.png",
                    "sha256": digest(ref), "recording_id": "r2", "source_url": "https://example.org/capture"}
        (self.ref_root / "catalog.json").write_text(json.dumps({"frames": [self.ref]}), encoding="utf8")
        self.row = {"id": "sample", "title": "PRIVATE_ARM_AND_TITLE", "generation": {
            "prompt": "PUBG PC 普通对局，第三人称，室内。", "reference_selection": {"recording_id": "r1"}},
            "source_kind": "generated_scene", "before": "source.png", "after": "source.png",
            "before_sha256": digest(self.image), "after_sha256": digest(self.image),
            "semantic_review": {"secret": "PRIVATE_ASSESSMENT"}, "hud_readings": {"secret": "PRIVATE_ANNOTATION"}}
        self.refresh()
        self.payload = {"case_id": "sample", "after_sha256": digest(self.image)}
        self.enterContext(patch.object(audit, "gemini_key", return_value="test-only"))
        self.enterContext(patch.object(audit, "vision_model", return_value="test-judge"))
        self.provider = self.enterContext(patch.object(audit.gemini, "interact", return_value=[
            {"type": "text", "text": json.dumps(answer(), ensure_ascii=False)}]))

    def refresh(self):
        (self.root / "pairs.json").write_text(json.dumps({"version": 1, "cases": [self.row]}), encoding="utf8")

    def test_blinding_reference_and_success_receipt(self):
        self.assertIsNone(audit.latest(self.catalog, "sample"))
        result = audit.run(self.catalog, self.payload)
        self.assertEqual((result["status"], result["intent"]["status"], result["reference"]["sha256"]),
                         ("completed", "pass", self.ref["sha256"]))
        text = "\n".join(v["text"] for v in self.provider.call_args.kwargs["parts"] if v["type"] == "text")
        self.assertIn(self.row["generation"]["prompt"], text)
        self.assertNotIn("PRIVATE_", text)
        self.assertIn("CALIBRATION", text)
        self.assertEqual(len(result["view_sha256"]), 6)  # calibration, full target, four target close-ups
        self.assertEqual(result, audit.latest(self.catalog, "sample"))
        self.assertEqual(result, audit.run(self.catalog, dict(self.payload, retry=True)))
        self.provider.assert_called_once()
        self.row["generation"]["prompt"] += "人物在窗边。"
        self.refresh()
        self.assertIsNone(audit.latest(self.catalog, "sample"))

    def test_invalid_input_and_unavailable_scope_are_free(self):
        with self.assertRaises(RevisionConflict):
            audit.run(self.catalog, dict(self.payload, after_sha256="obsolete"))
        with self.assertRaises(ValueError):
            audit.run(self.catalog, dict(self.payload, threshold=2))
        self.row["generation"]["prompt"] = "PUBG mobile first-person view"
        self.refresh()
        unsupported = audit.run(self.catalog, self.payload)
        self.assertEqual((unsupported["status"], unsupported["fidelity"]["status"], unsupported["calls"]),
                         ("unavailable", "uncertain", 0))
        self.provider.assert_not_called()

    def test_same_recording_or_missing_reference_still_evaluates_intent(self):
        self.row["generation"]["reference_selection"]["recording_id"] = self.ref["recording_id"]
        self.refresh()
        result = audit.run(self.catalog, self.payload)
        self.assertIsNone(result["reference"])
        self.assertEqual(result["intent"]["status"], "pass")
        self.assertEqual(result["fidelity"]["status"], "uncertain")
        self.assertTrue(all(x["status"] == "uncertain" for x in result["checks"].values()))
        self.assertEqual(len(result["view_sha256"]), 5)
        (self.ref_root / "catalog.json").unlink()
        self.assertIsNone(audit.latest(self.catalog, "sample"))

    def test_duplicate_requires_two_separate_locations_and_intent_stays_independent(self):
        model = answer()
        dup = model["checks"]["hud_duplicate"]
        dup["status"] = "fail"
        dup["evidence"] *= 2
        self.assertEqual(audit._result(model, "")["checks"]["hud_duplicate"]["status"], "uncertain")
        dup["evidence"][1] = {**dup["evidence"][1], "box_1000": [120, 200, 300, 260]}
        result = audit._result(model, "")
        self.assertEqual((result["intent"]["status"], result["fidelity"]["status"]), ("pass", "fail"))

    def test_upstream_failure_is_saved_and_only_explicit_retry_resubmits(self):
        self.provider.side_effect = gemini.GeminiError("temporary")
        first = audit.run(self.catalog, self.payload)
        self.assertEqual((first["status"], first["calls"]), ("unavailable", 1))
        self.assertEqual(audit.run(self.catalog, self.payload), first)
        self.provider.side_effect = None
        second = audit.run(self.catalog, dict(self.payload, retry=True))
        self.assertEqual((second["status"], second["calls"], self.provider.call_count), ("completed", 2, 2))

    def test_edit_includes_before_pixels_and_only_current_user_instruction(self):
        self.row.update(source_kind="model_edit", instruction="在窗旁增加一个玩家。",
                        generation_origin=self.row.pop("generation"))
        self.refresh()
        report = audit.run(self.catalog, self.payload)
        self.assertEqual(report["brief"], self.row["instruction"])
        self.assertIn("BEFORE (edit source)", report["view_sha256"])
        parts = self.provider.call_args.kwargs["parts"]
        self.assertTrue(parts[0]["text"].endswith(self.row["instruction"]))
        self.assertNotIn(self.row["generation_origin"]["prompt"], parts[0]["text"])


if __name__ == "__main__":
    unittest.main()
