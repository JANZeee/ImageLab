"""CPU OCR contract, geometry and merge checks. No private weights or network."""
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from game_edit import local_ppocr as ocr


def _candidate(text, box, view=0, score=.95):
    return {"text":text, "bbox_xyxy":box, "_views":{view}, "score":score}


class LocalPPOCRTests(unittest.TestCase):
    def test_ctc_collapses_repeats_but_not_blanks_and_discards_padding(self):
        outputs = np.eye(4, dtype=np.float32)[[1, 1, 0, 1, 3, 2, 2, 3]]
        self.assertEqual(ocr._decode(outputs, ("", "0", "X", " "), 80, 128), ("00", 1.0))
        self.assertEqual(ocr._decode(outputs[2:3], ("", "0", "X", " "), 1, 128), ("", 0.0))

    def test_same_literal_twice_preserved_and_conflicting_merged_value_suppressed(self):
        rows = [_candidate("0 0", [930, 35, 990, 58], score=.999),
                _candidate("0", [931, 37, 948, 57], 1),
                _candidate("0", [967, 37, 988, 57], 1),
                _candidate("0", [934, 35, 947, 58], 2, .81)]
        resolved = list(ocr._merge(rows))
        self.assertEqual([r["text"] for r in resolved], ["0", "0"])
        self.assertEqual([r["bbox_xyxy"] for r in resolved], [rows[1]["bbox_xyxy"], rows[2]["bbox_xyxy"]])
        self.assertEqual(list(ocr._zoom_views(rows, 1920, 1080)), [(740, 0, 1180, 144)])
        self.assertTrue(all("_views" not in r for r in resolved))

    def test_single_seam_split_does_not_remove_a_counter(self):
        rows = [_candidate("21", [0, 0, 60, 20], score=.99),
                _candidate("2", [0, 0, 18, 20], 1),
                _candidate("1", [40, 0, 60, 20], 2)]
        self.assertEqual([r["text"] for r in ocr._merge(rows)], ["21"])
        rows.extend([_candidate("2", [1, 0, 19, 20], 3), _candidate("1", [41, 0, 60, 20], 4)])
        self.assertEqual([r["text"] for r in ocr._merge(rows)], ["2", "1"])

    def test_full_view_and_overlap_tiles_are_bounded(self):
        frame = (1671, 907)
        self.assertEqual(list(ocr._views(*frame, False)), [(0,0,*frame)])
        full, tl, tr, bl, br = ocr._views(*frame, True)
        self.assertEqual(full, (0,0,*frame))
        self.assertGreater(tl[2],tr[0])
        self.assertGreater(tr[3],br[1])
        self.assertEqual(bl[3],907)
        self.assertEqual(br[2:],frame)
        self.assertEqual(len(list(ocr._views(27, 27, True))), 1)

    @staticmethod
    def _paired_icons():
        frame = np.zeros((900, 1600, 3), dtype=np.uint8)
        boxes = []
        for x in (766, 810):
            boxes += [(x,30,x+24,57), (x,62,x+24,82)]
            frame[66:71,x+5:x+9] = 255
            frame[71:78,x+3:x+11] = 255
            frame[66:78,x+15:x+20] = 190
        return frame, boxes

    @unittest.skipUnless(find_spec("cv2"), "local OCR extra is optional")
    def test_cs2_counters_require_opt_in_and_replace_both_icon_boxes(self):
        frame, boxes = self._paired_icons()
        image = Image.fromarray(frame)

        def infer(_, candidates, *args):
            for l,t,r,b in candidates:
                text = "9" if t == 30 else (":5" if r-l == 24 else "5")
                yield {"text":text, "bbox_xyxy":[l,t,r,b], "score":.99}

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"onnx").mkdir()
            for name in ocr._FILES:
                (root/name).touch()
            with patch.object(ocr, "_sessions", return_value=(None, None, None)), \
                 patch.object(ocr, "_detect", return_value=boxes), patch.object(ocr, "_recognize", infer):
                base = ocr.read(image, root, tiled=False)
                paired = ocr.read(image, root, tiled=False, cs2_counters=True)
        self.assertEqual([r["text"] for r in base], ["9","9",":5",":5"])
        self.assertEqual([r["text"] for r in paired], ["9","9","5","5"])
        self.assertEqual([r["line"] for r in paired], [0,1,2,3])
        self.assertEqual([r["bbox_xyxy"] for r in paired[2:]], [[777,62,791,82], [821,62,835,82]])

    @unittest.skipUnless(find_spec("cv2"), "local OCR extra is optional")
    def test_cs2_counters_preserve_original_on_ambiguous_pair(self):
        import cv2
        frame, boxes = self._paired_icons()
        rows = [_candidate(":5", list(boxes[1]))]
        one = _candidate("5", [777,62,791,82])
        for candidates, reads in [(boxes[:-1], []), (boxes[1:], []), (boxes, [one]),
                                   (boxes,[one,_candidate("I", [821,62,835,82])])]:
            with patch.object(ocr, "_detect", return_value=candidates), \
                 patch.object(ocr, "_recognize", return_value=reads):
                self.assertIs(ocr._cs2_counts(frame, rows, None, None, None, cv2), rows)
        frame[66:78,810:834] = 255  # No visible gap between icon and glyph.
        with patch.object(ocr, "_detect", return_value=boxes), patch.object(ocr, "_recognize") as read:
            self.assertIs(ocr._cs2_counts(frame, rows, None, None, None, cv2), rows)
            read.assert_not_called()

    def test_missing_model_is_not_treated_as_empty_transcription(self):
        with tempfile.TemporaryDirectory() as root, patch.object(ocr, "_sessions") as loader:
            with self.assertRaises(RuntimeError) as error:
                ocr.read(Image.new("RGB", (32, 32)), Path(root))
            self.assertNotIn(root, str(error.exception))
            loader.assert_not_called()

    @unittest.skipUnless(find_spec("cv2"), "local OCR extra is optional")
    def test_original_frame_coordinates_bgr_normalization_and_session_reuse(self):
        frame = Image.new("RGB", (192, 128), (255, 0, 0))
        det, rec = Mock(), Mock()
        det.get_inputs.return_value = rec.get_inputs.return_value = [SimpleNamespace(name="x")]
        rec.get_outputs.return_value = [SimpleNamespace(shape=[1,16,3])]

        def detect(_, data):
            pixels = data["x"]
            self.assertEqual(tuple(n % 32 for n in pixels.shape[-2:]), (0,0))
            self.assertLess(pixels[0,0,0,0], 0)
            self.assertGreater(pixels[0,2,0,0], 0)
            h, w = pixels.shape[-2:]
            heat = np.zeros((1,1,h,w), np.float32)
            heat[0,0,h//2-12:h//2+12,w//2-10:w//2+10] = .99
            return [heat]

        def recognize(_, data):
            pixels = data["x"]
            self.assertEqual(tuple(pixels.shape), (1,3,48,128))
            self.assertTrue(np.all(pixels[0, :, :, -1] == 0))
            self.assertEqual(pixels[0, 0, 0, 0], -1)
            self.assertEqual(pixels[0, 2, 0, 0], 1)
            return [np.eye(3, dtype=np.float32)[[[0, 1, 1, 0, 0, 0, 0, 0]]]]

        det.run.side_effect = detect
        rec.run.side_effect = recognize
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"onnx").mkdir()
            for name in ocr._FILES:
                (root/name).write_bytes(b"7\n")
            self.addCleanup(ocr._sessions.cache_clear)
            with patch("onnxruntime.InferenceSession", side_effect=[det, rec]) as load:
                for _ in range(2):
                    row, = ocr.read(frame, root, tiled=False)
                    self.assertEqual((row["text"], row["score"], row["line"]), ("7",1.,0))
                    l,t,r,b = row["bbox_xyxy"]
                    self.assertTrue(0 <= l < 96 < r <= 192 and 0 <= t < 64 < b <= 128)
                self.assertEqual(load.call_count, 2)
                self.assertEqual(load.call_args.kwargs["providers"], ["CPUExecutionProvider"])

    @unittest.skipUnless(find_spec("cv2"), "local OCR extra is optional")
    def test_detection_translates_tile_and_rejects_its_cut_edge(self):
        import cv2
        heat = np.zeros((1,1,256,512), np.float32)
        heat[0,0,100:130,180:260] = .99
        heat[0,0,8:38,:70] = .99
        detector = Mock()
        detector.get_inputs.return_value = [SimpleNamespace(name="x")]
        detector.run.return_value = [heat]
        box, = ocr._detect(np.zeros((720,1280,3), np.uint8), (512,256,1024,512), detector, cv2)
        l,t,r,b = box
        self.assertTrue(512 < l < 732 < r < 1024 and 256 < t < 371 < b < 512)


if __name__ == "__main__":
    unittest.main()
