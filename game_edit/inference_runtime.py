"""Local ONNX sessions. Settings are read once per cached model, at first use."""
import logging
import os
import threading

LOG = logging.getLogger(__name__)
CPU = "CPUExecutionProvider"
CUDA = "CUDAExecutionProvider"
DML = "DmlExecutionProvider"
COREML = "CoreMLExecutionProvider"
_INIT = threading.RLock()
_CUDA_LOADED = False
_ACTIVE = {}


def _preference(task):
    choice = os.environ.get("IMAGELAB_DEVICE", "auto")
    return os.environ.get("IMAGELAB_DEVICE_" + task.upper(), choice).strip().lower()


def _choose(ort, task):
    choice = _preference(task)
    if choice == "cpu":
        return CPU
    available = ort.get_available_providers()
    if choice in ("auto", "cuda") and CUDA in available:
        return CUDA
    if choice in ("auto", "directml", "dml") and DML in available:
        return DML
    # Opt in per model. Availability alone does not establish speed or parity.
    if choice == "coreml" and COREML in available:
        return COREML
    if choice != "auto":
        LOG.warning("Local %s backend unavailable for %s. Using CPU.", choice, task)
    return CPU


def _create(ort, path, device, size=None):
    global _CUDA_LOADED
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = min(4, os.cpu_count() or 1) if device == CPU else 2
    opts.inter_op_num_threads = 1
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    providers = [CPU]
    if device == CUDA:
        if not _CUDA_LOADED and os.name == "nt" and hasattr(ort, "preload_dlls"):
            ort.preload_dlls()
            _CUDA_LOADED = True
        providers.insert(0, (CUDA, {"arena_extend_strategy": "kSameAsRequested",
                                    "cudnn_conv_algo_search": "HEURISTIC", "use_tf32": "0"}))
    elif device == COREML:
        providers.insert(0, COREML)
    elif device == DML:
        opts.enable_mem_pattern = False
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        if size:
            for name, value in (("batch_size", 1), ("num_channels", 3),
                                ("height", size[1]), ("width", size[0])):
                opts.add_free_dimension_override_by_name(name, value)
        providers.insert(0, DML)
    return ort.InferenceSession(str(path), sess_options=opts, providers=providers)


class _Accelerated:
    """A DirectML session must not have overlapping runs. Retry once on CPU."""
    def __init__(self, ort, model, path, task):
        self._ort, self._model, self._path, self._task = ort, model, path, task
        # Some DirectML drivers share a command queue across sessions. Never
        # initialize one model while another is executing on that queue.
        self._run_lock = _INIT if model.get_providers()[0] == DML else threading.Lock()

    def __getattr__(self, name):
        return getattr(self._model, name)

    def run(self, *args, **kwargs):
        with self._run_lock:
            try:
                return self._model.run(*args, **kwargs)
            except Exception as exc:
                if self._model.get_providers()[0] == CPU:
                    raise
                LOG.warning("GPU execution failed for %s (%s), retrying on CPU.",
                            self._task, type(exc).__name__)
                self._model = _create(self._ort, self._path, CPU)
                _ACTIVE[self._task] = CPU
                return self._model.run(*args, **kwargs)


def fixed_shape(ort, task):
    return _choose(ort, task) == DML


def session(ort, path, task, size=None):
    with _INIT:
        device = _choose(ort, task)
        if device != CPU:
            try:
                model = _create(ort, path, device, size)
                active = model.get_providers()[0]
                if active == device:
                    if hasattr(model, "disable_fallback"):
                        model.disable_fallback()
                    _ACTIVE[task] = active
                    LOG.info("Local model %s uses %s", task, active)
                    return _Accelerated(ort, model, path, task)
                if active == CPU:
                    _ACTIVE[task] = CPU
                    LOG.warning("Provider for %s fell back to CPU at initialization.", task)
                    return model
            except Exception as exc:
                LOG.warning("GPU initialization failed for %s (%s), using CPU.", task, type(exc).__name__)
        model = _create(ort, path, CPU)
        _ACTIVE[task] = CPU
        return model


def providers():
    """Effective primary providers of the local sessions in this process."""
    return dict(_ACTIVE)
