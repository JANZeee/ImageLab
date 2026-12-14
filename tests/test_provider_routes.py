"""Exercise the public settings and inference APIs without a paid call."""
import json
from io import BytesIO
from PIL import Image
import os
import tempfile
import unittest
from unittest.mock import patch

from game_edit import agent_settings as settings, gemini, model_policy as policy
from game_edit import openai_images, provider_api, settings_store


def response(color="red"):
    return {"choices": [{"message": {"content": json.dumps({"color": color})}, "finish_reason": "stop"}]}


class ProviderRoutingTests(unittest.TestCase):
    def setUp(self):
        buffer = BytesIO()
        Image.new("RGB", (32, 32), "blue").save(buffer, "PNG")
        self.png = buffer.getvalue()
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        env = patch.dict(os.environ, {
            "RAZERIMAGELAB_SETTINGS_DIR": root.name, "GEMINI_API_KEY": "google-fixture",
            "OPENAI_API_KEY": "openai-fixture", "DEEPSEEK_API_KEY": "deepseek-fixture",
            "IMAGELAB_BASE_URL": "http://localhost:9198/v1/", "IMAGELAB_API_KEY": "local-fixture",
        })
        env.start()
        self.addCleanup(env.stop)
        mock = patch.object(provider_api, "_json", side_effect=self.fake_api)
        self.http = mock.start()
        self.addCleanup(mock.stop)

    @staticmethod
    def fake_api(url, key, body=None, timeout=None):
        if url.endswith("/models"):
            names = ["gpt-4.1-mini", "gpt-5-mini", "gpt-image-2", "tts-1", "deepseek-v4-pro", "deepseek-flash"]
            return {"data": [{"id": name} for name in names]}
        return response()

    def enroll(self, provider, **opts):
        state = settings.get_settings()
        return settings.smoke_settings({"revision": state["revision"], "provider": provider, **opts})

    def test_mixed_roles_keep_auth_separate_including_nested_calls(self):
        self.enroll("openai")
        result = self.enroll("deepseek")
        self.assertNotIn("fixture", json.dumps(result))
        self.assertEqual(result["models"]["image"], ["openai:gpt-image-2"])
        self.assertEqual(result["connections"]["deepseek"]["models"]["vision"], ["deepseek:deepseek-flash"])
        roles = {**result["roles"], "review": "deepseek:deepseek-flash"}
        settings.save_models({"revision": result["revision"], "roles": roles})
        with settings.runtime_snapshot():
            self.assertEqual(policy.agent_models()["provider"], "mixed")
            self.assertEqual(policy.gemini_key(), "deepseek-fixture")
            gemini.interact(api_key="wrong-fixture", model=policy.vision_model("review"),
                            parts=[gemini.image_part(b"a", "image/png")], response_format={"schema": {}})
            url, token, body, _ = self.http.call_args.args
            self.assertEqual((url, token), ("https://api.deepseek.com/chat/completions", "deepseek-fixture"))
            self.assertEqual(body["model"], "deepseek-flash")
            self.assertEqual(body["messages"][0]["content"][0]["image_url"]["url"], "data:image/png;base64,YQ==")
            with patch.object(openai_images, "_send", return_value=self.png) as send:
                kwargs = {"api_key": "wrong-fixture", "model": policy.image_model("generation")}
                self.assertEqual(gemini.generate_image("track", aspect_ratio="16:9", **kwargs), self.png)
                req = send.call_args.args[0]
                self.assertEqual(req.full_url, "https://api.openai.com/v1/images/generations")
                self.assertEqual(req.get_header("Authorization"), "Bearer openai-fixture")
                self.assertEqual(json.loads(req.data)["size"], "1536x864")
                gemini.edit_image(b"source", "image/png", "change", **kwargs)
                req = send.call_args.args[0]
                self.assertEqual(req.full_url, "https://api.openai.com/v1/images/edits")
                self.assertIn(b"source", req.data)
                gemini.edit_with_mask_reference(b"scene", b"mask", "remove", **kwargs)
                self.assertEqual(send.call_args.args[0].data.count(b'name="image[]"'), 2)
                with self.assertRaises(gemini.GeminiError):
                    gemini.generate_image("track", api_key="ignored", model=roles["review"])
                self.assertEqual(send.call_count, 3)

    def test_invalid_key_or_wrong_model_kind_does_not_change_existing_routes(self):
        before = self.enroll("openai")
        with patch.object(provider_api, "analyze", return_value=[{"type": "text", "text": "{}"}]):
            with self.assertRaises(gemini.GeminiError):
                self.enroll("openai", api_key="bad-fixture")
        with self.assertRaises(ValueError):
            settings.save_models({"revision": before["revision"],
                                  "roles": {**before["roles"], "generation": "openai:gpt-4.1-mini"}})
        self.assertEqual(settings.get_settings(), before)
        os.environ["OPENAI_API_KEY"] = "rotated"
        with self.assertRaises(gemini.GeminiError):
            gemini.generate_image("track", api_key="ignored", model=before["roles"]["generation"])

    def test_custom_endpoint_is_bound_to_key_and_model(self):
        base = "http://localhost:9198/v1"
        self.assertEqual(settings.get_settings()["connections"]["compatible"]["base_url"], base)
        self.enroll("compatible", base_url=base, vision_model="org/vision:small", image_model="my-image")
        self.assertEqual(policy.image_model(), "compatible:my-image")
        self.assertEqual(self.http.call_args.args[2]["model"], "org/vision:small")
        with patch.object(openai_images, "_send", return_value=self.png) as send:
            gemini.generate_image("track", api_key="ignored", model=policy.image_model())
            self.assertEqual(send.call_args.args[0].full_url, base + "/images/generations")
        for invalid in ["http://external.test", "https://example.test/v1", "https://x:y@example.test",
                        "https://example.test/?token=secret", "http://localhost.evil.test"]:
            with self.assertRaises(ValueError):
                self.enroll("compatible", base_url=invalid, vision_model="other")
        self.assertEqual(self.http.call_count, 1)

    def test_vision_only_connection_cannot_draw(self):
        connected = self.enroll("deepseek")
        self.assertFalse(connected["models"]["image"])
        self.assertFalse(policy.image_key("generation", lambda: "should-not-use"))
        self.enroll("compatible", base_url="http://localhost:9198/v1", vision_model="vision")
        result = settings.get_settings()
        roles = {k: result["roles"][k] for k in policy.VISION_ROLES}
        roles["planner"] = "compatible:vision"
        settings.save_models({"revision": result["revision"], "roles": roles})
        self.assertEqual(policy.vision_model("planner"), "compatible:vision")
        self.assertEqual(policy.vision_model("review"), "deepseek:deepseek-flash")

    def test_upgrade_google_and_keep_old_job_snapshot(self):
        with patch.object(settings, "_catalog", return_value={"vision": ["gemini-2.5-flash"],
                                                              "image": ["gemini-2.5-flash-image"]}), \
                patch.object(settings, "_probe"):
            first = self.enroll("gemini")
        self.assertEqual(settings_store.read()["version"], 1)
        with settings.runtime_snapshot():
            second = self.enroll("openai")
            self.assertEqual(first["roles"], second["roles"])
            settings.save_models({"revision": second["revision"], "roles": {
                **first["roles"], "edit": "openai:gpt-image-2"}})
            self.assertEqual(policy.image_model(), first["roles"]["edit"])
        self.assertEqual(settings_store.read()["version"], 2)
        self.assertEqual(policy.image_model(), "openai:gpt-image-2")
        self.assertEqual(policy.model_key(policy.vision_model()), "google-fixture")
        self.assertNotIn("fixture", json.dumps(settings_store.read()))
