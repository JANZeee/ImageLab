"""One edit per run. Network and offline tools implement the same call signatures."""

import hashlib
import json
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .images import as_png, compare_pixels, publish_png


@dataclass(frozen=True)
class EditTools:
    editor_name: str
    edit: Callable[[bytes, str, str], bytes]
    reviewer_name: str | None = None
    review: Callable[[bytes, str, bytes, str], dict] | None = None


class RunError(RuntimeError):
    """The run directory contains a record of the failed operation."""

    def __init__(self, message, run_dir=None, stage=None):
        super().__init__(message)
        self.run_dir, self.stage = run_dir, stage


def publish_path(source: Path, target: Path, *, replace=False):
    """Allow a transient Windows sharing lock to clear without redoing a model call."""
    move = source.replace if replace else source.rename
    for attempt in range(8):
        try:
            return move(target)
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 7:
                raise
            time.sleep(min(0.01 * 2**attempt, 0.16))


def write_json(path: Path, value: dict) -> None:
    content = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    stream = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".tmp", dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        publish_path(temporary, path, replace=True)
    finally:
        temporary.unlink(missing_ok=True)


def run_edit(source: bytes, mime: str, intent: str, *, tools: EditTools,
             runs_dir: Path, run_id: str | None = None) -> tuple[Path, str]:
    """Persist the candidate before reviewing it so review failures retain the edit."""
    intent = intent.strip()
    if not intent:
        raise ValueError("请输入编辑意图。")
    extension = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[mime]
    run_dir = runs_dir / (run_id or uuid4().hex)
    run_dir.mkdir(parents=True, exist_ok=False)
    manifest = {
        "schema_version": 1,
        "run_id": run_dir.name,
        "created_at": datetime.now(UTC).isoformat(),
        "intent": intent,
        "editor": tools.editor_name,
        "reviewer": tools.reviewer_name,
        "input": f"source.{extension}",
        "input_sha256": hashlib.sha256(source).hexdigest(),
        "stage": "edit",
    }
    manifest_path = run_dir / "run.json"
    write_json(manifest_path, manifest)
    try:
        (run_dir / manifest["input"]).write_bytes(source)
        candidate = as_png(tools.edit(source, mime, intent))
        pixels = compare_pixels(source, candidate)
        publish_png(candidate, run_dir / "edited.png")
        digest = hashlib.sha256(candidate).hexdigest()
        manifest.update(stage="review", output="edited.png", output_sha256=digest, pixel_checks=pixels)
        write_json(manifest_path, manifest)
        if tools.review:
            report = tools.review(source, mime, candidate, intent)
            if report["status"] not in {"pass", "fail", "needs_review"}:
                raise ValueError("审查工具返回了未知状态。")
            if report["status"] == "pass" and pixels["pixels_identical"]:
                report = {**report, "status": "needs_review", "reasons": [
                    *report["reasons"], "原图和成图像素完全相同，请确认输入是否已满足指令。",
                ]}
        else:
            report = {"status": "not_requested", "source": None, "reasons": [], "annotations": []}
        review_status = report["status"]
        annotations = {
            "image": "edited.png",
            "image_sha256": digest,
            "image_size": pixels["output_size"],
            "coordinate_system": "absolute_pixels_xyxy_half_open",
            "source": report["source"],
            "review_status": review_status,
            "objects": report["annotations"],
        }
        write_json(run_dir / "annotations.json", annotations)
        write_json(run_dir / "review.json", {
            **{key: value for key, value in report.items() if key != "annotations"},
            "pixel_checks": pixels,
            "image_sha256": digest,
        })
        manifest.update(stage="completed", review_status=review_status)
        write_json(manifest_path, manifest)
    except Exception as exc:
        failed_stage = manifest["stage"]
        manifest.update(stage="failed", failed_stage=failed_stage, error_type=type(exc).__name__)
        write_json(manifest_path, manifest)
        raise RunError(f"{failed_stage} 阶段失败。运行目录 {run_dir}。{exc}", run_dir, failed_stage) from exc

    return run_dir, review_status
