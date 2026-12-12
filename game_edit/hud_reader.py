"""Extract visible interface values and their locations from the final frame."""

import json
import re
import unicodedata
from io import BytesIO

from PIL import Image

from . import gemini, hud_binding, hud_detail, hud_discovery, hud_ocr
from .gemini_people import displayed_frame
from .hud_discovery import panel_outline as _panel_outline

HUD_READER_REVISION = 12
HUD_LOCALIZATION_REVISION = 3
ADAPTIVE_FIELD_TYPES = hud_discovery.ADAPTIVE_FIELD_TYPES
adaptive_value = hud_discovery.adaptive_value

# Historical readout keys and parsers are used by review and archived receipts.
# The live discovery schema accepts arbitrary screen-specific fields.
CORE_FIELDS = ("round_timer", "score_left", "score_right", "active_weapon", "money",
               "health", "armor", "ammo_clip", "ammo_reserve")
_COMMON_COMPONENTS = ("minimap", "compass", "crosshair", "health_bar", "squad_roster")
_COMPONENT_FIELDS = (*_COMMON_COMPONENTS, "heat_indicator", "nitro_gauge")
_SURVEY_FIELDS = ("round_number", "map_location", "alive_total", "local_kills", *_COMMON_COMPONENTS)
RACING_FIELDS = ("race_position", "lap", "race_timer", "race_speed", "speed_unit", "drift_bonus",
                 "rival_distance", "pursuit_status", "pursuit_objective", "heat_indicator", "nitro_gauge")
MARKER_FIELDS = ("rival_distance", "drift_bonus")
_EXTRA_FIELDS = ("player_score", "player_kills", "player_deaths", "player_assists", "map_location",
                 "round_number", "alive_left", "alive_right", "team_name_left", "team_name_right",
                 "alive_total", "local_kills", "squad_member", *_COMMON_COMPONENTS, *RACING_FIELDS)
_TEXT_FIELDS = {"active_weapon", "map_location", "team_name_left", "team_name_right", "squad_member",
                "speed_unit", "rival_distance", "pursuit_status", "pursuit_objective"}
_PLAYER_FIELDS = {"player_score", "player_kills", "player_deaths", "player_assists"}
_UNITS = {"round_timer": "s", "score_left": "points", "score_right": "points",
          "player_score": "points", "money": "game_currency", "ammo_clip": "rounds", "ammo_reserve": "rounds",
          "alive_total": "players", "local_kills": "kills", "race_timer": "s", "drift_bonus": "points"}
_REGIONS = tuple(f"{y}_{x}" for y in ("top", "middle", "bottom") for x in ("left", "center", "right"))


def _enum(values):
    return {"type": "string", "enum": list(values)}


_PROPERTIES = {
    "key": _enum((*CORE_FIELDS, *_EXTRA_FIELDS)),
    "status": _enum(("observed", "unreadable", "not_visible")),
    "raw_text": {"type": "string"},
    "region": _enum((*_REGIONS, "none")),
    "evidence_type": _enum(("text", "icon", "none")),
    "icon_label": {"type": "string"},
    "owner": {"type": "string"},
}

_RACE_SURVEY = (*RACING_FIELDS, "minimap")


def racing_context(case):
    origin = case.get("generation") or case.get("generation_origin") or {}
    text = " ".join(str(v or "") for v in (origin.get("prompt"), case.get("title"), case.get("instruction")))
    return bool(re.search(r"极品飞车|極速快感|狂野飙车|狂野飆車|赛车|賽車|马里奥赛车|极限竞速|"
                          r"\b(?:need for speed|nfs|asphalt|supertuxkart|mario kart|forza|gran turismo|"
                          r"trackmania|racing|race car|rally race|kart race)\b", text, re.IGNORECASE))


def _image_part(image, limit, *, magnify=False):
    if magnify:
        scale = min(2, limit[0] / image.width, limit[1] / image.height)
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        image = image.resize(size, Image.Resampling.LANCZOS)
    else:
        image.thumbnail(limit, Image.Resampling.LANCZOS)
    out = BytesIO()
    image.save(out, format="PNG")
    return gemini.image_part(out.getvalue(), "image/png")


