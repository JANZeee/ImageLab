"""A crash or lost response must never turn a status read into another purchase."""

import base64
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from game_edit import tasks
from game_edit import video_generation as video
from game_edit.catalog import Catalog, RevisionConflict


class VideoRecoveryTests(unittest.TestCase):
    clip = b"0000ftypisom0000moov0000mdat0000"

    def setUp(self):
        self.output = {"status": "completed", "steps": [{"type": "model_output", "content": [
            {"type": "video", "data": base64.b64encode(self.clip).decode()}]}]}
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
        self.catalog = Catalog(root, root / "runs")
        self.key = self.enterContext(patch.object(video, "model_key", return_value="secret-key"))
        self.post = self.enterContext(patch.object(video.gemini, "_post", return_value={
            "id": "remote-1", "status": "queued"}))
        self.poll = self.enterContext(patch.object(video, "_poll", return_value=self.output))
        self.analyze = self.enterContext(patch.object(video.video_annotations, "enqueue"))
        self.tid = tasks.create(self.catalog, {"request_id": "video-recovery"})["id"]
        self.folder = self.catalog.runs / "videos" / self.tid
        self.folder.mkdir(parents=True)
        self.receipt = {"title": None, "prompt": "pan", "seconds": 5, "model": video.MODEL, "source_sha256": None}
        video._save(self.folder, self.receipt, "running")

    def handle(self, ident="remote-1"):
        video.write_json(self.folder / "operation.json", video._operation(self.folder, self.receipt, ident))

    def record(self):
        return tasks.get(self.catalog, self.tid)["video"]

    def recover(self):
        video._recover_pending(self.catalog, threading.Event())

    def test_crash_after_post_checkpoint_then_reconnect_only_once(self):
        def crash(key, ident):
            self.assertEqual(json.loads((self.folder / "operation.json").read_bytes())["id"], ident)
            self.assertNotIn(key, (self.folder / "operation.json").read_text())
            self.assertNotIn(ident, json.dumps(self.record()))
            raise SystemExit

        self.poll.side_effect = crash
        with patch.object(video.time, "sleep"), self.assertRaises(SystemExit):
            video._render(video._claim(self.folder), self.folder, self.receipt, key="secret-key")
        self.assertEqual(self.record()["status"], "running")
        self.poll.side_effect = None
        self.recover()
        self.recover()
        self.post.assert_called_once()
        self.assertEqual(self.poll.call_count, 2)
        self.poll.assert_called_with("secret-key", "remote-1")
        self.assertEqual(self.record()["status"], "ready")
        self.assertEqual(self.record()["annotations"], {"status": "idle"})
        self.assertEqual((self.folder / "clip.mp4").read_bytes(), self.clip)
        self.assertFalse((self.folder / "operation.json").exists())
        self.analyze.assert_not_called()

    def test_interrupted_post_without_handle_is_never_repeated(self):
        self.recover()
        self.assertEqual(self.record()["status"], "failed")
        self.assertIn("状态未知", self.record()["error"])
        video.submit(self.catalog, {"task_id": self.tid, "prompt": "pan", "seconds": 5})
        self.post.assert_not_called()
        self.poll.assert_not_called()

    def test_missing_receipt_with_private_handle_blocks_repurchase(self):
        self.handle()
        (self.folder / "video.json").unlink()
        with self.assertRaises(RevisionConflict):
            video.submit(self.catalog, {"task_id": self.tid, "prompt": "pan", "seconds": 5})
        self.post.assert_not_called()

    def test_invalid_handle_never_polled(self):
        self.handle("../private")
        self.recover()
        self.assertEqual(self.record()["status"], "failed")
        self.assertNotIn("private", self.record()["error"])
        self.post.assert_not_called()
        self.poll.assert_not_called()

    def test_published_clip_survives_receipt_interruption_without_key(self):
        (self.folder / "clip.mp4").write_bytes(self.clip)
        self.recover()
        self.assertEqual(self.record()["sha256"], video.digest(self.clip))
        self.assertEqual(self.record()["size"], len(self.clip))
        self.key.assert_not_called()
        self.post.assert_not_called()
        self.poll.assert_not_called()

    def test_no_recovery_of_corrupt_clip_or_foreign_operation(self):
        (self.folder / "clip.mp4").write_bytes(b"not an mp4")
        self.recover()
        self.assertIn("损坏", self.record()["error"])
        (self.folder / "clip.mp4").unlink()
        self.handle()
        self.receipt["prompt"] = "different request"
        video._save(self.folder, self.receipt, "running")
        self.recover()
        self.assertIn("不匹配", self.record()["error"])
        self.post.assert_not_called()
        self.poll.assert_not_called()

    def test_recovery_respects_owner_and_slot_then_recovers_when_available(self):
        self.handle()
        with video._claim(self.folder):
            self.recover()
            self.assertEqual(self.record()["status"], "running")
            self.poll.assert_not_called()
        self.recover()
        self.poll.assert_called_once_with("secret-key", "remote-1")
        self.post.assert_not_called()

    def test_deleted_connection_is_resumable_after_reconfiguration(self):
        self.handle()
        self.key.return_value = None
        self.recover()
        self.assertIn("Google", self.record()["error"])
        self.poll.assert_not_called()
        self.key.return_value = "replacement"
        self.recover()
        self.assertNotIn("error", self.record())
        self.poll.assert_called_once_with("replacement", "remote-1")
        self.post.assert_not_called()

    def test_network_retry_is_bounded_and_retains_handle_for_startup(self):
        self.poll.side_effect = video._TransientPoll("untrusted")
        with patch.object(video.time, "sleep") as sleep:
            video._render(video._claim(self.folder), self.folder, self.receipt, key="secret-key")
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [5, 1, 2])
        self.assertEqual(self.poll.call_count, 3)
        self.assertNotIn("untrusted", self.record()["error"])
        self.assertTrue(video.is_recoverable(self.folder))
        self.poll.side_effect = None
        self.recover()
        self.assertEqual(self.record()["status"], "ready")
        self.post.assert_called_once()

    def test_stop_during_poll_leaves_handle_resumable(self):
        self.handle()
        called, finished = threading.Event(), threading.Event()
        run = video._recover_pending

        def run_and_signal(*args):
            try:
                run(*args)
            finally:
                finished.set()

        def pending(*args):
            called.set()
            return {"status": "running"}

        self.poll.side_effect = pending
        with patch.object(video, "_recover_pending", side_effect=run_and_signal):
            stop = video.start_worker(self.catalog)
            self.assertTrue(called.wait(3))
            stop.set()
            self.assertTrue(finished.wait(3))
        self.assertEqual(self.record()["status"], "running")
        self.poll.side_effect = None
        self.recover()
        self.assertEqual(self.record()["status"], "ready")
        self.post.assert_not_called()
