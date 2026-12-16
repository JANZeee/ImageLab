"""Propose an attached cast shadow from the current frame and a subject silhouette.

The local estimate assumes a visible shadow on ground of similar material near the
bottom of the subject. Contact and attenuation alone cannot determine ownership of
merged shadows or distinguish every dark marking from a shadow. A point segmenter
can refine the estimate using a separate, automatically generated shadow prompt.
"""

from PIL import Image, ImageChops, ImageDraw, ImageFilter


def _binary(values):
    return Image.fromarray(values.astype("uint8") * 255)


def refine_contact_shadow(image, subject, shadow):
    """Recover split contact shadows under wide subjects, for preview only.

    Require support from an existing proposal. The visible silhouette limits
    each column independently so ground marks beyond its footprint stay out.
    """
    if image.size != subject.size or image.size != shadow.size:
        raise ValueError("Shadow masks must match the source image.")
    box = subject.getbbox()
    if not box or not shadow.getbbox():
        return shadow
    left, top, right, bottom = box
    w, h = right - left, bottom - top
    if w < 64 or h < 24 or not 1.6 * h <= w <= 4 * h or w > 1536:
        return shadow
    if bottom + round(.60 * h) > image.height:
        return shadow  # need a strip of visible ground beyond the contact zone
    try:
        import numpy as np
    except ImportError:
        return shadow  # optional local CV dependencies

    crop = (left, top, right, bottom + round(.60 * h))
    mask = np.asarray(subject.crop(crop)) > 0
    area = int(mask.sum())
    if area < .45 * w * h:
        return shadow
    known = np.asarray(shadow.crop(crop)) > 0
    rgb = np.asarray(image.crop(crop).convert("RGB").filter(
        ImageFilter.GaussianBlur(1.5)), dtype=np.float32)
    luma = rgb @ np.array([.299, .587, .114], dtype=np.float32)
    sample = slice(h + round(.20 * h), None)
    ground = luma[sample]
    level = np.percentile(ground, 72)
    if level < 35:
        return shadow
    color = np.median(rgb[sample][ground >= level], axis=0) + 5
    colors = rgb + 5
    cosine = (colors @ color) / (np.linalg.norm(colors, axis=2) * np.linalg.norm(color))

    # Follow only dark columns touching the lower edge. Stop after a short
    # interruption in the penumbra rather than following distant tracks.
    y = np.arange(mask.shape[0])[:, None]
    edge = np.where(mask, y, -1).max(axis=0)
    distance = y - edge
    reach = min(round(.37 * h), round(.16 * w))
    below = (distance > 0) & (distance <= reach) & (edge >= round(.57 * h))
    shaded = (cosine > .97) & (luma < .91 * level) & (luma > .14 * level)
    core = below & shaded & (luma < .76 * level) & (distance <= .35 * reach)
    anchored = core.sum(axis=0) >= .14 * reach
    gaps = np.cumsum(below & ~shaded, axis=0)
    band = below & shaded & anchored & (gaps <= max(2, round(.15 * reach)))
    if anchored.sum() < .25 * w or (band & known).sum() < max(.01 * area, .25 * known.sum()):
        return shadow
    if (band & ~known).sum() > .32 * area:
        return shadow
    patch = _binary(band).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    result = shadow.copy()
    result.paste(ImageChops.lighter(shadow.crop(crop), patch), crop[:2])
    return result


