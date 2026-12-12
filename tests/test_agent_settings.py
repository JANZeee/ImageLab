import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from game_edit import agent_settings as api
from game_edit import gemini, gemini_credential, model_policy, settings_store


def row(name, method="generateContent"):
    return {"name": f"models/{name}", "supportedGenerationMethods": [method]}


IMAGE = "gemini-3.1-flash-image"
VISION = "gemini-3.1-flash-lite"
PRO = "gemini-4-argon"
PAGE = {"models": [row(IMAGE), row(VISION), row(PRO), row("gemini-3-pro-image-preview")]}


class AgentSettingsTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = {settings_store.SETTINGS_DIR_ENV: str(self.path), "GEMINI_API_KEY": "external-fixture",
                    "GOOGLE_API_KEY": "", "GEMINI_MODEL_PROFILE": "baseline"}
        self.enterContext(patch.dict(os.environ, self.env))
        self.pages = self.enterContext(patch.object(api, "_request_page", return_value=PAGE))
        self.probe = self.enterContext(patch.object(gemini, "interact", return_value=[
            {"type": "text", "text": '{"color":"red"}'}]))

    def test_catalog_probe_and_all_six_routes_persist_without_plaintext_or_image_draw(self):
        initial = api.get_settings()
        self.assertEqual((initial["source"], initial["verified"]), ("environment", False))
        with self.assertRaisesRegex(ValueError, "冒烟"):
            api.save_models({"revision": initial["revision"], "roles": initial["roles"]})
        result = api.smoke_settings({"revision": initial["revision"]})
        self.assertTrue(result["verified"])
        self.assertEqual((result["roles"]["generation"], result["probe_model"]), (IMAGE, VISION))
        call = self.probe.call_args.kwargs
        self.assertEqual((call["parts"][1]["type"], call["response_format"]["mime_type"]), ("image", "application/json"))
        roles = {**result["roles"], "review": PRO, "recheck": PRO, "edit": "gemini-3-pro-image-preview"}
        saved = api.save_models({"roles": roles, "revision": result["revision"]})
        self.assertEqual(api.get_settings(), saved)
        self.assertEqual(model_policy.agent_models(), {"provider": "gemini", **roles})
        self.probe.assert_called_once()
        self.assertNotIn("external-fixture", (self.path / "agents.json").read_text())
        self.assertNotIn("external-fixture", json.dumps(saved))
        self.assertFalse({"key_hash", "protected_key"} & saved.keys())

    @unittest.skipUnless(sys.platform == "win32", "Desktop secret protection uses Windows DPAPI")
    def test_switching_key_is_atomic_and_existing_job_keeps_key_and_models(self):
        first = api.smoke_settings({"api_key": "first-fixture-key", "revision": "initial"})
        self.assertEqual(first["source"], "workbench")
        roles = {**first["roles"], "planner": PRO}
        saved = api.save_models({"roles": roles, "revision": first["revision"]})
        with api.runtime_snapshot():
            self.pages.return_value = {"models": [row(IMAGE), row(VISION)]}
            second = api.smoke_settings({"api_key": "second-fixture-key", "revision": saved["revision"]})
            self.assertEqual((model_policy.vision_model("planner"), gemini_credential.gemini_key()),
                             (PRO, "first-fixture-key"))
        self.assertEqual((model_policy.vision_model("planner"), gemini_credential.gemini_key()),
                         (VISION, "second-fixture-key"))
        with patch.object(settings_store, "write", side_effect=OSError("disk full")), self.assertRaises(OSError):
            api.smoke_settings({"api_key": "third-fixture-key", "revision": second["revision"]})
        self.assertEqual(api.get_settings(), second)
        self.assertEqual(gemini_credential.gemini_key(), "second-fixture-key")
        self.assertNotIn("fixture-key", (self.path / "agents.json").read_text())

    def test_refresh_does_not_keep_verification_for_changed_environment_credential(self):
        first = api.smoke_settings({"revision": "initial"})
        with patch.dict(os.environ, {"GEMINI_API_KEY": "changed", "GEMINI_EDIT_MODEL": "gemini-other"}):
            public = api.get_settings()
            self.assertFalse(public["verified"])
            self.assertEqual(public["models"], {"image": [], "vision": []})
            self.assertEqual(public["roles"]["edit"], "gemini-other")
            with self.assertRaisesRegex(ValueError, "冒烟"):
                api.save_models({"roles": first["roles"], "revision": first["revision"]})

    def test_smoke_failure_wrong_role_and_stale_tab_never_change_saved_settings(self):
        first = api.smoke_settings({"revision": "initial"})
        self.probe.return_value = [{"type": "text", "text": '{"color":"blue"}'}]
        with self.assertRaises(gemini.GeminiError):
            api.smoke_settings({"revision": first["revision"], "api_key": "bad"})
        for models in ({}, {**first["roles"], "planner": IMAGE}, {**first["roles"], "edit": VISION}):
            with self.assertRaises(ValueError):
                api.save_models({"roles": models, "revision": first["revision"]})
        with self.assertRaises(api.SettingsConflict):
            api.smoke_settings({"revision": "initial", "api_key": "unused"})
        self.assertEqual(api.get_settings(), first)
        self.assertEqual(self.pages.call_count, 2)

    def test_duplicate_concurrent_smoke_never_buys_a_second_request(self):
        started, release = threading.Event(), threading.Event()
        def hold(*args):
            started.set()
            self.assertTrue(release.wait(5))
            return PAGE
        self.pages.side_effect = hold
        result = []
        thread = threading.Thread(target=lambda: result.append(api.smoke_settings({"revision": "initial"})))
        thread.start()
        try:
            self.assertTrue(started.wait(5))
            self.assertFalse(api.get_settings()["verified"])
            with self.assertRaises(api.SettingsConflict):
                api.smoke_settings({"revision": "initial"})
        finally:
            release.set()
            thread.join(timeout=5)
        self.assertTrue(result[0]["verified"])
        self.probe.assert_called_once()

    def test_catalog_is_paginated_and_restricts_endpoint_and_model_family(self):
        self.pages.side_effect = [
            {"models": [row(IMAGE), row("gemini-embedding-001"), row("gemini-3-pro-tts"),
                        row("gemini-3-pro-image", "predict"), row("gemini-4-argon", "embedContent")],
             "nextPageToken": "two"},
            {"models": [row(VISION), row("gemini-4-hydrogen", "interact")]},
        ]
        self.assertEqual(api._catalog("private-fixture"),
                         {"image": [IMAGE], "vision": [VISION, "gemini-4-hydrogen"]})
        self.assertEqual([call.args[1] for call in self.pages.call_args_list], ["", "two"])
        self.pages.side_effect = None
        self.pages.return_value = {"models": [row(VISION)]}
        with self.assertRaises(gemini.GeminiError):
            api.smoke_settings({"revision": "initial"})
        self.assertFalse((self.path / "agents.json").exists())
        self.probe.assert_not_called()

    def test_probe_provider_error_cannot_echo_key_and_request_uses_header_only(self):
        original = type(self)._read_page
        secret = "only-in-headers"
        def fail(req, **kwargs):
            self.assertNotIn(secret, req.full_url)
            self.assertEqual(req.unredirected_hdrs["X-goog-api-key"], secret)
            raise HTTPError(req.full_url, 403, "permission_denied", {},
                            io.BytesIO(json.dumps({"error": {"message": secret}}).encode()))
        with patch.object(api, "urlopen", side_effect=fail), self.assertRaises(gemini.GeminiError) as exc:
            original(secret, "")
        self.assertNotIn(secret, str(exc.exception))
        self.assertIn("403", str(exc.exception))

    _read_page = staticmethod(api._request_page)

    def test_isolated_profile_never_reads_or_writes_legacy_windows_credential(self):
        with (patch.dict(os.environ, {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}),
              patch.object(gemini_credential, "_read_saved_key", side_effect=AssertionError)):
            self.assertFalse(api.get_settings()["configured"])
            with self.assertRaises(ValueError):
                api.smoke_settings({"revision": "initial"})
            self.pages.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Desktop secret protection uses Windows DPAPI")
    def test_reenter_key_repairs_damaged_settings_missing_or_unreadable_protected_secret(self):
        path = self.path / "agents.json"
        for damage in ("invalid_json", "missing_secret", "unreadable_secret"):
            with self.subTest(damage=damage):
                snapshot = api.get_settings()
                api.smoke_settings({"api_key": "previous", "revision": snapshot["revision"]})
                state = json.loads(path.read_bytes())
                if damage == "invalid_json":
                    path.write_bytes(b"{")
                else:
                    state.pop("protected_key")
                    if damage == "unreadable_secret":
                        state["protected_key"] = "Y29ycnVwdA=="
                    path.write_text(json.dumps(state))
                damaged = api.get_settings()
                self.assertFalse(damaged["verified"])
                self.assertFalse(damaged["configured"])
                fixed = api.smoke_settings({"api_key": "fresh", "revision": damaged["revision"]})
                self.assertEqual((fixed["verified"], fixed["source"]), (True, "workbench"))
                self.assertEqual(gemini_credential.gemini_key(), "fresh")

    def test_every_advertised_alias_can_be_routed_to_the_image_adapter(self):
        names = ["nano-banana", "nano-banana-pro-preview", "gemini-nano-banana-2.1"]
        self.pages.return_value = {"models": [*(row(name) for name in names), row(VISION)]}
        result = api.smoke_settings({"revision": "initial"})
        self.assertEqual(set(result["models"]["image"]), set(names))
        for name in names:
            result = api.save_models({"revision": result["revision"], "roles": {**result["roles"], "edit": name}})
            self.assertEqual(model_policy.image_model("edit"), name)
