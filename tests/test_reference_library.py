import hashlib
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image

from game_edit.reference_library import available, manifest_path, select_reference


DATASETS = Path(__file__).resolve().parents[1] / "datasets"


class RetrievalTests(unittest.TestCase):
    def test_unsupported_view_or_game_uses_no_reference(self):
        for brief in ("CS2 screenshot", "PUBG Mobile 第三人称", "PUBG FPP room",
                      "绝地求生第一人称", "PUBG inventory screen", "PUBG 驾车"):
            for policy in ("auto", "random"):
                with self.subTest(brief=brief, policy=policy):
                    image, receipt = select_reference(DATASETS, brief, policy)
                    self.assertIsNone(image)
                    self.assertEqual(receipt["status"], "no_match")
                    self.assertTrue(receipt["reason_en"] and receipt["reason"])

    def test_text_only_and_missing_local_install(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pack = root / "packs" / "test"
            self.assertEqual(manifest_path(pack), manifest_path(root))
            self.assertFalse(available(pack))
            for policy, fragment in (("none", "Text-only"), ("auto", "not installed")):
                image, receipt = select_reference(pack, "PUBG indoors", policy)
                self.assertIsNone(image)
                self.assertIn(fragment, receipt["reason_en"])

    def test_registered_bytes_are_required_for_draw(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            index = manifest_path(root)
            frames = index.parent / "frames"
            frames.mkdir(parents=True)
            buffer = BytesIO()
            Image.new("RGB", (12, 8)).save(buffer, format="PNG")
            raw = buffer.getvalue()
            record = {
                "id": "field", "mode": "match", "tags": ["field"], "platform": "PC",
                "camera": "tpp_on_foot", "recording_id": "example", "title": "示例", "title_en": "Example",
                "sha256": hashlib.sha256(raw).hexdigest(), "size": [12, 8], "file": "frames/test.png",
                "hud": "match_visible", "hud_layout": {}, "build": "example", "source_url": "fixture",
            }
            catalog = {"library_version": "test", "game": "pubg", "excluded_recordings": [], "frames": [record],
                       "attribution": "test", "license": "test"}
            index.write_text(json.dumps(catalog), encoding="utf-8")
            asset = frames / "test.png"
            asset.write_bytes(raw)
            self.assertEqual(select_reference(root, "PUBG field", "auto")[0], raw)
            asset.write_bytes(b"modified image")
            with self.assertRaisesRegex(ValueError, "摘要"):
                select_reference(root, "PUBG field", "auto")
            record["sha256"] = hashlib.sha256(asset.read_bytes()).hexdigest()
            index.write_text(json.dumps(catalog), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "PNG"):
                select_reference(root, "PUBG field", "auto")
            record["file"] = "../../outside.png"
            index.write_text(json.dumps(catalog), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "位置"):
                select_reference(root, "PUBG field", "random", "x")


@unittest.skipUnless(available(DATASETS), "Internal research reference pack is not installed")
class PubgCorpusTests(unittest.TestCase):
    def test_source_bytes_and_holdout_isolation(self):
        manifest = manifest_path(DATASETS)
        catalog = json.loads(manifest.read_bytes())
        frames = catalog["frames"]
        self.assertEqual(len(frames), 7)
        self.assertEqual(len({row["sha256"] for row in frames}), 7)
        self.assertFalse(set(catalog["excluded_recordings"]) & {row["recording_id"] for row in frames})
        for row in frames:
            with self.subTest(frame=row["id"]):
                raw = (manifest.parent / row["file"]).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), row["input_sha256"])
                self.assertIn(row["dataset_revision"], row["source_url"])
                self.assertIn(row["recording_id"], row["source_url"])
                self.assertTrue(row["pts"] >= 0 and row["time_base"])
                with Image.open(BytesIO(raw)) as image:
                    self.assertEqual(hashlib.sha256(image.tobytes()).hexdigest(), row["rgb8_sha256"])

    def test_chinese_and_english_scene_mode_and_hud(self):
        for brief, frame, hud in (
                ("PUBG green-walled room with a rug", "room", True),
                ("绝地求生，门内向外观察拖车", "doorstep", True),
                ("吃鸡，树林斜坡，关闭 HUD", "woods", False),
                ("PUBG inside a cabin, ground loot, no HUD", "timber", False),
                ("PUBG grassy field and guard shack", "field", True),
                ("PUBG living room with a sofa and windows", "parlor", True),
                ("绝地求生 PC 训练场仓库", "yard", True)):
            with self.subTest(brief=brief):
                raw, selection = select_reference(DATASETS / "packs" / "any", brief, "auto")
                self.assertEqual(selection["selected_id"], frame)
                self.assertEqual(selection["hud_guidance"], hud)
                self.assertEqual(selection["ranking"][0]["id"], frame)
                self.assertEqual(selection["sha256"], hashlib.sha256(raw).hexdigest())
                self.assertTrue(selection["reason"] and selection["reason_en"])
                self.assertEqual(selection["license"], "CC BY-NC 4.0")

    def test_random_is_uniform_unconditioned_pool_and_intent_is_deterministic(self):
        _, indoor = select_reference(DATASETS, "PUBG indoor sofa", "random", "same seed")
        _, yard = select_reference(DATASETS, "PUBG training warehouse", "random", "same seed")
        self.assertEqual(indoor["selected_id"], yard["selected_id"])
        self.assertEqual(set(yard["pool"]), {"room", "doorstep", "field", "parlor", "yard", "woods", "timber"})
        _, generic = select_reference(DATASETS, "PUBG PC", "auto")
        self.assertEqual(generic["selection_basis"], "camera_default")
        self.assertEqual(generic["selected_id"], "field")
        _, negative = select_reference(DATASETS, "PUBG forest, not first person", "auto")
        self.assertEqual(negative["selected_id"], "woods")


if __name__ == "__main__":
    unittest.main()
