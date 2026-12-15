"""Observe image dispatchers. An overdue checkpoint is never permission to retry."""

import os
import threading
import time
import weakref
from contextvars import ContextVar

from . import resource_scheduler
from .job_queue import CONTROL_LANES

_current = ContextVar("dispatcher_pulse", default=None)
_workers = weakref.WeakSet()
_lock = threading.Lock()
_warnings = {"stalled": "worker_stalled", "down": "worker_down", "recovering": "worker_recovering"}
_rank = {"idle": 0, "busy": 0, "standby": 1, "starting": 2, "recovering": 3, "down": 4, "inactive": 5}


def _timeout():
    try:
        return max(30, int(os.getenv("IMAGELAB_WORKER_TIMEOUT_SECONDS", "900")))
    except ValueError:
        return 900


class Pulse:
    """One record per local worker. Only the OS lane leader can publish to peers."""

    def __init__(self, worker):
        self.runs = worker.root.runs
        self.lane = worker.lane
        self.thread = worker.thread
        self.stop = worker.stop
        self.marker = self.runs / "worker-locks" / (self.lane + ".heartbeat")
        self.state = "starting"
        self.last = time.monotonic()
        self.published = None
        with _lock:
            _workers.add(self)

    def bind(self):
        # Worker.run is the thread entry point. Branches inherit this context
        # through job_progress.Branches.submit, including their progress reports.
        _current.set(self)

    def record(self, state, publish=True):
        now = time.monotonic()
        with _lock:
            self.last, self.state = now, state
            if state not in ("idle", "busy"):
                self.published = None
                return
            if not publish or (self.published is not None and now - self.published < 10):
                return
            self.published = now
        # No job IDs, prompts, credentials or private worker details on disk.
        # Health reporting must not turn a successful inference into a retry.
        try:
            self.marker.touch()
        except OSError:
            pass


def beat(state, *, publish=True):
    pulse = _current.get()
    if pulse is not None:
        pulse.record(state, publish)


def _status(pulse, now):
    if pulse.stop.is_set() and not pulse.thread.is_alive():
        return "inactive", None
    age = max(0, int(now - pulse.last))
    if pulse.thread.ident is not None and not pulse.thread.is_alive():
        return "down", age
    return pulse.state, age


def snapshot(catalog):
    """Thread-safe readback without opening SQLite, performing inference or claiming work."""
    runs = (catalog.root_catalog or catalog).runs
    disk = resource_scheduler.disk_snapshot(runs)
    pressure = resource_scheduler.disk_pressure(disk)
    timeout = _timeout()
    issues = {pressure} if pressure else set()
    now = time.monotonic()
    with _lock:
        rows = [(worker.lane, *_status(worker, now)) for worker in _workers if worker.runs == runs]
    lanes = {}
    for lane in CONTROL_LANES:
        # A healthy standby cannot mask a blocked owner of the same queue.
        candidates = ((state, age) for key, state, age in rows if key == lane)
        state, age = min(candidates, default=("inactive", None), key=lambda r: _rank[r[0]])
        if state == "standby":
            # The leader may live in another process. Report its sampled age,
            # never the age of this process's unsuccessful lock attempt.
            try:
                stamp = (runs / "worker-locks" / (lane + ".heartbeat")).stat().st_mtime
                age = max(0, int(time.time() - stamp)) if not pressure else None
            except OSError:
                age = None
        if age is not None and age >= timeout and state not in ("down", "recovering"):
            state = "stalled"
        lanes[lane] = {"state": state, "heartbeat_age_seconds": age}
        if state in _warnings:
            issues.add(_warnings[state])
    active = any(row["state"] != "inactive" for row in lanes.values())
    return {"status": "degraded" if issues else "ok" if active else "inactive", "issues": sorted(issues),
            **disk, "timeout_seconds": timeout, "lanes": lanes}
