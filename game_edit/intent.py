"""Resolve a bounded natural-language HUD edit against an existing case."""

import re
import unicodedata
from copy import deepcopy
from dataclasses import dataclass, replace
from io import BytesIO

from PIL import Image, ImageChops

from .bar_pixels import edit_bar_pixels, find_known_bars, verify_bar_pixels
from .catalog import Catalog, RevisionConflict, clean_text, digest
from .images import as_png

_DIGITS = "零一二三四五六七八九"
_NUMBER = r"(?:[0-9]{1,3}%|百分之(?:[0-9]{1,3}|[零一二三四五六七八九十百]{1,5}))"
_SET = re.compile(
    rf"(?:请(?:帮我)?|帮我)?(?:把|将)?(?P<subject>.+?)(?:从(?P<old>{_NUMBER}))?"
    rf"(?P<verb>设置为|设置成|设成|设为|调整为|调整到|调成|调为|调到|修改为|修改成|改到|改成|改为|降到|升到)(?P<new>{_NUMBER})"
)
_SUBJECT = re.compile(
    r"(?P<selector>.*?)(?:的)?(?P<kind>生命值|生命条|血量|血条|能量值|能量条|能量)"
)
_SPATIAL = {
    "左": (0, min),
    "右": (0, max),
    "上": (1, min),
    "下": (1, max),
}
_POSITION = re.compile(r"最?([左右上下])(?:边|侧|方|面)?")
_ENGLISH_SET = re.compile(
    r"(?:please\s+)?(?P<verb>set|change|adjust|increase|raise|lower|reduce|decrease)\s+(?:the\s+)?"
    r"(?:(?P<selector>leftmost|rightmost|topmost|bottommost|selected character['’]s|"
    r"selected|[\w-]+['’]s)\s+)?(?P<kind>health|hp|energy)(?:\s+bar)?"
    r"(?:\s+from\s+(?P<old>\d{1,3}%)\s*)?\s+to\s+(?P<new>\d{1,3}%)",
    re.IGNORECASE,
)


def _percent(text: str) -> int:
    value = text.removeprefix("百分之").removesuffix("%")
    if value.isascii() and value.isdigit():
        number = int(value)
    elif value in ("一百", "百"):
        number = 100
    elif len(value) == 1 and value in _DIGITS:
        number = _DIGITS.index(value)
    elif re.fullmatch(r"[一二三四五六七八九]?十[一二三四五六七八九]?", value):
        tens, units = value.split("十")
        number = (_DIGITS.index(tens) if tens else 1) * 10 + (
            _DIGITS.index(units) if units else 0
        )
    else:
        raise ValueError("请使用 0% 至 100% 的整数百分比。")
    if not 0 <= number <= 100:
        raise ValueError("数值须在 0% 至 100% 之间。")
    return number


@dataclass(frozen=True)
class BarRequest:
    kind: str
    selector: str
    requested: int
    previous: int | None
    direction: str | None = None


def parse_bar_intent(instruction: str) -> BarRequest:
    text = unicodedata.normalize("NFKC", clean_text(instruction, "编辑指令", 500))
    if match := _ENGLISH_SET.fullmatch(text.strip().rstrip(".!")):
        selector = (match["selector"] or "").replace("’", "'")
        position = {"leftmost": "最左", "rightmost": "最右", "topmost": "最上", "bottommost": "最下",
                    "selected character's": "选中角色", "selected": "选中"}
        direction = {"increase": "increase", "raise": "increase", "decrease": "decrease",
                     "reduce": "decrease", "lower": "decrease"}
        return BarRequest("energy" if match["kind"].lower() == "energy" else "health",
                          position.get(selector.lower(), re.sub(r"'s$", "", selector, flags=re.I)),
                          _percent(match["new"]), _percent(match["old"]) if match["old"] else None,
                          direction.get(match["verb"].lower()))
    # Whitespace is allowed between words and symbols, never inside a number or an ID.
    if re.search(r"(?<=[A-Za-z0-9_-])\s+(?=[A-Za-z0-9_-])", text):
        raise ValueError("对象 ID 和百分比数字中间不能有空格。")
    match = _SET.fullmatch(re.sub(r"\s+", "", text).rstrip("。.!！"))
    subject = _SUBJECT.fullmatch(match["subject"]) if match else None
    if not subject:
        raise ValueError(
            "请输入单一的数值修改，例如「把选中角色的血量改为65%」或「把能量条设为30%」。"
        )
    return BarRequest(
        "energy" if "能量" in subject["kind"] else "health",
        subject["selector"],
        _percent(match["new"]),
        _percent(match["old"]) if match["old"] else None,
        {"升到": "increase", "降到": "decrease"}.get(match["verb"]),
    )


