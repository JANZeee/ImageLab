"""Gemini proposals in the displayed frame's half-open pixel coordinates."""

import json
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageOps

from . import gemini
from .catalog import MAX_PIXELS
from .images import INPUT_FORMATS
from .model_policy import gemini_key, vision_model, provider_for
from .removal import _dilate, _png


def _object(properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


_BOX = {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 1000},
        "minItems": 4, "maxItems": 4}
# Keep the provider's variable-length grammar small. Named axes bind each vertex
# independently, so one omitted integer cannot shift the rest of a contour.
_VERTEX = _object({"x": {"type": "integer"}, "y": {"type": "integer"}})
_MASK = _object({"label": {"type": "string", "enum": ["selected_person", "its_cast_shadow"]},
                 "box_2d": _BOX, "outline_xy": {"type": "array", "items": _VERTEX}})
_SELECTION = _object({
    "subject_status": {"type": "string", "enum": ["selected", "no_person", "ambiguous"]},
    "shadow_status": {"type": "string", "enum": ["clear", "none", "ambiguous"]},
    "masks": {"type": "array", "items": _MASK, "maxItems": 2},
})
_PEOPLE = _object({"people": {"type": "array", "items": _object({
    "label": {"type": "string", "enum": ["person"]}, "box_2d": _BOX,
})}})


def displayed_frame(raw):
    try:
        with Image.open(BytesIO(raw), formats=list(INPUT_FORMATS)) as source:
            if source.width * source.height > MAX_PIXELS or getattr(source, "is_animated", False):
                raise ValueError("人物定位需要 1600 万像素以内的单帧截图。")
            frame = ImageOps.exif_transpose(source)
            if "A" in frame.getbands() or "transparency" in frame.info:
                rgba = frame.convert("RGBA")
                frame = Image.new("RGB", rgba.size, (114, 114, 114))
                frame.paste(rgba, mask=rgba.getchannel("A"))
            return frame.convert("RGB")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("无法读取截图。请使用有效的 PNG、JPEG 或 WebP。") from exc


def _ask(image, model, prompt, schema):
    key = gemini_key()
    if not key:
        raise gemini.GeminiError("人物定位需要配置 Gemini API Key。")
    blocks = gemini.interact(
        api_key=key, model=model,
        parts=[{"type": "text", "text": prompt}, gemini.image_part(_png(image), "image/png")],
        response_format={"type": "text", "mime_type": "application/json", "schema": schema},
    )
    texts = [part.get("text") for part in blocks if part.get("type") == "text"]
    try:
        result = json.loads("".join(texts))
    except (TypeError, ValueError, RecursionError) as exc:
        raise gemini.GeminiError("Gemini 未返回有效的人物定位 JSON。") from exc
    if not isinstance(result, dict) or result.keys() != schema["properties"].keys():
        raise gemini.GeminiError("Gemini 人物定位结果的字段无效。")
    return result


