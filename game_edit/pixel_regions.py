"""Pixel difference and 8-connected component primitives."""

import re

from PIL import Image, ImageChops

Box = tuple[int, int, int, int]


def context_box(image_size, bounds):
    """Crop surrounding screenshot pixels while keeping small selections at a useful scale."""
    left, top, right, bottom = bounds
    side = max(256, 2 * max(right - left, bottom - top))
    width, height = image_size
    crop_w, crop_h = min(side, width), min(side, height)
    x = min(max((left + right - crop_w) // 2, 0), width - crop_w)
    y = min(max((top + bottom - crop_h) // 2, 0), height - crop_h)
    return x, y, x + crop_w, y + crop_h


def max_channel_change(before: Image.Image, after: Image.Image) -> Image.Image:
    red, green, blue = ImageChops.difference(before, after).split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def component_boxes(mask: Image.Image, min_area: int, seeds: Image.Image | None = None) -> list[Box]:
    """Label 8-connected runs and optionally require a seed inside the component."""
    pixels = mask.tobytes()
    seed_pixels = seeds.tobytes() if seeds is not None else None
    width, height = mask.size
    previous: list[tuple[int, int, int]] = []
    active = {}
    boxes = []
    next_label = 0
    merged = {}

    def root(label: int) -> int:
        while label in merged:
            label = merged[label]
        return label

    for y in range(height):
        row = pixels[y * width:(y + 1) * width]
        current = []
        merged.clear()
        first = 0
        for span in re.finditer(b"\xff+", row):
            left, right = span.span()
            while first < len(previous) and previous[first][1] < left:
                first += 1
            index = first
            connected = set()
            while index < len(previous) and previous[index][0] <= right:
                connected.add(root(previous[index][2]))
                index += 1
            if connected:
                label = connected.pop()
            else:
                label = next_label
                next_label += 1
                active[label] = [left, y, right, y + 1, 0, seed_pixels is None]
            bounds = active[label]
            for old in connected:
                prior = active.pop(old)
                merged[old] = label
                bounds[0] = min(bounds[0], prior[0])
                bounds[1] = min(bounds[1], prior[1])
                bounds[2] = max(bounds[2], prior[2])
                bounds[4] += prior[4]
                bounds[5] |= prior[5]
            bounds[0], bounds[2], bounds[3] = min(bounds[0], left), max(bounds[2], right), y + 1
            bounds[4] += right - left
            if not bounds[5]:
                bounds[5] = seed_pixels.find(b"\xff", y * width + left, y * width + right) != -1
            current.append((left, right, label))
        previous = [(left, right, root(label)) for left, right, label in current]
        live = {label for _, _, label in previous}
        for label in active.keys() - live:
            finished = active.pop(label)
            if finished[4] >= min_area and finished[5]:
                boxes.append(tuple(finished[:4]))
    boxes.extend(tuple(box[:4]) for box in active.values() if box[4] >= min_area and box[5])
    return sorted(boxes)
