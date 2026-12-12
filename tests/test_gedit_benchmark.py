import csv
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from scripts.gedit_benchmark import MANIFEST, pack_results, summarize_scores


class GEditBridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.images = self.root / "images"
        self.images.mkdir()
        self.keys = json.loads(MANIFEST.read_text(encoding="utf-8"))["keys"]

    def test_official_layout_and_immutable_idempotent_partial_submission(self):
        key = self.keys[0]
        real = self.images / f"{key}.webp"
        Image.new("RGB", (20, 10), "red").save(real)
        result = self.root / "output"
        report = pack_results(self.images, result, "model.v1")
        self.assertEqual((report["packed"], report["total"], len(report["missing_keys"])), (1, 60, 59))
        output = result / "model.v1" / "fullset" / "subject-add" / "en" / real.name
        self.assertEqual(output.read_bytes(), real.read_bytes())
        self.assertEqual(pack_results(self.images, result, "model.v1"), report)
        original = output.read_bytes()
        Image.new("RGB", (20, 10), "blue").save(real)
        with self.assertRaises(ValueError):
            pack_results(self.images, result, "model.v1")
        self.assertEqual(output.read_bytes(), original)
        with self.assertRaises(ValueError):
            pack_results(self.images, result, "../other")

    def test_duplicate_and_unreadable_images_do_not_publish_method(self):
        key = self.keys[0]
        for extension in ("jpg", "png"):
            (self.images / f"{key}.{extension}").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, key):
            pack_results(self.images, self.root / "result", "v1")
        (self.images / f"{key}.jpg").unlink()
        with self.assertRaises(OSError):
            pack_results(self.images, self.root / "result", "v1")
        self.assertFalse((self.root / "result" / "v1").exists())

    def test_overall_uses_geometric_mean_per_record_and_counts_coverage(self):
        path = self.root / "qwen25vl" / "v1_subject-add_en_vie_score.csv"
        path.parent.mkdir()
        fields = ["key", "instruction_language", "sementics_score", "quality_score"]
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(fields)
            writer.writerows([
                (self.keys[0], "en", 9, 1), (self.keys[1], "en", 1, 9),
                (self.keys[0], "cn", 8, 8), (self.keys[2], "en", 3, 4), (self.keys[2], "en", 5, 4),
                (self.keys[3], "en", 11, 2), (self.keys[4], "en", 4, "nan"), ("extraneous", "en", 5, 5),
            ])
        report = summarize_scores(path, "qwen25vl")
        self.assertEqual(report["scores"], {"SC": 5.0, "PQ": 5.0, "O": 3.0})
        self.assertEqual((report["scored"], len(report["missing_keys"])), (2, 58))
        self.assertEqual(report["ignored_languages"], {"cn": 1})
        self.assertEqual(len(report["bad_rows"]), 5)
        with self.assertRaises(ValueError):
            summarize_scores(path, "gpt4o")

    def test_empty_slice_and_mixed_judges(self):
        path = self.root / "scores.csv"
        header = "key,instruction_language,sementics_score,quality_score,judge\n"
        path.write_text(header, encoding="utf-8")
        self.assertEqual(summarize_scores(path, "qwen25vl")["scores"], {"SC": None, "PQ": None, "O": None})
        path.write_text(header + f"{self.keys[0]},en,9,9,gpt4o\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            summarize_scores(path, "qwen25vl")
