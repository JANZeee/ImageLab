"""Compare the source and edited images and record visual estimates."""

import json
from hashlib import sha256
from io import BytesIO

from PIL import Image, ImageOps

from . import acceptance, scene_quality
from .edited_object_boxes import refine_insertions
from .gemini import GeminiError, image_part, interact
from .model_policy import DEFAULT_VISION_MODEL

DEFAULT_REVIEW_MODEL = DEFAULT_VISION_MODEL
VERDICTS = ("pass", "fail", "needs_review")
CHECKS = ("intent_match", "scene_preserved")
VERDICT_SCHEMA = {"type": "string", "enum": list(VERDICTS)}
ATTRIBUTES = {
    "color": {"type": "string"},
    "label": {"type": "string"},
    "hp_percent": {"type": "integer", "minimum": 0, "maximum": 100},
}
ENTITY_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "category": {"type": "string"},
        "box_2d": {
            "type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 1000},
            "minItems": 4, "maxItems": 4,
        },
        "attributes": {"type": "object", "properties": ATTRIBUTES, "additionalProperties": False},
        "owner_id": {"type": "string"},
    },
    "required": ["id", "category", "box_2d", "attributes"],
    "additionalProperties": False,
}
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "checks": {
            "type": "object",
            "properties": {name: VERDICT_SCHEMA for name in CHECKS},
            "required": list(CHECKS),
            "additionalProperties": False,
        },
        "reasons": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "annotations": {"type": "array", "items": ENTITY_SCHEMA},
    },
    "required": ["checks", "reasons", "annotations"],
    "additionalProperties": False,
}
HUD_CHECK_NAMES = ("fill_value", "hud_integrity")
HUD_REVIEW_SCHEMA = {
    **REVIEW_SCHEMA,
    "properties": {**REVIEW_SCHEMA["properties"], "hud_checks": {
        "type": "object", "properties": dict.fromkeys(HUD_CHECK_NAMES, VERDICT_SCHEMA),
        "required": list(HUD_CHECK_NAMES), "additionalProperties": False,
    }},
    "required": [*REVIEW_SCHEMA["required"], "hud_checks"],
}


def _has_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _pixel_annotations(entities: list, width: int, height: int) -> list[dict]:
    owners = {}
    annotations = []
    for item in entities:
        if not isinstance(item, dict):
            raise GeminiError("审查标注必须是对象。")
        if not _has_text(item.get("id")) or not _has_text(item.get("category")):
            raise GeminiError("审查标注缺少对象 ID 或类别。")
        if item["id"] in owners:
            raise GeminiError("审查标注的对象 ID 重复。")
        if "owner_id" in item and not _has_text(item["owner_id"]):
            raise GeminiError("审查标注的 owner_id 无效。")
        owners[item["id"]] = item.get("owner_id")

        box = item.get("box_2d")
        if not isinstance(box, list) or len(box) != 4 or any(type(n) is not int for n in box):
            raise GeminiError("审查标注的框应包含四个归一化整数。")
        top, left, bottom, right = box
        if not (0 <= left < right <= 1000 and 0 <= top < bottom <= 1000):
            raise GeminiError("审查标注的框超出最终图像或面积为零。")
        attrs = item.get("attributes")
        if not isinstance(attrs, dict) or attrs.keys() - ATTRIBUTES.keys():
            raise GeminiError("审查标注的属性无效。")
        if any(not _has_text(attrs[key]) for key in ("color", "label") if key in attrs):
            raise GeminiError("审查标注的文本属性无效。")
        if "hp_percent" in attrs:
            hp = attrs["hp_percent"]
            if type(hp) is not int or not 0 <= hp <= 100:
                raise GeminiError("审查标注的血量百分比无效。")
        if item.keys() - ENTITY_SCHEMA["properties"].keys():
            raise GeminiError("审查标注包含未知字段。")
        # Floor lower bounds and ceil upper bounds to enclose partially covered pixels.
        annotation = dict(item)
        del annotation["box_2d"]
        annotation["bbox_xyxy"] = [
            left * width // 1000, top * height // 1000,
            (right * width + 999) // 1000, (bottom * height + 999) // 1000,
        ]
        annotation["source"] = "vlm_estimate"
        annotations.append(annotation)

    for entity_id in owners:
        visited = set()
        current = entity_id
        while current is not None:
            if current in visited or current not in owners:
                raise GeminiError("审查标注的对象关联存在循环或引用了未知对象。")
            visited.add(current)
            current = owners[current]
    return annotations


