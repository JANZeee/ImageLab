"""Exercise Darwin admission telemetry without requiring a Mac for the failure cases."""

import ctypes
import sys
import unittest
from unittest.mock import Mock, call, patch

from game_edit import resource_scheduler as resources


class DarwinSensors(unittest.TestCase):
    def setUp(self):
        self.kernel = Mock()
        self.kernel.mach_host_self.return_value = 42
        self.kernel.host_statistics.side_effect = self.fill
        self.enterContext(patch.object(resources, "_darwin_host",
                                      return_value=(self.kernel, 11, 16 * 1024**3)))
        self.enterContext(patch.object(resources.sys, "platform", "darwin"))
        self.enterContext(patch.object(resources, "_cpu_sample", None))
        self.enterContext(patch.object(resources, "_cpu_percent", None))
        self.enterContext(patch.object(resources, "_gpu_wakeup", float("inf")))
        self.ticks = [40, 5, 50, 5]

    def fill(self, port, flavor, values, count):
        self.assertEqual(port, 42)
        self.assertEqual(ctypes.cast(count, ctypes.POINTER(ctypes.c_uint32))[0], len(values))
        if flavor == 3:
            values[:] = self.ticks
        else:
            self.assertEqual((flavor, len(values)), (2, 15))
            values[:4] = [65536, 123, 131072, 987]
            values[14] = 8192  # speculative pages are already counted as free
        return 0

    def test_page_sizes_cpu_delta_and_send_rights(self):
        with (patch.object(resources.time, "monotonic", side_effect=[2, 3]),
              patch.object(resources.mmap, "PAGESIZE", 16384),
              patch.object(resources.subprocess, "run") as external):
            first = resources._sensors()
            self.assertEqual(first["memory_total_mb"], 16384)
            self.assertEqual(first["memory_available_mb"], 3072)
            self.assertIsNone(first["cpu_percent"])
            self.ticks = [85, 15, 90, 10]
            self.assertEqual(resources._sensors()["cpu_percent"], 60.0)
            external.assert_not_called()
        with patch.object(resources.mmap, "PAGESIZE", 4096):
            self.assertEqual(resources._system(), (200, 90, 768, 16384))
        self.assertEqual(self.kernel.mach_port_deallocate.call_args_list, [call(11, 42)] * 3)

    def test_missing_or_truncated_data_does_not_report_false_low_memory(self):
        def truncated(port, flavor, values, count):
            ctypes.cast(count, ctypes.POINTER(ctypes.c_uint32))[0] = 0
            return 0

        for fault in (lambda *_: 5, truncated, ctypes.ArgumentError):
            self.kernel.host_statistics.side_effect = fault
            sample = resources._sensors()
            for name in ("memory_available_mb", "memory_total_mb", "cpu_percent"):
                self.assertIsNone(sample[name])
        self.assertEqual(self.kernel.mach_port_deallocate.call_count, 3)

    def test_missing_mach_port_is_not_released(self):
        self.kernel.mach_host_self.return_value = 0
        self.assertIsNone(resources._sensors()["memory_available_mb"])
        self.kernel.mach_port_deallocate.assert_not_called()


@unittest.skipUnless(sys.platform == "darwin", "requires macOS libSystem")
class DarwinNativeSensors(unittest.TestCase):
    def test_live_cpu_and_memory(self):
        total, idle, available, ram = resources._system()
        self.assertGreater(total, 0)
        self.assertTrue(0 <= idle <= total)
        self.assertTrue(0 <= available <= ram)
        self.assertGreater(ram, 0)
