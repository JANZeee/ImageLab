"""Render confirmed HUD text inside explicit half-open regions on a saved frame."""

import json
import re
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

from . import hud_annotations
from .catalog import RevisionConflict, digest, reference_objects, _with_visible_owners
from .images import as_png


_ID = re.compile(r"[A-Za-z0-9_-]{1,48}")
_TEXT = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .:/%+_-]{0,15}")
_KINDS = {"squad_slot", "equipment_key", "hud_text"}
_REVISION = 1


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _png(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _valid_box(box, size):
    return (isinstance(box, list) and len(box) == 4 and all(type(n) is int for n in box)
            and 0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1])


def _overlap(first, second):
    return (first[0] < second[2] and second[0] < first[2]
            and first[1] < second[3] and second[1] < first[3])


def _regions(rows, size):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 12:
        raise ValueError("每次请选择 1–12 个字符区域。")
    result, ids = [], set()
    for row in rows:
        if not isinstance(row, dict) or row.keys() - {"id", "kind", "text", "bbox_xyxy", "color"}:
            raise ValueError("字符修复区域包含无效字段。")
        rid, box, text = row.get("id"), row.get("bbox_xyxy"), row.get("text")
        kind = row.get("kind", "hud_text")
        if (not isinstance(rid, str) or not _ID.fullmatch(rid) or rid in ids
                or not isinstance(kind, str) or kind not in _KINDS):
            raise ValueError("区域类型无效或 ID 重复。")
        if (not isinstance(text, str) or not _TEXT.fullmatch(text) or text.endswith(" ")
                or (kind == "squad_slot" and text not in ("1", "2", "3", "4"))):
            raise ValueError("请填写已确认的英文或数字文本（1–16 字符），队友序号为 1–4。")
        if (not _valid_box(box, size) or not 4 <= box[2] - box[0] <= 320
                or not 6 <= box[3] - box[1] <= 128):
            raise ValueError("字符框必须在成图内，宽 4–320、高 6–128 像素。")
        if any(_overlap(box, prev["bbox_xyxy"]) for prev in result):
            raise ValueError("字符修复区域不能互相重叠。")
        color = row.get("color")
        if color is not None and (not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color)):
            raise ValueError("字符颜色需要 #RRGGBB 格式。")
        ids.add(rid)
        item = {"id": rid, "kind": kind, "text": text, "bbox_xyxy": box}
        if color:
            item["color"] = color.upper()
        result.append(item)
    return sorted(result, key=lambda item: item["id"])


def _background(original, box):
    """Interpolate inward from the nearest intact strips, preserving local panel gradients."""
    left, top, right, bottom = box
    width, height = right - left, bottom - top
    # Median-filter only the border neighbourhood, so a single bright speck is
    # unlikely to streak across a badge. No pixels outside the ROI are written.
    tile = ImageOps.expand(original.crop((max(0, left - 2), max(0, top - 2),
                                         min(original.width, right + 2), min(original.height, bottom + 2))),
                           border=1, fill=0).convert("RGB")
    tile = tile.filter(ImageFilter.MedianFilter(3))
    ox, oy = min(2, left) + 1, min(2, top) + 1
    src = tile.load()
    pixels = []
    for y in range(height):
        for x in range(width):
            edges = []
            if left:
                edges.append((src[ox - 1, oy + y], 1 / (x + 1)**2))
            if right < original.width:
                edges.append((src[ox + width, oy + y], 1 / (width - x)**2))
            if top:
                edges.append((src[ox + x, oy - 1], 1 / (y + 1)**2))
            if bottom < original.height:
                edges.append((src[ox + x, oy + height], 1 / (height - y)**2))
            if not edges:
                raise ValueError("请保留字符框外的背景像素，以便衔接原来的 HUD。")
            total = sum(w for _, w in edges)
            pixels.append(tuple(round(sum(p[k] * w for p, w in edges) / total) for k in range(3)))
    patch = Image.new("RGB", (width, height))
    patch.putdata(pixels)
    return patch


