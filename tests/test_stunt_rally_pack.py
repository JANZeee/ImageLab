import hashlib
import json
import runpy
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "datasets" / "packs" / "stunt-rally"


class StuntRallyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (PACK / "pairs.json").is_file():
            raise unittest.SkipTest("Requires the optional Stunt Rally fixture pack")
        cls.cases = json.loads((PACK / "pairs.json").read_bytes())["cases"]
        cls.index = json.loads((PACK / "upstream/sources.json").read_bytes())

    def test_upstream_identity_and_scene_separation(self):
        sources = self.index["sources"]
        self.assertEqual(len(sources), 24)
        self.assertEqual(len(self.cases), 24)
        for field in ("track", "family", "terrain_blob", "sha256"):
            self.assertEqual(len({s[field] for s in sources}), 24)
        self.assertEqual(len({c["scene_group"] for c in self.cases}), 24)
        for split in ("dev", "test"):
            rows = [s for s in sources if s["split"] == split]
            other = [s for s in sources if s["split"] != split]
            roots = {k for s in rows for k in (s["track"], s["base_track"]) if k}
            other_roots = {k for s in other for k in (s["track"], s["base_track"]) if k}
            self.assertTrue(roots.isdisjoint(other_roots))
            self.assertEqual(sorted(Counter(s["task"] for s in rows).values()), [2] * 6)
        old = json.loads((ROOT / "datasets/pairs.json").read_bytes())["cases"]
        previous = {
            s.get(key) for s in old for key in ("before_sha256", "after_sha256")
        }
        for s, case in zip(sources, self.cases, strict=True):
            self.assertEqual((s["track"], s["split"]), (case["track"], case["split"]))
            self.assertTrue(
                {case["before_sha256"], case["after_sha256"]}.isdisjoint(previous)
            )
            data = (PACK / "upstream" / (s["track"] + ".jpg")).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), s["sha256"])
            self.assertEqual(
                hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest(),
                s["git_blob"],
            )
            self.assertIn(self.index["commit"], case["source_url"])
            self.assertEqual(case["license"], "GPL-3.0-or-later")

    def test_geometry_and_negative_controls_on_published_pixels(self):
        for c in self.cases:
            with self.subTest(case=c["id"]):
                with (
                    Image.open(PACK / c["before"]) as original,
                    Image.open(PACK / c["after"]) as edited,
                ):
                    diff = ImageChops.difference(
                        original.convert("RGB"), edited.convert("RGB")
                    )
                    changed = ImageChops.lighter(
                        ImageChops.lighter(*diff.split()[:2]), diff.getchannel("B")
                    )
                with Image.open(PACK / c["mask"]) as mask:
                    self.assertEqual(mask.size, (512, 512))
                    self.assertIsNone(
                        ImageChops.multiply(changed, ImageChops.invert(mask)).getbbox()
                    )
                self.assertIsNotNone(changed.getbbox())
                self.assertEqual(c["target_ids"], [o["id"] for o in c["objects"]])
                if c["task_scope"] == "compression_control":
                    self.assertEqual(c["objects"], [])
                    continue
                for obj in c["objects"]:
                    x0, y0, x1, y1 = obj["bbox_xyxy"]
                    actual = changed.crop((x0, y0, x1, y1)).getbbox()
                    self.assertIsNotNone(actual)
                    if c["task_scope"] == "energy_update":
                        self.assertLess(actual[2] - actual[0], x1 - x0)
                    else:
                        self.assertEqual(actual, (0, 0, x1 - x0, y1 - y0))

    def test_offline_rebuild_byte_for_byte(self):
        build = runpy.run_path(str(PACK / "rebuild.py"))["build"]
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("socket.socket.connect", side_effect=AssertionError),
        ):
            dest = Path(tmp)
            build(dest)
            self.assertEqual(
                (dest / "pairs.json").read_bytes(), (PACK / "pairs.json").read_bytes()
            )
            for c in self.cases:
                for role in ("before", "after", "mask"):
                    self.assertEqual(
                        hashlib.sha256((dest / c[role]).read_bytes()).hexdigest(),
                        c[role + "_sha256"],
                    )
            for name in (
                "upstream/README.original.md",
                "NOTICE.txt",
                "LICENSE.txt",
                "rebuild.py",
            ):
                self.assertEqual((dest / name).read_bytes(), (PACK / name).read_bytes())
