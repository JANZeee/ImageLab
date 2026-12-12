"""One-draw localized correction of CS2 interface screenshots."""
from hashlib import sha256
from io import BytesIO

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from . import gemini
from .catalog import MAX_PIXELS
from .images import as_png
from .model_policy import checked_model, gemini_key

OBJECTIVES = {
    "02-matchmaking": (
        "Correct the existing CS2 matchmaking screenshot so its active queue status appears once, compactly, "
        "in the position of the actual game interface. Remove any displaced queue panel and reconstruct its "
        "background. Keep the same visible queue time, the original scene, and unrelated controls."),
    "07-buy-menu": (
        "Check the existing CS2 buy screen for a redundant rendering of the same player wallet that is unassigned "
        "or misplaced. Remove a superfluous copy if present. Keep justified distinct controls (including equal "
        "amounts with different owners), the original player balance, item names and prices, character, buy timer "
        "and existing scene. Keep the values readable and tied to their correct controls."),
}


def _png(im):
    output = BytesIO()
    im.save(output, "PNG")
    return output.getvalue()


def _decode(raw):
    with Image.open(BytesIO(raw)) as image:
        if getattr(image, "is_animated", False) or image.width * image.height > MAX_PIXELS:
            raise ValueError("局部修复需要有效尺寸的单帧截图。")
        return ImageOps.exif_transpose(image).convert("RGB")


def checked_box(value, size):
    w, h = size
    if not (isinstance(value, (list, tuple)) and len(value) == 4
            and all(type(n) is int for n in value)
            and 0 <= value[0] < value[2] <= w and 0 <= value[1] < value[3] <= h):
        raise ValueError("局部修复框超出了输入图像，需重新诊断。")
    return list(value)


def edit_mask(size, findings):
    """Build and validate the binary edit area before reserving a paid draw."""
    width, height = size
    mask = Image.new("L", size)
    keep = Image.new("L", size)
    edits = []
    for f in findings:
        if f.get("action") != "pixels":
            continue
        kind = f.get("kind")
        if kind not in {"misplaced_queue", "duplicate_balance"}:
            raise ValueError("暂不支持此类局部画面修复。")
        src = checked_box(f["source_bbox"], size)
        target = checked_box(f["target_bbox"], size) if kind == "misplaced_queue" else None
        retained = checked_box(f["keep_bbox"], size) if kind == "duplicate_balance" else None
        if retained and (min(src[2], retained[2]) > max(src[0], retained[0])
                         and min(src[3], retained[3]) > max(src[1], retained[1])):
            raise ValueError("需保留的余额与删除区域重叠。")
        for box in [src, target]:
            if box:
                x, y, right, bottom = box
                pad = max(3, round(min(size) * 0.008))
                mask.paste(255, (max(0, x-pad), max(0, y-pad), min(width, right+pad), min(height, bottom+pad)))
        if retained:
            keep.paste(255, tuple(retained))
        edits.append({"kind":kind, "source_bbox":src, "target_bbox":target, "keep_bbox":retained,
                      "instruction":str(f.get("instruction") or f.get("evidence") or "")[:1600]})
    mask.paste(0, (0, 0, width, height), keep)
    if mask.histogram()[255] > width * height * 0.40:
        raise ValueError("修复区域超过画面的 40%，需缩小范围。")
    return mask, edits


def _draw(original, reference, prompt, model, mask=None):
    with Image.open(BytesIO(original)) as image:
        ratio = image.width / image.height
    # Let the provider preserve unusual input shapes. Never force a square or
    # a 3:2 page onto the 16:9 registration used by this two-page study.
    config = {}
    for name, value in (("16:9", 16/9), ("3:2", 3/2), ("1:1", 1)):
        if abs(ratio / value - 1) <= 0.025:
            config["aspectRatio"] = name
            break
    parts = [{"text":"Image A. Existing screenshot to edit."}, gemini._inline_image(original, "image/png")]
    if reference:
        parts += [{"text":"Image B. Registered layout example. Use its interface arrangement as context. "
                          "Keep the content, language and values of image A."}, gemini._inline_image(reference, "image/png")]
    if mask:
        parts += [{"text":"Aligned binary edit guide for A: white editable pixels; black protected pixels. "
                          "The output is a complete full-color screenshot."}, gemini._inline_image(mask, "image/png")]
    parts.append({"text":prompt})
    return gemini._generate_image(parts, api_key=gemini_key(), model=checked_model(model),
                                  image_config=config)


