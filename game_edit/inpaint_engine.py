"""Local CPU inference with the Apache-2.0 Big-LaMa export from Carve."""

import argparse
import os
import shutil
import tempfile
import threading
import urllib.request
from functools import lru_cache
from pathlib import Path

from PIL import Image

from .model_cache import cached_file, checksum, install_command, override_path, verified_identity
from .pixel_regions import context_box as _context_box

ENGINE_ID = "lama-onnx"
MODEL_REPOSITORY = "Carve/LaMa-ONNX"
MODEL_REVISION = "c3c0c9e468934d62e79c329e35d82dd09ff8c444"
MODEL_SHA256 = "1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6"
_FILENAME = "lama_fp32.onnx"
_URL = f"https://huggingface.co/{MODEL_REPOSITORY}/resolve/{MODEL_REVISION}/{_FILENAME}"
_SETUP = install_command("inpaint", "inpaint_engine")
_SIDE = 512
_LOCK = threading.Lock()


class InpaintError(RuntimeError):
    """The requested neural model cannot be loaded or executed."""


def model_path() -> Path:
    return override_path("LAMA_MODEL", "FRAMELAB_LAMA_MODEL") or cached_file(_FILENAME)


def model_cached() -> bool:
    try:
        return verified_identity(model_path(), MODEL_SHA256) is not None
    except (OSError, RuntimeError, ValueError):
        return False


def prepare_model() -> Path:
    """Explicitly download and atomically install the SHA-256-verified model."""
    path = model_path()
    if verified_identity(path, MODEL_SHA256):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
    try:
        with urllib.request.urlopen(_URL, timeout=90) as response, tmp.open("wb") as out:
            shutil.copyfileobj(response, out, length=1024 * 1024)
        if checksum(tmp) != MODEL_SHA256:
            raise InpaintError(f"Downloaded Big-LaMa model failed SHA-256 verification: {_URL}")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def _runtime(path):
    identity = verified_identity(path, MODEL_SHA256)
    if not identity:
        raise InpaintError(f"Big-LaMa weights are missing or failed SHA-256 verification. Run: {_SETUP}")
    return _load_session(path, identity)


@lru_cache(maxsize=1)
def _load_session(path, identity):
    try:
        import onnxruntime as ort
        import numpy as np
    except (ImportError, OSError) as exc:
        raise InpaintError(f"Big-LaMa requires the inpaint extra. Run: {_SETUP}") from exc
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(4, os.cpu_count() or 1)
    session = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
    return np, session


def benchmark_remove_object(catalog, payload):
    """Reproduce the historical Big-LaMa removal experiments with their pinned weights."""
    from .removal import _apply_removal

    def predict(image, mask, _box):
        result = inpaint(image, mask)
        if not isinstance(result, Image.Image) or result.size != image.size:
            raise InpaintError("本地修复模型返回了错误的画面尺寸。")
        return result, {"model": ENGINE_ID, "model_sha256": MODEL_SHA256, "request_canvas_size": [_SIDE, _SIDE]}

    return _apply_removal(catalog, payload, predict, "local")


def inpaint(image: Image.Image, mask: Image.Image) -> Image.Image:
    """Fill nonzero grayscale mask pixels, preserving all other RGB pixels exactly."""
    if image.size != mask.size:
        raise ValueError("Big-LaMa requires an image and mask with identical dimensions.")
    result = image.convert("RGB")
    binary = mask.convert("L").point(lambda p: 255 if p else 0)
    bounds = binary.getbbox()
    if bounds is None:
        return result

    box = _context_box(image.size, bounds)
    source, selected = result.crop(box), binary.crop(box)
    scale = _SIDE / max(source.size)
    width, height = (max(1, round(n * scale)) for n in source.size)
    size = (width, height)
    # Preserve aspect ratio and mirror both the image and its mask into the padding.
    resized = source.resize(size, Image.Resampling.BILINEAR)
    coverage = selected.convert("F").resize(size, Image.Resampling.BILINEAR)
    try:
        # Each CPU inference uses a large working set. Share a single warmed session.
        with _LOCK:
            np, session = _runtime(model_path())
            pad = ((0, _SIDE - height), (0, _SIDE - width))
            rgb = np.pad(np.asarray(resized, dtype=np.float32), (*pad, (0, 0)), mode="symmetric")
            region = np.pad(np.asarray(coverage) > 0, pad, mode="symmetric")
            inputs = {"image": (rgb.transpose(2, 0, 1)[None] / 255.0),
                      "mask": region[None, None].astype(np.float32)}
            output = session.run(None, inputs)[0][0, :, :height, :width]
            pixels = np.clip(output.transpose(1, 2, 0), 0, 255).astype(np.uint8)
    except InpaintError:
        raise
    except Exception as exc:
        raise InpaintError(f"Big-LaMa CPU inference failed: {exc}") from exc
    patch = Image.fromarray(pixels).resize(source.size, Image.Resampling.BICUBIC)
    result.paste(patch, box[:2], selected)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", required=True, action="store_true", help="Download verified model weights.")
    parser.parse_args()
    print(prepare_model())
