import base64
import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit.cli import main
from game_edit.replay import review_saved
from game_edit.workflow import publish_path, write_json


def png(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def interaction(block):
    step = {"type": "model_output", "content": [block]}
    return io.BytesIO(json.dumps({"status": "completed", "steps": [step]}).encode())


def review_response(verdict):
    body = {
        "checks": {"intent_match": verdict, "scene_preserved": "pass"},
        "reasons": ["已对比蓝色标记及周围背景。"],
        "annotations": [{"id": "marker", "category": "marker", "box_2d": [250, 500, 750, 750],
                         "attributes": {"color": "blue"}}],
    }
    return interaction({"type": "text", "text": json.dumps(body)})


class JsonPublicationTests(unittest.TestCase):
    def test_completed_case_directory_survives_temporary_windows_reader_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "staged", Path(tmp) / "published"
            source.mkdir()
            (source / "case.json").write_bytes(b"complete")
            locked = PermissionError("temporary sharing lock")
            locked.winerror = 5
            original = Path.rename
            calls = []
            def locked_once(path, dest):
                calls.append(dest)
                if len(calls) == 1:
                    raise locked
                return original(path, dest)
            with patch.object(Path, "rename", locked_once), patch("game_edit.workflow.time.sleep"):
                publish_path(source, target)
            self.assertEqual(calls, [target, target])
            self.assertEqual((target / "case.json").read_bytes(), b"complete")

    def test_transient_windows_reader_lock_retries_only_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "review.json"
            write_json(path, {"stage": "old"})
            replace = Path.replace
            calls = []

            def blocked_once(temporary, target):
                calls.append(temporary)
                if len(calls) == 1:
                    self.assertEqual(json.loads(target.read_bytes()), {"stage": "old"})
                    error = PermissionError("reader holds target")
                    error.winerror = 32
                    raise error
                return replace(temporary, target)

            with patch.object(Path, "replace", blocked_once), patch("game_edit.workflow.time.sleep"):
                write_json(path, {"stage": "complete"})
            self.assertEqual(json.loads(path.read_bytes()), {"stage": "complete"})
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0], calls[1])
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_persistent_publication_failure_keeps_prior_json(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "review.json"
            write_json(path, {"prior": True})
            error = PermissionError("access denied")
            error.winerror = 5
            with patch.object(Path, "replace", side_effect=error), patch("game_edit.workflow.time.sleep"):
                with self.assertRaises(PermissionError):
                    write_json(path, {"prior": False})
            self.assertEqual(json.loads(path.read_bytes()), {"prior": True})
            self.assertEqual(list(path.parent.iterdir()), [path])


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "原图.png"
        image = Image.new("RGB", (40, 20), "gray")
        self.before = png(image)
        self.source.write_bytes(self.before)
        image.paste("blue", (20, 5, 30, 15))
        self.after = png(image)
        self.export = self.root / "导出.png"
        self.intent = "在右边添加一个蓝色方块"
        self.credential = "offline-transport-fixture"
        credentials = patch.dict(os.environ, {
            "RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings"), "GEMINI_API_KEY": self.credential,
        })
        credentials.start()
        self.addCleanup(credentials.stop)
        transport = patch("game_edit.gemini.urlopen")
        self.transport = transport.start()
        self.addCleanup(transport.stop)

    def run_cli(self, image_bytes, second_response, run_name="runs"):
        inline = {"mimeType": "image/png", "data": base64.b64encode(image_bytes).decode("ascii")}
        image_response = io.BytesIO(json.dumps({
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"inlineData": inline}]}}],
        }).encode())
        self.transport.side_effect = [image_response, second_response]
        runs_dir = self.root / run_name
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            code = main(["edit", str(self.source), "--intent", self.intent,
                         "--model", "gemini-test-drawing", "--review-model", "gemini-test-reviewer",
                         "--output", str(self.export), "--runs-dir", str(runs_dir)])
        [run_dir] = list(runs_dir.iterdir())
        return code, run_dir

    @staticmethod
    def load(path):
        return json.loads(path.read_text(encoding="utf-8"))

    def test_two_http_calls_bind_export_annotations_and_review_to_the_same_image(self):
        code, run = self.run_cli(self.after, review_response("pass"))
        self.assertEqual(code, 0)
        edit_req, review_req = [call.args[0] for call in self.transport.call_args_list]
        self.assertEqual(edit_req.full_url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-test-drawing:generateContent")
        self.assertEqual(review_req.full_url, "https://generativelanguage.googleapis.com/v1beta/interactions")
        edit_parts = json.loads(edit_req.data)["contents"][0]["parts"]
        review_body = json.loads(review_req.data)
        self.assertEqual(review_body["model"], "gemini-test-reviewer")
        persisted = (run / "edited.png").read_bytes()
        self.assertEqual(self.export.read_bytes(), persisted)
        self.assertEqual([base64.b64decode(part["inlineData"]["data"]) for part in edit_parts if "inlineData" in part],
                         [self.before])
        self.assertEqual([base64.b64decode(part["data"]) for part in review_body["input"] if part["type"] == "image"],
                         [self.before, persisted])
        for parts in (edit_parts, review_body["input"]):
            self.assertTrue(any(self.intent in part.get("text", "") for part in parts))
        digest = hashlib.sha256(persisted).hexdigest()
        manifest = self.load(run / "run.json")
        review = self.load(run / "review.json")
        labels = self.load(run / "annotations.json")
        self.assertEqual(manifest["stage"], "completed")
        self.assertEqual(manifest["output_sha256"], digest)
        self.assertEqual(review["image_sha256"], digest)
        self.assertEqual(labels["image_sha256"], digest)
        self.assertEqual(labels["review_status"], "pass")
        self.assertEqual(labels["objects"][0]["source"], "vlm_estimate")
        box = labels["objects"][0]["bbox_xyxy"]
        self.assertEqual(box, [20, 5, 30, 15])
        self.assertEqual(review["pixel_checks"]["changed_bbox_xyxy"], box)
        with Image.open(self.export) as image:
            self.assertEqual(image.crop(box).getcolors(), [(100, (0, 0, 255))])
        for path in run.glob("*.json"):
            self.assertNotIn(self.credential, path.read_text(encoding="utf-8"))

    def test_auto_rechecks_existing_run_with_configured_gemini_without_redrawing(self):
        code, run = self.run_cli(self.after, review_response("pass"))
        self.assertEqual(code, 0)
        manifest = self.load(run / "run.json")
        manifest["editor"] = "gpt-image-1"
        (run / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
        originals = {p.name: p.read_bytes() for p in run.iterdir() if p.is_file()}
        self.transport.reset_mock()
        self.transport.side_effect = [review_response("needs_review")]
        with patch.dict(os.environ, {"GEMINI_RECHECK_MODEL": "gemini-test-recheck"}):
            path, status = review_saved(run)
        self.assertEqual(status, "needs_review")
        self.transport.assert_called_once()
        request = self.transport.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/interactions"))
        body = json.loads(request.data)
        self.assertEqual(body["model"], "gemini-test-recheck")
        self.assertEqual([base64.b64decode(p["data"]) for p in body["input"] if p["type"] == "image"],
                         [self.before, originals["edited.png"]])
        saved = self.load(path)
        self.assertEqual((saved["mode"], saved["model"]), ("gemini", "gemini-test-recheck"))
        self.assertEqual(saved["image_sha256"], manifest["output_sha256"])
        self.assertEqual(originals, {p.name: p.read_bytes() for p in run.iterdir() if p.is_file()})

    def test_inconclusive_or_failed_reviews_keep_candidate_without_export(self):
        for name, image, verdict, expected in [
            ("unchanged", self.before, "pass", "needs_review"),
            ("uncertain", self.after, "needs_review", "needs_review"),
            ("rejected", self.after, "fail", "fail"),
        ]:
            with self.subTest(name=name):
                code, run = self.run_cli(image, review_response(verdict), name)
                self.assertEqual(code, 3)
                self.assertFalse(self.export.exists())
                self.assertTrue((run / "edited.png").is_file())
                self.assertEqual(self.load(run / "run.json")["review_status"], expected)
                self.assertEqual(self.load(run / "review.json")["status"], expected)
                self.assertEqual(self.load(run / "annotations.json")["review_status"], expected)

    def test_review_transport_error_keeps_candidate_and_marks_stage_failed(self):
        code, run = self.run_cli(self.after, TimeoutError())
        self.assertEqual(code, 1)
        manifest = self.load(run / "run.json")
        self.assertEqual(manifest["stage"], "failed")
        self.assertEqual(manifest["failed_stage"], "review")
        digest = hashlib.sha256((run / manifest["output"]).read_bytes()).hexdigest()
        self.assertEqual(digest, manifest["output_sha256"])
        self.assertFalse(self.export.exists())
        self.assertFalse((run / "review.json").exists())

    def test_unknown_reviewer_verdict_cannot_publish_an_export(self):
        report = {"status": "approved", "source": "extension", "reasons": ["ok"], "annotations": []}
        with patch("game_edit.cli.review_edit", return_value=report):
            code, run = self.run_cli(self.after, None)
        self.assertEqual(code, 1)
        self.assertEqual(self.load(run / "run.json")["failed_stage"], "review")
        self.assertFalse((run / "annotations.json").exists())
        self.assertFalse(self.export.exists())