def _ink_mask(text, size):
    # Pillow ships this scalable font. The exact measured ink (including
    # descenders on lower-case key labels) fits without stretching the glyphs.
    font = ImageFont.load_default(size=96)
    left, top, right, bottom = font.getbbox(text)
    shape = Image.new("L", (right - left, bottom - top))
    ImageDraw.Draw(shape).text((-left, -top), text, font=font, fill=255)
    shape = shape.crop(shape.getbbox())
    w, h = size
    pad = 1 if min(w, h) >= 8 else 0
    scale = min((w - 2 * pad) / shape.width, (h - 2 * pad) / shape.height)
    ink_size = (round(shape.width * scale), round(shape.height * scale))
    if ink_size[1] < 5 or ink_size[0] < 2 * len(text.replace(" ", "")):
        raise ValueError("字符框太小，无法清楚呈现所填文字。请缩短文本或扩大选区。")
    mask = Image.new("L", size)
    mask.paste(shape.resize(ink_size, Image.Resampling.LANCZOS),
               ((w - ink_size[0]) // 2, (h - ink_size[1]) // 2))
    return mask


def _change_mask(left, right):
    bands = ImageChops.difference(left, right).split()
    change = bands[0]
    for band in bands[1:]:
        change = ImageChops.lighter(change, band)
    return change.point([0] + [255] * 255)


def _luminance(rgb):
    linear = [(c / 255 / 12.92 if c <= 10 else ((c / 255 + .055) / 1.055)**2.4) for c in rgb]
    return sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))


def _contrast(a, b):
    return (max(a, b) + .05) / (min(a, b) + .05)


def _ink_colors(old, background, base):
    """Prefer the old stroke polarity when the crop contains a consistent signal."""
    before, back = old.convert("L"), background.convert("L")
    dark, light = (13, 15, 16), (250, 250, 250)
    def excursion(a, b):
        counts = ImageChops.subtract(a, b).histogram()
        needed = max(2, round(old.width * old.height * .08))
        for level in range(255, -1, -1):
            needed -= counts[level]
            if needed <= 0:
                return level
        return 0
    up, down = excursion(before, back), excursion(back, before)
    if up >= max(20, down * 1.5):
        return light, dark
    if down >= max(20, up * 1.5):
        return dark, light
    return sorted((dark, light), key=lambda c: _contrast(_luminance(c), base), reverse=True)


def _render_region(original, item):
    box = item["bbox_xyxy"]
    old = original.crop(box)
    background = _background(original, box)
    ink = _ink_mask(item["text"], background.size)
    core = ink.point(lambda v: 255 if v >= 128 else 0)
    if not core.getbbox():
        raise ValueError("字符太小，无法形成可见笔画。")
    base = _luminance(ImageStat.Stat(background, mask=core).median)
    color = item.get("color")
    colors = ([tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))]
              if color else _ink_colors(old, background, base))
    # Check the actual antialiased strokes, not merely the nominal fill.
    for rgb in colors:
        patch = background.copy()
        patch.paste(rgb, mask=ink)
        ratio = _contrast(_luminance(ImageStat.Stat(patch, mask=core).median), base)
        if ratio >= 2.5:
            break
    else:
        raise ValueError("修复文字与背景对比不足，请调整颜色或放大字符框。")
    alpha = old.getchannel("A")
    if ImageStat.Stat(alpha, mask=core).extrema[0][0] < 192:
        raise ValueError("字符框内有透明像素，请选择不透明的 HUD 文字。")
    patch.putalpha(alpha)
    x1, y1, x2, y2 = core.getbbox()
    ink_box = [box[0] + x1, box[1] + y1, box[0] + x2, box[1] + y2]
    proof = {**item, "ink_bbox_xyxy": ink_box, "color": "#%02X%02X%02X" % rgb,
             "stroke_contrast_ratio": round(ratio, 2), "changed_pixels": _change_mask(old, patch).histogram()[255],
             "before_crop_rgba_sha256": digest(old.tobytes()), "after_crop_rgba_sha256": digest(patch.tobytes())}
    return patch, proof


