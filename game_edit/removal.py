"""Remove a selected region with Gemini and preserve all unselected pixels."""

import base64
import json
from functools import partial
from io import BytesIO

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

from . import gemini
from .catalog import MAX_PIXELS, MAX_UPLOAD, Catalog, RevisionConflict, digest, reference_objects
from .images import INPUT_FORMATS
from .model_policy import checked_model, gemini_key, image_model, provider_for
from .pixel_regions import component_boxes, context_box, max_channel_change


def _png(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _checked_box(box, size):
    if (
        not isinstance(box, list)
        or len(box) != 4
        or any(type(v) is not int for v in box)
        or not (0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1])
    ):
        raise ValueError("移除框必须是图像内的四个整数坐标，且面积大于零。")
    return tuple(box)


def _read_mask(value, size):
    if not isinstance(value, str) or not value.startswith("data:image/png;base64,"):
        raise ValueError("移除掩膜需要白色选区的 PNG 图片。")
    encoded = value.partition(",")[2]
    if len(encoded) > (MAX_UPLOAD + 2) // 3 * 4:
        raise ValueError("每张图片最多 8 MiB。")
    data = base64.b64decode(encoded, validate=True)
    if len(data) > MAX_UPLOAD:
        raise ValueError("每张图片最多 8 MiB。")
    try:
        with Image.open(BytesIO(data), formats=["PNG"]) as image:
            if image.width * image.height > MAX_PIXELS or getattr(
                image, "is_animated", False
            ):
                raise ValueError("掩膜必须是 1600 万像素以内的单帧图片。")
            rgba = ImageOps.exif_transpose(image).convert("RGBA")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("无法读取移除掩膜。") from exc
    if rgba.size != size:
        raise ValueError("掩膜尺寸必须与底图完全一致。")
    return ImageChops.multiply(rgba.convert("L"), rgba.getchannel("A")).point(
        [0] * 128 + [255] * 128
    )


def _dilate(mask, radius):
    # A square dilation is separable. Each offset grows a contiguous interval
    # up to threefold and zero-fill clips it to the image, even at its edges.
    for dx, dy in ((1, 0), (0, 1)):
        grown = 0
        while grown < radius:
            step = min(2 * grown + 1, radius - grown)
            expanded = mask
            for sign in (-1, 1):
                shifted = Image.new("L", mask.size)
                shifted.paste(mask, (sign * dx * step, sign * dy * step))
                expanded = ImageChops.lighter(expanded, shifted)
            mask = expanded
            grown += step
    return mask


def _input_annotations(source, frame, image_sha, revision):
    parent = source.parent
    reference, verified = reference_objects(parent, frame)
    return {"image_sha256": image_sha, "case_id": source.origin.get("parent_case_id"), "frame": frame,
            "label_revision": revision, "has_object_reference": reference and len(parent.get("objects", [])) == len(verified),
            "annotation_source": parent.get("annotation_source") if reference else None, "objects": list(verified.values())}


