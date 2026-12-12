import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from threading import Barrier, Thread

from PIL import Image

from game_edit import human_review
from game_edit.catalog import Catalog, RevisionConflict, digest
from game_edit.lab import LabServer


class HumanReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        buf = BytesIO()
        Image.new("RGB", (40, 20)).save(buf, "PNG")
        self.raw = buf.getvalue()
        self.catalog = Catalog(self.root, self.root / "runs")
        self.objects = [
            {"id": "p", "category": "people", "bbox_xyxy": [1, 3, 12, 19]},
            {"id": "tag", "category": "bar", "bbox_xyxy": [1, 1, 12, 2], "owner_id": "p"},
        ]
        self.field = {"key": "score_left", "value": 2, "unit": "points", "status": "observed",
                      "raw_text": "2", "region": "top_right", "evidence_type": "text"}
        self.row = {"id": "capture", "width": 40, "height": 20, "before": "frame.png", "after": "frame.png",
                    "after_sha256": digest(self.raw), "objects": self.objects, "hud_readings": {
                        "case_id": "capture", "image_sha256": digest(self.raw), "image_size": [40, 20], "fields": [self.field]}}
        self.write_case()

    def write_case(self, root=None):
        root = root or self.root
        root.mkdir(parents=True, exist_ok=True)
        (root / "frame.png").write_bytes(self.raw)
        (root / "pairs.json").write_text(json.dumps({"version": 1, "cases": [self.row]}))

    def data(self, **fields):
        v = human_review.get_review(self.catalog, "capture")
        return {"case_id": "capture", "after_sha256": v["after_sha256"], "source_digest": v["source_digest"],
                "base_revision": v["revision"], "status": "approved", "note": "check",
                "labels": [{k: r[k] for k in ("id", "action", "value")} for r in v["labels"]], **fields}

    def test_saved_review_is_a_separate_revision_with_edit_delete_and_hud_type_change(self):
        p = self.data()
        p["labels"][0].update(action="edit", value={**self.objects[0], "category": "player", "bbox_xyxy": [3, 3, 15, 20]})
        p["labels"][1]["action"] = "delete"
        p["labels"][2].update(action="edit", value={**self.field, "key": "local_kills"})
        v = human_review.save_review(self.catalog, p)
        self.assertEqual((v["revision"], v["status"], v["labels"][2]["value"]["unit"]), (1, "approved", "kills"))
        self.assertEqual(v["labels"][2]["source"], self.field)
        self.assertEqual(self.catalog.get("capture").data["objects"], self.objects)
        restarted = Catalog(self.root, self.root / "runs")
        self.assertEqual(human_review.saved_ids(restarted), ["capture"])
        self.assertEqual(human_review.get_review(restarted, "capture"), v)
        self.assertEqual(human_review.save_review(restarted, self.data(status="rejected"))["revision"], 2)
        self.assertEqual(len(list((self.catalog.runs / "human-review/capture").glob("v*.json"))), 2)

    def test_full_labels_must_be_valid_and_complete(self):
        invalid = []
        for index, change in [(0, {"bbox_xyxy": [0, 0, 0, 1]}), (0, {"id": "wrong"}),
                              (0, {"owner_id": "tag"}), (0, {"bbox_xyxy": [True, 0, 2, 2]}),
                              (2, {"value": True}), (2, {"value": 99}), (2, {"status": "unreadable"}),
                              (2, {"key": "arbitrary"}), (2, {"key": "player_score"}), (2, {"unit": "seconds"})]:
            p = self.data()
            row = p["labels"][index]
            row.update(action="edit", value={**row["value"], **change})
            invalid.append(p)
        only_owner = self.data()
        only_owner["labels"][0]["action"] = "delete"
        invalid.extend([only_owner, self.data(labels=[])])
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                human_review.save_review(self.catalog, payload)
        self.assertEqual(human_review.get_review(self.catalog, "capture")["revision"], 0)

    def test_recategorized_hud_must_still_be_unique(self):
        self.row["hud_readings"]["fields"].append({**self.field, "key": "local_kills", "unit": "kills"})
        self.write_case()
        p = self.data()
        p["labels"][2].update(action="edit", value={**self.field, "key": "local_kills"})
        with self.assertRaises(ValueError):
            human_review.save_review(self.catalog, p)
        p["labels"][3]["action"] = "delete"
        self.assertEqual(human_review.save_review(self.catalog, p)["status"], "approved")

    def test_a_bad_source_can_be_rejected_before_correcting_its_boxes(self):
        self.objects[0]["bbox_xyxy"] = [-1, 0, 3, 3]
        self.write_case()
        human_review.save_review(self.catalog, self.data(status="rejected"))
        with self.assertRaises(ValueError):
            human_review.save_review(self.catalog, self.data(status="approved"))
        self.assertEqual(human_review.get_review(self.catalog, "capture")["status"], "rejected")

    def test_image_and_label_changes_revoke_acceptance(self):
        p = self.data()
        v = human_review.save_review(self.catalog, p)
        old = self.data()
        self.row["hud_readings"]["fields"][0] = {**self.field, "raw_text": "4", "value": 4}
        self.write_case()
        fresh = human_review.get_review(self.catalog, "capture")
        self.assertTrue(fresh["stale"])
        self.assertEqual((fresh["status"], fresh["revision"]), ("pending", v["revision"]))
        with self.assertRaises(RevisionConflict):
            human_review.save_review(self.catalog, old)
        self.assertFalse(human_review.save_review(self.catalog, self.data())["stale"])
        (self.root / "frame.png").write_bytes(self.raw + b"changed")
        with self.assertRaises(RevisionConflict):
            human_review.get_review(self.catalog, "capture")

    def test_simultaneous_save_has_one_winner_and_identical_ids_in_packs_are_isolated(self):
        self.write_case(self.root / "packs/other")
        payload = self.data()
        gate = Barrier(2)

        def save(_):
            gate.wait(timeout=5)
            try:
                return human_review.save_review(self.catalog, deepcopy(payload))["revision"]
            except RevisionConflict:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(save, (0, 1)), [1, "conflict"])
        other = self.catalog.select_pack("other")
        self.assertEqual(human_review.get_review(other, "capture")["revision"], 0)
        self.assertEqual(human_review.saved_ids(other), [])

    def test_workspace_http_get_save_summary_and_conflict(self):
        server = LabServer(0, self.catalog)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(connection.close)

        def request(path, body=None):
            connection.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body),
                               headers={"Content-Type": "application/json"})
            with connection.getresponse() as response:
                return response.status, json.load(response)

        self.assertEqual(request("/api/human-review/capture")[1]["review"]["status"], "pending")
        original = self.data()
        self.assertEqual(request("/api/human-review", original)[1]["review"]["revision"], 1)
        self.assertEqual(request("/api/human-review", original)[0], 409)
        cases = request("/api/cases")[1]["cases"]
        self.assertEqual(cases[0]["human_review"]["status"], "approved")
