"""Reuse independent numeric HUD checks only on an unchanged, local gameplay widget."""

import re
from collections import Counter
from copy import deepcopy

from .cs2_page_audit import claim
from .hud_discovery import adaptive_value

# A matching price, timer or table cell does not identify the selected item,
# phase or row. Unknown screens and fields get a fresh review by default.
_LAYOUTS = {"gameplay", "gameplay_hud", "fps_gameplay", "08-live-round",
            "racing_gameplay", "racing_hud", "race_gameplay", "racing"}
_WIDGETS = {"speed", "vehicle_speed", "race_speed", "current_speed", "gear", "current_gear",
            "lap", "lap_counter", "race_lap", "race_position", "stage", "stage_progress",
            "health", "player_health", "armor", "player_armor", "stamina", "player_stamina"}
_IDENTITY = ("field_type", "region", "region_id", "value", "unit", "context_kind",
             "context_text", "context_bbox_xyxy", "panel_outline_xy")


def _filled(value):
    return isinstance(value, str) and bool(value.strip())


def _box(box, size):
    return (isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box)
            and 0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1])


def _unique_widgets(fields, size):
    if not isinstance(fields, list) or not all(isinstance(f, dict) and _filled(f.get("key")) for f in fields):
        return {}
    counts = Counter(f["key"] for f in fields)
    found = {}
    for index, field in enumerate(fields):
        key, box = field["key"], field.get("bbox_xyxy")
        kind, text, owner = field.get("field_type"), field.get("raw_text"), field.get("owner")
        if (key not in _WIDGETS or counts[key] != 1 or not _box(box, size)
                or field.get("status") != "observed" or field.get("evidence_type") != "text"
                or field.get("binding_id") or field.get("binding_status")
                or kind not in ("number", "ratio") or not _filled(text)
                or not _filled(field.get("label")) or not _filled(field.get("region_id"))
                or (owner is not None and (not _filled(owner) or re.search(r" #\d+$", owner)))):
            continue
        parsed = adaptive_value(kind, key, text, field.get("unit"))
        if parsed is None or ("value" in field and (type(field["value"]) is bool or field["value"] != parsed)):
            continue
        # Never transfer a reading to a second interpretation of the same glyphs.
        if any(other is not field and other.get("evidence_type") == "text"
               and _box(b := other.get("bbox_xyxy"), size)
               and max(box[0], b[0]) < min(box[2], b[2]) and max(box[1], b[1]) < min(box[3], b[3])
               for other in fields):
            continue
        found[key] = (index, field)
    return found


def _same_context(image, parent, field, regions):
    # Include at least the entire context crop presented to verify_claims,
    # plus the widget and any separately localized caption.
    l, t, r, b = field["bbox_xyxy"]
    pad = max(120, 6 * (r - l))
    area = [max(0, l - pad), max(0, t - max(170, 9 * (b - t))),
            min(image.width, r + pad), min(image.height, b + max(72, 5 * (b - t)))]
    anchors = [region.get("bbox_xyxy") for region in regions if region.get("id") == field["region_id"]]
    if regions and len(anchors) != 1:
        return False
    if "context_bbox_xyxy" in field:
        anchors.append(field["context_bbox_xyxy"])
    for box in anchors:
        if not _box(box, image.size):
            return False
        area = [min(area[0], box[0]), min(area[1], box[1]), max(area[2], box[2]), max(area[3], box[3])]
    return image.crop(area).tobytes() == parent.crop(area).tobytes()


def reusable_checks(image, parent_image, parent_report, fields, subtype, *, signature):
    """Caller authenticates the direct parent, frame digest and annotation policy.

    A cache miss is harmless. Only a unique, evidenced check for the original
    field can be reindexed. No old reading is added to the new inventory.
    """
    if (parent_image is None or image.size != parent_image.size or image.mode != parent_image.mode
            or image.mode != "RGB" or not _filled(subtype) or subtype not in _LAYOUTS
            or not signature or not isinstance(parent_report, dict)):
        return {}
    ocr = parent_report.get("ocr")
    if not isinstance(ocr, dict) or ocr.get("error"):
        return {}
    engine, hud, checks = ocr.get("data_engine"), ocr.get("hud"), ocr.get("numeric_checks")
    if (not isinstance(engine, dict) or engine.get("signature") != signature or engine.get("subtype") != subtype
            or not isinstance(hud, dict) or hud.get("detail_status") == "partial"
            or not isinstance(checks, list) or not all(isinstance(c, dict) and type(c.get("index")) is int for c in checks)):
        return {}
    regions = hud.get("regions", [])
    if not isinstance(regions, list) or not all(isinstance(r, dict) for r in regions):
        return {}
    old = _unique_widgets(hud.get("fields"), image.size)
    current = _unique_widgets(fields, image.size)
    counts = Counter(c["index"] for c in checks)
    by_index = {c["index"]: c for c in checks}
    reused = {}
    for key, (index, field) in current.items():
        if key not in old:
            continue
        original_index, original = old[key]
        check = by_index.get(original_index)
        if (counts[original_index] != 1 or claim(original) != claim(field) or check.get("claim") != claim(original)
                or any(original.get(k) != field.get(k) for k in _IDENTITY)
                or check.get("status") != "supported" or check.get("judge_decision") != "supported"
                or check.get("literal_match") is not True or check.get("observed_literal") != field["raw_text"]
                or not _filled(check.get("visible_owner")) or not _filled(check.get("evidence"))):
            continue
        if _same_context(image, parent_image, field, regions):
            reused[index] = {**deepcopy(check), "index": index}
    return reused
