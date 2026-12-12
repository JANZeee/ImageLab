"""Place an uploaded transparent asset on one fixed game frame."""

import base64
import re
import unicodedata
from io import BytesIO

from PIL import Image, ImageChops, ImageOps

from .catalog import MAX_PIXELS, MAX_UPLOAD, Catalog, clean_text
from .images import as_png


def _scaled_height(width, original_size):
    w, h = original_size
    return max(1, (h * width + w // 2) // w)


def _layout_anchor(free, size, position):
    margin = min(free // 2, size // 20)
    if position in ("left", "top"):
        return margin
    if position in ("right", "bottom"):
        return free - margin
    return free // 2


def plan_composite(payload: dict) -> dict:
    """Resolve a constrained Chinese or English placement request in display coordinates."""
    instruction = clean_text(payload.get("instruction"), "位置指令", 240)
    category = clean_text(payload.get("category"), "对象类别", 80)
    sentence = "".join(unicodedata.normalize("NFKC", instruction).split())
    request = re.fullmatch(
        r"(?:请)?(?:把|将)(?:已?上传的|这张|这个)?(.{1,86}?)(?:放置在|放置到|放到|放在|置于)"
        r"(?:(?:画面|场景|屏幕)(?:的)?)?([\u4e00-\u9fff]+)[。.!]?",
        sentence,
    )
    if request:
        subject, anchor = request.groups()
        subject = subject.removesuffix("素材")
    else:
        english = re.fullmatch(
            r"(?:please\s+)?(?:place|put|move|insert)\s+(?:the\s+)?(?:uploaded\s+)?"
            r"([\w -]{1,86}?)\s+(?:on|at|in|to)\s+(?:the\s+)?"
            r"(top[ -]left|top[ -]right|bottom[ -]left|bottom[ -]right|left|right|top|bottom|cent(?:er|re))"
            r"(?:\s+(?:corner|side))?[.!]?", instruction.strip(), re.I,
        )
        if english:
            subject = re.sub(r"(?:^|\s+)asset$", "", english[1].casefold()).strip()
            anchor = {"top left": "左上", "top right": "右上", "bottom left": "左下", "bottom right": "右下",
                      "left": "左", "right": "右", "top": "上", "bottom": "下", "center": "中央",
                      "centre": "中央"}[english[2].casefold().replace("-", " ")]
        else:
            raise ValueError("可输入「把上传的车辆素材放在右侧」或「将素材放到左上角」。")
    aliases = [
        {"vehicle", "car", "车辆", "车", "汽车", "赛车"},
        {"robot", "机器人"},
    ]
    declared = "".join(unicodedata.normalize("NFKC", category).casefold().split())
    if (
        subject
        and "".join(subject.casefold().split()) != declared
        and not any({subject.casefold(), declared} <= words for words in aliases)
    ):
        raise ValueError("位置指令中的素材类别与所填对象类别不一致。")
    positions = {
        "左": ("left", "center"),
        "右": ("right", "center"),
        "上": ("center", "top"),
        "下": ("center", "bottom"),
        "左上": ("left", "top"),
        "右上": ("right", "top"),
        "左下": ("left", "bottom"),
        "右下": ("right", "bottom"),
    }
    if anchor in ("中央", "中间", "中心", "正中央", "正中", "居中"):
        horizontal = vertical = "center"
    else:
        direction = re.fullmatch(
            r"([左右][上下])(?:角|方|侧)?|([左右上下])(?:方|侧|边)?", anchor
        )
        if not direction:
            raise ValueError("请选择一个明确位置，例如右侧、上方、中央或左上角。")
        horizontal, vertical = positions[direction[1] or direction[2]]

    canvas, sprite = payload.get("canvas_size"), payload.get("asset_size")
    for size in (canvas, sprite):
        if (
            not isinstance(size, (list, tuple))
            or len(size) != 2
            or any(type(n) is not int or n <= 0 for n in size)
            or size[0] * size[1] > MAX_PIXELS
        ):
            raise ValueError("画布和素材尺寸必须为有效显示像素。")
    width = payload.get("width")
    if type(width) is not int or not 1 <= width <= canvas[0]:
        raise ValueError("图层宽度须为不超过画布宽度的正整数。")
    height = _scaled_height(width, sprite)
    if height > canvas[1]:
        raise ValueError("等比缩放后的完整素材超出画布，请调整宽度。")
    free_x, free_y = canvas[0] - width, canvas[1] - height
    if (free_x == 0 and horizontal != "center") or (
        free_y == 0 and vertical != "center"
    ):
        raise ValueError("素材已占满该方向，无法体现指令位置，请缩小宽度或改为居中。")
    return {
        "mode": "intent",
        "horizontal": horizontal,
        "vertical": vertical,
        "x": _layout_anchor(free_x, canvas[0], horizontal),
        "y": _layout_anchor(free_y, canvas[1], vertical),
        "width": width,
        "height": height,
        "canvas_size": list(canvas),
        "asset_size": list(sprite),
        "margin_rule": "min(floor(canvas_axis / 20), floor(free_axis / 2))",
    }


def _png(image: Image.Image) -> bytes:
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _read_sprite(url: str) -> tuple[bytes, Image.Image]:
    prefix = "data:image/png;base64,"
    if not isinstance(url, str) or not url.startswith(prefix):
        raise ValueError("素材需要透明 PNG。")
    if len(url) - len(prefix) > 4 * ((MAX_UPLOAD + 2) // 3):
        raise ValueError("素材最多 8 MiB。")
    try:
        raw = base64.b64decode(url[len(prefix) :], validate=True)
    except ValueError as exc:
        raise ValueError("素材数据无法解码。") from exc
    if len(raw) > MAX_UPLOAD:
        raise ValueError("素材最多 8 MiB。")
    try:
        with Image.open(BytesIO(raw), formats=["PNG"]) as src:
            if src.width * src.height > MAX_PIXELS:
                raise ValueError("素材最多 1600 万像素。")
            if getattr(src, "is_animated", False):
                raise ValueError("请从动画中导出单帧 PNG 素材。")
            sprite = ImageOps.exif_transpose(src).convert("RGBA")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("素材文件无法解码为 PNG。") from exc
    low, high = sprite.getchannel("A").getextrema()
    if low == 255:
        raise ValueError("素材需要包含透明或半透明像素。")
    if high == 0:
        raise ValueError("素材完全透明。")
    return raw, sprite


def compose_asset(catalog: Catalog, payload: dict) -> dict:
    """Save a source pair, alpha-derived reference, matte and original asset atomically."""
    category = clean_text(payload.get("category"), "对象类别", 80)
    mode = payload.get(
        "placement_mode", "intent" if "instruction" in payload else "coordinates"
    )
    if mode not in ("coordinates", "intent"):
        raise ValueError("请选择坐标或位置指令。")
    if (mode == "coordinates" and "instruction" in payload) or (
        mode == "intent" and ("x" in payload or "y" in payload)
    ):
        raise ValueError("坐标与位置指令不能同时使用。")
    width = payload.get("width")
    if type(width) is not int or width < 1:
        raise ValueError("图层宽度须为正整数。")
    raw, sprite = _read_sprite(payload.get("asset_image"))
    source = catalog.edit_source(payload)
    before = as_png(source.pixels)
    with Image.open(BytesIO(before)) as scene:
        canvas = scene.convert("RGBA")
    original_size = list(sprite.size)
    if mode == "intent":
        instruction = clean_text(payload.get("instruction"), "位置指令", 240)
        plan = plan_composite(
            {
                "category": category,
                "instruction": instruction,
                "width": width,
                "canvas_size": canvas.size,
                "asset_size": sprite.size,
            }
        )
        x, y, height = plan["x"], plan["y"], plan["height"]
    else:
        x, y = payload.get("x"), payload.get("y")
        if any(type(v) is not int or v < 0 for v in (x, y)):
            raise ValueError("位置须为非负整数。")
        height = _scaled_height(width, sprite.size)
        instruction = f"在 ({x}, {y}) 放置宽 {width} 像素的 {category} 素材。"
        plan = {"mode": mode, "x": x, "y": y, "width": width, "height": height}
    if x + width > canvas.width or y + height > canvas.height:
        raise ValueError("素材的完整图层必须位于画面内，请调整位置或宽度。")
    if sprite.size != (width, height):
        sprite = sprite.resize((width, height), Image.Resampling.LANCZOS)
    alpha = sprite.getchannel("A")
    bounds = alpha.getbbox()
    if bounds is None:
        raise ValueError("缩放后素材完全透明，请增大宽度。")

    # Compare the placed patch; the rest of the canvas has received no writes.
    placement_box = (x, y, x + width, y + height)
    patch = canvas.crop(placement_box)
    composited = Image.alpha_composite(patch, sprite)
    if ImageChops.difference(patch, composited).getbbox(alpha_only=False) is None:
        raise ValueError("素材与背景合成后没有可见变化。")
    canvas.paste(composited, (x, y))
    matte = Image.new("L", canvas.size)
    matte.paste(alpha, (x, y))
    allowed = matte.point([0] + [255] * 255)
    left, top, right, bottom = bounds
    previous_ids = {obj["id"] for obj in source.parent.get("objects", [])}
    object_id = next(
        f"inserted-{n}"
        for n in range(1, len(previous_ids) + 2)
        if f"inserted-{n}" not in previous_ids
    )
    obj = {
        "id": object_id,
        "category": category,
        "source": "asset_alpha",
        "bbox_xyxy": [x + left, y + top, x + right, y + bottom],
        "attributes": {},
    }
    label = source.parent.get("title", "上传截图")
    return catalog.save(
        before,
        _png(canvas),
        {
            **source.origin,
            "title": f"{label} · {category}",
            "instruction": instruction,
            "source": "本地透明素材合成",
            "source_kind": "local_composite",
            "operation": "insert",
            "task_scope": "single_instance",
            "annotation_source": "asset_alpha",
            "has_object_reference": True,
            "target_ids": [obj["id"]],
            "objects": [obj, *source.preserved_objects(allowed)],
            "layout_plan": plan,
            "placement": {
                "x": x,
                "y": y,
                "width": width,
                "height": height,
                "asset_display_size": original_size,
                "resampling": "Pillow.LANCZOS",
                "asset_source": "user_upload",
                "asset_license": "user_managed",
                "bbox_rule": "resampled_alpha_gt_zero",
            },
        },
        _png(allowed),
        attachments={"asset.png": raw, "alpha.png": _png(matte)},
    )
