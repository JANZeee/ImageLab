"""Local inference for a PP-OCR DB detector and CTC recognizer.

The dictionary and ONNX files live outside the application. No download, cloud
inference, or semantic field assignment takes place here.
"""

import re
import threading
from collections import defaultdict
from functools import lru_cache
from math import ceil
from pathlib import Path

import numpy as np
from PIL import Image

from . import harness_policy
from .experiment import _iou
from .model_packages import OCR_FILES as _FILES

_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def _sessions(paths):
    import onnxruntime as ort

    det, rec, dictionary = (p for p, _ in paths)
    alphabet = ("", *dictionary.read_text(encoding="utf-8-sig").splitlines(), " ")
    from . import inference_runtime
    models = [inference_runtime.session(ort, p, task)
              for p, task in ((det, "ocr_detect"), (rec, "ocr_read"))]
    if len(alphabet) != models[1].get_outputs()[0].shape[-1]:
        raise ValueError("OCR 字典和识别模型不匹配。")
    return *models, alphabet


def _views(width, height, tiled):
    yield (0, 0, width, height)
    if tiled and min(width, height) >= 128:
        # Keep inner borders away from the seams. Never discard actual frame edges.
        dx, dy = min(width // 6, 64), min(height // 6, 48)
        for t, b in ((0, height // 2 + dy), (height // 2 - dy, height)):
            for l, r in ((0, width // 2 + dx), (width // 2 - dx, width)):
                yield l, t, r, b


def _zoom_views(rows, width, height):
    """Read suspect merged counters again at a higher scale, with surrounding context."""
    seen = []
    for row in rows:
        if not re.fullmatch(r"[.:;]?\d{1,2}\s*\d{1,2}", row["text"]):
            continue
        x, y, r, b = row["bbox_xyxy"]
        count = sum(char.isdigit() for char in row["text"])
        if (r-x) / (b-y) < .86 * count:
            continue
        cx, cy = (x+r)//2, (y+b)//2
        if any(abs(cx-a) < 140 and abs(cy-d) < 46 for a, d in seen):
            continue
        seen.append((cx, cy))
        left = min(max(cx-220, 0), max(0, width-440))
        top = min(max(cy-72, 0), max(0, height-144))
        yield left, top, min(width,left+440), min(height,top+144)
        if len(seen) == 3:
            return


def _detect(bgr, view, detector, cv):
    l, t, r, b = view
    h, w = bgr.shape[:2]
    span = max(r-l, b-t)
    scale = min(1280/span, max(1., min(1.8, 960/span)))
    dw, dh = [max(32, round(size*scale/32)*32) for size in (r-l, b-t)]
    frame = cv.resize(bgr[t:b, l:r], (dw, dh)).astype(np.float32)
    frame /= 255.
    frame -= (.485, .456, .406)
    frame /= (.229, .224, .225)
    tensor = np.ascontiguousarray(frame.transpose(2, 0, 1)[None])
    heat = detector.run(None, {detector.get_inputs()[0].name: tensor})[0][0, 0]
    dh, dw = heat.shape
    contours, _ = cv.findContours((heat > .1).astype(np.uint8), cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv.contourArea, reverse=True)[:500]:
        area = cv.contourArea(contour)
        if area < 5:
            break
        center, (a, c), angle = cv.minAreaRect(contour)
        if min(a, c) < 3 or area > .15 * dh * dw:
            continue
        x, y, cw, ch = cv.boundingRect(contour)
        mask = np.zeros((ch, cw), np.uint8)
        cv.drawContours(mask, [contour], -1, 1, cv.FILLED, offset=(-x, -y))
        if cv.mean(heat[y:y+ch, x:x+cw], mask=mask)[0] < .3:
            continue
        grow = 2.6 * area / cv.arcLength(contour, True)
        corners = cv.boxPoints((center, (a+grow, c+grow), angle))
        corners *= ((r-l)/dw, (b-t)/dh)
        x0, y0 = np.floor(corners.min(axis=0)).astype(int).tolist()
        x1, y1 = np.ceil(corners.max(axis=0)).astype(int).tolist()
        if ((l and x0 <= 2) or (t and y0 <= 2) or (r < w and x1 >= r-l-2) or (b < h and y1 >= b-t-2)):
            continue
        box = (max(0,l+x0), max(0,t+y0), min(w,l+x1), min(h,t+y1))
        if box[2] > box[0] and box[3] > box[1]:
            yield box


def _decode(prob, alphabet, content, padded):
    prob = prob[:max(1, len(prob) * content // padded)]
    ids = prob.argmax(axis=1)
    emit = (ids != 0) & np.r_[True, ids[1:] != ids[:-1]]
    if not emit.any():
        return "", 0.
    text = "".join(alphabet[i] for i in ids[emit]).strip()
    return text, float(prob[emit, ids[emit]].mean())


def _recognize(bgr, boxes, rec, alphabet, cv):
    h, w = bgr.shape[:2]
    groups = defaultdict(list)
    for box in boxes:
        l, t, r, b = box
        px, py = ceil((r-l)*.01), ceil((b-t)*.01)
        crop = bgr[max(t-py,0):min(b+py,h), max(l-px,0):min(r+px,w)]
        width = min(960, ceil(48 * crop.shape[1] / crop.shape[0]))
        padded = max(128, ceil(width/32)*32)
        groups[padded].append((box, crop, width))
    # Some otherwise compatible ONNX exports fix the batch dimension to one.
    batch_size = 1 if getattr(rec.get_inputs()[0], "shape", [None])[0] == 1 else 16
    for padded, items in groups.items():
        for start in range(0, len(items), batch_size):
            batch = items[start:start+batch_size]
            inputs = np.zeros((len(batch), 3, 48, padded), dtype=np.float32)
            for i, (_, crop, width) in enumerate(batch):
                pixels = cv.resize(crop, (width, 48)).transpose(2,0,1)
                inputs[i, :, :, :width] = pixels.astype(np.float32)/127.5 - 1
            output = rec.run(None, {rec.get_inputs()[0].name: inputs})[0]
            for (box, _, width), probs in zip(batch, output, strict=True):
                text, confidence = _decode(probs, alphabet, width, padded)
                if .8 <= confidence <= 1 and any(ch.isalnum() for ch in text):
                    yield {"text":text, "score":confidence, "bbox_xyxy":list(box)}


def _within(a, b):
    intersection = max(0,min(a[2],b[2])-max(a[0],b[0])) * max(0,min(a[3],b[3])-max(a[1],b[1]))
    return intersection / ((a[2]-a[0])*(a[3]-a[1]))


def _protect(rows):
    """Prefer two corroborated, separated counters to one merged number."""
    digits = [r for r in rows if r["text"].isdigit() and len(r["text"]) <= 2 and r["score"] >= .8]

    def confirmed(item):
        return len(item["_views"]) > 1 or any(
            item["text"] == d["text"] and item["_views"] != d["_views"]
            and min(_within(item["bbox_xyxy"], d["bbox_xyxy"]),
                    _within(d["bbox_xyxy"], item["bbox_xyxy"])) >= .8 for d in digits)

    for row in rows:
        if re.fullmatch(r"[:.;]?[0-9]{1,4}", row["text"].replace(" ", "")):
            outer = row["bbox_xyxy"]
            height = outer[3]-outer[1]
            parts = []
            for digit in digits:
                box = digit["bbox_xyxy"]
                if (box[2]-box[0] < .7*(outer[2]-outer[0]) and _within(box, outer) > .84
                        and .65*height <= box[3]-box[1] <= 1.4*height):
                    parts.append(digit)
            if any(right["bbox_xyxy"][0]-left["bbox_xyxy"][2] >= .45*height and
                   (left["_views"] & right["_views"] or (confirmed(left) and confirmed(right)))
                   for left in parts for right in parts):
                continue
        yield row


def _rescore(rows):
    """Rank competing reads of the same pixels, retaining the raw recognizer confidence.

    Identical boxes from multiple detectors share one crop and one recognition.
    A second vote requires a distinct crop AND a different source view. Only
    direct spatial matches vote, so adjacent equal digits never chain together.
    """
    active = []
    neighbors = [[] for _ in rows]
    crop_views = defaultdict(set)
    for row in rows:
        crop_views[tuple(row["bbox_xyxy"])].update(row["_views"])
    for i in sorted(range(len(rows)), key=lambda n: rows[n]["bbox_xyxy"][0]):
        box = rows[i]["bbox_xyxy"]
        active = [j for j in active if rows[j]["bbox_xyxy"][2] > box[0]]
        for j in active:
            other = rows[j]["bbox_xyxy"]
            if other[3] <= box[1] or other[1] >= box[3]:
                continue
            overlap = _iou(box, other)
            if overlap >= .55 and max(_within(box, other), _within(other, box)) >= .65:
                neighbors[i].append((overlap, j))
                neighbors[j].append((overlap, i))
        active.append(i)

    for row, peers in zip(rows, neighbors):
        seen = set(crop_views[tuple(row["bbox_xyxy"])])
        crops = {tuple(row["bbox_xyxy"])}
        votes, alternatives = 1, set()
        value = row["text"].casefold()
        for _, j in sorted(peers, key=lambda p: (-p[0], -rows[p[1]]["score"])):
            candidate = rows[j]
            crop = tuple(candidate["bbox_xyxy"])
            if crop in crops or crop_views[crop] & seen:
                continue
            crops.add(crop)
            seen.update(crop_views[crop])
            if candidate["text"].casefold() == value:
                votes += 1
            else:
                alternatives.add(candidate["text"])
        # Neutral for a singleton. An independent, agreeing crop raises the rank
        # and a competing reading lowers it. This is not a calibrated probability.
        support = .5 if len(crops) == 1 else (votes-1)/(len(crops)-1)
        status = "conflict" if alternatives else ("supported" if votes > 1 else "single_view")
        yield {**row, "cross_view": {
            "status":status, "views":votes, "reads":len(crops),
            "alternatives":sorted(alternatives),
            "score":round(.78*row["score"] + .22*support, 6),
        }}


def _merge(rows):
    # Cross-scale candidates at the same location compete. Equal literals at
    # different locations are independent labels, including repeated digits.
    kept = []
    ranked = list(_protect(rows))
    if harness_policy.enabled():
        ranked = _rescore(ranked)
    for row in sorted(ranked, key=lambda r:(-r.get("cross_view", r)["score"], -r["score"], -len(r["text"]))):
        box = row["bbox_xyxy"]
        if any(max(_within(box, b), _within(b, box)) >= .65 for b in kept):
            continue
        kept.append(box)
        yield {k:row[k] for k in ("text","score","bbox_xyxy","cross_view") if k in row}


def _counter_digit(frame, box, cv):
    """Find the blank gap between a bright person icon and the count."""
    l, t, r, b = box
    w = r-l
    gray = cv.cvtColor(frame[t:b, l:r], cv.COLOR_BGR2GRAY)
    _, ink = cv.threshold(gray, 0, 1, cv.THRESH_OTSU)
    columns = ink.any(axis=0)
    split = round(w * .47)
    if columns[split] or not columns[:split].any() or not columns[split:].any():
        return None
    left_end = np.flatnonzero(columns[:split])[-1] + 1
    right_start = split + np.flatnonzero(columns[split:])[0]
    if right_start-left_end < .07*w:
        return None
    # A compact head over wider shoulders. Avoid splitting normal two-digit text.
    icon = ink[:, :left_end]
    bands = icon.sum(axis=1)
    bands = bands[bands > 0]
    if len(bands) < max(2, .35*(b-t)) or bands[:len(bands)//2].mean() >= .85*bands[len(bands)//2:].mean():
        return None
    return l+split, t, min(frame.shape[1], r+ceil(.03*w)), b


def _cs2_counts(frame, rows, detector, recognizer, alphabet, cv):
    """Only replace a symmetric pair under two larger score boxes, atomically."""
    h, w = frame.shape[:2]
    if min(h, w) < 128:
        return rows
    center = w//2
    tile = (center-w//9, 0, center+w//9, h//7)
    boxes = list(_detect(frame, tile, detector, cv))
    candidates = []
    for box in boxes:
        l, t, r, b = box
        height = b-t
        if not (1.05 < (r-l)/height < 1.7 and abs((l+r)/2-center) < 2*height):
            continue
        if not any(1.1*height <= y1-y0 <= 2*height and 0 <= t-y1 < height
                   and abs(x0+x1-l-r) < height for x0,y0,x1,y1 in boxes):
            continue
        digit = _counter_digit(frame, box, cv)
        if digit:
            candidates.append((box, digit))
    if len(candidates) != 2:
        return rows
    (left, a), (right, b) = sorted(candidates)
    height = left[3]-left[1]
    if not (left[2] < center < right[0] and
            abs(left[0]+right[2]-w) < .5*height and
            abs(left[1]-right[1]) < .25*height and abs(left[3]-right[3]) < .25*height):
        return rows
    digits = list(_recognize(frame, [a,b], recognizer, alphabet, cv))
    if len(digits) != 2 or any(not re.fullmatch("[0-9]", row["text"]) for row in digits):
        return rows
    # Suppress both icon-prefixed readings and duplicate digits across scales.
    keep = []
    for row in rows:
        box = row["bbox_xyxy"]
        if any(max(_within(box, outer), _within(outer, box)) >= .65 for outer in (left,right)):
            if len(row["text"]) > 2 or not any(ch.isdigit() for ch in row["text"]):
                return rows
            continue
        keep.append(row)
    if harness_policy.enabled():
        digits = list(_rescore([{**row, "_views": {0}} for row in digits]))
        for row in digits:
            row.pop("_views")
    return keep + digits


def _models(model_dir):
    paths = []
    for name in _FILES:
        path = (Path(model_dir) / name).resolve()
        info = path.stat()
        paths.append((path, (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)))
    return _sessions(tuple(paths))


def read_regions(image, model_dir, boxes):
    """Recognize current pixels at tracked text proposals, without running the detector."""
    import cv2 as cv

    w, h = image.size
    regions = list(dict.fromkeys((x, y, r, b) for x, y, r, b in boxes
                                 if 0 <= x < r <= w and 0 <= y < b <= h))
    if not regions:
        return []
    try:
        with _LOCK:
            _, recognizer, alphabet = _models(model_dir)
            frame = np.ascontiguousarray(np.asarray(image.convert("RGB"))[:, :, ::-1])
            return list(_recognize(frame, regions, recognizer, alphabet, cv))
    except Exception as exc:
        raise RuntimeError("Local region recognition failed") from exc


def read(image: Image.Image, model_dir: Path, *, tiled=True, cs2_counters=False) -> list[dict]:
    """Return text instances in original image coordinates (half-open XYXY)."""
    try:
        import cv2 as cv

        with _LOCK:
            detector, recognizer, alphabet = _models(model_dir)
            frame = np.ascontiguousarray(np.asarray(image.convert("RGB"))[:, :, ::-1])
            views = defaultdict(set)
            seen_views = set()
            for idx, view in enumerate(_views(*image.size, tiled)):
                seen_views.add(view)
                for box in _detect(frame, view, detector, cv):
                    views[box].add(idx)
            rows = []
            for row in _recognize(frame, views, recognizer, alphabet, cv):
                row["_views"] = views[tuple(row["bbox_xyxy"])]
                rows.append(row)
            if tiled:
                extra = {}
                for i, tile in enumerate(_zoom_views(rows, *image.size), start=5):
                    if harness_policy.enabled() and tile in seen_views:
                        continue
                    seen_views.add(tile)
                    for box in _detect(frame, tile, detector, cv):
                        if box not in views:
                            extra[box] = None
                        views[box].add(i)
                for row in _recognize(frame, extra, recognizer, alphabet, cv):
                    if row["text"].isdigit() and len(row["text"]) <= 2:
                        row["_views"] = views[tuple(row["bbox_xyxy"])]
                        rows.append(row)
            result = list(_merge(rows))
            if cs2_counters:
                result = _cs2_counts(frame, result, detector, recognizer, alphabet, cv)
    except OSError as exc:
        raise RuntimeError("无法读取本地 OCR 模型或字典。") from exc
    except Exception as exc:
        raise RuntimeError("本地 OCR 不可用，请检查推理环境与模型版本。") from exc
    result.sort(key=lambda r:(r["bbox_xyxy"][1], r["bbox_xyxy"][0]))
    for i, row in enumerate(result):
        row["line"] = i
    return result
