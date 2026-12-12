"""Check a proposed insertion box against changed pixels and the final object mask."""

import re
from io import BytesIO

from PIL import Image, ImageOps

from . import point_segmenter
from .pixel_regions import max_channel_change


_INSERT = re.compile(r"\b(?:add|insert|spawn|place)\b|添加|增加|新增|插入|加入|放置|加上", re.I)
_MIXED = re.compile(r"\b(?:remove|delete|move|replace|crop|zoom|do not add)\b|删除|移除|替换|裁剪|移动|不要添加", re.I)
_OVERLAY = re.compile(r"(?:^|[\W_])(?:hud|ui|bar|label|score|indicator|minimap|counter|timer|text|icon|menu|"
                      r"button|title|overlay)(?:$|[\W_])|血条|界面|小地图|文字|计数器|按钮", re.I)
_CHANGE_THRESHOLD = 28


def _snap(frame, difference, box):
    import numpy as np

    x, y, right, bottom = box
    width, height = right - x, bottom - y
    pad_x, pad_y = max(12, width // 2), max(12, height // 2)
    region = (max(0, x - pad_x), max(0, y - pad_y),
              min(frame.width, right + pad_x), min(frame.height, bottom + pad_y))
    local = frame.crop(region)
    changed = np.asarray(difference.crop(region)) >= _CHANGE_THRESHOLD
    left, top = x - region[0], y - region[1]
    ys, xs = np.nonzero(changed[top:top + height, left:left + width])
    if len(xs) < max(12, 0.12 * width * height):
        return None, {"reason": "insufficient_change"}
    # Click the changed interior nearest its median. A center in an empty gap
    # between two subjects must never let a wide enclosing mask claim both.
    dist = ((xs - np.median(xs)) / width) ** 2 + ((ys - np.median(ys)) / height) ** 2
    index = int(np.argmin(dist))
    point = int(xs[index] + left), int(ys[index] + top)
    choices = []
    for _, mask in point_segmenter.segment_candidates(local, point):
        bounds = mask.getbbox()
        if not bounds:
            continue
        x1, y1, x2, y2 = bounds
        if x1 == 0 or y1 == 0 or x2 == local.width or y2 == local.height:
            continue
        if not (0.45 <= (x2 - x1) / width <= 1.8 and 0.45 <= (y2 - y1) / height <= 1.8):
            continue
        pixels = np.asarray(mask) != 0
        overlap = np.count_nonzero(changed & pixels)
        # Require agreement from the unchanged source and an independent final
        # frame segmentation. Several similar neighboring changes reduce recall.
        precision = overlap / np.count_nonzero(pixels)
        recall = overlap / np.count_nonzero(changed)
        if precision >= 0.65 and recall >= 0.62:
            score = overlap / np.count_nonzero(changed | pixels)
            choices.append((score, [x1 + region[0], y1 + region[1], x2 + region[0], y2 + region[1]]))
    if not choices:
        return None, {"reason": "insufficient_mask_agreement"}
    overlap, proposal = max(choices)
    return proposal, {"mask_change_iou": round(float(overlap), 4)}


def refine_insertions(before, after_png, intent, annotations):
    """Return candidate boxes and diagnostics, leaving the input records untouched."""
    if not _INSERT.search(intent) or _MIXED.search(intent):
        return annotations, []
    eligible = [obj for obj in annotations if obj.get("source") == "vlm_estimate"
                and not obj.get("owner_id") and not _OVERLAY.search(obj["category"])]
    if not eligible:
        return annotations, []

    def unchanged(reason):
        return annotations, [{"id": obj["id"], "status": "unresolved", "reason": reason} for obj in eligible]

    with Image.open(BytesIO(before)) as source, Image.open(BytesIO(after_png)) as final:
        original = ImageOps.exif_transpose(source).convert("RGB")
        frame = ImageOps.exif_transpose(final).convert("RGB")
    # A crop or model resize does not establish a common camera transform.
    if original.size != frame.size:
        return unchanged("unregistered_frames")
    if not point_segmenter.is_available():
        return unchanged("segmenter_unavailable")
    difference = max_channel_change(original, frame)
    if sum(difference.histogram()[_CHANGE_THRESHOLD:]) > frame.width * frame.height * 0.1:
        return unchanged("unregistered_frames")
    centers = {}
    for obj in eligible:
        x1, y1, x2, y2 = obj["bbox_xyxy"]
        centers[obj["id"]] = ((x1 + x2) / 2, (y1 + y2) / 2)
    updates, diagnostics = {}, []
    for obj in eligible:
        original_box = obj["bbox_xyxy"]
        try:
            proposal, evidence = _snap(frame, difference, original_box)
        except point_segmenter.PointSegmenterError:
            proposal, evidence = None, {"reason": "segmenter_failed"}
        # Prevent two nearby model candidates from taking the same instance.
        if proposal:
            x1, y1, x2, y2 = proposal
            if any(oid != obj["id"] and x1 <= cx < x2 and y1 <= cy < y2 for oid, (cx, cy) in centers.items()):
                proposal, evidence = None, {"reason": "ambiguous_identity"}
        if proposal:
            updates[obj["id"]] = proposal
        diagnostics.append({"id": obj["id"], "status": "localized" if proposal else "unresolved",
                            "original_bbox_xyxy": original_box, "result_bbox_xyxy": proposal or original_box,
                            **evidence})
    rows = [{**obj, "bbox_xyxy": updates[obj["id"]]} if obj["id"] in updates else obj for obj in annotations]
    return rows, diagnostics
