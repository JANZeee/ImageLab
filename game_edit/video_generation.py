"""One paid video request per task, with pack-local playback and a durable receipt."""

import base64
import json
import logging
import re
import threading
import time
from contextlib import ExitStack
from datetime import UTC, datetime
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from . import gemini, tasks, video_annotations
from .catalog import RevisionConflict, clean_text, digest, optional_title, upload_png
from .images import publish_bytes
from .layout import _render_lock
from .model_policy import DEFAULT_VISION_MODEL, model_key
from .workflow import write_json

MODEL = "gemini-omni-1.2-flash"
DURATIONS = (3, 5, 8, 10)
REVISION = "2026-05-20"
_SLOT = threading.BoundedSemaphore(2)
_PENDING = ("queued", "in_progress", "running")
_LIMIT = 64 * 1024**2
_LOG = logging.getLogger(__name__)


class _TransientPoll(gemini.GeminiError):
    """Only a read can be retried automatically."""


class _Deferred(gemini.GeminiError):
    """Keep the operation handle for another read-only attempt on startup."""


class _Stopping(Exception):
    """Leave the receipt running for the next startup."""


def config():
    # Always resolve the Google connection, even if another provider handles review.
    return {"model": MODEL, "available": bool(model_key(DEFAULT_VISION_MODEL)),
            "annotations": True, "selective_analysis": True,
            "durations": list(DURATIONS), "resolution": "720p"}


def _validate_id(ident):
    if not isinstance(ident, str) or ident in (".", "..") or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,1024}", ident):
        raise gemini.GeminiError("视频任务编号无效，未自动重新提交。")


def _poll(key, ident):
    _validate_id(ident)
    req = Request(gemini.INTERACTIONS_URL + "/" + quote(ident, safe=""), headers={"Api-Revision": REVISION})
    req.add_unredirected_header("x-goog-api-key", key)
    try:
        with urlopen(req, timeout=90) as response:
            raw = response.read(_LIMIT + 1)
        if len(raw) <= _LIMIT:
            result = json.loads(raw)
            if isinstance(result, dict):
                if result.get("id", ident) != ident:
                    raise gemini.GeminiError("返回的视频任务编号不匹配。")
                if result.get("status") not in _PENDING:
                    from . import api_usage
                    api_usage.record("gemini", MODEL, "video", result)
                return result
    except HTTPError as exc:
        summary = gemini.http_error_summary(exc)
        if exc.code in (408, 429) or 500 <= exc.code < 600:
            raise _TransientPoll(summary) from None
        if exc.code in (401, 403):
            raise _Deferred(summary + " 请检查 Google 连接后重启工作台继续查询。") from None
        raise gemini.GeminiError(summary) from None
    except (ValueError, OSError, HTTPException, RecursionError):
        raise _TransientPoll("无法读取视频生成结果。") from None
    raise gemini.GeminiError("无法读取视频生成结果。")


def _wait_for_video(key, ident, deadline, *, stop=None):
    delay, retries = (0 if stop is not None else 5), 0
    while True:
        if stop is None:
            time.sleep(delay)
        elif stop.wait(delay):
            raise _Stopping
        if time.monotonic() >= deadline:
            raise _Deferred("等待视频超时，重启工作台可继续查询，未自动重新提交。")
        try:
            result = _poll(key, ident)
        except _TransientPoll:
            if retries >= 2:
                raise _Deferred("视频查询连续失败，网络恢复后重启工作台可继续查询，未自动重新提交。") from None
            delay, retries = 2**retries, retries + 1
            continue
        if result.get("status") not in _PENDING:
            return _decode(result)
        delay, retries = 5, 0


def generate(key, prompt, seconds, image, *, checkpoint=None):
    body = {"model": MODEL, "input": prompt,
            "response_format": {"type": "video", "aspect_ratio": "16:9", "resolution": "720p",
                                "duration": f"{seconds}s"}}
    if image:
        body.update(input=[gemini.image_part(image, "image/png"), {"type": "text", "text": prompt}],
                    generation_config={"video_config": {"task": "image_to_video"}})
    deadline = time.monotonic() + 900
    result = gemini._post(gemini.INTERACTIONS_URL, body, key, timeout=750, **{"Api-Revision": REVISION})
    if result.get("id") is not None or result.get("status") in _PENDING:
        ident = result.get("id")
        _validate_id(ident)
        if checkpoint:
            checkpoint(ident)
        if result.get("status") in _PENDING:
            return _wait_for_video(key, ident, deadline)
    return _decode(result)