def _trace(original, reference, prompt, model, result, provider):
    return {"model":model, "provider_model":provider.get("response_model_version"), "provider":provider,
            "source_sha256":sha256(original).hexdigest(), "generation_reference_sha256":sha256(reference).hexdigest() if reference else None,
            "prompt":prompt, "drawing_calls":1, "output_sha256":sha256(result).hexdigest()}


def direct_edit(original_png, *, model, objective, generation_reference=None):
    raw, provider = _draw(original_png, generation_reference, objective, model)
    result = as_png(raw, preserve_png=True)
    return result, _trace(original_png, generation_reference, objective, model, result, provider)


def repair_pixels(original_png, findings, *, model, objective="", generation_reference=None):
    """Return PNG and provider receipt. A label-only plan makes zero image calls.

    All boxes refer to half-open source-pixel coordinates. The black region in
    the actual mask is copied losslessly from the original RGB.
    """
    source = _decode(original_png)
    guide, edits = edit_mask(source.size, findings)
    if not edits:
        key = sha256(original_png).hexdigest()
        return original_png, {"drawing_calls":0, "model":model, "source_sha256":key,
                              "output_sha256":key, "outside_changed_pixels":0, "edits":[]}
    prompt = ("Edit image A at its original framing. Return a single completed screenshot.\n" + objective
              + f"\nThe following coordinates are [left,top,right,bottom] on image A at {source.width}x{source.height}.")
    for e in edits:
        if e["kind"] == "misplaced_queue":
            prompt += (f"\nReconstruct the existing game background under the old queue panel {e['source_bbox']}. "
                       f"Fit a compact search status bar entirely inside {e['target_bbox']}. Preserve its visible elapsed time. ")
        else:
            prompt += (f"\nRemove the redundant wallet display inside {e['source_bbox']}; restore the same underlying "
                       f"panel or backdrop. Preserve the single wallet inside {e['keep_bbox']} and the other HUD controls. ")
        prompt += e["instruction"]
    raw, provider = _draw(original_png, generation_reference, prompt, model, _png(guide))
    candidate = _decode(raw)
    native_size = list(candidate.size)
    if abs(candidate.width / candidate.height / (source.width / source.height) - 1) > 0.025:
        raise ValueError("模型返回了不同的画幅，本次局部修复无法对齐。")
    if candidate.size != source.size:
        candidate = candidate.resize(source.size, Image.Resampling.LANCZOS)
    # Feather inward. Exterior pixels and every retained balance pixel have alpha zero.
    mask_np = np.asarray(guide)
    alpha = Image.fromarray(np.minimum(np.asarray(guide.filter(ImageFilter.GaussianBlur(2))), mask_np))
    out = Image.composite(candidate, source, alpha)
    changed = np.any(np.asarray(out) != np.asarray(source), axis=2)
    outside_count = int(np.count_nonzero(changed & (mask_np == 0)))
    if outside_count:
        raise RuntimeError("局部修复修改了保护范围外的像素。")
    with Image.open(BytesIO(original_png)) as original:
        if "A" in original.getbands() or "transparency" in original.info:
            out.putalpha(ImageOps.exif_transpose(original).convert("RGBA").getchannel("A"))
    result = _png(out)
    trace = _trace(original_png, generation_reference, prompt, model, result, provider)
    trace.update(edits=edits, source_size=list(source.size), native_size=native_size,
                 mask_sha256=sha256(_png(guide)).hexdigest(), edited_area_pixels=guide.histogram()[255],
                 image_area_pixels=source.width*source.height, changed_pixels=int(np.count_nonzero(changed)),
                 outside_changed_pixels=outside_count)
    return result, trace


def _native_glyph(image, box):
    """Extract the original antialiased glyphs against their local background."""
    x,y,r,b = box
    patch = image.crop((max(0,x-2),max(0,y-2),min(image.width,r+2),min(image.height,b+2)))
    gray = np.asarray(patch.convert("L"), dtype=np.float32)
    edge = np.concatenate((gray[0], gray[-1], gray[1:-1,0], gray[1:-1,-1]))
    backdrop = np.median(edge)
    darkest, lightest = np.percentile(gray, [3,97])
    ink = lightest if lightest-backdrop > backdrop-darkest else darkest
    if abs(ink-backdrop)<55:
        return None
    strength = np.clip(((gray-backdrop)/(ink-backdrop)-0.22)/0.70, 0, 1)
    matte = Image.fromarray((strength*255).astype("uint8"))
    bounds = matte.getbbox()
    if not bounds or not 0.04 < (strength>0.55).mean() < 0.80:
        return None
    rgba = patch.convert("RGBA")
    rgba.putalpha(matte)
    return rgba.crop(bounds)


