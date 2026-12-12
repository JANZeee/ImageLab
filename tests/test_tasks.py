import base64
import errno
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import tasks
from game_edit.catalog import Catalog, RevisionConflict, timestamp_title
from game_edit.gemini import GeminiError
from game_edit.lab import LabServer


def frame(color):
    stream = BytesIO()
    Image.new("RGB", (64, 48), color).save(stream, "PNG")
    return stream.getvalue()


class TaskTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch("game_edit.hud_reader.read_hud", return_value={"screen_type": "unknown", "regions": [], "fields": []}))
        self.root = Path(temp)
        self.enterContext(patch.dict("os.environ", {"RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings")}))
        for folder in (self.root, self.root / "packs" / "other"):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
        self.catalog = Catalog(self.root, self.root / "runs")
        self.server = LabServer(0, self.catalog)
        self.addCleanup(self.server.server_close)
        self.worker = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.015})
        self.worker.start()
        self.addCleanup(self.worker.join, 3)
        self.addCleanup(self.server.shutdown)
        self.image = frame("navy")
        self.upload = {"title": "Arena", "source_image": "data:image/png;base64," + base64.b64encode(self.image).decode()}

    def request(self, path, data=None, expected=200):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            conn.request("GET" if data is None else "POST", path,
                         body=json.dumps(data).encode() if data is not None else None,
                         headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            result = json.loads(response.read())
            self.assertEqual(response.status, expected, result)
            return result
        finally:
            conn.close()

    def test_full_disk_explains_unsaved_task_and_allows_retry(self):
        payload = {"request_id": "disk-retry"}
        with patch("game_edit.tasks.publish_bytes", side_effect=OSError(errno.ENOSPC, "disk full")):
            result = self.request("/api/tasks", payload, expected=507)
        self.assertIn("空间不足", result["error"])
        self.assertEqual(self.request("/api/tasks")["tasks"], [])
        self.assertEqual(self.request("/api/tasks", payload, expected=201)["task"]["status"], "draft")

    def test_reference_preview_and_manual_override_in_task_retries(self):
        task = self.request("/api/tasks", {"request_id": "manual-reference"}, 201)["task"]
        preview = self.request("/api/generations/reference-preview", {"prompt": "PUBG PC field"})
        self.assertEqual(preview["selection"]["status"], "no_match")
        self.assertNotIn("preview_url", preview)
        payload = {"task_id": task["id"], "prompt": "PUBG PC field", "request_id": "task-start",
                   "reference": {"frame": "upload", "source_image": self.upload["source_image"]}}
        with (patch("game_edit.scene_generation.gemini_key", return_value="fixture"),
              patch("game_edit.gemini.generate_from_reference_with_details", return_value=(self.image, {})) as draw,
              patch("game_edit.case_review.review_edit", return_value={"status": "pass", "reasons": [], "annotations": []})):
            first = self.request("/api/generations", {**payload, "reference_policy": "auto"}, 201)["case"]
            self.assertEqual(first["generation"]["reference_selection"]["policy"], "manual")
            self.assertEqual(first["generation"]["reference"]["frame"], "upload")
            replay = self.request("/api/generations", payload, 201)["case"]
            self.assertEqual(replay["id"], first["id"])
            draw.assert_called_once()

    def test_project_name_is_stable_for_draft_upload_and_legacy_generation(self):
        draft = tasks.create(self.catalog, {"request_id":"unnamed-upload", "title":" "})
        stamp = timestamp_title(draft["created_at"])
        self.assertEqual(draft["title"], stamp)
        self.request("/api/screenshots", {**self.upload, "title":"", "task_id":draft["id"]}, 201)
        self.assertEqual(tasks.get(self.catalog, draft["id"])["title"], stamp)

        prompt = "A long game prompt. " * 10
        for key, marker, expected in (("legacy", {}, None), ("explicit", {"title_source":"user"}, prompt.strip()[:80].strip())):
            task = tasks.create(self.catalog, {"request_id":key})
            case = self.catalog.save(self.image,self.image,{"title":prompt.strip()[:80].strip(), **marker,
                "source_kind":"generated_scene","generation":{"prompt":prompt}},case_id="local-"+task["id"][5:])
            self.assertEqual(case["generation"]["prompt"], prompt)
            self.assertEqual(tasks.get(self.catalog, task["id"])["title"], expected or timestamp_title(task["created_at"]))
            self.assertEqual(case["title"], expected or timestamp_title(case["created_at"]))

    def test_upload_retry_and_all_branches_survive_restart(self):
        self.assertEqual(self.request("/api/tasks")["tasks"], [])
        task = self.request("/api/tasks", {"request_id": "draft-1"}, 201)["task"]
        self.assertEqual(task["status"], "draft")
        tid = task["id"]
        self.assertEqual(self.request("/api/tasks", {"request_id": "draft-1"}, 201)["task"], task)
        self.request("/api/tasks", {"request_id": "draft-1", "title": "new"}, 409)
        self.request(f"/api/tasks/{tid}?pack=other", expected=404)
        self.request("/api/screenshots", {**self.upload, "task_id": None}, 400)
        self.request("/api/screenshots?pack=other", {**self.upload, "task_id": tid}, 404)
        result = self.request("/api/screenshots", {**self.upload, "task_id": tid}, 201)
        original = result["case"]["id"]
        self.assertEqual(result["task"]["title"], "Arena")
        self.assertEqual(self.request("/api/screenshots", {**self.upload, "task_id": tid}, 201)["case"]["id"], original)
        self.request("/api/screenshots", {**self.upload, "title": "Different input", "task_id": tid}, 409)
        hud = {"frame": "after", "x": 1, "y": 2, "width": 15, "hp": 60}
        left = self.request("/api/edits/hud", {**hud, "case_id": original}, 201)["case"]["id"]
        right = self.request("/api/edits/hud", {**hud, "case_id": original, "hp": 45}, 201)["case"]["id"]
        last = self.request("/api/edits/hud", {**hud, "case_id": left, "x": 30}, 201)["case"]["id"]
        self.request("/api/screenshots", self.upload, 201)
        reopened = Catalog(self.root, self.root / "runs")
        restored = tasks.get(reopened, tid)
        self.assertEqual(restored["case_ids"], [original, left, right, last])
        self.assertEqual(restored["latest_case_id"], last)
        self.assertEqual(self.request("/api/tasks")["tasks"], [restored])
        self.assertEqual(self.request("/api/tasks?pack=other")["tasks"], [])

    def test_concurrent_first_inputs_allow_one_generation_and_no_orphan(self):
        task = self.request("/api/tasks", {"request_id": "draft-2", "title": "Race"}, 201)["task"]
        started, finished = threading.Event(), threading.Event()
        def generate(*args, **kwargs):
            started.set()
            self.assertTrue(finished.wait(7))
            return self.image

        payload = {"task_id": task["id"], "prompt": "A navy arena", "request_id": "first-image"}
        with (patch("game_edit.scene_generation.gemini_key", return_value="fixture"),
              patch("game_edit.gemini.generate_image", side_effect=generate) as model,
              patch("game_edit.case_review.review_edit", return_value={"status": "pass", "reasons": [], "annotations": []}),
              ThreadPoolExecutor(1) as executor):
            first = executor.submit(self.request, "/api/generations", payload, 201)
            try:
                self.assertTrue(started.wait(5))
                self.request("/api/screenshots", {**self.upload, "task_id": task["id"]}, 409)
                self.assertEqual(self.request("/api/tasks")["tasks"][0]["status"], "draft")
            finally:
                finished.set()
            result = first.result()
            self.assertEqual(result["task"]["title"], "Race")
            retry = self.request("/api/generations", payload, 201)
            self.assertEqual(retry["case"]["id"], result["case"]["id"])
            self.assertEqual(self.request("/api/tasks/" + task["id"])["task"], result["task"])
            self.assertEqual(len(self.catalog.entries()), 1)
            model.assert_called_once()

    def test_unusable_start_leaves_recoverable_draft(self):
        draft = tasks.create(self.catalog, {"request_id": "retry"})
        with self.assertRaises(ValueError):
            tasks.start(self.catalog, draft["id"], "/api/screenshots", {**self.upload, "source_image": ""},
                        self.catalog.import_screenshot)
        self.assertEqual(tasks.get(self.catalog, draft["id"]), draft)
        with self.assertRaises(ValueError):
            tasks.create(self.catalog, {"request_id": "../invalid"})
        with self.assertRaises(RevisionConflict):
            tasks.create(self.catalog, {"request_id": "retry", "title": "Other"})

    def test_review_failure_retains_root_and_review_only_retry_uses_saved_pixels(self):
        task = self.request("/api/tasks", {"request_id": "review-error"}, 201)["task"]
        payload = {"task_id": task["id"], "prompt": "Blue ice rink", "request_id": "draw"}
        with (patch("game_edit.scene_generation.gemini_key", return_value="fixture"),
              patch("game_edit.gemini.generate_image", return_value=self.image) as draw,
              patch("game_edit.case_review.review_edit", side_effect=GeminiError("fixture: offline")) as review):
            first = self.request("/api/generations", payload, 201)
            self.assertEqual(first["task"]["root_case_id"], first["case"]["id"])
            self.assertEqual(first["case"]["semantic_review"]["status"], "error")
            replay = self.request("/api/generations", payload, 201)
            self.assertEqual(replay["case"]["id"], first["case"]["id"])
            draw.assert_called_once()
            review.assert_called_once()
            review.side_effect = None
            review.return_value = {"status": "pass", "reasons": [], "annotations": []}
            rechecked = self.request("/api/reviews/recheck", {
                "case_id": first["case"]["id"], "after_sha256": first["case"]["after_sha256"],
            })["case"]
            self.assertEqual(rechecked["semantic_recheck"]["status"], "pass")
            self.assertEqual(tasks.get(self.catalog, task["id"])["case_ids"], [first["case"]["id"]])
            draw.assert_called_once()
