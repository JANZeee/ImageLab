"""Local COCO person detection for displayed screenshot pixels using OpenCV Zoo YOLOX-S."""

import argparse
import os
import shutil
import tempfile
import urllib.request
from functools import lru_cache
from io import BytesIO
from math import ceil, floor
from pathlib import Path

from PIL import Image, ImageOps

from . import model_compat
from .catalog import MAX_PIXELS
from .images import INPUT_FORMATS
from .model_cache import cached_file, checksum, install_command, override_path, verified_identity

DETECTOR_NAME = "opencv-zoo-yolox-s-2022nov-people-v1"
_FILE = "object_detection_yolox_2022nov.onnx"
_URL = ("https://huggingface.co/opencv/object_detection_yolox/resolve/"
        f"78c368f74ce73ee28fc7a1be418a598c71b58b52/{_FILE}")
_SHA256 = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"
_SETUP = install_command("people", "people_detector")
_INPUT = 640
_SCORE_THRESHOLD = 0.35


class PeopleDetectorError(RuntimeError):
    """The local model or its inference runtime is unavailable."""


def builtin_path() -> Path:
    return override_path("PEOPLE_MODEL", "GAME_EDIT_PEOPLE_MODEL") or cached_file(_FILE)


def model_path() -> Path:
    profile = model_compat.selected("people")
    return Path(profile["path"]) if profile else builtin_path()


@model_compat.pinned()
def install_model() -> Path:
    """Use the selected verified profile, downloading only the built-in weights."""
    path = model_path()
    if model_compat.selected("people"):
        return path
    if verified_identity(path, _SHA256):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        with urllib.request.urlopen(_URL, timeout=60) as response, temp.open("wb") as out:
            shutil.copyfileobj(response, out)
        if checksum(temp) != _SHA256:
            raise ValueError("下载的人物检测模型 SHA-256 与发布版本不符。")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def _runtime(path):
    profile = model_compat.selected("people")
    sha = profile["sha256"] if profile and path == Path(profile["path"]) else _SHA256
    identity = verified_identity(path, sha)
    if not identity:
        raise PeopleDetectorError(f"人物检测模型缺失或摘要不符。请运行 {_SETUP}")
    return _load_session(path, (identity, sha))


@lru_cache(maxsize=1)
def _load_session(path, identity):
    try:
        import numpy as np
        import onnxruntime as ort
    except (ImportError, OSError) as exc:
        raise PeopleDetectorError(f"缺少人物检测运行环境。请运行 {_SETUP}") from exc

    from . import inference_runtime
    session = inference_runtime.session(ort, path, "people")
    # YOLOX predicts offsets in a row-major grid at each of three strides.
    anchors = []
    for stride in (8, 16, 32):
        side = _INPUT // stride
        y, x = np.indices((side, side))
        anchors.append(np.stack([x, y, np.full_like(x, stride)], axis=-1).reshape(-1, 3))
    return session, np.concatenate(anchors)


def _views(width, height):
    yield (0, 0, width, height)
    # Overlapping crops retain detail for distant people. Bound inference to
    # at most 5 x 5 crops on very large frames by increasing their side.
    side = max(512, ceil(max(width, height) / 4))
    if max(width, height) <= side:
        return

    def starts(length):
        extent = max(0, length - side)
        steps = ceil(extent / (side * 0.8))
        return [round(i * extent / steps) for i in range(steps + 1)] if steps else [0]

    for y in starts(height):
        for x in starts(width):
            yield (x, y, min(width, x + side), min(height, y + side))


def _predict_view(image, view, session, anchors):
    for _, score, box in _predict_classes(image, view, session, anchors, {0}):
        yield score, box


