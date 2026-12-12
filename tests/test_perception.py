import base64
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from PIL import Image

from game_edit import dataset_import, frame_annotations, hud_annotations, page_plan, perception
from game_edit.catalog import Catalog, RevisionConflict
from game_edit import perception_review


class PerceptionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(root, root / "runs")
        buf = BytesIO()
        Image.new("RGB", (16, 8), "gray").save(buf, format="PNG")
        self.case = self.catalog.save(buf.getvalue(), buf.getvalue(), {"source_kind":"generated_scene",
            "objects":[], "generation":{"hud_plan":{"fields":[]}}, "title":"unit", "group":"game", "split":"dev"})
        self.args = self.catalog, self.case["id"], self.case["after_sha256"]
        self.rows = [{"field":"speed", "status":"matched", "bbox_xyxy":[0, 0, 4, 4]},
                     {"field":"rank", "status":"needs_review"}]
        self.enterContext(patch.object(perception.pixel_labels,"report",return_value={"rows": self.rows}))
        self.depth = self.enterContext(patch.object(perception.models,"depth",
                                           return_value=np.arange(128, dtype=np.float32).reshape(8,16)))
        def segment(image):
            arr = np.ones((8, 16), np.uint16)
            return arr.copy(), arr.copy(), {1:(1,.98)}, {1:"person"}
        self.panoptic = self.enterContext(patch.object(perception.models,"panoptic",side_effect=segment))
        self.enterContext(patch.object(perception.perception_review, "review", return_value={
            "status":"reviewed", "rows":[{"id":1, "status":"supported", "evidence":"visible"}]}))

    def build(self):
        perception.enqueue(*self.args)
        perception.process(*self.args)
        return perception.artifact(*self.args, "perception.zip")

    def test_roundtrip_and_hud_exclusion(self):
        raw = self.build()
        with ZipFile(BytesIO(raw)) as z:
            values = np.load(BytesIO(z.read("depth.npy")),allow_pickle=False)
            self.assertTrue(np.isnan(values[:4,:4]).all())
            labels = json.loads(z.read("labels.json"))
            self.assertEqual(labels["verified_hud"], self.rows[:1])
            self.assertEqual(labels["instances"][0]["area"], 112)
        pack = dataset_import.load(self.catalog, raw)
        reopened = self.catalog.select_pack(pack["pack"])
        self.assertEqual(perception.artifact(reopened,*self.args[1:],"perception.zip"),raw)
        self.assertTrue(perception.status(reopened,*self.args[1:])["archived"])
        perception.enqueue(*self.args)
        perception.process(*self.args)
        self.depth.assert_called_once()
        with self.assertRaises(RevisionConflict):
            perception.enqueue(self.catalog,self.case["id"],"0"*64)

    def test_partial_failure_can_retry_without_regenerating_rgb(self):
        self.depth.side_effect = RuntimeError("estimator unavailable")
        self.build()
        self.assertEqual(perception.status(*self.args)["status"],"partial")
        self.depth.side_effect = None
        perception.enqueue(*self.args,retry=True)
        perception.process(*self.args)
        self.assertEqual(perception.status(*self.args)["status"],"ready")

    def test_upload_waits_for_hud_then_exports_one_bundle_for_current_screen(self):
        pair = self.catalog.get(self.case["id"])
        case = self.catalog.import_screenshot({"source_image": "data:image/png;base64," +
                                               base64.b64encode(pair.asset("after").read_bytes()).decode()})
        args = self.catalog, case["id"], case["after_sha256"]
        frame_annotations.enqueue(*args)
        perception.enqueue(*args)
        perception.process(*args)
        self.assertEqual(perception.status(*args)["status"], "processing")
        self.panoptic.assert_not_called()

        readout = {"case_id":case["id"], "image_sha256":case["after_sha256"], "image_size":[16,8],
                   "screen_type":"racing_gameplay", "regions":[{"id":"speed", "bbox_xyxy":[9,6,16,8]}], "fields":[]}
        with patch.object(hud_annotations, "with_saved", side_effect=lambda _, data, pair: {**data, "hud_readings":readout}):
            perception.process(*args)
            with ZipFile(BytesIO(perception.artifact(*args, "perception.zip"))) as z:
                manifest = json.loads(z.read("manifest.json"))
                self.assertEqual(manifest["case_id"], case["id"])
                self.assertEqual(manifest["hud_readings_sha256"], perception._hud_signature(readout))
                self.assertEqual(manifest["page_plan"]["page_type"], "gameplay")
                self.assertTrue({"depth.npy", "semantic.png", "instances.png", "ui-layout.json"} <= set(z.namelist()))

    def test_upload_menu_keeps_layout_and_skips_world_estimators(self):
        reading = {"screen_type":"main_menu", "regions":[], "fields":[]}
        plan = perception.perception_pages.effective_plan({"source_kind":"screenshot"}, reading)
        self.assertEqual(plan["page_type"], "main_menu")
        self.assertEqual(set(plan["modalities"].values()), {"not_applicable"})

    def test_changed_hud_during_estimation_requeues_and_never_exports_stale_mask(self):
        report = {"case_id":self.case["id"], "image_sha256":self.case["after_sha256"], "image_size":[16,8],
                  "screen_type":"gameplay", "regions":[], "fields":[]}
        updated = {**report, "regions":[{"id":"speed", "bbox_xyxy":[8,6,16,8]}]}
        def read_case(_, data, pair):
            return {**data, "hud_readings": dict(report)}
        def depth(_):
            report.update(updated)
            return np.arange(128, dtype=np.float32).reshape(8,16)
        self.depth.side_effect = depth
        with patch.object(hud_annotations, "with_saved", side_effect=read_case):
            perception.enqueue(*self.args)
            perception.process(*self.args)
            self.assertEqual(perception.status(*self.args)["status"],"processing")
            with self.assertRaises(RevisionConflict):
                perception.artifact(*self.args, "perception.zip")
            perception.process(*self.args)
            self.assertEqual(perception.status(*self.args)["status"],"ready")
            with ZipFile(BytesIO(perception.artifact(*self.args, "perception.zip"))) as z:
                self.assertEqual(json.loads(z.read("ui-layout.json"))["regions"], updated["regions"])
        self.assertEqual(self.depth.call_count, 2)

    def test_bad_segmentation_does_not_discard_valid_depth(self):
        self.panoptic.side_effect = ValueError("invalid model output")
        raw = self.build()
        self.assertEqual(perception.status(*self.args)["status"], "partial")
        with ZipFile(BytesIO(raw)) as z:
            self.assertIn("depth.npy", z.namelist())
            self.assertFalse({"semantic.png", "instances.png"} & set(z.namelist()))
            self.assertEqual(json.loads(z.read("labels.json"))["instances"], [])
        dataset_import.load(self.catalog, raw)

    def test_new_screen_read_invalidates_previous_bundle_and_reopens_with_its_regions(self):
        self.build()
        pair = self.catalog.get(self.case["id"])
        screen = {"screen_type": "inventory", "screen_label": "Inventory", "regions": [], "fields": []}
        pair.data["hud_readings"] = {**screen, "case_id": pair.data["id"], "image_sha256": pair.data["after_sha256"],
                                     "image_size": [16, 8]}
        (pair.root / "case.json").write_text(json.dumps(pair.data))
        self.assertEqual(perception.status(*self.args)["status"], "not_started")
        with self.assertRaises(RevisionConflict):
            perception.artifact(*self.args, "labels.json")
        raw = self.build()
        reopened = self.catalog.select_pack(dataset_import.load(self.catalog, raw)["pack"])
        hud = hud_annotations.report_for(reopened, self.case["id"])
        self.assertEqual({k: hud[k] for k in screen}, screen)
        self.assertEqual(self.build(), raw)
        self.assertEqual(self.depth.call_count, 2)

    def route(self, depth, segmentation, world_boxes=None, *, screen="shop", observed=None):
        pair = self.catalog.get(self.case["id"])
        pair.data["generation"]["page_plan"] = {
            "version":1, "game":"test", "page_type":screen, "fields":["item_price"],
            "modalities":{"depth":depth,"semantic":segmentation,"instances":segmentation}}
        pair.data["hud_readings"] = {
            "case_id":self.case["id"], "image_sha256":self.case["after_sha256"], "image_size":[16,8],
            "screen_type":observed or screen, "regions":[{"id":"price","label":"Price","bbox_xyxy":[7,0,11,8]}],
            "visible_world_boxes_xyxy":world_boxes or [], "fields":[]}
        (pair.root / "case.json").write_text(json.dumps(pair.data))

    def test_flat_menu_skips_world_models_and_roundtrips_layout(self):
        self.route("not_applicable", "not_applicable", screen="main_menu")
        raw = self.build()
        self.depth.assert_not_called()
        self.panoptic.assert_not_called()
        status = perception.status(*self.args)
        self.assertEqual(status["modalities"]["semantic"]["status"], "not_applicable")
        self.assertEqual(status["status"], "ready")
        with ZipFile(BytesIO(raw)) as z:
            self.assertFalse({"depth.npy","semantic.png","instances.png"} & set(z.namelist()))
            self.assertEqual(json.loads(z.read("ui-layout.json"))["regions"][0]["id"], "price")
            self.assertEqual(json.loads(z.read("manifest.json"))["models"], {})
        reopened = self.catalog.select_pack(dataset_import.load(self.catalog, raw)["pack"])
        self.assertEqual(perception.artifact(reopened,*self.args[1:],"perception.zip"), raw)

    def test_final_frame_reader_converts_world_rectangles_to_pixel_xyxy(self):
        from game_edit import hud_discovery
        reading = hud_discovery.normalize({"screen_type":"shop", "regions":[],
            "visible_world_boxes_2d":[[250,500,875,750], [-1,0,200,200]]}, (80,40))
        self.assertEqual(reading["visible_world_boxes_xyxy"], [[40,10,60,35]])

    def test_overlay_only_supports_positive_world_rectangles_less_ui(self):
        self.route("visible_world", "visible_world", [[6, 1, 15, 7]])
        raw = self.build()
        with ZipFile(BytesIO(raw)) as z:
            valid = np.asarray(Image.open(BytesIO(z.read("world-valid.png")))) > 0
            self.assertEqual(valid.sum(), 30)
            self.assertTrue(valid[1:7, 11:15].all())
            self.assertFalse(valid[:, 7:11].any())
            depth = np.load(BytesIO(z.read("depth.npy")), allow_pickle=False)
            self.assertTrue(np.array_equal(np.isfinite(depth),valid))
            for name in ("semantic.png", "instances.png"):
                self.assertFalse(np.asarray(Image.open(BytesIO(z.read(name))))[~valid].any())
        reopened = self.catalog.select_pack(dataset_import.load(self.catalog, raw)["pack"])
        self.assertEqual(perception.status(reopened, *self.args[1:])["modalities"]["depth"]["status"], "available")

    def test_policy_change_invalidates_existing_bundle_and_ambiguous_overlay_skips_models(self):
        self.route("scene", "scene")
        self.build()
        self.route("visible_world", "visible_world")  # Identical RGB and HUD receipt.
        self.assertEqual(perception.status(*self.args)["status"], "not_started")
        self.build()
        self.depth.assert_called_once()
        self.panoptic.assert_called_once()
        status = perception.status(*self.args)
        self.assertEqual(status["modalities"]["instances"]["status"], "insufficient_evidence")

    def test_changed_edit_uses_observed_page_not_its_parent_world_policy(self):
        parent = {"version":1, "game":"openttd", "page_type":"gameplay", "fields":[],
                  "modalities":{"depth":"not_applicable","semantic":"scene","instances":"scene"}}
        case = {"after_sha256":"c"*64, "generation_origin":{"page_plan":parent,"image_sha256":"a"*64}}
        plan = perception.perception_pages.effective_plan(case, {"screen_type":"main_menu"})
        self.assertEqual(plan["page_type"], "main_menu")
        self.assertEqual(set(plan["modalities"].values()), {"not_applicable"})
        unknown = perception.perception_pages.effective_plan(case, {})
        self.assertEqual(unknown["page_type"], "unknown")
        self.assertEqual(set(unknown["modalities"].values()), {"not_applicable"})

    def test_gameplay_screen_alias_preserves_edited_scene_policy(self):
        parent = page_plan.classify("a playable paper puzzle", override={"game":"Fallow Folds", "page_type":"gameplay"})
        case = {"after_sha256":"c"*64, "generation_origin":{"page_plan":parent, "image_sha256":"a"*64}}
        for screen_type in ("puzzle_game_play", "main_game_view", "in_game_exploration"):
            with self.subTest(screen_type=screen_type):
                self.assertEqual(perception.perception_pages.effective_plan(case, {"screen_type":screen_type}), parent)

    def test_2d_play_has_segmentation_without_depth_and_contradictory_screen_abstains(self):
        self.route("not_applicable", "scene", screen="gameplay")
        with ZipFile(BytesIO(self.build())) as z:
            self.assertIn("semantic.png", z.namelist())
            self.assertNotIn("depth.npy", z.namelist())
        self.depth.assert_not_called()
        self.route("scene", "scene", screen="gameplay", observed="main_menu")
        self.build()
        self.depth.assert_not_called()
        self.panoptic.assert_called_once()
        self.assertEqual(perception.status(*self.args)["modalities"]["semantic"]["reason"],
                         "final_screen_contradicts_page_plan")

    def test_full_frame_gameplay_summary_leaves_world_pixels_available(self):
        self.route("scene", "scene", screen="gameplay")
        pair = self.catalog.get(self.case["id"])
        pair.data["hud_readings"]["regions"].append({"id":"screen_header", "label":"Screen header", "bbox_xyxy":[0,0,16,8]})
        (pair.root / "case.json").write_text(json.dumps(pair.data))
        raw = self.build()
        with ZipFile(BytesIO(raw)) as z:
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(manifest["viewport_regions"], ["screen_header"])
            self.assertEqual(manifest["modalities"]["semantic"]["status"], "available")
            valid = np.asarray(Image.open(BytesIO(z.read("world-valid.png")))) > 0
            self.assertTrue(valid[:,11:].all())
            self.assertFalse(valid[:,7:11].any())
        dataset_import.load(self.catalog, raw)

    def test_partial_game_viewport_excludes_sidebar_but_keeps_playable_area(self):
        self.route("scene", "scene", screen="gameplay", observed="main_game_view")
        pair = self.catalog.get(self.case["id"])
        pair.data["hud_readings"]["regions"].extend([
            {"id":"full_ui", "label":"Game interface", "bbox_xyxy":[0,0,16,8]},
            {"id":"game_screen", "label":"Game screen", "bbox_xyxy":[0,0,12,8]},
            {"id":"side_panel", "label":"Side panel", "bbox_xyxy":[12,0,16,8]},
        ])
        (pair.root / "case.json").write_text(json.dumps(pair.data))
        raw = self.build()
        with ZipFile(BytesIO(raw)) as z:
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(manifest["viewport_regions"], ["full_ui", "game_screen"])
            self.assertEqual(manifest["viewport_policy"], 2)
            valid = np.asarray(Image.open(BytesIO(z.read("world-valid.png")))) > 0
            self.assertTrue(valid[4:, :7].all())
            self.assertFalse(valid[:4, :4].any())
            self.assertFalse(valid[:, 12:].any())
        dataset_import.load(self.catalog, raw)

    def test_hud_exclusion_uses_observed_plate_and_ignores_unverified_boxes(self):
        image = Image.new("RGB", (40, 24), "green")
        field = {"key":"speed", "status":"observed","panel_outline_xy":[[4,4],[20,4],[17,11],[2,11]]}
        pending = {"status":"needs_review","bbox_xyxy":[22,12,40,24]}
        with patch("game_edit.point_segmenter.is_available", return_value=False):
            mask, plates = perception._coverage(image, [], {"rows":[pending]}, [field, field])
        self.assertEqual(len(plates),1)
        self.assertEqual(mask[8,8],255)
        self.assertEqual(mask[4,2],0)
        self.assertEqual(mask[17,30],0)
        with Image.open(BytesIO(perception._preview(np.zeros_like(mask),mask))) as im:
            self.assertEqual(im.getpixel((8,8))[-1],0)
            self.assertEqual(im.getpixel((30,17))[-1],255)

    def test_verified_speed_and_unit_are_one_planned_widget(self):
        panel = {"key":"speed", "panel_xyxy_1000":[0,0,500,500]}
        speed = {"field":"speed", "status":"matched", "source":"hud_renderer", "candidate":"164 KM/H"}
        unit = {"field":"speed_unit", "status":"matched", "source":"hud_reading", "candidate":"KM/H", "bbox_xyxy":[2,3,7,9]}
        lap = {**unit, "field":"lap", "bbox_xyxy":[60,70,75,85]}
        gear = {**unit, "field":"gear", "candidate":"D"}
        self.assertEqual(perception._verified_fields([speed,unit,lap,gear],[panel],(100,100)),[speed,lap,gear])

    def test_tampered_map_is_rejected_before_dataset_publication(self):
        changed = BytesIO()
        with ZipFile(BytesIO(self.build())) as original, ZipFile(changed,"w") as altered:
            for name in original.namelist():
                altered.writestr(name, b"wrong pixels" if name == "instances.png" else original.read(name))
        with self.assertRaisesRegex(ValueError, "摘要"):
            dataset_import.load(self.catalog,changed.getvalue())


class InstanceReviewTest(unittest.TestCase):
    def test_matching_ids_required_and_success_reused(self):
        frame = Image.new("RGB",(64,48),"white")
        objects = [{"instance_id":3,"category":"person","bbox_xyxy":[3,4,30,32],"area":500}]
        def answer(i):
            return [{"type":"text","text":json.dumps({"rows":[{"id":i,"status":"uncertain","evidence":"occluded"}]})}]
        with tempfile.TemporaryDirectory() as tmp, patch.object(perception_review,"gemini_key",return_value="test"), \
             patch.object(perception_review.gemini,"interact",side_effect=[answer(9),answer(3)]) as call:
            args = frame, objects, "a"*64, Path(tmp)
            with self.assertRaises(ValueError):
                perception_review.review(*args)
            result = perception_review.review(*args)
            self.assertEqual(result["rows"][0]["status"],"uncertain")
            self.assertEqual(perception_review.review(*args),result)
            self.assertEqual(call.call_count,2)