def _local_estimate(image, subject, box):
    import numpy as np

    left, top, right, bottom = box
    length = max(right - left, bottom - top)
    cx = (left + right) // 2
    # Bound the work on large frames while admitting shadows in any direction.
    radius = max(12, round(1.35 * length))
    crop = (
        max(0, cx - radius),
        max(0, bottom - radius),
        min(image.width, cx + radius + 1),
        min(image.height, bottom + radius + 1),
    )
    patch = image.crop(crop).convert("RGB")
    scale = min(1.0, 601 / max(patch.size))
    size = tuple(max(1, round(n * scale)) for n in patch.size)
    actor = subject.crop(crop).resize(size, Image.Resampling.NEAREST)
    silhouette = np.asarray(actor) > 0
    bounds = actor.getbbox()
    if bounds is None:
        return None
    foot_y = bounds[3] - 1
    length *= scale
    # The contact band spans separated feet. Neighboring shadows can emerge from
    # either foot, including partly behind the silhouette.
    yy, xx = np.ogrid[: size[1], : size[0]]
    feet = silhouette & (yy >= foot_y - max(1, 0.13 * length))
    foot_x = float(np.nonzero(feet)[1].mean())
    ground = (
        ~silhouette
        & (abs(xx - foot_x) <= max(8, 0.52 * length))
        & (yy >= foot_y - max(3, 0.10 * length))
        & (yy <= foot_y + max(5, 0.28 * length))
    )
    if ground.sum() < 24:
        return None

    rgb = np.asarray(
        patch.resize(size, Image.Resampling.BILINEAR).filter(
            ImageFilter.GaussianBlur(0.65)
        ),
        dtype=np.float32,
    )
    luma = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    # Estimate illuminated ground from mid-to-bright samples, suppressing shadows
    # and specular outliers. In highly textured material, demand a larger contrast.
    mid, high = np.percentile(luma[ground], [50, 80])
    lit = ground & (luma >= mid) & (luma <= high)
    if lit.sum() < 4:
        return None
    reference = np.median(rgb[lit], axis=0)
    level = float(np.median(luma[lit]))
    contrast = max(7.0, 0.23 * level, 2.5 * (high - mid))
    # Angular RGB similarity tolerates desaturation and a moderate cast from
    # ambient light. Add a small black-level offset for very dark materials.
    colors = rgb + 5
    ref = reference + 5
    similarity = (colors @ ref) / (np.linalg.norm(colors, axis=2) * np.linalg.norm(ref))
    in_range = (xx - foot_x) ** 2 + (yy - foot_y) ** 2 <= (1.30 * length + 4) ** 2
    possible = in_range & ~silhouette & (similarity >= 0.925)
    dark = ground & possible & (luma <= level - contrast)
    if dark.sum() < 5:
        return None
    shade = float(np.percentile(luma[dark], 30))
    # Estimate the shadow's umbra from the contact neighborhood. A brightening
    # penumbra may grow a short distance from it without connecting dark terrain
    # through long streaks of weak contrast.
    core = possible & (luma <= min(level - contrast, shade + 0.32 * (level - shade)))
    fringe = possible & (luma <= min(level - 5, shade + 0.70 * (level - shade)))

    # An opening breaks narrow texture bridges before checking ownership.
    region = (
        _binary(core).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    )
    contact_gap = max(2, round(0.026 * length))
    contact = _binary(feet).filter(ImageFilter.MaxFilter(2 * contact_gap + 1))
    seeds = np.argwhere(np.asarray(contact) & np.asarray(region))
    subject_area = np.count_nonzero(silhouette)
    components = []
    for y, x in seeds:
        point = int(x), int(y)
        if region.getpixel(point) != 255:
            continue
        ImageDraw.floodfill(region, point, 128)
        component = np.asarray(region) == 128
        # Remove this component before processing the next contact pixel.
        region = region.point([0 if v == 128 else v for v in range(256)])
        area = int(component.sum())
        if not max(8, 0.004 * subject_area) < area <= 2.8 * subject_area:
            continue
        # A dark floor continuing beyond the search radius has no resolved edge.
        component_mask = _binary(component)
        if (
            (~in_range)
            & np.asarray(component_mask.filter(ImageFilter.MaxFilter(3)), dtype=bool)
        ).any():
            continue
        components.append((area, component_mask, np.median(rgb[component], axis=0)))
    if not components:
        return None
    components.sort(key=lambda item: item[0], reverse=True)
    area, best, primary_color = components[0]
    # A foot can occlude part of a single shadow. Recover a small adjacent contact
    # component only when its attenuation also matches the primary shadow.
    satellite = Image.new("L", size)
    x1, y1, x2, y2 = best.getbbox()
    for n, secondary, color in components[1:]:
        a, b, c, d = secondary.getbbox()
        gap = np.hypot(max(0, a - x2, x1 - c), max(0, b - y2, y1 - d))
        if (
            n <= area * 0.45
            and gap <= max(3, 0.10 * length)
            and np.linalg.norm(color - primary_color)
            <= max(9, 0.20 * np.linalg.norm(reference - primary_color))
        ):
            satellite = ImageChops.lighter(satellite, secondary)

    # Prompt well inside the shadow. Coordinates come entirely from this frame.
    interior = best
    while True:
        smaller = interior.filter(ImageFilter.MinFilter(3))
        if smaller.getbbox() is None:
            break
        interior = smaller
    ys, xs = np.nonzero(np.asarray(interior))
    center = np.argmin((xs - xs.mean()) ** 2 + (ys - ys.mean()) ** 2)
    seed = (
        crop[0] + min(patch.width - 1, int((xs[center] + 0.5) * patch.width / size[0])),
        crop[1]
        + min(patch.height - 1, int((ys[center] + 0.5) * patch.height / size[1])),
    )
    penumbra = max(2, round(0.019 * length))
    possible_edge = _binary(fringe)

    def to_full(component):
        full = Image.new("L", image.size)
        if component.getbbox():
            expanded = component.filter(ImageFilter.MaxFilter(2 * penumbra + 1))
            edged = ImageChops.multiply(possible_edge, expanded)
            full.paste(edged.resize(patch.size, Image.Resampling.NEAREST), crop[:2])
        return ImageChops.subtract(full, subject)

    primary = to_full(best)
    # Downsampling a large frame can cover a thin piece of the subject. Keep
    # prompts on actual full-resolution ground even in that case.
    if not primary.getpixel(seed):
        bounds = primary.getbbox()
        if bounds is None:
            return None
        ys, xs = np.nonzero(np.asarray(primary.crop(bounds)))
        nearest = np.argmin(
            (xs + bounds[0] - seed[0]) ** 2 + (ys + bounds[1] - seed[1]) ** 2
        )
        seed = int(xs[nearest] + bounds[0]), int(ys[nearest] + bounds[1])
    return primary, to_full(satellite), seed