def _number(key, text):
    text = unicodedata.normalize("NFKC", text).strip()
    if key in ("round_timer", "race_timer"):
        clock = re.fullmatch(r"([0-9]{1,3}):([0-5][0-9])(?::([0-5][0-9]))?(?:\.([0-9]{1,3}))?", text)
        if clock:
            value = 60 * int(clock[1]) + int(clock[2])
            if clock[3] is not None:
                value = 60 * value + int(clock[3])
            return float(f"{value}.{clock[4]}") if clock[4] else value
        seconds = re.fullmatch(r"([0-9]{1,3})(?:\s*(?:s|sec|秒))?", text, re.IGNORECASE)
        return int(seconds[1]) if seconds else None
    if key in ("lap", "race_position") and "/" in text:
        pair = re.fullmatch(r"([0-9]{1,3})\s*/\s*([0-9]{1,3})", text)
        return int(pair[1]) if pair and 0 < int(pair[1]) <= int(pair[2]) else None
    if key == "drift_bonus":
        text = text.removeprefix("+")
    if key == "money":
        text = re.sub(r"^[$€£¥₽]\s*|\s*[$€£¥₽]$", "", text)
    if key == "round_number":
        text = re.sub(r"^(?:round\s*|第\s*)([0-9]+)(?:\s*回合)?$", r"\1", text, flags=re.IGNORECASE)
    if key in ("alive_total", "local_kills"):
        caption = "alive|存活|剩余人数" if key == "alive_total" else "kills?|击杀"
        text = re.sub(rf"^(?:{caption})\s*[:：]?\s*|\s*(?:{caption})$", "", text, flags=re.IGNORECASE)
    if re.fullmatch(r"(?:[0-9]{1,9}|[0-9]{1,3}(?:,[0-9]{3}){1,2})", text):
        return int(text.replace(",", ""))
    return None


