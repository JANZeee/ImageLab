"""Plan semantic HUD values. Legacy case utilities describe the old composited panels."""

import json
import re
from collections import Counter
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from . import gemini
from .hud_reader import _REGIONS, _image_part
from .model_policy import vision_model


_PALETTES = {"neutral": ("#202326", "#eeeeef"), "ice": ("#12232e", "#a6dff1"),
             "amber": ("#271f1b", "#ffca6b"), "arcade": ("#262137", "#cfc3ff")}
_FIELD = {"key": {"type": "string"}, "text": {"type": "string"},
          "region": {"type": "string", "enum": list(_REGIONS)}}
_SCHEMA = {"type": "object", "required": ["mode", "fields"], "properties": {
    "mode": {"type": "string", "enum": ["hidden", "visual_only", "text"]},
    "fields": {"type": "array", "maxItems": 8, "items": {"type": "object", "properties": _FIELD,
                                                        "required": list(_FIELD)}}}}
_PROMPT = """Plan screen-space HUD text for ONE frame of the game described below. Choose fields from
the scene and the user's intent. Invent meaningful snake_case keys for new game mechanics. Do not use
a fixed game-specific checklist. A HUD-free request must return mode hidden and zero fields. Screens
with no appropriate text or with icon-only HUD use visual_only and zero fields. For ordinary gameplay
choose a compact set of plausible native readouts, prioritizing every explicitly requested field.
For each, specify the intended readout (1–32 printable characters). Preserve requested digits,
signs, units, language and spatial instructions. When values are unspecified choose coherent
synthetic game state. Use the supplied reference as layout/style guidance only.
Do not copy example game-state values from references. Pick a 3x3 viewport region and keep at most
three readouts per region. Order entries top to bottom within a region. Use distinct keys for distinct
owners/instances. Omit graphical gauges, minimaps, reticles and world-anchored markers from this text
layer. Do not fabricate a numerical value for an icon or unnumbered gauge. A limit of eight text
fields applies. The image model will draw all native widgets as part of the original screenshot.
These fields describe intended game state. Visible labels will be read independently from the result.
Return JSON only."""


def prepare(brief, key, *, reference=None, memory=None, ratio, page=None):
    prompt = _PROMPT + "\nAspect ratio: " + ratio + "\nScene brief:\n" + brief
    if page and page["page_type"] not in ("gameplay", "unknown"):
        prompt += ("\nThis is a " + page["page_type"] + " interface, not an in-play camera. "
                   "Plan native menu controls, captions and row values in their proper owner hierarchy. "
                   "When applicable consider: " + ", ".join(page["fields"]) + ".")
    if memory:
        prompt += "\nCompatible HUD layout observations:\n" + json.dumps(memory.get("anchors", []))
    parts = [{"type": "text", "text": prompt}]
    if reference:
        with Image.open(BytesIO(reference)) as image:
            parts.append(_image_part(image.convert("RGB"), (960, 640)))
    model = vision_model("planner")
    response = gemini.interact(api_key=key, model=model, parts=parts, response_format={
        "type": "text", "mime_type": "application/json", "schema": _SCHEMA})
    try:
        raw = json.loads("".join(b["text"] for b in response if b["type"] == "text"))
        fields, mode = raw["fields"], raw["mode"]
        if (mode not in ("hidden","text","visual_only") or not isinstance(fields,list)
                or len(fields)>8 or bool(fields)!=(mode=="text")):
            raise ValueError("Invalid HUD plan")
        names = set()
        for item in fields:
            name, text, region = item["key"], item["text"], item["region"]
            if (not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", name) or name in names or region not in _REGIONS
                    or not isinstance(text,str) or not 0 < len(text) <= 32 or not text.isprintable() or text.strip()!=text):
                raise ValueError("Invalid HUD readout")
            names.add(name)
        return {"mode":mode, "model":model, "fields":[{k:f[k] for k in _FIELD} for f in fields]}
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        raise gemini.GeminiError("HUD 规划未返回可绘制的字段和布局，请重试生成。") from exc


