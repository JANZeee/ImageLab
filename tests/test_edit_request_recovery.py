import base64
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from game_edit import lab
from game_edit.catalog import Catalog
from game_edit.gemini import GeminiError


def png(color):
    buffer = BytesIO()
    Image.new("RGB", (20, 16), color).save(buffer, format="PNG")
    return buffer.getvalue()


class EditRequestRecoveryTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf8")
        self.catalog = Catalog(root, root / "runs")
        self.enterContext(patch.dict("os.environ", {"RAZERIMAGELAB_SETTINGS_DIR": str(root / "settings")}))
        self.key = self.enterContext(patch.object(lab, "api_key", return_value="fixture"))
        self.output = png("gold")
        self.draw = self.enterContext(patch.object(lab, "edit_image", return_value=self.output))
        self.review = self.enterContext(patch.object(lab, "review_edit", return_value={
            "status": "pass", "reasons": ["fixture"], "annotations": [], "source": "fixture",
        }))
        self.server = self.enterContext(lab.LabServer(0, self.catalog))
        worker = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(self.server.shutdown)
        self.upload = "data:image/png;base64," + base64.b64encode(png("navy")).decode()
        self.payload = {"frame": "upload", "source_image": self.upload,
                        "instruction": "Move the crate to the left", "request_id": "trial-id"}

    def post(self, payload, pack=None):
        url = f"http://127.0.0.1:{self.server.server_port}/api/edits/gemini"
        if pack:
            url += "?pack=" + pack
        req = Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=8) as response:
                return response.status, json.load(response)
        except HTTPError as exc:
            with exc:
                return exc.code, json.load(exc)

    def test_concurrent_submissions_then_lost_reply_replay_one_published_version(self):
        entered, release = threading.Event(), threading.Event()

        def blocked_draw(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(5))
            return self.output

        self.draw.side_effect = blocked_draw
        with ThreadPoolExecutor(max_workers=1) as executor:
            first = executor.submit(self.post, self.payload)
            try:
                self.assertTrue(entered.wait(5))
                status, error = self.post(self.payload)
                self.assertEqual(status, 409)
                self.assertNotEqual(error.get("code"), "edit_attempt_closed")
                self.assertEqual(self.draw.call_count, 1)
            finally:
                release.set()
            created_status, created = first.result(timeout=8)
        self.assertEqual(created_status, 201)
        # The browser never observed the original reply. The image must still be
        # recoverable even if credentials have since been removed.
        self.key.return_value = ""
        repeated_status, repeated = self.post(self.payload)
        self.assertEqual(repeated_status, 201)
        self.assertEqual(repeated["case"]["id"], created["case"]["id"])
        self.assertEqual(repeated["case"]["after_sha256"], created["case"]["after_sha256"])
        self.assertEqual(len(list(self.catalog.imports.glob("*/case.json"))), 1)
        self.draw.assert_called_once()
        self.review.assert_called_once()

    def test_recover_after_model_output_and_before_case_publication(self):
        with patch.object(lab, "_publish_edit", side_effect=OSError("temporary publication failure")):
            self.assertEqual(self.post(self.payload)[0], 500)
        self.assertFalse(list(self.catalog.imports.glob("*/case.json")))
        self.key.return_value = ""
        status, result = self.post(self.payload)
        self.assertEqual(status, 201)
        case = self.catalog.get(result["case"]["id"])
        self.assertEqual(case.asset("after").read_bytes(), self.output)
        self.assertEqual(case.data["review_status"], "pass")
        self.draw.assert_called_once()
        self.review.assert_called_once()

    def test_partial_review_failure_publishes_saved_image_and_reuses_it(self):
        self.review.side_effect = GeminiError("fixture review timed out")
        status, result = self.post(self.payload)
        self.assertEqual(status, 201)
        case = result["case"]
        self.assertEqual(case["review_status"], "error")
        self.assertEqual(self.catalog.get(case["id"]).asset("after").read_bytes(), self.output)
        self.assertEqual(self.post(self.payload)[1]["case"]["id"], case["id"])
        self.draw.assert_called_once()
        self.review.assert_called_once()

    def test_recovery_rejects_a_modified_image_before_publication(self):
        with patch.object(lab, "_publish_edit", side_effect=OSError("publication failed")):
            self.assertEqual(self.post(self.payload)[0], 500)
        generated, = self.catalog.runs.glob("*/edited.png")
        generated.write_bytes(png("red"))
        status, _ = self.post(self.payload)
        self.assertEqual(status, 409)
        self.assertFalse(list(self.catalog.imports.glob("*/case.json")))
        self.draw.assert_called_once()

    def test_recover_an_interrupted_review_without_submitting_it_again(self):
        self.review.side_effect = RuntimeError("unexpected review crash")
        status, _ = self.post(self.payload)
        self.assertGreaterEqual(status, 400)
        self.assertFalse(list(self.catalog.imports.glob("*/case.json")))
        self.key.return_value = ""
        status, result = self.post(self.payload)
        self.assertEqual(status, 201)
        self.assertEqual(result["case"]["review_status"], "error")
        self.assertEqual(self.catalog.get(result["case"]["id"]).asset("after").read_bytes(), self.output)
        self.draw.assert_called_once()
        self.review.assert_called_once()

    def test_terminal_failure_without_an_image_requires_a_new_explicit_attempt(self):
        self.draw.side_effect = [GeminiError("fixture draw failed"), self.output]
        for _ in range(2):
            status, error = self.post(self.payload)
            self.assertEqual((status, error.get("code")), (409, "edit_attempt_closed"))
        self.draw.assert_called_once()
        self.review.assert_not_called()
        status, _ = self.post({**self.payload, "request_id": "new-user-submission"})
        self.assertEqual(status, 201)
        self.assertEqual(self.draw.call_count, 2)

    def test_request_binds_source_instruction_and_annotation_choice(self):
        self.assertEqual(self.post(self.payload)[0], 201)
        other_image = "data:image/png;base64," + base64.b64encode(png("red")).decode()
        for change in ({"instruction": "move right"}, {"source_image": other_image}, {"annotate_people": True}):
            with self.subTest(change=list(change)):
                status, error = self.post({**self.payload, **change})
                self.assertEqual(status, 409)
                self.assertNotEqual(error.get("code"), "edit_attempt_closed")
        self.draw.assert_called_once()

    def test_repeated_tokens_are_isolated_between_catalog_packs(self):
        pack = self.catalog.dataset / "packs" / "fixture"
        pack.mkdir(parents=True)
        (pack / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf8")
        status, base = self.post(self.payload)
        self.assertEqual(status, 201)
        other_status, other = self.post(self.payload, "fixture")
        self.assertEqual(other_status, 201)
        self.assertNotEqual(base["case"]["id"], other["case"]["id"])
        self.assertEqual(self.post(self.payload)[1]["case"]["id"], base["case"]["id"])
        self.assertEqual(self.post(self.payload, "fixture")[1]["case"]["id"], other["case"]["id"])
        self.assertEqual(self.draw.call_count, 2)

    def test_unkeyed_legacy_caller_can_intentionally_create_new_versions(self):
        request = {k: v for k, v in self.payload.items() if k != "request_id"}
        first_status, first = self.post(request)
        second_status, second = self.post(request)
        self.assertEqual((first_status, second_status), (201, 201))
        self.assertNotEqual(first["case"]["id"], second["case"]["id"])
        self.assertEqual(self.draw.call_count, 2)
