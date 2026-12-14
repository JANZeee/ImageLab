"""Offline checks of progress, cancellation, and branch-level image recovery."""

import json
import os
import tempfile
import threading
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from PIL import Image

from game_edit import frame_annotations as labels
from game_edit import hud_digit_audit as audit
from game_edit import job_progress as progress
from game_edit import perception
from game_edit.catalog import Catalog
from game_edit.workflow import write_json


class ImageProgressTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "RAZERIMAGELAB_SETTINGS_DIR": str(root / "settings"), "RAZERIMAGELAB_OCR_MODELS": ""}))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        buf = BytesIO()
        Image.new("RGB", (64, 32), "gray").save(buf, format="PNG")
        self.png = buf.getvalue()
        case = self.catalog.save(self.png, self.png, {"source_kind": "generated_scene",
                                 "generation": {"hud_plan": {"fields": []}}, "objects": []})
        self.args = self.catalog, case["id"], case["after_sha256"]
        self.folder = self.catalog.runs / labels.DIRECTORY / case["id"] / case["after_sha256"]
        self.dense = self.catalog.runs / perception.DIRECTORY / case["id"] / case["after_sha256"]

    def mock(self, module, name, result):
        return self.enterContext(patch.object(module, name, return_value=result))

    def annotations(self):
        self.hud = self.mock(labels, "_ocr", {"recipe": labels.OCR_RECIPE, "words": [], "numeric_checks": []})
        self.words = self.mock(labels, "_gemini_words", {"words": []})
        self.people = self.mock(labels, "_players", {"recipe": labels.PLAYER_RECIPE,
                                                      "objects": [], "coverage": "supported"})
        labels.enqueue(*self.args)

    def estimators(self):
        self.mock(perception.pixel_labels, "report", {"rows": []})
        self.depth = self.mock(perception.models, "depth", np.arange(2048, dtype=np.float32).reshape(32, 64))
        scene = np.ones((32, 64), np.uint16)
        self.segments = self.mock(perception.models, "panoptic",
                                  (scene, scene.copy(), {1: (1, .99)}, {1: "person"}))
        self.review = self.mock(perception.perception_review, "review", {"status": "reviewed", "rows": [
            {"id": 1, "status": "supported", "evidence": "visible"}]})
        perception.enqueue(*self.args)

    @staticmethod
    def cancel_at(name):
        def observer(stage, done, total):
            if stage == name:
                raise progress.Cancelled()
        return progress.observe(observer)

    @staticmethod
    def cancel_receipt(folder, key):
        # The dispatcher takes ownership of the submission marker after the worker unwinds.
        write_json(folder / "failure.json", {key: "任务已取消。", "cancelled": True})
        (folder / "pending.json").unlink()

    def test_parallel_progress_counts_completed_branches_and_does_not_leak(self):
        self.annotations()
        stages = []
        with progress.observe(lambda s, d, t: stages.append((s, d, t))):
            labels.process(*self.args)
        progress.checkpoint("unrelated", 0, 1)
        self.assertEqual({stage for stage, _, _ in stages}, {"hud", "ocr", "people", "labels"})
        self.assertEqual(stages[-1], ("labels", 3, 4))
        self.assertEqual([row[1] for row in stages], sorted(row[1] for row in stages))

    def test_cancelled_ocr_worker_does_not_start_geometry_or_publish(self):
        self.annotations()
        cancelled = threading.Event()
        model = labels.vision_model("recheck")
        def transcribe(*args):
            cancelled.set()
            return {"recipe": "gemini-words-1/" + model, "words": []}
        def observer(stage, done, total):
            if cancelled.is_set():
                raise progress.Cancelled()
        self.words.side_effect = transcribe
        geometry = self.mock(labels, "_ground_words", {"recipe": labels.WORD_GEOMETRY + "/" + model, "words": []})
        with progress.observe(observer), self.assertRaises(progress.Cancelled):
            labels.process(*self.args)
        self.assertFalse((self.folder / "report.json").exists())
        geometry.assert_not_called()
        self.cancel_receipt(self.folder, "job")
        self.assertEqual(labels.status(*self.args)["status"], "cancelled")
        labels.enqueue(*self.args, retry=True)
        labels.process(*self.args)
        self.words.assert_called_once()
        geometry.assert_called_once()
        self.assertEqual(labels.status(*self.args)["status"], "ready")

    def test_cancelled_relabel_keeps_previously_published_report_exportable(self):
        self.annotations()
        labels.process(*self.args)
        before = (self.folder / "report.json").read_bytes()
        labels.enqueue(*self.args, retry=True)
        with self.cancel_at("labels"), self.assertRaises(progress.Cancelled):
            labels.process(*self.args)
        self.cancel_receipt(self.folder, "job")
        status = labels.status(*self.args)
        self.assertEqual((status["status"], status["previous_status"]), ("cancelled", "ready"))
        self.assertEqual((self.folder / "report.json").read_bytes(), before)
        with ZipFile(BytesIO(labels.export(*self.args))) as archive:
            self.assertEqual(archive.read("image.png"), self.png)
            self.assertEqual(json.loads(archive.read("manifest.json"))["status"], "ready")

    def test_scoped_retry_only_invokes_failed_player_branch(self):
        self.annotations()
        self.people.side_effect = RuntimeError("offline")
        with patch.object(perception, "enqueue") as followup:
            labels.process(*self.args)
            self.assertEqual(labels.status(*self.args)["status"], "partial")
            followup.assert_called_once()
            self.people.side_effect = None
            labels.enqueue(*self.args, retry=True, retry_only=True)
            labels.process(*self.args)
            followup.assert_called_once()
        self.assertEqual(self.people.call_count, 2)
        self.hud.assert_called_once()
        self.words.assert_called_once()
        self.assertEqual(labels.status(*self.args)["status"], "ready")

    def test_cancelled_refresh_preserves_good_dense_bundle_and_flags_new_hud(self):
        self.estimators()
        perception.process(*self.args)
        original = perception.artifact(*self.args, "perception.zip")
        write_json(self.dense / "failure.json", {"bundle": "任务已取消。", "cancelled": True})
        result = perception.enqueue(*self.args)
        self.assertEqual((result["status"], result["previous_status"]), ("cancelled", "ready"))
        self.assertEqual(perception.artifact(*self.args, "perception.zip"), original)
        self.assertFalse((self.dense / "pending.json").exists())
        self.depth.assert_called_once()
        self.segments.assert_called_once()
        (self.dense / "failure.json").unlink()
        readout = {"case_id": self.args[1], "image_sha256": self.args[2], "image_size": [64, 32],
                   "screen_type": "gameplay", "regions": [{"id": "speed", "bbox_xyxy": [0, 0, 3, 4]}], "fields": []}
        with patch.object(perception.hud_annotations, "with_saved",
                          side_effect=lambda _, data, pair: {**data, "hud_readings": readout}):
            stale = perception.status(*self.args)
            self.assertEqual((stale["status"], stale["reason"]), ("not_started", "hud_changed"))
            self.assertTrue(stale["stale"])
            self.assertFalse(stale.get("download"))

    def test_cancel_after_depth_does_not_trigger_segmentation_until_explicit_retry(self):
        self.estimators()
        with self.cancel_at("segmentation"), self.assertRaises(progress.Cancelled):
            perception.process(*self.args)
        self.cancel_receipt(self.dense, "bundle")
        self.assertEqual(perception.enqueue(*self.args)["status"], "cancelled")
        self.assertFalse((self.dense / "pending.json").exists())
        self.segments.assert_not_called()
        self.review.assert_not_called()
        perception.enqueue(*self.args, retry=True)
        perception.process(*self.args)
        self.depth.assert_called_once()
        self.segments.assert_called_once()
        self.assertEqual(perception.status(*self.args)["status"], "ready")
        self.assertFalse(list(self.dense.glob("*.step.npz")))

    def test_partial_depth_failure_preserves_segmentation(self):
        self.estimators()
        self.depth.side_effect = ValueError("missing weights")
        perception.process(*self.args)
        self.assertEqual(perception.status(*self.args)["status"], "partial")
        self.depth.side_effect = None
        perception.enqueue(*self.args, retry=True)
        perception.process(*self.args)
        self.assertEqual(self.depth.call_count, 2)
        self.segments.assert_called_once()
        self.assertEqual(perception.status(*self.args)["status"], "ready")

    def test_failed_instance_review_reuses_both_maps(self):
        self.estimators()
        self.review.side_effect = RuntimeError("offline")
        perception.process(*self.args)
        self.review.side_effect = None
        perception.enqueue(*self.args, retry=True)
        perception.process(*self.args)
        self.assertEqual(self.review.call_count, 2)
        self.depth.assert_called_once()
        self.segments.assert_called_once()
        self.assertEqual(perception.status(*self.args)["status"], "ready")

    def test_malformed_step_is_discarded_and_only_that_step_recomputed(self):
        self.estimators()
        with self.cancel_at("review"), self.assertRaises(progress.Cancelled):
            perception.process(*self.args)
        (self.dense / "depth.step.npz").write_bytes(b"broken")
        perception.process(*self.args)
        self.assertEqual(self.depth.call_count, 2)
        self.segments.assert_called_once()
        self.assertEqual(perception.status(*self.args)["status"], "ready")

    def test_digit_recheck_resumes_located_regions_after_cancellation(self):
        locate = self.mock(audit, "_locate", ("other_or_unknown",
                           [{"id": "hp_1", "kind": "health", "bbox_xyxy": [1, 2, 9, 10]}], False))
        read = self.mock(audit, "_read_regions", [{"observed_text": "5", "legibility": "clear"}])
        with self.cancel_at("digits"), self.assertRaises(progress.Cancelled):
            audit.run(*self.args)
        read.assert_not_called()
        self.assertEqual(audit.run(*self.args, retry=True)["status"], "checked")
        locate.assert_called_once()
        read.assert_called_once()

    def test_incomplete_digit_result_only_retries_on_explicit_request(self):
        locate = self.mock(audit, "_locate", ("other_or_unknown", [], True))
        self.assertEqual(audit.run(*self.args)["status"], "incomplete")
        self.assertEqual(audit.run(*self.args)["status"], "incomplete")
        locate.assert_called_once()
        locate.return_value = ("other_or_unknown", [], False)
        self.assertEqual(audit.run(*self.args, retry=True)["status"], "no_digits")
        self.assertEqual(locate.call_count, 2)
