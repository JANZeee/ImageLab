"""Offline workbench tests for discovery intent, source publication and edit families."""
import base64
import json
import os
import tempfile
import unittest
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from game_edit import annotation_discovery, annotation_policy as policy, frame_annotations, job_center, job_scheduler
from game_edit import lab, render_jobs, scene_generation, tasks
from game_edit.catalog import Catalog, RevisionConflict


CUSTOM = {"mode": "custom", "prompt": "pedestrians, vehicles, vending machines and storefront text"}
AUTO = {"mode": "auto", "prompt": ""}


class DiscoveryPolicyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings"), "RAZERIMAGELAB_OCR_MODELS": ""}))
        (self.root / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
        self.c = Catalog(self.root, self.root / "runs")
        raw = BytesIO()
        Image.new("RGB", (96, 64), "navy").save(raw, "PNG")
        self.png = raw.getvalue()
        self.upload = {"source_image": "data:image/png;base64," + base64.b64encode(self.png).decode()}
        self.generate = {"prompt": "Street after rain", "reference_policy": "none",
                         "use_game_memory": False, "request_id": "street"}
        self.enterContext(patch.object(render_jobs.resource_scheduler, "try_reserve",
                                       side_effect=lambda *args: nullcontext(None)))
        self.enterContext(patch.object(scene_generation, "image_key", return_value="offline"))
        self.enterContext(patch.object(lab, "image_key", return_value="offline"))
        self.draw = self.enterContext(patch.object(scene_generation.gemini, "generate_image_with_details",
                                                  return_value=(self.png, {})))
        self.review = self.enterContext(patch.object(lab, "check_case", side_effect=lambda c, case, role: case))
        self.enterContext(patch.object(lab.hud_annotations, "read_visible", side_effect=lambda c, case: case))
        self.enterContext(patch("game_edit.pixel_labels.anchored", return_value=[]))

    def process(self, route, data):
        return lab.process_image(self.c, "/api/" + route, dict(data))["case"]

    def edit(self, source):
        return self.process("edits/hud", {"case_id": source["id"], "frame": "after",
                                          "x": 1, "y": 2, "width": 15, "hp": 60})

    def config(self, case):
        return policy.policy(self.c, self.c.get(case["id"]), freeze=True)

    def offline_annotations(self):
        self.enterContext(patch.object(frame_annotations, "_ocr", return_value={"numeric_checks": []}))
        self.enterContext(patch.object(frame_annotations, "_gemini_words", return_value={"words": []}))
        self.enterContext(patch.object(frame_annotations, "_ground_words", return_value={"words": []}))
        self.enterContext(patch.object(frame_annotations, "_players", return_value={
            "objects": [], "coverage": "supported"}))
        self.proposal = {"categories": ["vehicle"], "summary": "Road", "text_scope": "none",
                         "truncated": False, "texts": [],
                         "objects": [{"label": "vehicle", "box_2d": [200, 100, 500, 300]}]}
        self.checks = {"checks": [{"id": "o1", "decision": "keep"}],
                       "object_coverage_complete": True, "coverage_note": ""}
        self.ask = self.enterContext(patch.object(annotation_discovery, "_ask"))
        self.ask.side_effect = lambda model, parts, schema: (
            self.proposal if schema == annotation_discovery._PLAN else self.checks)

    def run_annotation(self, case):
        job = self.c.job_queue.claim("annotations")
        self.assertEqual(job.cid, case["id"])
        job_scheduler.dispatch(self.c, job)
        return frame_annotations.status(self.c, job.cid, job.sha)

    def test_auto_plan_uses_measured_bodies_and_flags_missing_people(self):
        self.offline_annotations()
        layout = [{"category": "person", "bbox_xyxy": [100, 200, 300, 670]},
                  {"category": "person", "bbox_xyxy": [650, 200, 850, 670]}]
        case = self.process("generations", {**self.generate, "people_layout": layout, "annotation_request": AUTO})
        lab.queue_frame(self.c, {"case": case})
        self.proposal.update(categories=["person"], objects=[{"label":"person", "box_2d":[210, 110, 650, 310]}])
        report = self.run_annotation(case)
        observed = report["players"]["layout_check"]
        self.assertEqual(observed["matched"], 1)
        self.assertEqual(len(report["targets"]["objects"]), 1)
        self.assertIn("unconfirmed_layout", report["targets"]["review_reasons"])
        self.assertFalse(report["targets"]["yolo_available"])
        raw = frame_annotations.export(self.c, case["id"], case["after_sha256"])
        with ZipFile(BytesIO(raw)) as bundle:
            detail = json.loads(bundle.read("people-layout.json"))
            self.assertEqual(len(detail["verified_people"]), 1)
            self.assertEqual(detail["checks"][1]["status"], "unconfirmed")

    def test_validation_before_queue_and_before_drawing(self):
        for bad in (None, [], {}, {"mode": []}, {"mode": "unsupported"}, {"mode": "custom", "prompt": " \t"},
                    {"mode": "custom", "prompt": "x" * 2001}, {"mode": "auto", "prompt": "hidden text"},
                    {"mode": "custom", "prompt": "\ud800"}, {"mode": "custom", "prompt": "x\x00y"},
                    {**CUSTOM, "tool": "other"}):
            data = {**self.generate, "annotation_request": bad}
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                render_jobs.submit(self.c, "/api/generations", data)
            with self.assertRaises(ValueError):
                self.process("generations", data)
        with self.assertRaises(ValueError):
            self.process("edits/gemini", {"annotation_request": CUSTOM})
        self.draw.assert_not_called()
        self.assertFalse((self.c.runs / "image-requests").exists())

    def test_upload_inherits_across_restarts_edits_and_policy_changes(self):
        tid = tasks.create(self.c, {"request_id": "upload"})["id"]
        source = {**self.upload, "task_id": tid, "annotation_request": CUSTOM}
        original = self.process("screenshots", source)
        self.assertNotIn(CUSTOM["prompt"], json.dumps([original, tasks.list_tasks(self.c)]))
        self.assertEqual(original["id"], self.process("screenshots", source)["id"])
        with self.assertRaises(RevisionConflict):
            self.process("screenshots", {**source, "annotation_request": AUTO})
        self.c = Catalog(self.root, self.root / "runs")
        policy.save_defaults({"targets": "none", "ocr_engine": "vlm", "revision": "initial"})
        a, b = self.edit(original), self.edit(original)
        child = self.edit(a)
        first = self.config(original)
        self.assertEqual(first["targets"], "people")
        self.assertEqual(first["annotation_request"], CUSTOM)
        self.assertEqual([self.config(case) for case in (a, b, child)], [first] * 3)
        current = self.c.get(child["id"])
        legacy = {k: v for k, v in first.items() if k != "annotation_request"}
        second = policy.save_task(self.c, current, {**legacy, "targets": "vehicles"})
        self.assertEqual(second["annotation_request"], CUSTOM)
        third = policy.save_task(self.c, current, {**second, "annotation_request": {"mode": "auto"}})
        self.assertEqual(third["annotation_request"], AUTO)
        self.assertEqual(self.config(self.edit(b)), third)
        with self.assertRaises(RevisionConflict):
            policy.save_task(self.c, current, second)
        policy.save_task(self.c, current, {**third, "annotation_request": {"mode": "preset"}})
        self.assertNotIn("annotation_request", self.config(original))
        self.assertNotIn("annotation_request", self.config(self.process("screenshots", source)))
        self.assertNotIn("annotation_request", policy.defaults())

    def test_custom_generation_private_receipt_and_retry(self):
        request = {**self.generate, "annotation_request": CUSTOM}
        source = self.process("generations", request)
        self.assertEqual(self.config(self.edit(source))["annotation_request"], CUSTOM)
        self.assertEqual(source["id"], self.process("generations", request)["id"])
        with self.assertRaises(RevisionConflict):
            self.process("generations", {**request, "annotation_request": AUTO})
        self.draw.assert_called_once()
        for value in (self.draw.call_args, self.review.call_args, source,
                      (self.c.get(source["id"]).root / "case.json").read_text("utf-8")):
            self.assertNotIn(CUSTOM["prompt"], str(value))

    def test_durable_task_retry_reuses_draw_and_initial_policy(self):
        self.offline_annotations()
        tid = tasks.create(self.c, {"request_id": "draft"})["id"]
        data = {**self.generate, "task_id": tid, "annotation_request": CUSTOM}
        receipt = render_jobs.submit(self.c, "/api/generations", data)
        ident = receipt["job_id"].split(":")[1]
        self.assertNotIn(CUSTOM["prompt"], json.dumps(job_center.overview(self.c)))
        with self.assertRaises(RevisionConflict):
            render_jobs.submit(self.c, "/api/generations", {**data, "annotation_request": AUTO})
        self.review.side_effect = OSError("test interrupted review")
        render_jobs.dispatch(self.c, render_jobs._claim(self.c.job_queue))
        self.assertEqual(render_jobs.status(self.c, ident)["state"], "failed")
        self.c = Catalog(self.root, self.root / "runs")
        self.review.side_effect = lambda c, case, role: case
        render_jobs.control(self.c, ident, "retry")
        render_jobs.dispatch(self.c, render_jobs._claim(self.c.job_queue))
        result = render_jobs.status(self.c, ident)
        self.assertEqual(result["state"], "ready")
        case = result["result"]["case"]
        self.assertEqual(self.config(case)["annotation_request"], CUSTOM)
        self.draw.assert_called_once()
        self.assertNotIn(CUSTOM["prompt"], json.dumps(result))
        report = self.run_annotation(case)
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["discovery"]["prompt"], CUSTOM["prompt"])
        self.assertEqual(self.ask.call_count, 2)

    def test_queue_inherits_class_names_not_boxes_and_relabels_both_frames(self):
        self.offline_annotations()
        source = self.process("screenshots", {**self.upload, "annotation_request": AUTO})
        lab.queue_frame(self.c, {"case": source})
        initial = self.run_annotation(source)
        self.assertEqual(initial["status"], "ready")
        self.assertEqual(initial["discovery"]["mode"], "auto")
        self.proposal["objects"][0]["box_2d"] = [200, 120, 500, 320]
        child = self.edit(source)
        lab.queue_frame(self.c, {"case": child})
        updated = self.run_annotation(child)
        self.assertEqual(updated["status"], "ready")
        self.assertEqual(updated["annotation_policy"], initial["annotation_policy"])
        self.assertEqual(updated["targets"]["parent_case_id"], source["id"])
        self.assertNotEqual(updated["targets"]["objects"][0]["bbox_xyxy"],
                            initial["targets"]["objects"][0]["bbox_xyxy"])
        self.assertIn("vehicle", self.ask.call_args_list[2].args[1][0]["text"])
        action = frame_annotations.apply_policy(self.c, {
            "case_id": child["id"], "after_sha256": child["after_sha256"],
            **updated["annotation_policy"], "annotation_request": CUSTOM})
        self.assertEqual(action["queued"], 2)
        for case in (source, child):
            result = self.run_annotation(case)
            self.assertEqual(result["discovery"]["prompt"], CUSTOM["prompt"])
            with ZipFile(BytesIO(frame_annotations.export(self.c, case["id"], case["after_sha256"]))) as archive:
                self.assertEqual(json.loads(archive.read("discovery.json")), result["discovery"])
                self.assertEqual(json.loads(archive.read("targets.json")), result["targets"])

    def test_missing_text_review_does_not_erase_verified_edit_boxes(self):
        self.offline_annotations()
        source = self.process("screenshots", {**self.upload, "annotation_request": AUTO})
        lab.queue_frame(self.c, {"case": source})
        original = self.run_annotation(source)
        child = self.edit(source)
        lab.queue_frame(self.c, {"case": child})
        self.proposal["objects"][0]["box_2d"] = [200, 115, 500, 320]
        self.proposal["texts"] = [{"text": "STORE", "box_2d": [10, 100, 120, 220]}]
        result = self.run_annotation(child)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["discovery"]["unresolved_ids"], ["t1"])
        self.assertEqual(len(result["targets"]["objects"]), 1)
        self.assertNotEqual(result["targets"]["objects"][0]["bbox_xyxy"],
                            original["targets"]["objects"][0]["bbox_xyxy"])
        self.assertFalse(result["targets"]["yolo_available"])
        raw = frame_annotations.export(self.c, child["id"], child["after_sha256"])
        with ZipFile(BytesIO(raw)) as archive:
            self.assertNotIn("discovery-retry.json", archive.namelist())
            self.assertNotIn("STORE", archive.read("discovery.json").decode())
            self.assertEqual(len(json.loads(archive.read("targets.json"))["objects"]), 1)
        self.ask.reset_mock()
        self.checks["checks"] = [{"id":"t1", "decision":"keep", "text":"STORE"}]
        frame_annotations.enqueue(self.c, child["id"], child["after_sha256"], retry=True, retry_only=True)
        repaired = self.run_annotation(child)
        self.assertEqual(self.ask.call_count, 1)
        self.assertEqual(repaired["status"], "ready")
        self.assertEqual(repaired["targets"]["objects"], result["targets"]["objects"])
        self.assertEqual(repaired["discovery"]["texts"][0]["text"], "STORE")

    def test_discovery_job_progress_failure_and_independent_retry(self):
        self.offline_annotations()
        old = self.process("screenshots", self.upload)
        lab.queue_frame(self.c, {"case": old})
        self.assertEqual(self.run_annotation(old)["status"], "ready")
        self.ask.assert_not_called()
        source = self.process("screenshots", {**self.upload, "annotation_request": CUSTOM})
        lab.queue_frame(self.c, {"case": source})
        self.ask.side_effect = [TimeoutError(), self.proposal, self.checks]
        queue = self.c.job_queue
        with patch.object(queue, "progress", wraps=queue.progress) as progress:
            failed = self.run_annotation(source)
        self.assertEqual(failed["status"], "partial")
        self.assertIn("discovery", [call.args[1] for call in progress.call_args_list])
        row = next(item for item in queue.rows("base") if item["cid"] == source["id"]
                   and item["lane"] == "annotations")
        self.assertEqual(row["reason"], "missing:discovery")
        job_center._retry(self.c, row["run_id"])
        retried = self.run_annotation(source)
        self.assertEqual(retried["status"], "ready")
        self.assertEqual(retried["annotation_policy"]["annotation_request"], CUSTOM)
        self.assertEqual(self.ask.call_count, 3)
        self.draw.assert_not_called()

    def test_old_calls_and_unrelated_demo_edits_remain_separate(self):
        for data in (self.upload, {**self.upload, "annotation_request": {"mode": "preset"}}):
            self.assertNotIn("annotation_request", self.config(self.process("screenshots", data)))
        automatic = self.process("screenshots", {**self.upload, "annotation_request": {"mode": "auto"}})
        self.assertEqual(self.config(automatic)["annotation_request"], AUTO)
        original = self.process("screenshots", self.upload)
        self.assertNotIn("annotation_request", self.config(original))
        demo = {"source_kind": "model_edit", "parent_case_id": "example", "parent_frame": "after"}
        a = self.c.save(self.png, self.png, demo)
        b = self.c.save(self.png, self.png, demo)
        policy.save_task(self.c, self.c.get(a["id"]), {**self.config(a), "annotation_request": CUSTOM})
        self.assertEqual(self.config(self.edit(a))["annotation_request"], CUSTOM)
        self.assertNotIn("annotation_request", self.config(b))
        self.draw.assert_not_called()

    def test_sidecar_is_bound_and_never_published_separately(self):
        source = {**self.upload, "annotation_request": CUSTOM}
        with patch.object(policy, "write_json", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.process("screenshots", source)
        self.assertFalse(list(self.c.imports.glob("local-*")))
        first = self.process("screenshots", source)
        other = self.process("screenshots", {**self.upload, "annotation_request": AUTO})
        sidecar = self.c.get(first["id"]).root / policy.INITIAL_POLICY
        path = self.c.get(other["id"]).root / policy.INITIAL_POLICY
        path.write_bytes(sidecar.read_bytes())
        with self.assertRaises(RevisionConflict):
            self.config(other)
