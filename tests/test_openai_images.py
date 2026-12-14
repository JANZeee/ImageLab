import base64
import io
import json
import os
import tempfile
import unittest
from email import policy
from email.message import Message
from email.parser import BytesParser
from unittest.mock import patch
from urllib.response import addinfourl

from PIL import Image

from game_edit import openai_images


def screenshot(fmt, color):
    stream = io.BytesIO()
    Image.new("RGB", (3, 2), color).save(stream, format=fmt)
    return stream.getvalue()


def api_response(body, status=200, location=None):
    headers = Message()
    if location:
        headers["Location"] = location
    response = addinfourl(io.BytesIO(body), headers, openai_images.EDITS_URL, status)
    response.msg = "fixture"
    return response


def json_response(data):
    return api_response(json.dumps(data).encode())


class OpenAIImageTests(unittest.TestCase):
    def setUp(self):
        settings = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": settings}))
        self.edited = screenshot("PNG", "blue")
        self.encoded = base64.b64encode(self.edited).decode("ascii")
        self.intent = "把右侧赛车改成蓝色，保留原来的光照。"
        self.key = "offline-test-key"
        # Mock below the redirect and HTTP error handlers to exercise them offline.
        self.transport = self.enterContext(patch("urllib.request.HTTPSHandler.https_open"))

    def edit(self, **overrides):
        kwargs = {
            "image_bytes": screenshot("PNG", "red"), "mime_type": "image/png",
            "instruction": self.intent, "api_key": self.key, "model": openai_images.DEFAULT_MODEL,
        }
        return openai_images.edit_image(**(kwargs | overrides))

    def test_single_multipart_post_returns_decodable_edited_png(self):
        self.assertEqual(openai_images.DEFAULT_MODEL, "gpt-image-2.6-sunburst")
        for fmt, mime, ext in (("PNG", "image/png", "png"), ("JPEG", "image/jpeg", "jpg"),
                               ("WEBP", "image/webp", "webp")):
            with self.subTest(mime=mime):
                original = screenshot(fmt, "red")
                self.transport.reset_mock()
                self.transport.return_value = json_response({"data": [{"b64_json": self.encoded}]})
                model = "gpt-image-2.6-flare"
                self.assertEqual(self.edit(image_bytes=original, mime_type=mime, model=model), self.edited)
                self.transport.assert_called_once()
                request = self.transport.call_args.args[0]
                self.assertEqual(request.full_url, "https://api.openai.com/v1/images/edits")
                self.assertEqual(request.method, "POST")
                self.assertEqual(request.get_header("Authorization"), f"Bearer {self.key}")
                self.assertNotIn(self.key.encode(), request.data)
                content_type = request.get_header("Content-type")
                self.assertTrue(content_type.startswith("multipart/form-data; boundary="))
                body = BytesParser(policy=policy.default).parsebytes(
                    f"Content-Type: {content_type}\r\n\r\n".encode() + request.data,
                )
                parts = {p.get_param("name", header="Content-Disposition"): p for p in body.iter_parts()}
                self.assertEqual(set(parts), {"image", "model", "prompt", "output_format"})
                self.assertEqual(parts["image"].get_content_type(), mime)
                self.assertEqual(parts["image"].get_filename(), f"screenshot.{ext}")
                self.assertEqual(parts["image"].get_payload(decode=True), original)
                self.assertEqual(parts["prompt"].get_payload(decode=True).decode(), self.intent)
                self.assertEqual(parts["model"].get_payload(decode=True).decode(), model)
                self.assertEqual(parts["output_format"].get_payload(decode=True), b"png")

    def test_rejects_invalid_parameters_before_network_access(self):
        for kwargs in ({"api_key": " "}, {"model": ""}, {"instruction": " "},
                       {"mime_type": "text/plain\r\nContent-Type: image/png"}, {"image_bytes": b""}):
            with self.subTest(kwargs=kwargs), self.assertRaises(openai_images.OpenAIImageError):
                self.edit(**kwargs)
        self.transport.assert_not_called()

    def test_sends_native_alpha_mask_as_a_separate_png_in_the_same_request(self):
        mask = Image.new("RGBA", (3, 2), (0, 0, 0, 255))
        mask.putpixel((2, 1), (0, 0, 0, 0))
        encoded = io.BytesIO()
        mask.save(encoded, "PNG")
        self.transport.return_value = json_response({"data": [{"b64_json": self.encoded}]})
        self.assertEqual(self.edit(mask_png=encoded.getvalue()), self.edited)
        self.transport.assert_called_once()
        request = self.transport.call_args.args[0]
        message = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {request.get_header('Content-type')}\r\n\r\n".encode() + request.data,
        )
        parts = {part.get_param("name", header="Content-Disposition"): part for part in message.iter_parts()}
        self.assertEqual(parts["mask"].get_content_type(), "image/png")
        self.assertEqual(parts["mask"].get_filename(), "mask.png")
        self.assertEqual(parts["mask"].get_payload(decode=True), encoded.getvalue())
        self.assertEqual(parts["image"].get_payload(decode=True), screenshot("PNG", "red"))

    def test_malformed_mask_stops_before_any_transport(self):
        for invalid in (self.edited, b"invalid", b""):
            with self.subTest(mask=invalid[:8]), self.assertRaises(openai_images.OpenAIImageError):
                self.edit(mask_png=invalid)
        for size, alpha in (((2, 2), 255), ((3, 2), 0), ((3, 2), 255)):
            mask = Image.new("RGBA", size, (0, 0, 0, alpha))
            if size != (3, 2):
                mask.putpixel((0, 0), (0, 0, 0, 0))
            out = io.BytesIO()
            mask.save(out, "PNG")
            with self.subTest(size=size, alpha=alpha), self.assertRaises(openai_images.OpenAIImageError):
                self.edit(mask_png=out.getvalue())
        self.transport.assert_not_called()

    def test_generation_sends_only_text_and_requests_one_landscape_png(self):
        self.transport.return_value = json_response({"data": [{"b64_json": self.encoded}]})
        prompt = "  河畔村庄\n午後  "
        image = openai_images.generate_image(prompt, api_key=self.key, model="fixture-model")
        self.assertEqual(image, self.edited)
        self.transport.assert_called_once()
        request = self.transport.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.openai.com/v1/images/generations")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), f"Bearer {self.key}")
        self.assertEqual(json.loads(request.data), {
            "model": "fixture-model", "prompt": prompt, "n": 1, "size": "1536x1024", "output_format": "png",
        })

    def test_redirect_and_upstream_errors_are_private_and_never_retried(self):
        for status in (302, 307, 401, 403, 404, 429, 500):
            with self.subTest(status=status):
                self.transport.reset_mock()
                response = api_response(self.key.encode(), status, "https://elsewhere.invalid/image")
                self.transport.return_value = response
                with self.assertRaisesRegex(openai_images.OpenAIImageError, f"HTTP {status}") as caught:
                    self.edit()
                self.assertNotIn(self.key, str(caught.exception))
                self.transport.assert_called_once()
                self.assertTrue(response.closed)

    def test_network_failure_is_private_and_never_retried(self):
        self.transport.side_effect = TimeoutError(self.key)
        with self.assertRaises(openai_images.OpenAIImageError) as caught:
            self.edit()
        self.assertNotIn(self.key, str(caught.exception))
        self.transport.assert_called_once()

    def test_rejects_partial_malformed_or_non_image_results(self):
        for raw in (
            b"not JSON", b"[]", b'{"data": []}', b'{"data": [null]}',
            b'{"data": [{"url": "https://elsewhere.invalid/image"}]}',
            b'{"data": [{"b64_json":"***"}]}',
            json.dumps({"data": [{"b64_json": base64.b64encode(b"not a PNG").decode()}]}).encode(),
            json.dumps({"data": [{"b64_json": base64.b64encode(self.edited[:40]).decode()}]}).encode(),
        ):
            with self.subTest(raw=raw):
                self.transport.reset_mock()
                self.transport.return_value = api_response(raw)
                with self.assertRaises(openai_images.OpenAIImageError):
                    self.edit()
                self.transport.assert_called_once()

    def test_caps_json_and_pixel_sizes(self):
        result = {"data": [{"b64_json": self.encoded}]}
        with patch.object(openai_images, "_MAX_RESPONSE_BYTES", 32):
            self.transport.return_value = json_response(result)
            with self.assertRaisesRegex(openai_images.OpenAIImageError, "上限"):
                self.edit()
        with patch.object(openai_images, "MAX_PIXELS", 5):
            self.transport.return_value = json_response(result)
            with self.assertRaisesRegex(openai_images.OpenAIImageError, "像素"):
                self.edit()


if __name__ == "__main__":
    unittest.main()
