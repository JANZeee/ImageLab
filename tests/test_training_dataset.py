import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from PIL import Image

from game_edit.training_dataset import SCHEMA, TrainingDataset, digest, verify, verify_array_sample
from game_edit import perception
from game_edit.training_release import admission, assign_splits, accepted_fields, json_bytes


def png(values):
    stream = BytesIO()
    Image.fromarray(values).save(stream, "PNG")
    return stream.getvalue()


class TrainingReleaseTests(unittest.TestCase):
    def test_supplement_excludes_rejected_arrays_and_keeps_original_policy(self):
        field = {"raw_text":"50","value":50,"bbox_xyxy":[0,0,2,2],"status":"observed",
                 "quality":{"primary":True,"second_read":"50"}}
        modalities = {k:{"policy":"visible_world","status":"review_rejected"} for k in ("depth","semantic","instances")}
        labels = {"tier":"supplemental","image_size":[3,2],"image_sha256":"x","fields":[field],"modalities":modalities}
        sample = {"image_sha256":"x","rgb":np.zeros((2,3,3),np.uint8), "annotations":labels,
                  "ui_layout":{"image_sha256":"x","fields":[field],"coverage":"verified_subset"},
                  "hud_mask":np.zeros((2,3),bool)}
        verify_array_sample(sample)
        with self.assertRaisesRegex(ValueError, "Excluded modality"):
            verify_array_sample({**sample,"semantic":np.zeros((2,3),np.uint16)})
        with self.assertRaisesRegex(ValueError, "Missing applicable modality"):
            verify_array_sample({**sample,"annotations":{**labels,"tier":"strict"}})

    def test_connected_references_and_repeated_prompts_never_cross_splits(self):
        rows = [{"lineage": tags} for tags in (["p1", "source1"], ["p1", "source2"], ["p2", "source2"],
                                               ["only-val"], ["only-test"])]
        assign_splits(rows)
        self.assertEqual([r["split"] for r in rows[:3]], ["train"] * 3)
        self.assertEqual({r["split"] for r in rows}, {"train", "val", "test"})
        self.assertEqual(len(set(r["lineage_group"] for r in rows[:3])), 1)

    def test_holdouts_keep_independent_training_support_for_each_accepted_modality(self):
        def rows(source, tier, count, **states):
            return [{"lineage":[source], "tier":tier, "modalities":{k:{"status":v} for k,v in states.items()}}
                    for _ in range(count)]
        data = (rows("settings","strict",8) + rows("other-menu","strict",7) + rows("start","strict",6)
                + rows("race","strict",1,depth="available",semantic="available",instances="available")
                + rows("race","supplemental",2,depth="available",instances="review_rejected")
                + rows("world-a","supplemental",2,semantic="available")
                + rows("world-b","supplemental",2,semantic="available"))
        assign_splits(data)
        self.assertEqual({r["split"] for r in data if r["lineage"] == ["race"]}, {"train"})
        self.assertEqual({r["split"] for r in data if r["tier"]=="strict"}, {"train","val","test"})
        self.assertEqual({r["split"] for r in data if r["modalities"].get("semantic",{}).get("status")=="available"},
                         {"train","val","test"})

    def test_independent_field_requires_owner_location_and_verbatim_readback(self):
        field = {"key":"income", "field_type":"number", "region_id":"finance", "label":"Income",
                 "raw_text":"100", "value":100, "status":"observed", "region":"top_left",
                 "bbox_xyxy":[0,0,2,2], "evidence_type":"text"}
        report = {"fields":[field], "image_size":[16,12]}
        check = {"field_index":0, "raw_text":"100", "legible":True, "owner_correct":True,
                 "location_correct":True, "primary":True}
        self.assertEqual(len(accepted_fields(report, {"checks":[check]})), 1)
        for changed in ({"raw_text":"1000"}, {"owner_correct":False}, {"location_correct":False}, {"legible":False}):
            self.assertFalse(accepted_fields(report, {"checks":[{**check, **changed}]}))
        with self.assertRaises(ValueError):
            accepted_fields(report, {"checks":[check,check]})

    def test_frame_bound_dense_review_keeps_only_approved_modalities(self):
        rgb = png(np.ones((3,4,3),np.uint8))
        sha = digest(rgb)
        field = {"key":"score", "field_type":"number", "region_id":"points", "label":"Score", "region":"top_left",
                 "status":"observed", "evidence_type":"text", "bbox_xyxy":[1,0,2,1], "raw_text":"1", "value":1}
        hud = {"case_id":"case", "image_sha256":sha, "image_size":[4,3], "model":"reader",
               "screen_type":"gameplay","fields":[field]}
        signature = perception._hud_signature(hud)
        plan = {"game":"samplegame","page_type":"gameplay","fields":["score"],"modalities":dict.fromkeys(("depth","semantic","instances"),"scene")}
        gen = {"prompt":"example","model":"image","provider":"gemini","page_plan":plan}
        pair = SimpleNamespace(data={"id":"case","after_sha256":sha,"generation":gen},
                               asset=lambda role:SimpleNamespace(read_bytes=lambda:rgb))
        cat = SimpleNamespace(get=lambda cid:pair)
        spec = {"id":"sample","game":"samplegame","page_type":"gameplay","prompt":"example","reference_required":False}
        judge = {"image_sha256":sha,"hud_sha256":signature,"model":"reviewer","page_correct":True,"instruction_met":True,
                 "game_fidelity":True,"checks":[{"field_index":0,"raw_text":"1","legible":True,
                                               "location_correct":True,"owner_correct":True,"primary":True}]}
        run = {"case_id":"case","after_sha256":sha}
        stream = BytesIO()
        np.save(stream,np.ones((3,4),np.float32))
        assets = {"rgb.png":rgb,"depth.npy":stream.getvalue(),"semantic.png":png(np.ones((3,4),np.uint16)),
                  "instances.png":png(np.ones((3,4),np.uint16)),"world-valid.png":png(np.full((3,4),255,np.uint8)),
                  "hud-mask.png":png(np.zeros((3,4),np.uint8)),
                  "ui-layout.json":json_bytes({"image_sha256":sha,"case_id":"case","image_size":[4,3],
                                               "coordinate_system":"absolute_pixels_xyxy_half_open"}),
                  "labels.json":json_bytes({"semantic_classes":{"1":{"name":"test"}},"instances":[
                      {"instance_id":1,"area":12,"bbox_xyxy":[0,0,4,3],"category_id":1}]})}
        manifest = {"after_sha256":sha, "hud_readings_sha256":signature, "width":4, "height":3, "page_plan":plan,
                    "models":{}, "files":{k:digest(v) for k,v in assets.items()},
                    "modalities":{k:{"policy":"scene","status":"available"} for k in plan["modalities"]}}
        bundle = BytesIO()
        with ZipFile(bundle,"w") as z:
            for k,v in assets.items():
                z.writestr(k,v)
            z.writestr("manifest.json",json_bytes(manifest))
        dense = {"model":"reviewer","image_sha256":sha,"hud_sha256":signature,
                 "perception_zip_sha256":digest(bundle.getvalue()),
                 "checks":{k:{"pass":True,"reason":"checked"} for k in plan["modalities"]}}
        with patch("game_edit.hud_annotations.report_for", return_value=hud), patch("game_edit.perception.artifact",return_value=bundle.getvalue()):
            audit, (row, raw) = admission(cat,spec,run,judge,dense)
            self.assertTrue(audit["passed"])
            self.assertEqual(row["tier"],"strict")
            dense["checks"]["instances"] = {"pass":False,"reason":"Missing visible object"}
            audit, (row, raw) = admission(cat,spec,run,judge,dense)
            self.assertEqual(audit["reasons"],["instances:visual_review_failed"])
            self.assertFalse(audit["passed"])
            self.assertEqual(row["tier"],"supplemental")
            self.assertIn("semantic.png", raw)
            self.assertIn("world-valid.png", raw)
            self.assertNotIn("instances.png", raw)
            self.assertEqual(json.loads(raw["annotations.json"])["instances"], [])
            audit, raw = admission(cat,spec,run,judge,{**dense,"perception_zip_sha256":"old"})
            self.assertIsNone(raw)
            self.assertEqual(audit["reasons"],["stale_dense_review"])

    def test_reader_checks_world_roi_ui_supervision_and_frame_digest(self):
        rgb = png(np.zeros((3,4,3), np.uint8))
        world = np.ones((3,4), np.uint8) * 255
        world[0] = 0
        depth = np.ones((3,4), np.float32)
        depth[0] = np.nan
        stream = BytesIO()
        np.save(stream, depth)
        field = {"raw_text":"100", "value":100, "status":"observed", "bbox_xyxy":[0,0,3,1],
                 "quality":{"primary":True, "second_read":"100"}}
        sha = digest(rgb)
        labels = {"image_size":[4,3], "image_sha256":sha, "fields":[field],
                  "modalities":{k:{"policy":"scene" if k=="depth" else "not_applicable",
                                  "status":"available" if k=="depth" else "not_applicable"}
                                for k in ("semantic","depth","instances")}}
        layout = {"image_sha256":sha, "coverage":"verified_subset", "fields":[field]}
        raw = {"rgb.png":rgb, "annotations.json":json_bytes(labels), "ui-layout.json":json_bytes(layout),
               "depth.npy":stream.getvalue(), "world-valid.png":png(world), "hud-mask.png":png(255-world)}
        row = {"id":"fixture", "image_sha256":sha, "split":"train", "lineage":["ref:x"],
               "files":{k:digest(v) for k,v in raw.items()}}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "data.zip"
            def save(files):
                with ZipFile(path,"w") as z:
                    z.writestr("manifest.json", json.dumps({"schema":SCHEMA, "schema_version":1, "samples":[row]}))
                    for k,v in files.items():
                        z.writestr("samples/fixture/"+k,v)
            save(raw)
            ds = TrainingDataset(path, "train")
            self.assertEqual(ds[0]["rgb"].shape, (3,4,3))
            self.assertNotIn("instances", ds[0])
            self.assertEqual(verify(path)["usable_world_pixels"], 8)
            bad = {**raw, "hud-mask.png":png(world)}
            save(bad)
            with self.assertRaisesRegex(ValueError, "Checksum"):
                ds[0]
            row["files"]["hud-mask.png"] = digest(bad["hud-mask.png"])
            save(bad)
            with self.assertRaisesRegex(ValueError, "visibility"):
                TrainingDataset(path)[0]
