import json
import tempfile
import threading
import time
import unittest
from io import BytesIO
from itertools import combinations
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import imageio_ffmpeg as ff
import numpy as np
from PIL import Image

from game_edit import video_annotations as jobs, video_labels, video_frames, video_preview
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


    def test_every_combination_runs_only_requested_models(self):
        pixels = bytes(64*48*3)
        mask = np.zeros((48,64), dtype=np.uint8)
        install = self.enterContext(patch.object(video_frames.people_detector, "install_model"))
        models = {
            "people": self.enterContext(patch.object(video_frames, "_detect", return_value=[])),
            "ocr": self.enterContext(patch.object(video_frames, "_ocr", return_value=[])),
            "depth": self.enterContext(patch.object(video_frames.perception_models,"depth",return_value=mask)),
            "segmentation": self.enterContext(patch.object(video_frames, "_features",
                                                         return_value=(mask,mask,[],{1:"person"}))),
        }
        def decode(*args, **kwargs):
            yield {"size":(64,48), "fps":24}
            yield pixels
        self.enterContext(patch.object(ff, "read_frames", side_effect=decode))
        self.enterContext(patch.object(ff, "count_frames_and_secs", return_value=(1,1/24)))
        for n in range(1,len(jobs.FEATURES)+1):
            for features in combinations(jobs.FEATURES, n):
                with self.subTest(features=features):
                    for mock in [install,*models.values()]:
                        mock.reset_mock()
                    work = self.folder / "-".join(features)
                    meta = video_frames.analyze(self.src, work, lambda *_: None, features)
                    self.assertEqual(meta["features"],list(features))
                    self.assertEqual(install.call_count,int("people" in features))
                    for key, model in models.items():
                        self.assertEqual(model.call_count,int(key in features))
                    rows, scale = video_labels.collect(work, meta)
                    maps = video_labels.maps_for(work, meta, 0)
                    self.assertEqual("ocr" in rows[0],"ocr" in features)
                    self.assertEqual("people" in rows[0],"people" in features)
                    self.assertEqual("instances" in rows[0],"segmentation" in features)
                    self.assertEqual(scale is not None,"depth" in features)
                    rgb = Image.frombytes("RGB",(64,48),pixels)
                    preview = video_preview.draw(rgb, rows[0], maps[0], maps[1], scale, video_preview.palette(),1)
                    self.assertEqual(preview.size,video_preview.size_for(features))
                    with ZipFile(BytesIO(), "w") as archive:
                        jobs._archive_frame(archive, rows[0], rgb, *maps)
                        self.assertEqual("frames/0000/depth.npy" in archive.namelist(),"depth" in features)
                        self.assertEqual("frames/0000/semantic.png" in archive.namelist(),"segmentation" in features)
                        self.assertEqual("frames/0000/instances.png" in archive.namelist(),"segmentation" in features)

    def test_choice_cache_reactivation_and_recovery(self):
        writer = ff.write_frames(str(self.src), (64, 48), fps=6, codec="libx264")
        writer.send(None)
        for i in range(3):
            writer.send(bytes([i*80])*64*48*3)
        writer.close()
        sha = digest(self.src.read_bytes())
        mask = np.zeros((48,64), dtype=np.uint8)
        install = self.enterContext(patch.object(video_frames.people_detector, "install_model"))
        detect = self.enterContext(patch.object(video_frames, "_detect"))
        ocr = self.enterContext(patch.object(video_frames, "_ocr"))
        seg = self.enterContext(patch.object(video_frames, "_features",return_value=(mask,mask,[],{1:"person"})))
        depth = self.enterContext(patch.object(video_frames.perception_models, "depth", return_value=mask))

        def run(features):
            worker = jobs.enqueue(self.folder, sha, features)
            worker.join(25)
            self.assertFalse(worker.is_alive())
            report = jobs.status(self.folder,sha)
            self.assertEqual(report["features"],features)
            return report

        for features in [["depth"],["segmentation"]]:
            report = run(features)
            self.assertEqual(report["status"],"ready",report)
            self.assertNotIn("tracks",report)
            self.assertNotIn("ocr_missing",report)
            folder = jobs.output_dir(self.folder,sha,features)
            self.assertEqual(ff.count_frames_and_secs(str(folder/"preview.mp4"))[0],3)
            with ZipFile(folder/"annotations.zip") as z:
                manifest = json.loads(z.read("manifest.json"))
                self.assertEqual(manifest["schema"],"imagelab.video.v2")
                self.assertNotIn("detection",manifest)
                self.assertNotIn("ocr_engine",manifest)
                self.assertEqual("segmentation" in manifest, "segmentation" in features)
                self.assertEqual("depth" in manifest, "depth" in features)
                self.assertEqual(manifest["features"],features)
                self.assertEqual(z.read("clip.mp4"),self.src.read_bytes())
                row = json.loads(z.read("frames/0001/labels.json"))
                self.assertNotIn("people",row)
                self.assertNotIn("ocr",row)
                self.assertEqual("frames/0001/depth.npy" in z.namelist(),"depth" in features)
                self.assertEqual("frames/0001/semantic.png" in z.namelist(),"segmentation" in features)
        install.assert_not_called()
        detect.assert_not_called()
        ocr.assert_not_called()
        self.assertEqual(depth.call_count,3)
        self.assertEqual(seg.call_count,3)
        with patch.object(jobs,"_process",side_effect=RuntimeError("sensitive")) as model:
            failed = run(["ocr"])
            self.assertEqual(failed["status"],"failed")
            self.assertNotIn("sensitive", str(failed))
            self.assertEqual(failed["cached_features"],[["depth"],["segmentation"]])
            self.assertEqual(run(["depth"])["status"],"ready")
            self.assertEqual(run(["depth"])["status"],"ready")
            self.assertEqual(run(["segmentation"])["status"],"ready")
            self.assertEqual(model.call_count,1)

    def test_v1_still_downloadable_when_switching_profiles(self):
        sha = digest(b"video")
        for name in jobs.FILES:
            (self.folder/name).write_bytes(b"x")
        jobs._save(self.folder, sha, "ready", sizes={k:1 for k in jobs.FILES})
        self.assertEqual(jobs.status(self.folder, sha)["features"], list(jobs.FEATURES))
        with patch.object(jobs, "_process", side_effect=ValueError("model missing")) as model:
            jobs.enqueue(self.folder,sha,["depth"]).join(5)
            self.assertEqual(jobs.status(self.folder,sha)["status"],"failed")
            jobs.enqueue(self.folder,sha).join(5)
            self.assertEqual(jobs.status(self.folder,sha)["status"],"ready")
            self.assertEqual(model.call_count,1)