def restore_queue_text(source_png, failed_candidate_png, finding, readings, original_witness):
    """One non-generative fallback using only photographed pixels from this screenshot."""
    def decline(reason):
        return None, {"applied":False, "reason":reason, "drawing_calls":0}
    src_sha = sha256(source_png).hexdigest()
    if (finding.get("kind") != "misplaced_queue" or readings.get("image_sha256") != src_sha
            or original_witness.get("image_sha256") != src_sha):
        return decline("source_or_page_mismatch")
    original = _decode(source_png)
    failed = _decode(failed_candidate_png)
    if original.size != failed.size:
        return decline("frame_size_mismatch")
    source = checked_box(finding["source_bbox"], original.size)
    target = checked_box(finding["target_bbox"], original.size)
    def inside(box):
        return source[0]<=box[0]<box[2]<=source[2] and source[1]<=box[1]<box[3]<=source[3]
    value = str(original_witness.get("value") or "").strip()
    fields = []
    for row in readings.get("fields",[]):
        if row.get("status")!="observed" or row.get("binding_status") in {"rejected","needs_review"}:
            continue
        try:
            box = checked_box(row.get("bbox_xyxy"),original.size)
        except ValueError:
            continue
        if inside(box):
            fields.append(row)
    times = [f for f in fields if f.get("raw_text")==value and f.get("key") in {"elapsed_time","queue_timer","queue_elapsed_time"}]
    status = [f for f in fields if f.get("key") in {"queue_status","matchmaking_status","search_status"}
              and str(f.get("raw_text") or "").strip().casefold() in {"searching","searching…","searching...","搜索中","正在搜索"}]
    if len(times)!=1 or len(status)!=1 or not value or ":" not in value:
        return decline("missing_unique_source_readings")
    boxes = [f["bbox_xyxy"] for f in (status[0],times[0])]
    glyphs = [_native_glyph(original,box) for box in boxes]
    if any(g is None for g in glyphs):
        return decline("source_glyphs_not_separable")
    left,top,right,bottom = target
    w,h = right-left,bottom-top
    gap = max(5, int(w*0.033))
    scale = min((w-3*gap)/sum(g.width for g in glyphs), h*.47/max(g.height for g in glyphs), 1.0)
    if min(g.height for g in glyphs)*scale < 11:
        return decline("target_too_small_for_readable_native_text")
    # Sample a narrow, text-free strip from the ORIGINAL status panel. The
    # complete provenance is recorded. No font, template or external HUD is used.
    sx,sy,sr,sb = source
    donor_width = min(max(16, round((sr-sx)*0.16)), boxes[0][0]-sx-6)
    if donor_width < 8:
        return decline("no_clean_panel_material")
    donor = [sx+4, boxes[0][1]-1, sx+4+donor_width, boxes[0][3]+1]
    def overlaps(a,b):
        return min(a[2],b[2])>max(a[0],b[0]) and min(a[3],b[3])>max(a[1],b[1])
    if not inside(donor) or any(overlaps(donor,f["bbox_xyxy"]) for f in fields):
        return decline("no_clean_panel_material")
    # Use the source material's native texture and the original glyph raster.
    bar = original.crop(donor).resize((w,h),Image.Resampling.LANCZOS)
    sizes=[(max(1,round(g.width*scale)),max(1,round(g.height*scale))) for g in glyphs]
    cursor=(w-sum(s[0] for s in sizes)-gap)//2
    moved=[]
    for glyph,(gw,gh) in zip(glyphs,sizes):
        glyph=glyph.resize((gw,gh),Image.Resampling.LANCZOS)
        y=(h-gh)//2
        bar.paste(glyph,(cursor,y),glyph)
        moved.append([left+cursor,top+y,left+cursor+gw,top+y+gh])
        cursor+=gw+gap
    failed.paste(bar,(left,top))
    with Image.open(BytesIO(failed_candidate_png)) as candidate_image:
        if "A" in candidate_image.getbands() or "transparency" in candidate_image.info:
            failed.putalpha(ImageOps.exif_transpose(candidate_image).convert("RGBA").getchannel("A"))
    result=_png(failed)
    return result, {"applied":True, "drawing_calls":0, "method":"source_native_glyph_transfer",
                    "source_sha256":src_sha, "candidate_sha256":sha256(failed_candidate_png).hexdigest(),
                    "output_sha256":sha256(result).hexdigest(), "target_bbox":target, "source_panel_strip":donor,
                    "source_text_boxes":boxes,"target_text_boxes":moved,
                    "literal_text":[status[0]["raw_text"],value], "outside_target_changed_pixels":0}
