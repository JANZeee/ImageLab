"""Offline model adapter contracts, provenance and retry isolation."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import imageio_ffmpeg as ff
import numpy as np

from game_edit import annotation_policy as policy, model_compat as compat, model_manager
from game_edit import people_detector as people, perception_models as dense, video_frames
from game_edit.model_cache import checksum


def model(shape, *outputs, name="x"):
    session = Mock()
    session.get_inputs.return_value = [SimpleNamespace(name=name, shape=shape, type="tensor(float)")]
    session.get_outputs.return_value = [SimpleNamespace(shape=x.shape) for x in outputs]
    session.run.return_value = list(outputs)
    return session


class LocalModelTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(self.root)}))
        self.net = self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("network")))

    def profile(self, name):
        path = self.root / (name + ".onnx")
        path.write_bytes(name.encode())
        return dict(name=name, path=str(path), id=name, version="1", sha256=checksum(path))

    def test_yolox_rejects_decoded_boxes_and_wrong_classes(self):
        boxes = np.zeros((1, 8400, 85), np.float32)
        session = model([1, 3, 640, 640], boxes)
        with patch.object(compat, "_load", return_value=session):
            compat.validate("people", self.root)
            self.assertEqual(session.run.call_args.args[1]["x"].shape, (1, 3, 640, 640))
            for bad in (boxes[..., :6], boxes + np.nan, boxes + 2):
                session.run.return_value = [bad]
                with self.assertRaises(ValueError):
                    compat.validate("people", self.root)
            boxes[0, :, 1] = 300
            session.run.return_value = [boxes]
            with self.assertRaises(ValueError):
                compat.validate("people", self.root)

    def test_dense_models_require_dynamic_size_and_coco_class_mapping(self):
        shape = [1, 3, "h", "w"]
        values = np.arange(112 * 168, dtype=np.float32).reshape(1, 112, 168)
        depth = model(shape, values, name="pixel_values")
        classes = np.ones((1, 80, 134), np.float32)
        masks = np.ones((1, 80, 32, 48), np.float32)
        seg = model(shape, classes, masks, name="pixel_values")
        with patch.object(compat, "_load", side_effect=[depth, seg, seg, depth]):
            compat.validate("depth", self.root)
            compat.validate("segmentation", self.root)
            seg.run.return_value = [classes[..., :81], masks]
            with self.assertRaises(ValueError):
                compat.validate("segmentation", self.root)
            depth.get_inputs.return_value[0].shape = [1, 3, 112, 168]
            with self.assertRaises(ValueError):
                compat.validate("depth", self.root)

    def test_ocr_identity_and_dictionary(self):
        det = model([1, 3, "h", "w"], np.zeros((1, 1, 24, 40), np.float32))
        rec = model([1, 3, 48, "w"], np.full((1, 24, 4), .25, np.float32))
        dictionary = self.root / "en_dict.txt"
        with patch.object(compat, "_load", side_effect=[det, rec] * 2):
            dictionary.write_text("A\nB\n")
            compat.validate("ocr", self.root)
            dictionary.write_text("A\n")
            with self.assertRaises(ValueError):
                compat.validate("ocr", self.root)
        custom = self.profile("reader")
        with compat.pinned({"ocr": custom}):
            self.assertEqual(policy.model_dir(), Path(custom["path"]))
            self.assertTrue(policy.local_recipe("ppocr").endswith(custom["sha256"]))
        with patch.object(model_manager, "active", side_effect=ValueError("changed")):
            self.assertEqual(policy.defaults()["ocr_engine"], "ppocr")
            self.assertNotIn("ppocr", policy.available())
            with self.assertRaises(ValueError):
                policy.model_dir()

    def test_custom_model_cannot_be_overwritten_by_default_install(self):
        profile = self.profile("detector")
        with compat.pinned({"people": profile}), patch.object(people, "_load_session") as load:
            path = people.install_model()
            self.assertEqual(path, Path(profile["path"]))
            people._runtime(path)
            path.write_bytes(b"changed")
            with self.assertRaises(people.PeopleDetectorError):
                people._runtime(path)
            load.assert_called_once()
            self.net.assert_not_called()

    def test_selection_switch_invalidates_session_and_preserves_previous_job(self):
        first, second = self.profile("one"), self.profile("two")
        self.addCleanup(dense._session.cache_clear)
        with (patch.object(model_manager, "active", side_effect=[first, second]),
              patch("game_edit.inference_runtime.session", side_effect=["one", "two"]) as load):
            with compat.pinned():
                self.assertEqual(dense.recipe(dense.DEPTH)[-1], first["sha256"])
                self.assertEqual(dense.session(dense.DEPTH), "one")
                self.assertEqual(dense.session(dense.DEPTH), "one")
            self.assertEqual(dense.session(dense.DEPTH), "two")
            self.assertEqual(load.call_count, 2)
            self.net.assert_not_called()

    def test_video_resume_recomputes_only_switched_weights(self):
        models = {"depth": self.profile("one"), "segmentation": self.profile("two")}
        mask = np.ones((48, 64), np.uint8)

        def frames(*args, **kwargs):
            yield {"size": (64, 48), "fps": 24}
            yield bytes(64 * 48 * 3)

        def calculate(image):
            return mask * (2 if compat.selected("depth")["name"] == "new" else 1)

        def run():
            return video_frames.analyze("clip", self.root, lambda *_: None, list(models))

        with (patch.object(ff, "read_frames", side_effect=frames),
              patch.object(ff, "count_frames_and_secs", return_value=(1, 1/24)),
              patch.object(model_manager, "active", side_effect=models.__getitem__),
              patch.object(dense, "depth", side_effect=calculate) as depth,
              patch.object(video_frames, "_features", return_value=(mask, mask, [], {})) as seg):
            run()
            models["depth"] = self.profile("new")
            meta = run()
            run()
            self.assertNotIn("path", json.dumps(meta["local_models"]))
            self.assertEqual(meta["local_models"]["depth"]["name"], "new")
            self.assertEqual((depth.call_count, seg.call_count), (2, 1))
            with np.load(self.root / "0000.npz", allow_pickle=False) as stored:
                np.testing.assert_array_equal(stored["depth"], mask * 2)
                np.testing.assert_array_equal(stored["semantic"], mask)
                np.testing.assert_array_equal(stored["instances"], mask)
