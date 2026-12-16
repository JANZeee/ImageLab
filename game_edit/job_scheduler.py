"""Run the durable image queue. Marker files remain the recoverable submission log."""

import json
import logging
import sqlite3
import threading
import time
from contextlib import nullcontext

from . import (
    agent_settings,
    frame_annotations,
    hud_digit_audit,
    job_progress,
    perception,
    resource_scheduler,
    worker_health,
)
from .catalog import FRAME_REQUEST, RevisionConflict, digest
from .images import publish_bytes
from .job_queue import LANES, revision, validate
from .layout import _render_lock
from .workflow import write_json

LOG = logging.getLogger(__name__)
DIRECTORIES = {"annotations": frame_annotations.DIRECTORY, "perception": perception.DIRECTORY}
DIGIT_MARKERS = (hud_digit_audit.PENDING, hud_digit_audit.MEMORY_PENDING)
RECONCILE_SECONDS = 120


def remember_selection(catalog, cid, sha):
    """Bridge the two independent stage submissions for a selected local frame."""
    try:
        validate("annotations", "base", cid, sha)
        folder = catalog.imports / cid
        if (folder / "case.json").is_file():
            marker = folder / FRAME_REQUEST
            try:
                publish_bytes(sha.encode("ascii"), marker)
            except FileExistsError:
                pass
            return marker
    except (OSError, ValueError) as exc:
        LOG.warning("Cannot persist selected frame (%s)", type(exc).__name__)


def acknowledge(marker):
    try:
        marker.unlink(missing_ok=True)
    except OSError:
        LOG.warning("Selected frame will be reconciled again")


def _selections(root, stop):
    for prefix in ("", "packs/*/"):
        for marker in root.runs.glob(prefix + "pairs/local-*/" + FRAME_REQUEST):
            if stop and stop.is_set():
                return
            try:
                if prefix and marker.parents[2].name == "base":
                    continue
                catalog = root.select_pack(marker.parents[2].name) if prefix else root
                cid, sha = marker.parent.name, marker.read_text("ascii")
                validate("annotations", "base", cid, sha)
                frame_annotations.enqueue(catalog, cid, sha)
                perception.enqueue(catalog, cid, sha)
                acknowledge(marker)
            except FileNotFoundError:
                continue  # Another server already acknowledged it.
            except (KeyError, OSError, ValueError, RuntimeError) as exc:
                LOG.warning("Selected frame not reconciled (%s)", type(exc).__name__)


def notify(catalog, lane, cid, sha, marker):
    """Publish after the marker. A temporary index outage must never lose the image."""
    try:
        pack = catalog.runs.name if catalog.root_catalog is not None else "base"
        catalog.job_queue.put(lane, pack, cid, sha, marker)
    except (sqlite3.Error, OSError, ValueError, RuntimeError) as exc:
        LOG.warning("Queued %s on disk, pending reconciliation (%s)", lane, type(exc).__name__)


def reconcile(root, lane, stop=None):
    """Import pre-upgrade jobs and bridge a crash between file and SQLite commits."""
    if lane == "annotations":
        _selections(root, stop)
    if lane == "digits":
        patterns = ["pairs/local-*/" + name for name in DIGIT_MARKERS]
    else:
        patterns = [DIRECTORIES[lane] + "/*/*/pending.json"]
    for pattern in patterns:
        for prefix in ("", "packs/*/"):
            for marker in root.runs.glob(prefix + pattern):
                if stop and stop.is_set():
                    return
                try:
                    if lane == "digits":
                        runs, cid, sha = marker.parents[2], marker.parent.name, marker.read_text("ascii")
                    else:
                        runs, cid, sha = marker.parents[3], marker.parents[1].name, marker.parent.name
                    pack = runs.name if prefix else "base"
                    if prefix and pack == "base":
                        continue
                    root.job_queue.put(lane, pack, cid, sha, marker)
                except (OSError, ValueError) as exc:
                    LOG.warning("Skipped invalid %s marker (%s)", lane, type(exc).__name__)


