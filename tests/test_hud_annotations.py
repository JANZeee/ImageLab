import base64
import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import hud_annotations, human_review, review_export
from game_edit.catalog import Catalog
from game_edit.gemini import GeminiError
from game_edit.lab import LabServer


class HudAnnotationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {"RAZERIMAGELAB_SETTINGS_DIR": str(root / "settings"),
                                                   "GEMINI_API_KEY": "fixture", "GOOGLE_API_KEY": ""}))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        self.server = LabServer(0, self.catalog)
        self.addCleanup(self.server.server_close)
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(self.server.shutdown)
        self.raw = BytesIO()
        Image.new("RGB", (100, 64), "navy").save(self.raw, format="PNG")
        self.fields = [{"key": "offer_price", "label": "Offer price", "owner": "Scroll", "raw_text": "$1,750",
                        "value": 1750, "unit": "$", "status": "observed", "field_type": "number",
                        "evidence_type": "text", "region": "top_left", "region_id": "offers", "bbox_xyxy": [2, 3, 24, 9]}]
        self.reading = {"screen_type": "shop", "screen_label": "Shop", "screen_label_zh": "商店",
                        "regions": [{"id": "offers", "label": "Offers", "bbox_xyxy": [0, 0, 32, 20]}], "fields": self.fields}
        self.reader = self.enterContext(patch("game_edit.hud_reader.read_hud", return_value=self.reading))
        self.enterContext(patch("game_edit.pixel_labels._read_regions",
                                return_value=[{"legibility": "clear", "observed_text": "$1,750"}]))

    def request(self, path, body=None):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request("GET" if body is None else "POST", path, json.dumps(body) if body is not None else None,
                               {"Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.load(response)
        finally:
            connection.close()

    def test_read_saved_pixels_reuses_model_receipt_and_preserves_object_annotations(self):
        data = "data:image/png;base64," + base64.b64encode(self.raw.getvalue()).decode()
        status, result = self.request("/api/screenshots", {"title": "HUD", "source_image": data})
        self.assertEqual(status, 201)
        case = result["case"]
        req = {"case_id": case["id"], "after_sha256": case["after_sha256"]}
        self.assertEqual(self.request("/api/annotations/hud", {**req, "after_sha256": "wrong"})[0], 409)
        self.assertEqual(self.request("/api/annotations/hud", {**req, "prompt": "money 999999"})[0], 400)
        self.assertEqual(self.request("/api/annotations/hud/" + case["id"])[0], 404)
        status, saved = self.request("/api/annotations/hud", req)
        self.assertEqual(status, 200)
        report = saved["case"]["hud_readings"]
        self.assertEqual(report["image_size"], [100, 64])
        self.assertEqual({k: report[k] for k in self.reading}, self.reading)
        self.assertEqual(self.reader.call_args.args, (self.catalog.get(case["id"]).asset("after").read_bytes(),))
        with patch.object(hud_annotations, "gemini_key", side_effect=AssertionError("unexpected credential lookup")):
            self.assertEqual(self.request("/api/annotations/hud", req)[1]["case"]["hud_readings"], report)
            self.assertEqual(self.request("/api/annotations/hud/" + case["id"]), (200, report))
        self.reader.assert_called_once()
        relabeled = self.request("/api/annotations", {**req, "objects": [{"category": "people",
                                                                          "bbox_xyxy": [2, 2, 8, 20]}]})[1]["case"]
        self.assertEqual(relabeled["hud_readings"], report)
        self.assertEqual(relabeled["objects"][0]["category"], "people")
        with patch.object(hud_annotations, "vision_model", return_value="gemini-another-reviewer"):
            self.assertEqual(self.request("/api/cases")[1]["cases"][0]["hud_readings"], report)
            reread = self.request("/api/annotations/hud", req)[1]["case"]
            self.assertEqual(reread["hud_readings"]["model"], "gemini-another-reviewer")
            self.assertEqual(reread["objects"], relabeled["objects"])
        self.assertEqual(self.request("/api/annotations/hud/" + case["id"])[1], report)
        self.catalog.get(case["id"]).asset("after").write_bytes(self.raw.getvalue() + b"changed")
        self.assertEqual(self.request("/api/annotations/hud/" + case["id"])[0], 404)
        self.assertEqual(self.request("/api/annotations/hud", req)[0], 409)

    def test_auto_failure_keeps_the_generation_and_can_retry_only_its_readings(self):
        prompt = {"prompt": "A first-person scene in a village", "request_id": "hud-sample"}
        with (patch("game_edit.gemini.generate_image", return_value=self.raw.getvalue()) as draw,
              patch("game_edit.case_review.review_edit", return_value={
                  "status": "pass", "reasons": ["ok"], "source": "vlm_estimate", "annotations": []})):
            self.reader.side_effect = GeminiError("temporary failure")
            status, response = self.request("/api/generations", prompt)
            self.assertEqual(status, 201)
            case = response["case"]
            self.assertIn("hud_readings_error", case)
            self.assertNotIn("hud_readings", case)
            self.assertEqual(self.request("/api/generations", prompt)[1]["case"]["id"], case["id"])
            self.assertIn("hud_readings_error", self.request("/api/cases")[1]["cases"][0])
            self.reader.assert_called_once()
            self.reader.side_effect = None
            status, retried = self.request("/api/annotations/hud", {"case_id": case["id"], "after_sha256": case["after_sha256"]})
            self.assertEqual(status, 200)
            self.assertEqual(retried["case"]["hud_readings"]["fields"], self.fields)
            stale = self.request("/api/generations", prompt)[1]["case"]
            self.assertNotIn("hud_readings_error", stale)
            self.assertEqual(stale["hud_readings"], retried["case"]["hud_readings"])
            self.assertEqual(self.reader.call_count, 2)
            draw.assert_called_once()

    def test_new_reader_revision_gets_new_receipt_and_storage_failure_keeps_the_edit(self):
        data = "data:image/png;base64," + base64.b64encode(self.raw.getvalue()).decode()
        case = self.catalog.import_screenshot({"title": "HUD", "source_image": data})
        req = {"case_id": case["id"], "after_sha256": case["after_sha256"]}
        first = hud_annotations.annotate(self.catalog, req)["hud_readings"]
        with patch("game_edit.hud_reader.HUD_READER_REVISION", first["reader_revision"] + 1):
            self.assertEqual(hud_annotations.with_saved(self.catalog, case)["hud_readings"], first)
            with patch.object(hud_annotations, "write_json", side_effect=OSError("disk full")):
                failed = hud_annotations.after_edit(self.catalog, {**case, "hud_readings": first}, "Move the camera")
            self.assertEqual(failed["after_sha256"], case["after_sha256"])
            self.assertIn("hud_readings_error", failed)
            self.assertNotIn("hud_readings", failed)
            self.assertNotIn("hud_readings", hud_annotations.with_saved(self.catalog, failed))
            next_read = hud_annotations.annotate(self.catalog, req)["hud_readings"]
            self.assertEqual(next_read["reader_revision"], first["reader_revision"] + 1)
        self.assertEqual(hud_annotations.report_for(self.catalog, case["id"]), first)

    def test_reference_generation_reads_the_output_without_prompt_or_reference_values(self):
        reference = "data:image/png;base64," + base64.b64encode(self.raw.getvalue()).decode()
        output = BytesIO()
        Image.new("RGB", (96, 60), "teal").save(output, format="PNG")
        request = {"prompt": "Use the player's camera angle", "request_id": "reference-scene",
                   "reference": {"frame": "upload", "source_image": reference}}
        with (patch("game_edit.gemini.generate_from_reference_with_details", return_value=(output.getvalue(), {})) as draw,
              patch("game_edit.case_review.review_edit", return_value={
                  "status": "pass", "reasons": [], "source": "vlm_estimate", "annotations": []})):
            status, result = self.request("/api/generations", request)
            self.assertEqual(status, 201)
            case = result["case"]
            report = case["hud_readings"]
            self.assertEqual(report["fields"], self.fields)
            self.assertEqual(report["image_sha256"], case["after_sha256"])
            self.assertEqual(report["image_size"], [96, 60])
            self.assertNotEqual(report["image_sha256"], case["generation"]["reference"]["sha256"])
            self.assertEqual(self.reader.call_args.args, (self.catalog.get(case["id"]).asset("after").read_bytes(),))
            self.assertEqual(self.request("/api/generations", request)[1]["case"]["hud_readings"], report)
            self.assertEqual(self.request("/api/annotations/hud/" + case["id"]), (200, report))
            self.reader.assert_called_once()
            draw.assert_called_once()

    def test_hud_free_prompt_still_reads_actual_frame_and_keeps_a_successful_absence(self):
        request = {"prompt": "A practice scene with the HUD hidden.", "request_id": "hud-free"}
        self.reader.return_value = {"screen_type": "gameplay", "fields": [], "regions": []}
        with (patch("game_edit.gemini.generate_image", return_value=self.raw.getvalue()),
              patch("game_edit.case_review.review_edit", return_value={
                  "status": "pass", "reasons": [], "source": "vlm_estimate", "annotations": []})):
            case = self.request("/api/generations", request)[1]["case"]
            self.assertEqual(case["hud_readings"]["fields"], [])
            self.assertEqual(self.request("/api/generations", request)[1]["case"]["hud_readings"], case["hud_readings"])
            self.reader.assert_called_once()

    def test_legacy_unversioned_receipt_stays_downloadable_and_can_be_updated(self):
        data = "data:image/png;base64," + base64.b64encode(self.raw.getvalue()).decode()
        case = self.catalog.import_screenshot({"title": "Legacy HUD", "source_image": data})
        req = {"case_id": case["id"], "after_sha256": case["after_sha256"]}
        with patch("game_edit.hud_reader.HUD_READER_REVISION", 1):
            self.reader.return_value = {"fields": [{"key": "money", "raw_text": "", "value": None, "status": "not_visible"}]}
            legacy = hud_annotations.annotate(self.catalog, req)["hud_readings"]
            del legacy["reader_revision"]
            stored = next((self.catalog.runs / "hud-readings").rglob("*.json"))
            stored.write_text(json.dumps(legacy), encoding="utf-8")
        self.assertEqual(self.request("/api/annotations/hud/" + case["id"]), (200, legacy))
        self.reader.assert_called_once()
        self.reader.return_value = self.reading
        refreshed = hud_annotations.read_visible(self.catalog, case)["hud_readings"]
        self.assertEqual(refreshed["reader_revision"], hud_annotations.hud_reader.HUD_READER_REVISION)
        self.assertEqual(refreshed["fields"], self.fields)
        self.assertEqual(json.loads(stored.read_bytes()), legacy)
        self.assertEqual(hud_annotations.read_visible(self.catalog, case)["hud_readings"], refreshed)
        self.assertEqual(self.reader.call_count, 2)

    def test_interrupted_read_keeps_frame_and_replay_never_redraws_or_rereads(self):
        data = "data:image/png;base64," + base64.b64encode(self.raw.getvalue()).decode()
        case = self.catalog.import_screenshot({"title": "HUD", "source_image": data})
        write = hud_annotations.write_json

        def interrupt_publish(path, record):
            if "fields" in record:
                raise OSError("simulated disk full")
            write(path, record)

        with patch.object(hud_annotations, "write_json", side_effect=interrupt_publish):
            failed = hud_annotations.read_visible(self.catalog, case)
        self.assertEqual(failed["after_sha256"], case["after_sha256"])
        self.assertIn("hud_readings_error", failed)
        self.assertIn("hud_readings_error", hud_annotations.read_visible(self.catalog, case))
        self.reader.assert_called_once()
        req = {"case_id": case["id"], "after_sha256": case["after_sha256"]}
        self.assertEqual(hud_annotations.annotate(self.catalog, req)["hud_readings"]["fields"], self.fields)
        self.assertEqual(self.reader.call_count, 2)

    def test_failed_update_preserves_previous_human_approval_without_attaching_old_fields(self):
        data = "data:image/png;base64," + base64.b64encode(self.raw.getvalue()).decode()
        case = self.catalog.import_screenshot({"title": "Saved", "source_image": data})
        cid = case["id"]
        payload = {"case_id": cid, "after_sha256": case["after_sha256"]}
        with patch("game_edit.hud_reader.HUD_READER_REVISION", 1):
            self.reader.return_value = {"fields": [{"key": "health", "status": "observed", "raw_text": "2",
                "value": 2, "unit": None, "evidence_type": "text", "region": "bottom_left"}]}
            legacy = hud_annotations.annotate(self.catalog, payload)["hud_readings"]
            view = human_review.get_review(self.catalog, cid)
            saved = human_review.save_review(self.catalog, {**payload, "base_revision": 0,
                "source_digest": view["source_digest"], "status": "approved",
                "labels": [{"id": r["id"], "action": "keep"} for r in view["labels"]]})
        self.reader.side_effect = GeminiError("unavailable")
        updated = hud_annotations.read_visible(self.catalog, case)
        self.assertNotIn("hud_readings", updated)
        self.assertNotIn("hud_readings", hud_annotations.with_saved(self.catalog, case))
        self.assertEqual(hud_annotations.report_for(self.catalog, cid), legacy)
        self.assertEqual(human_review.get_review(self.catalog, cid), saved)
        self.assertTrue(review_export.build(self.catalog, scope="case", case_id=cid)[0])
        self.reader.side_effect, self.reader.return_value = None, self.reading
        hud_annotations.annotate(self.catalog, payload)
        self.assertTrue(human_review.get_review(self.catalog, cid)["stale"])

    def test_localizer_upgrade_replays_saved_reading_without_sending_the_frame_again(self):
        data = "data:image/png;base64," + base64.b64encode(self.raw.getvalue()).decode()
        case = self.catalog.import_screenshot({"title": "Shop", "source_image": data})
        payload = {"case_id": case["id"], "after_sha256": case["after_sha256"]}
        first = hud_annotations.extract(self.catalog, payload)["hud_readings"]
        with (patch.object(hud_annotations.hud_reader, "HUD_LOCALIZATION_REVISION", first["localization_revision"] + 1),
              patch("game_edit.hud_ocr._words", return_value=[]),
              patch("game_edit.hud_annotations.gemini_key", return_value="")):
            second = hud_annotations.extract(self.catalog, payload)["hud_readings"]
            self.assertEqual(hud_annotations.extract(self.catalog, payload)["hud_readings"], second)
        self.assertEqual(second["localization_revision"], first["localization_revision"] + 1)
        self.assertEqual(first["image_sha256"], second["image_sha256"])
        self.reader.assert_called_once()
        archived, = self.catalog.runs.rglob(f"localization-{first['localization_revision']}/*.json")
        self.assertEqual(json.loads(archived.read_bytes()), first)

    def test_status_strip_upgrade_preserves_approved_reading_order_and_values(self):
        data = "data:image/png;base64," + base64.b64encode(self.raw.getvalue()).decode()
        case = self.catalog.import_screenshot({"title": "HUD", "source_image": data})
        payload = {"case_id": case["id"], "after_sha256": case["after_sha256"]}
        with patch.object(hud_annotations.hud_reader, "HUD_LOCALIZATION_REVISION", 2):
            old = hud_annotations.extract(self.catalog, payload)["hud_readings"]
        with (patch.object(hud_annotations.hud_reader, "finalize", side_effect=AssertionError),
              patch.object(hud_annotations, "gemini_key", return_value="")):
            replay = hud_annotations.extract(self.catalog, payload)["hud_readings"]
        self.assertEqual(replay, {**old, "localization_revision": 3})
        self.reader.assert_called_once()

    def test_partial_read_is_reused_until_explicit_retry_and_survives_retry_failure(self):
        data = "data:image/png;base64," + base64.b64encode(self.raw.getvalue()).decode()
        case = self.catalog.import_screenshot({"title": "Shop", "source_image": data})
        payload = {"case_id": case["id"], "after_sha256": case["after_sha256"]}
        self.reader.return_value = {**self.reading, "detail_status": "partial", "detail_note": "Zoomed page unavailable"}
        partial = hud_annotations.read_visible(self.catalog, case)["hud_readings"]
        self.assertEqual(hud_annotations.read_visible(self.catalog, case)["hud_readings"], partial)
        self.reader.assert_called_once()
        self.reader.side_effect = GeminiError("read failed")
        with self.assertRaises(GeminiError):
            hud_annotations.annotate(self.catalog, payload)
        self.assertEqual(hud_annotations.report_for(self.catalog, case["id"]), partial)
        self.reader.side_effect, self.reader.return_value = None, self.reading
        complete = hud_annotations.annotate(self.catalog, payload)["hud_readings"]
        self.assertNotIn("detail_status", complete)
        self.assertEqual(hud_annotations.annotate(self.catalog, payload)["hud_readings"], complete)
        self.assertEqual(self.reader.call_count, 3)

    def test_explicit_visible_hud_requests_and_exclusions(self):
        for prompt in ("把所有的hud加回来，hud加回来后所有的数字随机", "把计时器改成1:00", "把左下角金钱改成1000",
                       "把左下角的钱改成2000", "Change the money to $4250", "Set the score to 3:5",
                       "Change ammo to 30", "把弹药改成30", "无HUD的截图上加上CS2的HUD", "Add a scoreboard", "Show the weapon icon"):
            with self.subTest(prompt=prompt):
                self.assertTrue(hud_annotations.requests_hud(prompt))
        for prompt in ("Delete all HUD", "删除所有的hud", "do not add HUD", "No HUD or ammo counter",
                       "No lettering, units, scoreboards or HUD.", "with no ring, UI, logo, or decorative border",
                       "Render first person; HUD hidden.", "Add three players and preserve the HUD", "add a weapon",
                       "Add a pile of cash on the floor", "放一堆现金在桌子上"):
            with self.subTest(prompt=prompt):
                self.assertFalse(hud_annotations.requests_hud(prompt))
