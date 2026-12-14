"""Exercise usage metering at the HTTP boundary with offline provider fixtures."""

import base64
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import api_usage as usage
from game_edit import gemini, openai_images, provider_api, settings_store, video_generation


def response(payload):
    return BytesIO(json.dumps(payload).encode())


class UsageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {settings_store.SETTINGS_DIR_ENV: str(self.root)}))
        self.enterContext(patch.object(settings_store, "active", return_value={}))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("No network in usage tests")))
        buf = BytesIO()
        Image.new("RGB", (16, 16), "blue").save(buf, "PNG")
        self.image = buf.getvalue()
        self.encoded = base64.b64encode(self.image).decode()

    def test_gemini_image_tokens_text_and_thinking_are_separately_priced(self):
        image = {"inlineData": {"mimeType": "image/png", "data": self.encoded}}
        result = {
            "candidates": [{"finishReason": "STOP", "content": {"parts": [image]}}],
            "usageMetadata": {
                "promptTokenCount": 140, "candidatesTokenCount": 1124, "thoughtsTokenCount": 16,
                "totalTokenCount": 1280,
                "candidatesTokensDetails": [
                    {"modality": "IMAGE", "tokenCount": 1120}, {"modality": "TEXT", "tokenCount": 4}
                ],
            },
        }
        with patch.object(gemini, "urlopen", side_effect=[response(result), response(result)]):
            params = {"model": "gemini-nano-banana-3", "api_key": "private-key"}
            gemini.generate_image("private-prompt", **params)
            gemini.edit_image(self.image, "image/png", "private-edit", **params)
        row, = usage.summary()["models"]
        self.assertEqual((row["calls"], row["total_tokens"], row["media_tokens"]), (2, 2560, 2240))
        self.assertEqual(row["cost_nano"], 2 * (140*1500 + 20*7500 + 1120*30000))
        raw = (self.root / "usage.sqlite3").read_bytes()
        for sensitive in (b"private-key", b"private-prompt", b"private-edit", self.encoded.encode()):
            self.assertNotIn(sensitive, raw)

    def test_gemini_only_infers_media_for_image_only_responses(self):
        image = {"inlineData": {"mimeType": "image/png", "data": self.encoded}}
        counts = {"promptTokenCount": 110, "candidatesTokenCount": 700,
                  "thoughtsTokenCount": 15, "totalTokenCount": 825}
        params = {"api_key": "fixture", "model": "gemini-nano-banana-3"}
        for parts, cost in (([image], 110*1500 + 700*30000 + 15*7500), ([{"text": "OCR"}, image], None)):
            result = {"candidates": [{"finishReason": "STOP", "content": {"parts": parts}}],
                      "usageMetadata": counts}
            with self.subTest(output_parts=len(parts)), patch.object(gemini, "urlopen", return_value=response(result)):
                gemini.edit_image(self.image, "image/png", "update the text", **params)
                row = usage.summary()["recent"][0]
                self.assertEqual(row["total_tokens"], 825)
                self.assertEqual(row["cost_nano"], cost)

    def test_gemini_interactions_cache_is_part_of_input(self):
        result = {"status": "completed", "steps": [{"type": "model_output",
                  "content": [{"type": "text", "text": "private-answer"}]}],
                  "usage": {"total_input_tokens": 100, "total_output_tokens": 50,
                            "total_thought_tokens": 20, "total_cached_tokens": 40, "total_tokens": 170}}
        with patch.object(gemini, "urlopen", return_value=response(result)):
            gemini.interact(api_key="fixture", model="gemini-3.1-flash-lite", parts=[], response_format={})
        row, = usage.summary()["recent"]
        self.assertEqual((row["kind"], row["input_tokens"], row["output_tokens"]), ("vision", 100, 70))
        self.assertEqual(row["cost_nano"], 60*250 + 40*25 + 70*1500)
        self.assertNotIn(b"private-answer", (self.root / "usage.sqlite3").read_bytes())

    def test_video_is_charged_once_with_or_without_polling(self):
        clip = b"0000ftypisom0000moov0000mdat0000"
        pending = {"id": "job1", "status": "in_progress", "usage": {"total_input_tokens": 1274}}
        output = {"status": "completed", "steps": [{"type": "model_output", "content": [
            {"type": "video", "data": base64.b64encode(clip).decode()}]}], "usage": {
                "total_input_tokens": 1274, "total_output_tokens": 28960, "total_thought_tokens": 482,
                "total_tokens": 30716, "output_tokens_by_modality": [{"modality": "video", "tokens": 28960}]}}
        with patch.object(video_generation.time, "sleep"), \
                patch.object(gemini, "urlopen", side_effect=[response(pending), response(output)]), \
                patch.object(video_generation, "urlopen", side_effect=[response(pending), response(output)]):
            self.assertEqual(video_generation.generate("fixture", "motion", 5, None), clip)
            row, = usage.summary()["recent"]
            self.assertEqual((row["kind"], row["total_tokens"], row["media_tokens"], row["cost_nano"]),
                             ("video", 30716, 28960, 353_769_000))
            self.assertEqual(video_generation.generate("fixture", "motion", 5, self.image), clip)
        combined, = usage.summary()["models"]
        self.assertEqual((combined["calls"], combined["cost_nano"]), (2, 2*353_769_000))

    def test_openai_images_and_custom_route_do_not_share_prices(self):
        body = {"data": [{"b64_json": self.encoded}], "usage": {
            "input_tokens": 200, "output_tokens": 300, "total_tokens": 500,
            "input_tokens_details": {"text_tokens": 70, "image_tokens": 130}}}
        with patch.object(openai_images, "build_opener") as opener:
            opener.return_value.open.side_effect = [response(body) for _ in range(3)]
            params = {"api_key": "fixture", "model": "gpt-image-2"}
            openai_images.edit_image(self.image, "image/png", "edit", **params)
            openai_images.generate_image("image", endpoint="https://private-host.invalid/images/generations", **params)
            provider_api.draw(provider_api.BASES["openai"], "fixture", "gpt-image-2", [{"text": "image"}], {},
                              provider="compatible")
        data = usage.summary()
        rows = {r["provider"]: r for r in data["models"]}
        self.assertEqual(rows["openai"]["cost_nano"], 70*5000 + 130*8000 + 300*30000)
        self.assertEqual(rows["compatible"]["calls"], 2)
        self.assertIsNone(rows["compatible"]["cost_nano"])
        self.assertEqual(data["totals"]["priced"], 1)
        self.assertEqual(data["totals"]["reported"], 3)
        self.assertNotIn("private-host", json.dumps(data))

    def test_chat_discovery_not_billed_and_reasoning_not_doubled(self):
        base = provider_api.BASES["openai"]
        model = "gpt-4.1-mini-2025-04-14"
        answer = {"choices": [{"message": {"content": "{}"}}], "usage": {
            "prompt_tokens": 300, "completion_tokens": 40, "total_tokens": 340,
            "prompt_tokens_details": {"cached_tokens": 100}, "completion_tokens_details": {"reasoning_tokens": 20}}}
        with patch.object(provider_api, "build_opener") as opener:
            opener.return_value.open.side_effect = [response({"data": [{"id": model}]}), response(answer)]
            provider_api.catalog("openai", base, "fixture")
            provider_api.analyze(base, "fixture", model, [], {})
        row, = usage.summary()["recent"]
        self.assertEqual(row["cost_nano"], 200*400 + 100*100 + 40*1600)
        self.assertEqual((row["output_tokens"], row["thinking_tokens"]), (40, 20))

    def test_chat_custom_connection_and_deepseek_metering(self):
        answer = {"choices": [{"message": {"content": "{}"}}], "usage": {
            "prompt_tokens": 100, "completion_tokens": 20, "prompt_cache_hit_tokens": 60, "total_tokens": 120}}
        with patch.object(provider_api, "build_opener") as opener:
            opener.return_value.open.side_effect = [response(answer), response(answer)]
            provider_api.analyze(provider_api.BASES["openai"], "fixture", "gpt-4.1-mini", [], {},
                                 provider="compatible")
            provider_api.analyze(provider_api.BASES["deepseek"], "fixture", "deepseek-flash", [], {},
                                 provider="deepseek")
        rows = {r["provider"]: r for r in usage.summary()["models"]}
        self.assertEqual(set(rows), {"compatible", "deepseek"})
        for row in rows.values():
            self.assertEqual((row["calls"], row["total_tokens"]), (1, 120))
        self.assertIsNone(rows["compatible"]["cost_nano"])
        base_cost = 40*150 + 60*3 + 20*600
        self.assertIn(rows["deepseek"]["cost_nano"], (base_cost, 2*base_cost))

    def test_deepseek_utc_peak_and_cache_discount(self):
        data = {"prompt_tokens": 1000, "prompt_cache_hit_tokens": 900, "prompt_cache_miss_tokens": 100,
                "completion_tokens": 20, "total_tokens": 1020}
        for day, hour, multiplier in ((14, 0, 1), (14, 1, 2), (14, 4, 1), (14, 6, 2), (14, 10, 1), (13, 2, 1)):
            with self.subTest(day=day, hour=hour):
                when = datetime(2026, 12, day, hour, tzinfo=UTC)
                row = usage.measure("deepseek", "deepseek-flash", "vision", data, when)
                self.assertEqual(row["cost_nano"], multiplier * (100*150 + 900*3 + 20*600))

    def test_long_context_prices_and_promo_expiry(self):
        when = datetime(2026, 12, 31, 23, 59, tzinfo=UTC)
        for vendor, model, tokens, expected in (
            ("gemini", "gemini-3.1-pro-preview", 200_000, (2, 12, .2)),
            ("gemini", "gemini-3.1-pro-preview", 200_001, (4, 18, .4)),
            ("openai", "gpt-5.4", 271_999, (2.5, 15, .25)),
            ("openai", "gpt-5.4", 272_001, (5, 22.5, .5)),
        ):
            with self.subTest(model=model, tokens=tokens):
                rates = usage.rate(vendor, model, when, tokens)
                self.assertEqual((rates["input"], rates["output"], rates["cached"]), expected)
        self.assertEqual(usage.rate("gemini", "gemini-3.6-flash", when)["input"], .75)
        self.assertEqual(usage.rate("gemini", "gemini-3.6-flash", when + timedelta(minutes=1))["input"], 1.5)

    def test_sensitive_model_names_stay_out_of_storage_and_summary(self):
        for model in ("sk-fixture-key", "https://private-host.invalid"):
            usage.record("compatible", model, "vision", {"usage": {"total_tokens": 25}})
        report = json.dumps(usage.summary())
        raw = (self.root / "usage.sqlite3").read_bytes()
        for secret in ("fixture-key", "private-host"):
            self.assertNotIn(secret, report)
            self.assertNotIn(secret.encode(), raw)

    def test_unpriced_is_distinct_from_zero(self):
        usage.record("gemini", "gemini-nano-banana-3", "image",
                     {"usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 80}})
        usage.record("compatible", "custom", "vision", {})
        usage.record("openai", "gpt-4o", "vision", {"usage": {"total_tokens": 1, "prompt_tokens": 200,
                                                            "completion_tokens": 40}})
        data = usage.summary()["totals"]
        self.assertEqual((data["calls"], data["priced"], data["reported"]), (3, 0, 2))
        self.assertIsNone(data["cost_nano"])
        usage.record("openai", "gpt-4o", "vision", {"usage": {"prompt_tokens": 0, "completion_tokens": 0}})
        data = usage.summary()["totals"]
        self.assertEqual((data["calls"], data["priced"], data["cost_nano"]), (4, 1, 0))

    def test_inconsistent_fields_do_not_produce_a_dollar_estimate(self):
        payload = {"input_tokens": 100, "output_tokens": 30, "total_tokens": 130,
                   "input_tokens_details": {"text_tokens": 80, "image_tokens": 70}}
        usage.record("openai", "gpt-image-2", "image", {"usage": payload})
        usage.record("gemini", "gemini-4-argon", "vision", {"usage": {
            "total_input_tokens": 3, "total_output_tokens": 1, "total_tokens": -1}})
        self.assertEqual(usage.summary()["totals"]["priced"], 0)

    def test_history_deduplication_and_local_day_ranges(self):
        now = datetime.now().astimezone()
        noon = now.replace(hour=12, minute=0, second=0, microsecond=0)
        for days in (0, 1, 6, 7, 29, 30):
            when = now if days == 0 else noon - timedelta(days=days)
            for _ in range(2):
                usage.record("gemini", "gemini-4-argon", "vision",
                             {"usage": {"total_input_tokens": 5, "total_output_tokens": 2}},
                             when=when, history_id=f"private-history-{days}")
        for period, calls in (("today", 1), ("7", 3), ("30", 5), ("all", 6)):
            data = usage.summary(period)["totals"]
            self.assertEqual((data["calls"], data["historical"], data["total_tokens"]), (calls, calls, calls*7))
        self.assertNotIn(b"private-history", (self.root / "usage.sqlite3").read_bytes())
        with self.assertRaises(ValueError):
            usage.summary("bad")

    def test_concurrent_background_workers_keep_all_events(self):
        def submit(_):
            usage.record("gemini", "gemini-4-argon", "vision",
                         {"usage": {"total_input_tokens": 20, "total_output_tokens": 10}})
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(submit, range(36)))
        data = usage.summary()
        self.assertEqual(data["totals"]["calls"], 36)
        self.assertEqual(data["totals"]["cost_nano"], 36*(20*4000 + 10*20000))
        self.assertEqual(len(data["recent"]), 30)

    def test_storage_failure_cannot_discard_a_paid_response(self):
        result = {"status": "completed", "usage": {"total_input_tokens": 2, "total_output_tokens": 1}}
        with patch.object(gemini, "urlopen", return_value=response(result)), \
                patch.object(usage, "_database", side_effect=OSError("private-path")), \
                self.assertLogs(usage.__name__, level="WARNING") as logs:
            self.assertEqual(gemini._post(gemini.INTERACTIONS_URL, {"model": "gemini-4-argon"}, "fixture"), result)
        self.assertNotIn("private-path", str(logs.output))
