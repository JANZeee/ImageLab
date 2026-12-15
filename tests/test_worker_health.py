"""Image worker observation, cross-process lock ownership and disk admission."""

import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from game_edit import job_scheduler, render_jobs, resource_scheduler as resources, worker_health
from game_edit.catalog import Catalog


class WorkerHealthTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "RAZERIMAGELAB_SETTINGS_DIR": str(self.root / "settings"),
            "IMAGELAB_DISK_RESERVE_MB": "512", "IMAGELAB_WORKER_TIMEOUT_SECONDS": "60",
        }))
        self.c = Catalog(self.root, self.root / "runs")
        self.disk = SimpleNamespace(free=2048 * 1024**2)
        self.usage = self.enterContext(patch.object(resources.shutil, "disk_usage", return_value=self.disk))
        self.enterContext(patch.object(resources, "_sensors", side_effect=lambda: {
            "cpu_count": 8, "cpu_percent": 25, "memory_total_mb": 16384,
            "memory_available_mb": 8192, "gpu_available_mb": None, "gpu_total_mb": None,
        }))

    def wait(self, fn, timeout=6):
        end = time.monotonic() + timeout
        while not fn():
            if time.monotonic() >= end:
                self.fail(repr(worker_health.snapshot(self.c)))
            time.sleep(.025)

    def worker(self, *args):
        w = job_scheduler.Worker(*args)
        self.addCleanup(w.set)
        return w

    def test_inactive_health_is_read_only_and_does_not_create_a_queue(self):
        summary = worker_health.snapshot(self.c)
        self.assertEqual(summary["status"], "inactive")
        self.assertTrue(all(s["state"] == "inactive" for s in summary["lanes"].values()))
        self.assertNotIn(str(self.root), json.dumps(summary))
        self.assertFalse(self.c.runs.exists())
        os.environ.update(IMAGELAB_DISK_RESERVE_MB="oops", IMAGELAB_WORKER_TIMEOUT_SECONDS="bad")
        fallback = worker_health.snapshot(self.c)
        self.assertEqual((fallback["disk_reserve_mb"], fallback["timeout_seconds"]), (512, 900))

    def test_live_http_service_exposes_disk_warning_and_recovers_without_restart(self):
        from game_edit.lab import LabServer

        (self.root / "pairs.json").write_text('{"version": 1, "cases": []}')
        with LabServer(0, self.c) as server:
            server.start_workers()
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def get(path):
                conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=8)
                try:
                    conn.request("GET", path)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    return json.loads(response.read())
                finally:
                    conn.close()

            try:
                self.wait(lambda: all(row["state"] == "idle"
                                      for row in worker_health.snapshot(self.c)["lanes"].values()))
                self.disk.free = 2 * 1024**2
                health = get("/api/health")
                self.assertEqual(health["status"], "ok")
                self.assertEqual(health["worker_health"]["status"], "degraded")
                view = get("/api/jobs")
                self.assertEqual(view["resources"]["pressure"], "low_disk")
                self.assertEqual(view["worker_health"]["issues"], ["low_disk"])
                self.disk.free = 1024**3
                self.assertEqual(get("/api/health")["worker_health"]["status"], "ok")
            finally:
                server.shutdown()
                thread.join(3)

    def test_low_disk_delays_claim_for_both_dispatchers_then_recovers_once(self):
        q = self.c.job_queue
        marker = self.root / "pending.json"
        marker.write_text("{}")
        q.put("annotations", "base", "frame", "a" * 64, marker)
        render = render_jobs.submit(self.c, "/api/generations", {"prompt": "private"})
        ident = render["job_id"].split(":")[1]
        self.disk.free = 511 * 1024**2
        annotate = self.enterContext(patch.object(job_scheduler, "dispatch",
            side_effect=lambda _, job: q.finish(job, "ready")))
        draw = self.enterContext(patch.object(render_jobs, "dispatch",
            side_effect=lambda _, row: render_jobs._finish(q, row, "cancelled")))
        self.worker(self.c, "annotations")
        self.worker(self.c, "render", render_jobs._drain)
        self.wait(lambda: all(worker_health.snapshot(self.c)["lanes"][k]["state"] == "idle"
                              for k in ("render", "annotations")))
        self.assertEqual(worker_health.snapshot(self.c)["issues"], ["low_disk"])
        self.assertEqual(render_jobs.status(self.c, ident)["reason"], "low_disk")
        with q.connect() as db:
            self.assertEqual(tuple(db.execute("SELECT state,claims FROM jobs").fetchone()), ("queued", 0))
            self.assertEqual(tuple(db.execute("SELECT state,token FROM renders").fetchone()), ("queued", None))
        self.assertFalse(annotate.called or draw.called)
        self.disk.free = 512 * 1024**2
        self.wait(lambda: q.snapshot()["annotations"]["counts"] == {"ready": 1}
                  and q.snapshot()["render"]["counts"] == {"cancelled": 1})
        self.assertEqual(worker_health.snapshot(self.c)["status"], "ok")
        annotate.assert_called_once()
        draw.assert_called_once()

    def test_disk_error_holds_new_video_analysis_but_does_not_revoke_active_lease(self):
        with resources.try_reserve(self.c.runs, "annotations") as active:
            self.assertIsNone(active)
            self.usage.side_effect = PermissionError()
            self.assertEqual(worker_health.snapshot(self.c)["issues"], ["disk_unavailable"])
            with resources.try_reserve(self.c.runs, "video_analysis") as reason:
                self.assertEqual(reason, "disk_unavailable")
            self.usage.side_effect = None
            self.disk.free = 0
            self.assertEqual(resources.snapshot(self.c.runs)["active"], 1)
            with resources.try_reserve(self.c.runs, "video_analysis") as reason:
                self.assertEqual(reason, "low_disk")
        self.assertEqual(resources.snapshot(self.c.runs)["active"], 0)

    def test_stall_observation_never_retries_and_does_not_cross_workspaces(self):
        entered, resume = threading.Event(), threading.Event()
        calls = []

        def hold(catalog, row):
            render_jobs.Journal(catalog, row).progress("drawing")
            calls.append(row["id"])
            entered.set()
            if resume.wait(8):
                render_jobs._finish(catalog.job_queue, row, "cancelled")

        self.enterContext(patch.object(render_jobs, "dispatch", side_effect=hold))
        request = render_jobs.submit(self.c, "/api/generations", {"prompt": "private"})
        owner = self.worker(self.c, "render", render_jobs._drain)
        self.addCleanup(resume.set)
        self.assertTrue(entered.wait(3))
        peer = Catalog(self.root, self.c.runs)
        self.worker(peer, "render", render_jobs._drain)
        self.assertEqual(worker_health.snapshot(peer)["lanes"]["render"]["state"], "busy")
        other = Catalog(self.root, self.root / "unrelated")
        pack = Catalog(self.root, self.c.runs / "packs/demo", root_catalog=self.c)
        with worker_health._lock:
            owner.pulse.last -= 61
        self.assertEqual(worker_health.snapshot(other)["status"], "inactive")
        for context in (self.c, peer, pack):
            summary = worker_health.snapshot(context)
            self.assertEqual(summary["status"], "degraded")
            self.assertEqual(summary["issues"], ["worker_stalled"])
            self.assertEqual(summary["lanes"]["render"]["state"], "stalled")
            self.assertNotIn("private", json.dumps(summary))
            self.assertEqual(self.c.job_queue.snapshot()["render"]["counts"], {"running": 1})
        resume.set()
        self.wait(lambda: worker_health.snapshot(self.c)["lanes"]["render"]["state"] == "idle")
        self.assertEqual(calls, [request["job_id"].split(":")[1]])

    def test_failed_thread_is_distinct_from_intentional_stop(self):
        def terminate(root, lane, stop):
            raise SystemExit()

        owner = self.worker(self.c, "digits", terminate)
        owner.thread.join(3)
        self.assertEqual(worker_health.snapshot(self.c)["issues"], ["worker_down"])
        owner.set()
        self.assertEqual(worker_health.snapshot(self.c)["status"], "inactive")

    def test_other_process_holds_lane_then_releases_it(self):
        # The observer must never refresh the owner's stale heartbeat on a lock conflict.
        code = """
import os,sys,time
from pathlib import Path
from game_edit.layout import _render_lock
folder = Path(sys.argv[1]) / 'worker-locks'
folder.mkdir(parents=True)
with _render_lock(folder / 'digits.lock'):
    marker = folder / 'digits.heartbeat'
    marker.touch()
    old = time.time()-70
    os.utime(marker,(old,old))
    (folder/'held').touch()
    sys.stdin.readline()
"""
        with subprocess.Popen([sys.executable, "-B", "-c", code, str(self.c.runs)], stdin=subprocess.PIPE) as child:
            try:
                self.wait(lambda: (self.c.runs / "worker-locks" / "held").is_file())
                worker = self.worker(self.c, "digits")
                self.wait(lambda: worker_health.snapshot(self.c)["lanes"]["digits"]["state"] == "stalled")
                self.assertIsNone(worker.wake)
            finally:
                child.stdin.close()
        self.assertEqual(child.returncode, 0)
        self.wait(lambda: worker.wake is not None)
        self.assertEqual(worker_health.snapshot(self.c)["lanes"]["digits"]["state"], "idle")
