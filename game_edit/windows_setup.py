"""First-run state and opt-in, offline checks for the Windows desktop bundle."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import model_cache, settings_store
from .model_policy import EXTERNAL
from .workflow import write_json


def enabled():
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def _existing_user(settings, runs):
    # The launcher and workers create locks, databases and a port marker even on
    # first launch. Look for work and decisions made by the user, not directories.
    if any((settings / name).is_file() for name in (
            "agents.json", "local-models.json", "local-ocr-models.txt", "annotation-defaults.json")):
        return True
    if (settings.parent / "workbench.json").is_file():
        return True
    if any(os.environ.get(name) for name in (
            "GEMINI_API_KEY", "GOOGLE_API_KEY", *EXTERNAL.values(), "RAZERIMAGELAB_PEOPLE_MODEL",
            "GAME_EDIT_PEOPLE_MODEL", "RAZERIMAGELAB_OCR_MODELS")):
        return True
    if any(next(runs.glob(pattern), None) is not None for pattern in (
            "tasks/*.json", "pairs/*/case.json", "labels/*/*.json", "videos/*/video.json",
            "imported-datasets/*/pairs.json", "batch-plans/*.json")):
        return True
    # Probe only the cache directories. Hashing model files belongs to the manager.
    folder = model_cache.cached_file("")
    return next(folder.glob("*.onnx"), None) is not None or (folder / "ppocr-en/onnx").is_dir()


def _result(state):
    return {"enabled": state != "disabled", "auto_show": state == "new", "state": state}


def status(runs):
    if not enabled():
        return _result("disabled")
    settings = settings_store.directory()
    try:
        record = json.loads((settings / "windows-setup.json").read_bytes())
        if isinstance(record, dict) and record.get("state") in ("completed", "skipped"):
            return _result(record["state"])
    except (FileNotFoundError, ValueError, RecursionError):
        pass
    return _result("existing" if _existing_user(settings, runs) else "new")


def save(data):
    if set(data) != {"action"} or data["action"] not in ("complete", "skip"):
        raise ValueError("Expected a setup action of complete or skip.")
    state = "completed" if data["action"] == "complete" else "skipped"
    folder = settings_store.directory()
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / "windows-setup.json", {"state": state})
    return _result(state)


def _workspace(runs):
    try:
        for folder in (runs, settings_store.directory(), model_cache.cached_file("")):
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=folder) as probe:
                probe.write(b"ok")
                probe.flush()
    except OSError:
        return {"ok": False, "detail": "write_failed"}
    return {"ok": True, "detail": "writable"}


def _ffmpeg():
    bundled = False
    try:
        import imageio_ffmpeg
        exe = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if not exe.is_absolute() or not exe.is_file():
            return {"ok": False, "detail": "unavailable", "bundled": False}
        exe = exe.resolve()
        root = Path(sys.executable).resolve().parent
        bundled = exe.is_relative_to(root) or exe.is_relative_to(Path(getattr(sys, "_MEIPASS", root)).resolve())
        # Use the preview pipeline's exact pixel format and encoder. Two opposite
        # luminances catch empty output, duplicated frames and broken decoders.
        pixels = 32 * 32 * 3
        frames = bytes(pixels) + b"\xff" * pixels
        cmd = [str(exe), "-nostdin", "-v", "error"]
        opts = dict(check=True, capture_output=True, timeout=5,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        with tempfile.TemporaryDirectory() as temp:
            video = str(Path(temp) / "probe.mp4")
            subprocess.run([*cmd, "-f", "rawvideo", "-pixel_format", "rgb24", "-s", "32x32",
                            "-r", "2", "-i", "pipe:0", "-frames:v", "2", "-c:v", "libx264",
                            "-pix_fmt", "yuv420p", video], input=frames, **opts)
            raw = subprocess.run([*cmd, "-i", video, "-frames:v", "2", "-pix_fmt", "rgb24",
                                  "-f", "rawvideo", "pipe:1"], **opts).stdout
        if len(raw) == len(frames) and max(raw[:pixels]) < 16 and min(raw[pixels:]) > 239:
            return {"ok": True, "detail": "roundtrip_ok", "bundled": bundled}
        reason = "roundtrip_failed"
    except subprocess.TimeoutExpired:
        reason = "timeout"
    except subprocess.CalledProcessError:
        reason = "roundtrip_failed"
    except (ImportError, OSError, RuntimeError, ValueError):
        reason = "unavailable"
    return {"ok": False, "detail": reason, "bundled": bundled}


def _inference():
    providers = []
    try:
        import cv2
        import numpy as np
        import onnxruntime as ort
        cv2.cvtColor(np.zeros((2, 2, 3), dtype=np.uint8), cv2.COLOR_RGB2GRAY)
        providers = ort.get_available_providers()
    except (AttributeError, ImportError, OSError, RuntimeError, ValueError):
        pass
    ok = "CPUExecutionProvider" in providers
    return {"ok": ok, "detail": "cpu_ready" if ok else "runtime_missing", "providers": providers}


def _disk():
    try:
        from . import model_packages
        free = shutil.disk_usage(model_cache.cached_file("")).free
        required = 0
        for role, (_, _, files) in model_packages.catalog().items():
            if model_packages.external(role):
                continue
            for item in files:
                path = model_packages.path_for(role, item.name)
                if not path.is_file() or path.stat().st_size != item.size:
                    required += item.size
    except (ImportError, OSError, RuntimeError, ValueError):
        return {"ok": False, "detail": "unavailable", "free_bytes": None, "required_bytes": None}
    return {"ok": free >= required, "detail": "sufficient" if free >= required else "insufficient",
            "free_bytes": free, "required_bytes": required}


def check(runs):
    checks = [{"id": "workspace", **_workspace(runs)}, {"id": "ffmpeg", **_ffmpeg()},
              {"id": "inference", **_inference()}, {"id": "disk", **_disk()}]
    return {"ok": all(item["ok"] for item in checks), "checks": checks}
