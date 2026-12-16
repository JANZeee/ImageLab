"""Conservative frame-local recovery of missing person instances at export."""

from dataclasses import dataclass

import numpy as np
from PIL import Image

from .experiment import _iou


RECIPE = "track-void-recovery-v2"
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


def _native(row, track):
    """Only an observed, paired box and mask may delimit a short gap."""
    for p in row.get("people", ()):
        if (p.get("track_id") == track and p.get("instance_id") and not p.get("mask_source")
                and p.get("source") == "yolox" and p.get("score", 0) >= .65):
            return p
    return None


def _bridge_pixels(rgb, sem, inst, before, after, fraction):
    """Use two matching shapes for search only. Foreground must contrast now."""
    a, b = before.getbbox(), after.getbbox()
    if not a or not b or _iou(a, b) < .5:
        return
    box = [round(u + fraction * (v-u)) for u, v in zip(a, b)]
    x, y, r, bottom = box
    size = r-x, bottom-y
    if min(size) < 16:
        return
    masks = [np.asarray(im.crop(c).resize(size, Image.Resampling.NEAREST), bool)
             for im, c in ((before, a), (after, b))]
    both, either = masks[0] & masks[1], masks[0] | masks[1]
    if both.sum() < .5 * either.sum() or not .12 <= both.mean() <= .8:
        return
    region = np.s_[y:bottom, x:r]
    free = (sem[region] == 0) & (inst[region] == 0)
    fg, bg = free & both, free & ~either
    if fg.sum() < .65*both.sum() or bg.mean() < .10:
        return
    # A flash may change absolute colour while preserving chromatic contrast.
    channels = np.asarray(rgb.crop(box), np.int16).transpose(2, 0, 1)
    # Chromatic differences can survive bloom even after texture is gone.
    # Leave near-clipped highlights void instead of treating them as clothing.
    glare = (channels.max(axis=0) >= 250) & ((channels >= 224).sum(axis=0) >= 2)
    fg = fg & ~glare
    if fg.sum() < .55 * both.sum():
        return
    signals = [*channels, *(channels - np.roll(channels, 1, axis=0))]
    best = None
    for signal in signals:
        center = np.median(signal[bg])
        delta = np.median(signal[fg]) - center
        if abs(delta) < 22:
            continue
        support = ~glare & ((signal - center) * np.sign(delta) >= max(16, abs(delta) * .45))
        evidence, noise = support[fg].mean(), support[bg].mean()
        if evidence < .60 or noise > .35 or evidence - noise < .32:
            continue
        pixels = free & either & support
        if best is None or evidence-noise > best[0]:
            best = evidence-noise, pixels, evidence
    if best is None:
        return
    contrast, pixels, evidence = best
    coverage = pixels.sum() / either.sum()
    if coverage < .43:
        return
    l, top, right, low = Image.fromarray(pixels).getbbox()
    if low-top < size[1]*.65 or right-l < size[0]*.50:
        return
    return region, pixels, [x+l, y+top, x+right, y+low], float(evidence), float(coverage), float(contrast)


class MaskRepair:
    """One stream per export. Keep only crops from actual model observations."""

    def __init__(self, rows=None, load_instances=None):
        self._tracks = {}
        self._rows, self._load = rows, load_instances
        self._last_native = {}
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
            self._last_native.clear()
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
        if self._rows is not None and self._load is not None:
            recovered += self._bridge(row, rgb, sem, inst, objects)
        return recovered

    def _bridge(self, row, rgb, sem, inst, objects):
        i = row["index"]
        current = {p["track_id"]: p for p in row["people"] if p.get("track_id") is not None}
        cache = {}
        recovered = 0
        for track, start in list(self._last_native.items()):
            if i - start > 2:
                del self._last_native[track]
                continue
            person = current.get(track)
            if person and person.get("instance_id"):
                continue
            first = _native(self._rows[start], track)
            end = next((j for j in range(i+1, min(start+4, len(self._rows)))
                        if _native(self._rows[j], track)), None)
            if not first or end is None:
                continue
            last = _native(self._rows[end], track)
            if _iou(first["bbox_xyxy"], last["bbox_xyxy"]) < .45:
                continue
            for j in (start, end):
                if j not in cache:
                    cache[j] = self._load(j)
            shapes = [Image.fromarray(cache[j] == p["instance_id"])
                      for j, p in ((start, first), (end, last))]
            result = _bridge_pixels(rgb, sem, inst, *shapes, (i-start)/(end-start))
            if result is None:
                continue
            roi, pixels, box, evidence, coverage, contrast = result
            if person and _iou(person["bbox_xyxy"], box) < .35:
                continue
            if person is None and (contrast < .40 or any(
                    _iou(box, p["bbox_xyxy"]) > .35 for p in row["people"])):
                continue
            ident = next((k for k in range(1, 256) if k not in objects), None)
            if ident is None:
                break
            score = round(min(evidence, coverage, first["score"], last["score"]), 5)
            obj = dict(id=ident, class_id=1, score=score, mask_source="temporal",
                       anchor_index=start, next_anchor_index=end, support=round(evidence, 5),
                       coverage=round(coverage, 5), contrast=round(contrast, 5),
                       review_recommended=True)
            sem[roi][pixels] = 1
            inst[roi][pixels] = ident
            objects[ident] = obj
            row["instances"].append(obj)
            if person is None:
                person = dict(category="people", source="temporal_contrast", track_id=track,
                              bbox_xyxy=box, score=score)
                row["people"].append(person)
            person.update(instance_id=ident, mask_source="temporal", mask_score=score,
                          review_recommended=True)
            recovered += 1
        for track in current:
            if _native(row, track):
                self._last_native[track] = i
        return recovered
