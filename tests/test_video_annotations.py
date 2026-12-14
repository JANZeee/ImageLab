import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import imageio_ffmpeg as ff
import numpy as np
from PIL import Image

from game_edit import video_annotations as jobs, video_labels, video_frames
from game_edit.catalog import digest
from game_edit.hud_ocr import _original_box


class AnnotationTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src = self.folder / "clip.mp4"

    def enqueue(self, sha):
        worker = jobs.enqueue(self.folder, sha)
        self.addCleanup(worker.join, 10)
        return worker

    def finish(self, sha):
        for _ in range(500):
            result = jobs.status(self.folder, sha)
            if result["status"] not in jobs.ACTIVE:
                return result
            time.sleep(.02)
        self.fail("Job did not finish")

    def test_resume_and_ignore_duplicate(self):
        jobs._save(self.folder, "abc", "analyzing")
        self.assertEqual(jobs.status(self.folder, "abc")["status"], "interrupted")
        self.assertEqual(jobs.status(self.folder, "def")["status"], "idle")
        release = threading.Event()
        def blocked(*args):
            release.wait(5)
            raise RuntimeError("private")
        with patch.object(jobs, "_process", side_effect=blocked) as process:
            self.enqueue("abc")
            self.enqueue("abc")
            self.assertEqual(jobs.status(self.folder, "abc")["status"], "queued")
            release.set()
            result = self.finish("abc")
            self.assertEqual(process.call_count, 1)
            self.assertEqual(result["status"], "failed")
            self.assertNotIn("private", str(result))

    def test_ocr_coordinates_use_original_pixels(self):
        # Deskewing moved the same stationary digits in opposite directions.
        for raw, angle in [([604,650,628,672],-4.5), ([662,647,688,670],6.6)]:
            x,y,r,b = _original_box(raw, (1280,720), angle)
            self.assertAlmostEqual((x+r)/2, 640, delta=2)
            self.assertAlmostEqual((y+b)/2, 661, delta=2)
        self.assertEqual(_original_box([10,12,24,28], (50,50), 0), [10,12,24,28])

    def test_input_integrity(self):
        self.src.write_bytes(b"changed")
        with patch.object(video_frames, "analyze") as analyze:
            self.enqueue("a"*64)
            self.assertEqual(self.finish("a"*64)["status"], "failed")
            analyze.assert_not_called()

    def test_round_trip(self):
        writer = ff.write_frames(str(self.src), (64, 48), fps=6, codec="libx264")
        writer.send(None)
        for i in range(3):
            writer.send(bytes([i*80])*64*48*3)
        writer.close()
        sha = digest(self.src.read_bytes())
        mask = np.zeros((48,64), dtype=np.uint16)
        mask[10:42, 12:32] = 1
        self.enterContext(patch.object(video_frames.people_detector, "install_model"))
        self.enterContext(patch.object(video_frames, "_features", return_value=(
            mask, mask, [{"id": 1, "class_id": 1, "score": .8}], {1: "person"})))
        self.enterContext(patch.object(video_frames.perception_models, "depth", return_value=mask))
        self.enterContext(patch.object(video_frames, "_detect", return_value=[
            {"category": "people", "bbox_xyxy": [12,10,32,42], "score": .9},
            {"category": "people", "bbox_xyxy": [12,10,32,23], "score": .8}]))
        word = {"text":"12", "bbox_xyxy":[40,4,54,22]}
        self.enterContext(patch.object(video_frames, "_ocr", side_effect=[
            [word], [word], [{**word, "text":"13"}]]))
        self.enqueue(sha).join(12)
        report = self.finish(sha)
        self.assertEqual(report["status"], "ready", report)
        self.assertEqual((report["tracks"], report["people"], report["ocr"]), (1,3,2))
        with ZipFile(self.folder/"annotations.zip") as bundle:
            self.assertIsNone(bundle.testzip())
            self.assertEqual(digest(bundle.read("clip.mp4")), sha)
            self.assertEqual(json.loads(bundle.read("manifest.json"))["frames"], 3)
            with bundle.open("frames/0002/rgb.png") as f:
                row = json.loads(bundle.read("frames/0002/labels.json"))
                self.assertEqual(row["rgb_sha256"], digest(Image.open(f).tobytes()))
                self.assertEqual(row["ocr"], [])
                self.assertEqual(row["ocr_review"][0]["text"], "13")
        (self.folder/"annotations.zip").unlink()
        self.assertEqual(jobs.status(self.folder, sha)["status"], "interrupted")

    def test_gap_needs_measurement_on_current_frame(self):
        p = {"track_id":1, "bbox_xyxy":[51,40,80,93]}
        rows = [{"people":[p]}, {"people":[]}, {"people":[p]}]
        im = Image.new("RGB", (300,300))
        with patch.object(video_frames, "_detect", return_value=[]) as detect:
            video_labels.recover_gaps(rows, 1, im)
            self.assertEqual(rows[1]["people"], [])
            detect.return_value = [{"bbox_xyxy":[52,41,81,93],"score":.88}]
            video_labels.recover_gaps(rows, 1, im)
            self.assertEqual(rows[1]["people"][0]["bbox_xyxy"], [52,41,81,93])
