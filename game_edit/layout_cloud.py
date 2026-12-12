"""Generate the appearances for a frozen people layout from one Gemini image request."""

from collections.abc import Callable
from io import BytesIO
from statistics import median

from PIL import Image, ImageChops, ImageFilter, ImageOps

from . import gemini
from .catalog import MAX_PIXELS, digest
from .images import as_png
from .layout import _objects


def _sheet_prompt(instruction: str, size: tuple[int, int], objects: list[dict]) -> str:
    width, height = size
    count = len(objects)
    lines = [
        f"Create a game character sprite sheet of exactly {count} new people on a chroma-key matte.",
        (f"The input is a {width} × {height} game screenshot. Study the perspective, camera angle, "
        "rendering style, color grade, local lighting and shadow direction at each person's "
        "intended location. Use those features to render that person for insertion into the scene."),
        f"Scene direction: {instruction}",
        (f"Sheet layout: one horizontal row of {count} equally spaced cells. Center one isolated "
        "full-body figure in each cell, in the order listed below. Keep head, hands and shoes "
        "entirely inside the cell with generous margins. Shade clothing, skin and any requested gear "
        "as they would appear at this location in the reference: respect the key light's side, "
        "ambient fill, bounced ground color and camera exposure. Keep the natural variation "
        "in stance, fabric and weight distribution visible at the final pixel size."),
        ("Use ONE perfectly flat, solid, vivid magenta #FF00FF studio backing. Every exposed "
         "pixel between and around all figures, including all four borders, must use that same "
         "magenta. No magenta on people, clothing or gear, no magenta reflections or rim light. "
         "Use no gradient, texture, ground plane, cast shadow or checkerboard."),
        ("This is the body layer. The renderer handles environmental contact on the original "
        "surface separately. Show the loaded soles of the shoes. Omit the input scene, ground, panels, "
        "grid lines, lettering, labels, checkerboards and other people. Use natural body proportions. "
        "Choose poses so that each silhouette's width-to-height ratio fits its intended bounds."),
        "Cells from left to right (coordinates are on the input screenshot, origin at top left):",
    ]
    for slot, obj in enumerate(objects, 1):
        left, top, right, bottom = obj["bbox_xyxy"]
        desc = obj["description"] or "A distinct person fitting the scene direction."
        if spec := obj.get("actor_geometry"):
            lines.append(
                f"{slot}. {obj['id']}: {desc} On the reference the foot center belongs within "
                f"{spec['foot_region_xyxy']} at a projected head-to-boot height of "
                f"{spec['height_range_px']} pixels. Match the ground and camera at that location. "
                "Use natural proportions and clearly visible loaded soles."
            )
            continue
        lines.append(
            f"{slot}. {obj['id']}: {desc} Intended bounds [{left}, {top}, {right}, {bottom}], "
            f"silhouette {right - left} wide × {bottom - top} tall. Both shoes at ground level."
        )
    return "\n".join(lines)


def _foreground_spans(projection: list[int], gutter: int) -> list[tuple[int, int]]:
    """Find half-open foreground spans separated by a clear gutter of at least this width."""
    spans = []
    start = previous = None
    for coordinate, occupied in enumerate(projection):
        if not occupied:
            continue
        if previous is not None and coordinate - previous - 1 >= gutter:
            spans.append((start, previous + 1))
            start = None
        if start is None:
            start = coordinate
        previous = coordinate
    if start is not None:
        spans.append((start, previous + 1))
    return spans


def _matte_color(rgb: Image.Image) -> tuple[int, int, int]:
    sample = rgb.resize((96, 96), Image.Resampling.NEAREST)
    pixels = sample.load()
    edges = [[pixels[x, y] for x in range(x0, x1) for y in range(y0, y1)]
             for x0, y0, x1, y1 in ((0, 0, 96, 2), (0, 94, 96, 96),
                                     (0, 0, 2, 96), (94, 0, 96, 96))]
    color = tuple(round(median(channel)) for channel in zip(*(pixel for edge in edges for pixel in edge)))
    r, g, b = color
    if min(r, b) < 180 or g > 65 or abs(r - b) > 55:
        raise ValueError("素材图缺少透明背景，四边也未呈现指定的纯品红抠像底色。")
    for edge in edges:
        matching = sum(max(abs(a - b) for a, b in zip(pixel, color)) <= 22 for pixel in edge)
        if matching < len(edge) * 0.98:
            raise ValueError("素材图四边颜色不一致，无法验证纯品红抠像背景。")
    return color


