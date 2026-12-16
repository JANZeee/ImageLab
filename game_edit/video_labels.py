"""Match local detections across short clips. Never fill gaps with guessed labels."""
import json

import numpy as np
from PIL import Image

from .experiment import _iou
from .video_frames import FEATURES


def _contained(inner, outer):
    x, y, r, b = inner
    u, v, s, t = outer
    area = max(0, min(r, s) - max(x, u)) * max(0, min(b, t) - max(y, v))
    return area >= .9 * (r-x) * (b-y)


def _extend_feet(box, bounds, mask, idx):
    """Extend a cropped lower edge only along a continuous, matching silhouette."""
    x, y, r, b = box
    left, top, right, bottom = bounds
    w, h = r-x, b-y
    # Small differences are typical of masks upsampled from a coarse grid.
    if (h < 64 or h < w or not max(16, .08*h) <= bottom-b <= .3*h
            or abs(top-y) > .12*h or right-left > 1.6*w
            or min(r, right)-max(x, left) < .75*w):
        return box
    # Look only inside this detector's horizontal span: a merged instance
    # or a detached fragment below it must not drag the box towards a neighbor.
    rows = np.count_nonzero(mask[b-2:bottom, x:r] == idx, axis=1)
    valid = rows >= max(2, int(w*.025))
    if not np.all(valid[:-2]):
        return box
    edge = b-1 + int(np.flatnonzero(valid)[-1])
    return [x, y, r, edge] if edge > b else box


def _people(row, mask):
    # A tile ending halfway down a person can survive ordinary IoU suppression.
    # Assign at most one detection per matching instance, keeping complete bodies.
    persons = {}
    for obj in row.get("instances", ()):
        if obj["class_id"] == 1:
            box = Image.fromarray(mask == obj["id"]).getbbox()
            if box:
                persons[obj["id"]] = list(box)
    proposals = []
    for det in row["people"]:
        box = det["bbox_xyxy"]
        overlap, idx = max(((_iou(box, b), k) for k, b in persons.items()), default=(0, None))
        proposals.append({**det, "instance_id": idx if overlap >= .24 else None,
                          "source": "yolox", "overlap": overlap})
    keep = []
    for det in sorted(proposals, key=lambda x: (x["overlap"], x["bbox_xyxy"][3]-x["bbox_xyxy"][1]), reverse=True):
        idx = det["instance_id"]
        box = det["bbox_xyxy"]
        if any((idx is not None and idx == other["instance_id"]) or
               (_contained(box, other["bbox_xyxy"]) and idx is None) for other in keep):
            continue
        if idx is None and any(_contained(box, b) for b in persons.values()):
            continue
        if idx is not None and det["overlap"] >= .5:
            extended = _extend_feet(box, persons[idx], mask, idx)
            if extended != box:
                det["bbox_xyxy"] = extended
                det["bbox_source"] = "detector_and_instance"
        del det["overlap"]
        keep.append(det)
    for idx, box in persons.items():
        if not any(p["instance_id"] == idx or _iou(p["bbox_xyxy"], box) > .4 for p in keep):
            obj = next(o for o in row["instances"] if o["id"] == idx)
            keep.append(dict(category="people", bbox_xyxy=box, score=obj["score"],
                             instance_id=idx, source="maskformer"))
    return keep


def _neighbors(rows, index, radius):
    return [rows[i] for i in range(max(0, index-radius), min(len(rows), index+radius+1)) if i != index]


def _eligible(word):
    text, box = word["text"], word["bbox_xyxy"]
    x, y, r, b = box
    return (not word.get("review_reason") and any(c.isalnum() for c in text)
            and b-y >= 8 and r-x >= 4)


def _supported(word, nearby):
    if not _eligible(word):
        return False
    text, box = word["text"], word["bbox_xyxy"]
    x, y, r, b = box
    numeric = any(c.isdigit() for c in text)
    # Use the observed box on this frame. A matching string on a nearby frame
    # is supporting evidence only, never a source for missing or changed text.
    votes = 0
    for row in nearby:
        for other in row["words"] or ():
            if text != other["text"] or not _eligible(other):
                continue
            a, c, u, v = other["bbox_xyxy"]
            if (_iou(box, other["bbox_xyxy"]) >= .3 or
                    (not numeric and len(text) >= 2 and abs(x+r-a-u) <= 2*(b-y) and abs(y+b-c-v) <= 3*(b-y))):
                votes += 1
                break
    if len(text) == 1:
        return votes >= 3 and text.isdigit()
    if numeric and any(c.isalpha() for c in text) and b-y < 12:
        return votes >= 2
    return votes >= 1


