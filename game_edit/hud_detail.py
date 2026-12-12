"""Re-read dense, discovered UI regions in a single batch of magnified views."""

import re
from collections import Counter, defaultdict
from itertools import pairwise
from statistics import median

from . import hud_discovery
from .gemini import GeminiError

_DENSE = re.compile(
    r"(?:shop|store|market|catalog|inventory|recipe|tree|grid|table|scoreboard|"
    r"leaderboard|ranking|result|settings|options|menu|loadout|roster|selection)"
)

DETAIL_PROMPT = """The FIRST image is the complete, unmarked game frame. Subsequent images
are enlarged crops of visually discovered regions in this same frame, captioned with their
region_id. Make a detailed transcription. In details return one entry per supplied crop id.
ALL boxes for those fields and their context or plate are in that CROP's own 0..1000 Y,X
coordinates, including margins. Close each field box around just the ink of its raw text or
the icon itself. Never enclose an entire dropdown, button, portrait, row or tile for its text.
Read only that region's own contents. Ignore neighbors included in its crop margins.

For many repeated cells use the compact tables format. Give the grid/tree a short id, the
printed field a shared key, label and type, then list every legible cell as raw_text and its
tight box_2d. Omit owner on unnamed tiles; their physical row and column will be assigned.
Use the same table id and key when multiple views show parts of one grid. A recipe tree and
a shop grid are separate tables. For illustrated grids and component trees walk EVERY row left to right.
Transcribe each independently legible printed price, even if there are dozens or many are the
same. Use a shared key such as item_price and STRUCTURAL owner row_1_col_1, row_1_col_2, etc.
for unidentified products. For a named product use its printed name as owner. Record selected
product name/price, component costs separately, active tab, headings and purchase control when
visible. Never guess an item's name from artwork. For tables transcribe EACH printed name and
corresponding cell in its correct row and column. Use the same owner (printed name or row ID)
for their scores, combos, etc. Never put a row number into the field key. Read all visible
settings values and action captions; a toggle with printed text is type text. Preserve literal
score punctuation, grade, duration, percentage and x suffix. Zoom does not justify guessing.

Finally scan the FIRST image for entire interface areas outside the detailed crops, including
peripheral status/clock/score panels, dialog headers, navigation, controls and other foreground
widgets. Include those in additional_regions with boxes relative to the FIRST complete frame.
Some captioned crops are additional_text_N. These are text clusters outside the initial
region inventory. Decide visually if each belongs to the interface. If it does, name the
widget in label and label_zh and read ALL meaningful text (e.g. selected item title, printed
price, active option, enabled or disabled action caption, stat names). If it is scenery,
return empty fields. Optical candidates alone do not establish widget semantics.
Do not repeat the magnified widgets there. Return an empty array for genuinely absent parts.
Name labels in ordinary English with spaces; snake_case is only for keys and ids. Do not
invent invisible fields. For this detail request use the crop-relative coordinates above.
"""


