"""No network, paid calls or existing user data. Exercise both workbench export paths."""
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from PIL import Image

from game_edit import dataset_integrity as integrity
from game_edit import frame_annotations as frames
from game_edit import perception
from game_edit import training_export as training
from game_edit.catalog import Catalog, digest


def png(color):
    out = BytesIO()
    Image.new("RGB", (32, 16), color).save(out, format="PNG")
    return out.getvalue()


def rewrite(raw, callback):
    with ZipFile(BytesIO(raw)) as z:
        files = {name: z.read(name) for name in z.namelist()}
    callback(files)
    out = BytesIO()
    with ZipFile(out, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return out.getvalue()


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {"RAZERIMAGELAB_SETTINGS_DIR": str(root / "settings")}))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        self.rgb = png("gray")
        case = self.catalog.save(self.rgb, self.rgb, {"source_kind": "screenshot", "objects": []})
        self.cid, self.sha = case["id"], case["after_sha256"]
        self.args = self.catalog, self.cid, self.sha
        self.report = {"case_id": self.cid, "image_sha256": self.sha, "image_size": [32, 16],
                       "coordinate_system": frames.COORDINATES, "status": "ready", "errors": {},
                       "players": {"coverage": "supported", "objects": [
                           {"id": "p", "category": "player", "status": "supported", "bbox_xyxy": [2, 2, 10, 14]}]},
                       "ocr": {"words": [{"text": "40", "bbox_xyxy": [2, 2, 8, 5]}],
                               "verified_hud_numbers": [{"key": "speed", "status": "observed", "raw_text": "40",
                                                         "field_type": "number", "value": 40, "bbox_xyxy": [2, 2, 8, 5]}]}}
        self.path = self.catalog.runs / frames.DIRECTORY / self.cid / self.sha / "report.json"
        self.path.parent.mkdir(parents=True)
        self.write()

    def write(self):
        self.path.write_text(json.dumps(self.report))

    def check(self, cid=None):
        result = integrity.inspect_case(self.catalog, cid or self.cid)
        return {item["kind"]: (item["status"], item["code"]) for item in result["checks"]}

    def dense(self, depth=None):
        rows = np.ones((16, 32), np.uint16)
        if depth is None:
            depth = np.arange(rows.size, dtype=np.float32).reshape(rows.shape)
        with (patch.object(perception.pixel_labels, "report", return_value={"rows": []}),
              patch.object(perception.models, "depth", return_value=depth),
              patch.object(perception.models, "panoptic", return_value=(rows.copy(), rows, {1: (1, 1)}, {1: "person"})),
              patch.object(perception.perception_review, "review",
                           return_value={"status": "reviewed", "rows": [{"id": 1, "status": "supported"}]})):
            perception.enqueue(*self.args)
            perception.process(*self.args)
        return self.catalog.runs / perception.DIRECTORY / self.cid / self.sha / "perception.zip"

    def test_roundtrip_legacy_and_nested_arrays(self):
        self.dense()
        report = integrity.inspect_case(self.catalog, self.cid)
        self.assertEqual(report["status"], "passed", report)
        self.assertEqual(len(report["checks"]), 8)
        result = integrity.verify_frame_archive(frames.export(*self.args))
        self.assertTrue(result["perception"])
        self.assertEqual((result["words"], result["players"]), (1, 1))

    def test_empty_text_fails_only_ocr_and_duplicate_boxes_fail(self):
        self.report["ocr"]["words"][0]["text"] = "  "
        self.write()
        rows = self.check()
        self.assertEqual(rows["ocr"], ("failed", "invalid"))
        self.assertEqual(rows["hud"], ("passed", "ok"))
        self.assertEqual(rows["objects"], ("passed", "ok"))
        with self.assertRaises(ValueError):
            frames.export(*self.args)
        word = self.report["ocr"]["words"][0]
        word["text"] = "40"
        self.report["ocr"]["words"].append(dict(word))
        self.write()
        self.assertEqual(self.check()["ocr"], ("failed", "duplicate"))

    def test_stale_geometry_and_misread_digit(self):
        self.report["ocr"]["verified_hud_numbers"][0]["value"] = 14
        self.report["players"]["objects"][0]["bbox_xyxy"][2] = 42
        self.write()
        rows = self.check()
        self.assertEqual(rows["objects"], ("failed", "invalid"))
        self.assertEqual(rows["hud"], ("failed", "invalid"))
        self.assertEqual(rows["ocr"], ("passed", "ok"))
        self.report["image_sha256"] = "1" * 64
        self.write()
        self.assertEqual(self.check()["objects"], ("failed", "stale"))

    def test_pending_disabled_and_explicitly_inapplicable_maps_are_distinct(self):
        self.path.with_name("pending.json").write_text("{}")
        self.assertEqual(self.check()["ocr"], ("review", "pending"))
        self.path.with_name("pending.json").unlink()
        from game_edit import annotation_targets
        self.report["annotation_policy"] = {"targets": "none", "ocr_engine": "vlm", "revision": "test"}
        self.report["players"] = {"objects": [], "coverage": "disabled"}
        self.report["targets"] = annotation_targets.assemble("none", {}, {}, [32, 16], self.cid, self.sha)
        self.write()
        reading = {"screen_type": "main_menu", "regions": [], "fields": [], "case_id": self.cid,
                   "image_sha256": self.sha, "image_size": [32, 16]}
        with (patch.object(frames.annotation_policy, "policy", return_value=self.report["annotation_policy"]),
              patch.object(perception.hud_annotations, "with_saved",
                           side_effect=lambda _, data, pair: {**data, "hud_readings": reading})):
            self.dense()
            rows = self.check()
            self.assertEqual(rows["objects"], ("skipped", "disabled"))
            for k in ("depth", "segmentation", "instances"):
                self.assertEqual(rows[k], ("skipped", "not_applicable"))

    def test_bad_depth_does_not_taint_segmentation(self):
        self.dense(np.zeros((16, 32), np.float32))
        rows = self.check()
        self.assertEqual(rows["depth"], ("failed", "invalid"))
        self.assertEqual(rows["segmentation"], ("passed", "ok"))
        with self.assertRaises(ValueError):
            frames.export(*self.args)

    def test_hud_free_scene_does_not_turn_empty_optional_labels_into_a_failure(self):
        metadata = self.catalog.get(self.cid).root / "case.json"
        case = json.loads(metadata.read_bytes())
        case["generation"] = {"hud_expectations": {"mode": "hidden"},
                              "page_plan": {"page_type": "gameplay", "modalities": {"depth": "not_applicable"}}}
        metadata.write_text(json.dumps(case))
        self.report["ocr"]["verified_hud_numbers"] = []
        self.write()
        rows = self.check()
        self.assertEqual(rows["hud"], ("skipped", "not_applicable"))
        self.assertEqual(rows["depth"], ("skipped", "not_applicable"))
        self.assertEqual(rows["segmentation"], ("review", "missing"))

    def test_damaged_segmentation_is_isolated_and_rejected_on_bundle_readback(self):
        path = self.dense()
        path.write_bytes(rewrite(path.read_bytes(), lambda f: f.update({"semantic.png": b"bad"})))
        rows = self.check()
        self.assertEqual(rows["segmentation"], ("failed", "invalid"))
        self.assertEqual(rows["depth"], ("passed", "ok"))
        self.assertEqual(rows["hud"], ("passed", "ok"))
        with self.assertRaises(ValueError):
            frames.export(*self.args)

    def test_yolo_coordinates_are_compared_to_decoded_boxes(self):
        raw = frames.export(*self.args)
        changed = rewrite(raw, lambda files: files.update({"yolo/labels/image.txt": b"0 .5 .5 .25 .75\n"}))
        with self.assertRaisesRegex(ValueError, "YOLO"):
            integrity.verify_frame_archive(changed)

    def test_pair_points_to_exact_version(self):
        old = self.cid
        before = self.rgb
        ids = []
        for i in range(5):
            after = png((i, 48, 128))
            row = self.catalog.save(before, after, {"source_kind": "model_edit", "instruction": "change the sky",
                                    "parent_case_id": old, "parent_frame": "after", "objects": []})
            old, before = row["id"], after
            ids.append(old)
            self.assertEqual(self.check(old)["edit_pairs"], ("passed", "ok"))
        query = {"case_ids": ids, "purpose": "edit_pairs"}
        report = training.preflight(self.catalog, query)
        self.assertEqual(report["accepted"], 5)
        raw, _ = training.build(self.catalog, {**query, "preflight_id": report["preflight_id"]})
        self.assertEqual(training.verify_archive(raw)["pairs"], 5)
        damaged = rewrite(raw, lambda files: files.update({"extra.png": self.rgb}))
        with self.assertRaises(ValueError):
            training.verify_archive(damaged)
        self.catalog.get(ids[2]).asset("after").write_bytes(self.rgb)
        self.assertEqual(self.check(ids[2])["rgb"][0], "failed")
        self.assertEqual(self.check(ids[3])["edit_pairs"][0], "failed")
        self.assertEqual(self.check(ids[4])["edit_pairs"][0], "passed")
        self.assertEqual(training.preflight(self.catalog, query)["accepted"], 3)

    def test_duplicate_detection_does_not_block_other_samples(self):
        obj = self.report["players"]["objects"][0]
        invalid = self.catalog.save(self.rgb, self.rgb, {"source_kind": "screenshot", "has_object_reference": True,
                                   "objects": [obj, {**obj, "id": "p2"}]})
        valid = self.catalog.save(self.rgb, self.rgb, {"source_kind": "screenshot", "has_object_reference": True,
                                 "objects": [obj]})
        query = {"purpose": "detection", "case_ids": [invalid["id"], valid["id"]]}
        report = training.preflight(self.catalog, query)
        self.assertEqual(report["accepted"], 1)
        raw, _ = training.build(self.catalog, {**query, "preflight_id": report["preflight_id"]})
        self.assertEqual(training.verify_archive(raw)["objects"], 1)
        self.assertEqual(digest(self.catalog.get(invalid["id"]).asset("after").read_bytes()), self.sha)
