"""Local estimators used after selecting the RGB frame. Weights are pinned and cached."""

import json
import shutil
import tempfile
import urllib.request
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from . import model_compat
from .model_cache import cached_file, checksum, verified_identity


DEPTH = ("depth-anything-v2-small", "4472b7362082ad9968fee890ca0f1e5aca36b93d",
         "onnx/model.onnx", "depth-anything-v2-small-fp32.onnx",
         "afb6a5c28f3b6bf1618c6e43f02073ef9dfdc70e937502d51603e57b0a1df10c")
PANOPTIC = ("maskformer-swin-tiny-coco", "ef541273e0389b1a5c36d129bc513c97fabfb2ed",
            "onnx/model.onnx", "maskformer-coco-fp32.onnx",
            "2801e7523d35f588da0ff45b7fdd4f447f8eb4bbe164f020193318986b48295d")
CLASSES = (*PANOPTIC[:2], "config.json", "maskformer-coco-config.json",
           "5b1722532da1b581405fed458c35b7273cd51feed11180f3adee42ac728cc25d")


def weight(spec):
    repo, revision, remote, name, sha = spec
    path = cached_file(name)
    if verified_identity(path, sha):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        url = f"https://huggingface.co/onnx-community/{repo}/resolve/{revision}/{remote}?download=true"
        with urllib.request.urlopen(url, timeout=150) as source, temporary.open("wb") as dest:
            shutil.copyfileobj(source, dest, length=1024 * 1024)
        if checksum(temporary) != sha:
            raise ValueError(f"模型文件校验失败 ({name})")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def _role(spec):
    return "depth" if spec == DEPTH else "segmentation"


def recipe(spec):
    """A portable cache key without exposing local model paths to exports."""
    profile = model_compat.selected(_role(spec))
    if profile:
        return (profile["name"], profile["version"], profile["id"], profile["sha256"])
    return spec


def session(spec, size=None):
    import onnxruntime as ort
    from . import inference_runtime
    task = _role(spec)
    profile = model_compat.selected(task)
    custom = (Path(profile["path"]), profile["sha256"]) if profile else None
    return _session(spec, task, size if inference_runtime.fixed_shape(ort, task) else None, custom)


@lru_cache(maxsize=2)
def _session(spec, task, size, custom):
    import onnxruntime as ort
    from . import inference_runtime
    if custom and not verified_identity(*custom):
        raise ValueError("本地模型文件与注册记录不符。")
    return inference_runtime.session(ort, custom[0] if custom else weight(spec), task, size)


def _pixels(image, size, resample):
    arr = np.asarray(image.resize(size, resample), dtype=np.float32) / 255
    arr -= np.array([.485, .456, .406], dtype=np.float32)
    arr /= np.array([.229, .224, .225], dtype=np.float32)
    return np.ascontiguousarray(arr.transpose(2, 0, 1)[None])


def depth(image):
    w, h = image.size
    scale = min(518 / min(w, h), 1036 / max(w, h))
    size = tuple(max(14, round(n * scale / 14) * 14) for n in (w, h))
    values = session(DEPTH, size).run(["predicted_depth"], {
        "pixel_values": _pixels(image, size, Image.Resampling.BICUBIC)
    })[0][0]
    if not np.isfinite(values).all() or np.ptp(values) <= 0:
        raise ValueError("深度估计没有产生有效的远近变化。")
    return np.asarray(Image.fromarray(values).resize(image.size, Image.Resampling.BILINEAR))


SEGMENT_RECIPE = "maskformer-contained-parts-v3"


def _mask_logits(mask, size, padded):
    w, h = size
    return np.asarray(Image.fromarray(mask).resize(padded, Image.Resampling.BILINEAR))[:h, :w]


