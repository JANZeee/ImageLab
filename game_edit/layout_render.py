"""Render cutouts into a frozen layout in display-oriented, half-open pixel coordinates."""

from io import BytesIO

from PIL import Image, ImageChops, ImageOps

from .catalog import MAX_PIXELS, digest
from .images import INPUT_FORMATS
from .layout_contact import build_contact, contact_options, encode_mask
from .layout_guard import actor_contract, observed_actor_geometry, place_actor

_NONZERO = [0] + [255] * 255


def _read_rgba(raw, formats, label):
    if not isinstance(raw, bytes) or not raw:
        raise ValueError(f"{label}缺少图片数据。")
    try:
        with Image.open(BytesIO(raw), formats=formats) as image:
            if image.width * image.height > MAX_PIXELS or getattr(
                image, "is_animated", False
            ):
                raise ValueError(f"{label}必须是 1600 万像素以内的单帧图片。")
            return ImageOps.exif_transpose(image).convert("RGBA")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(f"{label}图片无法解码。") from exc


def _placements(plan, size, sprites):
    canvas_size = plan.get("canvas_size") if isinstance(plan, dict) else None
    if (
        not isinstance(canvas_size, (tuple, list))
        or any(type(n) is not int for n in canvas_size)
        or tuple(canvas_size) != size
    ):
        raise ValueError("布局的画布尺寸与原图的显示尺寸不符。")
    objects = plan.get("objects")
    if not isinstance(objects, list) or not objects:
        raise ValueError("布局中至少需要一个人物框。")
    placements = {}
    for obj in objects:
        if not isinstance(obj, dict) or obj.get("category") != "people":
            raise ValueError("布局只接受 people 类别的人物框。")
        oid = obj.get("id")
        if not isinstance(oid, str) or not oid.strip() or oid in placements:
            raise ValueError("每个人物框需要唯一的实例 ID。")
        box = obj.get("bbox_xyxy")
        if (
            not isinstance(box, (tuple, list))
            or len(box) != 4
            or any(type(n) is not int for n in box)
        ):
            raise ValueError(f"{oid} 的布局框必须是四个整数像素坐标。")
        left, top, right, bottom = box
        if not (0 <= left < right <= size[0] and 0 <= top < bottom <= size[1]):
            raise ValueError(f"{oid} 的布局框超出画布或为空。")
        for x1, y1, x2, y2 in placements.values():
            if left < x2 and x1 < right and top < y2 and y1 < bottom:
                raise ValueError(f"{oid} 与其他人物框重叠。")
        placements[oid] = tuple(box)
    if not isinstance(sprites, dict) or placements.keys() != sprites.keys():
        raise ValueError("素材的实例 ID 必须与布局中的人物一一对应。")
    return placements


def _trim_sprite(raw, oid):
    sprite = _read_rgba(raw, ["PNG"], oid)
    alpha = sprite.getchannel("A")
    histogram = alpha.histogram()
    # A pinhole in an opaque generated backdrop or near-transparent encoding
    # noise is insufficient evidence of an isolated subject.
    if histogram[0] * 100 < sprite.width * sprite.height or not any(histogram[16:]):
        raise ValueError(f"{oid} 需要包含透明背景和可见前景的 PNG 素材。")
    trimmed = sprite.crop(alpha.getbbox())
    if min(trimmed.size) < 2:
        raise ValueError(f"{oid} 的素材前景过小，无法辨认人物轮廓。")
    return trimmed


def _resize_sprite(trimmed, size):
    if trimmed.size != size:
        # Interpolate premultiplied colors. Bilinear filtering keeps soft edges
        # without introducing oscillating alpha halos around the silhouette.
        trimmed = (
            trimmed.convert("RGBa")
            .resize(size, Image.Resampling.BILINEAR)
            .convert("RGBA")
        )
    return trimmed


def _fit_sprite(raw, oid, size):
    return _resize_sprite(_trim_sprite(raw, oid), size)


def project_sprite(raw, obj, canvas):
    """Resolve a frozen exact box or an opt-in standing actor envelope."""
    box = tuple(obj["bbox_xyxy"])
    l, t, r, b = box
    if "actor_geometry" not in obj:
        return _fit_sprite(raw, obj["id"], (r - l, b - t)), box, None
    contract = actor_contract(obj["actor_geometry"], canvas, box)
    layer, rect, transform = place_actor(_trim_sprite(raw, obj["id"]), box, contract, _resize_sprite)
    return layer, rect, {**contract, "transform": transform}


def _verify_instance(before, after, alpha, oid, box, *, contract=None):
    # Measure independently on the decoded final PNG and the original. A pixel
    # changed in any RGBA channel counts, including alpha-only differences.
    red, green, blue, opacity = ImageChops.difference(before, after).split()
    delta = ImageChops.lighter(
        ImageChops.lighter(red, green), ImageChops.lighter(blue, opacity)
    )
    alpha_bounds, visible_bounds = alpha.getbbox(), delta.getbbox()
    expected = (0, 0, before.width, before.height)
    if not visible_bounds:
        raise ValueError(f"{oid} 合成后没有可见变化。")
    if contract is None and (alpha_bounds != expected or visible_bounds != expected):
        raise ValueError(f"{oid} 的成图可见范围与预先确定的布局框不一致。")
    changed = delta.point(_NONZERO)
    support = alpha.point(_NONZERO)
    if ImageChops.subtract(changed, support).getbbox():
        raise ValueError(f"{oid} 的透明区域出现了背景变化。")
    x, y = box[:2]
    obj = {
        "id": oid,
        "category": "people",
        "bbox_xyxy": [
            x + visible_bounds[0],
            y + visible_bounds[1],
            x + visible_bounds[2],
            y + visible_bounds[3],
        ],
        "alpha_bbox_xyxy": [
            x + alpha_bounds[0],
            y + alpha_bounds[1],
            x + alpha_bounds[2],
            y + alpha_bounds[3],
        ],
        "alpha_nonzero_pixels": support.histogram()[255],
        "changed_pixels": changed.histogram()[255],
    }
    if contract is not None:
        obj["actor_geometry"] = {
            **observed_actor_geometry(alpha, before, after, (x, y), contract),
            "alpha_bbox_xyxy": obj["alpha_bbox_xyxy"], "visible_bbox_xyxy": obj["bbox_xyxy"],
        }
    return obj


