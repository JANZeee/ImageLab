"""Batch estimates and workspace receipts must not depend on live model credentials."""

import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from game_edit import api_usage, batch_meter, model_policy, settings_store
from game_edit.job_progress import Branches
from game_edit.job_queue import JobQueue


A, B = "a" * 32, "b" * 32
WHEN = datetime(2026, 12, 11, 12, tzinfo=UTC)


class BatchMeterTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {settings_store.SETTINGS_DIR_ENV: str(self.path / "settings")}))
        self.models = {**model_policy.MODEL_PROFILES["baseline"]}
        self.enterContext(patch.object(settings_store, "active", return_value={"version": 2, "roles": self.models}))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("No network in meter tests")))
        self.queue = JobQueue(self.path / "runs")
        with self.queue.connect() as db:
            batch_meter.init(db)

    def rows(self):
        with self.queue.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM batch_usage ORDER BY rowid")]

    @staticmethod
    def record(history_id=None):
        api_usage.record("gemini", "gemini-3.1-flash-lite", "vision",
                         {"prompt": "test-only-private", "usageMetadata": {"promptTokenCount": 20,
                                                                          "candidatesTokenCount": 10}},
                         history_id=history_id, when=WHEN)

    def test_estimate_has_no_inference_or_storage_side_effects(self):
        quote = batch_meter.quote(when=WHEN)
        self.assertEqual(quote["models"]["generation"], self.models["generation"])
        checks = (1536 + 2560*2 + 2048)*250 + (512 + 768*2 + 512)*1500
        image = 1024*1500 + 1536*30000
        self.assertEqual(quote["generate_nano"], image + checks)
        self.assertEqual(quote["edit_nano"], image + 1536*1500 + checks)
        self.assertEqual(quote["unpriced_roles"], [])
        self.assertEqual(self.rows(), [])
        self.assertFalse((self.path / "settings").exists())

    def test_mixed_models_and_custom_host_do_not_share_prices(self):
        self.models.update(generation="compatible:gpt-image-2", edit="openai:gpt-image-2")
        q = batch_meter.quote(when=WHEN)
        self.assertIsNone(q["generate_nano"])
        self.assertEqual(q["role_nano"]["edit"], 1024*5000 + 1536*8000 + 1536*30000)
        self.assertGreater(q["edit_nano"], q["role_nano"]["edit"])
        self.assertEqual(q["unpriced_roles"], ["generation"])
        self.models.update(review="compatible:sk-example-private")
        q = batch_meter.quote(when=WHEN)
        self.assertIsNone(q["edit_nano"])
        self.assertIn("review", q["unpriced_roles"])
        self.assertNotIn("example-private", json.dumps(q))

    def test_time_dependent_rates_use_existing_price_schedule(self):
        self.models.update(planner="deepseek:deepseek-v4-flash")
        base = batch_meter.quote(when=WHEN)
        peak = batch_meter.quote(when=WHEN.replace(hour=1))
        self.assertEqual(peak["role_nano"]["planner"], 2*base["role_nano"]["planner"])
        self.assertEqual(peak["edit_nano"] - base["edit_nano"], base["role_nano"]["planner"])

    def test_nested_scopes_restore_previous_render_even_after_error(self):
        self.record()
        with batch_meter.track(self.queue, A):
            self.record()
            with self.assertRaises(RuntimeError), batch_meter.track(self.queue, B):
                self.record()
                raise RuntimeError
            with batch_meter.track(self.queue, None):
                self.record()
            self.record()
        self.record()
        self.assertEqual([r["render_id"] for r in self.rows()], [A, B, A])
        self.assertEqual(api_usage.summary()["totals"]["calls"], 6)

    def test_one_receipt_per_usage_event_and_no_prompt_storage(self):
        for render in (A, B):
            with batch_meter.track(self.queue, render):
                self.record("test-only-history")
        with self.queue.connect() as db:
            batch_meter.init(db)
        row, = self.rows()
        self.assertEqual(row["render_id"], A)
        self.assertEqual((row["kind"], row["total_tokens"], row["cost_nano"]), ("vision", 30, 20000))
        self.assertEqual(row["created"], int(WHEN.timestamp()))
        self.assertNotIn("test-only", json.dumps(row))
        self.assertNotIn(b"test-only", self.queue.path.read_bytes())
        self.assertEqual(api_usage.summary()["totals"]["calls"], 1)

    def test_unpriced_cost_is_null_not_free(self):
        with batch_meter.track(self.queue, A):
            api_usage.record("compatible", "private", "image", {"usage": {"total_tokens": 800}})
            api_usage.record("gemini", "gemini-3.1-flash-lite", "vision", {})
            api_usage.record("gemini", "gemini-3.1-flash-lite", "vision",
                             {"usage": {"input_tokens": 0, "output_tokens": 0}})
        self.assertEqual([(r["total_tokens"], r["cost_nano"]) for r in self.rows()],
                         [(800, None), (None, None), (0, 0)])

    def test_meter_follows_existing_concurrent_annotation_branches(self):
        branches = Branches(12)
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = []
            for render in [A, B]*6:
                with batch_meter.track(self.queue, render):
                    futures.append(branches.submit(pool, "ocr", self.record))
            for f in futures:
                f.result()
        rows = self.rows()
        self.assertEqual(len(rows), 12)
        self.assertEqual(sum(r["cost_nano"] for r in rows if r["render_id"] == B), 6*20000)
        self.assertEqual(sum(r["cost_nano"] for r in rows), api_usage.summary()["totals"]["cost_nano"])

    def test_workspace_and_settings_storage_fail_independently(self):
        with batch_meter.track(self.queue, A):
            with patch.object(self.queue, "connect", side_effect=OSError("private-path")), \
                    self.assertLogs(batch_meter.__name__, level="WARNING") as logs:
                self.record()
            self.assertNotIn("private-path", str(logs.output))
            self.assertEqual(api_usage.summary()["totals"]["calls"], 1)
            with patch.object(api_usage, "_database", side_effect=OSError("private-path")), \
                    self.assertLogs(api_usage.__name__, level="WARNING"):
                self.record()
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(api_usage.summary()["totals"]["calls"], 1)
