"""Exercise the workbench export and readback with in-memory discovery evidence."""
import json
import unittest
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from game_edit import annotation_targets as targets, dataset_integrity as integrity
from game_edit import frame_annotations as frames, perception
from game_edit.catalog import digest
from tests.test_dataset_integrity import png, rewrite


class DiscoveryExportTests(unittest.TestCase):
    def setUp(self):
        self.rgb = png("gray")
        self.cid, self.sha, self.size = "street", digest(self.rgb), [32, 16]
        request = {"mode": "custom", "prompt": "行人、自动售货机和招牌文字"}
        self.config = {"targets": "people", "ocr_engine": "vlm", "revision": "r", "annotation_request": request}
        self.data = {
            **request, "case_id": self.cid, "after_sha256": self.sha, "coverage": "supported",
            "summary": "Street", "text_scope": "shop signs",
            "classes": [{"id": k, "label": k} for k in ("pedestrian", "vending_machine")],
            "objects": [
                {"id": "obj_1", "label": "vending_machine", "bbox_xyxy": [12, 4, 19, 16], "status": "supported"},
                {"id": "obj_2", "label": "pedestrian", "bbox_xyxy": [1, 3, 8, 15], "status": "supported"},
            ],
            "texts": [{"id": "txt_1", "text": "KABUKI", "bbox_xyxy": [18, 0, 30, 3], "status": "supported"},
                      {"id": "txt_2", "text": "", "bbox_xyxy": [2, 0, 11, 2], "status": "needs_review"}],
        }

    def project(self, **kwargs):
        return targets.assemble_discovery(self.config, self.data, self.size, self.cid, self.sha, **kwargs)

    def export(self):
        report = {"case_id": self.cid, "image_sha256": self.sha, "image_size": self.size,
                  "status": "ready", "annotation_policy": self.config, "discovery": self.data,
                  "ocr": {"words": []}, "players": {"objects": [], "coverage": "disabled"},
                  "targets": self.project()}
        with (patch.object(frames, "_source", return_value=(None, self.rgb, None)),
              patch.object(frames, "status", return_value=report),
              patch.object(frames.acceptance, "attach", return_value=report),
              patch.object(perception, "status", return_value={"status": "not_started"})):
            return frames.export(None, self.cid, self.sha)

    def test_open_vocabulary_archive_round_trip(self):
        raw = self.export()
        result = integrity.verify_frame_archive(raw)
        self.assertEqual((result["discovered_objects"], result["discovered_texts"]), (2, 1))
        with ZipFile(BytesIO(raw)) as z:
            self.assertEqual(json.loads(z.read("discovery.json")), self.data)
            self.assertEqual(z.read("targets_yolo/classes.txt"), b"pedestrian\nvending_machine\n")
            labels = z.read("targets_yolo/labels/image.txt").decode().splitlines()
            self.assertEqual([line.split()[0] for line in labels], ["1", "0"])
            self.assertNotIn("yolo/classes.txt", z.namelist())

    def test_auto_tracking_uses_fresh_measurements_and_resets_on_prompt_change(self):
        auto = {"mode": "auto", "prompt": ""}
        self.config["annotation_request"] = auto
        self.data.update(auto)
        original = self.project()
        self.cid, self.sha = "edit", digest(png("blue"))
        self.data.update(case_id=self.cid, after_sha256=self.sha)
        self.data["objects"].pop()
        self.data["objects"][0]["bbox_xyxy"] = [13, 4, 20, 16]
        edited = self.project(previous=original)
        box, = edited["objects"]
        self.assertEqual(box["track_id"], original["objects"][0]["track_id"])
        self.assertEqual(box["bbox_xyxy"], [13, 4, 20, 16])
        self.assertEqual(edited["not_seen"][0]["category"], "pedestrian")
        custom = {"mode": "custom", "prompt": "自动售货机"}
        self.config["annotation_request"] = custom
        self.data.update(custom)
        self.assertIsNone(self.project(previous=original)["parent_case_id"])

    def test_never_publish_empty_or_partial_object_labels(self):
        rows = self.data["objects"]
        for changes in ({"coverage": "uncertain"}, {"error": "offline", "coverage": "uncertain"},
                        {"truncated": True}, {"invalid_candidates": True},
                        {"objects": [rows[0], dict(rows[1], status="needs_review")]},
                        {"objects": [*rows, dict(rows[0], id="obj_3")]}, {"objects": []},
                        {"objects": [], "classes": [], "prompt": "只标招牌文字"}):
            with self.subTest(changes=changes):
                prompt = changes.get("prompt", self.data["prompt"])
                with (patch.dict(self.data, changes), patch.dict(self.config["annotation_request"], prompt=prompt),
                      ZipFile(BytesIO(self.export())) as z):
                    self.assertNotIn("targets_yolo/labels/image.txt", z.namelist())
                    self.assertEqual(json.loads(z.read("discovery.json")), self.data)
                    self.assertTrue(all(r["status"] == "supported" for r in json.loads(z.read("targets.json"))["objects"]))

    def test_archive_rejects_stale_attachments_or_modified_evidence(self):
        raw = self.export()
        for name, change in (
            ("discovery.json", lambda d: d.update(after_sha256="wrong")),
            ("discovery.json", lambda d: d.update(prompt="different")),
            ("discovery.json", lambda d: d["texts"][0].update(text="unrelated")),
            ("discovery.json", lambda d: d["objects"][0].update(status="needs_review")),
            ("targets.json", lambda d: d["objects"][0].update(label="pedestrian")),
            ("manifest.json", lambda d: d.pop("discovery")),
        ):
            def modify(files):
                doc = json.loads(files[name])
                change(doc)
                files[name] = json.dumps(doc)
            with self.subTest(name=name), self.assertRaises(ValueError):
                integrity.verify_frame_archive(rewrite(raw, modify))
        with self.assertRaises(ValueError):
            integrity.verify_frame_archive(rewrite(raw, lambda files: files.pop("discovery.json")))

    def test_invalid_pixel_or_class_evidence_is_rejected(self):
        for overrides in ({"label": "car"}, {"status": "guessed"}, {"bbox_xyxy": [1, 2, 33, 8]},
                          {"bbox_xyxy": [True, 2, 4, 8]}, {"id": "obj_2"}):
            with self.subTest(changes=overrides), self.assertRaises(ValueError):
                with patch.dict(self.data["objects"][0], overrides):
                    self.project()
        with patch.dict(self.data["classes"][0], id="pedestrian\nvehicle"), self.assertRaises(ValueError):
            self.project()
        with patch.dict(self.data, coordinate_system="normalized"), self.assertRaises(ValueError):
            self.export()
        self.data["texts"][0]["text"] = ""
        with self.assertRaises(ValueError):
            self.project()

    def test_local_people_model_never_scores_a_vending_machine(self):
        with (patch.object(targets.harness_policy, "enabled", return_value=True),
              patch.object(targets.people_detector, "target_evidence", return_value=[{"status": "supported"}]) as score):
            machine, person = self.project(image=object())["objects"]
        self.assertEqual([r["category"] for r in score.call_args.args[1]], ["pedestrian"])
        self.assertNotIn("cross_view", machine)
        self.assertEqual(person["cross_view"]["status"], "supported")
