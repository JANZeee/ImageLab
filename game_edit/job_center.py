"""Workbench task center. Public rows contain no prompts, provider handles or lock tokens."""

import re

from . import (
    frame_annotations,
    hud_digit_audit,
    job_scheduler,
    perception,
    render_jobs,
    resource_scheduler,
    tasks,
    video_jobs,
)
from .catalog import RevisionConflict, digest
from .images import publish_bytes
from .job_queue import CONTROL_LANES, validate
from .layout import _render_lock

_RETRY = {"failed", "partial", "cancelled"}
_ACTIVE = {"running", "queued"}


def _pack(catalog):
    return catalog.runs.name if catalog.root_catalog is not None else "base"


def _step(row, paused, titles):
    lane, cid = row["lane"], row["cid"]
    title, tid, version = titles.get(cid, (cid, None, None))
    state, reason = row["state"], row["reason"]
    missing = []
    if reason and reason.startswith("missing:"):
        missing = reason[8:].split(",")
        reason = "result_incomplete"
    if state in _ACTIVE and row["cancel_requested"]:
        state, reason = "cancelling", None
    elif state == "queued" and lane in paused:
        reason = "paused"
    elif state == "failed":
        reason = "step_failed"
    elif state == "superseded":
        reason = "image_changed"
    total, done = row["total"], row["done"]
    if state in ("ready", "needs_review"):
        done = total = total or 1
    return {"id": "image:" + row["run_id"], "lane": lane, "case_id": cid,
            "task_id": tid, "title": title, "version": version, "state": state,
            "stage": row["stage"], "updated": row["updated"], "done": done, "total": total,
            "reason": reason, "missing": missing, "can_cancel": state in _ACTIVE, "can_retry": state in _RETRY}


def overview(catalog):
    from . import job_history, training_jobs, worker_health

    root = catalog.root_catalog or catalog
    queue = catalog.job_queue
    job_history.import_once(catalog)
    titles = {cid: (task["title"], task["id"], i) for task in tasks.list_tasks(catalog)
              for i, cid in enumerate(task["case_ids"], 1)}
    paused = [k for k, v in queue.snapshot().items() if v["paused"]]
    entries = [_step(row, paused, titles) for row in queue.rows(_pack(catalog))]
    entries.extend(render_jobs.list_jobs(catalog, paused, titles))
    entries.extend(video_jobs.list_jobs(catalog))
    entries.sort(key=lambda item: (item["state"] not in {"running", "cancelling", "queued"}, -item["updated"]))
    return {"jobs": entries, "paused": paused, "resources": resource_scheduler.snapshot(root.runs),
            "worker_health": worker_health.snapshot(catalog), "exports": training_jobs.recent(catalog)}


def _retry(catalog, run_id):
    queue = catalog.job_queue
    # Revalidate inside the lock. Double clicks from two windows must not
    # create two new attempts, even if the first retry finishes immediately.
    lock = queue.path.parent / "worker-locks" / "retry" / (run_id + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with _render_lock(lock):
        rows = queue.rows(_pack(catalog), run_id)
        if not rows or rows[0]["state"] not in _RETRY:
            raise RevisionConflict("任务状态已更新，请刷新后重试。")
        row = rows[0]
        lane, cid, sha = row["lane"], row["cid"], row["sha"]
        validate(lane, row["pack"], cid, sha)
        pair = catalog.get(cid)
        if pair.data.get("after_sha256") != sha or digest(pair.asset("after").read_bytes()) != sha:
            raise RevisionConflict("图像已变化，请在当前版本重新标注。")
        if lane == "annotations":
            frame_annotations.enqueue(catalog, cid, sha, retry=True, retry_only=True)
        elif lane == "perception":
            perception.enqueue(catalog, cid, sha, retry=True)
        else:
            memory = hud_digit_audit.frame_memory(pair.data)
            marker = catalog.imports / cid / (hud_digit_audit.MEMORY_PENDING if memory else hud_digit_audit.PENDING)
            path = hud_digit_audit._path(catalog, cid, sha, memory)
            path.parent.mkdir(exist_ok=True, parents=True)
            with _render_lock(path.with_suffix(".lock")):
                receipt = hud_digit_audit.get(catalog, cid, current_only=True)
                if receipt and receipt["status"] not in {"error", "incomplete"}:
                    raise RevisionConflict("任务状态已更新，请刷新后重试。")
                if not marker.exists():
                    publish_bytes(sha.encode("ascii"), marker)
                queue.put(lane, row["pack"], cid, sha, marker)
        if queue.rows(_pack(catalog), run_id):
            raise RevisionConflict("任务状态已更新，请刷新后重试。")


def control(catalog, data):
    root = catalog.root_catalog or catalog
    action = data.get("action")
    if action == "mode" and set(data) == {"action", "mode"} and data["mode"] in ("eco", "auto"):
        resource_scheduler.set_mode(root.runs, data["mode"])
    elif action in ("pause", "resume") and set(data) == {"action", "lane"} and data["lane"] in CONTROL_LANES:
        catalog.job_queue.pause(data["lane"], action == "pause")
    elif action in ("cancel", "retry") and set(data) == {"action", "id"} and isinstance(data["id"], str):
        ident = data["id"]
        if ident.startswith("video:"):
            video_jobs.control(catalog, ident, action)
        elif match := re.fullmatch("render:([0-9a-f]{32})", ident):
            render_jobs.control(catalog, match[1], action)
        elif match := re.fullmatch("image:([0-9a-f]{32})", ident):
            if action == "retry":
                _retry(catalog, match[1])
            else:
                job = catalog.job_queue.request_cancel(_pack(catalog), match[1])
                if not job:
                    raise RevisionConflict("任务状态已更新，请刷新后重试。")
                if not job.token:
                    job_scheduler.settle_cancel(catalog, job)
        else:
            raise ValueError("无效的任务编号。")
    else:
        raise ValueError("无效的调度请求。")
    return {"ok": True}