def _marker(catalog, job):
    if job.lane == "digits":
        if job.marker not in DIGIT_MARKERS:
            raise ValueError("Unknown audit marker")
        return catalog.imports / job.cid / job.marker
    return catalog.runs / DIRECTORIES[job.lane] / job.cid / job.sha / "pending.json"


def _receipt(catalog, job):
    # Covers manual completion and a crash after publishing but before acknowledging.
    if job.lane == "digits":
        result = hud_digit_audit.get(catalog, job.cid, current_only=True) or {}
    elif job.lane == "annotations":
        result = frame_annotations.status(catalog, job.cid, job.sha)
    else:
        result = perception.status(catalog, job.cid, job.sha)
    state = _outcome(result)
    failures = {"ocr": "hud", "players": "people", "words": "ocr", "vehicles": "vehicles", "discovery": "discovery",
                "depth": "depth", "segmentation": "segmentation", "review": "review", "hud": "hud",
                "ui_layout": "layout", "bundle": "bundle"}
    errors = result.get("errors") or {}
    steps = sorted({stage for key, stage in failures.items() if key in errors})
    reason = None
    if state in {"partial", "failed"}:
        reason = "missing:" + ",".join(steps) if steps else "result_incomplete"
    return state, reason


def _outcome(result):
    state = result.get("status")
    if result.get("cancelled") or state == "cancelled":
        return "cancelled"
    if state in {"ready", "checked", "no_digits"}:
        return "ready"
    if state in {"partial", "incomplete"}:
        return "partial"
    if state == "needs_review":
        return state
    return "failed"


def record_digit_retry(catalog, report):
    """Keep the old 'Check image' control consistent with the task center."""
    pack = catalog.runs.name if catalog.root_catalog is not None else "base"
    try:
        with catalog.job_queue.connect() as db:
            db.execute("""UPDATE jobs SET state=?,reason=NULL,updated=?,run_id=lower(hex(randomblob(16))),
                       cancel_requested=0 WHERE lane='digits' AND pack=? AND cid=? AND sha=?
                       AND state IN ('partial','failed','cancelled')""",
                       (_outcome(report), time.time(), pack, report["case_id"], report["image_sha256"]))
    except (sqlite3.Error, OSError, RuntimeError) as exc:
        LOG.warning("Digit receipt saved, queue index unavailable (%s)", type(exc).__name__)


def _defer(queue, job, reason):
    queue.finish(job, "queued", reason, delay=min(10, 0.5 * 2 ** min(job.waits, 5)))


def _failure(catalog, job, marker, *, cancelled=False):
    """Publish a bounded failure for the UI without clearing a newer retry."""
    if job.lane == "digits":
        path = hud_digit_audit._path(catalog, job.cid, job.sha, job.marker == hud_digit_audit.MEMORY_PENDING)
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = path.with_suffix(".lock")
        report = {"case_id": job.cid, "image_sha256": job.sha, "status": "error",
                  "regions": [], "error": "数字检查未完成，可对已保存的图像重试。"}
    else:
        path = marker.parent / "failure.json"
        lock = marker.parent / ("job.lock" if job.lane == "annotations" else "build.lock")
        report = ({"job": "自动标注未完成，可对原图重试。"} if job.lane == "annotations"
                  else {"bundle": "感知数据处理未完成，可对原图重试。"})
    if cancelled:
        report[{"digits": "error", "annotations": "job", "perception": "bundle"}[job.lane]] = "任务已取消。"
        report["cancelled"] = True
    with _render_lock(lock):
        if revision(marker) == job.revision:
            write_json(path, report)
            marker.unlink(missing_ok=True)


def settle_cancel(catalog, job):
    """A queued job can stop immediately. Running handlers unwind before cleanup."""
    marker = _marker(catalog, job)
    try:
        _failure(catalog, job, marker, cancelled=True)
    except RevisionConflict:
        if job.token:
            _defer(catalog.job_queue, job, "busy")
        return
    catalog.job_queue.finish(job, "cancelled", "user_cancelled")