def _kind(obj):
    category = obj["category"]
    if category in {"health_bar", "hp_bar", "血条", "生命条"}:
        return "health"
    if category in {"energy_bar", "能量条"} or (
        category == "hud" and obj.get("attributes", {}).get("resource") == "energy"
    ):
        return "energy"
    return None


def resolve_target(
    req: BarRequest, objects: list[dict], target_id: str | None
) -> tuple[dict, str]:
    by_id = {obj["id"]: obj for obj in objects}
    if len(by_id) != len(objects):
        raise ValueError("当前标注包含重复的对象 ID。")
    choices = [o for o in objects if _kind(o) == req.kind]
    selectors = []
    resolution = "unique_bar"
    if target_id is not None:
        if not isinstance(target_id, str) or target_id not in by_id:
            raise ValueError("所选对象不在当前成图标注中。")
        selectors.append(target_id)
        resolution = "selection"
    spatial = _POSITION.fullmatch(req.selector)
    if spatial and not choices:
        raise ValueError("画面中没有可核验的对应血条或能量条。")
    if spatial and choices:
        axis, extreme = _SPATIAL[spatial[1]]
        centers = {
            o["id"]: o["bbox_xyxy"][axis] + o["bbox_xyxy"][axis + 2] for o in choices
        }
        boundary = extreme(centers.values())
        choices = [o for o in choices if centers[o["id"]] == boundary]
        resolution = "spatial_position"
    elif req.selector in {
        "选中角色",
        "选中的角色",
        "所选角色",
        "当前角色",
        "选中对象",
        "选中的对象",
    }:
        if target_id is None:
            raise ValueError("请先选择所属对象或已关联的血条。")
        choices = [o for o in choices if o.get("owner_id") in by_id]
    elif req.selector and req.selector not in {
        "该",
        "这个",
        "当前",
        "选中",
        "选中的",
        "所选",
    }:
        if req.selector not in by_id:
            raise ValueError(
                "无法唯一识别指令中的对象，请使用已有对象 ID 或选择对象后修改。"
            )
        selectors.append(req.selector)
        resolution = "instruction_id"
    elif req.selector in {"选中", "选中的", "所选"} and target_id is None:
        raise ValueError("请先选择要修改的对象。")
    for key in selectors:
        choices = [o for o in choices if key in (o["id"], o.get("owner_id"))]
    if not choices:
        raise ValueError("没有符合指令的已标注血条或能量条，请核对资源类型与所属对象。")
    if len(choices) != 1:
        raise ValueError("有多个候选条，请选择具体的条或填写其对象 ID。")
    obj = choices[0]
    if obj.get("owner_id") and (
        obj["owner_id"] not in by_id or obj["owner_id"] == obj["id"]
    ):
        raise ValueError("现有血条的归属引用无效。")
    return obj, resolution


