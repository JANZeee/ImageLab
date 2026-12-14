"""Resource control tests use fixed sensor values and real OS slot locks."""

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from game_edit import resource_scheduler as resources
from game_edit.catalog import RevisionConflict
from game_edit.layout import _render_lock


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runs = self.root / "runs"
        self.stats = {"cpu_count": 16, "cpu_percent": 24.5, "memory_total_mb": 32768,
                      "memory_available_mb": 15000, "gpu_available_mb": 4096, "gpu_total_mb": 8192}
        self.enterContext(patch.object(resources, "_sensors", side_effect=self.stats.copy))
        self.enterContext(patch.dict(os.environ, {"IMAGELAB_MAX_INFLIGHT": "3", "IMAGELAB_MAX_HEAVY": "2"}))

    def check(self, reason, lane="perception"):
        with resources.try_reserve(self.runs, lane) as actual:
            self.assertEqual(actual, reason)

    def test_memory_cpu_gpu_and_missing_telemetry(self):
        self.stats["memory_available_mb"] = 900
        self.check("low_memory")
        self.check(None, "digits")
        self.stats["memory_available_mb"] = 8000
        with resources.try_reserve(self.runs, "perception") as first:
            self.assertIsNone(first)
            self.stats["cpu_percent"] = 96
            self.check("cpu_busy", "annotations")
            self.stats["cpu_percent"] = 23
            self.stats["gpu_available_mb"] = 481
            self.check("low_vram", "video_analysis")
            self.check(None, "annotations")
            self.stats["gpu_available_mb"] = None
            self.check(None, "video_analysis")
            self.stats["memory_available_mb"] = 2800
            self.check("low_memory", "video_analysis")
        self.stats.update(cpu_percent=None, memory_total_mb=None, memory_available_mb=None, gpu_total_mb=None)
        self.check(None)
        self.assertEqual(resources.snapshot(self.runs)["heavy_limit"], 1)

    def test_eco_switch_drains_running_jobs_and_persists(self):
        self.assertEqual(resources.snapshot(self.runs)["mode"], "auto")
        with (resources.try_reserve(self.runs, "perception") as first,
              resources.try_reserve(self.runs, "video_analysis") as second):
            self.assertEqual((first, second), (None, None))
            self.check("heavy_capacity")
            self.check(None, "digits")
            snapshot = resources.set_mode(self.runs, "eco")
            self.assertEqual((snapshot["limit"], snapshot["heavy_limit"]), (1, 1))
            self.assertEqual((snapshot["active"], snapshot["heavy_active"]), (2, 2))
            self.check("capacity", "annotations")
            self.assertEqual(resources.snapshot(self.root / "elsewhere")["mode"], "auto")
        self.assertEqual(resources.snapshot(self.runs)["active"], 0)
        with self.assertRaises(ValueError):
            resources.set_mode(self.runs, "unsafe")
        self.assertEqual(resources.snapshot(self.runs)["mode"], "eco")
        self.assertEqual(resources.set_mode(self.runs, "auto")["limit"], 3)
        (self.runs / "resource-policy.json").write_bytes(b"invalid")
        self.assertEqual(resources.snapshot(self.runs)["limit"], 1)

    def test_environment_caps_reduce_only_and_scale_to_host(self):
        os.environ.update(IMAGELAB_MAX_INFLIGHT="2", IMAGELAB_MAX_HEAVY="1")
        stats = resources.snapshot(self.runs)
        self.assertEqual((stats["limit"], stats["heavy_limit"]), (2, 1))
        os.environ.update(IMAGELAB_MAX_INFLIGHT="300", IMAGELAB_MAX_HEAVY="invalid")
        self.stats.update(cpu_count=2, memory_total_mb=4096)
        stats = resources.snapshot(self.runs)
        self.assertEqual((stats["limit"], stats["heavy_limit"]), (1, 1))

    def test_cooperative_wait_cancellation_and_release_on_exception(self):
        cancelled = threading.Event()
        reasons = []

        def waiting(reason):
            reasons.append(reason)
            cancelled.set()

        resources.set_mode(self.runs, "eco")
        with (resources.try_reserve(self.runs, "annotations"),
              resources.reserve(self.runs, "video_analysis", stop=cancelled, on_wait=waiting) as acquired):
            self.assertFalse(acquired)
            self.assertEqual(reasons, ["capacity"])
        with resources.reserve(self.runs, "video_analysis", stop=cancelled.is_set) as acquired:
            self.assertFalse(acquired)
        with self.assertRaises(RevisionConflict), resources.reserve(self.runs, "perception") as acquired:
            self.assertTrue(acquired)
            raise RevisionConflict("from the worker itself")
        self.assertEqual(resources.snapshot(self.runs)["active"], 0)

    def test_busy_gate_is_nonblocking_and_wait_can_resume(self):
        resources.set_mode(self.runs, "eco")
        started = threading.Event()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with _render_lock(self.runs / "worker-locks" / "resources" / "admit.lock"):
                self.check("resource_busy")
                def wait():
                    with resources.reserve(self.runs, "video_analysis", on_wait=lambda _: started.set()) as acquired:
                        return acquired
                task = pool.submit(wait)
                self.assertTrue(started.wait(1))
            self.assertTrue(task.result(timeout=2))
        self.assertEqual(resources.snapshot(self.runs)["active"], 0)

    def test_shared_process_limit_and_hard_exit_release_slots(self):
        resources.set_mode(self.runs, "eco")
        code = """
import os,sys
from game_edit import resource_scheduler as scheduler
scheduler._sensors = lambda: {"cpu_count":8,"memory_total_mb":8192,"memory_available_mb":5000,
                              "cpu_percent":None,"gpu_available_mb":None}
with scheduler.try_reserve(sys.argv[1], "perception") as reason:
    os._exit(19 if reason == "capacity" else 29 if reason is None else 39)
"""
        def child():
            return subprocess.run([sys.executable, "-c", code, str(self.runs)], check=False, timeout=15).returncode
        with resources.try_reserve(self.runs, "annotations"):
            self.assertEqual(child(), 19)
        self.assertEqual(child(), 29)
        self.check(None)
        self.assertEqual(resources.snapshot(self.runs)["heavy_active"], 0)


class SensorTests(unittest.TestCase):
    def test_cpu_uses_time_delta_and_handles_unavailable_system_counters(self):
        with (patch.object(resources, "_cpu_sample", None), patch.object(resources, "_cpu_percent", None),
              patch.object(resources, "_gpu_wakeup", float("inf")),
              patch.object(resources, "_system", side_effect=[(100, 60, 3000, 4096), (200, 100, 2500, 4096), OSError]),
              patch.object(resources.time, "monotonic", side_effect=[0.0, 1.0, 2.0])):
            self.assertIsNone(resources._sensors()["cpu_percent"])
            self.assertEqual(resources._sensors()["cpu_percent"], 60.0)
            unknown = resources._sensors()
            self.assertIsNone(unknown["memory_available_mb"])
            self.assertIsNone(unknown["cpu_percent"])

    def test_driver_timeout_and_absent_device_do_not_prevent_cpu_work(self):
        with (patch.object(resources, "_gpu_sample", (None, None)),
              patch.object(resources.shutil, "which", return_value="nvidia-smi"),
              patch.object(resources.subprocess, "run") as call):
            call.return_value.stdout = b"3264, 6144\n823, 4096\n"
            resources._refresh_gpu()
            self.assertEqual(resources._gpu_sample, (3264, 6144))
            call.side_effect = subprocess.TimeoutExpired("probe", 2)
            resources._refresh_gpu()
            self.assertEqual(resources._gpu_sample, (None, None))