def _execute(root, catalog, job, marker):
    from . import batch_jobs, batch_meter
    queue = root.job_queue

    def progress(stage, done, total):
        if not queue.progress(job, stage, done, total):
            raise job_progress.Cancelled()
        worker_health.beat("busy")

    if job.cancel_requested:
        raise job_progress.Cancelled()
    with resource_scheduler.try_reserve(root.runs, job.lane) as reason:
        if reason:
            return reason
        progress("starting", 0, 0)
        with batch_meter.track(queue, batch_jobs.linked(queue, job=job)), job_progress.observe(progress), (
            nullcontext() if job.lane == "annotations" else agent_settings.runtime_snapshot()
        ):
            if job.lane == "annotations":
                frame_annotations.process(catalog, job.cid, job.sha)
                if not marker.exists() and perception.status(catalog, job.cid, job.sha).get("stale"):
                    with queue.connect() as db:
                        db.execute("""UPDATE jobs SET state='partial',reason='hud_changed',updated=?
                            WHERE lane='perception' AND pack=? AND cid=? AND sha=?
                            AND state IN ('ready','partial')""", (time.time(), job.pack, job.cid, job.sha))
            elif job.lane == "perception":
                perception.process(catalog, job.cid, job.sha)
            else:
                # Only a newer, explicitly published retry may supersede an
                # error receipt. A crash after writing it must not repeat a call.
                report = hud_digit_audit._path(catalog, job.cid, job.sha, job.marker == DIGIT_MARKERS[1])
                retry = report.is_file() and report.stat().st_mtime_ns <= marker.stat().st_mtime_ns
                if retry:
                    hud_digit_audit.run(catalog, job.cid, job.sha, retry=True)
                else:
                    hud_digit_audit.run(catalog, job.cid, job.sha)
    return None


def _replace(queue, job, marker):
    if not queue.put(job.lane, job.pack, job.cid, job.sha, marker):
        # The new file may already have been processed outside this worker.
        # The token check makes this a no-op if the new claim won the race.
        _defer(queue, job, "marker_changed")


def _retire(queue, catalog, job, marker, reason):
    try:
        if revision(marker) == job.revision:
            _failure(catalog, job, marker)
    except RevisionConflict:
        return _defer(queue, job, "busy")
    queue.finish(job, "superseded", reason)


def dispatch(root, job):
    queue = root.job_queue
    try:
        validate(job.lane, job.pack, job.cid, job.sha)
    except (TypeError, ValueError):
        queue.finish(job, "superseded", "invalid_job")
        return
    try:
        catalog = root.select_pack(job.pack)
    except (KeyError, ValueError):
        # A pack can be temporarily offline while another process imports it.
        queue.finish(job, "queued", "pack_unavailable", delay=RECONCILE_SECONDS)
        return
    try:
        marker = _marker(catalog, job)
    except ValueError:
        queue.finish(job, "superseded", "invalid_marker")
        return
    try:
        stamp = revision(marker)
        if stamp and stamp != job.revision:
            return _replace(queue, job, marker)
        pair = catalog.get(job.cid)
        if pair.data.get("after_sha256") != job.sha or digest(pair.asset("after").read_bytes()) != job.sha:
            return _retire(queue, catalog, job, marker, "image_changed")
    except (KeyError, ValueError, FileNotFoundError):
        if job.waits < 3:
            return _defer(queue, job, "source_unavailable")
        return _retire(queue, catalog, job, marker, "source_unavailable")
    if stamp:
        try:
            if job.lane == "digits":
                expected = DIGIT_MARKERS[bool(hud_digit_audit.frame_memory(pair.data))]
                if marker.name != expected or marker.read_text("ascii") != job.sha:
                    return _retire(queue, catalog, job, marker, "marker_changed")
            else:
                data = json.loads(marker.read_bytes())
                key = "image_sha256" if job.lane == "annotations" else "after_sha256"
                if data.get("case_id") != job.cid or data.get(key) != job.sha:
                    raise ValueError("Mismatched queue marker")
            if reason := _execute(root, catalog, job, marker):
                return queue.finish(job, "queued", reason, delay=1)
        except job_progress.Cancelled:
            return settle_cancel(catalog, job)
        except sqlite3.Error:
            raise
        except RevisionConflict:
            return _defer(queue, job, "busy")
        except Exception as exc:  # noqa: BLE001 - isolate model/plugin failures from later jobs
            LOG.warning("%s job %s failed (%s)", job.lane, job.id, type(exc).__name__)
            try:
                _failure(catalog, job, marker)
            except RevisionConflict:
                return _defer(queue, job, "busy")
            queue.finish(job, "failed", type(exc).__name__)
            return
        current = revision(marker)
        if current:
            if current != job.revision:
                _replace(queue, job, marker)
            else:
                _defer(queue, job, "dependency")
            return
    state, reason = _receipt(catalog, job)
    queue.finish(job, state, reason)