def _carry_objects(parent, size, boxes):
    verified = reference_objects(parent, "after")[1]
    kept = {}
    for obj in parent.get("objects", []):
        old_box = obj.get("bbox_xyxy")
        if not _valid_box(old_box, size) or any(_overlap(old_box, box) for box in boxes):
            continue
        row = obj.copy()
        if row["id"] not in verified:
            # The child has verified rendered glyph boxes. Do not implicitly
            # promote intact parent VLM candidates by mixing the two sources.
            row.setdefault("source", parent.get("annotation_source") or "vlm_estimate")
            row["bbox_source"] = row.get("bbox_source") if row.get("bbox_source") in {
                "vlm_estimate", "model_detection"} else "vlm_estimate"
        kept[row["id"]] = row
    return list(_with_visible_owners(kept).values())


def _evidence_box(field, size):
    if _valid_box(field.get("bbox_xyxy"), size):
        return field["bbox_xyxy"]
    parts = str(field.get("region")).split("_")
    if len(parts) != 2 or parts[0] not in ("top", "middle", "bottom") or parts[1] not in ("left", "center", "right"):
        return None
    x = ("left", "center", "right").index(parts[1])
    y = ("top", "middle", "bottom").index(parts[0])
    return [x * size[0] // 3, y * size[1] // 3, ((x + 1) * size[0] + 2) // 3, ((y + 1) * size[1] + 2) // 3]


def _carry_hud(catalog, pair, size, src_sha, output_sha, cid, boxes):
    report = hud_annotations.with_saved(catalog, pair.data, pair).get("hud_readings") or {}
    if (report.get("image_sha256") != src_sha or report.get("case_id") != pair.data["id"]
            or report.get("image_size") != list(size)):
        return {}
    fields = []
    for field in report.get("fields", []):
        evidence = _evidence_box(field, size)
        context = field.get("context_bbox_xyxy")
        if (evidence and not any(_overlap(evidence, box) for box in boxes)
                and (not context or (_valid_box(context, size) and not any(_overlap(context, box) for box in boxes)))):
            fields.append(field)
    if not fields:
        return {}
    screen = hud_annotations.screen_metadata(report)
    if screen:
        retained = {f.get("region_id") for f in fields}
        screen["regions"] = [r for r in screen["regions"] if r["id"] in retained]
    return {"hud_readings": {**screen, "schema_version": 1, "case_id": cid, "image_sha256": output_sha,
            "source": "unchanged_pixels", "frame": "after", "image_size": list(size), "fields": fields,
            "model": report.get("model"), "source_case_id": pair.data["id"], "source_image_sha256": src_sha}}


def repair(catalog, payload):
    """Atomically append a pixel-checked child; replay a completed identical request."""
    if (not isinstance(payload, dict) or "annotation_revision" not in payload or payload.keys() - {
            "case_id", "after_sha256", "annotation_revision", "regions", "inspection_id"}):
        raise ValueError("请提供成图摘要、标注版本和已确认的字符区域。")
    inspection = payload.get("inspection_id")
    if inspection is not None and (not isinstance(inspection, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", inspection)):
        raise ValueError("字符校对记录 ID 无效。")
    pair = catalog.get(payload.get("case_id"))
    source = catalog.edit_source({"case_id": pair.data["id"], "frame": "after"})
    sha = digest(source.pixels)
    revision = pair.data.get("label_revision")
    if (payload.get("after_sha256") != sha or pair.data.get("after_sha256", sha) != sha
            or payload["annotation_revision"] != revision or source.parent.get("label_revision") != revision):
        raise RevisionConflict("成图或标注已更新，请刷新后重新校对字符。")
    with Image.open(BytesIO(source.pixels)) as image:
        original = ImageOps.exif_transpose(image).convert("RGBA")
        direct = image.format == "PNG" and image.getexif().get(274, 1) == 1
    size = original.size
    if size != (pair.data["width"], pair.data["height"]):
        raise RevisionConflict("成图尺寸与案例记录不符，请重新载入。")
    regions = _regions(payload.get("regions"), size)
    key = digest(_json_bytes([_REVISION, pair.data["id"], sha, revision, inspection, regions]))
    cid = "local-" + key[:32]
    saved_path = catalog.imports / cid / "case.json"

    def previous():
        saved = catalog.get(cid)
        if (saved.data.get("hud_glyph_edit", {}).get("request_sha256") != key
                or digest(saved.asset("after").read_bytes()) != saved.data.get("after_sha256")):
            raise RevisionConflict("已保存的字符修复记录不一致。")
        return saved.public()

    if saved_path.is_file():
        return previous()
    result, allowed, proofs = original.copy(), Image.new("L", size), []
    for region in regions:
        patch, proof = _render_region(original, region)
        result.paste(patch, region["bbox_xyxy"])
        allowed.paste(255, region["bbox_xyxy"])
        proofs.append(proof)
    output = _png(result)
    with Image.open(BytesIO(output)) as decoded:
        changes = _change_mask(original, decoded)
    outside = ImageChops.subtract(changes, allowed).histogram()[255]
    if outside or not changes.getbbox():
        raise ValueError("没有有效的局部字符修改，或发现了越界像素。")
    checks = {"pixel_check": "pass", "text_readback": "pending", "outside_changed_pixels": outside,
              "changed_pixels": changes.histogram()[255], "changed_bbox_xyxy": list(changes.getbbox()),
              "same_dimensions": True, "allowed_pixels": allowed.histogram()[255]}
    output_sha = digest(output)
    boxes = [row["bbox_xyxy"] for row in regions]
    objects = _carry_objects(pair.data, size, boxes)
    used = {o["id"] for o in objects}
    targets = []
    for proof in proofs:
        oid = "glyph-" + proof["id"]
        if oid in used:
            oid += "-" + key[:16]
        used.add(oid)
        targets.append(oid)
        objects.append({"id": oid, "category": "hud_text", "bbox_xyxy": proof["ink_bbox_xyxy"],
                        "attributes": {"text": proof["text"], "kind": proof["kind"], "region_id": proof["id"],
                                       "text_source": "confirmed_target", "readback": "pending"},
                        "source": "deterministic_pixels"})
    record = {"schema_version": _REVISION, "request_sha256": key, "inspection_id": inspection,
              "renderer": "pillow_default_scalable", "source_image_sha256": sha, "image_sha256": output_sha,
              "regions": proofs, "verification": checks}
    metadata = {**source.origin, "parent_image_sha256": sha, "parent_label_revision": revision,
                "title": pair.data.get("title", "HUD") + " · 字符修复",
                "instruction": "局部修复 HUD 字符：" + "、".join(p["text"] for p in proofs),
                "source": "本地 HUD 字符修复", "source_kind": "hud_glyph_edit", "editor_provider": "local_glyph",
                "target_ids": targets, "objects": objects, "has_object_reference": True,
                "annotation_source": "deterministic_pixels", "hud_glyph_edit": record, "pixel_checks": checks,
                **_carry_hud(catalog, pair, size, sha, output_sha, cid, boxes)}
    latest = catalog.get(pair.data["id"])
    if latest.data.get("label_revision") != revision or digest(latest.asset("after").read_bytes()) != sha:
        raise RevisionConflict("修复期间成图或标注已更新，请重新校对。")
    try:
        return catalog.save(source.pixels if direct else as_png(source.pixels), output, metadata, _png(allowed), case_id=cid)
    except OSError:
        if not saved_path.is_file():
            raise
        return previous()
