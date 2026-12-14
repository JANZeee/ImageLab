"""Video task center tests. No remote generation or model downloads."""

import base64
import json
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg as ff
import numpy as np

from game_edit import storage_path, tasks
from game_edit import video_annotations as analysis
from game_edit import video_generation as generation
from game_edit import video_jobs as center
from game_edit.catalog import Catalog, RevisionConflict, digest
from game_edit.layout import _render_lock
from game_edit.workflow import write_json


class VideoCenterTests(unittest.TestCase):
    def setUp(self):
        parent = storage_path(Path(tempfile.gettempdir()))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=parent)))
        (self.root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(self.root, self.root / "runs")
        self.post = self.enterContext(patch.object(generation.gemini, "_post",
                                                   side_effect=AssertionError("Unexpected purchase")))
        self.poll = self.enterContext(patch.object(generation, "_poll"))
        self.enterContext(patch.object(generation, "model_key", return_value="private-key"))
        self.addCleanup(self.drain)

    def clip(self, name, data=b"clip", *, failed=False):
        tid = tasks.create(self.catalog, {"request_id": name, "title": name})["id"]
        folder = self.catalog.runs / "videos" / tid
        folder.mkdir(parents=True)
        receipt = {"title": name, "prompt": "private prompt", "seconds": 5,
                   "model": generation.MODEL, "source_sha256": None}
        sha = digest(data)
        if failed:
            generation._save(folder, receipt, "failed", error="private error")
        else:
            (folder / "clip.mp4").write_bytes(data)
            generation._save(folder, receipt, "ready", sha256=sha, size=len(data))
        return folder, sha

    def row(self, folder, lane="video_analysis"):
        return next(item for item in center.list_jobs(self.catalog)
                    if item["task_id"] == folder.name and item["lane"] == lane)

    def wait(self, predicate):
        for _ in range(400):
            if predicate():
                return
            time.sleep(.02)
        self.fail(str(center.list_jobs(self.catalog)))

    def drain(self):
        with analysis._STATE:
            tickets = [ticket for dest, (_, ticket) in analysis._PENDING.items()
                       if dest.is_relative_to(self.catalog.runs)]
        for ticket in tickets:
            self.assertTrue(ticket.wait(8))
        self.post.assert_not_called()

    def sample(self):
        source = self.root / "sample.mp4"
        writer = ff.write_frames(str(source), (64, 48), fps=6, codec="libx264")
        writer.send(None)
        for index in range(3):
            writer.send(bytes([index * 80]) * 64 * 48 * 3)
        writer.close()
        with analysis.video_preview.decode(source, (64, 48)) as stream:
            frames = list(stream)

        def replay(*args, **kwargs):
            yield {"size": (64, 48), "fps": 6}
            yield from frames

        self.enterContext(patch.object(ff, "read_frames", side_effect=replay))
        return self.clip("sample", source.read_bytes())

    def test_queued_cancel_and_old_attempt_are_fenced(self):
        first = self.clip("first")
        folder, sha = self.clip("second")
        with _render_lock(self.catalog.runs / "video-analysis.lock"), patch.object(analysis, "_process") as run:
            analysis.enqueue(*first, ["depth"])
            old = analysis.enqueue(folder, sha, ["depth"])
            before = self.row(folder)
            self.assertEqual(before["state"], "queued")
            center.control(self.catalog, before["id"], "cancel")
            self.assertTrue(old.is_set())
            self.assertEqual(self.row(folder)["state"], "cancelled")
            center.control(self.catalog, before["id"], "retry")
            after = self.row(folder)
            self.assertNotEqual(before["id"], after["id"])
            with self.assertRaises(RevisionConflict):
                center.control(self.catalog, before["id"], "cancel")
            self.assertEqual(self.row(folder)["state"], "queued")
            center.control(self.catalog, after["id"], "cancel")
            center.control(self.catalog, self.row(first[0])["id"], "cancel")
            self.drain()
            run.assert_not_called()
        self.assertIsNone(analysis._pending_profile(folder, sha))

    def test_resource_wait_reports_reason_and_cancels_without_inference(self):
        folder, sha = self.clip("capacity")

        @contextmanager
        def busy(*_):
            yield "heavy_capacity"

        with patch.object(analysis.resource_scheduler, "try_reserve", busy), patch.object(analysis, "_process") as model:
            ticket = analysis.enqueue(folder, sha, ["ocr"])
            self.wait(lambda: self.row(folder)["reason"] == "heavy_capacity")
            center.control(self.catalog, self.row(folder)["id"], "cancel")
            self.assertTrue(ticket.wait(3))
            self.assertEqual(self.row(folder)["state"], "cancelled")
            model.assert_not_called()

    def test_cancel_at_frame_boundary_then_retry_only_missing_depth_frames(self):
        folder, sha = self.sample()
        running, release = threading.Event(), threading.Event()

        def depth(*_):
            running.set()
            release.wait(5)
            return np.zeros((48, 64), dtype=np.float32)

        with (patch.object(analysis.perception_models, "depth", side_effect=depth) as model,
              patch.object(analysis.video_frames, "_detect") as people, patch.object(analysis.video_frames, "_ocr") as ocr,
              patch.object(analysis.video_frames, "_features") as segmentation):
            ticket = analysis.enqueue(folder, sha, ["depth"])
            try:
                self.assertTrue(running.wait(3))
                row = self.row(folder)
                self.assertEqual((row["stage"], row["state"]), ("analyzing", "running"))
                center.control(self.catalog, row["id"], "cancel")
                self.assertEqual(self.row(folder)["state"], "cancelling")
            finally:
                release.set()
            self.assertTrue(ticket.wait(4))
            result = self.row(folder)
            self.assertEqual((result["state"], result["done"], result["total"]), ("cancelled", 1, 3))
            self.assertIsNone(analysis._pending_profile(folder, sha))
            self.assertEqual(model.call_count, 1)
            center.control(self.catalog, result["id"], "retry")
            self.drain()
            final = self.row(folder)
            self.assertEqual((final["state"], final["done"], final["total"]), ("ready", 3, 3))
            self.assertEqual(final["features"], ["depth"])
            self.assertEqual(model.call_count, 3)
            for unused in (people, ocr, segmentation):
                unused.assert_not_called()

    def test_failed_frame_retries_skip_successes(self):
        folder, sha = self.sample()
        mask = np.zeros((48, 64), dtype=np.float32)
        with patch.object(analysis.perception_models, "depth", side_effect=[
                mask, RuntimeError("private"), mask, mask]) as model:
            analysis.enqueue(folder, sha, ["depth"]).join(4)
            failed = self.row(folder)
            self.assertEqual((failed["state"], failed["done"], failed["total"]), ("failed", 1, 3))
            self.assertTrue(failed["can_retry"])
            center.control(self.catalog, failed["id"], "retry")
            self.drain()
            self.assertEqual(self.row(folder)["state"], "ready")
            self.assertEqual(model.call_count, 4)

    def test_cancel_after_last_export_frame_prevents_publication(self):
        folder, sha = self.clip("packaging")
        entered, release = threading.Event(), threading.Event()

        def exporting(src, work, staging, sha, meta, progress):
            for name in analysis.FILES:
                (staging / name).write_bytes(b"not published")
            progress(3, 3)
            entered.set()
            release.wait(5)
            return meta

        with (patch.object(analysis.video_frames, "analyze", return_value={"frames": 3}),
              patch.object(analysis, "export", side_effect=exporting)):
            ticket = analysis.enqueue(folder, sha, ["depth"])
            try:
                self.assertTrue(entered.wait(3))
                row = self.row(folder)
                self.assertEqual((row["stage"], row["done"], row["total"]), ("exporting", 3, 3))
                center.control(self.catalog, row["id"], "cancel")
            finally:
                release.set()
            self.assertTrue(ticket.wait(3))
        dest = analysis.output_dir(folder, sha, ["depth"])
        self.assertEqual(self.row(folder)["state"], "cancelled")
        self.assertFalse(any((dest / name).exists() for name in analysis.FILES))

    def test_partial_ocr_retry_keeps_prior_download_on_failure(self):
        folder, sha = self.clip("partial")
        dest = analysis.output_dir(folder, sha, ["ocr"])
        dest.mkdir(parents=True)
        for name in analysis.FILES:
            (dest / name).write_bytes(b"x")
        analysis._save(dest, sha, "ready", frames=3, features=["ocr"], ocr_missing=1,
                       sizes={name: 1 for name in analysis.FILES})
        write_json(folder / "analysis-selection.json", {"features": ["ocr"], "video_sha256": sha})
        row = self.row(folder)
        self.assertEqual((row["state"], row["reason"]), ("partial", "ocr_missing"))
        with patch.object(analysis, "_process", side_effect=ValueError) as model:
            center.control(self.catalog, row["id"], "retry")
            self.drain()
            self.assertEqual(model.call_args.args[:3], (folder, sha, ["ocr"]))
        self.assertEqual(analysis.status(folder, sha)["status"], "ready")
        self.assertTrue(analysis._complete(dest, sha))

    def test_generation_retry_cannot_submit_or_cancel_a_purchase(self):
        folder, _ = self.clip("recovery", failed=True)
        record = analysis.read_receipt(folder / "video.json")
        self.assertFalse(self.row(folder, "video_generation")["can_retry"])
        write_json(folder / "operation.json", generation._operation(folder, record, "private-handle"))
        recovered = self.row(folder, "video_generation")
        self.assertNotIn("private", json.dumps(recovered))
        self.assertTrue(recovered["can_retry"])
        self.assertFalse(recovered["can_cancel"])
        with self.assertRaises(RevisionConflict):
            center.control(self.catalog, recovered["id"], "cancel")
        self.poll.return_value = {"status": "completed", "steps": [{"type": "model_output", "content": [
            {"type": "video", "data": base64.b64encode(b"0000ftypisom0000moov0000mdat0000").decode()}]}]}
        center.control(self.catalog, recovered["id"], "retry")
        self.wait(lambda: not (folder / "operation.json").exists())
        self.assertEqual(self.row(folder, "video_generation")["state"], "ready")
        with self.assertRaises(RevisionConflict):
            center.control(self.catalog, recovered["id"], "retry")
        self.assertEqual(len(center.list_jobs(self.catalog)), 1)
        self.poll.assert_called_once_with("private-key", "private-handle")

    def test_crash_after_cancel_never_resumes_automatically(self):
        folder, sha = self.clip("crash")
        dest = analysis.output_dir(folder, sha, ["depth"])
        dest.mkdir(parents=True)
        write_json(folder / "analysis-selection.json", {"features": ["depth"], "video_sha256": sha})
        analysis._save(dest, sha, "analyzing", features=["depth"], done=1, total=3)
        with _render_lock(folder / "annotations.lock"):
            center.control(self.catalog, self.row(folder)["id"], "cancel")
        self.assertIsNone(analysis._pending_profile(folder, sha))
        row = self.row(folder)
        self.assertEqual(row["state"], "cancelled")
        with patch.object(analysis, "_process", side_effect=RuntimeError) as model:
            center.control(self.catalog, row["id"], "retry")
            self.drain()
            model.assert_called_once()

    def test_invalid_requests_and_other_packs_are_not_accessible(self):
        folder, _ = self.clip("untouched")
        row = self.row(folder, "video_generation")
        self.assertFalse(row["can_retry"])
        with self.assertRaises(ValueError):
            center.control(self.catalog, "video:../videos:analysis:123", "retry")
        with self.assertRaises(RevisionConflict):
            center.control(self.catalog, row["id"], "retry")
        self.assertEqual(center.list_jobs(Catalog(self.root, self.root / "other")), [])
        self.poll.assert_not_called()