def _predict_classes(image, view, session, anchors, classes):
    import numpy as np

    left, top, right, bottom = view
    width, height = right - left, bottom - top
    scale = _INPUT / max(width, height)
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    crop = image.crop(view).resize(size, Image.Resampling.BILINEAR)
    tensor = np.full((1, 3, _INPUT, _INPUT), 114, dtype=np.float32)
    tensor[0, :, :size[1], :size[0]] = np.asarray(crop).transpose(2, 0, 1)
    outputs = session.run(None, {session.get_inputs()[0].name: tensor})[0][0]
    # Only the best COCO class per anchor may contribute to a proposal.
    labels = outputs[:, 5:].argmax(axis=1)
    scores = outputs[:, 4] * outputs[np.arange(len(outputs)), 5 + labels]
    indices = np.flatnonzero((scores >= _SCORE_THRESHOLD) & np.isin(labels, list(classes)))
    for i in indices:
        x, y, stride = anchors[i]
        cx, cy = (outputs[i, :2] + [x, y]) * stride
        half_w, half_h = np.exp(outputs[i, 2:4]) * stride / 2
        x0 = max(0, floor((cx - half_w) * width / size[0]))
        y0 = max(0, floor((cy - half_h) * height / size[1]))
        x1 = min(width, ceil((cx + half_w) * width / size[0]))
        y1 = min(height, ceil((cy + half_h) * height / size[1]))
        if x0 >= x1 or y0 >= y1:
            continue
        # Let an overlapping view handle subjects clipped at an internal seam.
        if (
            (left and x0 <= 1)
            or (top and y0 <= 1)
            or (right < image.width and x1 >= width - 1)
            or (bottom < image.height and y1 >= height - 1)
        ):
            continue
        yield int(labels[i]), float(scores[i]), [left + x0, top + y0, left + x1, top + y1]


def _suppress_duplicates(candidates):
    from .experiment import _iou

    results = []
    for score, box in sorted(candidates, key=lambda row: -row[0]):
        if all(_iou(box, prior["bbox_xyxy"]) < 0.5 for prior in results):
            results.append({"category": "people", "bbox_xyxy": box, "score": round(score, 5)})
    return results


def _prefer_context(tile, view, full):
    """A clipped tile may score better than a complete body in the overview."""
    from .experiment import _iou

    score, box = tile["score"], tile["bbox_xyxy"]
    x, y, r, b = full["bbox_xyxy"]
    if full["score"] < .55 or full["score"] + .2 < score:
        return False
    l, t, u, v = view
    crop = [max(l, x), max(t, y), min(u, r), min(v, b)]
    if crop[0] >= crop[2] or crop[1] >= crop[3]:
        return False
    # Compare with the *visible* part in this view. Even a half-body box can
    # be a close match here while escaping ordinary IoU duplicate suppression.
    cut = (crop[2]-crop[0]) * (crop[3]-crop[1]) < .9 * (r-x) * (b-y)
    if cut and _iou(box, crop) >= .65:
        return True
    # Large people benefit from context. Preserve higher-resolution detections
    # for smaller people, for whom the overview often has imprecise edges.
    large = max((r-x)/(u-l), (b-y)/(v-t)) >= .6
    return large and full["score"] + .08 >= score and _iou(box, full["bbox_xyxy"]) >= .7


def _fuse_people(image_size, detections, *, flag_uncertain=False):
    """Fuse per-view NMS results in original coordinates without extra inference."""
    from .experiment import _iou

    w, h = image_size
    overview = (0, 0, w, h)
    full = detections.get(overview, [])
    pool = list(full)
    for view, rows in detections.items():
        if view == overview:
            continue
        for tile in rows:
            if any(_prefer_context(tile, view, p) for p in full):
                continue
            x, y, r, b = box = tile["bbox_xyxy"]
            # Weak compact specks and partial objects on screen edges can
            # recur across overlapping tiles. Require independent evidence.
            compact = max(r-x, b-y) <= .06 * min(w, h) and b-y < 1.35*(r-x)
            at_edge = min(x, y, w-r, h-b) <= 1
            if (flag_uncertain and (compact or at_edge) and tile["score"] < .55
                    and not any(_iou(box, p["bbox_xyxy"]) >= .4 for p in full)):
                tile = {**tile, "review_reason": "weak_tile_only"}
            pool.append(tile)
    results = []
    for row in sorted(pool, key=lambda p: -p["score"]):
        if all(_iou(row["bbox_xyxy"], p["bbox_xyxy"]) < .5 for p in results):
            results.append(row)
    return results


