import base64
import json
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import Mock, patch

from game_edit import tasks, video_generation as video
from game_edit.catalog import Catalog, RevisionConflict
from game_edit.lab import LabServer


class VideoTests(unittest.TestCase):
    clip = b"0000ftypisom0000moov0000mdat0000"

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
        self.catalog = Catalog(root, root / "runs")
        self.tid = tasks.create(self.catalog, {"request_id": "video"})["id"]
        self.data = {"task_id": self.tid, "prompt": "Run through the meadow", "seconds": 3}
        self.enqueue = self.enterContext(patch.object(video.video_annotations, "enqueue"))
        self.key = self.enterContext(patch.object(video, "model_key", return_value="private-test-key"))

    def finish(self):
        for _ in range(200):
            v = tasks.get(self.catalog, self.tid)["video"]
            if v["status"] != "running":
                return v
            time.sleep(.01)
        self.fail("Video job did not finish")

    def test_text_reference_and_poll(self):
        output = {"status": "completed", "steps": [{"type": "model_output", "content": [
            {"type": "video", "data": base64.b64encode(self.clip).decode()}]}]}
        with patch.object(video.gemini, "_post", return_value=output) as post:
            self.assertEqual(video.generate("key", "pan", 5, None), self.clip)
            body = post.call_args.args[1]
            self.assertEqual(body["input"], "pan")
            self.assertEqual(body["response_format"]["duration"], "5s")
            post.return_value = {"status": "in_progress", "id": "job-2"}
            with patch.object(video.time, "sleep"), patch.object(video, "_poll", return_value=output) as poll:
                self.assertEqual(video.generate("key", "pan", 3, b"source"), self.clip)
                poll.assert_called_once_with("key", "job-2")
            self.assertEqual(post.call_count, 2)
            body = post.call_args.args[1]
            self.assertEqual(body["input"][0]["type"], "image")
            self.assertEqual(body["generation_config"]["video_config"]["task"], "image_to_video")
            post.return_value = {"status": "completed", "steps": []}
            with self.assertRaises(video.gemini.GeminiError):
                video.generate("key", "pan", 3, None)

    def test_invalid_inputs_stay_draft(self):
        with patch.object(video, "generate") as generate:
            for changes in [{"seconds": True}, {"seconds": 4}, {"prompt": " "}, {"source_image": "bad"}]:
                with self.assertRaises(ValueError):
                    video.submit(self.catalog, self.data | changes)
            self.key.return_value = None
            self.assertFalse(video.config()["available"])
            with self.assertRaises(ValueError):
                video.submit(self.catalog, self.data)
            generate.assert_not_called()
            self.assertEqual(tasks.get(self.catalog, self.tid)["status"], "draft")

    def test_duplicate_submission_and_failure(self):
        with patch.object(video, "generate", side_effect=RuntimeError("private-test-key")) as generate:
            video.submit(self.catalog, self.data)
            self.assertEqual(self.finish()["status"], "failed")
            retry = video.submit(self.catalog, self.data)
            self.assertNotIn("private-test-key", json.dumps(retry))
            generate.assert_called_once()
            with self.assertRaises(RevisionConflict):
                video.submit(self.catalog, self.data | {"seconds": 5})
            with self.assertRaises(RevisionConflict):
                tasks.start(self.catalog, self.tid, "/api/screenshots", {}, Mock())

    def test_video_api_playback_and_seek(self):
        server = LabServer(0, self.catalog)
        self.addCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(conn.close)
        with patch.object(video, "generate", return_value=self.clip) as generate:
            conn.request("POST", "/api/videos", json.dumps(self.data), {"Content-Type": "application/json"})
            response = conn.getresponse()
            self.assertEqual(response.status, 202, response.reason)
            self.assertEqual(json.loads(response.read())["task"]["id"], self.tid)
            self.assertEqual(self.finish()["status"], "ready")
            video.submit(self.catalog, self.data)
            generate.assert_called_once()
        self.enqueue.assert_not_called()
        self.assertTrue(video.config()["selective_analysis"])
        self.assertEqual(self.finish()["annotations"], {"status":"idle"})
        payload = {"task_id":self.tid, "sha256":video.digest(self.clip)}
        for invalid in [None, True, 4, "depth", [], ["other"], ["people", "people"], [["depth"]]]:
            with self.assertRaises(ValueError):
                video.annotate(self.catalog, {**payload, "features":invalid})
        with self.assertRaises(RevisionConflict):
            video.annotate(self.catalog, {**payload, "sha256":"mismatch", "features":["ocr"]})
        self.enqueue.assert_not_called()
        headers = {"Content-Type":"application/json"}
        conn.request("POST", "/api/videos/annotate", json.dumps({**payload, "features":[]}), headers)
        reply = conn.getresponse()
        self.assertEqual(reply.status, 400)
        reply.read()
        self.enqueue.assert_not_called()
        conn.request("POST", "/api/videos/annotate",
                     json.dumps({**payload,"features":["segmentation","depth"]}), headers)
        reply = conn.getresponse()
        self.assertEqual(reply.status, 202)
        reply.read()
        self.enqueue.assert_called_once_with(self.catalog.runs / "videos" / self.tid, video.digest(self.clip),
                                             ["depth","segmentation"])
        video.annotate(self.catalog, payload)
        self.assertEqual(self.enqueue.call_args.args[2],list(video.video_annotations.FEATURES))
        for byte_range, code, expected in [
            (None, 200, self.clip), ("bytes=4-7", 206, b"ftyp"), ("bytes=-4", 206, b"0000"),
            ("bytes=12-", 206, self.clip[12:]), ("bytes=999-", 416, b"")
        ]:
            headers = {"Range": byte_range} if byte_range else {}
            conn.request("GET", f"/api/videos/{self.tid}/clip.mp4", headers=headers)
            reply = conn.getresponse()
            self.assertEqual(reply.status, code)
            self.assertEqual(reply.read(), expected)
            if byte_range:
                self.assertTrue(reply.getheader("Content-Range").endswith(f"/{len(self.clip)}"))


        # A selected profile must stream its own artifacts, never those of a prior full run.
        root = self.catalog.runs / "videos" / self.tid
        partial = video.video_annotations.output_dir(root, payload["sha256"], ["depth"])
        partial.mkdir(parents=True)
        for filename in video.video_annotations.FILES:
            (root/filename).write_bytes(b"older")
            (partial/filename).write_bytes(b"depth")
        video.video_annotations._save(partial, payload["sha256"], "ready",
                                      features=["depth"], sizes={k:5 for k in video.video_annotations.FILES})
        video.write_json(root/"analysis-selection.json",
                         {"features":["depth"], "video_sha256":payload["sha256"]})
        for filename in video.video_annotations.FILES:
            conn.request("GET", f"/api/videos/{self.tid}/{filename}")
            reply = conn.getresponse()
            self.assertEqual(reply.status, 200)
            self.assertEqual(reply.read(), b"depth")

    def test_receipt_poll_recovers_from_windows_sharing_error(self):
        path = Mock()
        path.read_bytes.side_effect = [PermissionError(13,"busy"), b'{"status":"ready"}']
        self.assertEqual(video.video_annotations.read_receipt(path), {"status":"ready"})
        self.assertEqual(path.read_bytes.call_count, 2)
