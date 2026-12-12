"""Localize displaced readouts on a visually confirmed, single-line bottom status strip."""
from collections import defaultdict

import numpy as np


def _ink_runs(image, box):
    """Measure bright glyphs on a flat neutral backplate, in original image pixels."""
    left, top, right, bottom = box
    panel_height = bottom - top
    inset = max(2, round(panel_height * .14))
    left, right = left + inset, right - inset
    top = max(0, top - panel_height // 2)
    bottom = min(image.height, bottom + panel_height // 2)
    strip = np.asarray(image.crop((left, top, right, bottom)).convert("RGB"), dtype=np.int16)
    neutral = (np.ptp(strip, axis=2) < 22) & (strip.min(axis=2) > 70) & (strip.max(axis=2) < 185)
    rows = np.flatnonzero(neutral.mean(axis=1) > .55)
    if not len(rows):
        return []
    # Exclude the top bevel. The plate must actually extend across the field area.
    first, last = int(rows[0]) + 1, int(rows[-1]) + 1
    if last - first < 5 or not np.all(neutral[first:last].mean(axis=1) > .32):
        return []
    patch = strip[first:last]
    back = np.median(patch.reshape(-1, 3), axis=0)
    delta = patch - back
    ink = (delta.max(axis=2) > 55) & (delta.mean(axis=2) > -14)
    columns = np.flatnonzero(ink.any(axis=0))
    if not len(columns):
        return []
    spaces = np.flatnonzero(np.diff(columns) > max(6, round((last - first) * .85))) + 1
    boxes = []
    for group in np.split(columns, spaces):
        x, end = int(group[0]), int(group[-1]) + 1
        ys = np.flatnonzero(ink[:, x:end].any(axis=1))
        y, base = int(ys[0]), int(ys[-1]) + 1
        height = base - y
        if height >= 5 and end - x >= height * 1.2:
            boxes.append((left + x, top + first + y, left + end, top + first + base))
    return boxes


def refine_status_strip(image, report):
    """Fix only displaced boxes with unique, uncontested visible ink. Never infer values."""
    updated = 0
    for region in report.get("regions", []):
        region_id = region.get("id", "")
        name = " ".join([region_id, region.get("label", "")]).lower().replace("_", " ")
        if "status bar" not in name and "status strip" not in name:
            continue
        panel = region.get("bbox_xyxy")
        if not panel or len(panel) != 4:
            continue
        l, t, r, b = panel
        if not (0 <= l < r <= image.width and r-l > .25*image.width
                and .84*image.height <= t < b <= image.height and 5 <= b-t <= .09*image.height):
            continue
        fields = [f for f in report.get("fields", []) if f.get("region_id") == region_id
                  and f.get("evidence_type") == "text" and f.get("status") == "observed"
                  and f.get("raw_text") and f.get("bbox_xyxy")]
        if not fields:
            continue
        runs = _ink_runs(image, panel)
        assignments = defaultdict(list)
        for field in fields:
            x, y, x2, y2 = field["bbox_xyxy"]
            if y2 < t - 2*(b-t) or y > b + (b-t):
                continue
            # A loose crop can shift a line horizontally. Keep the model's column, and
            # reject implausible glyph widths (decorations and neighboring long stories).
            length = len("".join(field["raw_text"].split()))
            candidates = [run for run in runs
                          if abs(run[0] + run[2] - x - x2) <= .37*(r-l)
                          and .22*length <= (run[2]-run[0])/(run[3]-run[1]) <= 1.5*length]
            if len(candidates) == 1:
                assignments[candidates[0]].append(field)
        for ink, claims in assignments.items():
            if len(claims) != 1:
                continue
            field = claims[0]
            box = field["bbox_xyxy"]
            x, y, x2, y2 = ink
            covered_width = max(0, min(x2, box[2]) - max(x, box[0]))
            covered_height = max(0, min(y2, box[3]) - max(y, box[1]))
            if covered_width * covered_height > .60*(x2-x)*(y2-y):
                continue
            field.setdefault("model_bbox_xyxy", list(box))
            field.update(bbox_xyxy=list(ink), bbox_source="status_strip_glyphs",
                         bbox_evidence={"method": "status_strip_glyphs", "panel_bbox_xyxy": list(panel)})
            updated += 1
    return updated
