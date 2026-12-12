import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from game_edit import (
    dataset_import,
    hud_annotations,
    human_review,
    pixel_labels,
    review_export,
)
from game_edit.catalog import Catalog, RevisionConflict


class ExchangeTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        buffer = BytesIO()
        Image.new("RGB", (150, 80)).save(buffer, "PNG")
        self.img = buffer.getvalue()
        self.frame = self.catalog.save(
            self.img,
            self.img,
            {
                "objects": [
                    {
                        "id": "hp",
                        "category": "numeric_health",
                        "attributes": {"hp_percent": 75},
                        "bbox_xyxy": [4, 61, 55, 79],
                    }
                ],
                "title": "Demo",
                "group": "local",
                "split": "dev",
            },
        )

    def read_crop(self, text):
        fake = [{"observed_text": text, "evidence": "visible strokes", "legibility": "clear"}]
        with patch.object(pixel_labels, "_read_regions", return_value=fake) as reader:
            result = pixel_labels.report(
                self.catalog, self.frame["id"], self.frame["after_sha256"], read_pixels=True
            )
            self.assertEqual(reader.call_args.args[1], [(4, 61, 55, 79)])
            return result

    def test_blind_crop_agrees_and_dataset_roundtrips(self):
        self.assertEqual(self.read_crop("75")["rows"][0]["status"], "matched")
        cid, sha = self.frame["id"], self.frame["after_sha256"]
        archive = pixel_labels.export(self.catalog, cid, sha)
        result = dataset_import.load(self.catalog, archive)
        self.assertEqual(dataset_import.load(self.catalog, archive), result)
        pack = self.catalog.select_pack(result["pack"])
        self.assertEqual(dataset_import.original(pack), archive)
        pair = pack.get(cid)
        self.assertEqual(pair.asset("after").read_bytes(), self.img)
        self.assertEqual(pair.data["objects"][0]["attributes"]["raw_text"], "75")
        self.assertEqual(pair.data["objects"][0]["bbox_xyxy"], [4, 61, 55, 79])
        self.assertEqual(human_review.get_review(pack, cid)["status"], "pending")
        with self.assertRaises(RevisionConflict):
            pixel_labels.export(self.catalog, cid, "0" * 64)

    def test_different_digits_are_withheld_even_if_candidate_is_confident(self):
        self.assertEqual(self.read_crop("57")["rows"][0]["status"], "needs_review")
        with self.assertRaises(ValueError):
            pixel_labels.export(self.catalog, self.frame["id"], self.frame["after_sha256"])

    def test_racing_claims_keep_instance_identity_and_ignore_stale_frame_evidence(self):
        pair = self.catalog.get(self.frame["id"])
        scene = {**pair.data, "objects": []}
        sample = {"key": "rival_distance", "status": "observed", "region": "middle_center",
                  "raw_text": "45m", "value": "45m", "evidence_type": "text"}
        scene["hud_readings"] = {"case_id": scene["id"], "image_sha256": scene["after_sha256"],
                                 "image_size": [150, 80], "fields": [
                                     {**sample, "owner": "marker_1", "bbox_xyxy": [4, 21, 33, 39]},
                                     {**sample, "owner": "marker_2", "bbox_xyxy": [70, 21, 99, 39]}]}
        (pair.root / "case.json").write_text(json.dumps(scene))
        def read(image, boxes, model):
            return [{"legibility": "clear", "observed_text": "45m" if box[0] == 4 else "4Sm"} for box in boxes]
        with patch.object(pixel_labels, "_read_regions", side_effect=read):
            result = pixel_labels.report(self.catalog, scene["id"], scene["after_sha256"], read_pixels=True)
        self.assertEqual([(r["owner"], r["status"]) for r in result["rows"]],
                         [("marker_1", "matched"), ("marker_2", "needs_review")])
        with ZipFile(BytesIO(pixel_labels.export(self.catalog, scene["id"], scene["after_sha256"]))) as z:
            objs = json.loads(z.read("manifest.json"))["objects"]
            self.assertEqual(len(objs), 1)
            self.assertEqual(objs[0]["attributes"]["field_instances"], [{"field": "rival_distance", "owner": "marker_1"}])
        scene["hud_readings"]["image_sha256"] = "a" * 64
        self.assertEqual(pixel_labels._claims(scene), [])

    def test_approved_hud_only_pack_roundtrips_without_creating_detection_negative(self):
        pair = self.catalog.get(self.frame["id"])
        row = pair.data
        row["objects"] = []
        row["hud_readings"] = {
            "case_id": row["id"],
            "image_sha256": row["after_sha256"],
            "image_size": [150, 80],
            "fields": [
                {
                    "key": "health",
                    "raw_text": "75",
                    "region": "bottom_left",
                    "status": "observed",
                    "value": 75,
                    "unit": None,
                    "evidence_type": "text",
                }
            ],
        }
        (pair.root / "case.json").write_text(json.dumps(row))
        view = human_review.get_review(self.catalog, row["id"])
        human_review.save_review(
            self.catalog,
            {
                "case_id": row["id"],
                "after_sha256": row["after_sha256"],
                "source_digest": view["source_digest"],
                "base_revision": 0,
                "status": "approved",
                "labels": [{"id": v["id"], "action": "keep"} for v in view["labels"]],
            },
        )
        for fmt in ("coco", "yolo", "json"):
            with self.subTest(fmt=fmt):
                raw, _ = review_export.build(self.catalog, scope="case", case_id=row["id"], format=fmt)
                info = dataset_import.load(self.catalog, raw)
                pack = self.catalog.select_pack(info["pack"])
                self.assertFalse(pack.get(row["id"]).data["has_object_reference"])
                self.assertEqual(
                    hud_annotations.report_for(pack, row["id"])["fields"], row["hud_readings"]["fields"]
                )

    def test_discovered_shop_fields_keep_screen_region_and_owners_across_review_and_crop_exports(self):
        pair = self.catalog.get(self.frame["id"])
        cid, sha = pair.data["id"], pair.data["after_sha256"]
        screen = {"screen_type": "item_shop", "screen_label": "Shop", "screen_label_zh": "商店",
                  "regions": [{"id": "wares", "label": "Wares", "label_zh": "商品", "bbox_xyxy": [0, 0, 149, 70]}]}
        price = {"key": "offer_price", "owner": "Boots", "field_type": "number", "region_id": "wares",
                 "label": "Price", "label_zh": "售价", "unit": "$", "raw_text": "$1.50", "value": 1.5,
                 "evidence_type": "text", "region": "top_left", "status": "observed", "bbox_xyxy": [2, 4, 28, 13]}
        other = {**price, "owner": "Ring", "region": "top_right", "bbox_xyxy": [105, 4, 136, 13]}
        selected = {**price, "field_type": "component", "key": "selected_item", "label": "Selected",
                    "raw_text": "", "value": True, "unit": None, "evidence_type": "icon", "bbox_xyxy": [2, 16, 8, 25]}
        fields = [price, other, selected]
        pair.data.update(objects=[], hud_readings={**screen, "fields": fields, "case_id": cid,
                         "image_sha256": sha, "image_size": [150, 80]})
        (pair.root / "case.json").write_text(json.dumps(pair.data))
        view = human_review.get_review(self.catalog, cid)
        decisions = [{"id": r["id"], "action": "keep"} for r in view["labels"]]
        corrected = {**price, "value": 1.75, "raw_text": "$1.75", "key": "sale_price"}
        decisions[0].update(action="edit", value=corrected)
        request = {"case_id": cid, "after_sha256": sha, "source_digest": view["source_digest"], "base_revision": 0,
                   "status": "approved", "labels": decisions}
        with self.assertRaises(ValueError):
            human_review.save_review(self.catalog, {**request, "labels": [
                {**decisions[0], "value": {**price, "key": "ammo_clip", "value": 20, "raw_text": "20"}},
                *decisions[1:]]})
        human_review.save_review(self.catalog, request)
        reviewed, _ = review_export.build(self.catalog, scope="case", case_id=cid, format="json")
        approved_pack = self.catalog.select_pack(dataset_import.load(self.catalog, reviewed)["pack"])
        approved = hud_annotations.report_for(approved_pack, cid)
        self.assertEqual({k: approved[k] for k in screen}, screen)
        self.assertEqual(approved["fields"], [corrected, other, selected])

        def read(frame, boxes, model):
            return [{"legibility": "clear", "observed_text": "$1.50" if b[0] == 2 else "??"} for b in boxes]
        with patch.object(pixel_labels, "_read_regions", side_effect=read):
            pixel_labels.report(self.catalog, cid, sha, read_pixels=True)
        checked = pixel_labels.export(self.catalog, cid, sha)
        checked_pack = self.catalog.select_pack(dataset_import.load(self.catalog, checked)["pack"])
        cropped = hud_annotations.report_for(checked_pack, cid)
        self.assertEqual(cropped["fields"], [price])
        self.assertEqual({k: cropped[k] for k in screen}, screen)

    def test_bad_sample_does_not_publish_a_partial_pack(self):
        self.read_crop("75")
        archive = pixel_labels.export(self.catalog, self.frame["id"], self.frame["after_sha256"])
        invalid = BytesIO()
        with ZipFile(BytesIO(archive)) as original, ZipFile(invalid, "w") as edited:
            for name in original.namelist():
                data = original.read(name)
                if name == "manifest.json":
                    m = json.loads(data)
                    m["image"]["sha256"] = "1" * 64
                    data = json.dumps(m)
                edited.writestr(name, data)
        with self.assertRaises(ValueError):
            dataset_import.load(self.catalog, invalid.getvalue())
        self.assertEqual([x["id"] for x in self.catalog.available_packs()], ["base"])