def _valid_clip(raw):
    return raw[4:8] == b"ftyp" and b"moov" in raw and b"mdat" in raw


def _decode(result):
    if result.get("status") == "completed":
        for step in result.get("steps", []):
            if step.get("type") != "model_output":
                continue
            for part in step.get("content", []):
                if part.get("type") == "video" and isinstance(part.get("data"), str):
                    try:
                        raw = base64.b64decode(part["data"], validate=True)
                    except ValueError:
                        break
                    if _valid_clip(raw):
                        return raw
    raise gemini.GeminiError("模型未返回有效的 MP4 视频。")


def is_recoverable(folder):
    return (folder / "operation.json").is_file() or (folder / "clip.mp4").is_file()


def _operation(folder, receipt, ident):
    # Separate from the public video.json. Bind a handle to the original task and inputs.
    inputs = [folder.name, ident, *(receipt.get(k) for k in ("prompt", "seconds", "model", "source_sha256"))]
    return {"id": ident, "request_sha256": digest(json.dumps(inputs).encode())}


def _save(folder, receipt, status, **fields):
    receipt.update(status=status, updated_at=datetime.now(UTC).isoformat(), **fields)
    write_json(folder / "video.json", receipt)


def _resume(folder, receipt, stop):
    clip = folder / "clip.mp4"
    if clip.is_file():
        with clip.open("rb") as stream:
            data = stream.read(_LIMIT + 1)
        if (len(data) > _LIMIT or not _valid_clip(data) or receipt.get("size", len(data)) != len(data)
                or ("sha256" in receipt and receipt["sha256"] != digest(data))):
            raise gemini.GeminiError("本地视频损坏或摘要不匹配，未自动重新提交。")
        return data
    path = folder / "operation.json"
    if not path.is_file():
        raise gemini.GeminiError("视频请求状态未知，未自动重新提交，请检查 Google 任务记录。")
    try:
        handle = video_annotations.read_receipt(path)
    except (ValueError, RecursionError):
        raise gemini.GeminiError("视频任务恢复记录损坏，未自动重新提交。") from None
    ident = handle.get("id") if isinstance(handle, dict) else None
    _validate_id(ident)
    if handle != _operation(folder, receipt, ident):
        raise gemini.GeminiError("视频任务恢复记录与请求不匹配，未自动重新提交。")
    key = model_key(DEFAULT_VISION_MODEL)
    if not key:
        raise _Deferred("请重新连接 Google Gemini 后重启工作台继续查询，未自动重新提交。")
    data = _wait_for_video(key, ident, time.monotonic() + 900, stop=stop)
    publish_bytes(data, clip)
    return data


def _render(gate, folder, receipt, *, key=None, image=None, stop=None):
    """The submitter alone may POST. A recovery worker can only read a clip or poll."""
    with gate:
        operation = folder / "operation.json"
        clip = folder / "clip.mp4"

        def checkpoint(ident):
            write_json(operation, _operation(folder, receipt, ident))

        try:
            if stop is None:
                data = generate(key, receipt["prompt"], receipt["seconds"], image, checkpoint=checkpoint)
                publish_bytes(data, clip)
            else:
                receipt.pop("error", None)
                _save(folder, receipt, "running")
                data = _resume(folder, receipt, stop)
        except _Stopping:
            return  # Shutdown during recovery. Leave the request resumable.
        except _Deferred as exc:
            _save(folder, receipt, "failed", error=str(exc))
            return
        except gemini.GeminiError as exc:
            error = str(exc)
            if stop is None and not operation.is_file():
                error += " 未自动重新提交，请检查 Google 任务记录。"
            _save(folder, receipt, "failed", error=error)
        except Exception:  # noqa: BLE001 - never expose provider bodies, headers or image bytes
            _save(folder, receipt, "failed", error="视频生成失败，未自动重新提交，请检查网络和本地存储空间。")
            return
        else:
            _save(folder, receipt, "ready", size=len(data), sha256=digest(data))
        operation.unlink(missing_ok=True)