def render_layout(
    source: bytes, plan: dict, sprites: dict[str, bytes], *, ground_contact=None, mask_sink=None
) -> tuple[bytes, dict]:
    """Composite one transparent PNG per planned ID. Return lossless PNG bytes and pixel evidence.

    Legacy exact boxes must be filled. An actor_geometry contract instead places
    an undistorted cutout inside the envelope and checks the final visible soles.
    """
    original = _read_rgba(source, list(INPUT_FORMATS), "原图")
    envelopes = _placements(plan, original.size, sprites)
    placements, layers, contracts = {}, {}, {}
    for obj in plan["objects"]:
        oid = obj["id"]
        layers[oid], placements[oid], contracts[oid] = project_sprite(sprites[oid], obj, original.size)
    alphas = {oid: layer.getchannel("A") for oid, layer in layers.items()}
    guarded = any(contracts.values())
    exclusions = [rect for spec in contracts.values() if spec for rect in spec["protected_boxes"]]
    context = plan.get("context_objects", [])
    if guarded:
        for oid, alpha in alphas.items():
            x, y = placements[oid][:2]
            for l, t, r, b in [*exclusions, *(obj["bbox_xyxy"] for obj in context)]:
                # Clip to the local layer before cropping a potentially much larger frame rectangle.
                region = max(0, l - x), max(0, t - y), min(alpha.width, r - x), min(alpha.height, b - y)
                if region[0] < region[2] and region[1] < region[3] and alpha.crop(region).getbbox():
                    raise ValueError(f"{oid} 的人物轮廓与冻结保护区相交。")
    ground = contact_options(ground_contact, original.size)
    background = original
    if ground is not None:
        background, shadow, body, contact = build_contact(
            original, placements, alphas, ground, [*context, *({"bbox_xyxy": rect} for rect in exclusions)]
        )
    elif guarded:
        body = Image.new("L", original.size)
        for oid, alpha in alphas.items():
            body.paste(alpha, placements[oid][:2])
    canvas = background.copy()
    for oid, layer in layers.items():
        canvas.alpha_composite(layer, placements[oid][:2])
    encoded = BytesIO()
    canvas.save(encoded, format="PNG", exif=original.getexif())
    canvas.close()
    result = encoded.getvalue()

    objects = []
    measurements = {}
    with Image.open(BytesIO(result)) as decoded:
        if ground is not None or guarded:
            delta = ImageChops.difference(original, decoded).split()
            changed = ImageChops.lighter(ImageChops.lighter(delta[0], delta[1]),
                                         ImageChops.lighter(delta[2], delta[3])).point(_NONZERO)
            outside_body = ImageChops.subtract(changed, body.point(_NONZERO))
            outside_allowed = (ImageChops.subtract(outside_body, shadow.point(_NONZERO))
                               if ground is not None else outside_body)
            protected_count = outside_allowed.histogram()[255]
            if protected_count:
                raise ValueError("人物和地面接触蒙版以外出现了像素变化。")
            outside_boxes = outside_body.copy()
            for box in envelopes.values():
                outside_boxes.paste(0, box)
            measurements = {
                **({"ground_contact": contact} if ground is not None else {}),
                "outside_body_box_changed_pixels": outside_boxes.histogram()[255],
                "outside_body_alpha_changed_pixels": outside_body.histogram()[255],
                "outside_allowed_support_changed_pixels": protected_count,
            }
        for oid, box in placements.items():
            before = background.crop(box)
            after = decoded.crop(box)
            obj = _verify_instance(before, after, alphas[oid], oid, box, contract=contracts[oid])
            if contracts[oid]:
                expected = Image.alpha_composite(before, layers[oid])
                if ImageChops.difference(expected, after).getbbox(alpha_only=False):
                    raise ValueError(f"{oid} 的成图与受约束的人物图层不符。")
                obj["planned_bbox_xyxy"] = list(envelopes[oid])
                obj["layer_bbox_xyxy"] = list(box)
            obj["sprite_sha256"] = digest(sprites[oid])
            objects.append(obj)
            # Restore the verified rectangle only on this verification copy.
            decoded.paste(before, box)
        if ImageChops.difference(background, decoded).getbbox(alpha_only=False):
            raise ValueError("预定布局框以外出现了像素变化。")

    if ground is not None and mask_sink is not None:
        mask_sink({"shadow.png": encode_mask(shadow), "alpha.png": encode_mask(body)})
    elif guarded and mask_sink is not None:
        mask_sink({"alpha.png": encode_mask(body)})
    return result, {
        "canvas_size": list(original.size),
        "coordinate_system": "absolute_pixels_xyxy_half_open",
        "source_sha256": digest(source),
        "image_sha256": digest(result),
        "target_ids": list(placements),
        "objects": objects,
        # Retain the original meaning of this field (outside the frozen boxes).
        "outside_changed_pixels": measurements.get("outside_body_box_changed_pixels", 0),
        **measurements,
    }
