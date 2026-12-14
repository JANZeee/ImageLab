import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import imageio_ffmpeg as ff
import numpy as np

from game_edit import video_annotations as jobs
from game_edit import video_frames
from game_edit.catalog import RevisionConflict, digest
from game_edit.layout import _render_lock
from game_edit.workflow import write_json


class VideoAnalysisQueueTests(unittest.TestCase):
    def setUp(self):
        self.root = SimpleNamespace(runs=Path(self.enterContext(tempfile.TemporaryDirectory())))

    def clip(self, name, *, pack=False, data=b"clip"):
        runs = self.root.runs / "packs" / "example" if pack else self.root.runs
        folder = runs / "videos" / ("task-" + name)
        folder.mkdir(parents=True)
        (folder / "clip.mp4").write_bytes(data)
        sha = digest(data)
        write_json(folder / "video.json", {"status": "ready", "sha256": sha, "size": len(data)})
        return folder, sha

    def pending(self, folder, sha, status="analyzing", features=("depth",)):
        selected = list(features)
        dest = jobs.output_dir(folder, sha, selected)
        dest.mkdir(parents=True, exist_ok=True)
        jobs._save(dest, sha, status, features=selected)
        write_json(folder / "analysis-selection.json", {"video_sha256": sha, "features": selected})
        return dest

    def wait_idle(self):
        for _ in range(500):
            with jobs._STATE:
                if not any(p.is_relative_to(self.root.runs) for p in jobs._PENDING):
                    return
            time.sleep(.02)
        self.fail("Worker did not drain the queue")

    def test_one_worker_fifo_duplicate_and_failure_isolation(self):
        clips = [self.clip(str(i), pack=(i == 1)) for i in range(5)]
        started, release = threading.Event(), threading.Event()
        workers = []

        def process(*_):
            workers.append(threading.current_thread())
            started.set()
            release.wait(5)
            raise RuntimeError("private")

        with patch.object(jobs, "_process", side_effect=process) as run:
            first = jobs.enqueue(*clips[0], ["depth"])
            self.assertTrue(started.wait(3))
            try:
                others = [jobs.enqueue(*clip, ["depth"]) for clip in clips[1:]]
                self.assertIs(jobs.enqueue(*clips[1], ["depth"]), others[0])
                with self.assertRaises(RevisionConflict):
                    jobs.enqueue(*clips[1], ["ocr"])
                self.assertEqual(jobs.status(*clips[1])["status"], "queued")
                self.assertEqual(run.call_count, 1)
                self.assertEqual(sum(t.name == "video-analysis" for t in threading.enumerate()), 1)
            finally:
                release.set()
                self.wait_idle()
            self.assertFalse(first.is_alive())
            self.assertEqual([c.args[0] for c in run.call_args_list], [v[0] for v in clips])
            self.assertEqual(len(set(workers)), 1)
            for clip in clips:
                self.assertEqual(jobs.status(*clip)["reason"], "RuntimeError")

    def test_startup_only_recovers_matching_explicit_requests(self):
        self.clip("never-selected")
        folder, sha = self.clip("legacy")
        jobs._save(folder, sha, "queued", features=list(jobs.FEATURES))
        self.pending(*self.clip("done"), status="ready")
        self.pending(*self.clip("failed"), status="failed")
        folder, sha = self.clip("stale")
        self.pending(folder, "a"*64)
        folder, sha = self.clip("wrong-profile")
        dest = self.pending(folder, sha)
        jobs._save(dest, sha, "analyzing", features=["people"])
        folder, sha = self.clip("malformed")
        write_json(folder / "analysis-selection.json", {"video_sha256": sha, "features": []})
        expected = [self.clip("a"), self.clip("b"), self.clip("c", pack=True)]
        for clip, stage in zip(expected, jobs.ACTIVE, strict=True):
            self.pending(*clip, status=stage)
        with patch.object(jobs, "_process", side_effect=RuntimeError) as run:
            stop = jobs.start_worker(self.root)
            self.addCleanup(stop.set)
            for _ in range(300):
                if all(jobs.status(*clip)["status"] == "failed" for clip in expected):
                    break
                time.sleep(.02)
            self.wait_idle()
            self.assertCountEqual([c.args[:3] for c in run.call_args_list], [(*clip, ["depth"]) for clip in expected])

    def test_dispatch_io_failure_retries_then_publishes_safe_terminal_state(self):
        folder, sha = self.clip("busy")
        with patch.object(jobs, "_execute", side_effect=PermissionError("private")) as execute:
            jobs.enqueue(folder, sha, ["ocr"]).join(3)
            self.assertEqual(execute.call_count, 3)
        result = jobs.status(folder, sha)
        self.assertEqual((result["status"], result["reason"]), ("failed", "PermissionError"))
        self.assertNotIn("private", str(result))

    def test_dispatch_recovers_from_transient_io_failure(self):
        folder, sha = self.clip("transient")
        with patch.object(jobs, "_pending_profile", side_effect=[OSError, ["ocr"]]) as claim, \
                patch.object(jobs, "_process", side_effect=ValueError) as process:
            jobs.enqueue(folder, sha, ["ocr"]).join(3)
            self.assertEqual(claim.call_count, 2)
            process.assert_called_once()
        self.assertEqual(jobs.status(folder, sha)["reason"], "ValueError")

    def test_unwritable_failure_receipt_does_not_claim_still_queued(self):
        folder, sha = self.clip("unwritable")
        with patch.object(jobs, "_execute", side_effect=OSError), \
                patch.object(jobs, "_failure", side_effect=PermissionError), self.assertLogs(jobs.LOG):
            jobs.enqueue(folder, sha, ["ocr"]).join(3)
        self.assertEqual(jobs.status(folder, sha)["status"], "interrupted")

    def test_another_process_completed_while_waiting_for_workspace_slot(self):
        folder, sha = self.clip("pack", pack=True)
        with patch.object(jobs, "_process") as process:
            with _render_lock(self.root.runs / "video-analysis.lock"):
                ticket = jobs.enqueue(folder, sha, ["depth"])
                ticket.join(.15)
                self.assertTrue(ticket.is_alive())
                dest = jobs.output_dir(folder, sha, ["depth"])
                jobs._save(dest, sha, "ready", features=["depth"])
            ticket.join(3)
            self.assertFalse(ticket.is_alive())
            process.assert_not_called()

    def test_shutdown_leaves_waiting_job_for_immediate_restart(self):
        folder, sha = self.clip("restart")
        with patch.object(jobs, "_process", side_effect=RuntimeError) as process:
            with _render_lock(self.root.runs / "video-analysis.lock"):
                stop = jobs.start_worker(self.root)
                jobs.enqueue(folder, sha, ["ocr"])
                stop.set()
                resumed = jobs.start_worker(self.root)
                self.addCleanup(resumed.set)
                process.assert_not_called()
            for _ in range(300):
                if jobs.status(folder, sha)["status"] == "failed":
                    break
                time.sleep(.02)
            self.wait_idle()
            process.assert_called_once_with(folder, sha, ["ocr"], resumed)

    def test_resume_skips_completed_frames_and_unrequested_models(self):
        source = self.root.runs / "source.mp4"
        writer = ff.write_frames(str(source), (64, 48), fps=6, codec="libx264")
        writer.send(None)
        for i in range(3):
            writer.send(bytes([i*80])*64*48*3)
        writer.close()
        folder, sha = self.clip("resume", data=source.read_bytes())
        dest = self.pending(folder, sha)
        mask = np.zeros((48, 64), dtype=np.uint8)
        depth = self.enterContext(patch.object(video_frames.perception_models, "depth", return_value=mask))
        ocr = self.enterContext(patch.object(video_frames, "_ocr"))
        people = self.enterContext(patch.object(video_frames, "_detect"))
        segmentation = self.enterContext(patch.object(video_frames, "_features"))

        entered, release = threading.Event(), threading.Event()

        def first_frame(*_):
            entered.set()
            release.wait(5)
            return mask

        # Replay the identical decoded frames on both sides of the interruption.
        with jobs.video_preview.decode(source, (64, 48)) as stream:
            frames = list(stream)

        def replay(*args, **kwargs):
            yield {"size": (64, 48), "fps": 6}
            yield from frames

        self.enterContext(patch.object(ff, "read_frames", side_effect=replay))
        depth.side_effect = first_frame
        old = jobs.start_worker(self.root)
        try:
            self.assertTrue(entered.wait(3))
        finally:
            old.set()
            release.set()
            self.wait_idle()
        self.assertEqual(depth.call_count, 1)
        self.assertTrue((dest / "features-v1" / sha / "0000.npz").is_file())
        self.assertEqual(jobs.read_receipt(dest / "annotations.json")["status"], "analyzing")
        depth.side_effect = None
        stop = jobs.start_worker(self.root)
        self.addCleanup(stop.set)
        for _ in range(500):
            if jobs.status(folder, sha)["status"] == "ready":
                break
            time.sleep(.02)
        self.wait_idle()
        self.assertEqual(jobs.status(folder, sha)["frames"], 3)
        self.assertEqual(depth.call_count, 3)
        for model in (ocr, people, segmentation):
            model.assert_not_called()