def _claim(folder, stop=None):
    # Acquire before publishing 'running' and hand ownership to the render thread.
    # The OS drops the file lock on process exit, including hard crashes.
    if stop is None:
        if not _SLOT.acquire(blocking=False):
            raise RevisionConflict("已有两个视频正在生成，请稍后再试。")
    else:
        while not _SLOT.acquire(timeout=.2):
            if stop.is_set():
                raise _Stopping
    gate = ExitStack()
    gate.callback(_SLOT.release)
    try:
        gate.enter_context(_render_lock(folder / "generation.lock", "视频任务正在处理，请稍后查看。"))
        return gate
    except BaseException:
        gate.close()
        raise


def _needs_recovery(folder, receipt):
    return receipt["status"] == "running" or (receipt["status"] == "failed" and is_recoverable(folder))


def _recover_pending(root, stop):
    for pattern in ("videos/task-*/video.json", "packs/*/videos/task-*/video.json"):
        for path in root.runs.glob(pattern):
            if stop.is_set():
                return
            folder = path.parent
            try:
                task_file = folder.parent.parent / "tasks" / (folder.name + ".json")
                if (not re.fullmatch(r"task-[a-f0-9]{32}", folder.name) or not task_file.is_file()
                        or not path.resolve().is_relative_to(root.runs.resolve())):
                    continue
                if not _needs_recovery(folder, video_annotations.read_receipt(path)):
                    continue
                with _claim(folder, stop) as gate:
                    receipt = video_annotations.read_receipt(path)
                    if not stop.is_set() and _needs_recovery(folder, receipt):
                        _render(gate.pop_all(), folder, receipt, stop=stop)
            except (RevisionConflict, _Stopping):
                continue
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                _LOG.warning("Unable to recover local video task %s", folder.name)


def start_worker(root):
    stop = threading.Event()
    threading.Thread(target=_recover_pending, args=(root, stop), daemon=True, name="video-recovery").start()
    return stop


def retry_recovery(folder, expected_update):
    """Only resume a recorded operation or a local clip. Never re-enter submit."""
    with _claim(folder) as gate:
        receipt = video_annotations.read_receipt(folder / "video.json")
        if (receipt["updated_at"] != expected_update or receipt["status"] != "failed"
                or not is_recoverable(folder)):
            raise RevisionConflict("视频任务已变更，或没有可以恢复的生成记录。")
        receipt.pop("error", None)
        _save(folder, receipt, "running")
        owned = gate.pop_all()
        try:
            threading.Thread(target=_render, args=(owned, folder, receipt),
                             kwargs={"stop": threading.Event()}, name="video-retry", daemon=True).start()
        except RuntimeError:
            with owned:
                _save(folder, receipt, "failed", error="无法启动查询，请稍后重试。")
            raise