def _split(rect, words, axis):
    lo, hi = rect[axis], rect[axis + 2]
    span = hi - lo
    centers = sorted({round((w["box"][axis] + w["box"][axis + 2]) / 2) for w in words})
    # Prefer whitespace between text columns/rows over cutting through a readout.
    gaps = [
        (b - a, (a + b) // 2) for a, b in pairwise(centers) if lo + 0.30 * span < (a + b) / 2 < lo + 0.75 * span
    ]
    cut = max(gaps)[1] if gaps else (lo + hi) // 2
    margin = max(4, round(span * 0.025))
    before, after = list(rect), list(rect)
    before[axis + 2], after[axis] = cut + margin, cut - margin
    return before, after


def _inside(words, box):
    l, t, r, b = box
    return [
        w for w in words if l <= (w["box"][0] + w["box"][2]) / 2 <= r and t <= (w["box"][1] + w["box"][3]) / 2 <= b
    ]


def _uncovered_views(words, regions, size):
    """Find text neighborhoods outside the VLM inventory, leaving semantics to the visual read."""
    boxes = [
        w["box"]
        for w in words
        if any(c.isalnum() for c in w["text"]) and not any(_inside([w], r["bbox_xyxy"]) for r in regions)
    ]
    if len(boxes) < 2:
        return []
    height = max(3, median(b[3] - b[1] for b in boxes))
    groups = []
    while boxes:
        seed = boxes.pop()
        group, pending = [seed], [seed]
        while pending:
            l, t, r, b = pending.pop()
            near = [
                v for v in boxes if max(l - v[2], v[0] - r) <= 7 * height and max(t - v[3], v[1] - b) <= 4 * height
            ]
            for other in near:
                boxes.remove(other)
            pending.extend(near)
            group.extend(near)
        if len(group) >= 2:
            pad = round(3 * height)
            extent = [
                max(0, min(b[0] for b in group) - pad),
                max(0, min(b[1] for b in group) - pad),
                min(size[0], max(b[2] for b in group) + pad),
                min(size[1], max(b[3] for b in group) + pad),
            ]
            groups.append((len(group), extent))
    return [box for _, box in sorted(groups, reverse=True)[:2]]


def choose_views(report, raw_regions, size, lines=()):
    """Select up to eight contextual views from detected regions and their text density."""
    small_text = {}
    for field in report["fields"]:
        box = field["bbox_xyxy"]
        if field["evidence_type"] == "text" and box[3] - box[1] <= size[1] * 0.055:
            rid = field["region_id"]
            small_text[rid] = small_text.get(rid, 0) + 1
    flagged = {r["id"] for r in raw_regions if r.get("needs_detail") is True}
    dense_screen = bool(_DENSE.search(report["screen_type"]))
    if not (
        dense_screen
        or flagged
        or any(_DENSE.search(r["id"]) or small_text.get(r["id"], 0) >= 4 for r in report["regions"])
    ):
        return {}
    ranked = sorted(
        report["regions"],
        key=lambda r: (
            r["id"] in flagged,
            bool(_DENSE.search(r["id"])),
            small_text.get(r["id"], 0),
        ),
        reverse=True,
    )
    words = [w for line in lines for w in line]
    supplemental = _uncovered_views(words, report["regions"], size)
    budget = 8 - len(supplemental)
    views = {}
    for region in ranked[:6]:
        if len(views) >= budget:
            break
        l, t, r, b = region["bbox_xyxy"]
        rid = region["id"]
        # Leave context for clipped rows and headings; preserve the crop's original aspect.
        dx = max(10, round(0.12 * (r - l) + 0.01 * size[0]))
        dy = max(10, round(0.15 * (b - t) + 0.01 * size[1]))
        rect = [max(0, l - dx), max(0, t - dy), min(size[0], r + dx), min(size[1], b + dy)]
        contents = _inside(words, [l, t, r, b])
        numerals = [w for w in contents if re.fullmatch(r"[0-9]+[x%]?", w["text"])]
        grid = re.search(r"shop|grid|store|catalog|market", rid + "_" + report["screen_type"])
        if (
            len(views) <= budget - 4
            and r - l > size[0] * 0.29
            and b - t > size[1] * 0.30
            and (len(numerals) >= 15 or grid and (r - l) * (b - t) > size[0] * size[1] * 0.18)
        ):
            axis = 0 if r - l >= b - t else 1
            panes = []
            for pane in _split(rect, contents, axis):
                numbers = _inside(numerals, pane)
                panes.extend(_split(pane, numbers, 1 - axis) if len(numbers) >= 15 else [pane])
            views.update({f"{rid}_detail_{i}": pane for i, pane in enumerate(panes, 1)})
        else:
            views[rid] = rect
    for i, box in enumerate(supplemental, 1):
        views[f"additional_text_{i}"] = box
    return views


def _place_field(raw, region_id, view, size):
    l, t, r, b = view
    field = hud_discovery.read_field(raw, region_id, (r - l, b - t))
    for key in ("bbox_xyxy", "context_bbox_xyxy"):
        if key in field:
            x1, y1, x2, y2 = field[key]
            field[key] = [l + x1, t + y1, l + x2, t + y2]
    if outline := field.get("panel_outline_xy"):
        field["panel_outline_xy"] = [[l + x, t + y] for x, y in outline]
    field["region"] = hud_discovery.coarse_region(field["bbox_xyxy"], size)
    return field


def _overlap(a, b):
    x = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    y = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return x * y / area


def _same_readout(old, new):
    if old["evidence_type"] != new["evidence_type"]:
        return False
    same_identity = old["key"] == new["key"] and old.get("owner") == new.get("owner")
    same_literal = bool(old["raw_text"]) and old["raw_text"] == new["raw_text"]
    overlap = _overlap(old["bbox_xyxy"], new["bbox_xyxy"])
    if overlap >= 0.45 and (same_identity or same_literal):
        return True
    # A detailed value can restore an x suffix or punctuation the first pass missed.
    return overlap >= 0.7 and old["field_type"] == new["field_type"] and old["value"] == new["value"]


def _position_owners(fields):
    tables = defaultdict(list)
    for field in fields:
        table = field.pop("_table", None)
        if table:
            tables[field["region_id"], table, field["key"]].append(field)
    for (_, table, _), cells in tables.items():
        cells.sort(key=lambda f: sum(f["bbox_xyxy"][1::2]) / 2)
        height = median(f["bbox_xyxy"][3] - f["bbox_xyxy"][1] for f in cells)
        rows = []
        for cell in cells:
            center = sum(cell["bbox_xyxy"][1::2]) / 2
            if not rows or center - rows[-1][0] > height:
                rows.append((center, []))
            rows[-1][1].append(cell)
        for i, (_, row) in enumerate(rows, 1):
            for j, field in enumerate(sorted(row, key=lambda f: f["bbox_xyxy"][0]), 1):
                field.setdefault("owner", f"{table} row_{i}_col_{j}")


def _same_unique(old, new):
    owner, other = old.get("owner"), new.get("owner")
    if owner and other and owner != other:
        return False
    raw = old["raw_text"]
    # A unique literal caption/name is much stronger than an unowned repeating cell price.
    if sum(c.isalpha() for c in raw) >= 2:
        return True
    if owner and owner == other:
        return old["key"] == new["key"]
    if raw.endswith(("%", "％")) or old["field_type"] == "timer":
        return old["key"] == new["key"] or old["label"] == new["label"]
    return False


def bind_indexed_rows(fields):
    # Some model responses encode a visible row id in the key despite the owner instruction.
    indexed, names = [], defaultdict(set)
    for f in fields:
        key = re.sub(r"^(player|team|rival)_([a-z]+)_([0-9]+)$", r"\1_\3_\2", f["key"])
        match = re.fullmatch(r"(player|team|rival)_?([0-9]+)_(name|score|combo|kills|deaths|assists|rank|level)", key)
        if match:
            role, ordinal, stat = match.groups()
            row = (f["region_id"], role, ordinal)
            indexed.append((f, row, stat))
            if stat == "name" and f["field_type"] == "text" and f["status"] == "observed":
                names[row].add(f["raw_text"])
    for f, row, stat in indexed:
        _, role, ordinal = row
        f["key"] = role + "_" + stat
        if not f.get("owner") or re.fullmatch(re.escape(f["region_id"])+r" #[0-9]+", f["owner"]):
            f["owner"] = next(iter(names[row])) if len(names[row]) == 1 else role + "_" + ordinal
    by_region = defaultdict(list)
    for field in fields:
        entry = re.fullmatch(r"(comp|component|card|item)_([0-9]+)", field["key"])
        if entry and field["field_type"] in ("number","text","component"):
            entity = "component" if entry[1] == "comp" else entry[1]
            meaning = {"number":"value","text":"label","component":"icon"}[field["field_type"]]
            if re.search(r"\b(cost|price)\b", field["label"], re.IGNORECASE):
                meaning = "price"
            field["key"] = f"{entity}_{meaning}"
            field.setdefault("owner", f"{entity}_{entry[2]}")
        by_region[field["region_id"]].append(field)
    for region, rows in by_region.items():
        names = {f["raw_text"] for f in rows if f["key"] in ("item_name", "product_name", "selected_item_name")
                 and f["status"] == "observed" and f["raw_text"]}
        prices = [f for f in rows if re.fullmatch(r"(?:selected_)?(?:item_|product_)?(?:cost|price)", f["key"])]
        if len(names) == 1 and len(prices) == 1:
            row = prices[0]
            if not row.get("owner") or re.fullmatch(re.escape(region)+r" #[0-9]+", row["owner"]):
                row["owner"] = next(iter(names))


def _repeated_match(field, candidates, region_box):
    # Pair duplicate literals one-to-one in the same widget. Separate cards at different
    # x positions remain distinct even if they have the same price.
    l, t, r, b = field["bbox_xyxy"]
    w = region_box[2] - region_box[0]
    h = region_box[3] - region_box[1]
    costs = []
    for idx, other in enumerate(candidates):
        x1, y1, x2, y2 = other["bbox_xyxy"]
        dx, dy = abs(x1 + x2 - l - r) / 2, abs(y1 + y2 - t - b) / 2
        if dx <= max(r - l, x2 - x1, w * 0.07) and dy <= max(3 * (b - t), 3 * (y2 - y1), h * 0.40):
            costs.append((dx / w + dy / h, idx))
    return min(costs)[1] if costs else None


def _gauge_kind(field):
    if field["field_type"] != "ratio":
        return None
    tokens = field["key"].split("_")
    if "health" in tokens or "hp" in tokens:
        return "health"
    if "mana" in tokens or "mp" in tokens:
        return "mana"
    return None


def deduplicate_pixels(fields):
    seen = set()
    result = []
    for f in fields:
        if f["raw_text"] and f.get("binding_status") != "needs_review":
            evidence = (f["raw_text"], tuple(f["bbox_xyxy"]))
            if evidence in seen:
                continue
            seen.add(evidence)
        result.append(f)
    return result


def partial(report):
    report.update(detail_status="partial", detail_note="部分界面区域未完成放大复读，已保留成功定位的读数。")
    return report


def mark_sparse_grids(report, lines):
    """Flag obvious unaccounted-for table rows; OCR alone cannot supply new semantic values."""
    numeric_words = [w for line in lines for w in line if re.fullmatch(r"[0-9]{1,9}", w["text"])]
    for region in report["regions"]:
        words = _inside(numeric_words, region["bbox_xyxy"])
        if len(words) < 12:
            continue
        tolerance = median(w["box"][3]-w["box"][1] for w in words)
        levels = []
        for center in sorted((w["box"][1]+w["box"][3])/2 for w in words):
            if not levels or center-levels[-1][0] > tolerance:
                levels.append([center,0])
            levels[-1][1] += 1
        grid_rows = [count for _,count in levels if count >= 3]
        read_count = sum(f["evidence_type"] == "text" and any(c.isdigit() for c in f["raw_text"])
                         for f in report["fields"] if f["region_id"] == region["id"])
        if len(grid_rows) >= 3 and read_count * 2 < sum(grid_rows):
            report.update(detail_status="partial", detail_note="界面区域内仍有多行可见数字未获得逐项读数。")
            break


def merge(report, detail, views, size):
    if not isinstance(detail, dict) or not isinstance(detail.get("details"), list):
        raise GeminiError("HUD 界面放大读数无效。")
    seen, focused = set(), []
    groups = {r["id"]: r for r in report["regions"]}
    incomplete = False
    for group in detail["details"]:
        if not isinstance(group, dict) or not isinstance(group.get("region_id"), str):
            incomplete = True
            continue
        view_id, rows = group["region_id"], group.get("fields")
        if view_id not in views or not isinstance(rows, list) or len(rows) > 512:
            incomplete = True
            continue
        seen.add(view_id)
        rid = view_id if view_id in groups else view_id.rsplit("_detail_", 1)[0]
        if rid not in groups and re.fullmatch(r"additional_text_[0-9]+", rid):
            if not rows and not group.get("tables"):
                continue
            try:
                label = hud_discovery._text(group, "label") or "Interface text"
                zh = hud_discovery._text(group, "label_zh")
            except GeminiError:
                incomplete = True
                continue
            groups[rid] = {"id": rid, "label": label, "bbox_xyxy": views[view_id]}
            if zh:
                groups[rid]["label_zh"] = zh
        candidates = [(row, None) for row in rows]
        tables = group.get("tables", [])
        if not isinstance(tables, list):
            incomplete, tables = True, []
        for table in tables:
            if (
                not isinstance(table, dict)
                or not isinstance(table.get("id"), str)
                or not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", table["id"])
                or not isinstance(table.get("cells"), list)
                or len(table["cells"]) > 512
            ):
                incomplete = True
                continue
            header = {k: table[k] for k in ("key", "label", "label_zh", "field_type", "unit") if k in table}
            for cell in table["cells"]:
                if not isinstance(cell, dict):
                    incomplete = True
                    continue
                candidates.append(({**header, **cell, "status": "observed"}, table["id"]))
        for row, table_id in candidates:
            try:
                field = _place_field(row, rid, views[view_id], size)
            except GeminiError:
                incomplete = True
                continue
            if not any(_same_readout(field, other) for other in focused):
                if table_id:
                    field["_table"] = re.sub(r"_(?:part_|pane_|detail_)?[0-9]+$", "", table_id)
                focused.append(field)
    new_fields = []
    additional = detail.get("additional_regions")
    if not isinstance(additional, list):
        incomplete, additional = True, []
    for item in additional:
        if not isinstance(item, dict) or not isinstance(item.get("fields"), list) or len(item["fields"]) > 512:
            incomplete = True
            continue
        try:
            shell = hud_discovery.normalize(
                {"screen_type": report["screen_type"], "regions": [{**item, "fields": []}]}, size
            )
        except GeminiError:
            incomplete = True
            continue
        region = shell["regions"][0]
        rid = region["id"]
        if rid in groups and _overlap(groups[rid]["bbox_xyxy"], region["bbox_xyxy"]) < 0.25:
            suffix = 2
            while f"{rid[:44]}_{suffix}" in groups:
                suffix += 1
            region["id"] = f"{rid[:44]}_{suffix}"
        if len(groups) >= 128 and region["id"] not in groups:
            incomplete = True
            continue
        groups.setdefault(region["id"], region)
        for row in item["fields"]:
            try:
                new_fields.append(hud_discovery.read_field(row, region["id"], size))
            except GeminiError:
                incomplete = True
    # Prefer the localized crop over a wider view, including when the old name was a synonym.
    _position_owners(focused)
    bind_indexed_rows([*focused, *new_fields, *report["fields"]])
    fields = list(focused[:512])
    if len(focused) > 512:
        incomplete = True
    detail_by_literal = defaultdict(list)
    for field in fields:
        detail_by_literal[field["region_id"], field["raw_text"]].append(field)
    original_counts = Counter((f["region_id"], f["raw_text"]) for f in report["fields"])
    remaining = {k: list(v) for k, v in detail_by_literal.items()}
    for field in [*new_fields, *report["fields"]]:
        literal = field["region_id"], field["raw_text"]
        matches = detail_by_literal[literal]
        same = (
            literal[1] and original_counts[literal] == 1 and len(matches) == 1 and _same_unique(field, matches[0])
        )
        if literal[1] and matches and original_counts[literal] == len(matches) and remaining.get(literal):
            idx = _repeated_match(field, remaining[literal], groups[field["region_id"]]["bbox_xyxy"])
            if idx is not None:
                remaining[literal].pop(idx)
                same = True
        kind = _gauge_kind(field)
        if kind and not same:
            peers = [
                f
                for f in focused
                if f["region_id"] == field["region_id"]
                and _gauge_kind(f) == kind
                and f.get("owner") == field.get("owner")
            ]
            if len(peers) == 1 and peers[0]["raw_text"].replace(" ", "") != field["raw_text"].replace(" ", ""):
                # Incompatible transcriptions of one gauge do not establish an exact fraction.
                peers[0].update(status="unreadable", raw_text="", value=None)
                same = True
        if not same and not any(_same_readout(field, new) for new in fields):
            if len(fields) == 512:
                incomplete = True
                break
            fields.append(field)
    report.update(fields=fields, regions=list(groups.values()))
    return partial(report) if incomplete or set(views) != seen else report
