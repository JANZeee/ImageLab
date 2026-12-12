import tempfile
import tomllib
import unittest
from pathlib import Path

from game_edit.catalog import Catalog
from scripts.build_windows import ROOT, demo_dataset


class ReleasePackagingTests(unittest.TestCase):
    def test_fresh_portable_dataset_keeps_curated_packs_and_single_image_scenes(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary) / "datasets"
            demo_dataset(data)
            catalog = Catalog(data, Path(temporary) / "runs")
            source_packs = ROOT / "datasets/packs"
            optional = {name for name in ("public-scenes-01", "generated-scenes-01")
                        if (source_packs / name).is_dir()}
            self.assertEqual({pack["id"] for pack in catalog.available_packs()}, {"base", *optional})
            self.assertIn("game-apex-01", catalog.entries())
            if "public-scenes-01" in optional:
                self.assertIn("room-players", catalog.select_pack("public-scenes-01").entries())
            if "generated-scenes-01" not in optional:
                return
            scenes = catalog.select_pack("generated-scenes-01").entries()
            self.assertTrue(scenes)
            for pair in scenes.values():
                with self.subTest(case=pair.data["id"]):
                    self.assertEqual(pair.data["source_kind"], "generated_scene")
                    self.assertEqual(pair.asset("before"), pair.asset("after"))
                    self.assertEqual(pair.asset("after").suffix.lower(), ".png")

    def test_wheel_package_data_includes_generator_resources_and_all_example_files(self):
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        packages = config["tool"]["setuptools"]["package-data"]
        examples = ROOT / "datasets/packs/generated-scenes-01"
        expected = (
            ("game_edit", ROOT / "game_edit", [ROOT / "game_edit/static" / name for name in
                                               ("scene-presets.json", "scene-runtime.json")]),
            ("game_edit_data", ROOT / "datasets", [
                ROOT / "datasets/pairs.json",
                ROOT / "datasets/scenes/apex.png",
                *(path for path in examples.rglob("*") if path.is_file()),
            ]),
        )
        for package, directory, required in expected:
            included = {file for pattern in packages[package] for file in directory.glob(pattern) if file.is_file()}
            self.assertTrue(required)
            for file in required:
                with self.subTest(file=file):
                    self.assertIn(file, included)
