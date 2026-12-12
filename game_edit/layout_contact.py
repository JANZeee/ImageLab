"""A separate, bounded ground layer for standing cutouts on an opaque surface."""

from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

from .catalog import digest

METHOD = "sole_contact_v2"


def contact_options(value, size):
    if value is None:
        return None
    if not isinstance(value, dict) or value.keys() - {"support_bbox_xyxy", "protected_boxes"}:
        raise ValueError("地面接触设置仅接受支撑区和保护区。")

    def box(rect):
        if (not isinstance(rect, list) or len(rect) != 4 or any(type(v) is not int for v in rect)
                or not (0 <= rect[0] < rect[2] <= size[0] and 0 <= rect[1] < rect[3] <= size[1])):
            raise ValueError("支撑区和保护区需要画布内的半开整数像素框。")
        return rect.copy()

    protected = value.get("protected_boxes", [])
    if not isinstance(protected, list) or len(protected) > 128:
        raise ValueError("地面接触保护区列表无效。")
    return {
        **({"support_bbox_xyxy": box(value["support_bbox_xyxy"])} if "support_bbox_xyxy" in value else {}),
        "protected_boxes": [box(rect) for rect in protected],
    }


def encode_mask(mask):
    stream = BytesIO()
    mask.save(stream, format="PNG")
    return stream.getvalue()


def apply_contact(original, opacity):
    # Multiplication attenuates the existing gravel/grass/floor texture. Preserve
    # the source alpha and RGB values exactly wherever the opacity is zero.
    shaded = Image.composite(Image.new("RGB", original.size), original.convert("RGB"), opacity)
    shaded.putalpha(original.getchannel("A"))
    return shaded


def _sole_spans(alpha):
    # Each occupied column contributes its lowest substantial shoe pixel. Splitting
    # at clear gaps retains separate shoes and their actual (possibly staggered) y.
    bottom_band = max(1, round(alpha.height * 0.075))
    threshold = alpha.crop((0, alpha.height - bottom_band, alpha.width, alpha.height)).point(
        [0] * 112 + [255] * 144
    )
    columns, _ = threshold.getprojection()
    spans, points = [], []
    for x, occupied in enumerate(columns):
        if occupied:
            extent = threshold.crop((x, 0, x + 1, bottom_band)).getbbox()
            points.append((x, alpha.height - bottom_band + extent[3] - 1))
        elif points:
            spans.append(points)
            points = []
    if points:
        spans.append(points)
    return [points for points in spans if len(points) >= max(1, round(alpha.width * 0.03))]


