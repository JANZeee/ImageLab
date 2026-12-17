"""Single-host admission control for the image and video workers sharing a runs folder."""

import ctypes
import json
import mmap
import os
import shutil
import subprocess
import sys
import threading
import time
from contextlib import ExitStack, contextmanager
from functools import lru_cache
from pathlib import Path

from .catalog import RevisionConflict
from .layout import _render_lock
from .workflow import write_json

_HEAVY = {"perception", "video_analysis"}
_MAX_JOBS, _MAX_HEAVY = 3, 2
_MB = 1024 * 1024
_SAMPLE_LOCK = threading.Lock()
_cpu_sample = None
_cpu_percent = None
_gpu_sample = (None, None)
_gpu_wakeup = 0.0


@lru_cache(maxsize=1)
def _darwin_host():
    """Resolve libSystem once. Only the process task port and physical size are stable."""
    lib = ctypes.CDLL(None)
    word = ctypes.c_uint32
    lib.mach_host_self.argtypes = []
    lib.mach_host_self.restype = word
    lib.mach_port_deallocate.argtypes = [word, word]
    lib.mach_port_deallocate.restype = ctypes.c_int
    lib.host_statistics.argtypes = [word, ctypes.c_int, ctypes.POINTER(word), ctypes.POINTER(word)]
    lib.host_statistics.restype = ctypes.c_int
    lib.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                                 ctypes.c_void_p, ctypes.c_size_t]
    lib.sysctlbyname.restype = ctypes.c_int
    ram = ctypes.c_uint64()
    size = ctypes.c_size_t(ctypes.sizeof(ram))
    if (lib.sysctlbyname(b"hw.memsize", ctypes.byref(ram), ctypes.byref(size), None, 0)
            or size.value != ctypes.sizeof(ram) or not ram.value):
        raise OSError("hw.memsize")
    return lib, word.in_dll(lib, "mach_task_self_").value, ram.value


def _darwin_system():
    """Read host ticks and reclaimable pages directly, without a per-poll subprocess."""
    lib, task, ram = _darwin_host()
    host = lib.mach_host_self()
    if not host:
        raise OSError("mach_host_self")

    def read(flavor, length):
        values = (ctypes.c_uint32 * length)()
        count = ctypes.c_uint32(length)
        if lib.host_statistics(host, flavor, values, ctypes.byref(count)) or count.value != length:
            raise OSError("host_statistics")
        return values

    try:
        ticks = read(3, 4)  # HOST_CPU_LOAD_INFO: user, system, idle, nice
        pages = read(2, 15)  # HOST_VM_INFO: free, active, inactive, wired, ...
    finally:
        lib.mach_port_deallocate(task, host)
    # Free pages already include speculative pages. Inactive pages are reclaimable.
    available = (pages[0] + pages[2]) * mmap.PAGESIZE
    if available > ram:
        raise OSError("Invalid Mach memory counters")
    return sum(ticks), ticks[2], available // _MB, ram // _MB


def _system():
    """Return cumulative total/idle CPU ticks and available/total physical MiB."""
    if sys.platform == "darwin":
        return _darwin_system()
    if os.name == "nt":
        kernel = ctypes.windll.kernel32
        idle, system, user = (ctypes.c_uint64() for _ in range(3))
        if not kernel.GetSystemTimes(ctypes.byref(idle), ctypes.byref(system), ctypes.byref(user)):
            raise OSError("GetSystemTimes")
        # MEMORYSTATUSEX starts with two DWORDs followed by seven DWORDLONGs.
        status = (ctypes.c_uint64 * 8)()
        status[0] = ctypes.sizeof(status)
        if not kernel.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise OSError("GlobalMemoryStatusEx")
        return system.value + user.value, idle.value, status[2] // _MB, status[1] // _MB

    with Path("/proc/stat").open("r", encoding="ascii") as f:
        ticks = [int(n) for n in f.readline().split()[1:9]]
    memory = {}
    with Path("/proc/meminfo").open("r", encoding="ascii") as f:
        for line in f:
            key, value = line.split(":", 1)
            if key in {"MemAvailable", "MemTotal"}:
                memory[key] = int(value.split()[0]) // 1024
    return sum(ticks), sum(ticks[3:5]), memory.get("MemAvailable"), memory.get("MemTotal")