def ready_to_claim(root, stop):
    """Avoid claim / requeue writes on a full drive. Recheck at resource admission."""
    while not stop.is_set():
        reason = resource_scheduler.disk_pressure(resource_scheduler.disk_snapshot(root.runs))
        worker_health.beat("idle", publish=not reason)
        if not reason:
            return not stop.is_set()
        stop.wait(1)
    return False


def _drain(root, lane, stop):
    queue = root.job_queue
    queue.recover(lane)
    wake = queue.events[lane]
    next_scan = 0
    while not stop.is_set():
        wake.clear()
        if not ready_to_claim(root, stop):
            break
        if time.monotonic() >= next_scan:
            reconcile(root, lane, stop)
            next_scan = time.monotonic() + RECONCILE_SECONDS
        if stop.is_set():
            break
        job = queue.claim(lane)
        if job is None:
            wake.wait(0.75)  # Other processes cannot signal this thread's event.
            continue
        try:
            worker_health.beat("busy")
            dispatch(root, job)
        except OSError as exc:
            LOG.warning("Job %s workspace unavailable (%s)", job.id, type(exc).__name__)
            _defer(queue, job, "storage_unavailable")
        except sqlite3.Error:
            raise  # Reopen and reconcile the outstanding claim under the lane lock.
        except Exception as exc:  # noqa: BLE001 - one malformed result must not stop dispatch
            LOG.warning("Job %s invalid result (%s)", job.id, type(exc).__name__)
            queue.finish(job, "failed", type(exc).__name__)


class Worker:
    def __init__(self, root, lane, drain=_drain):
        self.drain = drain
        self.root = root
        self.lane = lane
        self.stop = threading.Event()
        self.wake = None
        self.thread = threading.Thread(target=self.run, name="queue-" + lane, daemon=True)
        self.pulse = worker_health.Pulse(self)
        self.thread.start()

    def run(self):
        # OS releases this lock on process exit, even if an inference never returned.
        self.pulse.bind()
        lock = self.root.runs / "worker-locks" / (self.lane + ".lock")
        while not self.stop.is_set():
            try:
                lock.parent.mkdir(parents=True, exist_ok=True)
                with _render_lock(lock):
                    if not ready_to_claim(self.root, self.stop):
                        return
                    self.wake = self.root.job_queue.events[self.lane]
                    self.drain(self.root, self.lane, self.stop)
            except RevisionConflict:
                self.pulse.record("standby")
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
                self.pulse.record("recovering")
                LOG.warning("Recovering %s dispatcher (%s)", self.lane, type(exc).__name__)
            self.stop.wait(1)

    def set(self):
        self.stop.set()
        if self.wake is not None:
            self.wake.set()
        if self.thread is not threading.current_thread():
            self.thread.join(timeout=1)


def start_worker(root, lane):
    if lane not in LANES:
        raise ValueError("Unknown lane")
    return Worker(root.root_catalog or root, lane)