def _refine(estimate, subject, seed, candidates, collar):
    area = estimate.histogram()[255]
    best_iou = 0.0
    best = None
    for score, mask in candidates:
        if mask.size != estimate.size:
            continue
        binary = mask.convert("L").point(lambda v: 255 if v else 0)
        if not binary.getpixel(seed):
            continue
        total = binary.histogram()[255]
        foreign = ImageChops.multiply(binary, subject).histogram()[255]
        overlap = ImageChops.multiply(binary, estimate).histogram()[255]
        iou = overlap / (total + area - overlap)
        if (
            foreign <= 0.10 * total
            and overlap >= 0.72 * total
            and overlap >= 0.60 * area
            and iou > max(0.50, best_iou)
        ):
            best_iou = iou
            best = binary, score
    if best is None:
        return estimate, {"refinement": "no_agreeing_model_mask"}
    # Keep edges supported by the other estimate within a narrow collar. This
    # rejects dark ground streaks and prevents the model from expanding into
    # unrelated terrain. The caller handles any opposite-foot contact separately.
    box = estimate.getbbox()
    crop = (
        max(0, box[0] - collar),
        max(0, box[1] - collar),
        min(estimate.width, box[2] + collar),
        min(estimate.height, box[3] + collar),
    )
    prior, model = estimate.crop(crop), best[0].crop(crop)
    vicinity = ImageFilter.MaxFilter(2 * collar + 1)
    voted = ImageChops.lighter(
        ImageChops.multiply(prior, model.filter(vicinity)),
        ImageChops.multiply(model, prior.filter(vicinity)),
    )
    refined = Image.new("L", estimate.size)
    refined.paste(voted, crop[:2])
    return ImageChops.subtract(refined, subject), {
        "refinement": "model_agreed",
        "model_mask_iou_with_estimate": round(best_iou, 4),
        "model_predicted_iou": round(float(best[1]), 4),
    }


def propose_shadow(image: Image.Image, subject_mask: Image.Image, *, segment_at=None):
    """Return a disjoint binary mask and diagnostic metadata, possibly empty.

    An optional segment_at(x, y) returns (predicted IoU, full-size mask) pairs.
    Its prompt is generated only if the image has an attached dark component.
    """
    if image.size != subject_mask.size:
        raise ValueError("Subject mask dimensions must match the current frame.")
    subject = subject_mask.convert("L").point(lambda v: 255 if v else 0)
    box = subject.getbbox()
    estimate = _local_estimate(image, subject, box) if box else None
    meta = {"method": "contact_and_ground_attenuation", "refinement": "not_requested"}
    if estimate is None:
        return Image.new("L", image.size), {
            **meta,
            "status": "no_attached_shadow_evidence",
        }
    mask, satellite, seed = estimate
    meta.update(status="proposed", shadow_seed_xy=list(seed))
    if segment_at is not None:
        length = max(box[2] - box[0], box[3] - box[1])
        mask, detail = _refine(
            mask,
            subject,
            seed,
            segment_at(*seed),
            max(2, min(6, round(0.018 * length))),
        )
        meta.update(detail)
    return ImageChops.lighter(mask, satellite), meta
