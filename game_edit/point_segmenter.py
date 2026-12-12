"""Local CPU point-prompt segmentation with the Acly ONNX export of MobileSAM."""

import argparse
import importlib.util
import math
import os
import shutil
import tempfile
import threading
import urllib.request
from functools import lru_cache
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageChops

from .model_cache import (
    cached_file, checksum, cpu_runtime_available, install_command, override_path, verified_identity,
)

ENGINE_ID = "mobilesam-onnx"
MODEL_REPOSITORY = "Acly/MobileSAM"
MODEL_REVISION = "0d3b403339b4674a82493d5e97964dd78089ddc8"
MODEL_SHA256 = {
    "mobile_sam_image_encoder.onnx": "580f5fb648ea1062c0aabc26217aed56921985f03f0cbbd852bba81d760cc749",
    "sam_mask_decoder_multi.onnx": "8976b90a87ba50a6a72217a5ff994f7d25ce16f2229fcc1ed259e1294c622ffe",
}
_SIDE = 1024
_LOCK = threading.Lock()
_SETUP = install_command("inpaint", "point_segmenter")


class PointSegmenterError(RuntimeError):
    """The local point-prompt model could not produce a subject mask."""


def model_paths():
    override = override_path("MOBILESAM_DIR", "FRAMELAB_MOBILESAM_DIR")
    if override:
        return tuple(override / name for name in MODEL_SHA256)
    return tuple(cached_file(name) for name in MODEL_SHA256)


def prepare_model() -> tuple[Path, Path]:
    """Explicitly download and atomically install each digest-verified graph."""
    paths = model_paths()
    for path in paths:
        if verified_identity(path, MODEL_SHA256[path.name]):
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/{MODEL_REPOSITORY}/resolve/{MODEL_REVISION}/{path.name}"
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
        try:
            with (
                urllib.request.urlopen(url, timeout=90) as response,
                tmp.open("wb") as out,
            ):
                shutil.copyfileobj(response, out, length=1024 * 1024)
            if checksum(tmp) != MODEL_SHA256[path.name]:
                raise PointSegmenterError(
                    f"MobileSAM failed SHA-256 verification: {path.name}"
                )
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    return paths


def is_available() -> bool:
    """Check for the inpaint extra and both verified weights without downloading."""
    try:
        return bool(
            importlib.util.find_spec("numpy")
            and importlib.util.find_spec("onnxruntime")
            and all(verified_identity(path, MODEL_SHA256[path.name]) for path in model_paths())
            and cpu_runtime_available()
        )
    except (ImportError, OSError, RuntimeError, ValueError):
        return False


def _runtime(paths):
    identities = tuple(verified_identity(path, MODEL_SHA256[path.name]) for path in paths)
    if not all(identities):
        raise PointSegmenterError(
            f"MobileSAM weights are missing or failed verification. Run: {_SETUP}"
        )
    return _load_sessions(paths, identities)


@lru_cache(maxsize=1)
def _load_sessions(paths, identities):
    try:
        import onnxruntime as ort
    except (ImportError, OSError) as exc:
        raise PointSegmenterError(
            f"MobileSAM requires the inpaint extra. Run: {_SETUP}"
        ) from exc
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(4, os.cpu_count() or 1)
    return tuple(
        ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        for path in paths
    )


@lru_cache(maxsize=4)
def _embedding(encoder, size, rgb):
    # Key on resized pixels so repeated clicks share features across equivalent
    # PIL objects, while an edit to the same PIL object invalidates its entry.
    import numpy as np

    width, height = size
    pixels = (
        np.frombuffer(rgb, dtype=np.uint8).reshape(height, width, 3).astype(np.float32)
    )
    return encoder.run(["image_embeddings"], {"input_image": pixels})[0]


def _predict(image, points, labels):
    encoder, decoder = _runtime(model_paths())
    import numpy as np

    width, height = image.size
    scale = _SIDE / max(image.size)
    size = tuple(max(1, int(length * scale + 0.5)) for length in image.size)
    resized = image.convert("RGB").resize(size, Image.Resampling.BILINEAR)
    embedding = _embedding(encoder, size, resized.tobytes())
    coords = [(x * size[0] / width, y * size[1] / height) for x, y in points]
    # The SAM decoder expects one non-point token for a point-only prompt.
    if 2 not in labels:
        coords.append((0, 0))
        labels = [*labels, -1]
    # Bound the decoder's four floating-point mask planes for large uploads.
    output_size = image.size if max(image.size) <= _SIDE else size
    inputs = {
        "image_embeddings": embedding,
        "point_coords": np.asarray([coords], dtype=np.float32),
        "point_labels": np.asarray([labels], dtype=np.float32),
        "mask_input": np.zeros((1, 1, 256, 256), dtype=np.float32),
        "has_mask_input": np.zeros(1, dtype=np.float32),
        "orig_im_size": np.asarray(output_size[::-1], dtype=np.float32),
    }
    logits, scores = decoder.run(["masks", "iou_predictions"], inputs)
    candidates = []
    for plane, score in zip(logits[0], scores[0], strict=True):
        if not np.isfinite(score):
            continue
        if output_size != image.size:
            plane = np.asarray(
                Image.fromarray(plane).resize(image.size, Image.Resampling.BILINEAR)
            )
        mask = Image.fromarray((plane > 0).astype(np.uint8) * 255)
        if mask.getpixel(points[0]):
            candidates.append((float(score), mask))
    return sorted(candidates, key=lambda item: item[0], reverse=True)