def _annotation_checksum(snapshot):
    return digest(json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def _selection(payload, objects, size, padding):
    modes = [key for key in ("target_id", "bbox_xyxy", "mask_image") if key in payload]
    if len(modes) != 1:
        raise ValueError("请选择一个已保存对象、绘制一个框或提供一张移除掩膜。")
    mode = modes[0]
    ids = set()
    geometry = {
        "selection": mode,
        "coordinate_system": "absolute_pixels_xyxy_half_open",
    }
    if mode == "mask_image":
        raw = _read_mask(payload["mask_image"], size)
    else:
        if mode == "target_id":
            target = payload["target_id"]
            if not isinstance(target, str) or not any(
                o["id"] == target for o in objects
            ):
                raise ValueError("请选择当前成图中已核对的对象。")
            ids.add(target)
            # Linked HUDs can lie wholly outside the selected actor's box.
            while (
                children := {o["id"] for o in objects if o.get("owner_id") in ids} - ids
            ):
                ids.update(children)
            boxes = [
                _checked_box(o["bbox_xyxy"], size) for o in objects if o["id"] in ids
            ]
            geometry.update(target_id=target, boxes_xyxy=[list(b) for b in boxes])
        else:
            boxes = [_checked_box(payload["bbox_xyxy"], size)]
            geometry["bbox_xyxy"] = list(boxes[0])
        raw = Image.new("L", size)
        for box in boxes:
            raw.paste(255, box)
    if raw.getbbox() is None:
        raise ValueError("移除掩膜没有选中任何像素。")
    allowed = _dilate(raw, padding)
    if allowed.getextrema()[0] == 255:
        raise ValueError("请在移除区域外保留一些背景像素。")
    if ids and any(
        o["id"] not in ids and allowed.crop(tuple(o["bbox_xyxy"])).getbbox()
        for o in objects
    ):
        raise ValueError("移除区域与其他已标注对象重叠，请缩小边距或绘制精确掩膜。")
    geometry.update(
        selection_bbox_xyxy=list(raw.getbbox()),
        allowed_bbox_xyxy=list(allowed.getbbox()),
    )
    return raw, allowed, ids, geometry


def _verify_source(parent, frame, sha, revision, payload):
    field = frame + "_sha256"
    if (
        parent.get(field, sha) != sha
        or payload.get(field, sha) != sha
        or (
            frame == "after"
            and (
                parent.get("label_revision") != revision
                or payload.get("annotation_revision", revision) != revision
            )
        )
    ):
        raise RevisionConflict("当前底图或标注已变更，请重新打开案例。")


_BACKGROUND_INSTRUCTION = (
    "Continue the visible background surfaces through that region, matching perspective, "
    "edges, texture, color and lighting in this game screenshot. Keep the existing "
    "camera framing and all unselected content fixed. Do not add characters, objects or text."
)
_REMOVE_SUBJECT = "Remove the selected foreground subject and any selected parts of its shadow. "
_GEMINI_REMOVAL_PROMPT = (
    "Edit the first image, the game screenshot. The second image is a registered black-and-white "
    "mask reference: white pixels mark the region to reconstruct and black pixels mark content "
    "to preserve. Return only the edited screenshot at the same size and framing. "
    + _REMOVE_SUBJECT + _BACKGROUND_INSTRUCTION
)


def _square_context(crop, size, side):
    """Mirror right/bottom padding, matching the local model's symmetric extension."""
    canvas = Image.new(crop.mode, (side, side))
    canvas.paste(crop, (0, 0))
    width, height = size
    while width < side:
        tile = ImageOps.mirror(canvas.crop((0, 0, width, height)))
        canvas.paste(tile, (width, 0))
        width *= 2
    while height < side:
        tile = ImageOps.flip(canvas.crop((0, 0, side, height)))
        canvas.paste(tile, (0, height))
        height *= 2
    return canvas


def _cloud_prediction(rgb, allowed, box, *, api_key, model, instruction=""):
    side = 1024
    source = rgb.crop(box)
    selected = allowed.crop(box)
    scale = side / max(source.size)
    fit = tuple(max(1, round(n * scale)) for n in source.size)
    canvas = _square_context(source.resize(fit, Image.Resampling.BILINEAR), fit, side)
    coverage = selected.convert("F").resize(fit, Image.Resampling.BILINEAR)
    coverage = coverage.point(lambda p: p * 255).convert("L").point([0] + [255] * 255)
    coverage = _square_context(coverage, fit, side)
    image_png = _png(canvas.convert("RGBA"))
    mask_png = _png(coverage)
    prompt = _GEMINI_REMOVAL_PROMPT
    if instruction:
        prompt += "\nUser's scene-specific instruction:\n" + instruction
    result, metadata = gemini.edit_with_mask_reference(image_png, mask_png, prompt, api_key=api_key, model=model)
    try:
        with Image.open(BytesIO(result), formats=list(INPUT_FORMATS)) as raw:
            if raw.size != canvas.size:
                raise gemini.GeminiError("Gemini 返回的图像尺寸与请求的修复画布不一致。")
            if getattr(raw, "is_animated", False):
                raise gemini.GeminiError("无法读取 Gemini 返回的单帧修复画布。")
            raw_rgb = ImageOps.exif_transpose(raw).convert("RGB")
            raw_format = raw.format
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise gemini.GeminiError("无法读取 Gemini 返回的单帧修复画布。") from None
    raw_changed = max_channel_change(canvas, raw_rgb).point([0] + [255] * 255)
    patch = raw_rgb.crop((0, 0, *fit)).resize(source.size, Image.Resampling.BICUBIC)
    prediction = rgb.copy()
    prediction.paste(patch, box[:2])
    return prediction, {
        **metadata, "prompt": prompt, "mask_transport": "black_white_reference_image",
        "model": model, "request_image_sha256": digest(image_png),
        "request_canvas_size": [side, side], "request_content_size": list(fit),
        "raw_response_size": list(raw_rgb.size), "raw_response_format": raw_format,
        "request_mask_sha256": digest(mask_png), "raw_response_sha256": digest(result),
        "raw_canvas_outside_changed_pixels": ImageChops.subtract(raw_changed, coverage).histogram()[255],
    }


def _fit_scene(rgb, candidate, allowed):
    """Fit the returned frame to source pixels, using only unselected pixels as anchors."""
    if abs((candidate.width / candidate.height) / (rgb.width / rgb.height) - 1) > 0.05:
        raise gemini.GeminiError("Gemini 返回的画面比例发生变化，无法与原图配准。")
    candidate = candidate.resize(rgb.size, Image.Resampling.LANCZOS)
    # Large, low-frequency changes across the protected scene indicate a different
    # composition. High-frequency differences are expected from JPEG and resampling.
    overview = rgb.copy()
    overview.thumbnail((160, 160), Image.Resampling.BOX)
    difference = max_channel_change(overview, candidate.resize(overview.size, Image.Resampling.BOX))
    stable = allowed.resize(overview.size, Image.Resampling.BOX).point([255] + [0] * 255)
    hist = difference.histogram(mask=stable)
    if sum(hist) < min(24, overview.width * overview.height * 0.15):
        raise gemini.GeminiError("原图缺少可核对的选区外背景，无法验证整幅场景修复。")
    fraction = sum(hist[33:]) / max(1, sum(hist))
    # Estimate translation near the seam. Score a clipped grayscale residual so
    # one moving HUD label or an unrelated bright reflection cannot anchor the fit.
    bounds = allowed.getbbox()
    margin = max(24, min(72, min(rgb.size) // 16))
    box = (max(0, bounds[0] - margin), max(0, bounds[1] - margin),
           min(rgb.width, bounds[2] + margin), min(rgb.height, bounds[3] + margin))
    source = rgb.crop(box).convert("L")
    size = (max(1, round(source.width / 3)), max(1, round(source.height / 3)))
    source = source.resize(size, Image.Resampling.BOX)
    patch = candidate.crop(box).convert("L").resize(size, Image.Resampling.BOX)
    mask = allowed.crop(box).resize(size, Image.Resampling.BOX).point([0] + [255] * 255)
    ring = ImageChops.subtract(_dilate(mask, max(2, margin // 4)), mask)
    radius = min(4, min(size) // 8)
    # Never sample the wrapped edges of ImageChops.offset.
    interior = Image.new("L", size)
    if radius:
        interior.paste(255, (radius, radius, size[0] - radius, size[1] - radius))
    ring = ImageChops.multiply(ring, interior)
    dx = dy = 0
    if radius and ring.histogram()[255] >= 80:
        def score(offset):
            shifted = ImageChops.offset(patch, *offset)
            hist = ImageChops.difference(source, shifted).histogram(mask=ring)
            return sum(min(i, 32) * count for i, count in enumerate(hist)) / sum(hist)

        baseline = score((0, 0))
        offsets = [(x, y) for y in range(-radius, radius + 1) for x in range(-radius, radius + 1)]
        best_score, _, offset = min((score(pos), abs(pos[0]) + abs(pos[1]), pos) for pos in offsets)
        if best_score < baseline * 0.95 and baseline - best_score > 0.4:
            dx = round(offset[0] * (box[2] - box[0]) / size[0])
            dy = round(offset[1] * (box[3] - box[1]) / size[1])
    if dx or dy:
        # Border pixels remain valid even for a selection touching a screen edge.
        shifted = ImageChops.offset(candidate, dx, dy)
        for displacement, length, vertical in ((dx, rgb.width, False), (dy, rgb.height, True)):
            if not displacement:
                continue
            x0, x1 = (0, displacement) if displacement > 0 else (length + displacement, length)
            edge = x1 if displacement > 0 else x0 - 1
            stripe = (0, x0, rgb.width, x1) if vertical else (x0, 0, x1, rgb.height)
            sample = (0, edge, rgb.width, edge + 1) if vertical else (edge, 0, edge + 1, rgb.height)
            shifted.paste(shifted.crop(sample).resize((stripe[2] - stripe[0], stripe[3] - stripe[1])), stripe)
        candidate = shifted
        difference = max_channel_change(overview, candidate.resize(overview.size, Image.Resampling.BOX))
        hist = difference.histogram(mask=stable)
        fraction = sum(hist[33:]) / max(1, sum(hist))
    if sum(hist) >= 24 and fraction > 0.45:
        raise gemini.GeminiError("Gemini 改变了选区周围的整体画面，无法安全回贴。")
    return candidate, {"translation_xy": [dx, dy], "protected_overview_fraction_gt32": round(fraction, 6)}


def _match_boundary_color(source, prediction, allowed):
    """Extend low-frequency exterior color differences inward across the selection."""
    left, top, right, bottom = allowed.getbbox()
    margin = 64
    box = (max(0, left - margin), max(0, top - margin),
           min(source.width, right + margin), min(source.height, bottom + margin))
    patch = prediction.crop(box)
    delta = ImageChops.subtract(source.crop(box), patch, offset=128)
    # Bound the adjustment to avoid copying bright HUD glyphs or unselected gear.
    delta = delta.point([max(88, min(168, i)) for i in range(256)] * 3)
    delta.putalpha(ImageOps.invert(allowed.crop(box)))
    size = (max(1, (patch.width + 3) // 4), max(1, (patch.height + 3) // 4))
    level = delta.resize(size, Image.Resampling.BOX)
    levels = [level]
    for _ in range(4):
        size = (max(1, (level.width + 1) // 2), max(1, (level.height + 1) // 2))
        level = level.resize(size, Image.Resampling.BOX)
        levels.append(level)
    # RGBA resizing uses premultiplied color, so masked foreground never
    # contributes to the correction, even on very thin or disconnected masks.
    correction = Image.new("RGB", level.size, (128, 128, 128))
    for level in reversed(levels):
        correction = Image.composite(level.convert("RGB"), correction.resize(level.size, Image.Resampling.BILINEAR),
                                     level.getchannel("A"))
    corrected = ImageChops.add(patch, correction.resize(patch.size, Image.Resampling.BILINEAR), offset=-128)
    result = prediction.copy()
    result.paste(corrected, box)
    return result


def _high_pass(image):
    gray = image.convert("L")
    return ImageChops.subtract(gray, gray.filter(ImageFilter.GaussianBlur(2)), offset=128)


def _flat_surface(image):
    """Interpolate from all four sides only if both independent estimates agree."""
    w, h = image.size
    horizontal, vertical = Image.new("RGB", (w, h)), Image.new("RGB", (w, h))
    a, b = image.crop((0, 0, 1, h)), image.crop((w - 1, 0, w, h))
    for x in range(w):
        horizontal.paste(Image.blend(a, b, x / (w - 1)), (x, 0))
    a, b = image.crop((0, 0, w, 1)), image.crop((0, h - 1, w, h))
    for y in range(h):
        vertical.paste(Image.blend(a, b, y / (h - 1)), (0, y))
    hist = max_channel_change(horizontal, vertical).histogram()
    if sum(hist[13:]) > 0.05 * w * h:
        return None
    return Image.blend(horizontal, vertical, 0.5)


def _relocated_label(source, candidate, allowed, box):
    """Match a vanished colored marker and its glyphs in the editable area."""
    template = source.crop(box)
    previous_location = candidate.crop(box)
    edges = _high_pass(template)
    if (ImageStat.Stat(edges).stddev[0] < 15 or
            ImageStat.Stat(_high_pass(previous_location)).stddev[0] > 5):
        return None
    # A high-chroma accent generates sparse candidate positions. Full signed
    # edge correlation, including the neighboring glyphs, verifies the identity.
    pixels = template.get_flattened_data() if hasattr(template, "get_flattened_data") else template.getdata()
    index, color = max(enumerate(pixels), key=lambda item: max(item[1]) - min(item[1]))
    if max(color) - min(color) < 100:
        return None
    ax, ay = index % template.width, index // template.width
    search_box = allowed.getbbox()
    search = candidate.crop(search_box)
    matches = allowed.crop(search_box)
    for band, value in zip(search.split(), color):
        close = band.point([255 if abs(p - value) <= 58 else 0 for p in range(256)])
        matches = ImageChops.darker(matches, close)
    if matches.histogram()[255] > 4096:
        return None
    blobs = component_boxes(matches, 2)
    if len(blobs) > 8:
        return None
    data = [v - 128 for v in edges.tobytes()]
    energy = sum(v * v for v in data)
    origin_x, origin_y = search_box[:2]
    hits = []
    for x0, y0, x1, y1 in blobs:
        if (x1 - x0) > template.height or (y1 - y0) > template.height:
            continue
        estimate_x = origin_x + (x0 + x1) // 2 - ax
        estimate_y = origin_y + (y0 + y1) // 2 - ay
        best = (0, None)
        radius = max(4, min(8, template.height // 3))
        for y in range(estimate_y - radius, estimate_y + radius + 1):
            for x in range(estimate_x - radius, estimate_x + radius + 1):
                dest = (x, y, x + template.width, y + template.height)
                if allowed.crop(dest).getextrema()[0] != 255:
                    continue
                content = [v - 128 for v in _high_pass(candidate.crop(dest)).tobytes()]
                norm = energy * sum(v * v for v in content)
                corr = sum(a * b for a, b in zip(data, content)) / norm ** 0.5 if norm else 0
                if corr > best[0]:
                    best = (corr, dest)
        if best[0] >= 0.70 and best[1] not in hits:
            hits.append(best[1])
    if len(hits) == 1:
        return hits[0]
    return None


def _restore_relocated_labels(source, candidate, allowed):
    """Suppress a relocated duplicate only when its original is being restored."""
    # Small, isolated groups of changed pixels entirely outside the selection
    # can be labels the model moved. Ignore outlines of the edit itself.
    left, top, right, bottom = allowed.getbbox()
    reach = max(96, min(384, max(right - left, bottom - top) // 2))
    area = (max(0, left - reach), max(0, top - reach),
            min(source.width, right + reach), min(source.height, bottom + reach))
    outside = ImageOps.invert(allowed.crop(area))
    changed = max_channel_change(source.crop(area), candidate.crop(area)).point([0] * 76 + [255] * 180)
    clusters = component_boxes(_dilate(ImageChops.darker(changed, outside), 4), 40)
    candidates = []
    for x0, y0, x1, y1 in clusters:
        width, height = x1 - x0, y1 - y0
        if not (10 <= height <= 42 and 1.6 * height <= width <= 140):
            continue
        rect = (area[0] + x0, area[1] + y0, area[0] + x1, area[1] + y1)
        if allowed.crop(rect).getbbox():
            continue
        candidates.append(rect)
    # A cluttered scene gives ambiguous candidates. Keep the original draw and
    # bound the CPU work rather than testing every decoration in a busy HUD.
    if len(candidates) > 24:
        return []
    records = []
    for rect in candidates:
        duplicate = _relocated_label(source, candidate, allowed, rect)
        if duplicate:
            surface = _flat_surface(candidate.crop(duplicate))
            if surface is not None:
                candidate.paste(surface, duplicate)
                records.append({"original_xyxy": list(rect), "duplicate_xyxy": list(duplicate)})
    return records


def _scene_prediction(rgb, allowed, box, *, source_png, instruction, api_key, model, boundary_color_mode):
    result, metadata = gemini.generate_from_reference_with_details(
        source_png, "image/png", instruction, api_key=api_key, model=model,
    )
    return _render_scene_draw(rgb, allowed, source_png, instruction, model, result, metadata, boundary_color_mode)


def _boundary_color_mode(payload, default="source_match"):
    mode = payload.get("boundary_color_mode", default)
    if mode not in ("source_match", "model"):
        raise ValueError("修复颜色必须是 source_match 或 model。")
    return mode


def _render_scene_draw(rgb, allowed, source_png, instruction, model, result, metadata, boundary_color_mode):
    with Image.open(BytesIO(result), formats=list(INPUT_FORMATS)) as raw:
        candidate = ImageOps.exif_transpose(raw).convert("RGB")
        raw_format = raw.format
    fitted, registration = _fit_scene(rgb, candidate, allowed)
    relocated_labels = _restore_relocated_labels(rgb, fitted, allowed)
    prediction = _match_boundary_color(rgb, fitted, allowed) if boundary_color_mode == "source_match" else fitted
    return prediction, {
        **metadata, "model": model, "prompt": instruction, "mask_transport": "local_composite_only",
        "request_image_sha256": digest(source_png), "request_canvas_size": list(rgb.size),
        "request_content_size": list(rgb.size), "raw_response_size": list(candidate.size),
        "raw_response_format": raw_format, "raw_response_sha256": digest(result),
        "registration": registration, "boundary_color_mode": boundary_color_mode,
        "boundary_color": "multiscale_exterior_residual" if boundary_color_mode == "source_match" else "model",
        "restored_relocated_labels": relocated_labels,
        "draw_reusable": True,
    }, result


def _reuse_scene_draw(catalog, payload, instruction):
    if payload.get("frame") != "before" or payload.get("context_mode") == "local":
        raise ValueError("重新使用修复结果需从上次整幅场景修复的原图调整选区。")
    pair = catalog.get(payload.get("case_id"))
    previous = pair.data
    record = previous.get("removal")
    if (previous.get("editor_provider") not in ("gemini", "openai", "compatible") or previous.get("operation") != "remove" or
            not isinstance(record, dict) or record.get("context_mode") != "full" or not record.get("draw_reusable") or
            not previous.get("removal_draw")):
        raise ValueError("该案例未保存可重新使用的整幅场景修复结果。")
    if (not record.get("prompt") or record["prompt"] != previous.get("instruction") or
            (instruction and instruction != record["prompt"])):
        raise ValueError("调整选区须沿用生成该修复结果的指令。")
    snapshot = record.get("input_annotations")
    if (not isinstance(snapshot, dict) or snapshot.get("image_sha256") != previous.get("before_sha256") or
            not isinstance(snapshot.get("objects"), list) or
            _annotation_checksum(snapshot) != record.get("input_annotations_sha256")):
        raise RevisionConflict("未找到与原图匹配的输入标注记录，无法安全调整选区。")
    result = pair.asset("removal_draw").read_bytes()
    checksum = digest(result)
    if checksum != previous.get("removal_draw_sha256") or checksum != record.get("raw_response_sha256"):
        raise RevisionConflict("已保存的模型结果发生变化，请重新打开案例。")
    color_mode = _boundary_color_mode(payload, record.get("boundary_color_mode", "source_match"))

    def predict(rgb, allowed, box, *, source_png):
        if digest(source_png) != record.get("request_image_sha256"):
            raise RevisionConflict("原始图像与已保存的模型结果不匹配。")
        metadata = {k: record[k] for k in ("response_model_version", "request_endpoint") if k in record}
        metadata["reused_draw_from_case_id"] = previous["id"]
        return _render_scene_draw(rgb, allowed, source_png, record["prompt"], record["model"], result, metadata, color_mode)

    return _apply_removal(catalog, payload, predict, previous["editor_provider"], instruction=record["prompt"], full_scene=True,
                          input_annotations=snapshot)


def remove_object(catalog: Catalog, payload: dict, *, api_key: str | None = None, model: str | None = None) -> dict:
    if payload.get("provider") == "restore_source":
        from .removal_restore import restore_source

        return restore_source(catalog, payload)
    if payload.get("provider", "gemini") not in ("gemini", provider_for(model or image_model("removal"))):
        raise ValueError("请选择已配置的图像去除服务。")
    instruction = payload.get("instruction", "")
    if not isinstance(instruction, str) or len(instruction) > 2000:
        raise ValueError("移除指令必须是 2000 字以内的文本。")
    instruction = instruction.strip()
    mode = payload.get("context_mode", "auto")
    if mode not in ("auto", "local", "full"):
        raise ValueError("修复上下文必须是 auto、local 或 full。")
    reuse = payload.get("reuse_draw", False)
    if type(reuse) is not bool:
        raise ValueError("reuse_draw 必须为布尔值。")
    if reuse:
        return _reuse_scene_draw(catalog, payload, instruction)
    key = gemini_key() if api_key is None else api_key.strip()
    if not key:
        raise gemini.GeminiError("请先配置图像去除模型和密钥。")
    use_full_scene = bool(instruction) and mode != "local"
    if mode == "full" and not instruction:
        raise ValueError("使用整幅场景修复时，请描述要移除的目标和背景。")
    settings = {"instruction": instruction} if instruction else {}
    if use_full_scene:
        settings["boundary_color_mode"] = _boundary_color_mode(payload)
    elif "boundary_color_mode" in payload:
        raise ValueError("修复颜色选项仅用于整幅场景修复。")
    selected = checked_model(model) if model is not None else image_model("removal")
    predict = partial(_scene_prediction if use_full_scene else _cloud_prediction, **settings, api_key=key, model=selected)
    return _apply_removal(catalog, payload, predict, provider_for(selected), instruction=instruction, full_scene=use_full_scene)


def _apply_removal(catalog, payload, predict, provider, *, instruction="", full_scene=False, input_annotations=None):
    frame = payload.get("frame", "after")
    source = catalog.edit_source({**payload, "frame": frame})
    sha = digest(source.pixels)
    revision = source.parent.get("label_revision") if frame == "after" else None
    _verify_source(source.parent, frame, sha, revision, payload)
    padding, feather = payload.get("padding_px", 0), payload.get("feather_px", 0)
    if type(padding) is not int or not 0 <= padding <= 32:
        raise ValueError("移除边距必须是 0 至 32 的整数像素。")
    if type(feather) is not int or not 0 <= feather <= 16:
        raise ValueError("羽化宽度必须是 0 至 16 的整数像素。")
    with Image.open(BytesIO(source.pixels)) as image:
        if image.width * image.height > MAX_PIXELS:
            raise ValueError("底图过大。")
        original = ImageOps.exif_transpose(image).convert("RGBA")
        before = (
            source.pixels
            if image.format == "PNG" and image.getexif().get(274, 1) == 1
            else _png(original)
        )
    if input_annotations is None:
        input_annotations = _input_annotations(source, frame, digest(before), revision)
    refs = input_annotations["objects"]
    selection, allowed, selected_ids, geometry = _selection(
        payload, refs, original.size, padding
    )
    if "point_selection" in payload:
        from .point_removal import confirmed_selection

        if geometry["selection"] != "mask_image":
            raise ValueError("点选确认需要提交预览中的最终掩膜。")
        geometry["point_selection"] = confirmed_selection(
            payload["point_selection"], catalog, source, frame, sha, revision, selection
        )
    rgb = original.convert("RGB")
    # Keep the original and allowed region independent of mutable inference inputs.
    context = (0, 0, *rgb.size) if full_scene else context_box(rgb.size, allowed.getbbox())
    settings = {"source_png": before} if full_scene else {}
    result = predict(rgb.copy(), allowed.copy(), context, **settings)
    attachments = {"selection.png": _png(selection)} if padding else {}
    if full_scene:
        prediction, engine, native_draw = result
        attachments["removal_draw.bin"] = native_draw
    else:
        prediction, engine = result
    engine.update(input_annotations=input_annotations, input_annotations_sha256=_annotation_checksum(input_annotations))
    blend = allowed
    if feather:
        blend = ImageChops.multiply(
            allowed, allowed.filter(ImageFilter.GaussianBlur(feather))
        )
    output = Image.composite(prediction.convert("RGB"), rgb, blend)
    output.putalpha(original.getchannel("A"))
    after = _png(output)
    # Verify the published representation against the exact RGBA source. Count
    # differences in individual pixels, including a potential alpha-only change.
    with Image.open(BytesIO(after)) as saved:
        delta = max_channel_change(rgb, saved.convert("RGB"))
        delta = ImageChops.lighter(
            delta,
            ImageChops.difference(original.getchannel("A"), saved.getchannel("A")),
        )
    changed = delta.point([0] + [255] * 255)
    outside = ImageChops.subtract(changed, allowed).histogram()[255]
    if outside:
        raise ValueError("移除掩膜外出现了像素变化。")
    if not ImageChops.multiply(changed, selection).getbbox():
        raise ValueError("选区内没有像素变化，请调整移除区域。")
    removed, needs_review, kept = [], [], []
    for obj in refs:
        box = tuple(obj["bbox_xyxy"])
        if not changed.crop(box).getbbox():
            if obj["id"] in selected_ids:
                raise ValueError("所选对象或关联对象没有像素变化，请核对移除区域。")
            kept.append(obj.copy())
        elif selection.crop(box).getextrema()[0] == 255:
            removed.append(obj["id"])
        else:
            needs_review.append(obj["id"])
    # Preserve visible boxes if a manually selected region removed their owner.
    kept_ids = {o["id"] for o in kept}
    for obj in kept:
        if obj.get("owner_id") and obj["owner_id"] not in kept_ids:
            obj.pop("owner_id")
    if frame != "upload":
        current = catalog.get(source.origin["parent_case_id"])
        if digest(current.asset(frame).read_bytes()) != sha:
            raise RevisionConflict("当前底图或标注已变更，请重新打开案例。")
        _verify_source(current.data, frame, sha, revision, payload)
    checks = {
        "input_size": list(original.size),
        "output_size": list(output.size),
        "same_dimensions": True,
        "pixels_identical": False,
        "changed_bbox_xyxy": list(changed.getbbox()),
        "allowed_pixels": allowed.histogram()[255],
        "changed_pixels": changed.histogram()[255],
        "outside_changed_pixels": outside,
    }
    title = source.parent.get("title", "上传截图")
    # A color change inside every old box does not prove the model actually erased
    # the last annotated subject. Keep such negatives pending an explicit review.
    references_preserved = bool(kept) and not needs_review and input_annotations.get("has_object_reference", bool(refs))
    allowed_png = _png(allowed)
    geometry["selection_sha256"] = digest(attachments["selection.png"] if padding else allowed_png)
    return catalog.save(
        before,
        after,
        {
            **source.origin,
            "title": f"{title} · 区域移除",
            "instruction": instruction or f"移除 {payload.get('target_id', '指定区域')} 并修复背景。",
            "source": engine["model"],
            "source_kind": provider + "_inpaint",
            "editor_provider": provider,
            "operation": "remove",
            "task_scope": "masked_removal",
            "parent_image_sha256": sha,
            "parent_label_revision": revision,
            "pixel_checks": checks,
            "removal": {
                **engine,
                "context_mode": "full" if full_scene else "local",
                "context_box_xyxy": list(context),
                "inference_calls": 0 if "reused_draw_from_case_id" in engine else 1,
                "geometry": geometry,
                "padding_px": padding,
                "feather_px": feather,
                "removed_object_ids": removed,
                "review_object_ids": needs_review,
            },
            "annotation_source": "preserved_parent_reference" if kept else "unlabeled",
            "has_object_reference": references_preserved,
            "target_ids": [],
            "objects": kept,
        },
        allowed_png,
        attachments=attachments,
    )