def submit(catalog, data):
    if data.keys() - {"task_id", "title", "source_image", "prompt", "seconds"}:
        raise ValueError("无效的视频生成参数。")
    tid = data.get("task_id")
    task_path = tasks._task_path(catalog, tid)
    if not task_path.is_file():
        raise KeyError(tid)
    title = optional_title(data.get("title"))
    prompt = clean_text(data.get("prompt"), "视频描述")
    seconds = data.get("seconds", 5)
    if type(seconds) is not int or seconds not in DURATIONS:
        raise ValueError("请选择支持的视频时长。")
    image = upload_png(data["source_image"]) if "source_image" in data else None
    options = {"title": title, "prompt": prompt, "seconds": seconds, "model": MODEL,
               "source_sha256": digest(image) if image else None}
    folder = catalog.runs / "videos" / tid
    with _render_lock(task_path.with_suffix(".lock"), "任务正在提交，请稍后查看。"):
        previous = tasks.get(catalog, tid)
        if previous.get("video") and all(previous["video"].get(k) == v for k, v in options.items()):
            return previous
        if previous["status"] != "draft" or is_recoverable(folder):
            raise RevisionConflict("此任务已有内容，请新建任务。")
        key = model_key(DEFAULT_VISION_MODEL)
        if not key:
            raise ValueError("请先在设置中连接 Google Gemini。")
        folder.mkdir(parents=True, exist_ok=True)
        gate = _claim(folder)
        try:
            if image:
                source_path = folder / "source.png"
                if not source_path.exists():
                    publish_bytes(image, source_path)
                elif digest(source_path.read_bytes()) != options["source_sha256"]:
                    raise RevisionConflict("此任务已有内容，请新建任务。")
            receipt = {**options, "status": "running", "updated_at": datetime.now(UTC).isoformat()}
            write_json(folder / "video.json", receipt)
            threading.Thread(target=_render, args=(gate, folder, receipt.copy()), kwargs={"key": key, "image": image},
                             name="video-" + tid, daemon=True).start()
        except Exception:
            gate.close()
            raise
    return tasks.get(catalog, tid)


def annotate(catalog, data):
    if set(data) - {"features"} != {"task_id", "sha256"}:
        raise ValueError("请提供视频任务和文件摘要。")
    # Old clients had one explicit 'annotate all' action. Generating a video
    # itself never calls this endpoint or installs analysis models.
    features = video_annotations.normalize(data.get("features", list(video_annotations.FEATURES)))
    tid = data["task_id"]
    record = tasks.get(catalog, tid).get("video")
    if not record or record["status"] != "ready" or record["sha256"] != data["sha256"]:
        raise RevisionConflict("视频尚未就绪或内容已变更。")
    current = record["annotations"]
    if current["status"] in video_annotations.ACTIVE and current["features"] != features:
        raise RevisionConflict("视频正在分析，请等待当前任务完成。")
    video_annotations.enqueue(catalog.runs / "videos" / tid, record["sha256"], features)
    return tasks.get(catalog, tid)


def stream(handler, catalog, tid, filename="clip.mp4"):
    record = tasks.get(catalog, tid).get("video")
    if not record or record["status"] != "ready":
        raise FileNotFoundError
    if filename == "clip.mp4":
        expected = record["size"]
    elif filename in video_annotations.FILES and record["annotations"]["status"] == "ready":
        expected = record["annotations"]["sizes"][filename]
    else:
        raise FileNotFoundError
    folder = catalog.runs / "videos" / tid
    if filename != "clip.mp4":
        folder = video_annotations.output_dir(folder, record["sha256"], record["annotations"]["features"])
    path = folder / filename
    size = path.stat().st_size
    if size != expected:
        raise FileNotFoundError
    header = handler.headers.get("Range")
    start, end = 0, size - 1
    if header is not None:
        match = re.fullmatch(r"bytes=([0-9]{0,18})-([0-9]{0,18})", header)
        if match and match[1]:
            start = int(match[1])
            if match[2]:
                end = min(end, int(match[2]))
        elif match and match[2]:
            start = max(0, size - int(match[2]))
        else:
            start = size
        if start > end:
            handler.send_response(416)
            handler.send_header("Content-Range", f"bytes */{size}")
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return
    with path.open("rb") as handle:
        handler.send_response(206 if header else 200)
        if filename == "annotations.zip":
            handler.send_header("Content-Type", "application/zip")
            handler.send_header("Content-Disposition", f'attachment; filename="{tid}-annotations.zip"')
        else:
            handler.send_header("Content-Type", "video/mp4")
        handler.send_header("Accept-Ranges", "bytes")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Cache-Control", "private, no-store")
        if header:
            handler.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        remaining = end - start + 1
        handler.send_header("Content-Length", str(remaining))
        handler.end_headers()
        handle.seek(start)
        try:
            while remaining:
                chunk = handle.read(min(remaining, 128 * 1024))
                if not chunk:
                    break
                handler.wfile.write(chunk)
                remaining -= len(chunk)
        except ConnectionError:
            pass  # Seeking or leaving the page closes the previous playback request.
