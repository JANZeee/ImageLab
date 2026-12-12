import hashlib
import tempfile
import unittest
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from game_edit import point_segmenter as segmenter


class PointSegmenterTests(unittest.TestCase):
    def test_installer_keeps_previous_graph_after_partial_download(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory).resolve()
            encoder, decoder = (
                Path(directory) / name for name in segmenter.MODEL_SHA256
            )
            encoder.write_bytes(b"encoder")
            decoder.write_bytes(b"previous")
            digests = {
                encoder.name: hashlib.sha256(b"encoder").hexdigest(),
                decoder.name: hashlib.sha256(b"decoder").hexdigest(),
            }
            with (
                patch.dict("os.environ", {"FRAMELAB_MOBILESAM_DIR": str(directory)}),
                patch.object(segmenter, "MODEL_SHA256", digests),
                patch.object(segmenter.urllib.request, "urlopen") as download,
            ):
                download.side_effect = [BytesIO(b"incomplete"), BytesIO(b"decoder")]
                with self.assertRaisesRegex(segmenter.PointSegmenterError, "SHA-256"):
                    segmenter.prepare_model()
                self.assertEqual(decoder.read_bytes(), b"previous")
                self.assertCountEqual(Path(directory).iterdir(), [encoder, decoder])
                self.assertEqual(segmenter.prepare_model(), (encoder, decoder))
                self.assertEqual(segmenter.prepare_model(), (encoder, decoder))
                self.assertEqual(download.call_count, 2)

    def test_invalid_points_are_rejected_before_loading_models(self):
        image = Image.new("RGB", (24, 10))
        with patch.object(segmenter, "_runtime") as runtime:
            for point in [None, (True, 2), (8.5, 2), (24, 5), (0, -1), [2]]:
                with (
                    self.subTest(point=point),
                    self.assertRaisesRegex(ValueError, "pixel"),
                ):
                    segmenter.segment_subject(image, point)
            runtime.assert_not_called()

    @unittest.skipUnless(find_spec("numpy"), "requires the inpaint extra")
    def test_candidate_coordinates_and_cache_key_follow_image_pixels(self):
        import numpy as np

        encoder, decoder = Mock(), Mock()
        encoder.run.return_value = [None]
        planes = np.full((1, 4, 20, 60), -1, dtype=np.float32)
        planes[0, 0, 1:5, 2:6] = 1
        planes[0, 1, 5:15, 15:35] = 1
        planes[0, 2, 8:12, 18:30] = 1
        scores = np.array([[0.99, 0.8, 0.6, np.nan]], dtype=np.float32)
        decoder.run.return_value = [planes, scores]
        image = Image.new("RGB", (60, 20), "red")
        segmenter._embedding.cache_clear()
        self.addCleanup(segmenter._embedding.cache_clear)
        with patch.object(segmenter, "_runtime", return_value=(encoder, decoder)):
            candidates = segmenter.segment_candidates(image, (20, 10))
            self.assertEqual(
                [m.getbbox() for _, m in candidates], [(15, 5, 35, 15), (18, 8, 30, 12)]
            )
            self.assertEqual(set(candidates[0][1].tobytes()), {0, 255})
            self.assertEqual(candidates[0][1].mode, "L")
            inputs = decoder.run.call_args.args[1]
            np.testing.assert_allclose(
                inputs["point_coords"][0], [[20 * 1024 / 60, 10 * 341 / 20], [0, 0]]
            )
            np.testing.assert_array_equal(inputs["point_labels"][0], [1, -1])
            self.assertEqual(
                encoder.run.call_args.args[1]["input_image"].shape, (341, 1024, 3)
            )
            segmenter.segment_candidates(image.copy(), (25, 10))
            self.assertEqual(encoder.run.call_count, 1)
            image.putpixel((25, 10), (255, 255, 0))
            segmenter.segment_candidates(image, (25, 10))
            self.assertEqual(encoder.run.call_count, 2)

    def test_refinement_rejects_an_unrelated_zoom_candidate(self):
        image = Image.new("RGB", (500, 400))
        initial = Image.new("L", image.size)
        initial.paste(255, (225, 145, 275, 245))

        def predict(view, points, labels):
            if labels == [1]:
                return [(0.85, initial)]
            self.assertEqual(labels, [1, 2, 3])
            self.assertEqual(view.size, (160, 160))
            bad = Image.new("L", view.size, 255)
            return [(1.0, bad)]

        with patch.object(segmenter, "_predict", side_effect=predict):
            result = segmenter.segment_subject(image, (250, 175))
        self.assertEqual(result.tobytes(), initial.tobytes())

    def test_missing_weights_raise_an_install_hint_without_network_access(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict("os.environ", {"FRAMELAB_MOBILESAM_DIR": directory}),
            patch.object(segmenter.urllib.request, "urlopen") as download,
        ):
            self.assertFalse(segmenter.is_available())
            with self.assertRaisesRegex(segmenter.PointSegmenterError, "--install"):
                segmenter.segment_subject(Image.new("RGB", (20, 20)), (10, 10))
            download.assert_not_called()

    def test_unreadable_cache_leaves_the_base_application_available(self):
        with (
            patch.object(segmenter.importlib.util, "find_spec", return_value=True),
            patch.object(segmenter, "model_paths", side_effect=RuntimeError("no home")),
        ):
            self.assertFalse(segmenter.is_available())

    def test_close_scores_prefer_an_enclosing_subject_over_a_part(self):
        part = Image.new("L", (80, 60))
        part.paste(255, (12, 12, 22, 22))
        whole = Image.new("L", part.size)
        whole.paste(255, (10, 10, 25, 40))
        unrelated = Image.new("L", part.size)
        unrelated.paste(255, (18, 16, 65, 45))
        scene = Image.new("L", part.size, 255)
        candidates = [(0.90, part), (0.89, unrelated), (0.88, whole), (0.87, scene)]
        self.assertIs(segmenter._whole_subject(candidates), whole)
        self.assertIs(segmenter._whole_subject([(0.95, part), (0.70, whole)]), part)

    @unittest.skipUnless(
        segmenter.is_available(),
        "verified MobileSAM weights and inpaint extra required",
    )
    def test_installed_model_selects_the_mounted_subject_from_a_torso_click(self):
        source = Path(__file__).resolve().parents[1] / "datasets/scenes/desert.png"
        if not source.is_file():
            self.skipTest("Requires the optional desert-scene fixture")
        with Image.open(source) as image:
            mask = segmenter.segment_subject(image, (480, 291))
            self.assertEqual(mask.size, image.size)
        # Spot checks on the visible hat, torso and mount, plus nearby road.
        for point in [(480, 240), (480, 291), (480, 357)]:
            self.assertEqual(mask.getpixel(point), 255)
        self.assertEqual(mask.getpixel((410, 290)), 0)
        self.assertEqual(mask.getpixel((425, 478)), 0)


if __name__ == "__main__":
    unittest.main()
