"""Approval-only training exports use the current review, including at worker dispatch."""
import json
import os
import tempfile
import threading
import unittest
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from game_edit import human_review, resource_scheduler, training_export, training_jobs
from game_edit.catalog import Catalog, RevisionConflict, digest


class BatchApprovalTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings")}))
        self.catalog = Catalog(self.root, self.root / "runs")
        self.rows = []
        for cid, color in (("first", "blue"), ("second", "red")):
            path = self.root / f"{cid}.png"
            Image.new("RGB", (32, 24), color).save(path)
            self.rows.append({
                "id": cid, "source_kind": "screenshot", "width": 32, "height": 24,
                "before": path.name, "after": path.name, "after_sha256": digest(path.read_bytes()),
                "has_object_reference": True,
                "objects": [{"category": "player", "id": "p1", "bbox_xyxy": [2, 3, 8, 12]}],
            })
        self.save_cases()
        self.query = {"purpose": "detection", "case_ids": ["first", "second"], "require_approved": True}

    def save_cases(self):
        (self.root / "pairs.json").write_text(json.dumps({"version": 1, "cases": self.rows}))

    def review(self, cid, status="approved", box=None):
        view = human_review.get_review(self.catalog, cid)
        labels = [{k: label[k] for k in ("id", "action", "value")} for label in view["labels"]]
        if box:
            labels[0].update(action="edit", value={**labels[0]["value"], "bbox_xyxy": box})
        return human_review.save_review(self.catalog, {
            "case_id": cid, "after_sha256": view["after_sha256"], "source_digest": view["source_digest"],
            "base_revision": view["revision"], "status": status, "labels": labels,
        })

    def test_unreviewed_samples_only_eligible_for_standard_export(self):
        standard = {"purpose": "detection", "case_ids": self.query["case_ids"]}
        self.assertEqual(training_export.preflight(self.catalog, standard)["accepted"], 2)
        strict = training_export.preflight(self.catalog, self.query)
        self.assertEqual((strict["accepted"], strict["excluded"]), (0, 2))
        self.assertTrue(all("审核" in row["reasons"][0] for row in strict["rows"]))
        with self.assertRaises(ValueError):
            training_export.build(self.catalog, {**self.query, "preflight_id": strict["preflight_id"]})
        for wrong_flag in (1, "false", None):
            with self.subTest(flag=wrong_flag), self.assertRaises(ValueError):
                training_export.preflight(self.catalog, {**standard, "require_approved": wrong_flag})

    def test_archive_has_only_approved_pixels_and_reviewed_boxes(self):
        corrected = [5, 4, 16, 20]
        vote = self.review("first", box=corrected)
        self.review("second", status="rejected")
        plan = training_export.preflight(self.catalog, self.query)
        self.assertEqual((plan["accepted"], plan["excluded"]), (1, 1))
        params = {**self.query, "preflight_id": plan["preflight_id"]}
        # Even when the same samples qualify, the preflight token binds the approval policy.
        with self.assertRaises(RevisionConflict):
            training_export.build(self.catalog, {**params, "require_approved": False})
        raw, _ = training_export.build(self.catalog, params)
        self.assertEqual(training_export.verify_archive(raw)["objects"], 1)
        with ZipFile(BytesIO(raw)) as archive:
            self.assertFalse(any(n.startswith("samples/second/") for n in archive.namelist()))
            labels = json.loads(archive.read("samples/first/annotations.json"))
            self.assertEqual(labels["source"], "human_review")
            self.assertEqual(labels["review_revision"], vote["revision"])
            self.assertEqual(labels["objects"][0]["bbox_xyxy"], corrected)
            self.assertEqual(archive.read("samples/first/" + labels["image"]), (self.root / "first.png").read_bytes())

    def test_source_change_invalidates_approval_and_queued_export(self):
        self.review("first")
        plan = training_export.preflight(self.catalog, self.query)
        self.assertEqual(plan["accepted"], 1)
        key = plan["preflight_id"]
        params = {**self.query, "preflight_id": key}
        training_jobs.submit(self.catalog, params)
        self.rows[0]["objects"][0]["bbox_xyxy"] = [2, 3, 15, 17]
        self.save_cases()
        self.assertTrue(human_review.get_review(self.catalog, "first")["stale"])
        self.assertEqual(training_export.preflight(self.catalog, self.query)["accepted"], 0)
        with self.assertRaises(RevisionConflict):
            training_export.build(self.catalog, params)
        folder = self.catalog.runs / "training-exports" / key
        with patch.object(resource_scheduler, "reserve", return_value=nullcontext(True)):
            training_jobs._process(self.catalog, folder, threading.Event())
        self.assertEqual(training_jobs.status(self.catalog, key)["state"], "stale")
        self.assertFalse(list(folder.glob("*.zip")))
        self.review("first")
        updated = training_export.preflight(self.catalog, self.query)
        self.assertEqual(updated["accepted"], 1)
        self.assertNotEqual(updated["preflight_id"], key)

    def test_replaced_pixels_and_revoked_vote_cannot_reuse_approved_pack(self):
        self.review("first")
        self.review("second")
        query = {"scope": "pack", "purpose": "detection", "require_approved": True}
        plan = training_export.preflight(self.catalog, query)
        self.assertEqual(plan["accepted"], 2)
        path = self.root / "first.png"
        Image.new("RGB", (32, 24), "green").save(path)
        self.rows[0]["after_sha256"] = digest(path.read_bytes())
        self.save_cases()
        self.review("second", status="rejected")
        self.assertTrue(human_review.get_review(self.catalog, "first")["stale"])
        self.assertEqual(training_export.preflight(self.catalog, query)["accepted"], 0)
        with self.assertRaises(RevisionConflict):
            training_export.build(self.catalog, {**query, "preflight_id": plan["preflight_id"]})

    def make_pair(self):
        self.rows[1].update(source_kind="model_edit", before="first.png", parent_case_id="first",
                            parent_frame="after", instruction="Recolor the track")
        self.save_cases()
        return {"purpose": "edit_pairs", "case_ids": ["second"], "require_approved": True}

    def test_strict_pair_requires_both_votes_and_exports_both_reviewed_boxes(self):
        query = self.make_pair()
        box_before, box_after = [3, 4, 14, 18], [7, 9, 16, 20]
        self.review("second", box=box_after)
        self.assertEqual(training_export.preflight(self.catalog, query)["accepted"], 0)
        self.assertEqual(training_export.preflight(self.catalog, {**query, "require_approved": False})["accepted"], 1)
        self.review("first", box=box_before)
        plan = training_export.preflight(self.catalog, query)
        self.assertEqual(plan["accepted"], 1)
        for cid in ("first", "second"):
            # Reapprove identical labels. Each side's vote revision independently invalidates the token.
            self.review(cid)
            with self.assertRaises(RevisionConflict):
                training_export.build(self.catalog, {**query, "preflight_id": plan["preflight_id"]})
            plan = training_export.preflight(self.catalog, query)
        raw, _ = training_export.build(self.catalog, {**query, "preflight_id": plan["preflight_id"]})
        self.assertEqual(training_export.verify_archive(raw)["pairs"], 1)
        with ZipFile(BytesIO(raw)) as archive:
            self.assertTrue(json.loads(archive.read("manifest.json"))["require_approved"])
            labels = json.loads(archive.read("samples/second/annotations.json"))
            for role, expected in (("before", box_before), ("after", box_after)):
                side = labels[role]
                self.assertEqual((side["review_status"], side["review_revision"]), ("approved", 2))
                self.assertEqual(side["source"], "human_review")
                self.assertEqual(side["objects"][0]["bbox_xyxy"], expected)

    def test_missing_or_mismatched_parent_pixels_do_not_inherit_a_vote(self):
        query = self.make_pair()
        self.review("first")
        self.review("second")
        self.rows[1]["parent_frame"] = "before"
        self.save_cases()
        self.assertEqual(training_export.preflight(self.catalog, query)["accepted"], 1)
        # Same parent case ID, but its reviewed after pixels are not this edit's input.
        alternate = self.root / "alternate.png"
        Image.new("RGB", (32, 24), "green").save(alternate)
        self.rows[0]["before"] = self.rows[1]["before"] = alternate.name
        self.save_cases()
        self.assertEqual(training_export.preflight(self.catalog, query)["accepted"], 0)
        del self.rows[1]["parent_case_id"], self.rows[1]["parent_frame"]
        self.save_cases()
        self.assertEqual(training_export.preflight(self.catalog, query)["accepted"], 0)
        self.assertEqual(training_export.preflight(self.catalog, {**query, "require_approved": False})["accepted"], 1)

    def test_stale_parent_labels_or_either_rejection_block_the_pair(self):
        query = self.make_pair()
        self.review("first")
        self.assertEqual(training_export.preflight(self.catalog, query)["accepted"], 0)
        self.review("second")
        self.assertEqual(training_export.preflight(self.catalog, query)["accepted"], 1)
        self.rows[0]["objects"][0]["bbox_xyxy"] = [1, 3, 11, 22]
        self.save_cases()
        self.assertTrue(human_review.get_review(self.catalog, "first")["stale"])
        self.assertEqual(training_export.preflight(self.catalog, query)["accepted"], 0)
        for cid in ("first", "second"):
            self.review(cid, status="rejected")
            self.assertEqual(training_export.preflight(self.catalog, query)["accepted"], 0)
            self.review(cid)
            self.assertEqual(training_export.preflight(self.catalog, query)["accepted"], 1)
