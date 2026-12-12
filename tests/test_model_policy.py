import os
import unittest
from unittest.mock import patch

from game_edit.model_policy import DEFAULT_PROFILE, MODEL_PROFILES, agent_models


class ModelProfileTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("game_edit.settings_store.read", return_value={}))

    def test_all_six_roles_resolve_from_the_selected_profile(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(agent_models(), {"provider": "gemini", **MODEL_PROFILES[DEFAULT_PROFILE]})
            for profile, expected in MODEL_PROFILES.items():
                with self.subTest(profile=profile), patch.dict(os.environ, {"GEMINI_MODEL_PROFILE": profile}):
                    self.assertEqual(agent_models(), {"provider": "gemini", **expected})

    def test_stage_overrides_win_and_legacy_shared_overrides_still_apply(self):
        overrides = {"GEMINI_MODEL_PROFILE": "quality", "GEMINI_IMAGE_MODEL": "gemini-shared-image",
                     "GEMINI_GENERATION_MODEL": "gemini-scene", "GEMINI_EDIT_MODEL": "gemini-edit",
                     "GEMINI_REVIEW_MODEL": "gemini-review"}
        with patch.dict(os.environ, overrides, clear=True):
            self.assertEqual(agent_models(), {
                "provider": "gemini", "generation": "gemini-scene", "edit": "gemini-edit",
                "removal": "gemini-shared-image", "planner": MODEL_PROFILES["quality"]["planner"],
                "review": "gemini-review", "recheck": "gemini-review",
            })
            with patch.dict(os.environ, {"GEMINI_RECHECK_MODEL": "gemini-recheck"}):
                self.assertEqual(agent_models()["recheck"], "gemini-recheck")

    def test_unknown_profile_is_reported(self):
        with patch.dict(os.environ, {"GEMINI_MODEL_PROFILE": "unknown"}, clear=True):
            with self.assertRaisesRegex(ValueError, "GEMINI_MODEL_PROFILE"):
                agent_models()