def _set_attributes(obj: dict, req: BarRequest, verification: dict) -> None:
    attrs = obj.setdefault("attributes", {})
    if req.kind == "health":
        maximum = attrs.get("max_hp", 100)
        if type(maximum) is not int or maximum <= 0:
            raise ValueError("当前血条的最大血量无效。")
        attrs.update(
            hp=round(maximum * req.requested / 100),
            max_hp=maximum,
            hp_percent=req.requested,
        )
    if req.kind == "energy" or "percent" in attrs:
        attrs["percent"] = req.requested
    if "value" in attrs and "maximum" in attrs:
        maximum = attrs["maximum"]
        if type(maximum) is not int or maximum <= 0:
            raise ValueError("当前资源条的最大值无效。")
        attrs["value"] = round(maximum * req.requested / 100)
    attrs["filled_pixels"] = verification["filled_pixels"]
    obj["attributes_source"] = "verified_local_hud_edit"


def edit_intent(catalog: Catalog, payload: dict, *, planner=None) -> dict:
    instruction = clean_text(payload.get("instruction"), "编辑指令", 500)
    request = parse_bar_intent(instruction)
    frame = payload.get("frame", "after")
    if frame not in ("after", "upload"):
        raise ValueError("请选择当前成图或上传一张截图。")
    source = catalog.edit_source({**payload, "frame": frame})
    parent = source.parent
    parent_hash = digest(source.pixels)
    if parent.get("after_sha256", parent_hash) != parent_hash:
        raise ValueError("源成图与记录的摘要不一致。")
    if payload.get("after_sha256", parent_hash) != parent_hash or payload.get(
        "annotation_revision", parent.get("label_revision")
    ) != parent.get("label_revision"):
        raise RevisionConflict("当前成图或标注已变更，请重新打开案例。")
    objects = deepcopy(parent.get("objects", []))
    before = as_png(source.pixels)
    inference = None
    if planner is not None:
        from .gemini_plan import planner_model

        planner_model(payload)
        inference = planner(before, instruction)
        kind, requested = inference["target_kind"], inference["requested_percent"]
        if (kind, requested) != (request.kind, request.requested):
            raise ValueError("模型计划与指令中的资源类型或百分比不一致，已停止编辑。")
        request = replace(request, kind=kind, requested=requested)
    detected_ids = set()
    known_boxes = {tuple(obj["bbox_xyxy"]) for obj in objects if _kind(obj)}
    # An implicit or spatial request must consider visible unannotated bars as well.
    explicit_target = payload.get("target_id") is not None or any(
        obj["id"] == request.selector for obj in objects
    )
    if (
        not explicit_target
        or _POSITION.fullmatch(request.selector)
        or not any(_kind(obj) == request.kind for obj in objects)
    ):
        occupied = {obj["id"] for obj in objects}
        for item in find_known_bars(before):
            if item["kind"] != request.kind or tuple(item["bbox_xyxy"]) in known_boxes:
                continue
            left, top, right, bottom = item["bbox_xyxy"]
            oid = f"bar-{left}-{top}-{right}-{bottom}"
            while oid in occupied:
                oid += "-local"
            occupied.add(oid)
            detected_ids.add(oid)
            objects.append(
                {
                    "id": oid,
                    "category": "energy_bar"
                    if request.kind == "energy"
                    else "health_bar",
                    "bbox_xyxy": list(item["bbox_xyxy"]),
                    "attributes": {},
                    "source": "pixel_template",
                }
            )
    bar, resolution = resolve_target(request, objects, payload.get("target_id"))
    box = bar["bbox_xyxy"]
    if request.previous is not None:
        old = edit_bar_pixels(before, box, request.previous)
        if old.verification["changed_bbox_xyxy"] is not None:
            raise ValueError("指令中的原数值与源图可见填充不符。")
    result = edit_bar_pixels(before, box, request.requested)
    verification = {
        **result.verification,
        "image_sha256": digest(result.after_png),
        "before_sha256": digest(before),
        "owner_basis": "parent_annotation" if bar.get("owner_id") else None,
    }
    changed = verification["changed_bbox_xyxy"] is not None
    delta = verification["filled_pixels"] - verification["previous_filled_pixels"]
    if (request.direction == "increase" and delta < 0) or (
        request.direction == "decrease" and delta > 0
    ):
        raise ValueError("指令的升降方向与源图当前的可见血量不一致。")
    _set_attributes(bar, request, verification)
    plan = {
        "operation": "set_bar_percent",
        "requested_percent": request.requested,
        "target_id": bar["id"],
        "owner_id": bar.get("owner_id"),
        "resource": request.kind,
        "resolved_by": resolution,
        "target_basis": "pixel_template"
        if bar["id"] in detected_ids
        else "parent_annotation",
        "asserted_previous_percent": request.previous,
    }
    return catalog.save(
        before,
        result.after_png,
        {
            **source.origin,
            "title": f"{parent.get('title', '上传截图')[:96]} · {request.requested}%",
            "instruction": instruction,
            "source": inference["model"] if inference else "本地意图编辑器",
            **({"model_inference": inference} if inference else {}),
            "source_kind": "local_intent",
            "operation": "modify" if changed else "no_change",
            "task_scope": "bar_update" if changed else "no_visible_change",
            "parent_image_sha256": parent_hash,
            "parent_label_revision": parent.get("label_revision"),
            "intent_plan": plan,
            "verification": verification,
            "has_object_reference": True,
            "annotation_source": "verified_bar_pixels",
            "objects": objects,
            "target_ids": [bar["id"]] if changed else [],
        },
        result.mask_png,
    )


