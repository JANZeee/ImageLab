import base64
import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image

from game_edit.gemini import DEFAULT_MODEL, GeminiError, edit_image, generate_image, generate_from_reference


def png(color):
    stream = io.BytesIO()
    Image.new("RGB", (3, 2), color).save(stream, format="PNG")
    return stream.getvalue()


def response(*parts, finish_reason="STOP"):
    return io.BytesIO(json.dumps({"candidates": [
        {"finishReason": finish_reason, "content": {"parts": parts}},
    ]}).encode())


def image_content(data):
    return {
        "inlineData": {"mimeType": "image/png", "data": base64.b64encode(data).decode("ascii")},
    }


class GeminiEditTests(unittest.TestCase):
    def setUp(self):
        settings = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": settings}))
        self.original = png("white")
        self.edited = png("red")
        self.intent = "把画面右侧赛车的车身改为红色"
        self.api_key = "fixture-key-for-offline-testing"
        transport_patch = patch("game_edit.gemini.urlopen")
        self.transport = transport_patch.start()
        self.addCleanup(transport_patch.stop)

    def edit(self):
        return edit_image(
            self.original, "image/png", self.intent,
            api_key=self.api_key, model=DEFAULT_MODEL,
        )

    def test_sends_original_and_intent_and_returns_edited_image(self):
        self.transport.return_value = response(image_content(self.edited))
        self.assertEqual(self.edit(), self.edited)
        self.transport.assert_called_once()
        request = self.transport.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(
            request.full_url, f"https://generativelanguage.googleapis.com/v1beta/models/{DEFAULT_MODEL}:generateContent",
        )
        headers = {key.lower(): value for key, value in request.header_items()}
        self.assertEqual(headers["x-goog-api-key"], self.api_key)
        body = json.loads(request.data)
        self.assertEqual(body["generationConfig"], {"responseModalities": ["IMAGE"]})
        self.assertNotIn(self.api_key, request.data.decode())
        parts = body["contents"][0]["parts"]
        prompts = [part["text"] for part in parts if "text" in part]
        self.assertTrue(any(self.intent in text for text in prompts))
        images = [part["inlineData"] for part in parts if "inlineData" in part]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["mimeType"], "image/png")
        self.assertEqual(base64.b64decode(images[0]["data"]), self.original)

    def test_reference_generation_uses_requested_aspect_and_exact_prompt(self):
        self.transport.return_value = response(image_content(self.edited))
        result = generate_from_reference(self.original, "image/png", self.intent, api_key=self.api_key,
                                         model=DEFAULT_MODEL, aspect_ratio="2:3")
        self.assertEqual(result, self.edited)
        body = json.loads(self.transport.call_args.args[0].data)
        self.assertEqual(body["generationConfig"]["imageConfig"], {"aspectRatio": "2:3"})
        self.assertEqual(body["contents"][0]["parts"], [image_content(self.original), {"text": self.intent}])

    def test_incomplete_response_does_not_publish_partial_image(self):
        self.transport.return_value = response(image_content(self.edited), finish_reason="MAX_TOKENS")
        with self.assertRaises(GeminiError):
            self.edit()

    def test_network_failure_does_not_echo_exception_details(self):
        self.transport.side_effect = TimeoutError(self.api_key)
        with self.assertRaises(GeminiError) as caught:
            self.edit()
        self.assertNotIn(self.api_key, str(caught.exception))

    def test_generation_uses_text_only_and_reads_final_non_thought_image(self):
        def image(data):
            return {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(data).decode()}}

        self.transport.return_value = io.BytesIO(json.dumps({"candidates": [{
            "finishReason": "STOP", "content": {"parts": [
                {**image(self.original), "thought": True}, {"text": "Done"}, image(self.edited),
            ]},
        }]}).encode())
        result = generate_image(self.intent, api_key=self.api_key, model="gemini-fixture-1")
        with Image.open(io.BytesIO(result)) as output:
            self.assertEqual((output.format, output.getpixel((0, 0))), ("PNG", (255, 0, 0)))
        self.transport.assert_called_once()
        req = self.transport.call_args.args[0]
        self.assertEqual(req.full_url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-fixture-1:generateContent")
        self.assertEqual(req.get_header("X-goog-api-key"), self.api_key)
        self.assertEqual(json.loads(req.data), {
            "contents": [{"role": "user", "parts": [{"text": self.intent}]}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "3:2"}},
        })

    def test_generation_rejects_partial_blocked_invalid_or_oversized_output(self):
        part = {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(self.edited).decode()}}
        for result in (
            {"candidates": 2}, {"promptFeedback": {"blockReason": "SAFETY"}},
            {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [part]}}]},
            {"candidates": [{"finishReason": "STOP", "content": {"parts": [
                {"inlineData": {"mimeType": "image/png", "data": "bad"}}
            ]}}]},
        ):
            with self.subTest(result=result):
                self.transport.return_value = io.BytesIO(json.dumps(result).encode())
                with self.assertRaises(GeminiError):
                    generate_image("a landscape", api_key=self.api_key, model=DEFAULT_MODEL)
        with patch("game_edit.gemini.MAX_PIXELS", 5):
            self.transport.return_value = io.BytesIO(json.dumps({"candidates": [
                {"finishReason": "STOP", "content": {"parts": [part]}},
            ]}).encode())
            with self.assertRaisesRegex(GeminiError, "像素"):
                generate_image("a landscape", api_key=self.api_key, model=DEFAULT_MODEL)

    def test_requires_an_image_even_when_model_reports_success(self):
        self.transport.return_value = response({"text": "Done"})
        with self.assertRaises(GeminiError):
            self.edit()

    def test_rejects_invalid_base64(self):
        self.transport.return_value = response({"inlineData": {"mimeType": "image/png", "data": "*invalid**"}})
        with self.assertRaises(GeminiError):
            self.edit()

    def test_reports_malformed_responses(self):
        self.transport.return_value = io.BytesIO(b"not JSON")
        with self.assertRaises(GeminiError):
            self.edit()

    def test_reports_http_error_without_exposing_credentials(self):
        detail = json.dumps({"error": {"message": f"Invalid API key {self.api_key}"}})
        self.transport.side_effect = HTTPError(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            403, "Forbidden", {}, io.BytesIO(detail.encode()),
        )
        with self.assertRaises(GeminiError) as caught:
            self.edit()
        self.assertNotIn(self.api_key, str(caught.exception))

    def test_reports_safe_provider_reason_and_discards_message_and_metadata(self):
        error = {"status": "INVALID_ARGUMENT", "message": self.api_key,
                 "details": [{"reason": "API_KEY_INVALID", "metadata": {"key": self.api_key}}]}
        self.transport.side_effect = HTTPError("https://example.invalid", 400, "Bad Request", {},
                                              io.BytesIO(json.dumps({"error": error}).encode()))
        with self.assertRaisesRegex(GeminiError, "INVALID_ARGUMENT / API_KEY_INVALID") as caught:
            self.edit()
        self.assertNotIn(self.api_key, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