def maps_for(work, meta, index):
    """Validate requested maps only; sparse labels can run without any dense model."""
    features = meta.get("features", FEATURES)
    if "depth" not in features and "segmentation" not in features:
        return None, None, None
    with np.load(work / f"{index:04d}.npz") as data:
        depth = data["depth"] if "depth" in features else None
        sem = data["semantic"] if "segmentation" in features else None
        inst = data["instances"] if "segmentation" in features else None
    size = (meta["height"], meta["width"])
    if (any(arr is not None and arr.shape != size for arr in (depth, sem, inst))
            or (depth is not None and not np.isfinite(depth).all())):
        raise ValueError("Inconsistent frame features")
    return depth, sem, inst


def collect(work, meta):
    features = meta.get("features", FEATURES)
    rows, scale = [], []
    for i in range(meta["frames"]):
        row = json.loads((work / f"{i:04d}.json").read_bytes())
        if row["index"] != i:
            raise ValueError("Inconsistent frame index")
        depth, _, inst = maps_for(work, meta, i)
        if depth is not None:
            scale.append(depth[::12, ::12].ravel())
        if "people" in features:
            row["detections"] = _people(row, inst)
        rows.append(row)
    if "people" in features:
        _track(rows)
        for row in rows:
            del row["detections"]
    if "ocr" in features:
        for i, row in enumerate(rows):
            near = _neighbors(rows, i, 2)
            row.update(ocr=[], ocr_review=[], ocr_available=row["words"] is not None)
            for word in row["words"] or ():
                row["ocr" if _supported(word, near) else "ocr_review"].append(word)
        for row in rows:
            del row["words"]
    bounds = np.percentile(np.concatenate(scale), [.5, 99.9]).tolist() if scale else None
    return rows, bounds


def _track(rows):
    def credible(det):
        return (det["source"] == "yolox" and
                (det.get("review_reason") != "weak_tile_only" or det["instance_id"] is not None))

    live, serial = {}, 0
    for i, row in enumerate(rows):
        near = _neighbors(rows, i, 2)
        people, review = [], []
        for p in row["detections"]:
            if (p["source"] == "yolox" and p["instance_id"] is not None) or any(
                    q["source"] == "yolox" and (credible(p) or credible(q))
                    and _iou(q["bbox_xyxy"], p["bbox_xyxy"]) > .35
                    for a in near for q in a["detections"]):
                if p.get("review_reason") == "weak_tile_only":
                    # A promoted candidate cannot become fresh support for
                    # another weak observation on the following iteration.
                    p = p.copy()
                    del p["review_reason"]
                people.append(p)
            else:
                review.append(p)
        matches = sorted(((_iou(box, p["bbox_xyxy"]), tid, j)
                          for tid, (frame, box) in live.items() if i-frame <= 3
                          for j, p in enumerate(people)), reverse=True)
        assigned = set()
        for score, tid, j in matches:
            if score >= .23 and tid not in assigned and "track_id" not in people[j]:
                people[j]["track_id"] = tid
                assigned.add(tid)
        for p in people:
            if "track_id" not in p:
                serial += 1
                p["track_id"] = serial
            live[p["track_id"]] = (i, p["bbox_xyxy"])
        row.update(people=people, people_review=review)


def recover_gaps(rows, index, image):
    """Use neighboring frames to choose a search region, never to invent a box."""
    if not 0 < index < len(rows)-1:
        return
    from . import video_frames

    row = rows[index]
    present = {p["track_id"] for p in row["people"]}
    after = {p["track_id"]: p for p in rows[index+1]["people"]}
    for prior in rows[index-1]["people"]:
        tid = prior["track_id"]
        if tid in present or tid not in after:
            continue
        box = prior["bbox_xyxy"]
        other = after[tid]["bbox_xyxy"]
        if _iou(box, other) < .4:
            continue
        x, y, r, b = [(a+c)//2 for a,c in zip(box, other)]
        side = min(max(300, 4*max(r-x,b-y)), *image.size)
        left = max(0, min((x+r-side)//2, image.width-side))
        top = max(0, min((y+b-side)//2, image.height-side))
        if side < 32:
            continue
        for det in video_frames._detect(image.crop((left,top,left+side,top+side))):
            coords = [v+off for v,off in zip(det["bbox_xyxy"], (left,top,left,top))]
            if min(_iou(coords, box), _iou(coords, other)) < .45:
                continue
            if any(_iou(coords, p["bbox_xyxy"]) > .5 for p in row["people"]):
                continue
            row["people"].append({**det, "bbox_xyxy": coords, "source": "yolox_crop",
                                  "track_id": tid, "instance_id": None})
            break
