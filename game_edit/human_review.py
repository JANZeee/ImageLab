"""Optional, per-frame human adjudication of saved boxes and HUD readings."""

import json
import re
from datetime import UTC, datetime

from PIL import Image

from . import hud_annotations, hud_discovery, hud_reader
from .catalog import RevisionConflict, _display_size, _image_fact, digest
from .layout import _render_lock
from .workflow import write_json


_CONFLICT = "成图、源标签或审核版本已更新，请重新加载后保存。"
_CASE_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")
_OBJECT_EDITS = {"category", "bbox_xyxy", "attributes", "owner_id"}
_HUD_EDITS = {"key", "owner", "unit", "value", "raw_text", "status", "region", "evidence_type"}
_HUD_KEY = re.compile(r"[a-z][a-z0-9_]{0,47}")


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _path(catalog, cid):
    if not isinstance(cid, str) or not _CASE_ID.fullmatch(cid):
        raise ValueError("审核案例 ID 无效。")
    return catalog.runs / "human-review" / cid


def saved_ids(catalog):
    root = catalog.runs / "human-review"
    return sorted(p.name for p in root.glob("*") if p.is_dir() and _CASE_ID.fullmatch(p.name) and _latest(p))


def _latest(directory):
    return max(directory.glob("v????????????.json"), default=None)


def _rows(case):
    rows = []
    for obj in case.get("objects", []):
        rows.append(("object", [obj["id"]], obj))
    for field in (case.get("hud_readings") or {}).get("fields", []):
        rows.append(("hud", [field["key"], field.get("owner")], field))
    result = [{"id": kind + "-" + digest(_canonical(key)), "kind": kind,
               "source": source, "action": "keep", "value": source} for kind, key, source in rows]
    if len({row["id"] for row in result}) != len(result):
        raise ValueError("源标签包含重复标识，无法安全保存审核。")
    return result


def get_review(catalog, case_id, *, pair=None, case=None):
    directory = _path(catalog, case_id)
    pair = pair or catalog.get(case_id)
    raw = pair.asset("after").read_bytes()
    sha = digest(raw)
    if pair.data["id"] != case_id or pair.data.get("after_sha256", sha) != sha:
        raise RevisionConflict("成图文件与案例记录不一致。")
    try:
        width, height = _image_fact(raw, _display_size)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise RevisionConflict("成图无法解码，请检查案例文件。") from exc
    if (width, height) != (pair.data["width"], pair.data["height"]):
        raise RevisionConflict("成图文件与案例记录不一致。")
    if case is None:
        case = hud_annotations.with_saved(catalog, pair.data, pair)
    path = _latest(directory)
    if path and "hud_readings_error" in case:
        # A failed refresh does not supersede a human decision on the last successful read.
        previous = hud_annotations.with_saved(catalog, pair.data, pair, include_errors=False)
        case = {**case, "hud_readings": previous.get("hud_readings")}
    report = case.get("hud_readings")
    if report is not None and (report.get("case_id") != case_id or report.get("image_sha256") != sha
                               or report.get("image_size") != [width, height] or not isinstance(report.get("fields"), list)):
        raise RevisionConflict("HUD 读数与当前成图不一致。")
    labels = _rows(case)
    has_boxes = case.get("has_object_reference", case.get("ground_truth")) is True
    inputs = {"labels": [(r["id"], r["source"]) for r in labels],
              "has_object_reference": has_boxes, "has_hud_readings": report is not None,
              "label_revision": case.get("label_revision"), "annotation_source": case.get("annotation_source")}
    screen = {}
    if metadata := hud_annotations.screen_metadata(report):
        screen["hud_screen"] = metadata
        inputs.update(screen)
    view = {"case_id": case_id, "after_sha256": sha, "source_digest": digest(_canonical(inputs)), "width": width,
            "height": height, "has_object_reference": has_boxes, "has_hud_readings": report is not None,
            "status": "pending", "revision": 0, "updated_at": None, "note": "", "stale": False, "labels": labels, **screen}
    if path is None:
        return view
    record = json.loads(path.read_bytes())
    if record["case_id"] != case_id or path.stem != f"v{record['revision']:012d}":
        raise ValueError("保存的审核版本无效。")
    if record["after_sha256"] != sha or record["source_digest"] != view["source_digest"]:
        view.update(stale=True, revision=record["revision"], updated_at=record["updated_at"])
        return view
    return {**view, **record}


def with_summary(catalog, case, pair):
    if _latest(_path(catalog, case["id"])) is None:
        return case
    try:
        review = get_review(catalog, case["id"], pair=pair, case=case)
    except RevisionConflict:
        return {**case, "human_review": {"status": "pending", "stale": True}}
    return {**case, "human_review": {key: review[key] for key in ("status", "stale", "revision", "updated_at")}}


