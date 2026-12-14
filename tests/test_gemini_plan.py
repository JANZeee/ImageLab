import base64
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit.catalog import Catalog, default_dataset
from game_edit.intent import edit_intent, verify_case
from game_edit import model_policy
from game_edit.gemini import GeminiError
from game_edit.gemini_plan import infer_bar_plan


class GeminiPlannerTests(unittest.TestCase):
    def setUp(self):
        if not (default_dataset() / "packs/stunt-rally/pairs.json").is_file():
            self.skipTest("Requires the optional Stunt Rally fixture pack")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.catalog = Catalog(default_dataset(), Path(folder.name))
        self.image = (
            self.catalog.select_pack("stunt-rally")
            .get("sr3-for1-slippery")
            .asset("before")
            .read_bytes()
        )
        self.instruction = "把能量条从18%改到53%"
        self.payload = {
            "frame": "upload",
            "instruction": self.instruction,
            "source_image": "data:image/png;base64,"
            + base64.b64encode(self.image).decode(),
        }
        self.response = [{"type": "text", "text": json.dumps({"operation": "set_energy", "requested_percent": 53})}]
        self.enterContext(patch.dict("os.environ", {
            "RAZERIMAGELAB_SETTINGS_DIR": str(Path(folder.name) / "settings"), "GEMINI_API_KEY": "planner-fixture",
        }))

    def test_upload_renders_checked_plan_and_persists_inference_record(self):
        with patch("game_edit.gemini.interact", return_value=self.response) as chat:
            case = edit_intent(self.catalog, self.payload, planner=infer_bar_plan)
        chat.assert_called_once()
        message, photo = chat.call_args.kwargs["parts"]
        self.assertIn(self.instruction, message["text"])
        self.assertEqual(chat.call_args.kwargs["api_key"], "planner-fixture")
        self.assertEqual(chat.call_args.kwargs["model"], model_policy.vision_model("planner"))
        self.assertEqual(chat.call_args.kwargs["response_format"]["mime_type"], "application/json")
        with Image.open(BytesIO(base64.b64decode(photo["data"]))) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertLessEqual(image.width, 768)
        persisted = self.catalog.get(case["id"]).data
        model = persisted["model_inference"]
        self.assertEqual(
            (model["model"], model["target_kind"], model["requested_percent"]),
            (model_policy.vision_model("planner"), "energy", 53),
        )
        self.assertEqual(model["provider"], "gemini")
        self.assertEqual(verify_case(self.catalog, case["id"])["requested_percent"], 53)
        self.assertNotIn("images", model)

    def test_inconsistent_or_invalid_inference_saves_no_result(self):
        for content, error in [
            ('{"operation":"set_health","requested_percent":53}', ValueError),
            ('{"operation":"set_energy","requested_percent":18}', ValueError),
            ('{"operation":"set_energy","requested_percent":true}', GeminiError),
            ('{"operation":"set_energy","requested_percent":900}', GeminiError),
            (
                '{"operation":"set_energy","requested_percent":53,"target_id":"other"}',
                GeminiError,
            ),
            ("not JSON", GeminiError),
        ]:
            response = [{"type": "text", "text": content}]
            with (
                self.subTest(content=content),
                patch("game_edit.gemini.interact", return_value=response),
                self.assertRaises(error),
            ):
                edit_intent(self.catalog, self.payload, planner=infer_bar_plan)
        self.assertEqual(list(self.catalog.imports.glob("*/case.json")), [])

    def test_normal_offline_mode_does_not_consume_client_inference(self):
        client = {**self.payload, "model_inference": {"model": "unknown"}}
        with patch("game_edit.gemini.interact") as chat:
            result = edit_intent(self.catalog, client)
        chat.assert_not_called()
        self.assertNotIn("model_inference", result)

    def test_explicit_legacy_model_or_provider_rejected_before_inference(self):
        with patch("game_edit.gemini.interact") as chat:
            for legacy in ({"provider": "ollama"}, {"model": "qwen3-vl:2b-instruct"}):
                with self.subTest(legacy=legacy), self.assertRaisesRegex(ValueError, "请选择已配置的规划模型"):
                    edit_intent(self.catalog, {**self.payload, **legacy}, planner=infer_bar_plan)
        chat.assert_not_called()
        self.assertEqual(list(self.catalog.imports.glob("*/case.json")), [])
