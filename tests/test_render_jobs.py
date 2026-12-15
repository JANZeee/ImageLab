"""Offline regression tests for image dispatch, paid-call fencing and receipt recovery."""
import base64
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import job_center, lab, scene_generation, tasks
from game_edit import render_jobs as render
from game_edit.catalog import Catalog, RevisionConflict
from game_edit.job_queue import JobQueue


def png(color):
    data = BytesIO()
    Image.new("RGB", (96, 64), color).save(data, "PNG")
    return data.getvalue()


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings")}))
        (self.root / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.c = Catalog(self.root, self.root / "runs")
        self.queue = self.c.job_queue
        self.image = png("navy")
        self.upload = {"source_image": "data:image/png;base64," + base64.b64encode(self.image).decode()}
        self.data = {"request_id": "gen", "prompt": "private prompt", "reference_policy": "none",
                     "use_game_memory": False}
        self.enterContext(patch.object(render.resource_scheduler, "try_reserve",
                                       side_effect=lambda *args: nullcontext(None)))
        for obj in (scene_generation, lab):
            self.enterContext(patch.object(obj, "image_key", return_value="mock"))
        self.draw = self.enterContext(patch.object(scene_generation.gemini, "generate_image_with_details",
                                                  return_value=(self.image, {})))
        self.review = self.enterContext(patch.object(lab, "check_case", side_effect=lambda c, image, role: image))
        self.hud = self.enterContext(patch.object(lab.hud_annotations, "read_visible", side_effect=lambda c, image: image))
        self.enterContext(patch("game_edit.pixel_labels.anchored", return_value=[]))

    def submit(self, route="generations", data=None):
        receipt = render.submit(self.c, "/api/" + route, self.data if data is None else data)
        return receipt["job_id"].split(":")[1]

    def run_next(self, ident):
        row = render._claim(self.queue)
        self.assertEqual(row["id"], ident)
        render.dispatch(self.c, row)
        return render.status(self.c, ident)

    def test_duplicate_tabs_and_payload_collision_are_fenced(self):
        with ThreadPoolExecutor(4) as pool:
            ids = list(pool.map(lambda _: self.submit(), range(12)))
        self.assertEqual(len(set(ids)), 1)
        with self.assertRaises(RevisionConflict):
            self.submit(data={**self.data, "prompt": "other"})
        self.assertEqual(len(list((self.c.runs / "image-requests").iterdir())), 1)
        self.assertEqual(self.run_next(ids[0])["state"], "ready")
        self.assertEqual(self.submit(), ids[0])
        self.assertIsNone(render._claim(self.queue))
        self.assertEqual(self.draw.call_count, 1)
        self.assertNotIn("private prompt", json.dumps(job_center.overview(self.c)))

    def test_settings_and_credentials_never_enter_render_log(self):
        for route, data in [("settings", {}), ("generations", {"reference": {"api_key": "dummy"}}),
                            ("generations", {"Authorization": "dummy"})]:
            with self.assertRaises(ValueError):
                self.submit(route, data)
        self.assertFalse((self.c.runs / "image-requests").exists())

    def test_pause_resume_and_legacy_migration(self):
        with self.queue.connect() as db:
            db.execute("DROP TABLE renders")
            db.execute("DROP TABLE integrity_reports")
            db.execute("PRAGMA user_version=2")
        self.queue.pause("annotations")
        self.queue = self.c._queue = JobQueue(self.c.runs)
        self.assertTrue(self.queue.snapshot()["annotations"]["paused"])
        self.queue.pause("render")
        ident = self.submit("screenshots", self.upload)
        self.assertIsNone(render._claim(self.queue))
        self.assertEqual(render.status(self.c, ident)["reason"], "paused")
        self.queue.pause("render", False)
        response = self.run_next(ident)
        self.assertEqual(response["state"], "ready")
        self.assertFalse((render._folder(self.c, ident) / "request.json").exists())
        self.assertEqual(self.queue.snapshot()["render"]["counts"], {"ready": 1})

    def test_cancel_before_draw_reuses_saved_hud_plan(self):
        ident = self.submit(data={**self.data, "plan_hud": True})

        def prepare(*a, **kw):
            render.control(self.c, ident, "cancel")
            return {"mode": "visual_only", "model": "fixture", "fields": []}

        with patch.object(scene_generation.hud_plan, "prepare", side_effect=prepare) as planner:
            self.assertEqual(self.run_next(ident)["state"], "cancelled")
            self.draw.assert_not_called()
            render.control(self.c, ident, "retry")
            self.assertEqual(self.run_next(ident)["state"], "ready")
            planner.assert_called_once()
        self.draw.assert_called_once()

    def test_cancel_during_edit_retains_pixels_and_runs_only_missing_review(self):
        c = self.c.import_screenshot(self.upload)
        ident = self.submit("edits/gemini", {"case_id": c["id"], "frame": "after", "instruction": "lighten sky"})

        def edit(*a, **kw):
            render.control(self.c, ident, "cancel")
            return png("blue")

        with patch.object(lab, "edit_image", side_effect=edit) as editor, patch.object(lab, "review_edit") as v:
            self.assertEqual(self.run_next(ident)["state"], "cancelled")
            only = job_center.overview(self.c)["jobs"]
            self.assertEqual(len(only), 1)
            self.assertTrue(only[0]["case_id"])
            v.assert_not_called()
            self.hud.assert_not_called()
            render.control(self.c, ident, "retry")
            result = self.run_next(ident)["result"]
            self.assertEqual(result["case"]["id"], only[0]["case_id"])
            editor.assert_called_once()
            self.review.assert_called_once()
            self.assertEqual(self.review.call_args.args[-1], "recheck")
            self.hud.assert_called_once()

    def test_recheck_failure_does_not_lose_draw_and_stale_claim_cannot_finish_twice(self):
        self.review.side_effect = OSError("test")
        ident = self.submit()
        old = render._claim(self.queue)
        render.dispatch(self.c, old)
        self.assertEqual(render.status(self.c, ident)["reason"], "checkpoint")
        render.control(self.c, ident, "retry")
        with self.assertRaises(RevisionConflict):
            render.control(self.c, ident, "retry")
        render._finish(self.queue, old, "ready")
        self.assertEqual(render.status(self.c, ident)["state"], "queued")
        self.review.side_effect = lambda c, image, role: image
        self.assertEqual(self.run_next(ident)["state"], "ready")
        self.assertEqual(self.review.call_count, 2)
        self.draw.assert_called_once()
        self.hud.assert_called_once()

    def test_source_or_payload_mutation_never_reaches_model(self):
        c = self.c.import_screenshot(self.upload)
        ident = self.submit("edits/gemini", {"case_id": c["id"], "frame": "after", "instruction": "lighten sky"})
        self.c.get(c["id"]).asset("after").write_bytes(png("red"))
        with patch.object(lab, "edit_image") as draw:
            self.assertEqual(self.run_next(ident)["status"], 409)
            draw.assert_not_called()
        ident = self.submit()
        p = render._folder(self.c, ident) / "request.json"
        p.write_bytes(p.read_bytes().replace(b"private prompt", b"changed prompt"))
        self.assertEqual(self.run_next(ident)["status"], 409)
        self.draw.assert_not_called()

    def test_post_handoff_recovery_invalidates_integrity_on_retry(self):
        ident = self.submit()
        with patch.object(lab, "queue_frame", side_effect=OSError):
            self.assertEqual(self.run_next(ident)["reason"], "checkpoint")
        render.control(self.c, ident, "retry")
        result = self.run_next(ident)["result"]
        self.draw.assert_called_once()
        self.review.assert_called_once()
        self.hud.assert_called_once()
        self.assertFalse(render._inspect_next(self.c))
        for lane in ("annotations", "digits", "perception"):
            self.queue.finish(self.queue.claim(lane), "failed")
        self.assertTrue(render._inspect_next(self.c))
        self.assertFalse(render._inspect_next(self.c))
        report = next(render.list_jobs(self.c, [], {}))
        self.assertEqual(report["case_id"], result["case"]["id"])
        self.assertEqual(report["integrity"], "review")
        with self.queue.connect() as db:
            db.execute("UPDATE jobs SET updated=updated+60,state='queued' WHERE lane='annotations'")
        self.assertIsNone(next(render.list_jobs(self.c, [], {}))["integrity"])
        self.assertFalse(render._inspect_next(self.c))

    def test_pack_isolation_sibling_drafts_and_ambiguous_result(self):
        folder = self.root / "packs" / "sample"
        folder.mkdir(parents=True)
        (folder / "pairs.json").write_text('{"version":1,"cases":[]}')
        pack = self.c.select_pack("sample")
        tid = tasks.create(self.c, {"request_id": "one"})["id"]
        ident = self.submit(data={**self.data, "task_id": tid})
        with self.assertRaises(RevisionConflict):
            self.submit(data={**self.data, "task_id": tid, "request_id": "second"})
        with self.assertRaises(KeyError):
            render.status(pack, ident)
        with self.assertRaises(RevisionConflict):
            render.control(pack, ident, "cancel")
        self.draw.side_effect = TimeoutError
        self.assertEqual(self.run_next(ident)["reason"], "uncertain_result")
        with self.assertRaises(RevisionConflict):
            render.control(self.c, ident, "retry")
        self.draw.assert_called_once()
