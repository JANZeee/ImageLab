import ctypes
import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import Mock, patch

from game_edit import gemini_credential as credential


class GeminiCredentialTests(unittest.TestCase):
    def test_environment_precedence_and_shared_saved_fallback(self):
        from game_edit import case_review, cli, lab, model_policy, replay, scene_generation

        readers = (model_policy.gemini_key, cli.gemini_key, replay.gemini_key, lab.api_key,
                   scene_generation.gemini_key, case_review.gemini_key)
        with (patch.object(credential.settings_store, "read", return_value={}),
              patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": ""}),
              patch.object(credential, "_read_saved_key", return_value="saved-fixture") as saved):
            for primary, secondary, expected in (
                (" first ", "second", "first"), (" ", " second ", "second"), ("", "", "saved-fixture"),
            ):
                with patch.dict(os.environ, {"GEMINI_API_KEY": primary, "GOOGLE_API_KEY": secondary}):
                    for reader in readers:
                        self.assertEqual(reader(), expected)
                    if expected != "saved-fixture":
                        saved.assert_not_called()
            self.assertEqual(saved.call_count, len(readers))

    @patch.object(sys, "platform", "win32")
    def test_unavailable_vault_and_missing_or_denied_entry(self):
        with patch.object(credential, "_wincred", side_effect=OSError):
            self.assertEqual(credential._read_saved_key(), "")
        api = Mock()
        api.CredReadW.return_value = False
        with patch.object(credential, "_wincred", return_value=api):
            self.assertEqual(credential._read_saved_key(), "")
        api.CredReadW.assert_called_once()
        api.CredFree.assert_not_called()

    @patch.object(sys, "platform", "win32")
    def test_writes_generic_local_machine_record_and_verifies_against_vault(self):
        api = Mock()
        records = []

        def write(pointer, flags):
            record = ctypes.cast(pointer, ctypes.POINTER(credential._Credential)).contents
            records.append(ctypes.string_at(record.CredentialBlob, record.CredentialBlobSize))
            self.assertEqual((record.Type, record.TargetName, record.Persist, flags),
                             (1, "RAZERImageLab/GeminiAPIKey", 2, 0))
            return True

        api.CredWriteW.side_effect = write
        with (patch.object(credential, "_wincred", return_value=api),
              patch.object(credential, "_read_saved_key", return_value="offline-fixture") as verify,
              patch.dict(os.environ, {"GEMINI_API_KEY": "override"})):
            credential.save_gemini_key("offline-fixture")
            verify.assert_called_once_with()
            verify.return_value = "different"
            with self.assertRaises(OSError):
                credential.save_gemini_key("offline-fixture")
        self.assertEqual(records, ["offline-fixture".encode("utf-16-le")] * 2)

    @patch.object(sys, "platform", "win32")
    def test_reads_exact_blob_and_releases_native_record_even_on_bad_encoding(self):
        api = Mock()
        for raw, expected in ((b"x\x00y\x00", "xy"), (b"x", ""), (b"", "")):
            blob = ctypes.create_string_buffer(raw)
            record = credential._Credential(CredentialBlob=ctypes.addressof(blob), CredentialBlobSize=len(raw))

            def read(name, record_type, flags, output):
                self.assertEqual((name, record_type, flags), ("RAZERImageLab/GeminiAPIKey", 1, 0))
                ctypes.cast(output, ctypes.POINTER(ctypes.POINTER(credential._Credential)))[0] = ctypes.pointer(record)
                return True

            api.CredReadW.side_effect = read
            with patch.object(credential, "_wincred", return_value=api):
                self.assertEqual(credential._read_saved_key(), expected)
            api.CredFree.assert_called_once()
            api.reset_mock()

    def test_terminal_reports_outcome_only(self):
        for error, outcome in ((None, 0), (OSError("offline-fixture"), 1)):
            output = io.StringIO()
            with (patch.object(sys, "platform", "win32"), patch.object(sys.stdin, "isatty", return_value=True),
                  patch.object(credential.getpass, "getpass", return_value="offline-fixture"),
                  patch.object(credential, "save_gemini_key", side_effect=error) as save,
                  redirect_stdout(output), redirect_stderr(output)):
                self.assertEqual(credential.main(), outcome)
                save.assert_called_once_with("offline-fixture")
            self.assertNotIn("offline-fixture", output.getvalue())

    def test_refuses_redirected_input_without_reading_key(self):
        with (patch.object(sys, "platform", "win32"), patch.object(sys.stdin, "isatty", return_value=False),
              patch.object(credential.getpass, "getpass") as prompt, redirect_stderr(io.StringIO())):
            self.assertEqual(credential.main(), 1)
            prompt.assert_not_called()

    @patch.object(sys, "platform", "win32")
    def test_write_failure_does_not_verify_or_expose_input(self):
        api = Mock()
        api.CredWriteW.return_value = False
        with (patch.object(credential, "_wincred", return_value=api),
              patch.object(credential, "_read_saved_key") as read):
            with self.assertRaises(OSError) as failure:
                credential.save_gemini_key("offline-fixture")
            self.assertNotIn("offline-fixture", str(failure.exception))
            read.assert_not_called()
            for invalid in ("", "a\nb", "x" * 1281):
                with self.assertRaises(ValueError):
                    credential.save_gemini_key(invalid)
            api.CredWriteW.assert_called_once()
