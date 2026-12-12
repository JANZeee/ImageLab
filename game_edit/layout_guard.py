"""Fit a proposed standing actor to a reviewed support surface, and reserve neighbours."""

from PIL import ImageChops

from .layout_contact import _sole_spans, contact_options


def actor_contract(value, canvas, envelope):
    """Copy and validate constraints on the final, visible standing silhouette."""
    if not isinstance(value, dict) or value.keys() - {"foot_region_xyxy", "height_range_px", "protected_boxes"}:
        raise ValueError("人物位置约束只接受脚底区域、身高范围和保护区。")
    bounds = contact_options({
        "support_bbox_xyxy": value.get("foot_region_xyxy"),
        "protected_boxes": value.get("protected_boxes", []),
    }, canvas)
    foot = bounds["support_bbox_xyxy"]
    heights = value.get("height_range_px")
    if (not isinstance(heights, list) or len(heights) != 2 or any(type(n) is not int for n in heights)
            or not 1 <= heights[0] <= heights[1] <= canvas[1]):
        raise ValueError("身高范围需要两个画布内的正整数像素值。")
    l, t, r, b = envelope
    if (min(r, foot[2]) <= max(l, foot[0])
            or min(b, foot[3]) <= max(t + heights[0] - 1, foot[1])):
        raise ValueError("预定区域无法同时容纳所需人物身高和脚底位置。")
    return {"foot_region_xyxy": foot, "height_range_px": heights.copy(),
            "protected_boxes": bounds["protected_boxes"]}