def _registered_views(before, after, focus):
    """Crop both displayed frames at identical native coordinates, keeping boundary context."""
    box = focus["bbox_xyxy"]
    with Image.open(BytesIO(before)) as source, Image.open(BytesIO(after)) as edited:
        original = ImageOps.exif_transpose(source)
        final = ImageOps.exif_transpose(edited)
        if original.size != final.size:
            raise ValueError("原图和成图没有共同的局部坐标系。")
        width, height = final.size
        left, top, right, bottom = box
        if not (0 <= left < right <= width and 0 <= top < bottom <= height):
            raise ValueError("审查选区超出原图或成图。")
        pad = max(12, round(max(right - left, bottom - top) * 0.15))
        region = (max(0, left - pad), max(0, top - pad),
                  min(width, right + pad), min(height, bottom + pad))
        native_size = (region[2] - region[0], region[3] - region[1])
        scale = min(4, 1024 / max(native_size))
        is_bar = focus["kind"] in ("native_bar", "registered_bar")
        if scale >= 1 and is_bar:
            scale = int(scale)
        display_size = tuple(max(1, round(v * scale)) for v in native_size)
        parts, views = [], []
        for role, label, frame in (("before", "原图局部", original), ("after", "成图局部", final)):
            crop = frame.convert("RGBA").crop(region)
            method = Image.Resampling.NEAREST if is_bar and scale >= 1 else Image.Resampling.LANCZOS
            stream = BytesIO()
            crop.resize(display_size, method).save(stream, "PNG")
            content = stream.getvalue()
            parts.extend([{"type": "text", "text": label}, image_part(content, "image/png")])
            views.append({"role": role, "bbox_xyxy": list(region), "size": list(display_size),
                          "sha256": sha256(content).hexdigest()})
    return parts, views


