import hashlib
import tempfile
import unittest
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from game_edit import people_detector as detector


class PersonDetectorTests(unittest.TestCase):
    def test_invalid_screenshot_rejected_before_loading_runtime(self):
        with patch.object(detector, "_runtime") as runtime:
            with self.assertRaises(ValueError):
                detector.detect_people(b"invalid")
            runtime.assert_not_called()

    def test_display_orientation_and_empty_result(self):
        frame = Image.new("RGB", (128, 64))
        exif = frame.getexif()
        exif[274] = 6
        data = BytesIO()
        frame.save(data, "JPEG", exif=exif)
        with (
            patch.object(detector, "_runtime", return_value=(None, None)),
            patch.object(detector, "_predict_view", return_value=[]) as infer,
        ):
            self.assertEqual(detector.detect_people(data.getvalue()), [])
        image, view, *_ = infer.call_args.args
        self.assertEqual(image.size, (64, 128))
        self.assertEqual(view, (0, 0, 64, 128))

    @unittest.skipUnless(find_spec("numpy"), "requires the people extra")
    def test_class_filter_clipping_and_original_tile_coordinates(self):
        import numpy as np

        # An anchor with stride 32 and 0 offsets gives a 32 x 32 pixel box.
        # The third box is clipped by the top of the tile inside the image.
        rows = np.zeros((1, 4, 85), dtype=np.float32)
        rows[0, :, 4:6] = 0.9
        rows[0, 1, 6] = 0.95  # A different COCO class wins.
        rows[0, 3, 4] = 0.1  # Low objectness despite a high class score.
        anchors = np.array([[0, 1, 32], [2, 1, 32], [1, 0, 32], [4, 1, 32]])
        session = Mock()
        session.run.return_value = [rows]
        session.get_inputs.return_value = [SimpleNamespace(name="input")]
        frame = Image.new("RGB", (1000, 900))
        view = (0, 100, 320, 420)
        predictions = list(detector._predict_view(frame, view, session, anchors))
        self.assertEqual(len(predictions), 1)
        score, box = predictions[0]
        self.assertAlmostEqual(score, 0.81, places=6)
        self.assertEqual(box, [0, 108, 8, 124])

    def test_overlapping_detections_keep_one_box_per_instance(self):
        rows = [
            (0.5, [20, 30, 40, 80]),
            (0.9, [21, 31, 41, 81]),
            (0.8, [39, 32, 59, 82]),
        ]
        self.assertEqual(detector._suppress_duplicates(rows), [
            {"category": "people", "bbox_xyxy": [21, 31, 41, 81], "score": 0.9},
            {"category": "people", "bbox_xyxy": [39, 32, 59, 82], "score": 0.8},
        ])

    def test_installer_verifies_download_before_replacing_and_reuses_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.onnx"
            path.write_bytes(b"old")
            expected = hashlib.sha256(b"published").hexdigest()
            with (
                patch.object(detector, "model_path", return_value=path),
                patch.object(detector, "_SHA256", expected),
                patch.object(detector.urllib.request, "urlopen") as download,
            ):
                download.side_effect = [BytesIO(b"partial"), BytesIO(b"published")]
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    detector.install_model()
                self.assertEqual(path.read_bytes(), b"old")
                self.assertEqual(list(path.parent.iterdir()), [path])
                self.assertEqual(detector.install_model(), path)
                self.assertEqual(detector.install_model(), path)
                self.assertEqual(download.call_count, 2)
