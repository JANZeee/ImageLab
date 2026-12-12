"""Read and edit framed HUD gauges in display pixels."""

import re
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageOps

from .images import INPUT_FORMATS


@dataclass(frozen=True)
class _Style:
    name: str
    edge: tuple
    empty: tuple
    fill: tuple
    inset_x: int
    inset_y: int
    radius: int = 0


_LOCAL = _Style(
    "framelab_hud", (16, 25, 24, 255), (69, 80, 76, 255), (163, 255, 73, 255), 2, 2
)
_DEMO = _Style(
    "demo_hud", (15, 29, 35, 255), (82, 93, 103, 255), (85, 227, 134, 255), 2, 2
)
_RALLY = _Style(
    "stunt_rally_energy",
    (219, 255, 247, 255),
    (52, 72, 79, 255),
    (50, 239, 184, 255),
    3,
    4,
    3,
)
_WHITE_TRACK = _Style("outlined_white_track", (), (), (), 1, 1)


@dataclass(frozen=True)
class BarEdit:
    after_png: bytes
    mask_png: bytes
    verification: dict


def _display(data, *, max_pixels=None):
    try:
        with Image.open(BytesIO(data), formats=list(INPUT_FORMATS)) as image:
            if getattr(image, "is_animated", False):
                raise ValueError("血条编辑只接受单帧截图。")
            if max_pixels is not None and image.width * image.height > max_pixels:
                raise ValueError(
                    "自动查找最多支持 1600 万像素，请裁剪画面或提供完整框。"
                )
            return ImageOps.exif_transpose(image).convert("RGBA")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("无法解码血条截图。") from exc


def _png(image):
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _checked_box(box, size):
    if (
        not isinstance(box, (list, tuple))
        or len(box) != 4
        or any(type(x) is not int for x in box)
    ):
        raise ValueError("血条边界框需要四个整数。")
    left, top, right, bottom = box
    if not (0 <= left < right <= size[0] and 0 <= top < bottom <= size[1]):
        raise ValueError("血条边界框为空或超出成图。")
    return left, top, right, bottom


def _read_white_track(bar, box):
    """Read a boxed, single-segment white gauge with a one-pixel midtone outline."""
    w, h = bar.size
    error = "无法识别完整血条，请核对单段白色填充、暗槽和完整的一像素边框。"
    if not (5 <= h <= 100 and 5 * h <= w <= 4096) or bar.getchannel("A").getextrema() != (255, 255):
        raise ValueError(error)
    grey = bar.convert("L")
    for side in [(0, 0, w, 1), (0, h - 1, w, h), (0, 0, 1, h), (w - 1, 0, w, h)]:
        edge = grey.crop(side).tobytes()
        if sum(70 <= level <= 215 for level in edge) < len(edge) * 0.98:
            raise ValueError(error)

    # Every scanline must have the same bright prefix and dark suffix; the
    # gap between the ranges deliberately excludes text, stripes and soft fades.
    slot = (1, 1, w - 1, h - 1)
    rgb = bar.crop(slot).convert("RGB")
    width = rgb.width
    previous = None
    for y in range(rgb.height):
        row = rgb.crop((0, y, width, y + 1)).tobytes()
        filled = 0
        for offset in range(0, len(row), 3):
            r, g, b = row[offset : offset + 3]
            if min(r, g, b) >= 168 and max(r, g, b) - min(r, g, b) <= 40:
                if filled != offset // 3:
                    raise ValueError(error)
                filled += 1
            elif max(r, g, b) > 130:
                raise ValueError(error)
        if previous is not None and previous != filled:
            raise ValueError(error)
        previous = filled
    x, y, right, bottom = box
    return _WHITE_TRACK, (x + 1, y + 1, right - 1, bottom - 1), previous