def _normalize(result, image_size=None, *, racing=False, extra_keys=()):
    if not isinstance(result, dict) or not isinstance(rows := result.get("readings"), list) or len(rows) > 128:
        raise gemini.GeminiError("HUD 读数响应格式无效。")
    labels = {}
    for item in rows:
        if not isinstance(item, dict) or item.keys() - {"box_2d", "panel_outline_yx"} != _PROPERTIES.keys():
            raise gemini.GeminiError("HUD 读数字段不完整。")
        for name, spec in _PROPERTIES.items():
            val = item[name]
            if (not isinstance(val, str) or len(val) > 160 or any(ord(c) < 32 for c in val)
                    or ("enum" in spec and val not in spec["enum"] and not (name == "key" and val in extra_keys))):
                raise gemini.GeminiError("HUD 读数包含无效字段值。")
        key, status = item["key"], item["status"]
        if racing and key not in _RACE_SURVEY and key not in extra_keys:
            raise gemini.GeminiError("赛车 HUD 返回了未知字段。")
        owner = item["owner"].strip() if key in (*_PLAYER_FIELDS, *MARKER_FIELDS, "squad_member") else ""
        if key in MARKER_FIELDS and owner and not re.fullmatch(r"marker_[1-9][0-9]?", owner):
            raise gemini.GeminiError("赛车 HUD 实例标识无效。")
        if key == "squad_member" and not re.fullmatch(r"roster_row_[1-9][0-9]?", owner):
            raise gemini.GeminiError("队伍名字缺少有效的列表行号。")
        if (key, owner) in labels or (key in _PLAYER_FIELDS and not owner):
            raise gemini.GeminiError("HUD 读数重复或缺少对应玩家。")
        raw = item["raw_text"].strip()
        region = None if item["region"] == "none" else item["region"]
        evidence = None if item["evidence_type"] == "none" else item["evidence_type"]
        value = None
        if status == "not_visible":
            raw, evidence, region = "", None, None
        elif status == "observed":
            if key in _COMPONENT_FIELDS:
                value = True if evidence == "icon" and not raw else None
            elif evidence == "text":
                value = (raw or None) if key in _TEXT_FIELDS or key in extra_keys else _number(key, raw)
            elif evidence == "icon" and key == "active_weapon" and not raw:
                value = item["icon_label"].strip() or None
            if value is None or region is None:
                status, value = "unreadable", None
        label = {"key": key, "status": status, "raw_text": raw, "value": value,
                 "unit": _UNITS.get(key), "region": region, "evidence_type": evidence}
        if key in extra_keys:
            label["field_type"] = "native_text"
        box = item.get("box_2d")
        if (image_size and status in {"observed", "unreadable"} and evidence in {"text", "icon"}
                and isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box)):
            t, l, b, r = box
            if 0 <= l < r <= 1000 and 0 <= t < b <= 1000:
                w, h = image_size
                label["bbox_xyxy"] = [l*w//1000, t*h//1000, (r*w+999)//1000, (b*h+999)//1000]
                outline = _panel_outline(item.get("panel_outline_yx"), image_size, label["bbox_xyxy"])
                if outline:
                    label["panel_outline_xy"] = outline
        if owner:
            label["owner"] = owner
        labels[key, owner] = label
    if racing:
        if not set(_RACE_SURVEY).issubset({k for k, _ in labels}):
            raise gemini.GeminiError("赛车 HUD 读数缺少必查项目，请重试。")
        return [item for item in labels.values() if item["status"] != "not_visible"]
    if any((key, "") not in labels for key in (*CORE_FIELDS, *_SURVEY_FIELDS)):
        raise gemini.GeminiError("HUD 读数缺少必查项目，请重试。")
    core = [labels.pop((key, "")) for key in CORE_FIELDS]
    return core + [item for item in labels.values() if item["status"] != "not_visible"]


def _ask(api_key, model, parts, schema):
    blocks = gemini.interact(api_key=api_key, model=model, parts=parts,
                             response_format={"type": "text", "mime_type": "application/json", "schema": schema})
    try:
        return json.loads("".join(b["text"] for b in blocks if b.get("type") == "text"))
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise gemini.GeminiError("Gemini 未返回有效的 HUD 读数 JSON。") from exc


def finalize(report, image, lines):
    """Finalize an already merged adaptive report using the same displayed frame and local OCR.

    Accepts a v12 receipt with provenance intact. This deterministic operation never calls
    the model or copies unclassified OCR text into semantic fields.
    """
    hud_detail.bind_indexed_rows(report["fields"])
    for field in report["fields"]:
        raw = field["raw_text"]
        if field["field_type"] == "ratio" and raw.endswith(("%", "％")):
            field.update(field_type="number", unit=raw[-1])
            value = adaptive_value("number", field["key"], raw, field["unit"])
            # A saved unreadable row retains its status unless independent pixel evidence
            # confirms this exact transcription at its existing location.
            matched = any(hud_ocr._nearby(field["bbox_xyxy"], b) for b in hud_ocr._matches(lines, {raw})[raw])
            if value is not None and (field["status"] == "observed" or matched):
                field.update(status="observed", value=value)
    hud_ocr.refine_boxes(image, report, lines=lines)
    hud_ocr.refine_status_strip(image, report)
    hud_binding.prepare(report)
    report["fields"] = hud_detail.deduplicate_pixels(report["fields"])
    hud_discovery.disambiguate(report["fields"])
    hud_binding.guard_unbound_siblings(report)
    hud_detail.mark_sparse_grids(report, lines)
    return report


def read_hud(raw: bytes, *, model: str, api_key: str, include_screen=False, racing=False, extra_keys=(), page=None):
    """Discover UI from the final pixels. Legacy hints never enter the request.

    With include_screen=True return the screen type, region inventory and fields.
    The default preserves the list return type used by existing readers.
    """
    if not api_key:
        raise gemini.GeminiError("读取 HUD 需要配置 Gemini API Key。")
    image = displayed_frame(raw)
    frame_part = _image_part(image.copy(), (2560, 2560))
    result = _ask(api_key, model, [{"type": "text", "text": hud_discovery.PROMPT}, frame_part], hud_discovery.SCHEMA)
    report = hud_discovery.normalize(result, image.size, assign_owners=False)
    lines = hud_ocr.evidence(image, report["fields"]) if report["regions"] else []
    views = hud_detail.choose_views(report, result["regions"], image.size, lines)
    if views:
        from . import page_plan
        prompt = hud_discovery.PROMPT + "\n\n" + hud_detail.DETAIL_PROMPT + "\n" + hud_ocr.hints(lines, image.size)
        guidance = page_plan.reader_guidance(page)
        if guidance:
            prompt += "\n" + guidance
        parts = [{"type": "text", "text": prompt}, frame_part]
        for rid, box in views.items():
            parts.extend([{"type": "text", "text": f"Magnified region_id: {rid}. Coordinates local to this crop."},
                          _image_part(image.crop(box), (1700, 1400), magnify=True)])
        try:
            detail = _ask(api_key, model, parts, hud_discovery.DETAIL_SCHEMA)
            report = hud_detail.merge(report, detail, views, image.size)
        except gemini.GeminiError:
            hud_detail.partial(report)
    finalize(report, image, lines)
    hud_binding.resolve(report, image, model=model, api_key=api_key)
    return report if include_screen else report["fields"]
