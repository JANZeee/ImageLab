"""Recover candidate object extents from aligned frames and recurring edges."""

from collections import defaultdict
from math import hypot

from PIL import Image, ImageFilter

from .pixel_regions import Box, component_boxes, max_channel_change


def _change_regions(before, after, params):
    difference = max_channel_change(before, after)
    hist = difference.histogram()
    n = before.width * before.height
    low, high = params["low_threshold"], params["channel_threshold"]
    if sum(hist[low:]) > n * 0.35:
        # Re-encoding introduces widespread residuals that largely cancel under
        # spatial averaging. Local coherent edits can survive the same filter.
        blur = ImageFilter.BoxBlur(params["blur_radius"])
        smooth = max_channel_change(before.filter(blur), after.filter(blur))
        smooth_hist = smooth.histogram()
        energy = sum(i * count for i, count in enumerate(hist))
        smooth_energy = sum(i * count for i, count in enumerate(smooth_hist))
        if smooth_energy < 0.65 * energy:
            # A large inserted foreground also occupies the upper percentiles.
            # Estimate the noise floor from the median and its absolute deviation.
            def median(histogram):
                remaining = (n + 1) // 2
                for value, count in enumerate(histogram):
                    remaining -= count
                    if remaining <= 0:
                        return value
                raise ValueError("empty residual histogram")

            center = median(smooth_hist)
            deviations = [0] * 256
            for value, count in enumerate(smooth_hist):
                deviations[abs(value - center)] += count
            floor = center + 3 * median(deviations)
            high = max(high, 2 * floor + 1)
            low = max(low, (high + 1) // 2, floor + 1)
            difference = smooth
    weak = difference.point([255 * (i >= low) for i in range(256)])
    seeds = difference.point([255 * (i >= high) for i in range(256)])
    k = params["closing_window"]
    closed = weak.filter(ImageFilter.MaxFilter(k)).filter(ImageFilter.MinFilter(k))
    return component_boxes(closed, params["min_area_px"], seeds), weak


def _flat_patch(image, box):
    return all(hi - lo <= 5 for lo, hi in image.crop(box).getextrema())


def _enclosing_frame(before, after, box):
    x, y, r, d = box
    w, height = r - x, d - y
    # A flat changed span can be the updated fill of a rectangular indicator.
    # Read intact rails in the candidate itself, including the two end caps.
    if w < height or not _flat_patch(after, box) or not _flat_patch(before, box):
        return box
    mid_x, mid_y = (x + r - 1) // 2, (y + d - 1) // 2
    pixels = after.load()
    margin = min(max(6, height * 2), 32)
    max_span = max(256, w * 8)

    def edges(row):
        color = pixels[mid_x, row]
        left = right = mid_x
        while left > 0 and mid_x - left < max_span and pixels[left - 1, row] == color:
            left -= 1
        while (
            right + 1 < after.width
            and right - mid_x < max_span
            and pixels[right + 1, row] == color
        ):
            right += 1
        return color, left, right + 1

    lower = {}
    for bottom in range(d, min(after.height, d + margin)):
        lower[edges(bottom)] = bottom
    for top in range(max(0, y - margin), y):
        rail = edges(top)
        color, left, right = rail
        if rail not in lower or left > x or right < r or right - left < w:
            continue
        # Rounded corners may inset the top edge by a few pixels.
        bottom = lower[rail]
        if (
            top == 0
            or bottom + 1 == after.height
            or pixels[mid_x, top - 1] == color
            or pixels[mid_x, bottom + 1] == color
        ):
            continue
        inset = min(4, (bottom - top) // 3)
        lcap = next(
            (
                i
                for i in range(left, max(-1, left - inset - 1), -1)
                if pixels[i, mid_y] == color
            ),
            None,
        )
        rcap = next(
            (
                i
                for i in range(right - 1, min(after.width, right + inset))
                if pixels[i, mid_y] == color
            ),
            None,
        )
        if lcap is None or rcap is None or lcap >= x or rcap < r:
            continue
        # Require the end caps and rails to precede the edit as well.
        support = [(lcap, mid_y), (rcap, mid_y), (mid_x, top), (mid_x, bottom)]
        if all(before.getpixel(pos) == color for pos in support):
            return lcap, top, rcap + 1, bottom + 1
    return box


def _join_radial_fragments(boxes, after, mask):
    if len(boxes) < 4:
        return boxes
    # Index small, near-monochrome pieces. Each central island can propose a
    # compact group of same-color neighbors distributed around it.
    cell = 64
    buckets = defaultdict(list)
    points = {}
    for i, (x, y, r, d) in enumerate(boxes):
        if max(r - x, d - y) > cell:
            continue
        box = boxes[i]
        crop = after.crop(box)
        pixels = crop.load()
        values = [
            pixels[n % crop.width, n // crop.width]
            for n, ink in enumerate(mask.crop(box).tobytes())
            if ink
        ]
        if not values:
            continue
        # The first ink color is a cheap candidate for a near-uniform fragment.
        color = values[0]
        if values.count(color) < 0.8 * len(values):
            continue
        cx, cy = (x + r) / 2, (y + d) / 2
        points[i] = cx, cy, color
        buckets[(int(cx) // cell, int(cy) // cell)].append(i)
    joined = []
    used = set()
    for i, (cx, cy, _) in points.items():
        if i in used:
            continue
        x, y, r, d = boxes[i]
        reach = min(cell, max(12, 6 * max(r - x, d - y)))
        rings = defaultdict(list)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in buckets.get((int(cx) // cell + dx, int(cy) // cell + dy), ()):
                    if j == i or j in used:
                        continue
                    px, py, col = points[j]
                    distance = hypot(px - cx, py - cy)
                    if distance <= reach:
                        rings[col].append((j, px - cx, py - cy, distance))
        for members in rings.values():
            if len(members) < 3:
                continue
            quadrants = {(dx >= 0, dy >= 0) for _, dx, dy, _ in members}
            radii = [dist for _, _, _, dist in members]
            if len(quadrants) < 3 or min(radii) < 0.7 * max(radii):
                continue
            ids = [i, *(j for j, _, _, _ in members)]
            left, top, right, bottom = zip(*(boxes[j] for j in ids))
            joined.append((min(left), min(top), max(right), max(bottom)))
            used.update(ids)
            break
    return sorted(joined + [box for i, box in enumerate(boxes) if i not in used])


def object_regions(before: Image.Image, after: Image.Image, params: dict) -> list[Box]:
    boxes, weak_mask = _change_regions(before, after, params)
    joined = _join_radial_fragments(boxes, after, weak_mask)
    return sorted({_enclosing_frame(before, after, box) for box in joined})
