import json
import tempfile
import unittest
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from PIL import Image

from game_edit import gemini, hud_glyph_inspection as glyph
from game_edit.catalog import Catalog, RevisionConflict
from game_edit.lab import LabServer


class GlyphInspectionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        stream = BytesIO()
        Image.new("RGB", (80, 44), "#334455").save(stream, format="PNG")
        self.case = self.catalog.save(stream.getvalue(), stream.getvalue(), {"title": "HUD", "objects": []})
        self.payload = {"case_id": self.case["id"], "after_sha256": self.case["after_sha256"],
                        "regions": [{"id": "private_slot_hint", "bbox_xyxy": [4, 6, 16, 20], "expected_text": "AB17"}]}
        self.enterContext(patch.object(glyph, "gemini_key", return_value="fixture"))
        self.enterContext(patch.object(glyph, "vision_model", side_effect=lambda role: "gemini-" + role))

    @staticmethod
    def response(text, *, legibility="clear", index=0):
        return [{"type": "text", "text": json.dumps({"readings": [
            {"index": index, "transcription": text, "legibility": legibility, "evidence": "visible strokes"}]})}]

    def test_blind_inputs_consensus_cache_and_coordinates(self):
        with patch.object(gemini, "interact", return_value=self.response("01")) as model:
            r = glyph.inspect(self.catalog, self.payload)
            self.assertEqual(model.call_count, 2)
            for call in model.call_args_list:
                prompt = str([p["text"] for p in call.kwargs["parts"] if p["type"] == "text"])
                self.assertNotIn("private_slot_hint", prompt)
                self.assertNotIn("AB17", prompt)
            row = r["regions"][0]
            self.assertEqual((row["status"], row["observed_text"]), ("mismatch", "01"))
            self.assertTrue(row["crosscheck"]["agreed"])
            self.assertEqual(r, glyph.latest(self.catalog, self.case["id"]))
            self.payload["regions"][0]["expected_text"] = "01"
            matched = glyph.inspect(self.catalog, self.payload)
            self.assertNotEqual(r["id"], matched["id"])
            self.assertEqual(matched["regions"][0]["status"], "match")
            self.payload["regions"][0].pop("expected_text")
            self.assertEqual(glyph.inspect(self.catalog, self.payload)["regions"][0]["status"], "readable")
            self.assertEqual(model.call_count, 2)
            bound = {**self.payload, "inspection_id": r["id"]}
            glyph.validate_binding(self.catalog, bound)
            self.payload["regions"][0]["bbox_xyxy"][0] += 1
            with self.assertRaises(RevisionConflict):
                glyph.validate_binding(self.catalog, bound)

    def test_uncertain_evidence_and_invalid_response(self):
        with patch.object(gemini, "interact", side_effect=[self.response("5"), self.response("S")]):
            row = glyph.inspect(self.catalog, self.payload)["regions"][0]
            self.assertEqual((row["status"], row["observed_text"]), ("uncertain", ""))
            self.assertEqual(row["crosscheck"]["isolated"]["observed_text"], "5")
        self.payload["regions"][0]["bbox_xyxy"][0] += 1
        with patch.object(gemini, "interact", return_value=self.response("3", index=5)):
            with self.assertRaises(gemini.GeminiError):
                glyph.inspect(self.catalog, self.payload)
        with self.assertRaises(RevisionConflict):
            glyph.inspect(self.catalog, {**self.payload, "after_sha256": "old"})
        self.payload["regions"][0]["bbox_xyxy"] = [True, 2, 50, 20]
        with self.assertRaises(ValueError):
            glyph.inspect(self.catalog, self.payload)

    def test_save_survives_unavailable_recheck_and_retries_on_same_child(self):
        server = LabServer(0, self.catalog)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

        def request(path, payload=None):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                conn.request("POST" if payload else "GET", path, json.dumps(payload) if payload else None,
                             {"Content-Type": "application/json"})
                res = conn.getresponse()
                return res.status, json.load(res)
            finally:
                conn.close()

        case_id = self.case["id"]
        self.assertEqual(request("/api/hud-glyphs/inspections/" + case_id), (200, {"report": None}))
        data = {**self.payload, "regions": [{"id": "slot", "bbox_xyxy": [4, 6, 16, 20], "text": "1"}],
                "annotation_revision": None, "recheck": True}
        with patch.object(gemini, "interact", side_effect=gemini.GeminiError("unavailable")):
            status, pending = request("/api/edits/hud-glyphs", data)
            self.assertEqual(status, 201)
            self.assertIn("recheck_error", pending)
        with patch.object(gemini, "interact", return_value=self.response("1")):
            status, saved = request("/api/edits/hud-glyphs", data)
        self.assertEqual(status, 201)
        child = saved["case"]
        self.assertEqual(child["id"], pending["case"]["id"])
        self.assertEqual(child["parent_case_id"], case_id)
        self.assertEqual(saved["report"]["image_sha256"], child["after_sha256"])
        self.assertEqual(saved["report"]["model_role"], "recheck")
        self.assertEqual(saved["report"]["regions"][0]["status"], "match")
        self.assertEqual(request("/api/hud-glyphs/inspections/" + child["id"])[1]["report"], saved["report"])
        self.assertEqual(request("/api/edits/hud-glyphs", {**data, "inspection_id": saved["report"]["id"]})[0], 409)