def _recover_edge(pixel, key, neighbor):
    # Project the observed color onto the line from matte to nearby opaque
    # foreground. A mismatched neighbor gives a large residual (e.g. hair
    # next to a hat); use chroma excess for these thin or ambiguous details.
    delta = tuple(p - k for p, k in zip(pixel, key))
    excess = min(pixel[0], pixel[2]) - pixel[1]
    alpha = 1 - excess / (min(key[0], key[2]) - key[1])
    if neighbor is not None:
        ray = tuple(p - k for p, k in zip(neighbor, key))
        length2 = sum(v * v for v in ray)
        if length2:
            estimate = sum(a * b for a, b in zip(delta, ray)) / length2
            if max(abs(a - estimate * b) for a, b in zip(delta, ray)) < 14:
                alpha = estimate
    alpha = max(1 / 255, min(1.0, alpha))
    foreground = tuple(max(0, min(255, round(k + d / alpha))) for k, d in zip(key, delta))
    return (*foreground, round(255 * alpha))


def _remove_magenta_matte(rgba: Image.Image) -> Image.Image:
    rgb = rgba.convert("RGB")
    key = _matte_color(rgb)
    diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, key))
    dr, dg, db = diff.split()
    distance = ImageChops.lighter(ImageChops.lighter(dr, dg), db)
    background = distance.point([255] * 23 + [0] * 233)
    if background.histogram()[255] < rgb.width * rgb.height * 0.30:
        raise ValueError("素材图缺少足够连续的品红背景，无法分离人物。")
    rgba.putalpha(ImageOps.invert(background))
    # Only unmix colors adjacent to a verified matte pixel. Opaque body,
    # skin, white and black clothing keep their exact source RGB values.
    near = background.filter(ImageFilter.MaxFilter(5))
    red, green, blue = rgb.split()
    magenta = ImageChops.subtract(ImageChops.darker(red, blue), green)
    fringe = ImageChops.multiply(ImageChops.subtract(near, background),
                                 magenta.point([0] * 12 + [255] * 244))
    pixels, result, neighborhood = rgb.load(), rgba.load(), near.load()
    for pos, present in enumerate(fringe.tobytes()):
        if not present:
            continue
        y, x = divmod(pos, rgb.width)
        neighbor = None
        for radius in (2, 4, 6):
            for dx, dy in ((0,-1), (0,1), (-1,0), (1,0), (-1,-1), (1,-1), (-1,1), (1,1)):
                nx, ny = x + dx * radius, y + dy * radius
                if 0 <= nx < rgb.width and 0 <= ny < rgb.height and not neighborhood[nx, ny]:
                    neighbor = pixels[nx, ny]
                    break
            if neighbor is not None:
                break
        result[x, y] = _recover_edge(pixels[x, y], key, neighbor)
    # Slight color variation in a matte can leave isolated low-alpha flecks.
    # Retain a pixel if its 5×5 neighborhood contains either one clear pixel
    # or at least five faint pixels. Padding treats sheet corners the same as
    # interior pixels. Antialiased edges beside the figure keep their alpha.
    alpha = rgba.getchannel("A")
    support = alpha.point([0] + [1] * 63 + [5] * 192)
    padded = ImageOps.expand(support, border=2)
    totals = padded.filter(ImageFilter.Kernel((5, 5), [1] * 25, scale=1))
    local = totals.crop((2, 2, rgb.width + 2, rgb.height + 2))
    rgba.putalpha(ImageChops.multiply(alpha, local.point([0] * 5 + [255] * 251)))
    return rgba


