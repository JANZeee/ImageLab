"""Pack-local workbench tasks. An immutable draft owns one source and its edit tree."""

import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from functools import lru_cache

from .catalog import RevisionConflict, case_user_title, optional_title, timestamp_title, digest
from .images import publish_bytes
from .layout import _render_lock


def _root_id(task_id):
    return "local-" + task_id.removeprefix("task-")


def _task_path(catalog, task_id):
    if not isinstance(task_id, str) or not re.fullmatch(r"task-[a-f0-9]{32}", task_id):
        raise ValueError("无效的任务 ID。")
    return catalog.runs / "tasks" / (task_id + ".json")


def create(catalog, payload):
    request_id = payload.get("request_id")
    if (payload.keys() - {"request_id", "title"} or not isinstance(request_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id)):
        raise ValueError("请提供有效的新任务请求 ID。")
    title = optional_title(payload.get("title"))
    tid = "task-" + digest(request_id.encode())[:32]
    path = _task_path(catalog, tid)
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"id": tid, "title": title, "created_at": datetime.now(UTC).isoformat()}
    try:
        publish_bytes(json.dumps(row, ensure_ascii=False).encode(), path)
    except FileExistsError:
        row = json.loads(path.read_bytes())
        if title != row["title"]:
            raise RevisionConflict("此请求 ID 已用于不同的任务名称。")
    return _views(catalog, [row])[0]


@lru_cache(maxsize=2048)
def _case_summary(path, modified_ns, size):
    # Published case records are immutable. Cache small fields rather than
    # reparsing full geometry and model receipts every time the sidebar opens.
    case = json.loads(path.read_bytes())
    created = case.get("created_at") or datetime.fromtimestamp(modified_ns / 1e9, UTC).isoformat()
    return case["id"], case.get("parent_case_id"), created, case_user_title(case)


def _views(catalog, tasks):
    cases, children = {}, defaultdict(list)
    if any((catalog.imports / _root_id(t["id"]) / "case.json").is_file() for t in tasks):
        for path in catalog.imports.glob("local-*/case.json"):
            info = path.stat()
            cid, parent, created, title = _case_summary(path, info.st_mtime_ns, info.st_size)
            cases[cid] = (created, title)
            if parent:
                children[parent].append(cid)
    result = []
    for task in tasks:
        root = _root_id(task["id"])
        video_path = catalog.runs / "videos" / task["id"] / "video.json"
        if video_path.is_file():
            from . import video_annotations
            video = video_annotations.read_receipt(video_path)
            if video["status"] == "ready":
                video["annotations"] = video_annotations.status(video_path.parent, video["sha256"])
            if (video["status"] == "running" and
                    (datetime.now(UTC) - datetime.fromisoformat(video["updated_at"])).total_seconds() > 1200):
                video.update(status="failed", error="视频任务中断，请检查 Google 任务记录。")
            result.append({**task, "title": task["title"] or video["title"] or timestamp_title(task["created_at"]),
                           "status": "active", "root_case_id": None, "latest_case_id": None, "case_ids": [],
                           "video": video, "updated_at": video["updated_at"]})
            continue
        members = []
        if root in cases:
            pending, seen = [root], set()
            while pending:
                cid = pending.pop()
                if cid not in seen:
                    seen.add(cid)
                    pending.extend(children[cid])
            members = [root, *sorted(seen - {root}, key=lambda cid: (cases[cid][0], cid))]
        result.append({
            **task, "title": task["title"] or (cases[root][1] if members else None) or timestamp_title(task["created_at"]),
            "status": "active" if members else "draft", "root_case_id": root if members else None,
            "latest_case_id": members[-1] if members else None, "case_ids": members,
            "updated_at": max(task["created_at"], cases[members[-1]][0]) if members else task["created_at"],
        })
    return sorted(result, key=lambda task: (task["updated_at"], task["id"]), reverse=True)


def list_tasks(catalog):
    return _views(catalog, [json.loads(p.read_bytes()) for p in (catalog.runs / "tasks").glob("task-*.json")])


def get(catalog, task_id):
    return _views(catalog, [json.loads(_task_path(catalog, task_id).read_bytes())])[0]


def start(catalog, task_id, route, payload, produce):
    """Atomically publish the source at the draft's reserved case ID.

    Membership becomes visible as part of the catalog's existing atomic case
    publication, even if the HTTP client or service exits before replying.
    """
    path = _task_path(catalog, task_id)
    if not path.is_file():
        raise KeyError(task_id)
    recipe = digest(json.dumps([route, {k: v for k, v in payload.items() if k != "request_id"}],
                               ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())
    cid = _root_id(task_id)
    with _render_lock(path.with_suffix(".lock"), "此任务正在创建首张图像，请稍后查看。"):
        if (catalog.runs / "videos" / task_id / "video.json").is_file():
            raise RevisionConflict("此任务已有内容，请新建任务。")
        if (catalog.imports / cid / "case.json").is_file():
            pair = catalog.get(cid)
            if pair.data.get("task_input_sha256") != recipe:
                raise RevisionConflict("此任务已有起始图像，请在该图上继续编辑或新建任务。")
            if digest(pair.asset("after").read_bytes()) != pair.data.get("after_sha256"):
                raise RevisionConflict("任务起始图像与保存记录不一致。")
            if route == "/api/generations":
                from .scene_generation import saved_reference
                saved_reference(pair)
            return pair.public()
        if route == "/api/generations":
            attempt = payload.get("request_id", recipe)
            if not isinstance(attempt, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", attempt):
                raise ValueError("无效的生成请求 ID。")
            # Keep one task's model receipts separate from other tasks and the legacy API.
            payload = {**payload, "request_id": digest((task_id + ":" + attempt).encode())}
        return produce(payload, case_id=cid, task_input_sha256=recipe)