def _foot_layer(original, alpha, box):
    left, top, right, bottom = box
    width, height = alpha.size
    x_pad = max(2, round(width * 0.45))
    depth = max(2, round(height * 0.065))
    rect = (max(0, left - x_pad), max(0, bottom - 2 * depth),
            min(original.width, right + x_pad), min(original.height, bottom + depth))
    patch_size = (rect[2] - rect[0], rect[3] - rect[1])
    contact = Image.new("L", patch_size)
    penumbra = Image.new("L", patch_size)
    spans = _sole_spans(alpha)

    # A horizontal difference in nearby ground brightness only biases the *short*
    # contact penumbra. A uniform floor yields a symmetric contact shadow.
    floor = original.crop(rect).convert("L")
    mid = (left + right) // 2 - rect[0]
    foot_y = bottom - 1 - rect[1]
    y0 = max(0, foot_y - max(1, depth // 3))
    y1 = min(floor.height, foot_y + max(2, depth // 2))
    left_sample = floor.crop((0, y0, max(1, mid - width // 4), y1))
    right_sample = floor.crop((min(floor.width - 1, mid + width // 4), y0, floor.width, y1))
    a, b = (ImageStat.Stat(sample).median[0] for sample in (left_sample, right_sample))
    bias = max(-1.0, min(1.0, (a - b) / max(18, 0.12 * (a + b) / 2)))
    sweep = bias * x_pad * 0.86
    elevation = max(1.0, depth * 0.45)
    near = ImageDraw.Draw(contact)
    broad = ImageDraw.Draw(penumbra)
    anchors = []
    for points in spans:
        # The lowest quarter of the outline is in contact. Sloping upper edges
        # of a boot tip should not produce a dark outline up the side of the leg.
        sole_y = sorted(y for _, y in points)[round((len(points) - 1) * 0.75)]
        sole = [(left + x - rect[0], top + max(y, sole_y - 1) - rect[1]) for x, y in points]
        anchors.append([left + points[0][0], top + sole_y, left + points[-1][0] + 1])
        near.line(sole + [sole[-1]], fill=158, width=max(2, round(depth * 0.49)))
        # Stamp far to near so the grounding attenuates monotonically away
        # from the actual soles. Blur only opacity, never the underlying floor.
        steps = max(2, min(48, round(max(abs(sweep), elevation))))
        for i in range(steps, -1, -1):
            t = i / steps
            line = [(round(x + sweep * t), round(y + elevation * t)) for x, y in sole]
            broad.line(line + [line[-1]], fill=round(94 * (1 - t ** 1.5)),
                       width=max(2, round(depth * (0.7 + 0.25 * t))))
    opacity = ImageChops.screen(contact.filter(ImageFilter.GaussianBlur(max(0.5, depth * 0.11))),
                               penumbra.filter(ImageFilter.GaussianBlur(max(0.8, depth * 0.24))))
    return rect, opacity, {"footprint_limit_xyxy": list(rect), "sole_spans_x_y_x2": anchors,
                           "left_right_ground_luma_median": [a, b],
                           "lateral_penumbra_offset_px": round(sweep, 2)}


def build_contact(original, placements, alphas, options, context):
    body = Image.new("L", original.size)
    shadow = Image.new("L", original.size)
    details = {}
    protected = [*options["protected_boxes"], *(o["bbox_xyxy"] for o in context)]
    for oid, rect in placements.items():
        body.paste(alphas[oid], rect[:2])
        bounds, local, details[oid] = _foot_layer(original, alphas[oid], rect)
        def local_box(rect):
            return (rect[0] - bounds[0], rect[1] - bounds[1],
                    rect[2] - bounds[0], rect[3] - bounds[1])

        # Soften toward a reviewed boundary from its inside. A plain crop
        # would leave a straight-edged band where a penumbra meets that boundary.
        guard = Image.new("L", local.size, 255)
        if "support_bbox_xyxy" in options:
            guard.paste(0, (0, 0, *local.size))
            guard.paste(255, local_box(options["support_bbox_xyxy"]))
        for exclusion in protected:
            guard.paste(0, local_box(exclusion))
        radius = max(1, min(8, round(alphas[oid].height * 0.016)))
        taper = guard.filter(ImageFilter.MinFilter(2 * radius + 1)).filter(ImageFilter.BoxBlur(radius))
        local = ImageChops.multiply(local, ImageChops.darker(guard, taper))
        shadow.paste(ImageChops.lighter(shadow.crop(bounds), local), bounds)
    for rect in protected:
        if body.crop(rect).getbbox():
            raise ValueError("人物轮廓与保护区相交，请调整位置。")
    shadow.paste(0, mask=body.point([0] + [255] * 255))
    shadow.paste(0, mask=original.getchannel("A").point([255] * 255 + [0]))
    raw = encode_mask(shadow)
    return apply_contact(original, shadow), shadow, body, {
        "method": METHOD, "options": options, "objects": details,
        "status": "applied" if shadow.getbbox() else "no_visible_ground_support",
        "shadow_opacity_sha256": digest(raw), "shadow_nonzero_pixels": sum(shadow.histogram()[1:]),
        "shadow_bbox_xyxy": list(shadow.getbbox()) if shadow.getbbox() else None,
    }
