"""CPU estimators used after selecting the RGB frame. Weights are pinned and cached."""

import json
import shutil
import tempfile
import urllib.request
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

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


@lru_cache(maxsize=2)
def session(spec):
    import onnxruntime as ort

    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 4
    return ort.InferenceSession(str(weight(spec)), opt, providers=["CPUExecutionProvider"])


def _pixels(image, size, resample):
    arr = np.asarray(image.resize(size, resample), dtype=np.float32) / 255
    arr -= np.array([.485, .456, .406], dtype=np.float32)
    arr /= np.array([.229, .224, .225], dtype=np.float32)
    return np.ascontiguousarray(arr.transpose(2, 0, 1)[None])


def depth(image):
    w, h = image.size
    scale = min(518 / min(w, h), 1036 / max(w, h))
    size = tuple(max(14, round(n * scale / 14) * 14) for n in (w, h))
    values = session(DEPTH).run(["predicted_depth"], {
        "pixel_values": _pixels(image, size, Image.Resampling.BICUBIC)
    })[0][0]
    if not np.isfinite(values).all() or np.ptp(values) <= 0:
        raise ValueError("深度估计没有产生有效的远近变化。")
    return np.asarray(Image.fromarray(values).resize(image.size, Image.Resampling.BILINEAR))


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
        logits = np.asarray(Image.fromarray(masks[i]).resize(padded, Image.Resampling.BILINEAR))[:h, :w]
        prob = 1 / (1 + np.exp(-np.clip(logits, -60, 60)))
        region = prob >= .5
        areas[i] = region.sum()
        confidence = prob * scores[i]
        update = confidence > best
        best[update] = confidence[update]
        winner[update] = i + 1
    semantic = np.zeros_like(winner)
    instances = np.zeros_like(winner)
    objects = {}
    for i in indices:
        region = (winner == i + 1) & (best >= .5 * scores[i])
        if not areas[i] or region.sum() / areas[i] < .8:
            continue
        cls = int(categories[i]) + 1  # reserve zero for void
        semantic[region] = cls
        if cls <= 80:  # COCO panoptic uses 80 things followed by 53 stuff classes
            idx = len(objects) + 1
            instances[region] = idx
            objects[idx] = (cls, float(scores[i]))
    return semantic, instances, objects


def panoptic(image):
    model = session(PANOPTIC)
    w, h = image.size
    scale = min(800 / min(w, h), 1333 / max(w, h))
    size = tuple(max(1, round(n * scale)) for n in (w, h))
    padded = tuple((n + 31) // 32 * 32 for n in size)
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
    return restore(sem), restore(inst), objects, {int(k) + 1: v for k, v in labels.items()}