def sole_geometry(alpha):
    """Estimate contact from the substantial pixels at the bottom of a standing silhouette."""
    solid = alpha.point([0] * 112 + [255] * 144)
    bounds = solid.getbbox()
    if not bounds:
        raise ValueError("人物轮廓没有足够清晰的脚底证据。")
    l, t, r, b = bounds
    body = solid.crop(bounds)
    # A full matte rectangle, detached component below the body or truncated
    # sliver is insufficient support for a standing actor's soles.
    cols, rows = body.getprojection()
    if (body.height < 4 or body.width < 2 or not all(rows) or not all(cols)
            or body.histogram()[0] < body.width * body.height * 0.01):
        raise ValueError("人物轮廓不完整或接近不透明矩形，无法验证脚底。")
    spans = []
    for points in _sole_spans(body):
        ys = sorted(y for _, y in points)
        spans.append([l + points[0][0], t + ys[round((len(ys) - 1) * 0.75)], l + points[-1][0] + 1])
    if not spans:
        raise ValueError("人物轮廓没有足够清晰的脚底证据。")
    foot = [(spans[0][0] + spans[-1][2] - 1) // 2, max(span[1] for span in spans)]
    return {"substantial_bbox_xyxy": list(bounds), "sole_spans_x_y_x2": spans, "foot_center_xy": foot}


def place_actor(trimmed, envelope, contract, resize):
    """Preserve aspect ratio, then translate by the measured sole midpoint."""
    l, t, r, b = envelope
    low, high = contract["height_range_px"]
    fl, ft, fr, fb = contract["foot_region_xyxy"]
    natural = sole_geometry(trimmed.getchannel("A"))
    nl, nt, nr, nb = natural["substantial_bbox_xyxy"]
    # Large soft tails or detached flecks make the silhouette height ambiguous.
    if (max(nt, trimmed.height - nb) > max(2, trimmed.height * .02)
            or max(nl, trimmed.width - nr) > max(2, trimmed.width * .02)):
        raise ValueError("人物素材包含远离实体的半透明像素，无法验证轮廓。")
    scale = min(((low + high) / 2) / (nb - nt), (r - l) / trimmed.width,
                (min(b, fb) - t) / trimmed.height)
    size = (max(1, round(trimmed.width * scale)), max(1, round(trimmed.height * scale)))
    layer = resize(trimmed, size)
    alpha = layer.getchannel("A")
    measured = sole_geometry(alpha)
    fx, fy = measured["foot_center_xy"]
    xmin, xmax = max(l, fl - fx), min(r - layer.width, fr - 1 - fx)
    ymin, ymax = max(t, ft - fy), min(b - layer.height, fb - 1 - fy)
    if xmin > xmax or ymin > ymax:
        raise ValueError("保持素材比例时，脚底落点与冻结布局不相容。")
    x = min(xmax, max(xmin, (fl + fr - 1) // 2 - fx))
    y = min(ymax, max(ymin, (ft + fb - 1) // 2 - fy))
    return layer, (x, y, x + layer.width, y + layer.height), {
        "native_alpha_size": list(trimmed.size), "scale": scale, "translation_xy": [x, y],
        "resized_layer_size": list(layer.size), "native_foot_center_in_trimmed_layer_xy": natural["foot_center_xy"],
    }


def observed_actor_geometry(alpha, before, after, origin, contract):
    """Measure substantial layer alpha that produced a detectable change in the delivered frame."""
    red, green, blue = ImageChops.difference(before.convert("RGB"), after.convert("RGB")).split()
    contrast = ImageChops.lighter(ImageChops.lighter(red, green), blue).point([0] * 4 + [255] * 252)
    measured = sole_geometry(ImageChops.multiply(alpha, contrast))
    x, y = origin
    l, t, r, b = measured["substantial_bbox_xyxy"]
    fl, ft, fr, fb = contract["foot_region_xyxy"]
    fx, fy = measured["foot_center_xy"]
    low, high = contract["height_range_px"]
    if not (low <= b - t <= high and fl <= x + fx < fr and ft <= y + fy < fb):
        raise ValueError("成图的可见人物身高或脚底落点超出冻结条件。")
    return {
        **contract, "status": "pass", "semantic_status": "requires_visual_review",
        "measurement": "layer_alpha_at_least_112_and_max_rgb_difference_at_least_4",
        "substantial_bbox_xyxy": [l + x, t + y, r + x, b + y],
        "visible_height_px": b - t, "foot_center_xy": [fx + x, fy + y],
        "sole_spans_x_y_x2": [[a + x, sy + y, c + x] for a, sy, c in measured["sole_spans_x_y_x2"]],
    }


def fit_grounded_person(item, canvas, ground, protected, height_range, *, padding=6):
    """Ground is a half-open *foot-centre* rectangle. Protected rects are in source pixels."""
    width, height = canvas

    def valid(rect):
        return (len(rect) == 4 and all(type(x) is int for x in rect)
                and 0 <= rect[0] < rect[2] <= width and 0 <= rect[1] < rect[3] <= height)

    if not all(valid(r) for r in [ground, item["bbox_xyxy"], *protected]):
        raise ValueError("Invalid source or contact rectangle")
    lo, hi = height_range
    if not (type(lo) is int and type(hi) is int and 0 < lo <= hi <= height and padding >= 0):
        raise ValueError("Invalid actor height or protection margin")
    l, t, r, b = item["bbox_xyxy"]
    h = min(hi, max(lo, b - t))
    w = max(1, round((r - l) * h / (b - t)))
    # Prefer the proposed feet when inside the reviewed surface. Otherwise use its
    # middle, keeping both feet away from edges of a rail, kerb or the waterline.
    gx, gy, gr, gb = ground
    x = (l + r) // 2
    y = b - 1
    if not (gx <= x < gr and gy <= y < gb):
        x, y = (gx + gr - 1) // 2, (gy + gb - 1) // 2
    box = [x - w // 2, y + 1 - h, x - w // 2 + w, y + 1]
    if not valid(box):
        raise ValueError("Grounded actor would leave the visible frame")
    for pl, pt, pr, pb in protected:
        if box[0] - padding < pr and pl < box[2] + padding and box[1] - padding < pb and pt < box[3] + padding:
            raise ValueError("Grounded actor or its inpaint margin overlaps protected content")
    return {**item, "bbox_xyxy": box}