def verify_case(catalog: Catalog, cid: str) -> dict:
    pair = catalog.get(cid)
    data = pair.data
    if data.get("source_kind") != "local_intent":
        raise ValueError("请选择已完成的本地血条意图编辑。")
    before, after, mask = (
        pair.asset(role).read_bytes() for role in ("before", "after", "mask")
    )
    for role, blob in (("before", before), ("after", after), ("mask", mask)):
        if digest(blob) != data[role + "_sha256"]:
            raise ValueError("已保存的图像或掩膜与摘要不一致。")
    plan = data["intent_plan"]
    target = next((o for o in data["objects"] if o["id"] == plan["target_id"]), None)
    if (
        not target
        or target.get("owner_id") != plan["owner_id"]
        or _kind(target) != plan["resource"]
    ):
        raise ValueError("当前标注与已执行的对象或归属不一致。")
    checked = verify_bar_pixels(
        before, after, target["bbox_xyxy"], plan["requested_percent"]
    )
    if data["verification"]["bbox_xyxy"] != checked["bbox_xyxy"] or data[
        "verification"
    ]["image_sha256"] != digest(after):
        raise ValueError("原验证记录与当前边界框或成图不一致。")
    with Image.open(BytesIO(mask)) as allowed, Image.open(BytesIO(after)) as image:
        expected_mask = Image.new("L", image.size)
        expected_mask.paste(255, tuple(checked["fill_bbox_xyxy"]))
        if (
            allowed.size != expected_mask.size
            or ImageChops.difference(allowed.convert("L"), expected_mask).getbbox()
        ):
            raise ValueError("允许编辑区域与成图的完整填充槽不一致。")
    if target.get("owner_id") and not any(
        o["id"] == target["owner_id"] for o in data["objects"]
    ):
        raise ValueError("当前标注中缺少所属对象。")
    if checked["filled_pixels"] != target["attributes"].get("filled_pixels"):
        raise ValueError("标注的填充宽度与成图不一致。")
    expected = deepcopy(target)
    _set_attributes(
        expected,
        BarRequest(plan["resource"], "", plan["requested_percent"], None),
        checked,
    )
    if expected["attributes"] != target["attributes"]:
        raise ValueError("标注数值与已执行的目标不一致。")
    return {
        **checked,
        "image_sha256": digest(after),
        "target_id": target["id"],
        "owner_id": plan["owner_id"],
    }