def _recover_parts(rejected, winner, best, categories, scores, masks, size, padded):
    """Rescue an object and its part only when they eliminated each other.

    Never replace an accepted mask, join peer-sized objects, or fill a pixel
    for which neither query won. A third competing object vetoes the rescue.
    """
    for group in rejected.values():
        if len(group) < 2:
            continue
        # Each proposal must have lost almost all its missing area to ONE
        # same-class rival. Limit memory to the current masks, even in crowds.
        rivals = {}
        for i in group:
            support = _mask_logits(masks[i], size, padded) >= 0
            lost = winner[support & (winner != i + 1)]
            if not lost.size:
                continue
            counts = np.bincount(lost)
            j = int(counts.argmax()) - 1
            if counts[j + 1] >= .95 * lost.size and j in group:
                rivals[i] = j
        for i, j in rivals.items():
            if rivals.get(j) != i or group[j] > group[i] * 2 / 3:
                continue
            whole = _mask_logits(masks[i], size, padded) >= 0
            part = _mask_logits(masks[j], size, padded) >= 0
            if np.count_nonzero(whole & part) < .8 * group[j]:
                continue
            pixels = (whole & (winner == i + 1) & (best >= .5 * scores[i])) | (
                part & (winner == j + 1) & (best >= .5 * scores[j]))
            if np.count_nonzero(pixels) >= .95 * np.count_nonzero(whole | part):
                yield pixels, int(categories[i]) + 1, float(min(scores[i], scores[j]))


def _segments(class_logits, masks, size, padded):
    # MaskFormer assigns each pixel to the highest class-score-weighted mask.
    logits = class_logits - class_logits.max(axis=-1, keepdims=True)
    probabilities = np.exp(logits)
    probabilities /= probabilities.sum(axis=-1, keepdims=True)
    categories = probabilities.argmax(axis=-1)
    scores = probabilities.max(axis=-1)
    indices = np.flatnonzero((categories < probabilities.shape[1] - 1) & (scores >= .65))
    w, h = size
    best = np.zeros((h, w), np.float32)
    winner = np.zeros((h, w), np.uint16)
    areas = {}
    for i in indices:
        logits = _mask_logits(masks[i], size, padded)
        prob = 1 / (1 + np.exp(-np.clip(logits, -60, 60)))
        region = prob >= .5
        areas[i] = np.count_nonzero(region)
        confidence = prob
        confidence *= scores[i]
        update = confidence > best
        np.copyto(best, confidence, where=update)
        winner[update] = i + 1
    semantic = np.zeros_like(winner)
    instances = np.zeros_like(winner)
    objects = {}
    rejected = {}
    for i in indices:
        region = (winner == i + 1) & (best >= .5 * scores[i])
        cls = int(categories[i]) + 1  # reserve zero for void
        retained = np.count_nonzero(region) / areas[i] if areas[i] else 0
        if retained < .8:
            if cls <= 80 and scores[i] >= .90 and retained >= .5:
                rejected.setdefault(cls, {})[i] = areas[i]
            continue
        semantic[region] = cls
        if cls <= 80:  # COCO panoptic uses 80 things followed by 53 stuff classes
            idx = len(objects) + 1
            instances[region] = idx
            objects[idx] = (cls, float(scores[i]))
    for region, cls, score in _recover_parts(rejected, winner, best, categories, scores, masks, size, padded):
        idx = len(objects) + 1
        semantic[region] = cls
        instances[region] = idx
        objects[idx] = (cls, score)
    return semantic, instances, objects


def panoptic(image):
    w, h = image.size
    scale = min(800 / min(w, h), 1333 / max(w, h))
    size = tuple(max(1, round(n * scale)) for n in (w, h))
    padded = tuple((n + 31) // 32 * 32 for n in size)
    model = session(PANOPTIC, padded)
    pixels = _pixels(image, size, Image.Resampling.BILINEAR)
    pad = ((0, 0), (0, 0), (0, padded[1] - size[1]), (0, padded[0] - size[0]))
    feeds = {"pixel_values": np.pad(pixels, pad)}
    for inp in model.get_inputs():
        if inp.name == "pixel_mask":
            mask = np.zeros((1, padded[1], padded[0]), dtype=np.int64)
            mask[:, :size[1], :size[0]] = 1
            feeds[inp.name] = mask
    classes, masks = model.run(["class_queries_logits", "masks_queries_logits"], feeds)
    sem, inst, objects = _segments(classes[0], masks[0], size, padded)
    def restore(values):
        return np.array(Image.fromarray(values).resize(image.size, Image.Resampling.NEAREST))
    labels = json.loads(weight(CLASSES).read_bytes())["id2label"]
    # A subpixel object can disappear during nearest-neighbour restoration.
    # Keep original IDs so a removed query cannot shift any surviving links.
    inst = restore(inst)
    present = np.bincount(inst.ravel(), minlength=len(objects) + 1)
    objects = {k: v for k, v in objects.items() if present[k]}
    return restore(sem), inst, objects, {int(k) + 1: v for k, v in labels.items()}
