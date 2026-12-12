import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import gameplay_fidelity, scene_generation
from game_edit.catalog import Catalog, digest
from scripts.run_multigen_fidelity import run_arm, sources


def png(color):
    out = BytesIO()
    Image.new("RGB", (96, 54), color).save(out, format="PNG")
    return out.getvalue()


class MultigenFidelityTests(unittest.TestCase):
    def test_both_arms_send_identical_text_and_use_disjoint_frozen_review_pixels(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        cat = Catalog(root, root / "runs")
        source_dir = root / "sources" / "asphalt"
        source_dir.mkdir(parents=True)
        rows = []
        for role, color in zip(("input", "audit", "holdout"), ("blue", "green", "red")):
            raw = png(color)
            (source_dir / (role + ".png")).write_bytes(raw)
            rows.append({"role": role, "game": "asphalt", "file": role + ".png", "sha256": digest(raw),
                         "source_url": "https://example.test/" + role})
        (source_dir / "metadata.json").write_text(json.dumps({"game": "asphalt", "sources": rows}))
        evidence = sources(root, "asphalt")
        game = {"slug": "asphalt", "title": "Race", "prompt": "An original sustained chase-camera racing frame."}
        conditions = {"models": {"generation": "draw-model"}, "aspect_ratio": "16:9"}
        for module in (scene_generation, gameplay_fidelity):
            self.enterContext(patch.object(module, "gemini_key", return_value="test-only"))
            self.enterContext(patch.object(module, "image_model", return_value="draw-model"))
        self.enterContext(patch.object(gameplay_fidelity, "vision_model", return_value="vision-model"))
        draw = self.enterContext(patch.object(scene_generation.gemini, "_generate_image",
                                               return_value=(png("yellow"), {"response_model_version": "test"})))
        ask = self.enterContext(patch.object(gameplay_fidelity, "_ask", return_value={
            "witnesses": [{"id": "ref-1", "view_relation": "matching_vehicle_chase",
                           "comparable_aspects": ["scale"], "reason": "Vehicle visible."}],
            "status": "pass", "score": 81, "summary": "Plausible.", "issues": [], "brief_issues": [],
            "scope": "none", "roi": []}))
        search = self.enterContext(patch.object(gameplay_fidelity.gameplay_sources, "search_gameplay"))
        for arm in ("no_reference", "reference"):
            result = run_arm(root, cat, game, arm, "all", evidence, conditions)
            self.assertEqual(result["audit_status"], "passed")
            self.assertEqual(result["before_sha256"], result["after_sha256"])
            self.assertEqual(result["usage"], {"search": 0, "draw": 0, "review": 1, "recheck": 0})
            report = json.loads((root / "outputs/asphalt" / arm / "report.json").read_bytes())
            self.assertIsNone(report["user_reference_sha256"])
            self.assertEqual([r["sha256"] for r in report["sources"]], [evidence["audit"][0]["sha256"]])
            self.assertEqual(report["intent"], game["prompt"])
            self.assertEqual(run_arm(root, cat, game, arm, "all", evidence, conditions,
                                     preflight=lambda: self.fail("cached arm should replay offline")), result)
        search.assert_not_called()
        calls = draw.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].kwargs, calls[1].kwargs)
        self.assertEqual(calls[0].kwargs["image_config"], {"aspectRatio": "16:9"})
        self.assertEqual(calls[0].args[0], [{"text": game["prompt"]}])
        self.assertEqual(calls[1].args[0][1:], calls[0].args[0])
        self.assertIn("inlineData", calls[1].args[0][0])
        self.assertEqual(ask.call_count, 2)
        # The synthetic generator returned identical pixels, so the full VLM requests must now match.
        self.assertEqual(ask.call_args_list[0], ask.call_args_list[1])