def freeze(raw, model):
    mode, palette, fields = raw["mode"], raw["palette"], raw["fields"]
    if (mode not in ("hidden", "visual_only", "text") or palette not in _PALETTES or not isinstance(fields, list)
            or len(fields) > 8 or bool(fields) != (mode == "text")):
        raise ValueError("Invalid HUD plan")
    counts = Counter(f["region"] for f in fields)
    if any(region not in _REGIONS or count > 3 for region, count in counts.items()):
        raise ValueError("Invalid HUD placement")
    slots = Counter()
    seen, rows = set(), []
    for f in fields:
        key, text, caption, region = (f[k] for k in ("key", "text", "caption", "region"))
        if (not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", key) or key in seen or not isinstance(text, str)
                or not 0 < len(text) <= 32 or not text.isprintable() or text.strip() != text
                or not isinstance(caption, str) or len(caption) > 24 or (caption and not caption.isprintable())):
            raise ValueError("Invalid HUD text")
        seen.add(key)
        y, x = region.split("_")
        width, height, gap = 168, 69, 6
        left = {"left": 18, "center": (1000-width)//2, "right": 982-width}[x]
        stack = counts[region]*(height+gap)-gap
        top = {"top": 23, "middle": (1000-stack)//2, "bottom": 977-stack}[y] + slots[region]*(height+gap)
        slots[region] += 1
        rows.append({"key": key, "text": text, "caption": caption, "region": region,
                     "panel_xyxy_1000": [left, top, left+width, top+height]})
    result = {"schema_version": 1, "model": model, "mode": mode, "palette": palette, "fields": rows}
    if "world_brief" in raw:
        brief = raw["world_brief"]
        if not isinstance(brief, str) or not brief.strip() or len(brief) > 12000:
            raise ValueError("Invalid scene-layer prompt")
        result["world_brief"] = brief.strip()
    return result


def drawing_instructions(plan):
    if plan["mode"] == "hidden":
        return "The requested frame has HUD disabled. Keep the entire frame free of screen-space UI."
    if not plan["fields"]:
        return ""
    layout = [{"field": f["key"], "panel_xyxy_1000": f["panel_xyxy_1000"]} for f in plan["fields"]]
    return ("A separate compositor will draw these complete HUD widgets AFTER your image. Render continuous "
            "playable scenery underneath all these locations. Do not draw empty boxes, neon frames, placeholder "
            "panels, or any backing for these widgets. Do not draw their fields, captions, values or duplicate "
            "instruments anywhere else. Render requested graphical HUD (e.g. minimap) outside those rectangles. "
            "The boxes are left, top, right, bottom in 0..1000. Layout: " + json.dumps(layout))


def _font(text, size, *, bold):
    families = ["segoeuib.ttf", "DejaVuSans-Bold.ttf"] if bold else ["segoeui.ttf", "DejaVuSans.ttf"]
    if not text.isascii():
        families = (["msyhbd.ttc", "NotoSansCJK-Bold.ttc"] if bold else
                    ["msyh.ttc", "NotoSansCJK-Regular.ttc"]) + families
    for name in [*families, None]:
        try:
            font = ImageFont.truetype(name, size) if name else ImageFont.load_default(size=size)
        except OSError:
            continue
        if not text.isascii():
            missing = bytes(font.getmask("\uFFFF"))
            if any(bytes(font.getmask(c)) == missing for c in set(text) if not c.isascii() and not c.isspace()):
                continue
        return font
    raise ValueError("当前字体无法显示计划中的 HUD 字符。")


def _text(draw, text, box, color, *, bold):
    l, t, r, b = box
    size = max(1, b-t)
    font = _font(text, size, bold=bold)
    a, c, d, e = font.getbbox(text)
    scale = min((r-l)/max(1, d-a), (b-t)/max(1, e-c), 1)
    font = _font(text, max(1, int(size*scale)), bold=bold)
    a, c, d, e = font.getbbox(text)
    mask = Image.new("L", (max(1,d-a), max(1,e-c)))
    ImageDraw.Draw(mask).text((-a, -c), text, font=font, fill=255)
    ink = mask.getbbox()
    if not ink:
        raise ValueError("HUD 字体无法显示计划中的文字。")
    y = t + max(0, (b-t-mask.height)//2)
    draw.bitmap((l, y), mask, fill=color)
    return [l+ink[0], y+ink[1], l+ink[2], y+ink[3]]


def panel_box(field, size):
    w, h = size
    return [round(v*n/1000) for v, n in zip(field["panel_xyxy_1000"], (w,h,w,h), strict=True)]


def render(image_bytes, plan):
    """Return actual ink extents in half-open, final-frame pixel coordinates."""
    if not plan["fields"]:
        return image_bytes, []
    with Image.open(BytesIO(image_bytes)) as image:
        canvas = image.convert("RGB")
    draw = ImageDraw.Draw(canvas)
    background, accent = _PALETTES[plan["palette"]]
    labels = []
    for f in plan["fields"]:
        l, t, r, b = panel_box(f, canvas.size)
        pad = max(1, (b-t)//10)
        draw.rectangle((l,t,r-1,b-1), fill=background)
        top = t+pad
        if f["caption"]:
            split = t + (b-t)*37//100
            _text(draw, f["caption"], (l+pad,top,r-pad,split), accent, bold=False)
            top = split
        box = _text(draw, f["text"], (l+pad,top,r-pad,b-pad), "#ffffff", bold=True)
        labels.append({"id": "hud-"+f["key"], "category": "hud_"+f["key"], "bbox_xyxy": box,
                       "source": "hud_renderer", "attributes": {"field": f["key"], "label": f["text"],
                       "caption": f["caption"], "region": f["region"]}})
    out = BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue(), labels
