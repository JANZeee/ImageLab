import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from game_edit import agent_settings
from game_edit.catalog import Catalog
from game_edit.gemini import GeminiError
from game_edit.lab import LabServer
from game_edit.model_policy import image_model, vision_model


class SettingsHTTPTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.enterContext(patch.dict("os.environ", {
            "RAZERIMAGELAB_SETTINGS_DIR": str(root / "settings"),
            "GEMINI_API_KEY": "fixture-environment-credential",
        }))
        self.server = LabServer(0, Catalog(root, root / "runs"))
        self.addCleanup(self.server.server_close)
        worker = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)
        self.host = f"127.0.0.1:{self.server.server_port}"
        self.origin = "http://" + self.host
        self.logs = StringIO()
        self.enterContext(patch("sys.stderr", self.logs))

    def call(self, path, data=None, *, headers=()):
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as conn:
            conn.putrequest("GET" if data is None else "POST", path, skip_host=True)
            conn.putheader("Host", self.host)
            if data is not None:
                if not isinstance(data, bytes):
                    data = json.dumps(data).encode()
                conn.putheader("Content-Length", str(len(data)))
            for name, value in headers:
                conn.putheader(name, value)
            conn.endheaders(data)
            result = conn.getresponse()
            self.assertEqual(result.getheader("Cache-Control"), "no-store")
            return result.status, json.load(result)

    def test_local_model_settings_reject_foreign_writes_and_url_parameters(self):
        route = "/api/settings/local-models"
        self.assertEqual(self.call(route, headers=[("Sec-Fetch-Site", "cross-site")])[0], 403)
        status, data = self.call(route)
        self.assertEqual(status, 200)
        self.assertEqual({r["id"] for r in data["models"]}, {"people", "ocr", "depth", "segmentation"})
        self.assertNotIn("fixture-environment-credential", json.dumps(data))
        self.assertEqual(self.call(route + "?path=test")[0], 400)
        draft = {"action": "verify", "role": "people", "revision": data["revision"]}
        self.assertEqual(self.call(route, draft, headers=[("Content-Type", "application/json")])[0], 403)
        self.assertEqual(self.call(route, {**draft, "url": "https://example.test"}, headers=self.local_json)[0], 400)
        self.assertEqual(self.call(route, {**draft, "revision": "old"}, headers=self.local_json)[0], 409)

    def test_annotation_preferences_have_separate_revision_and_require_local_origin(self):
        route = "/api/settings/annotations"
        self.assertEqual(self.call(route,headers=[("Sec-Fetch-Site","cross-site")])[0],403)
        status, data = self.call(route)
        self.assertEqual(status,200)
        self.assertEqual(set(data),{"targets","ocr_engine","revision","available_ocr","hud_review"})
        self.assertEqual(data["hud_review"], "adaptive")
        draft = {"targets":"vehicles","ocr_engine":"vlm","revision":data["revision"], "hud_review":"limited"}
        self.assertEqual(self.call(route,{**draft,"hud_review":"disabled"},headers=self.local_json)[0],400)
        self.assertEqual(self.call(route,draft,headers=[("Content-Type","application/json")])[0],403)
        status, saved = self.call(route,draft,headers=self.local_json)
        self.assertEqual(status,200)
        self.assertEqual(saved["targets"],"vehicles")
        self.assertEqual(saved["hud_review"],"limited")
        self.assertEqual(self.call(route,draft,headers=self.local_json)[0],409)
        self.assertEqual(self.call(route,{**draft,"targets":"other"},headers=self.local_json)[0],400)

    def test_usage_is_private_and_only_accepts_known_periods(self):
        from game_edit import api_usage
        url = "/api/settings/usage"
        self.assertEqual(self.call(url, headers=[("Sec-Fetch-Site", "cross-site")])[0], 403)
        for query in ("?period=year", "?period=7&period=30", "?period=", "?key=unknown"):
            self.assertEqual(self.call(url + query)[0], 400)
        api_usage.record("gemini", "gemini-3.1-flash-lite", "vision", {
            "private": "fixture-private", "usage": {"total_input_tokens": 1100, "total_output_tokens": 6}})
        status, data = self.call(url + "?period=today")
        self.assertEqual(status, 200)
        self.assertEqual(data["totals"]["total_tokens"], 1106)
        self.assertEqual(data["totals"]["cost_nano"], 284000)
        self.assertNotIn("fixture-private", json.dumps(data))
        with patch.object(api_usage, "_database", side_effect=OSError("private-folder")):
            status, data = self.call(url)
            self.assertEqual(status, 500)
            self.assertNotIn("private-folder", json.dumps(data))

    @property
    def local_json(self):
        return [("Origin", self.origin), ("Content-Type", "application/json")]

    def test_public_read_and_two_writes_are_global_and_do_not_log_credentials(self):
        public = {"provider": "gemini", "revision": "v1", "configured": True}
        draft = {"revision": "v0", "api_key": "private-test-credential"}
        edits = {"revision": "v1", "roles": {"edit": "gemini-image-test"}}
        with (patch.object(self.server.catalog, "select_pack", side_effect=AssertionError("settings are global")),
              patch.object(agent_settings, "get_settings", return_value=public) as get,
              patch.object(agent_settings, "smoke_settings", return_value=public) as smoke,
              patch.object(agent_settings, "save_models", return_value=public) as save):
            self.assertEqual(self.call("/api/settings"), (200, public))
            self.assertEqual(self.call("/api/settings/smoke", draft, headers=self.local_json), (200, public))
            self.assertEqual(self.call("/api/settings/models", edits, headers=self.local_json), (200, public))
            get.assert_called_once_with()
            smoke.assert_called_once_with(draft)
            save.assert_called_once_with(edits)
        self.assertNotIn(draft["api_key"], self.logs.getvalue())

    def test_settings_reject_other_origins_ambiguous_hosts_and_invalid_content(self):
        with (patch.object(agent_settings, "get_settings") as get,
              patch.object(agent_settings, "smoke_settings") as smoke):
            for headers in [
                [("Host", "example.test:443")],
                [("Origin", "null")],
                [("Origin", self.origin), ("Origin", "https://example.test")],
                [("Sec-Fetch-Site", "same-site")],
                [("Sec-Fetch-Site", "cross-site")],
            ]:
                with self.subTest(headers=headers):
                    self.assertEqual(self.call("/api/settings", headers=headers)[0], 403)
            for status, headers, data in [
                (403, [("Content-Type", "application/json")], {}),
                (403, self.local_json + [("Sec-Fetch-Site", "cross-site")], {}),
                (415, [("Origin", self.origin), ("Content-Type", "text/plain")], {}),
                (415, self.local_json + [("Content-Type", "text/plain")], {}),
                (413, self.local_json, b"0" * 17000),
                (400, self.local_json, b"[]"),
                (400, self.local_json, b"{"),
            ]:
                with self.subTest(status=status, headers=headers):
                    self.assertEqual(self.call("/api/settings/smoke", data, headers=headers)[0], status)
            secret = "query-test-credential"
            self.assertEqual(self.call("/api/settings/smoke?api_key=" + secret, {}, headers=self.local_json)[0], 400)
            self.assertEqual(self.call("/api/settings/" + secret)[0], 404)
            self.assertNotIn(secret, self.logs.getvalue())
            get.assert_not_called()
            smoke.assert_not_called()

    def test_conflicts_provider_errors_and_vault_failures_keep_safe_responses(self):
        draft = {"revision": "old", "api_key": "fixture-secret"}
        for error, status in [
            (agent_settings.SettingsConflict("refresh"), 409),
            (GeminiError(draft["api_key"]), 502),
            (OSError("vault failure " + draft["api_key"]), 500),
        ]:
            with (self.subTest(status=status),
                  patch.object(agent_settings, "smoke_settings", side_effect=error)):
                code, body = self.call("/api/settings/smoke", draft, headers=self.local_json)
                self.assertEqual(code, status)
                self.assertNotIn(draft["api_key"], body["error"])
                self.assertNotIn(draft["api_key"], self.logs.getvalue())

    def test_inflight_smoke_rejects_a_second_probe_but_keeps_status_readable(self):
        with (patch.object(agent_settings, "get_settings", return_value={"verified": False}),
              patch.object(agent_settings, "smoke_settings") as smoke):
            self.server.smoke_slot.acquire()
            try:
                self.assertEqual(self.call("/api/settings/smoke", {}, headers=self.local_json)[0], 409)
                self.assertEqual(self.call("/api/settings"), (200, {"verified": False}))
                smoke.assert_not_called()
            finally:
                self.server.smoke_slot.release()

    def test_models_switch_for_new_requests_while_running_edit_keeps_its_original_reviewer(self):
        options = {"image": ["gemini-test-image-a", "gemini-test-image-b"],
                   "vision": ["gemini-test-vision-a", "gemini-test-vision-b"]}
        status, initial = self.call("/api/settings")
        self.assertEqual(status, 200)
        self.assertFalse(initial["verified"])
        with (patch.object(agent_settings, "_catalog", return_value=options),
              patch.object(agent_settings, "_probe")):
            status, ready = self.call("/api/settings/smoke", {"revision": initial["revision"]}, headers=self.local_json)
        self.assertEqual(status, 200)
        self.assertTrue(ready["verified"])
        entered, resume = threading.Event(), threading.Event()

        def slow_edit(catalog, data):
            editor = image_model("edit")
            entered.set()
            if not resume.wait(4):
                raise AssertionError("edit did not resume")
            return {"editor": editor, "reviewer": vision_model("review")}

        new = {**ready["roles"], "edit": options["image"][1], "review": options["vision"][1]}
        with (patch("game_edit.lab.gemini_edit", side_effect=slow_edit),
              patch("game_edit.hud_annotations.read_visible", side_effect=lambda catalog, case: case),
              ThreadPoolExecutor(1) as pool):
            active = pool.submit(self.call, "/api/edits/gemini", {}, headers=self.local_json)
            try:
                self.assertTrue(entered.wait(3))
                status, saved = self.call("/api/settings/models", {"revision": ready["revision"], "roles": new},
                                          headers=self.local_json)
                self.assertEqual((status, saved["roles"]), (200, new))
                for path in ("/api/config", "/api/health"):
                    status, view = self.call(path)
                    self.assertEqual((status, view["agents"]), (200, {"provider": "gemini", **new}))
            finally:
                resume.set()
            self.assertEqual(active.result(), (201, {"case": {"editor": ready["roles"]["edit"],
                                                            "reviewer": ready["roles"]["review"]}}))
            self.assertEqual(self.call("/api/edits/gemini", {}, headers=self.local_json)[1]["case"],
                             {"editor": new["edit"], "reviewer": new["review"]})