def _read_bar(image, box):
    """Check the entire frame and read a left-aligned, uniform fill on every row."""
    bar = image.crop(box)
    w, h = bar.size
    edge = bar.getpixel((w // 2, 0))
    if edge == _LOCAL.edge and w >= 8 and h == max(6, round(w / 9)):
        style = _LOCAL
    elif edge == _DEMO.edge and (w, h) == (104, 12):
        style = _DEMO
    elif edge == _RALLY.edge and h == 13 and w >= 9:
        style = _RALLY
    else:
        return _read_white_track(bar, box)

    slot = (style.inset_x, style.inset_y, w - style.inset_x, h - style.inset_y)
    # The round outline has a translucent backing through which the scene remains visible.
    outline = Image.new("L", bar.size)
    if style.radius:
        ImageDraw.Draw(outline).rounded_rectangle(
            (0, 0, w - 1, h - 1), radius=style.radius, outline=255
        )
    else:
        outline.paste(255, (0, 0, w, h))
        outline.paste(0, slot)
    edge_diff = ImageChops.difference(bar, Image.new("RGBA", bar.size, style.edge))
    if any(
        ImageChops.multiply(channel, outline).getbbox() for channel in edge_diff.split()
    ):
        raise ValueError("完整血条的外框与像素不一致，请核对边界框。")

    track = bar.crop(slot)
    pixels = track.tobytes()
    first_empty = pixels.find(bytes(style.empty), 0, 4 * track.width)
    filled = track.width if first_empty < 0 else first_empty // 4
    row = bytes(style.fill) * filled + bytes(style.empty) * (track.width - filled)
    if pixels != row * track.height:
        raise ValueError("槽内存在遮挡、文字或非连续填充，无法可靠读取血量。")
    left, top = box[:2]
    return style, (left + slot[0], top + slot[1], left + slot[2], top + slot[3]), filled


def _checked_percent(hp):
    if type(hp) is not int or not 0 <= hp <= 100:
        raise ValueError("血量必须是 0 至 100 的整数百分比。")


def find_known_bars(before: bytes) -> list[dict]:
    """Find completely readable supported bars without task labels or object ownership."""
    image = _display(before, max_pixels=16_000_000)
    width, height = image.size
    red = image.getchannel("R")
    found = []
    count = 0
    verified_area = 0
    crowded = "候选纹理过多，无法完整自动查找，请手动选择已有对象或框定血条。"
    for style in (_LOCAL, _DEMO, _RALLY):
        # The first slot row sits directly below the solid top of the outline.
        # Use one channel as a cheap prefilter; _read_bar checks all RGBA values.
        slot_hint = red.point(
            [255 if n in (style.empty[0], style.fill[0]) else 0 for n in range(256)]
        )
        edge_hint = red.point([255 if n == style.edge[0] else 0 for n in range(256)])
        candidates = ImageChops.multiply(
            slot_hint, ImageChops.offset(edge_hint, 0, style.inset_y)
        ).tobytes()
        for match in re.finditer(b"\xff{3,}", candidates):
            count += 1
            if count > 32768:
                raise ValueError(crowded)
            y, x = divmod(match.start(), width)
            span = match.end() - match.start()
            left, top = x - style.inset_x, y - style.inset_y
            bar_width = span + 2 * style.inset_x
            if style is _LOCAL:
                bar_height = max(6, round(bar_width / 9))
                if bar_width < 8:
                    continue
            elif style is _DEMO:
                if bar_width != 104:
                    continue
                bar_height = 12
            else:
                bar_height = 13
            right, bottom = left + bar_width, top + bar_height
            if not (0 <= left < right <= width and 0 <= top < bottom <= height):
                continue
            center_x = left + bar_width // 2
            if (
                image.getpixel((center_x, top)) != style.edge
                or image.getpixel((center_x, bottom - 1)) != style.edge
                or image.getpixel((left, top + bar_height // 2)) != style.edge
            ):
                continue
            verified_area += bar_width * bar_height
            if verified_area > max(65536, 2 * width * height):
                raise ValueError(crowded)
            box = [left, top, right, bottom]
            try:
                _read_bar(image, box)
            except ValueError:
                continue
            found.append(
                {
                    "bbox_xyxy": box,
                    "kind": "energy" if style is _RALLY else "health",
                    "style": style.name,
                }
            )
            if len(found) > 256:
                raise ValueError(crowded)
    return sorted(found, key=lambda item: (item["bbox_xyxy"][1], item["bbox_xyxy"][0]))


def verify_bar_pixels(
    before: bytes, after_png: bytes, bbox_xyxy: list[int], hp: int
) -> dict:
    """Read back both encoded images and verify every pixel outside the fill slot."""
    _checked_percent(hp)
    original, candidate = _display(before), _display(after_png)
    if original.size != candidate.size:
        raise ValueError("成图与原图的显示尺寸不一致。")
    box = _checked_box(bbox_xyxy, original.size)
    style, slot, previous = _read_bar(original, box)
    final_style, final_slot, filled = _read_bar(candidate, box)
    capacity = slot[2] - slot[0]
    if (
        final_style != style
        or final_slot != slot
        or filled != round(capacity * hp / 100)
    ):
        raise ValueError("成图血条样式、槽位置或填充像素与指令不一致。")
    changed = ImageChops.difference(original, candidate).getbbox(alpha_only=False)
    if style is _WHITE_TRACK and (
        filled < previous
        or (changed and (changed[0] < slot[0] + previous or changed[2] > slot[0] + filled))
    ):
        raise ValueError("此样式只允许更改新延长的白色填充区域。")
    if style is _WHITE_TRACK and filled > previous:
        if not previous:
            raise ValueError("槽中没有可复用的白色填充样本。")
        left, top, _, bottom = slot
        sample = ImageOps.mirror(original.crop((left, top, left + previous, bottom)))
        for start in range(previous, filled, previous):
            width = min(previous, filled - start)
            observed = candidate.crop((left + start, top, left + start + width, bottom))
            if observed.tobytes() != sample.crop((0, 0, width, sample.height)).tobytes():
                raise ValueError("新填充区域的像素未保留原有白色纹理。")
    if changed and not (
        slot[0] <= changed[0]
        and slot[1] <= changed[1]
        and slot[2] >= changed[2]
        and slot[3] >= changed[3]
    ):
        raise ValueError("成图的填充槽以外出现了像素变化。")
    return {
        "status": "pass",
        "style": style.name,
        "bbox_xyxy": list(box),
        "fill_bbox_xyxy": list(slot),
        "changed_bbox_xyxy": list(changed) if changed else None,
        "requested_percent": hp,
        "previous_filled_pixels": previous,
        "filled_pixels": filled,
        "capacity_pixels": capacity,
        "observed_percent": 100 * filled / capacity,
        "percent_per_pixel": 100 / capacity,
        "outside_fill_unchanged": True,
        "border_unchanged": True,
        "before_sha256": sha256(before).hexdigest(),
        "after_sha256": sha256(after_png).hexdigest(),
    }


def edit_bar_pixels(before: bytes, bbox_xyxy: list[int], hp: int) -> BarEdit:
    """Update an existing bar and produce its allowed-edit mask and pixel evidence."""
    _checked_percent(hp)
    image = _display(before)
    box = _checked_box(bbox_xyxy, image.size)
    style, slot, previous = _read_bar(image, box)
    left, top, right, bottom = slot
    filled = round((right - left) * hp / 100)
    if style is _WHITE_TRACK:
        if previous != filled:
            if filled < previous:
                raise ValueError("原始背景在白色填充下不可见，此样式仅支持延长已有填充。")
            if not previous:
                raise ValueError("槽中没有可复用的白色填充样本。")
            # Mirror the existing fill at its edge, retaining its grain and
            # scanline shading. Pixels already showing the desired state stay intact.
            sample = ImageOps.mirror(image.crop((left, top, left + previous, bottom)))
            for offset in range(previous, filled, sample.width):
                width = min(sample.width, filled - offset)
                image.paste(sample.crop((0, 0, width, sample.height)), (left + offset, top))
    else:
        image.paste(style.empty, slot)
        if filled:
            image.paste(style.fill, (left, top, left + filled, bottom))
    after_png = _png(image)
    mask = Image.new("L", image.size)
    mask.paste(255, slot)
    return BarEdit(
        after_png, _png(mask), verify_bar_pixels(before, after_png, bbox_xyxy, hp)
    )