def _multiview_people(image, session, anchors, *, flag_uncertain=False):
    detections = {view: _suppress_duplicates(_predict_view(image, view, session, anchors))
                  for view in _views(*image.size)}
    return _fuse_people(image.size, detections, flag_uncertain=flag_uncertain)


@model_compat.pinned()
def target_evidence(image, proposals):
    """Compare existing world-object proposals to local full and tiled detections.

    No download, fallback cloud requests, role changes, or new proposals. Run
    only views covering an existing box. Match one-to-one *within* each view,
    including suppression of duplicate anchors before assigning any votes.
    """
    from .experiment import score_boxes

    session, anchors = _runtime(model_path())
    image = image.convert("RGB")
    vehicle_ids = {2, 3, 5, 7}  # COCO car, motorcycle, bus, truck
    boxes = [o["bbox_xyxy"] for o in proposals]
    vehicle = [o["category"] == "vehicle" for o in proposals]
    votes = [[] for _ in proposals]
    for view in dict.fromkeys(_views(*image.size)):
        l, t, r, b = view
        covered = [i for i, (x, y, right, bottom) in enumerate(boxes)
                   if l <= x and t <= y and r >= right and b >= bottom]
        if not covered:
            continue
        classes = set()
        if any(vehicle[i] for i in covered):
            classes.update(vehicle_ids)
        if any(not vehicle[i] for i in covered):
            classes.add(0)
        detections = list(_predict_classes(image, view, session, anchors, classes))
        for is_vehicle in (False, True):
            group = [i for i in covered if vehicle[i] == is_vehicle]
            if not group:
                continue
            local = _suppress_duplicates((score, box) for cls, score, box in detections
                                         if (cls in vehicle_ids) == is_vehicle)
            matches = score_boxes([d["bbox_xyxy"] for d in local], [boxes[i] for i in group])
            for pair in matches["matches"]:
                idx = group[pair["reference_index"]]
                score = local[pair["prediction_index"]]["score"]
                votes[idx].append((score, pair["iou"]))
    evidence = []
    for matches in votes:
        n = len(matches)
        if not n:
            evidence.append({"status":"unconfirmed", "score":None, "views":0})
            continue
        agreement = sum(iou for _, iou in matches) / n
        strength = sum(score for score, _ in matches) / n
        evidence.append({"status":"supported" if n > 1 else "single_view", "views":n,
                         "mean_iou":round(agreement, 5),
                         "score":round(.5*strength + .4*agreement + .1*(n > 1), 5)})
    return evidence


@model_compat.pinned()
def detect_people(image_bytes: bytes) -> list[dict]:
    """Return scored people boxes in half-open, EXIF-oriented pixel coordinates."""
    try:
        with Image.open(BytesIO(image_bytes), formats=list(INPUT_FORMATS)) as source:
            if source.width * source.height > MAX_PIXELS or getattr(source, "is_animated", False):
                raise ValueError("人物检测需要 1600 万像素以内的单帧截图。")
            displayed = ImageOps.exif_transpose(source)
            if "A" in displayed.getbands() or "transparency" in displayed.info:
                rgba = displayed.convert("RGBA")
                image = Image.new("RGB", rgba.size, (114, 114, 114))
                image.paste(rgba, mask=rgba.getchannel("A"))
            else:
                image = displayed.convert("RGB")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("无法读取截图。请使用有效的 PNG、JPEG 或 WebP。") from exc
    try:
        session, anchors = _runtime(model_path())
        return _multiview_people(image, session, anchors)
    except PeopleDetectorError:
        raise
    except Exception as exc:
        # ONNX Runtime exposes separate native exceptions per failure mode.
        raise PeopleDetectorError(f"本机人物检测失败：{exc}") from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true", required=True, help="Download and verify YOLOX-S weights.")
    parser.parse_args()
    print(install_model())
