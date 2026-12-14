"""Task center views and controls for pack-local video receipts."""

import json
import re
from datetime import UTC, datetime

from . import task_index, video_annotations, video_generation
from .catalog import RevisionConflict, digest, timestamp_title

_JOB = re.compile(r"video:(task-[a-f0-9]{32}):(analysis|generation):([a-f0-9]{32})")


def _updated(value):
    return datetime.fromisoformat(value).timestamp()


def _generation_token(folder, video):
    return digest(json.dumps([str(folder.resolve()), video["updated_at"]]).encode())[:32]


def _rows(folder, task):
    tid = folder.name
    video = video_annotations.read_receipt(folder / "video.json")
    title = task.get("title") or video.get("title") or timestamp_title(task["created_at"])
    updated = _updated(video["updated_at"])
    state = video["status"]
    recoverable = video_generation.is_recoverable(folder)
    if state == "running" and not recoverable and datetime.now(UTC).timestamp() - updated > 1200:
        state = "failed"
    if state not in {"running", "ready", "failed"}:
        return
    token = _generation_token(folder, video)
    common = {"task_id": tid, "title": title}
    yield {
        **common, "id": f"video:{tid}:generation:{token}", "lane": "video_generation",
        "state": state, "updated": updated, "stage": "generation", "features": [],
        "done": int(state == "ready"), "total": int(state == "ready"),
        "reason": ("recovery_available" if recoverable else "no_recovery") if state == "failed" else None,
        "can_cancel": False, "can_retry": state == "failed" and recoverable,
    }
    # Older default profiles are not evidence of an explicit analysis request.
    if state != "ready" or not (folder / "analysis-selection.json").is_file():
        return
    sha = video["sha256"]
    if not re.fullmatch("[a-f0-9]{64}", sha):
        return
    # Bind to the attempt visible before the status read. A concurrent retry
    # must never make this row actionable against its replacement.
    selected = video_annotations.read_receipt(folder / "analysis-selection.json")
    record = video_annotations.status(folder, sha)
    if record["status"] == "idle" or not record.get("features"):
        return
    features = video_annotations.normalize(record["features"])
    token = video_annotations.attempt(folder, sha, features, selection=selected)
    stage = record.get("stage", record["status"])
    if stage not in (*video_annotations.ACTIVE, "failed", "interrupted", "cancelled", "cancelling", "ready"):
        return
    state = {"analyzing": "running", "exporting": "running", "interrupted": "failed"}.get(
        record["status"], record["status"])
    if state == "ready" and record.get("ocr_missing"):
        state = "partial"
    done = record.get("done", record.get("frames", 0))
    total = record.get("total", record.get("frames", 0))
    if type(done) is not int or type(total) is not int or not 0 <= done <= total:
        done = total = 0
    reason = record.get("reason")
    if state == "partial":
        reason = "ocr_missing"
    elif record["status"] == "interrupted":
        reason = "interrupted"
    elif state == "failed":
        reason = "analysis_failed"
    elif reason not in ("capacity", "heavy_capacity", "low_memory", "low_vram", "cpu_busy", "resource_busy"):
        reason = None
    yield {
        **common, "id": f"video:{tid}:analysis:{token}", "lane": "video_analysis",
        "state": state, "stage": stage, "features": features, "reason": reason,
        "done": done, "total": total, "updated": _updated(record.get("updated_at", video["updated_at"])),
        "can_cancel": state in {"queued", "running"}, "can_retry": state in {"failed", "cancelled", "partial"},
    }


def _read(catalog, tid):
    task_file = catalog.runs / "tasks" / (tid + ".json")
    folder = catalog.runs / "videos" / tid
    if (not task_file.resolve().is_relative_to(catalog.runs.resolve())
            or not folder.resolve().is_relative_to(catalog.runs.resolve())):
        raise ValueError("无效的视频任务路径。")
    task = video_annotations.read_receipt(task_file)
    if task["id"] != tid:
        raise ValueError("视频任务标识不一致。")
    return folder, task


def list_jobs(catalog):
    """Return only bounded public fields. VLM inputs and remote handles stay private."""
    items = []
    for path in (catalog.runs / "videos").glob("task-*/video.json"):
        tid = path.parent.name
        if task_index.TASK_ID.fullmatch(tid):
            try:
                items.extend(_rows(*_read(catalog, tid)))
            except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
                continue
    return items


def control(catalog, job_id, action):
    match = _JOB.fullmatch(job_id) if isinstance(job_id, str) else None
    if not match or action not in ("retry", "cancel"):
        raise ValueError("无效的视频任务操作。")
    tid, kind, token = match.groups()
    folder, task = _read(catalog, tid)
    row = next((r for r in _rows(folder, task) if r["id"] == job_id), None)
    if not row or not row["can_" + action]:
        raise RevisionConflict("视频任务状态已变更，当前操作不可用。")
    video = video_annotations.read_receipt(folder / "video.json")
    if kind == "generation":
        if _generation_token(folder, video) != token:
            raise RevisionConflict("视频生成状态已更新，请刷新后重试。")
        video_generation.retry_recovery(folder, video["updated_at"])
        return
    if action == "cancel":
        video_annotations.cancel(folder, video["sha256"], row["features"], token)
    else:
        video_annotations.enqueue(folder, video["sha256"], row["features"], expected_attempt=token)