def _gpu():
    path = shutil.which("nvidia-smi")
    if not path:
        return None, None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        [path, "--query-gpu=memory.free,memory.total", "--format=csv,noheader,nounits"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=2, check=True, creationflags=flags,
    )
    # Report the first device only. Never add memory from separate devices.
    free, total = map(int, result.stdout.splitlines()[0].split(b","))
    if total > 0 and 0 <= free <= total:
        return free, total
    return None, None


def _refresh_gpu():
    global _gpu_sample
    try:
        sample = _gpu()
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        sample = (None, None)
    with _SAMPLE_LOCK:
        _gpu_sample = sample


def _sensors():
    """Do not block a queue worker or the task center on a driver utility."""
    global _cpu_sample, _cpu_percent, _gpu_wakeup
    with _SAMPLE_LOCK:
        now = time.monotonic()
        if now >= _gpu_wakeup:
            _gpu_wakeup = now + 5
            if shutil.which("nvidia-smi"):
                threading.Thread(target=_refresh_gpu, name="gpu-probe", daemon=True).start()
        try:
            total, idle, available, memory = _system()
            if _cpu_sample is not None and now - _cpu_sample[0] >= 0.5:
                elapsed = total - _cpu_sample[1]
                busy = elapsed - (idle - _cpu_sample[2])
                _cpu_percent = round(100 * busy / elapsed, 1) if elapsed > 0 and 0 <= busy <= elapsed else None
            if _cpu_sample is None or now - _cpu_sample[0] >= 0.5:
                _cpu_sample = now, total, idle
        except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
            _cpu_sample = _cpu_percent = available = memory = None
        return {
            "cpu_count": getattr(os, "process_cpu_count", os.cpu_count)() or 1,
            "cpu_percent": _cpu_percent,
            "memory_available_mb": available, "memory_total_mb": memory,
            "gpu_available_mb": _gpu_sample[0], "gpu_total_mb": _gpu_sample[1],
        }


def _cap(key, default):
    try:
        return max(1, min(default, int(os.getenv(key, default))))
    except ValueError:
        return default


def disk_snapshot(runs):
    """Measure the workspace volume, including when a new workspace is not created yet."""
    try:
        reserve = max(1, int(os.environ.get("IMAGELAB_DISK_RESERVE_MB", "512")))
    except ValueError:
        reserve = 512
    available = None
    path = Path(runs).absolute()
    while True:
        try:
            available = shutil.disk_usage(path).free // _MB
            break
        except FileNotFoundError:
            if path == path.parent:
                break
            path = path.parent
        except OSError:
            break
    return {"disk_available_mb": available, "disk_reserve_mb": reserve}


def disk_pressure(stats):
    if stats["disk_available_mb"] is None:
        return "disk_unavailable"
    if stats["disk_available_mb"] < stats["disk_reserve_mb"]:
        return "low_disk"
    return None


def _mode(runs):
    try:
        policy = json.loads((runs / "resource-policy.json").read_bytes())
    except FileNotFoundError:
        return "auto"
    except (OSError, ValueError):
        return "eco"  # Malformed settings must not raise the load on a busy host.
    return "auto" if policy == {"version": 1, "mode": "auto"} else "eco"


def set_mode(runs, mode):
    """Publish the workspace policy. Existing leases drain without interruption."""
    if mode not in ("auto", "eco"):
        raise ValueError("未知的资源调度模式。")
    root = Path(runs)
    folder = root / "worker-locks" / "resources"
    folder.mkdir(parents=True, exist_ok=True)
    with _render_lock(folder / "admit.lock", "资源调度正忙，请重试。"):
        write_json(root / "resource-policy.json", {"version": 1, "mode": mode})
    return snapshot(root)