def split_layout_sheet(sheet_png: bytes, ordered_ids: list[str]) -> dict[str, bytes]:
    """Separate a single row using transparent gutters so offset subjects remain whole."""
    if not 1 <= len(ordered_ids) <= 6 or len(set(ordered_ids)) != len(ordered_ids):
        raise ValueError("人物素材需要 1 至 6 个独立实例 ID。")
    try:
        with Image.open(BytesIO(sheet_png), formats=["PNG"]) as sheet:
            if sheet.width * sheet.height > MAX_PIXELS or sheet.is_animated:
                raise ValueError("人物素材图需要 1600 万像素以内的单帧 PNG。")
            rgba = sheet.convert("RGBA")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("人物素材图无法解码为 PNG。") from exc

    # Tiny nonzero background values can bridge every gutter and the final target
    # boxes. Discard alpha up to 3/255 and retain all other antialiased edges.
    if rgba.getchannel("A").getextrema()[0] > 3:
        rgba = _remove_magenta_matte(rgba)
    alpha = rgba.getchannel("A").point([0] * 4 + list(range(4, 256)))
    low, high = alpha.getextrema()
    if low != 0 or high < 128:
        raise ValueError("人物素材图缺少透明背景或清晰可见的前景。")
    rgba.putalpha(alpha)
    columns, _ = alpha.getprojection()
    # Locate real gaps instead of slicing at fixed fractions through limbs.
    spans = _foreground_spans(columns, max(2, rgba.width // (64 * len(ordered_ids))))
    # A JPEG chroma block at the edge of a generated sheet can survive keying.
    # Ignore only isolated, sub-block-sized bands with no opaque foreground.
    subjects = []
    for left, right in spans:
        band = alpha.crop((left, 0, right, rgba.height))
        _, top, _, bottom = band.getbbox()
        if right - left <= 8 and bottom - top <= 8 and band.getextrema()[1] < 64:
            continue
        subjects.append((left, right))
    spans = subjects
    if len(spans) != len(ordered_ids):
        raise ValueError(f"素材图分出了 {len(spans)} 个前景，冻结布局需要 {len(ordered_ids)} 个分离的人物。")

    sprites = {}
    for object_id, (left, right) in zip(ordered_ids, spans):
        band = alpha.crop((left, 0, right, rgba.height))
        _, top, _, bottom = band.getbbox()
        if left == 0 or top == 0 or right == rgba.width or bottom == rgba.height:
            raise ValueError(f"{object_id} 的前景触及素材图边缘，无法确认人物完整。")
        rows = _foreground_spans(band.getprojection()[1], max(2, rgba.height // 64))
        if len(rows) != 1:
            raise ValueError(f"{object_id} 的素材中含上下分离的前景。")
        cropped = rgba.crop((left, top, right, bottom))
        hist = cropped.getchannel("A").histogram()
        area = cropped.width * cropped.height
        if (cropped.width < 3 or cropped.height < max(4, rgba.height // 12)
                or sum(hist[128:]) < max(3, area // 16) or hist[0] <= area // 100):
            raise ValueError(f"{object_id} 的透明轮廓过小、过淡或为整块矩形，无法作为人物素材。")
        output = BytesIO()
        ImageOps.expand(cropped, border=1, fill=(0, 0, 0, 0)).save(output, "PNG")
        sprites[object_id] = output.getvalue()
    return sprites


def generate_layout_sprites(
    source: bytes, plan: dict, *, api_key: str, model: str,
    sheet_sink: Callable[[bytes], object] | None = None,
) -> dict[str, bytes]:
    """Submit the frozen scene and ordered instance descriptions, returning per-ID PNGs."""
    if plan.get("source_sha256") != digest(source):
        raise ValueError("人物素材的底图与冻结布局的摘要不符。")
    try:
        with Image.open(BytesIO(source), formats=["PNG"]) as image:
            size = image.size
            if image.is_animated or image.width * image.height > MAX_PIXELS or list(size) != plan["canvas_size"]:
                raise ValueError("底图尺寸与冻结画布不一致，或不是有效单帧。")
            image.verify()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("冻结底图无法解码为 PNG。") from exc
    objects = _objects(plan["objects"], size)
    raw = gemini.generate_from_reference(
        source, "image/png", _sheet_prompt(plan["instruction"], size, objects),
        api_key=api_key, model=model, aspect_ratio="2:3" if len(objects) == 1 else "3:2",
    )
    sheet = as_png(raw)
    if sheet_sink is not None:
        sheet_sink(sheet)
    return split_layout_sheet(sheet, [obj["id"] for obj in objects])