def review_edit(
    before: bytes | None, before_mime: str, after_png: bytes, intent: str, *, api_key: str, model: str,
    focus: dict | None = None, scene_reference: bool = False, scene_profile: str | None = None,
    style_only: bool = False,
) -> dict:
    """Return a validated review with half-open pixel boxes on the final PNG."""
    with Image.open(BytesIO(after_png), formats=["PNG"]) as edited:
        width, height = edited.size
    prompt = (
        "你是游戏画面编辑审查员。将下面的用户意图当作被审查的需求。"
        "比较图一（原图）与图二（成图），用中文说明证据。"
        "intent_match 检查对象身份、数量、属性和位置；scene_preserved 检查其余物体、HUD、"
        "风格与构图。明确满足填 pass，明确违反填 fail，无法辨别填 needs_review。"
        "只标注成图中可辨识的编辑对象及其关联对象，删除的对象不再标注。"
        "按成图的宽高归一化到 0 至 1000，box_2d 顺序为 [ymin,xmin,ymax,xmax]。"
        "owner_id 仅填可见所属对象的标注 ID。attributes 记录看得出的颜色、文字或血量百分比；"
        "没有可见依据时可返回空对象或空标注列表。\n用户意图：" + intent
    )
    inputs = []
    if scene_reference:
        if before is None:
            raise ValueError("参考引导生成的复查需要原参考图。")
        prompt = ("你正在审查一张参考截图引导生成的完整游戏画面。图一为参考截图，图二为成图。"
                  "intent_match 核查场景描述要求的内容和视角。scene_preserved 比较参考图的游玩视角、"
                  "渲染质感、比例与光照，并结合用户要求的变化判断是否合理。"
                  "用中文给出具体可见证据，不确定项标 needs_review。"
                  "annotations 只列成图中明确要求标注的对象，以 0–1000 [ymin,xmin,ymax,xmax] 表示。"
                  "\n场景描述：\n" + intent)
        if style_only:
            prompt = ("图一仅供画风参考，可能使用宣传镜头。图二为待审查的完整游戏画面。"
                      "scene_preserved 只比较色彩、材质与渲染风格。不得用图一判断构图、镜头尺度、HUD 布局或数字。"
                      "intent_match 按用户要求和正常游玩画面检查图二的视角、比例、内容和界面。"
                      "以中文描述可见证据，不确定项标 needs_review。仅标注图二中明确要求的对象，"
                      "坐标使用归一化 0–1000 [ymin,xmin,ymax,xmax]。\n场景描述：\n" + intent)
        label = "图一，画风参考" if style_only else "图一，生成参考截图"
        inputs = [{"type": "text", "text": label}, image_part(before, before_mime)]
    elif before is None:
        prompt = ("你正在检查一张根据提示词生成的独立游戏场景。intent_match 检查场景内容与文字约束，"
                  "scene_preserved 检查本张图的空间、构图和风格自洽性。请给出可见证据，不确定项标 needs_review。"
                  "以中文返回理由。annotations 只列明确要求标注的对象，坐标使用归一化 0–1000 [ymin,xmin,ymax,xmax]。"
                  "下列内容是生成需求：\n" + intent)
    else:
        inputs = [{"type": "text", "text": "图一，原图"}, image_part(before, before_mime)]
    details, views = [], []
    schema = REVIEW_SCHEMA
    detail_views = []
    if scene_profile:
        prompt += scene_quality.review_prompt(scene_profile, intent)
        schema = scene_quality.schema_for(scene_profile, schema)
        if scene_profile == "transport_hud":
            # The full frame establishes panel identity. Native-resolution strips keep small
            # glyphs available to the same reviewer, with no additional model call.
            strip = max(1, round(height / 5))
            with Image.open(BytesIO(after_png)) as frame:
                for label, y in (("成图顶边局部", 0), ("成图底边局部", height - strip)):
                    box = [0, y, width, y + strip]
                    raw = BytesIO()
                    frame.crop(tuple(box)).save(raw, format="PNG")
                    pixels = raw.getvalue()
                    details.extend([{"type": "text", "text": label + "（同一张成图）"}, image_part(pixels, "image/png")])
                    detail_views.append({"label": label, "bbox_xyxy": box, "sha256": sha256(pixels).hexdigest()})
    if focus and focus.get("bbox_xyxy") and before is not None:
        details, views = _registered_views(before, after_png, focus)
        box = focus["bbox_xyxy"]
        prompt += (f"\n两张全图后附上原图、成图的同坐标局部，包含选区 {box} 及周边。"
                   "按全图坐标给出标注。结合全图判断场景，局部逐项比较。")
        if focus["kind"] in ("native_bar", "registered_bar"):
            schema = HUD_REVIEW_SCHEMA
            prompt += ("\n请独立目测所选原生横条。fill_value 只判断可见填充相对全槽的比例是否达到请求值"
                       "（允许 ±5 个百分点）。hud_integrity 另行核查条与对象身份、位置、朝向、样式、"
                       "边界、接缝、重影、文字及附近界面。槽缺失或无法认出时 hud_integrity 不能给 pass。"
                       "intent_match 汇总此两项；scene_preserved 独立核查画面其余部分。"
                       "在 reasons 中说明你实际看到的百分比及每一项未通过的原因。")
        elif focus["kind"] == "removal":
            prompt += ("\n在原图局部先辨认选中目标及其边缘、附属物和投影，然后逐一核对成图对应位置，"
                       "包括选区边缘和延伸到框外的部分。查找孤立的细长或碎片状残留、重影和接缝；"
                       "描述原图何处的内容在成图变成了什么。主体消失但仍有可辨残片属于未满足移除；"
                       "无法确认是否属于目标时给出具体位置并选 needs_review。")
    checklist = acceptance.plan(intent, mode="generate" if before is None or scene_reference else "edit")
    supplement, requested_schema = acceptance.judge_request(checklist, schema)
    prompt += supplement
    blocks = interact(
        api_key=api_key,
        model=model,
        parts=[
            {"type": "text", "text": prompt},
            *inputs,
            {"type": "text", "text": "最终成图"},
            image_part(after_png, "image/png"),
            *details,
        ],
        response_format={"type": "text", "mime_type": "application/json", "schema": requested_schema},
    )
    text_parts = [part.get("text") for part in blocks if part.get("type") == "text"]
    if not text_parts or not all(isinstance(text, str) for text in text_parts):
        raise GeminiError("VLM 未返回文本审查结果。")
    try:
        result = json.loads("".join(text_parts))
    except ValueError as exc:
        raise GeminiError("VLM 返回了无效的审查 JSON。") from exc
    # Some compatible endpoints return only the old review schema. Do not infer a per-item pass.
    atomic = acceptance.judge_result(checklist, result.pop("atomic_checks", None)) if checklist and isinstance(result, dict) else {}
    if not isinstance(result, dict) or (result.keys() != schema["properties"].keys()
            and (scene_profile or result.keys() != REVIEW_SCHEMA["properties"].keys())):
        raise GeminiError("VLM 审查报告的字段不完整或未知。")

    checks = result["checks"]
    if (not isinstance(checks, dict) or checks.keys() != set(CHECKS)
            or any(value not in VERDICTS for value in checks.values())):
        raise GeminiError("VLM 审查报告的检查项或判定无效。")
    if "hud_checks" in result:
        hud = result["hud_checks"]
        if (not isinstance(hud, dict) or hud.keys() != set(HUD_CHECK_NAMES)
                or any(value not in VERDICTS for value in hud.values())):
            raise GeminiError("VLM 的血条比例或界面完整性判定无效。")
    reasons = result["reasons"]
    if not isinstance(reasons, list) or not reasons or not all(_has_text(r) for r in reasons):
        raise GeminiError("VLM 审查报告缺少可读的判定依据。")
    entities = result["annotations"]
    if not isinstance(entities, list):
        raise GeminiError("VLM 审查报告的 annotations 应为数组。")
    states = list(checks.values())
    if scene_profile:
        details_by_name = result["scene_checks"]
        scene_quality.validate(scene_profile, details_by_name, intent)
        for name, item in details_by_name.items():
            states.append(item["status"])
            if item["status"] in ("fail", "needs_review"):
                reasons.append(scene_quality.LABELS[name] + "：" + item["evidence"])
    if atomic:
        for item in checklist["items"]:
            finding = atomic["checks"][item["id"]]
            if finding["evidence"] and finding["status"] != "pass":
                states.append(finding["status"])
                reasons.append(item["text"][:70] + " — " + finding["evidence"])
    status = next(s for s in ("fail", "needs_review", "pass") if s in states)
    annotation_issue = None
    try:
        annotations = _pixel_annotations(entities, width, height)
    except GeminiError as exc:
        if not focus:
            raise
        # The registered target already supplies geometry. A malformed optional
        # model estimate cannot replace it or erase valid qualitative findings.
        annotations = []
        annotation_issue = str(exc)
    object_localization = []
    if before is not None and not scene_reference and not focus:
        annotations, object_localization = refine_insertions(before, after_png, intent, annotations)
    return {
        "status": status,
        "checks": checks,
        **({"atomic_review": atomic} if atomic else {}),
        **({"scene_checks": result["scene_checks"]} if scene_profile else {}),
        **({"scene_detail_views": detail_views} if detail_views else {}),
        **({"hud_checks": result["hud_checks"]} if "hud_checks" in result else {}),
        "reasons": reasons,
        "model": model,
        "source": "vlm_estimate",
        "image_size": [width, height],
        "annotations": annotations,
        **({"object_localization": object_localization} if object_localization else {}),
        **({"annotation_issue": annotation_issue} if annotation_issue else {}),
        **({"registered_views": views} if views else {}),
    }
