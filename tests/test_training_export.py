import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from PIL import Image

from game_edit import training_export as export
from game_edit.catalog import Catalog, RevisionConflict, digest


def png(image):
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


class TrainingExportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.catalog = Catalog(self.root, self.root / "runs")
        self.rows = {}
        for cid, color in (("base", "blue"), ("add", "red"), ("remove", "green")):
            raw = png(Image.new("RGB", (16, 16), color))
            (self.root / f"{cid}.png").write_bytes(raw)
            self.rows[cid] = {"id": cid, "source_kind": "screenshot", "after": cid+".png", "before": cid+".png",
                              "after_sha256": digest(raw), "width": 16, "height": 16,
                              "objects": [], "has_object_reference": cid != "remove"}
        for cid, parent in (("add", "base"), ("remove", "add")):
            self.rows[cid].update(before=parent+".png", parent_case_id=parent, parent_frame="after",
                                  source_kind="model_edit", instruction=cid + " one player")
        self.rows["add"]["objects"] = [{"category": "player", "id": "p1", "bbox_xyxy": [2,3,6,7]}]
        self.save()

    def save(self):
        (self.root / "pairs.json").write_text(json.dumps({"version": 1, "cases": list(self.rows.values())}))

    def test_readback_and_lineage_both_directions(self):
        query = {"scope": "pack", "purpose": "edit_pairs"}
        report = export.preflight(self.catalog, query)
        self.assertEqual(report["accepted"], 2)
        raw, _ = export.build(self.catalog, {**query, "preflight_id": report["preflight_id"]})
        stats = export.verify_archive(raw)
        self.assertEqual((stats["pairs"], stats["before_objects"], stats["after_objects"]), (2,1,1))
        with ZipFile(BytesIO(raw)) as z:
            samples = json.loads(z.read("manifest.json"))["samples"]
            self.assertEqual(len({s["lineage_group"] for s in samples}), 1)
            labels = json.loads(z.read("samples/remove/annotations.json"))
            self.assertEqual(labels["before"]["objects"], self.rows["add"]["objects"])
            self.assertEqual(labels["after"]["state"], "unlabeled")
        self.rows["remove"]["parent_case_id"] = "base"
        self.save()
        self.assertEqual(export.preflight(self.catalog, query)["accepted"], 1)
        with self.assertRaises(RevisionConflict):
            export.build(self.catalog, {**query, "preflight_id": report["preflight_id"]})

    def test_incomplete_job_cannot_bypass_rejection_or_its_own_required_checks(self):
        from game_edit import acceptance, frame_annotations
        self.rows["add"]["acceptance_plan"] = acceptance.plan("Show one player", mode="generate")
        self.save()
        query = {"purpose":"detection", "case_ids":["add"]}
        for stage in ("not_started", "processing", "failed"):
            with self.subTest(stage=stage), patch.object(frame_annotations, "status", return_value={"status":stage}):
                with patch.object(export, "public_reviews", return_value={"review_status":"fail"}):
                    report = export.preflight(self.catalog, query)
                    self.assertIn("画面验收未通过", report["rows"][0]["reasons"][0])
                with patch.object(export, "public_reviews", return_value={"review_status":"pass"}):
                    report = export.preflight(self.catalog, query)
                    self.assertIn("标签未通过", report["rows"][0]["reasons"][0])
        self.rows["add"]["acceptance_plan"] = acceptance.plan("Show speed 128", mode="generate")
        self.save()
        with patch.object(frame_annotations, "status", return_value={"status":"processing"}):
            self.assertEqual(export.preflight(self.catalog, query)["accepted"], 1)
            hud = export.preflight(self.catalog, {**query, "purpose":"hud_ocr"})
            self.assertEqual(hud["accepted"], 0)
            self.assertIn("标签未通过", hud["rows"][0]["reasons"][0])

    def test_detection_distinguishes_empty_and_missing(self):
        result = export.preflight(self.catalog, {"scope":"pack","purpose":"detection"})
        states = {r["case_id"]:r.get("object_state") for r in result["rows"]}
        self.assertEqual(states, {"base":"confirmed_empty","add":"labeled","remove":None})

    def test_pair_structure_and_visual_verdict_are_separate(self):
        query = {"case_ids":["add"], "purpose":"edit_pairs"}
        with patch.object(export, "public_reviews", return_value={"review_status":"needs_review"}):
            row, = export.preflight(self.catalog, query)["rows"]
            self.assertTrue(row["eligible"])
            self.assertEqual(row["visual_status"], "needs_review")
        with patch.object(export, "public_reviews", return_value={"review_status":"fail"}):
            self.assertEqual(export.preflight(self.catalog, query)["accepted"], 0)

    def test_relative_depth_uses_float_values_and_hud_exclusion(self):
        labels = {"metadata":{"unit":"relative"}}
        valid = np.ones((3,5),dtype=np.uint8)*255
        valid[0,0] = 0
        values = np.ones((3,5),dtype=np.float32)
        def validate():
            data = BytesIO()
            np.save(data,values,allow_pickle=False)
            export._verify_dense("depth",labels,{"world-valid.png":png(Image.fromarray(valid)),
                                                  "depth.npy":data.getvalue()},valid.shape)
        with self.assertRaises(ValueError):
            validate()
        values[0,0] = np.nan
        validate()

    def test_ocr_ownership_and_physical_box_collisions(self):
        def toggle(key, y):
            return {"field_type":"text", "key":key, "region":"middle_left", "region_id":"options", "label":key,
                    "raw_text":"ON", "status":"observed", "evidence_type":"text", "value":"ON", "unit":None,
                    "bbox_xyxy":[11,y,14,y+2], "bbox_source":"local_ocr",
                    "bbox_evidence":{"method":"caption_alignment","caption":key,"caption_bbox_xyxy":[1,y,8,y+2]}}
        fields = [toggle("traction",2),toggle("stability",9)]
        readings = {"case_id":"base", "image_sha256":self.rows["base"]["after_sha256"],"image_size":[16,16],"fields":fields}
        query = {"case_ids":["base"], "purpose":"hud_ocr"}
        with patch.object(export.hud_annotations,"report_for",return_value=readings):
            result = export.preflight(self.catalog,query)
            self.assertEqual([f["control"] for f in result["rows"][0]["fields"]], ["traction","stability"])
            fields[1]["bbox_xyxy"] = fields[0]["bbox_xyxy"]
            self.assertEqual(export.preflight(self.catalog,query)["accepted"],0)

    def test_dense_preview_and_explicit_decision_bound_to_image_and_map(self):
        purpose = "segmentation"
        query = {"purpose":purpose,"case_ids":["base"]}
        src = self.rows["base"]
        classes = {"1":{"name":"terrain","color_rgb":[1,2,3]}}
        files = {"world-valid.png":png(Image.new("L",(16,16),255)),
                 "semantic.png":png(Image.fromarray(np.ones((16,16), dtype=np.uint16))),
                 "semantic-preview.png":png(Image.new("RGB",(16,16),(1,2,3))),
                 "labels.json":json.dumps({"semantic_classes":classes}).encode()}
        manifest = {"case_id":"base","after_sha256":src["after_sha256"],"modalities":{"semantic":{"status":"available"}},
                    "segmentation":{"source":"model_estimate"},"models":{"segmentation":"test-model"},
                    "files":{k:digest(v) for k,v in files.items()}}
        def artifact(catalog, cid, sha, name):
            all_files = {**files, "manifest.json":json.dumps(manifest).encode()}
            if name != "perception.zip":
                return all_files[name]
            out = BytesIO()
            with ZipFile(out, "w") as z:
                for n,data in all_files.items():
                    z.writestr(n,data)
            return out.getvalue()
        with patch.object(export.perception, "artifact", side_effect=artifact):
            first = export.preflight(self.catalog,query)
            view = first["rows"][0]["dense_review"]
            self.assertEqual(first["accepted"],0)
            self.assertEqual(view["legend"],list(classes.values()))
            self.assertEqual(export.dense_preview(self.catalog,"base",purpose,view["token"]), files["semantic-preview.png"])
            decision = {"case_id":"base","purpose":purpose,"token":view["token"],"approved":True}
            export.save_dense_review(self.catalog,decision)
            with self.assertRaises(RevisionConflict):
                export.save_dense_review(self.catalog,decision)
            approved = export.preflight(self.catalog,query)
            self.assertEqual(approved["accepted"],1)
            raw,_ = export.build(self.catalog,{**query,"preflight_id":approved["preflight_id"]})
            self.assertEqual(export.verify_archive(raw)["samples"],1)
            with self.assertRaises(RevisionConflict):
                export.build(self.catalog,{**query,"preflight_id":first["preflight_id"]})
            old_token = approved["rows"][0]["dense_review"]["token"]
            export.save_dense_review(self.catalog,{**decision,"token":old_token,"approved":False})
            self.assertIs(export.preflight(self.catalog,query)["rows"][0]["dense_review"]["approved"],False)
            manifest["models"]["segmentation"] = "updated"
            changed = export.preflight(self.catalog,query)
            self.assertEqual(changed["accepted"],0)
            self.assertIsNone(changed["rows"][0]["dense_review"]["approved"])
