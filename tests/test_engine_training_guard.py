import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from game_edit import cs2_page_audit as audit
from game_edit import frame_annotations
from game_edit import training_export as export
from game_edit.catalog import Catalog, RevisionConflict, digest
from game_edit.workflow import write_json


def field(owner, y):
    return {"key": "points", "owner": owner, "label": "Points", "region_id": "scores",
            "field_type": "number", "status": "observed", "region": "top_left",
            "raw_text": "15", "value": 15, "evidence_type": "text", "bbox_xyxy": [14, y, 24, y + 6],
            "bbox_source": "local_ocr", "bbox_evidence": {"method": "caption_alignment",
                "caption": owner, "caption_bbox_xyxy": [1, y, 12, y + 6]}}


class EngineTrainingGuardTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        Image.new("RGB", (96, 96)).save(root / "base.png")
        self.sha = digest((root / "base.png").read_bytes())
        self.row = {"id": "base", "before": "base.png", "after": "base.png", "after_sha256": self.sha,
                    "width": 96, "height": 96, "source_kind": "screenshot", "objects": []}
        write_json(root / "pairs.json", {"version": 1, "cases": [self.row]})
        self.catalog = Catalog(root, root / "runs")
        self.query = {"purpose": "hud_ocr", "case_ids": ["base"]}
        self.fields = [field("red", 4), field("blue", 16)]
        self.reader = {"case_id": "base", "image_sha256": self.sha, "image_size": [96, 96], "fields": self.fields}
        self.enterContext(patch.object(export.hud_annotations, "report_for", return_value=self.reader))
        self.folder = self.catalog.runs / frame_annotations.DIRECTORY / "base" / self.sha
        self.folder.mkdir(parents=True)

    def publish(self, *statuses):
        checks = [{"index": i, "claim": audit.claim(self.fields[i]), "status": status}
                  for i, status in enumerate(statuses)]
        self.report = {"status": "ready", "case_id": "base", "image_sha256": self.sha, "image_size": [96, 96],
                       "ocr": {"data_engine": {"mode": "adaptive"}, "numeric_checks": checks}}
        write_json(self.folder / "report.json", self.report)

    def preflight(self):
        return export.preflight(self.catalog, self.query)

    def test_only_supported_claim_survives_preflight_and_zip_for_repeated_literal(self):
        self.publish("deferred", "supported")
        report = self.preflight()
        self.assertEqual([row["owner"] for row in report["rows"][0]["fields"]], ["blue"])
        raw, _ = export.build(self.catalog, {**self.query, "preflight_id": report["preflight_id"]})
        self.assertEqual(export.verify_archive(raw)["samples"], 1)
        with ZipFile(BytesIO(raw)) as archive:
            item, = json.loads(archive.read("samples/base/annotations.json"))["fields"]
            self.assertEqual(item["bbox_xyxy"], [14, 16, 24, 22])
        self.publish("deferred", "wrong_owner")
        with self.assertRaises(RevisionConflict):
            export.build(self.catalog, {**self.query, "preflight_id": report["preflight_id"]})

    def test_missing_duplicate_conflicting_or_shifted_claim_cannot_pass(self):
        self.publish("supported")
        checks = self.report["ocr"]["numeric_checks"]
        checks.append({**checks[0], "status": "uncertain"})
        write_json(self.folder / "report.json", self.report)
        self.assertEqual(self.preflight()["accepted"], 0)
        self.publish("supported", "wrong_owner")
        self.fields[0]["bbox_xyxy"] = [15, 4, 25, 10]
        self.assertEqual(self.preflight()["accepted"], 0)

    def test_legacy_and_incomplete_frames(self):
        self.assertEqual(self.preflight()["rows"][0]["field_count"], 2)
        self.publish("wrong_owner", "deferred")
        del self.report["ocr"]["data_engine"]
        write_json(self.folder / "report.json", self.report)
        self.assertEqual(self.preflight()["rows"][0]["field_count"], 2)
        self.publish("supported", "supported")
        write_json(self.folder / "pending.json", {})
        self.assertEqual(self.preflight()["accepted"], 0)
        for status in ["failed", "cancelled"]:
            with patch.object(frame_annotations, "status", return_value={"status": status}):
                self.assertEqual(self.preflight()["accepted"], 0)

    def test_engine_support_never_replaces_evidence_or_independent_veto(self):
        self.publish("supported", "supported")
        with patch.object(audit, "saved", return_value={"numeric_checks": [
                {"claim": audit.claim(f), "status": "wrong_owner"} for f in self.fields]}):
            self.assertEqual(self.preflight()["accepted"], 0)
        for f in self.fields:
            f.pop("bbox_evidence")
        self.assertEqual(self.preflight()["accepted"], 0)

    def test_explicit_human_review_still_controls_export(self):
        self.publish("wrong_owner", "deferred")
        review = {"labels": [{"kind": "hud", "action": "keep", "value": self.fields[0]}]}
        accepted = export._ocr(self.catalog, self.catalog.get("base"), self.sha, review)
        self.assertEqual([(f["owner"], f["verification"]) for f in accepted], [("red", "human_review")])
