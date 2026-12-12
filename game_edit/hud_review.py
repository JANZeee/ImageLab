"""Read a registered white horizontal health track independently of the requested endpoint."""

from hashlib import sha256

from PIL import ImageChops, ImageStat

from .bar_pixels import _checked_box, _display
from .intent import parse_bar_intent


def hud_registration(instruction, geometry, size):
    """Bind a complete, initially full white track and a narrow mutable neighborhood."""
    request = parse_bar_intent(instruction)
    if (
        request.kind != "health"
        or request.previous != 100
        or request.selector not in {"", "选中", "所选", "当前", "该", "这个"}
        or (request.direction == "increase" and request.requested < 100)
    ):
        raise ValueError("白色血条读数需要从 100% 调至目标值的单条指令，例如 Set health from 100% to 65%。")
    if not isinstance(geometry, dict) or set(geometry) != {"track_xyxy", "support_xyxy"}:
        raise ValueError("请提供完整槽的读数框与允许变化的局部框。")
    track = _checked_box(geometry["track_xyxy"], size)
    support = _checked_box(geometry["support_xyxy"], size)
    x, y, r, b = track
    sx, sy, sr, sb = support
    w, h = r - x, b - y
    if not (
        3 <= h <= 80
        and max(50, 5 * h) <= w <= 4096
        and x >= 2
        and r <= size[0] - 2
        and sx <= x < r <= sr
        and sy <= y < b <= sb
        and max(x - sx, sr - r, y - sy, sb - b) <= h
    ):
        raise ValueError("完整水平读数框须包含至少 50 列和 3 行，允许变化框的外扩上限为一个读数框高度。")
    return {"track_xyxy": list(track), "support_xyxy": list(support)}, request


def _split(row):
    """Fit all possible left-filled/right-empty boundaries, including tied extrema."""
    loss = best = sum(row)
    left = right = 0
    for k, filled in enumerate(row, 1):
        loss += -1 if filled else 1
        if loss < best:
            best, left, right = loss, k, k
        elif loss == best:
            right = k
    return left, right, best


def _threshold_input(crop):
    rgb = crop.convert("RGB")
    rgb_bytes = rgb.tobytes()
    colors = (rgb_bytes[i : i + 3] for i in range(0, len(rgb_bytes), 3))
    return rgb.convert("L").tobytes(), [max(color) - min(color) <= 65 for color in colors]


def _profile(frame, track):
    crop = frame.crop(track)
    w, h = crop.size
    luma, neutral = _threshold_input(crop)
    estimates, low, high = [], w, 0
    good_rows = None
    anchored = True
    for threshold in (145, 155, 165):
        lit = [n and v >= threshold for n, v in zip(neutral, luma, strict=True)]
        rows = [lit[i : i + w] for i in range(0, w * h, w)]
        columns = [sum(col) * 2 >= h for col in zip(*rows, strict=True)]
        # Fitting an endpoint alone can misread a detached bright segment of
        # scenery as a longer fill. Allow one antialiased column at the origin.
        anchored = anchored and any(columns[:2])
        left, right, loss = _split(columns)
        k = (left + right) // 2
        estimates.append(k)
        low, high = min(low, left), max(high, right)
        if threshold == 155:
            good_rows = 0
            for row in rows:
                a, b, errors = _split(row)
                if errors <= 0.06 * w and max(abs(a - k), abs(b - k)) <= 0.03 * w:
                    good_rows += 1
            agreement = 1 - loss / w
    return {
        "filled_pixels": estimates[1],
        "capacity_pixels": w,
        "observed_percent": 100 * estimates[1] / w,
        "agreement": agreement,
        "agreeing_rows": good_rows,
        "sampled_rows": h,
        "boundary_range_px": [low, high],
        "confident": (
            crop.getchannel("A").getextrema() == (255, 255)
            and agreement >= 0.94
            and good_rows >= 0.75 * h
            and (high - low) <= 0.03 * w
            and anchored
            and estimates[1] > 0
        ),
    }


def _vertical_edges(frame, bounds, anchor):
    """Find the two transitions surrounding a majority-lit retained interior on each threshold."""
    crop = frame.crop(bounds)
    luma, neutral = _threshold_input(crop)
    w = crop.width
    spans = []
    for threshold in (145, 155, 165):
        white = [ok and v >= threshold for ok, v in zip(neutral, luma, strict=True)]
        lit = [sum(white[i : i + w]) >= 0.75 * w for i in range(0, len(white), w)]
        row = anchor - bounds[1]
        if not lit[row]:
            return None
        top, bottom = row, row + 1
        while top > 0 and lit[top - 1]:
            top -= 1
        while bottom < len(lit) and lit[bottom]:
            bottom += 1
        # At least one observed unlit row on both sides is needed to locate an edge.
        if top == 0 or bottom == len(lit):
            return None
        spans.append((bounds[1] + top, bounds[1] + bottom))
    if any(max(edges) - min(edges) > 2 for edges in zip(*spans, strict=True)):
        return None
    return spans


