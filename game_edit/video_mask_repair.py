"""Conservative frame-local recovery of missing person instances at export."""

from dataclasses import dataclass

import numpy as np
from PIL import Image

from .experiment import _iou


RECIPE = "track-void-recovery-v1"
_MAX_AGE = 4


@dataclass
class _Anchor:
    index: int
    box: list
    crop: Image.Image
    mask: Image.Image
    depth: Image.Image | None
    score: float


def _align(anchor, current):
    """Register the last genuine instance to the detection, then refine its local motion."""
    size = current.size
    prev = np.asarray(anchor.crop.resize(size, Image.Resampling.BILINEAR))
    mask = np.asarray(anchor.mask.resize(size, Image.Resampling.NEAREST))
    depth = None if anchor.depth is None else np.asarray(anchor.depth.resize(size, Image.Resampling.BILINEAR))
    try:
        import cv2
    except (ImportError, OSError):
        # Base installations have only Pillow. Still require pixel support below.
        return prev, mask > 0, depth
    gray = cv2.cvtColor(prev, cv2.COLOR_RGB2GRAY)
    flow = cv2.calcOpticalFlowFarneback(np.asarray(current.convert("L")), gray, None,
                                        .5, 3, 15, 3, 5, 1.2, 0)
    h, w = mask.shape
    flow[:, :, 0] += np.arange(w)
    flow[:, :, 1] += np.arange(h)[:, None]
    prev = cv2.remap(prev, flow, None, cv2.INTER_LINEAR)
    mask = cv2.remap(mask, flow, None, cv2.INTER_NEAREST)
    if depth is not None:
        depth = cv2.remap(depth, flow, None, cv2.INTER_LINEAR)
    return prev, mask > 0, depth


def _supported(anchor, crop, free, depth):
    before, projection, prior = _align(anchor, crop)
    area = np.count_nonzero(projection)
    if not .10 <= area / projection.size <= .93:
        return None
    now = np.asarray(crop)
    delta = np.abs(now.astype(np.int16) - before).mean(axis=2)
    supported = projection & (delta <= 38)
    if depth is not None and prior is not None:
        supported &= np.abs(depth - prior) <= .30 * np.maximum(np.abs(prior), 1e-5)
    # Do not trust a uniform patch which would pass a simple colour comparison.
    if (now.std(axis=(0, 1)).max() < 6
            and (depth is None or prior is None or np.ptp(depth) < 1e-5)):
        return None
    evidence = np.count_nonzero(supported) / area
    candidate = free & supported
    coverage = np.count_nonzero(candidate) / area
    if evidence < .62 or coverage < .43 or candidate.mean() < .10:
        return None
    # A tiny surviving fragment must not register as the whole person.
    rows = np.flatnonzero(candidate.any(axis=1))
    cols = np.flatnonzero(candidate.any(axis=0))
    if (rows[-1] - rows[0] + 1) * (cols[-1] - cols[0] + 1) < .35 * candidate.size:
        return None
    return candidate, evidence, coverage


class MaskRepair:
    """One stream per export. Keep only crops from actual model observations."""

    def __init__(self):
        self._tracks = {}
        self._signature = None
        self._index = -1

    def apply(self, row, rgb, sem, inst, depth=None):
        """Fill supported void pixels in these export buffers; never persist repaired anchors."""
        if sem is None or inst is None:
            return 0
        index = row["index"]
        signature = np.asarray(rgb.resize((24, 16), Image.Resampling.BILINEAR), dtype=np.int16)
        if (index != self._index + 1 or self._signature is None
                or np.mean(np.abs(signature - self._signature)) > 35):
            self._tracks.clear()
        self._index, self._signature = index, signature
        objects = {o["id"]: o for o in row.get("instances", ())}
        active = {}
        recovered = 0
        for person in row.get("people", ()):
            track = person.get("track_id")
            box = person["bbox_xyxy"]
            x, y, r, b = box
            if track is None or min(r-x, b-y) < 8 or person.get("score", 0) < .50:
                continue
            roi = np.s_[y:b, x:r]
            dep = depth[roi] if depth is not None else None
            ident = person.get("instance_id")
            if ident is not None:
                obj = objects.get(ident)
                if (not obj or obj["class_id"] != 1 or obj.get("mask_source") == "temporal"
                        or obj.get("score", 0) < .65):
                    continue
                mask = (inst[roi] == ident) & (sem[roi] == 1)
                if .10 <= mask.mean() <= .93:
                    active[track] = _Anchor(
                        index, box, rgb.crop(box), Image.fromarray(mask.astype(np.uint8)),
                        None if dep is None else Image.fromarray(dep.astype(np.float32)),
                        float(obj["score"]),
                    )
                continue
            anchor = self._tracks.get(track)
            if not anchor or index - anchor.index > _MAX_AGE or _iou(box, anchor.box) < .4:
                continue
            active[track] = anchor
            free = (sem[roi] == 0) & (inst[roi] == 0)
            if free.mean() < .10 or (sem[roi] == 1).mean() > .08:
                continue
            result = _supported(anchor, rgb.crop(box), free, dep)
            if result is None:
                continue
            candidate, evidence, coverage = result
            ident = next((k for k in range(1, 256) if k not in objects), None)
            if ident is None:
                continue
            # This is an evidence score for a derived mask, not a detector confidence.
            score = round(min(anchor.score, float(person["score"]), evidence, coverage), 5)
            sem[roi][candidate] = 1
            inst[roi][candidate] = ident
            obj = dict(id=ident, class_id=1, score=score, mask_source="temporal",
                       anchor_index=anchor.index, support=round(evidence, 5),
                       coverage=round(coverage, 5))
            row["instances"].append(obj)
            objects[ident] = obj
            person.update(instance_id=ident, mask_source="temporal", mask_score=score)
            recovered += 1
        self._tracks = active
        return recovered
