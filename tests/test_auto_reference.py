"""Automatic gameplay reference search uses trusted title and page boundaries."""
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import game_memory, gameplay_sources, scene_generation
from game_edit.catalog import Catalog, digest
from game_edit.style_catalog import STEAM


class AutoReferenceTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.app = Catalog(root, root / "runs")
        f = BytesIO()
        Image.new("RGB", (600, 360), "orange").save(f, format="PNG")
        self.image = f.getvalue()
        self.fetch = self.enterContext(patch.object(gameplay_sources, "_fetch"))
        self.brief = "Forza Horizon 5 snow mountain gameplay. SensitiveBrief"
        self.appid, self.game, shots = STEAM["fh5"]
        self.asset = next(s for s, tags in shots if "snow" in tags)
        self.url = (f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/"
                    f"{self.appid}/ss_{self.asset}.1920x1080.jpg?t=100")
        self.fetch.side_effect = [self.store(self.url), self.image]

    def store(self, url):
        info = dict(steam_appid=self.appid, name=self.game, screenshots=[{"path_full":url}])
        return json.dumps({str(self.appid): dict(success=True, data=info)}).encode()

    def preview(self, text=None, **options):
        return scene_generation.reference_preview(self.app, {"prompt":text or self.brief, **options})["selection"]

    def test_auto_previews_once_and_draws_from_validated_cache(self):
        found = self.preview()
        self.assertEqual(found["cache_status"], "online_filled")
        self.assertEqual(found["matched_tags"], ["mountain","snow"])
        self.assertNotIn("SensitiveBrief", str(self.fetch.call_args_list))
        self.assertEqual(self.preview()["cache_status"], "cache_hit")
        with (patch.object(scene_generation, "gemini_key",return_value="fake"),
              patch.object(scene_generation.gemini, "generate_from_reference_with_details",
                           return_value=(self.image, {})) as draw):
            result = scene_generation.generate(self.app, {"prompt":self.brief,"reference_policy":"auto"})
        self.assertIn("palette", draw.call_args.args[2])
        self.assertNotIn("use its gameplay camera", draw.call_args.args[2])
        self.assertEqual(digest(draw.call_args.args[0]), found["sha256"])
        self.assertEqual(result["generation"]["reference_selection"]["cache_status"], "cache_hit")
        self.assertEqual(self.fetch.call_count, 2)

    def test_style_only_review_keeps_user_brief_and_excludes_commercial_camera(self):
        from game_edit import case_review, review
        with (patch.object(scene_generation, "gemini_key",return_value="fixture"),
              patch.object(scene_generation.gemini, "generate_from_reference_with_details",
                           return_value=(self.image, {}))):
            case = scene_generation.generate(self.app, {"prompt":self.brief, "reference_policy":"auto"})
        response = {"checks":{"intent_match":"pass","scene_preserved":"pass"},
                    "reasons":["matched"],"annotations":[]}
        with (patch.object(case_review, "gemini_key",return_value="fixture"),
              patch.object(review, "interact",return_value=[{"type":"text","text":json.dumps(response)}]) as call):
            result = case_review.check_case(self.app, case, "review")
        prompt = call.call_args.kwargs["parts"][0]["text"]
        self.assertIn("不得用图一判断构图", prompt)
        record = result["semantic_review"]
        self.assertEqual(record["reference"], "style_only")
        self.assertEqual(record["atomic_review"]["plan"], case["generation"]["acceptance_plan"])

    def test_non_gameplay_and_text_only_do_not_fetch(self):
        for brief in ("Hollow Knight settings", "Hades II gameplay", "A fictional game like Terraria",
                      "Untitled game", "F1 25 menu", "星露谷物语 商城", "Forza Horizon 5 pause menu"):
            self.assertNotEqual(self.preview(brief)["status"], "selected")
        self.preview(reference_policy="none")
        with patch("game_edit.harness_policy.enabled",return_value=False):
            self.preview()
        self.fetch.assert_not_called()

    def test_bad_source_and_corrupt_cached_image_not_used(self):
        for wrong in (self.url.replace("akamai", "untrusted"),self.url.replace("1551360","413150"),
                      self.url.replace(self.asset,"1"*40)):
            self.fetch.side_effect = [self.store(wrong)]
            self.assertEqual(self.preview()["status"], "no_match")
        self.fetch.side_effect = [self.store(self.url),self.image]
        self.preview()
        path = next(self.app.runs.rglob("*.png"))
        path.write_bytes(b"invalid")
        self.fetch.side_effect = gameplay_sources.GameplaySourceError("offline")
        self.assertEqual(self.preview()["status"], "no_match")
        self.fetch.side_effect = [self.store(self.url),self.image]
        self.assertEqual(self.preview()["cache_status"], "online_filled")
        self.assertEqual(self.preview()["cache_status"], "cache_hit")

    def test_enabled_memory_matches_game_and_camera(self):
        sha = digest(self.image)
        folder = game_memory._root(self.app, "apex") / sha
        folder.mkdir(parents=True)
        (folder / "reference.png").write_bytes(self.image)
        record = dict(game="apex",sha256=sha,source_url="https://example.org",
                      size=[600,360],enabled=True,traits=dict(gameplay=True, camera="first_person",
                      widgets=[dict(widget="minimap")]))
        (folder / "observation.json").write_text(json.dumps(record))
        brief = "Apex Legends first-person gameplay with minimap"
        result = self.preview(brief)
        self.assertEqual(result["cache_status"],"memory_hit")
        self.assertEqual(result["matched_tags"],["minimap"])
        self.assertEqual(self.preview(brief,use_game_memory=False)["status"],"no_match")
        self.assertEqual(self.preview("Apex Legends third-person gameplay")["status"],"no_match")
        self.fetch.assert_not_called()