def _limits(runs, stats):
    stats["mode"] = _mode(runs)
    if stats["mode"] == "eco":
        stats["limit"] = stats["heavy_limit"] = 1
        return
    cores, ram = stats["cpu_count"], stats["memory_total_mb"]
    limit = min(_MAX_JOBS, max(1, cores // 2), max(1, ram // 3072) if ram else 2)
    stats["limit"] = _cap("IMAGELAB_MAX_INFLIGHT", limit)
    heavy = _MAX_HEAVY if cores >= 8 and ram and ram >= 12288 else 1
    stats["heavy_limit"] = _cap("IMAGELAB_MAX_HEAVY", min(heavy, stats["limit"]))


def _pressure(stats, heavy):
    if reason := disk_pressure(stats):
        return reason
    active, running_heavy = stats["active"], stats["heavy_active"]
    if active >= stats["limit"]:
        return "capacity"
    if heavy and running_heavy >= stats["heavy_limit"]:
        return "heavy_capacity"
    ram = stats["memory_available_mb"]
    if ram is not None and (ram < (1024 if heavy else 256) or (active and ram < (3072 if heavy else 768))):
        return "low_memory"
    # All current ONNX sessions run on CPU. VRAM pressure can throttle a second
    # dense job, but must not prevent the first CPU worker from making progress.
    gpu = stats["gpu_available_mb"]
    if heavy and running_heavy and gpu is not None and gpu < 1024:
        return "low_vram"
    if active and (stats["cpu_percent"] or 0) >= 92:
        return "cpu_busy"
    return None


def _occupied(path):
    if path.is_file():
        try:
            with _render_lock(path):
                pass
        except RevisionConflict:
            return True
    return False


def _slots(folder, stats):
    slots = [folder / f"slot-{i}.lock" for i in range(_MAX_JOBS)]
    heavy = [folder / f"dense-{i}.lock" for i in range(_MAX_HEAVY)]
    free = [path for path in slots if not _occupied(path)]
    free_heavy = [path for path in heavy if not _occupied(path)]
    stats["active"] = len(slots) - len(free)
    stats["heavy_active"] = len(heavy) - len(free_heavy)
    return free, free_heavy


def snapshot(runs):
    """An advisory view. Only try_reserve authorizes work."""
    stats = _sensors()
    stats.update(disk_snapshot(runs))
    _limits(Path(runs), stats)
    _slots(Path(runs) / "worker-locks" / "resources", stats)
    stats["pressure"] = _pressure(stats, True)
    return stats


def _admit(lease, runs, heavy, stats):
    folder = runs / "worker-locks" / "resources"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        # Serialize the count and claim. No gate is held during actual work.
        with _render_lock(folder / "admit.lock"):
            _limits(runs, stats)
            free, free_heavy = _slots(folder, stats)
            pressure = _pressure(stats, heavy)
            if pressure:
                return pressure
            lease.enter_context(_render_lock(free[0]))
            if heavy:
                lease.enter_context(_render_lock(free_heavy[0]))
    except RevisionConflict:
        return "resource_busy"
    return None


@contextmanager
def try_reserve(runs, lane):
    """Yield None on success, otherwise a machine-readable reason for deferral."""
    disk = disk_snapshot(runs)
    if reason := disk_pressure(disk):
        yield reason
        return
    stats = {**_sensors(), **disk}
    with ExitStack() as lease:
        reason = _admit(lease, Path(runs), lane in _HEAVY, stats)
        if reason:
            lease.close()
        yield reason


@contextmanager
def reserve(runs, lane, *, stop=None, on_wait=None):
    """Wait cooperatively. An interrupted wait yields False without starting a job."""
    cancelled = stop if callable(stop) else stop.is_set if stop is not None else lambda: False
    previous = None
    while not cancelled():
        with try_reserve(runs, lane) as reason:
            if not reason:
                yield not cancelled()
                return
        if on_wait and reason != previous:
            on_wait(reason)
        previous = reason
        if isinstance(stop, threading.Event):
            stop.wait(.25)
        elif not cancelled():
            time.sleep(.25)
    yield False