def _vertical_registration(original, final, track, support, common_fill):
    x, y, _, b = track
    height = b - y
    bounds = (
        x + round(0.1 * common_fill),
        max(0, support[1] - height),
        x + round(0.75 * common_fill),
        min(original.height, support[3] + height),
    )
    evidence = {
        "status": "unverified",
        "sample_xyxy": list(bounds),
        "sampled_columns": bounds[2] - bounds[0],
        "reason": "两张图中的保留白条未出现可重复定位的上下边界。",
    }
    if evidence["sampled_columns"] < 8:
        return evidence
    anchor = (y + b) // 2
    baseline = _vertical_edges(original, bounds, anchor)
    actual = _vertical_edges(final, bounds, anchor)
    if not baseline or not actual:
        return evidence
    tolerance = max(2, round(0.1 * (baseline[1][1] - baseline[1][0])))
    offsets = [(a - c, b - d) for (a, b), (c, d) in zip(actual, baseline, strict=True)]
    evidence.update(
        original_y=baseline[1],
        output_y=actual[1],
        offset_y_px=offsets[1],
        threshold_offsets_px=offsets,
        tolerance_px=tolerance,
    )
    if all(max(abs(k) for k in pair) <= tolerance for pair in offsets):
        return {**evidence, "status": "pass", "reason": "保留填充段的上下边界在原图容差内。"}
    if any(min(edge) > tolerance or max(edge) < -tolerance for edge in zip(*offsets, strict=True)):
        return {**evidence, "status": "fail", "reason": "保留填充段的上下边界发生了超出容差的位移。"}
    return evidence


def measure_registered_health(before, after, instruction, geometry):
    """Return fail, pass or an explicit abstention with original and delivered frame bindings."""
    evidence = {
        "status": "unverified",
        "before_sha256": sha256(before).hexdigest(),
        "after_sha256": sha256(after).hexdigest(),
        "tolerance_percent": 5,
    }
    original, final = _display(before), _display(after)
    if original.size != final.size:
        return {**evidence, "reason": "原图和成图的显示尺寸不一致。"}
    try:
        boxes, request = hud_registration(instruction, geometry, original.size)
    except (TypeError, ValueError) as error:
        return {**evidence, "reason": str(error)}
    track = boxes["track_xyxy"]
    before_read = _profile(original, track)
    after_read = _profile(final, track)
    diff = ImageChops.difference(original, final)
    diff.paste((0, 0, 0, 0), tuple(boxes["support_xyxy"]))
    unchanged = diff.getbbox(alpha_only=False) is None
    x, y, r, b = track
    # Strong source transitions at BOTH ends protect against registering a
    # subsegment of a longer white bar, or an all-white patch of scenery.
    grey = original.convert("L")

    def level(a, z):
        return ImageStat.Stat(grey.crop((a, y, z, b))).mean[0]

    edge = [level(x, x + 2) - level(x - 2, x), level(r - 2, r) - level(r, r + 2)]
    calibrated = before_read["confident"] and before_read["observed_percent"] >= 98 and min(edge) >= 25
    evidence.update(
        **boxes,
        requested_percent=request.requested,
        source_profile=before_read,
        output_profile=after_read,
        source_calibrated=calibrated,
        source_edge_contrast=edge,
        outside_support_unchanged=unchanged,
        previous_filled_pixels=before_read["filled_pixels"],
        filled_pixels=after_read["filled_pixels"],
        observed_percent=after_read["observed_percent"],
        capacity_pixels=after_read["capacity_pixels"],
    )
    if not unchanged:
        return {**evidence, "status": "fail", "reason": "允许变化框外存在像素差异。"}
    if not calibrated:
        return {**evidence, "reason": "原图未通过满条比例、两端对比度或逐行一致性校准。"}
    if not after_read["confident"]:
        return {**evidence, "reason": "成图的单段白色填充在多行或多个亮度阈值下无法稳定定位。"}
    evidence["vertical_registration"] = _vertical_registration(
        original,
        final,
        track,
        boxes["support_xyxy"],
        min(before_read["filled_pixels"], after_read["filled_pixels"]),
    )
    # Include threshold sensitivity: a borderline reading cannot silently pass.
    low, high = [100 * k / after_read["capacity_pixels"] for k in after_read["boundary_range_px"]]
    lower, upper = request.requested - 5, request.requested + 5
    if lower <= low and high <= upper:
        return {**evidence, "status": "pass", "reason": "稳定读数在请求值的 ±5 个百分点内。"}
    if high < lower or low > upper:
        return {**evidence, "status": "fail", "reason": "稳定读数超出请求值的 ±5 个百分点。"}
    return {**evidence, "reason": "不同亮度阈值下的边界读数跨过了容差界限。"}
