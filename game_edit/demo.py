"""A fixed platformer scene for exercising the harness without a model."""

import re
from io import BytesIO

from PIL import Image, ImageDraw

DEMO_INTENT = "给画面中央的机器人添加 65% 的绿色头顶血条。"
_INTENT_PATTERN = re.compile(r"给画面中央的机器人添加\s*(\d{1,3})%\s*的绿色头顶血条[。.]?")
_SIZE = (640, 360)
_ACTOR_BOX = (293, 192, 347, 277)
_BAR_BOX = (268, 167, 372, 179)
_EDGE = (15, 29, 35, 255)
_TRACK = (82, 93, 103, 255)
_FILL = (85, 227, 134, 255)
_SOURCE = "deterministic_pixels"


def _scene() -> Image.Image:
    scene = Image.new("RGB", _SIZE, "#213749")
    draw = ImageDraw.Draw(scene)
    draw.ellipse((448, 45, 506, 103), fill="#f0c387")
    draw.polygon([(0, 168), (98, 92), (155, 132), (244, 58), (331, 141),
                  (411, 109), (524, 165), (605, 94), (640, 123), (640, 280), (0, 280)],
                 fill="#456074")
    draw.polygon([(0, 213), (128, 145), (220, 207), (353, 139), (419, 173),
                  (509, 129), (640, 204), (640, 280), (0, 280)], fill="#354e5c")
    for x, y in [(0, 176), (110, 201), (458, 182), (574, 159)]:
        draw.rectangle((x, y, x+77, 277), fill="#263c48")
        draw.rectangle((x-3, y-5, x+80, y), fill="#536e79")
        for window_x in range(x+8, x+70, 17):
            draw.rectangle((window_x, y+13, window_x+8, y+18), fill="#c09b68")
    draw.rectangle((0, 277, 639, 359), fill="#26333c")
    draw.rectangle((0, 277, 639, 281), fill="#a9b4a3")
    for x in range(0, 640, 40):
        draw.polygon([(x, 283), (x+16, 283), (x+7, 291), (x-9, 291)], fill="#b58e54")
    for x in range(0, 640, 84):
        draw.line((x, 302, x+20, 359), fill="#47545a", width=2)
    # This single actor occupies the half-open box _ACTOR_BOX.
    draw.rectangle((303, 192, 336, 219), fill="#e6964d")
    draw.rectangle((307, 199, 333, 208), fill="#283641")
    draw.rectangle((314, 202, 329, 205), fill="#95ecde")
    draw.rectangle((301, 221, 339, 249), fill="#d27b3e")
    draw.rectangle((307, 226, 331, 240), fill="#f2b365")
    draw.rectangle((293, 224, 299, 247), fill="#e6964d")
    draw.rectangle((341, 224, 346, 247), fill="#e6964d")
    for x in (305, 326):
        draw.rectangle((x, 250, x+10, 272), fill="#6e8790")
        draw.rectangle((x-3, 269, x+11, 276), fill="#192932")
    return scene


def _encode(image: Image.Image) -> bytes:
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _decode(data: bytes) -> Image.Image:
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        if getattr(image, "is_animated", False):
            raise ValueError("离线样例只支持单帧 PNG。")
        return image.convert("RGBA")


def _hp(instruction: str) -> int:
    match = _INTENT_PATTERN.fullmatch(instruction.strip())
    if not match or int(match.group(1)) > 100:
        raise ValueError(f"离线样例支持以下句式，血量范围为 0–100：{DEMO_INTENT}")
    return int(match.group(1))


def _fixture(source: bytes) -> Image.Image:
    actual = _decode(source)
    if actual.size != _SIZE or actual.tobytes() != _scene().convert("RGBA").tobytes():
        raise ValueError("该离线工具仅支持内置机器人场景。")
    return actual


def demo_source() -> bytes:
    return _encode(_scene())


def demo_edit(source: bytes, mime_type: str, instruction: str) -> bytes:
    if mime_type != "image/png":
        raise ValueError("内置场景需要 PNG 输入。")
    image = _fixture(source)
    hp = _hp(instruction)
    x, y, right, bottom = _BAR_BOX
    draw = ImageDraw.Draw(image)
    draw.rectangle((x, y, right-1, bottom-1), fill=_EDGE)
    draw.rectangle((x+2, y+2, right-3, bottom-3), fill=_TRACK)
    if hp:
        draw.rectangle((x+2, y+2, x+1+hp, bottom-3), fill=_FILL)
    return _encode(image)


def demo_review(source: bytes, result_png: bytes, instruction: str) -> dict:
    """Read the candidate's pixels; publish fixture annotations only on success."""
    report = {
        "source": _SOURCE,
        "status": "needs_review",
        "checks": {"intent_match": "needs_review", "scene_preserved": "needs_review"},
        "image_size": None,
        "reasons": [],
        "annotations": [],
    }
    try:
        candidate = _decode(result_png)
    except (OSError, ValueError, Image.DecompressionBombError):
        report.update(status="fail", reasons=["候选结果无法解码为单帧 PNG。"])
        return report
    report["image_size"] = list(candidate.size)
    try:
        original = _fixture(source)
        hp = _hp(instruction)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        report["reasons"].append(str(exc))
        return report
    if candidate.size != original.size:
        report.update(status="fail", reasons=["输出尺寸与样例画布不一致。"])
        report["checks"]["scene_preserved"] = "fail"
        return report

    # Each row of the track has 100 pixels, so one pixel corresponds to 1 HP.
    bar = candidate.crop(_BAR_BOX)
    border = [_EDGE] * bar.width
    middle = [_EDGE]*2 + [_FILL]*hp + [_TRACK]*(100-hp) + [_EDGE]*2
    bar_matches = all(
        [bar.getpixel((x, y)) for x in range(bar.width)]
        == (border if y < 2 or y >= bar.height-2 else middle)
        for y in range(bar.height)
    )
    candidate.paste(original.crop(_BAR_BOX), _BAR_BOX)
    outside_matches = candidate.tobytes() == original.tobytes()
    report["checks"] = {
        "intent_match": "pass" if bar_matches else "fail",
        "scene_preserved": "pass" if outside_matches else "fail",
    }
    if not bar_matches:
        report["reasons"].append("血条位置、边框、填充或数值与指令不一致。")
    if not outside_matches:
        report["reasons"].append("血条以外的像素发生了变化。")
    if report["reasons"]:
        report["status"] = "fail"
        return report
    report.update(
        status="pass",
        reasons=[f"已核对 {hp}/100 个填充像素列及血条外全部像素。"],
        annotations=[
            {"id": "robot-1", "category": "robot", "bbox_xyxy": list(_ACTOR_BOX),
             "attributes": {}, "source": _SOURCE},
            {"id": "health-1", "category": "health_bar", "bbox_xyxy": list(_BAR_BOX),
             "attributes": {"hp": hp, "max_hp": 100}, "owner_id": "robot-1", "source": _SOURCE},
        ],
    )
    return report
