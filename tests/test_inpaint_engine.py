import hashlib
import tempfile
import unittest
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageChops, ImageDraw

from game_edit import inpaint_engine as engine


class InpaintEngineTests(unittest.TestCase):
    def test_model_setup_verifies_before_replacing_and_reuses_cache(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "lama_fp32.onnx"
            path.write_bytes(b"existing")
            with (
                patch.object(engine, "model_path", return_value=path),
                patch.object(engine, "MODEL_SHA256", hashlib.sha256(b"published").hexdigest()),
                patch.object(engine.urllib.request, "urlopen") as download,
            ):
                download.side_effect = [BytesIO(b"partial"), BytesIO(b"published")]
                with self.assertRaisesRegex(engine.InpaintError, "SHA-256"):
                    engine.prepare_model()
                self.assertEqual(path.read_bytes(), b"existing")
                self.assertEqual(list(path.parent.iterdir()), [path])
                self.assertEqual(engine.prepare_model(), path)
                self.assertEqual(engine.prepare_model(), path)
                self.assertEqual(download.call_count, 2)

    def test_mask_shape_and_empty_mask(self):
        image = Image.new("RGB", (60, 32), "teal")
        with patch.object(engine, "_runtime") as runtime:
            with self.assertRaisesRegex(ValueError, "dimensions"):
                engine.inpaint(image, Image.new("L", (32, 60)))
            result = engine.inpaint(image, Image.new("L", image.size))
            self.assertIsNone(ImageChops.difference(image, result).getbbox())
            runtime.assert_not_called()

    @unittest.skipUnless(find_spec("numpy"), "requires the inpaint extra")
    def test_non_square_frame_keeps_unselected_pixels_and_thin_masks(self):
        import numpy as np

        image = Image.new("RGB", (1500, 47), "black")
        mask = Image.new("L", image.size)
        draw = ImageDraw.Draw(mask)
        draw.point((61, 11), fill=255)
        draw.point((1469, 42), fill=255)
        session = Mock()
        session.run.return_value = [np.full((1, 3, 512, 512), 190, dtype=np.float32)]
        with patch.object(engine, "_runtime", return_value=(np, session)):
            result = engine.inpaint(image, mask)
        inputs = session.run.call_args.args[1]
        self.assertEqual(inputs["image"].shape, (1, 3, 512, 512))
        self.assertTrue(inputs["mask"].any())
        self.assertEqual(result.size, image.size)
        expected = Image.composite(Image.new("RGB", image.size, (190, 190, 190)), image, mask)
        self.assertIsNone(ImageChops.difference(result, expected).getbbox())

    def test_missing_model_raises_instead_of_substituting_a_fill(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(engine, "model_path", return_value=Path(tmpdir) / "missing"):
                with self.assertRaisesRegex(engine.InpaintError, "--install"):
                    engine.inpaint(Image.new("RGB", (8, 8)), Image.new("L", (8, 8), 255))