def _pixel_box(box, size):
    if not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box):
        raise gemini.GeminiError("Gemini 人物定位框需要四个归一化整数。")
    top, left, bottom, right = box
    if not (0 <= left < right <= 1000 and 0 <= top < bottom <= 1000):
        raise gemini.GeminiError("Gemini 人物定位框越界或为空。")
    width, height = size
    return [left * width // 1000, top * height // 1000,
            (right * width + 999) // 1000, (bottom * height + 999) // 1000]


def detect_people(raw: bytes, *, model: str) -> list[dict]:
    image = displayed_frame(raw)
    result = _ask(image, model,
                  "Detect each distinct visible person or human game character in the scene once. "
                  "Exclude HUD portraits, shadows, reflections and posters. Return tight boxes around "
                  "visible bodies in box_2d [ymin,xmin,ymax,xmax], normalized from 0 to 1000. "
                  "Return an empty people array if none are visible.", _PEOPLE)
    if not isinstance(result["people"], list):
        raise gemini.GeminiError("Gemini 人物检测结果需要列表。")
    objects = []
    seen = set()
    for item in result["people"]:
        if not isinstance(item, dict) or item.keys() != {"label", "box_2d"} or item["label"] != "person":
            raise gemini.GeminiError("Gemini 人物检测结果的类别或字段无效。")
        box = _pixel_box(item["box_2d"], image.size)
        if tuple(box) in seen:
            raise gemini.GeminiError("Gemini 返回了重复的人物框。")
        seen.add(tuple(box))
        objects.append({"category": "people", "bbox_xyxy": box})
    return objects


def _placed_mask(item, size):
    outline = item.get("outline_xy")
    if not isinstance(outline, list) or not 3 <= len(outline) <= 4096:
        raise gemini.GeminiError("Gemini 分割轮廓缺少有效的顶点列表。")
    w, h = size
    points = []
    for vertex in outline:
        if (not isinstance(vertex, dict) or vertex.keys() != {"x", "y"}
                or any(type(v) is not int or not 0 <= v <= 1000 for v in vertex.values())):
            raise gemini.GeminiError("Gemini 分割轮廓包含无效或越界的坐标。")
        points.append((min(w - 1, vertex["x"] * w // 1000), min(h - 1, vertex["y"] * h // 1000)))
    area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]))
    if area == 0:
        raise gemini.GeminiError("Gemini 分割轮廓没有可用面积。")
    mask = Image.new("L", size)
    ImageDraw.Draw(mask).polygon(points, fill=255)
    if not mask.getbbox() or mask.getextrema()[0] == 255:
        raise gemini.GeminiError("Gemini 分割掩膜为空或覆盖了整幅图。")
    return mask


def segment_person(image, point, *, instruction=""):
    width, height = image.size
    x, y = point
    model = vision_model("planner")
    prompt = (
        f"The user clicked pixel (x={x}, y={y}) on this {width} by {height} frame, origin top left. "
        f"The pixel center in 0..1000 coordinates is (x={(x + 0.5) * 1000 / width:.3f}, "
        f"y={(y + 0.5) * 1000 / height:.3f}). Segment exactly the visible body of the person "
        "under that pixel. If the click misses or the person's identity is ambiguous, return "
        "no masks and the corresponding subject_status. Exclude neighboring people, HUD and background. "
        "Only if this person's own cast shadow is clearly identifiable, return it separately "
        "and set shadow_status to clear. Omit ambiguous shadows, other people's shadows, and dark ground. "
        "For each mask report a tight box_2d [ymin,xmin,ymax,xmax] in 0..1000 coordinates. "
        "Trace the visible silhouette clockwise in outline_xy with a list of vertices, "
        'each {"x": integer, "y": integer} in FULL IMAGE coordinates. Normalize x '
        "to 0..1000 from the left and y to 0..1000 from the top. Follow the actual head, shoulders, "
        "arms, hands, outer and inner edges of "
        "the legs and shoes. Use as many vertices as needed for accurate bends, typically 25 to 60. "
        "A bounding rectangle does not describe a person's silhouette."
    )
    if instruction:
        guide = image.copy()
        draw = ImageDraw.Draw(guide)
        radius = max(4, round(min(image.size) * 0.012))
        bounds = (x - radius, y - radius, x + radius, y + radius)
        draw.ellipse(bounds, outline="black", width=max(2, radius // 3))
        draw.ellipse(bounds, outline="#ff00ff", width=max(1, radius // 6))
        prompt += (
            "\nA hollow magenta ring marks the click. Its center is the selected pixel. Ignore the ring "
            "when tracing the outline. Use the operator's edit intent to resolve the visible extent of the clicked subject. "
            "Include the contiguous silhouette of worn or carried items requested for removal, "
            "including slender protruding parts. Trace around adjacent people and interface elements. "
            "On-screen text and markers are overlays even if they overlap the target. "
            "Keep the coordinates anchored to the displayed source and the clicked subject. "
            "Operator intent: " + json.dumps(instruction, ensure_ascii=False)
        )
    result = _ask(guide if instruction else image, model, prompt, _SELECTION)
    if result["subject_status"] != "selected":
        raise gemini.GeminiError("未能确定点选的人物，请重新点选或手工绘制掩膜。")
    status, items = result["shadow_status"], result["masks"]
    if status not in ("clear", "none", "ambiguous") or not isinstance(items, list) or not 1 <= len(items) <= 2:
        raise gemini.GeminiError("Gemini 分割结果的投影状态或掩膜数量无效。")
    layers = {}
    for item in items:
        if not isinstance(item, dict) or item.keys() - _MASK["properties"].keys():
            raise gemini.GeminiError("Gemini 分割结果缺少有效的掩膜字段。")
        label = item.get("label")
        if label not in ("selected_person", "its_cast_shadow") or label in layers:
            raise gemini.GeminiError("Gemini 分割结果的人物或投影身份不明确。")
        layers[label] = item
    if "selected_person" not in layers:
        raise gemini.GeminiError("Gemini 未返回所选人物的掩膜。")
    body = layers["selected_person"]
    box = _pixel_box(body.get("box_2d"), image.size)
    if not (box[0] <= x < box[2] and box[1] <= y < box[3]):
        raise gemini.GeminiError("Gemini 人物框未包含点选像素，请重新点选或手工绘制掩膜。")
    subject_method = "gemini_normalized_polygon"
    try:
        subject = _placed_mask(body, image.size)
        if not subject.getpixel(point):
            raise gemini.GeminiError("人物轮廓未包含点选像素。")
    except gemini.GeminiError:
        if box == [0, 0, width, height]:
            raise gemini.GeminiError("Gemini 未返回可用的人物轮廓或局部选框。") from None
        subject = Image.new("L", image.size)
        subject.paste(255, tuple(box))
        subject_method = "gemini_coarse_box"
    shadow = Image.new("L", image.size)
    decision = status
    if status == "clear":
        decision = "ambiguous_geometry"
        item = layers.get("its_cast_shadow")
        if item is not None and subject_method == "gemini_normalized_polygon":
            try:
                _pixel_box(item.get("box_2d"), image.size)
                candidate = ImageChops.subtract(_placed_mask(item, image.size), subject)
            except gemini.GeminiError:
                decision = "invalid_shadow_outline"
            else:
                left, top, right, bottom = subject.getbbox()
                tolerance = max(2, round(max(right - left, bottom - top) * .05))
                if (ImageChops.multiply(candidate, _dilate(subject, tolerance)).getbbox()
                        and ImageChops.lighter(subject, candidate).getextrema()[0] == 0):
                    shadow, decision = candidate, "clear"
    return subject, shadow, {
        "provider": provider_for(model), "subject_model": model, "subject_method": subject_method,
        "needs_manual_refinement": subject_method == "gemini_coarse_box",
        "shadow_method": "gemini_normalized_polygon",
        "shadow_details": {"model": model, "reported_status": status, "decision": decision},
    }