def _text(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit and value == value.strip() and value.isprintable()


def _check_object(obj, width, height):
    if not _text(obj.get("id"), 160) or not _text(obj.get("category"), 80):
        raise ValueError("对象 ID 或类别无效。")
    box = obj.get("bbox_xyxy")
    if (not isinstance(box, list) or len(box) != 4 or any(type(n) is not int for n in box) or
            not (0 <= box[0] < box[2] <= width and 0 <= box[1] < box[3] <= height)):
        raise ValueError("对象边界框必须在成图内，且面积须大于零。")
    if "attributes" in obj and (not isinstance(obj["attributes"], dict) or len(_canonical(obj["attributes"])) > 65536):
        raise ValueError("对象属性必须是有效的 JSON 对象。")
    if obj.get("owner_id") is not None and not _text(obj["owner_id"], 160):
        raise ValueError("对象所属标签无效。")


def _native_text(f):
    key = f.get("key")
    return (f.get("field_type") == "native_text" and isinstance(key, str)
            and key not in (*hud_reader.CORE_FIELDS, *hud_reader._EXTRA_FIELDS)
            and _HUD_KEY.fullmatch(key))


def _check_adaptive_hud(f, size):
    key, kind = f.get("key"), f["field_type"]
    region = f.get("region_id")
    if (not isinstance(key, str) or not _HUD_KEY.fullmatch(key) or not isinstance(region, str)
            or not _HUD_KEY.fullmatch(region) or not _text(f.get("label"), 160)
            or ("label_zh" in f and not _text(f["label_zh"], 160))
            or (f.get("owner") is not None and not _text(f["owner"], 160))
            or (f.get("unit") is not None and not _text(f["unit"], 48))):
        raise ValueError("HUD 字段标识、标签、区域、归属或单位无效。")
    if size:
        _check_object({"id": "hud", "category": key, "bbox_xyxy": f.get("bbox_xyxy")}, *size)
        for name in ("model_bbox_xyxy", "context_bbox_xyxy"):
            if name in f:
                _check_object({"id": "hud", "category": key, "bbox_xyxy": f[name]}, *size)
        if "bbox_evidence" in f:
            evidence = f["bbox_evidence"]
            if not isinstance(evidence, dict):
                raise ValueError("HUD 定位证据格式无效。")
            if "caption_bbox_xyxy" in evidence:
                _check_object({"id": "caption", "category": key, "bbox_xyxy": evidence["caption_bbox_xyxy"]}, *size)
    raw, value, status = f.get("raw_text"), f.get("value"), f.get("status")
    evidence = f.get("evidence_type")
    if status == "not_visible" and value is None and raw == "" and f.get("region") is None and evidence is None:
        return
    if (f.get("region") not in hud_reader._REGIONS or evidence not in ("text", "icon")
            or not (raw == "" or _text(raw, 160))):
        raise ValueError("HUD 的位置、原文或可见依据无效。")
    if status == "unreadable" and value is None:
        return
    if kind == "component":
        valid = value is True and evidence == "icon" and raw == ""
    else:
        expected = hud_reader.adaptive_value(kind, key, raw, f.get("unit"))
        valid = (evidence == "text" and expected is not None and type(value) is not bool
                 and value == expected)
    if key in ("ammo_clip", "ammo_reserve"):
        valid = (valid and kind == "number" and type(value) is int and value >= 0 and size
                 and hud_discovery.has_ammo_context(f, size))
    if status != "observed" or not valid:
        raise ValueError("HUD 数值与可读原文或图标证据不一致。")


def _check_hud(f, size=None):
    if not isinstance(f, dict):
        raise ValueError("HUD 字段格式无效。")
    if f.get("field_type") in hud_reader.ADAPTIVE_FIELD_TYPES:
        return _check_adaptive_hud(f, size)
    if f.get("field_type") not in (None, "native_text"):
        raise ValueError("HUD 字段类型无效。")
    key, status, value = f.get("key"), f.get("status"), f.get("value")
    if key not in (*hud_reader.CORE_FIELDS, *hud_reader._EXTRA_FIELDS) and not _native_text(f):
        raise ValueError("HUD 类别无效。")
    owner = f.get("owner")
    if key in hud_reader._PLAYER_FIELDS and not _text(owner, 160):
        raise ValueError("玩家统计缺少所属玩家。")
    if key == "squad_member" and not (isinstance(owner, str) and re.fullmatch(r"roster_row_[1-9][0-9]?", owner)):
        raise ValueError("队员标签缺少有效的名单行号。")
    if key in hud_reader.MARKER_FIELDS and owner is not None and not (
            isinstance(owner, str) and re.fullmatch(r"marker_[1-9][0-9]?", owner)):
        raise ValueError("赛车 HUD 实例标识无效。")
    if owner is not None and key not in (*hud_reader._PLAYER_FIELDS, *hud_reader.MARKER_FIELDS, "squad_member"):
        raise ValueError("这个 HUD 类别没有所属玩家。")
    if "bbox_xyxy" in f and size:
        _check_object({"id": "hud", "category": key, "bbox_xyxy": f["bbox_xyxy"]}, *size)
    region, raw, evidence = f.get("region"), f.get("raw_text"), f.get("evidence_type")
    if region not in (None, *hud_reader._REGIONS) or evidence not in (None, "text", "icon") or not (
            raw == "" or _text(raw, 160)):
        raise ValueError("HUD 位置、原文或可见依据无效。")
    if status == "not_visible" and value is None and not raw and region is None and evidence is None:
        return
    if status == "unreadable" and value is None:
        return
    if status != "observed" or region is None:
        raise ValueError("HUD 状态与读数或位置不一致。")
    if key in hud_reader._COMPONENT_FIELDS:
        valid = value is True and evidence == "icon" and raw == ""
    elif key in hud_reader._TEXT_FIELDS or _native_text(f):
        valid = _text(value, 160) and (evidence == "text" and raw == value or
                                        key == "active_weapon" and evidence == "icon" and not raw)
    else:
        numeric = type(value) is int or (key in ("round_timer", "race_timer") and type(value) is float)
        valid = numeric and evidence == "text" and hud_reader._number(key, raw) == value
    if not valid:
        raise ValueError("HUD 数值与可读原文或图标证据不一致。")


def _check_owners(objects):
    owners = {o["id"]: o.get("owner_id") for o in objects}
    for start in owners:
        seen = {start}
        current = owners[start]
        while current is not None:
            if current not in owners or current in seen:
                raise ValueError("对象关联已断开或存在循环，请检查所属对象。")
            seen.add(current)
            current = owners[current]


def _apply_rows(view, decisions, *, approving=True):
    if not isinstance(decisions, list) or len(decisions) != len(view["labels"]):
        raise ValueError("请逐项提交当前版本的全部标签。")
    indexed = {}
    for item in decisions:
        if (not isinstance(item, dict) or item.keys() - {"id", "action", "value"} or not isinstance(item.get("id"), str)
                or item["id"] in indexed or item.get("action") not in ("keep", "edit", "delete")):
            raise ValueError("标签操作无效或 ID 重复。")
        indexed[item["id"]] = item
    labels = []
    for row in view["labels"]:
        item = indexed.get(row["id"])
        if item is None:
            raise ValueError("源标签与提交项不一致。")
        source, action = row["source"], item["action"]
        value = source
        if action == "edit":
            value = item.get("value")
            mutable = _OBJECT_EDITS if row["kind"] == "object" else _HUD_EDITS
            if not isinstance(value, dict) or _canonical({k: v for k, v in value.items() if k not in mutable}) != (
                    _canonical({k: v for k, v in source.items() if k not in mutable})):
                raise ValueError("不可修改对象标识或标签来源记录。")
            if row["kind"] == "hud" and value.get("field_type") not in hud_reader.ADAPTIVE_FIELD_TYPES:
                key = value.get("key")
                if key not in (*hud_reader.CORE_FIELDS, *hud_reader._EXTRA_FIELDS) and not _native_text(value):
                    raise ValueError("HUD 类别无效。")
                unit = hud_reader._UNITS.get(key)
                if value.get("unit") not in (unit, source.get("unit")):
                    raise ValueError("HUD 单位与类别不一致。")
                value = {**value, "unit": unit}
        # A reviewer can exclude a bad source as-is, or save a partial draft.
        # An approved frame and any explicitly edited row must be exportable.
        if action == "edit" or (approving and action == "keep"):
            if row["kind"] == "object":
                _check_object(value, view["width"], view["height"])
            else:
                _check_hud(value, (view["width"], view["height"]))
        labels.append({**row, "action": action, "value": value})
    if approving:
        _check_owners([r["value"] for r in labels if r["kind"] == "object" and r["action"] != "delete"])
        hud_ids = [(r["value"]["key"], r["value"].get("owner")) for r in labels
                   if r["kind"] == "hud" and r["action"] != "delete"]
        if len(set(hud_ids)) != len(hud_ids):
            raise ValueError("同一 HUD 类别与所属玩家重复，请修改或删除冲突标签。")
    return labels


def save_review(catalog, payload):
    required = {"case_id", "after_sha256", "source_digest", "base_revision", "status", "labels"}
    if not isinstance(payload, dict) or not required <= payload.keys() <= (required | {"note"}):
        raise ValueError("审核请求缺少必要字段。")
    note = payload.get("note", "")
    if (payload["status"] not in ("pending", "approved", "rejected") or type(payload["base_revision"]) is not int or
            not isinstance(note, str) or len(note) > 1000 or any(ord(c) < 32 and c not in "\r\n\t" for c in note)):
        raise ValueError("审核状态、版本或备注无效。")
    cid = payload["case_id"]
    directory = _path(catalog, cid)
    catalog.get(cid)  # Resolve the case before creating its review directory.
    directory.mkdir(parents=True, exist_ok=True)
    with _render_lock(directory / "review.lock", _CONFLICT):
        view = get_review(catalog, cid)
        if (view["revision"] != payload["base_revision"] or view["after_sha256"] != payload["after_sha256"]
                or view["source_digest"] != payload["source_digest"]):
            raise RevisionConflict(_CONFLICT)
        labels = _apply_rows(view, payload["labels"], approving=payload["status"] == "approved")
        view.update(status=payload["status"], note=note.strip(), updated_at=datetime.now(UTC).isoformat(),
                    revision=view["revision"] + 1, stale=False, labels=labels)
        write_json(directory / f"v{view['revision']:012d}.json", view)
    return view
