import json
import tempfile
import threading
import unittest
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import ZipFile

from PIL import Image

from game_edit import human_review, review_export
from game_edit.catalog import Catalog, RevisionConflict, digest
from game_edit.lab import LabServer


class ReviewedExportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.catalog = Catalog(self.root, self.root / "runs")
        image = BytesIO()
        Image.new("RGB", (32, 20), "green").save(image, "PNG")
        self.raw = image.getvalue()
        (self.root / "frame.png").write_bytes(self.raw)
        self.rows = []
        for cid in ("hud", "objects", "pending", "rejected", "stale", "empty"):
            row = {"id": cid, "before": "frame.png", "after": "frame.png", "after_sha256": digest(self.raw),
                   "width": 32, "height": 20, "has_object_reference": cid == "empty", "objects": []}
            if cid == "objects":
                row["objects"] = [{"id": "person", "category": "candidate", "bbox_xyxy": [1, 1, 4, 10]},
                                  {"id": "ghost", "category": "ghost", "bbox_xyxy": [5, 4, 9, 8]}]
            if cid == "hud":
                row["hud_readings"] = {"case_id": cid, "image_sha256": digest(self.raw), "image_size": [32, 20],
                    "fields": [{"key": "ammo_clip", "raw_text": "88", "region": "bottom_right", "status": "observed",
                                "value": 88, "unit": "rounds", "evidence_type": "text"},
                               {"key": "minimap", "raw_text": "", "region": "bottom_right", "status": "observed",
                                "value": True, "evidence_type": "icon"}]}
            self.rows.append(row)
        self.write_manifest()

    def write_manifest(self):
        (self.root / "pairs.json").write_text(json.dumps({"version": 1, "cases": self.rows}), encoding="utf-8")

    def save(self, cid, status="approved"):
        view = human_review.get_review(self.catalog, cid)
        decisions = []
        for row in view["labels"]:
            value = row["source"]
            decision = {"id": row["id"], "action": "delete"}
            if value.get("key") == "ammo_clip":
                decision.update(action="edit", value={**value, "value": 30, "raw_text": "30"})
            elif value.get("id") == "person":
                decision.update(action="edit", value={**value, "category": "player", "bbox_xyxy": [8, 2, 16, 12]})
            decisions.append(decision)
        return human_review.save_review(self.catalog, {"case_id": cid, "after_sha256": view["after_sha256"],
            "source_digest": view["source_digest"], "base_revision": view["revision"], "status": status, "labels": decisions})

    def archive(self, **kwargs):
        raw, _ = review_export.build(self.catalog, **kwargs)
        return self.enterContext(ZipFile(BytesIO(raw)))

    def test_batch_filters_stale_and_unaccepted_and_uses_effective_fields(self):
        for cid in ("hud", "objects", "empty", "stale"):
            self.save(cid)
        self.save("rejected", "rejected")
        next(r for r in self.rows if r["id"] == "stale")["has_object_reference"] = True
        self.write_manifest()
        archive = self.archive(scope="pack", format="yolo")
        manifest = json.loads(archive.read("manifest.json"))
        rows = {s["case_id"]: s for s in manifest["samples"]}
        self.assertEqual(set(rows), {"hud", "objects", "empty"})
        self.assertEqual(manifest["skipped"], {"stale": 1, "pending": 1, "rejected": 1})
        self.assertEqual(archive.read(rows["hud"]["image"]), self.raw)
        self.assertTrue(rows["hud"]["image"].startswith("frames/"))
        self.assertFalse(rows["hud"]["detection_labeled"])
        self.assertFalse(any("-hud.txt" in p for p in archive.namelist()))
        fields = json.loads(archive.read(rows["hud"]["annotations"]))["hud_fields"]
        self.assertEqual([(f["key"], f["value"]) for f in fields], [("ammo_clip", 30)])
        self.assertEqual(archive.read("classes.txt"), b"player\n")
        self.assertEqual(archive.read(next(n for n in archive.namelist() if n.endswith("-objects.txt"))),
                         b"0 0.37500000 0.35000000 0.25000000 0.50000000\n")
        self.assertEqual(archive.read(next(n for n in archive.namelist() if n.endswith("-empty.txt"))), b"")
        self.assertEqual(human_review.get_review(self.catalog, "hud")["labels"][0]["source"]["value"], 88)

    def test_coco_and_json_use_the_same_human_edits(self):
        self.save("objects")
        self.save("hud")
        coco = json.loads(self.archive(scope="pack", format="coco").read("annotations/instances.json"))
        self.assertEqual([c["name"] for c in coco["categories"]], ["player"])
        self.assertEqual(len(coco["images"]), 1)
        self.assertEqual(coco["annotations"][0]["bbox"], [8, 2, 8, 10])
        archive = self.archive(scope="case", case_id="objects", format="json")
        sample, = json.loads(archive.read("manifest.json"))["samples"]
        self.assertEqual(json.loads(archive.read(sample["annotations"]))["objects"], [
            {"id": "person", "category": "player", "bbox_xyxy": [8, 2, 16, 12]}])

    def test_empty_selection_and_stale_pixels_fail_closed(self):
        with self.assertRaises(ValueError):
            self.archive(scope="pack", format="yolo")
        self.save("hud")
        with self.assertRaises(ValueError):
            self.archive(scope="case", case_id="pending", format="json")
        (self.root / "frame.png").write_bytes(b"changed")
        with self.assertRaises(RevisionConflict):
            self.archive(scope="case", case_id="hud", format="json")

    def test_download_route_binds_scope_pack_and_returns_zip(self):
        self.save("hud")
        server = LabServer(0, self.catalog)
        self.addCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)
        endpoint = f"http://127.0.0.1:{server.server_port}/api/human-review/export.zip"
        with urlopen(endpoint + "?scope=case&case_id=hud&format=json", timeout=5) as response:
            self.assertEqual(response.headers["Content-Type"], "application/zip")
            self.assertIn("hud-approved-json.zip", response.headers["Content-Disposition"])
            with ZipFile(BytesIO(response.read())) as archive:
                row, = json.loads(archive.read("manifest.json"))["samples"]
                self.assertEqual(row["case_id"], "hud")
        other = self.root / "packs" / "other"
        other.mkdir(parents=True)
        (other / "pairs.json").write_text(json.dumps({"version": 1, "cases": self.rows[:1]}), encoding="utf-8")
        (other / "frame.png").write_bytes(self.raw)
        for query in ("scope=pack&format=json&pack=other", "scope=case&case_id=pending&format=json",
                      "scope=case&case_id=hud&scope=pack"):
            with self.subTest(query=query), self.assertRaises(HTTPError) as captured:
                urlopen(endpoint + "?" + query, timeout=5)
            with captured.exception as error:
                self.assertEqual(error.code, 400)