def _check_point(image, point):
    if (
        not isinstance(point, (tuple, list))
        or len(point) != 2
        or any(type(value) is not int for value in point)
        or not (0 <= point[0] < image.width and 0 <= point[1] < image.height)
    ):
        raise ValueError(
            "The segmentation point must be an integer pixel inside the image."
        )


def segment_candidates(
    image: Image.Image, point: tuple[int, int]
) -> list[tuple[float, Image.Image]]:
    """Return model-ranked binary masks containing the point in input coordinates."""
    _check_point(image, point)
    try:
        with _LOCK:
            return _predict(image, [point], [1])
    except PointSegmenterError:
        raise
    except Exception as exc:
        raise PointSegmenterError(f"MobileSAM CPU inference failed: {exc}") from exc


@contextmanager
def box_prompt_session(image):
    """Reuse one frame's encoder features for a series of verified box/point prompts."""
    def candidates(point, box):
        _check_point(image, point)
        l,t,r,b = box
        if not (0 <= l <= point[0] < r <= image.width and 0 <= t <= point[1] < b <= image.height):
            raise ValueError("Segmentation box must enclose its foreground point.")
        return _predict(image,[point,(l,t),(r-1,b-1)],[1,2,3])
    with _LOCK:
        yield candidates


def _whole_subject(candidates):
    # SAM can return a sleeve or a face just ahead of a mask for the entire
    # actor. For removal, break close score ties in favour of a containing mask.
    score, first = candidates[0]
    selected = first
    first_area = selected_area = first.histogram()[255]
    for other_score, mask in candidates[1:]:
        if score - other_score > 0.05:
            break
        area = mask.histogram()[255]
        if area <= selected_area or area > 32 * first_area:
            continue
        # A candidate spanning the whole frame can also contain a small subject.
        if mask.getbbox() == (0, 0, *mask.size) and first.getbbox() != mask.getbbox():
            continue
        if ImageChops.darker(first, mask).histogram()[255] >= 0.9 * first_area:
            selected, selected_area = mask, area
    return selected


def _refine(image, point, initial):
    # Inspect a small subject at higher resolution. The automatically supplied
    # box comes exclusively from the first model mask, including on new frames.
    left, top, right, bottom = initial.getbbox()
    side = max(128, math.ceil(1.6 * max(right - left, bottom - top)))
    if side >= 0.75 * max(image.size):
        return initial
    width, height = min(side, image.width), min(side, image.height)
    x = min(max((left + right - width) // 2, 0), image.width - width)
    y = min(max((top + bottom - height) // 2, 0), image.height - height)
    view = (x, y, x + width, y + height)
    points = [
        (point[0] - x, point[1] - y),
        (left - x, top - y),
        (right - x - 1, bottom - y - 1),
    ]
    prior = initial.crop(view)
    for _, mask in _predict(image.crop(view), points, [1, 2, 3]):
        overlap = ImageChops.darker(prior, mask).histogram()[255]
        union = ImageChops.lighter(prior, mask).histogram()[255]
        if overlap >= 0.65 * union:
            result = Image.new("L", image.size)
            result.paste(mask, (x, y))
            return result
    return initial


def segment_subject(image: Image.Image, point: tuple[int, int]) -> Image.Image:
    """Segment the clicked subject into a full-size, 0/255 grayscale mask."""
    _check_point(image, point)
    try:
        with _LOCK:
            candidates = _predict(image, [point], [1])
            if not candidates:
                raise PointSegmenterError(
                    "MobileSAM found no foreground covering this point."
                )
            return _refine(image, point, _whole_subject(candidates))
    except PointSegmenterError:
        raise
    except Exception as exc:
        raise PointSegmenterError(f"MobileSAM CPU inference failed: {exc}") from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--install",
        required=True,
        action="store_true",
        help="Download verified MobileSAM weights.",
    )
    parser.parse_args()
    for installed in prepare_model():
        print(installed)
