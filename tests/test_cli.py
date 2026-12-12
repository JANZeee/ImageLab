import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit.cli import main
from game_edit.gemini import GeminiError


def image_bytes(image_format, color):
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), color=color).save(buffer, format=image_format)
    return buffer.getvalue()


class EditCommandTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.source = self.directory / "赛道.png"
        self.source.write_bytes(image_bytes("PNG", "green"))
        self.output = self.directory / "编辑结果.png"
        self.intent = "把左边的赛车改成蓝色"
        self.enterContext(patch.dict(os.environ, {
            "RAZERIMAGELAB_SETTINGS_DIR": str(self.directory / "settings"),
            "GEMINI_API_KEY": "test-key", "GEMINI_IMAGE_MODEL": "gemini-image-fixture",
            "GEMINI_REVIEW_MODEL": "gemini-review-fixture",
        }))
        self.edit_image = self.enterContext(patch("game_edit.cli.edit_image"))
        self.reviewer = self.enterContext(patch("game_edit.cli.review_edit", return_value={
            "status": "pass", "source": "vlm_estimate", "reasons": ["fixture"], "annotations": [],
        }))
        self.stderr = io.StringIO()

    def run_edit(self, *options, legacy=True):
        arguments = [
            str(self.source), "--intent", self.intent, "--output", str(self.output),
            "--runs-dir", str(self.directory / "runs"),
            *options,
        ]
        if not legacy:
            arguments.insert(0, "edit")
        with redirect_stdout(io.StringIO()), redirect_stderr(self.stderr):
            return main(arguments)

    def test_edits_supported_formats_with_instruction_and_saves_actual_png(self):
        model_output = image_bytes("JPEG", "blue")

        def check_request(image_bytes, mime_type, instruction, *, api_key, model):
            self.assertIn(self.intent, instruction)
            self.assertEqual(mime_type, expected_mime)
            self.assertEqual(api_key, "test-key")
            self.assertEqual(model, "gemini-test-image")
            with Image.open(io.BytesIO(image_bytes)) as uploaded:
                self.assertEqual(uploaded.format, file_format)
                self.assertEqual(uploaded.size, (32, 24))
            return model_output

        self.edit_image.side_effect = check_request
        for file_format, expected_mime in (
            ("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")
        ):
            with self.subTest(file_format=file_format):
                self.source = self.directory / f"原图.{file_format.lower()}"
                self.output = self.directory / f"{file_format}-结果.png"
                original = image_bytes(file_format, "green")
                self.source.write_bytes(original)
                self.assertEqual(self.run_edit("--model", "gemini-test-image"), 0)
                self.assertEqual(self.source.read_bytes(), original)
                with (
                    Image.open(self.output) as result,
                    Image.open(io.BytesIO(model_output)) as expected,
                ):
                    self.assertEqual(result.format, "PNG")
                    self.assertEqual(result.size, expected.size)
                    self.assertEqual(
                        result.convert("RGB").tobytes(), expected.convert("RGB").tobytes()
                    )
        self.assertEqual(self.edit_image.call_count, 3)

    def test_default_editor_and_reviewer_persist_actual_gemini_models(self):
        expected = image_bytes("PNG", "blue")
        self.edit_image.return_value = expected
        self.assertEqual(self.run_edit(legacy=False), 0)
        self.edit_image.assert_called_once_with(
            self.source.read_bytes(), "image/png", self.intent,
            api_key="test-key", model="gemini-image-fixture",
        )
        self.reviewer.assert_called_once_with(
            self.source.read_bytes(), "image/png", expected, self.intent,
            api_key="test-key", model="gemini-review-fixture",
        )
        [run] = (self.directory / "runs").iterdir()
        manifest = json.loads((run / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["editor"], "gemini-image-fixture")
        self.assertEqual(manifest["reviewer"], "gemini-review-fixture")
        self.assertEqual(manifest["review_status"], "pass")
        self.assertFalse(manifest["pixel_checks"]["pixels_identical"])
        self.assertEqual(self.output.read_bytes(), (run / "edited.png").read_bytes())

    def test_cli_models_override_environment_for_both_stages(self):
        self.edit_image.return_value = image_bytes("PNG", "blue")
        self.assertEqual(self.run_edit("--provider", "gemini", "--model", "gemini-cli-image",
                                       "--review-model", "gemini-cli-review"), 0)
        self.assertEqual(self.edit_image.call_args.kwargs["model"], "gemini-cli-image")
        self.assertEqual(self.reviewer.call_args.kwargs["model"], "gemini-cli-review")

    def test_edit_role_takes_precedence_over_shared_image_override(self):
        self.edit_image.return_value = image_bytes("PNG", "blue")
        with patch.dict(os.environ, {"GEMINI_EDIT_MODEL": "gemini-dedicated-editor"}):
            self.assertEqual(self.run_edit(), 0)
        self.assertEqual(self.edit_image.call_args.kwargs["model"], "gemini-dedicated-editor")

    def test_other_providers_are_rejected_before_edit(self):
        for provider in ("openai", "ollama", "local"):
            with self.subTest(provider=provider), self.assertRaises(SystemExit) as exit_code:
                self.run_edit("--provider", provider)
            self.assertEqual(exit_code.exception.code, 2)
        self.edit_image.assert_not_called()
        self.reviewer.assert_not_called()
        self.assertFalse((self.directory / "runs").exists())

    def test_invalid_model_ids_from_flags_and_configuration_fail_before_editing(self):
        for setting, flag in (("GEMINI_IMAGE_MODEL", "--model"), ("GEMINI_REVIEW_MODEL", "--review-model")):
            with self.subTest(setting=setting), patch.dict(os.environ, {setting: "gpt-model"}):
                self.assertEqual(self.run_edit(), 1)
            with self.subTest(flag=flag):
                self.assertEqual(self.run_edit(flag, "qwen-model"), 1)
        self.edit_image.assert_not_called()
        self.reviewer.assert_not_called()
        self.assertFalse((self.directory / "runs").exists())

    def test_invalid_source_is_rejected_before_calling_model(self):
        self.source.write_bytes(b"this is not an image")
        self.assertEqual(self.run_edit(), 1)
        self.edit_image.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_blank_instruction_is_rejected_before_calling_model(self):
        self.intent = "   "
        self.assertEqual(self.run_edit(), 1)
        self.edit_image.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_existing_file_or_source_cannot_be_overwritten(self):
        self.output.write_bytes(b"existing result")
        for destination in (self.output, self.source):
            with self.subTest(destination=destination):
                original = destination.read_bytes()
                self.output = destination
                self.assertEqual(self.run_edit(), 1)
                self.assertEqual(destination.read_bytes(), original)
        self.edit_image.assert_not_called()

    def test_corrupt_model_output_is_not_published(self):
        self.edit_image.return_value = b"not a decodable model image"
        original = self.source.read_bytes()
        self.assertEqual(self.run_edit(), 1)
        self.assertTrue(self.stderr.getvalue().strip())
        self.assertFalse(self.output.exists())
        self.assertEqual(self.source.read_bytes(), original)

    def test_result_created_during_request_is_preserved(self):
        def finish_request(*args, **kwargs):
            self.output.write_bytes(b"another editor's result")
            return image_bytes("PNG", "blue")

        self.edit_image.side_effect = finish_request
        self.assertEqual(self.run_edit(), 1)
        self.assertEqual(self.output.read_bytes(), b"another editor's result")

    def test_model_failure_does_not_create_output(self):
        self.edit_image.side_effect = GeminiError("request failed")
        self.assertEqual(self.run_edit(), 1)
        self.assertTrue(self.stderr.getvalue().strip())
        self.assertFalse(self.output.exists())

    def test_missing_credentials_do_not_invoke_model(self):
        with (patch.dict(os.environ, {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}),
              patch("game_edit.gemini_credential._read_saved_key", return_value="")):
            self.assertEqual(self.run_edit(), 1)
        self.edit_image.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_module_entry_point_lists_edit_arguments(self):
        result = subprocess.run(
            [sys.executable, "-m", "game_edit", "--help"],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"--intent", result.stdout)
        self.assertIn(b"--output", result.stdout)
