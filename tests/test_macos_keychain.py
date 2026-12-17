"""macOS credential behavior, always using an in-memory Security.framework double."""

import ctypes as ct
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from game_edit import agent_settings as api
from game_edit import gemini_credential as cli
from game_edit import macos_keychain as vault
from game_edit import model_policy, settings_store


@unittest.skipUnless(sys.platform == "darwin" and os.getenv("GITHUB_ACTIONS") == "true"
                     and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
                     "Only create a throwaway item on an ephemeral macOS runner")
class HostedKeychainRoundTrip(unittest.TestCase):
    def test_native_save_read_and_delete(self):
        from secrets import token_hex
        namespace = "ImageLab CI " + token_hex(16)
        account, value = token_hex(12), token_hex(32)
        vault.put(namespace, account, value)
        try:
            self.assertTrue(vault.get(namespace, account) == value)
        finally:
            vault.delete(namespace, account)
        self.assertEqual(vault.get(namespace, account), "")


class SecurityFrameworkTests(unittest.TestCase):
    def setUp(self):
        self.cf, self.sec = Mock(), Mock()
        self.enterContext(patch.object(vault, "_frameworks", return_value=(self.cf, self.sec)))
        self.enterContext(patch.object(ct.c_void_p, "in_dll", return_value=ct.c_void_p(1)))
        self.enterContext(patch.object(ct.c_char, "in_dll", return_value=ct.c_char()))
        self.cf.CFStringCreateWithCString.return_value = 2
        self.cf.CFDataCreate.return_value = 3
        self.cf.CFDictionaryCreate.return_value = 4

    def test_read_and_release_generic_password(self):
        raw = ct.create_string_buffer(b"fixture")

        def copy(query, output):
            ct.cast(output, ct.POINTER(ct.c_void_p))[0] = 5
            return 0

        self.sec.SecItemCopyMatching.side_effect = copy
        self.cf.CFDataGetLength.return_value = 7
        self.cf.CFDataGetBytePtr.return_value = ct.addressof(raw)
        self.assertEqual(vault.get("service", "account"), "fixture")
        self.assertEqual(self.cf.CFRelease.call_count, 4)
        self.sec.SecItemCopyMatching.side_effect = None
        self.sec.SecItemCopyMatching.return_value = vault.NOT_FOUND
        self.assertEqual(vault.get("service", "account"), "")

    def test_duplicate_add_never_overwrites_an_unrelated_entry_and_buffer_is_wiped(self):
        self.sec.SecItemAdd.return_value = vault.DUPLICATE
        with self.assertRaises(OSError) as failure:
            vault.put("service", "account", "fixture")
        self.assertNotIn("fixture", str(failure.exception))
        self.sec.SecItemUpdate.assert_not_called()
        self.assertEqual(self.cf.CFDataCreate.call_args.args[1].raw, bytes(8))
        self.sec.SecItemUpdate.return_value = 0
        vault.put("service", "account", "replacement", replace=True)
        self.sec.SecItemUpdate.assert_called_once()
        self.sec.SecItemDelete.return_value = vault.NOT_FOUND
        vault.delete("service", "account")
        self.sec.SecItemDelete.return_value = -25293
        with self.assertRaises(OSError):
            vault.delete("service", "account")


class MacKeychainTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.records = {}
        self.enterContext(patch.object(sys, "platform", "darwin"))
        self.enterContext(patch.dict(os.environ, {
            settings_store.SETTINGS_DIR_ENV: str(self.root), "GEMINI_API_KEY": "", "GOOGLE_API_KEY": "",
            "OPENAI_API_KEY": "", "DEEPSEEK_API_KEY": "", "IMAGELAB_API_KEY": "",
        }))
        self.enterContext(patch.object(vault, "_item", side_effect=self._item))
        self.enterContext(patch.object(api, "_verify", side_effect=self._verify))

    def _item(self, action, namespace, account, key=None):
        address = namespace, account
        if action == "get":
            return self.records.get(address, "")
        if action == "delete":
            self.records.pop(address, None)
            return
        if action == "add":
            self.assertNotIn(address, self.records)
        else:
            self.assertEqual(action, "replace")
        self.records[address] = key

    @staticmethod
    def _verify(provider, key, data):
        if provider == "gemini":
            return {"models": {"vision": ["gemini-3.1-flash-lite"], "image": ["gemini-3.1-flash-image"]},
                    "probe_model": "gemini-3.1-flash-lite"}
        return {"base_url": "https://api.openai.com/v1",
                "models": {"vision": ["openai:gpt-4.1-mini"], "image": ["openai:gpt-image-2"]},
                "probe_model": "gpt-4.1-mini"}

    def enroll(self, key, provider="gemini"):
        return api.smoke_settings({"provider": provider, "api_key": key, "revision": api.get_settings()["revision"]})

    def test_providers_share_no_credentials_or_plaintext(self):
        self.assertEqual(settings_store.directory(), self.root.resolve())
        first = self.enroll("gemini-fixture")
        public = self.enroll("second-fixture", "openai")
        self.assertTrue(first["verified"] and public["verified"])
        self.assertEqual(len(self.records), 2)
        state = settings_store.read()
        self.assertEqual(state["version"], 2)
        self.assertNotIn("-fixture", json.dumps([state, public]))
        self.assertNotIn("keychain:v1:", json.dumps(public))
        self.assertEqual(cli.gemini_key(), "gemini-fixture")
        self.assertEqual(model_policy.model_key("openai:gpt-4.1-mini"), "second-fixture")
        self.enroll("", "openai")
        self.assertEqual(len(self.records), 2)

    def test_rotation_preserves_running_job_and_rollback(self):
        self.enroll("first-fixture")
        with api.runtime_snapshot():
            second = self.enroll("second-fixture")
            self.assertEqual(len(self.records), 2)
            self.assertEqual(cli.gemini_key(), "first-fixture")
        self.assertEqual(list(self.records.values()), ["second-fixture"])
        with patch.object(settings_store, "write", side_effect=OSError), self.assertRaises(OSError):
            self.enroll("disk-error-fixture")
        self.assertEqual(api.get_settings(), second)
        self.assertEqual(list(self.records.values()), ["second-fixture"])
        self.assertEqual(cli.gemini_key(), "second-fixture")

    def test_missing_or_denied_key_does_not_fall_back_to_another_account(self):
        self.enroll("first-fixture")
        original = settings_store.read()["protected_key"]
        with patch.dict(os.environ, {settings_store.SETTINGS_DIR_ENV: str(self.root / "isolated")}):
            with self.assertRaises(OSError):
                settings_store.unseal(original)
        with patch.object(vault, "get", side_effect=OSError), self.assertRaises(OSError):
            self.enroll("bad-fixture")
        self.assertEqual(list(self.records.values()), ["first-fixture"])
        self.records.clear()
        with patch.dict(os.environ, {"GEMINI_API_KEY": "different-account"}):
            self.assertFalse(api.get_settings()["configured"])
            with self.assertRaises(OSError):
                cli.gemini_key()
        self.assertTrue(self.enroll("repaired-fixture")["verified"])

    def test_cli_enrollment_and_isolation(self):
        output = io.StringIO()
        with (patch.object(sys.stdin, "isatty", return_value=True),
              patch.object(cli.getpass, "getpass", return_value="cli-fixture"),
              redirect_stdout(output)):
            self.assertEqual(cli.main(), 0)
        self.assertNotIn("cli-fixture", output.getvalue())
        self.assertEqual(cli.resolve_key({}), ("", "none"))
        with patch.dict(os.environ, {settings_store.SETTINGS_DIR_ENV: ""}):
            self.assertEqual(cli.resolve_key({}), ("cli-fixture", "keychain"))
            cli.save_gemini_key("new-fixture")
            self.assertEqual(cli.resolve_key({}), ("new-fixture", "keychain"))
            self.assertEqual(len(self.records), 1)
            with patch.dict(os.environ, {"GEMINI_API_KEY": "env-fixture"}):
                self.assertEqual(cli.resolve_key({}), ("env-fixture", "environment"))

    def test_invalid_reference_never_reads_cli_or_arbitrary_accounts(self):
        with patch.object(vault, "get", side_effect=AssertionError):
            for value in ("keychain:v1:GeminiAPIKey", "../secret", "Y29ycnVwdA==", None):
                with self.subTest(value=value), self.assertRaises(OSError):
                    settings_store.unseal(value)

    def test_linux_rejects_ui_secret_storage_and_preserves_environment_access(self):
        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, {"GEMINI_API_KEY": "fixture"}):
            with self.assertRaises(OSError):
                settings_store.seal("fixture")
            self.assertEqual(cli.resolve_key({}), ("fixture", "environment"))
        self.assertFalse(self.records)
