import os
import queue
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from game_edit import inference_runtime as local, video_windows_ocr


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"IMAGELAB_DEVICE": "auto",
                                                 "IMAGELAB_DEVICE_DEPTH": "auto",
                                                 "IMAGELAB_DEVICE_PEOPLE": "auto"}))
        self.enterContext(patch.dict(local._ACTIVE, {}, clear=True))
        self.ort = Mock()
        self.ort.get_available_providers.return_value = [local.DML, local.CPU]
        self.model = Mock()
        self.model.get_providers.return_value = [local.DML, local.CPU]
        self.ort.InferenceSession.return_value = self.model

    def test_dml_serializes_models_and_respects_dynamic_frame_sizes(self):
        depth = local.session(self.ort, "depth.onnx", "depth", (924, 518))
        opts = self.ort.InferenceSession.call_args.kwargs["sess_options"]
        self.assertFalse(opts.enable_mem_pattern)
        opts.add_free_dimension_override_by_name.assert_any_call("width", 924)
        opts.add_free_dimension_override_by_name.assert_any_call("height", 518)
        people = local.session(self.ort, "people.onnx", "people")
        self.assertIs(people._run_lock, depth._run_lock)
        self.assertIs(people._run_lock, local._INIT)
        self.assertEqual(local.providers(), {"depth": local.DML, "people": local.DML})

    def test_per_model_cpu_can_override_gpu(self):
        os.environ["IMAGELAB_DEVICE_PEOPLE"] = "cpu"
        self.assertFalse(local.fixed_shape(self.ort, "people"))
        local.session(self.ort, "people.onnx", "people")
        self.assertEqual(self.ort.InferenceSession.call_args.kwargs["providers"], [local.CPU])
        self.assertEqual(local.providers()["people"], local.CPU)

    def test_no_gpu_dependencies(self):
        self.ort.get_available_providers.return_value = [local.CPU]
        self.assertFalse(local.fixed_shape(self.ort, "depth"))
        local.session(self.ort, "depth.onnx", "depth")
        self.assertEqual(self.ort.InferenceSession.call_count, 1)
        self.assertEqual(local.providers()["depth"], local.CPU)

    def test_failed_initialization_retries_cpu(self):
        cpu = Mock()
        self.ort.InferenceSession.side_effect = [RuntimeError("missing GPU"), cpu]
        with self.assertLogs(local.LOG, "WARNING"):
            model = local.session(self.ort, "depth.onnx", "depth")
        self.assertIs(model, cpu)
        self.assertEqual(local.providers()["depth"], local.CPU)

    def test_gpu_run_failure_retries_same_input_and_stays_on_cpu(self):
        cpu = Mock()
        self.model.run.side_effect = RuntimeError("device unavailable")
        self.ort.InferenceSession.side_effect = [self.model, cpu]
        model = local.session(self.ort, "people.onnx", "people")
        payload = {"input": object()}
        with self.assertLogs(local.LOG, "WARNING"):
            model.run(["boxes"], payload)
        cpu.run.assert_called_once_with(["boxes"], payload)
        model.run(["boxes"], payload)
        self.assertEqual(self.model.run.call_count, 1)
        self.assertEqual(cpu.run.call_count, 2)
        self.assertEqual(local.providers()["people"], local.CPU)


class VideoWindowsReaderTests(unittest.TestCase):
    def test_broken_pipe_retires_worker_and_retries_the_current_frame(self):
        reader = video_windows_ocr.Reader()
        self.addCleanup(reader.close)
        reader.disabled = False
        reader.responses = Mock()
        reader.responses.get.side_effect = queue.Empty
        process = Mock()
        reader.reader = Mock()
        frame = Image.new("RGB", (80, 32))
        with patch.object(reader, "_start", side_effect=lambda: setattr(reader, "process", process)), \
             patch.object(video_windows_ocr.hud_ocr, "_words", return_value=[]) as fallback:
            self.assertEqual(reader.read(frame), [])
            fallback.assert_called_once_with(frame, original_coords=True)
            self.assertTrue(reader.disabled)
            self.assertIsNone(reader.process)
            reader.read(frame)
            self.assertEqual(fallback.call_count, 2)
            process.stdin.write.assert_called_once_with(b"read\n")
