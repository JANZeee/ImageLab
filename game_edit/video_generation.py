"""One paid video request per task, with pack-local playback and a durable receipt."""

import base64
import json
import re
import threading
import time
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


def config():
    # Always resolve the Google connection, even if another provider handles review.
    return {"model": MODEL, "available": bool(model_key(DEFAULT_VISION_MODEL)),
            "annotations": True, "selective_analysis": True,
            "durations": list(DURATIONS), "resolution": "720p"}


def _poll(key, ident):
    if not isinstance(ident, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,1024}", ident):
        raise gemini.GeminiError("视频任务编号无效。")
    req = Request(gemini.INTERACTIONS_URL + "/" + quote(ident, safe=""), headers={"Api-Revision": REVISION})
    req.add_unredirected_header("x-goog-api-key", key)
    limit = 64 * 1024**2
    try:
        with urlopen(req, timeout=90) as response:
            raw = response.read(limit + 1)
        if len(raw) <= limit:
            result = json.loads(raw)
            if isinstance(result, dict):
                if result.get("status") not in ("queued", "in_progress", "running"):
                    from . import api_usage
                    api_usage.record("gemini", MODEL, "video", result)
                return result
    except HTTPError as exc:
        raise gemini.GeminiError(gemini.http_error_summary(exc)) from None
    except (ValueError, OSError, HTTPException, RecursionError):
        pass
    raise gemini.GeminiError("无法读取视频生成结果。")


def generate(key, prompt, seconds, image):
    body = {"model": MODEL, "input": prompt,
            "response_format": {"type": "video", "aspect_ratio": "16:9", "resolution": "720p",
                                "duration": f"{seconds}s"}}
    if image:
        body.update(input=[gemini.image_part(image, "image/png"), {"type": "text", "text": prompt}],
                    generation_config={"video_config": {"task": "image_to_video"}})
    deadline = time.monotonic() + 900
    result = gemini._post(gemini.INTERACTIONS_URL, body, key, timeout=750, **{"Api-Revision": REVISION})
    while result.get("status") in ("in_progress", "queued", "running"):
        if time.monotonic() >= deadline:
            raise gemini.GeminiError("视频生成超时，请检查 Google 任务记录。")
        time.sleep(5)
        result = _poll(key, result.get("id"))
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
                    if raw[4:8] == b"ftyp" and b"moov" in raw and b"mdat" in raw:
                        return raw
    raise gemini.GeminiError("模型未返回有效的 MP4 视频。")


def _render(folder, receipt, key, image):
    try:
        try:
            data = generate(key, receipt["prompt"], receipt["seconds"], image)
            publish_bytes(data, folder / "clip.mp4")
            receipt.update(status="ready", size=len(data), sha256=digest(data))
        except gemini.GeminiError as exc:
            receipt.update(status="failed", error=str(exc))
        except Exception:
            # Never expose provider bodies, authorization headers or image bytes.
            receipt.update(status="failed", error="视频生成失败，请检查网络和本地存储空间。")
        receipt["updated_at"] = datetime.now(UTC).isoformat()
        write_json(folder / "video.json", receipt)
    finally:
        _SLOT.release()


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
        if previous["status"] != "draft":
            raise RevisionConflict("此任务已有内容，请新建任务。")
        key = model_key(DEFAULT_VISION_MODEL)
        if not key:
            raise ValueError("请先在设置中连接 Google Gemini。")
        if not _SLOT.acquire(blocking=False):
            raise RevisionConflict("已有两个视频正在生成，请稍后再试。")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if image:
                source_path = folder / "source.png"
                if not source_path.exists():
                    publish_bytes(image, source_path)
                elif digest(source_path.read_bytes()) != options["source_sha256"]:
                    raise RevisionConflict("此任务已有内容，请新建任务。")
            receipt = {**options, "status": "running", "updated_at": datetime.now(UTC).isoformat()}
            write_json(folder / "video.json", receipt)
            threading.Thread(target=_render, args=(folder, receipt.copy(), key, image),
                             name="video-" + tid, daemon=True).start()
        except Exception:
            _SLOT.release()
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
