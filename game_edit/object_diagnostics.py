"""Diagnose and repair a single verified cutout relative to its pre-insertion frame."""

from io import BytesIO

from PIL import Image, ImageChops, ImageFilter, ImageOps

from . import matte_spill
from .catalog import digest
from .layout_guard import observed_actor_geometry
from .layout_render import _fit_sprite, _placements, _read_rgba, project_sprite


_NONZERO = [0] + [255] * 255
_ASPECT_LIMIT = 0.12


def _png(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _change_mask(before, after):
    bands = ImageChops.difference(before, after).split()
    delta = bands[0]
    for band in bands[1:]:
        delta = ImageChops.lighter(delta, band)
    return delta.point(_NONZERO)


def _read_alpha(raw, size):
    try:
        with Image.open(BytesIO(raw), formats=["PNG"]) as mask:
            if mask.size != size or mask.mode not in {"1", "L"} or mask.is_animated:
                raise ValueError("对象 alpha 必须是与画布尺寸相同的单帧灰度 PNG。")
            return mask.convert("L")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("对象 alpha 无法解码。") from exc


def _chroma(image):
    red, green, blue = image.convert("RGB").split()
    excess = ImageChops.subtract(ImageChops.darker(red, blue), green)
    strong = excess.point(lambda value: 255 if value >= 24 else 0)
    bright = ImageChops.darker(red, blue).point(lambda value: 255 if value >= 48 else 0)
    return ImageChops.multiply(strong, bright)


def _edge_parts(layer):
    support = layer.getchannel("A").point(_NONZERO)
    padded = ImageOps.expand(support, 2, fill=0)
    core = padded.filter(ImageFilter.MinFilter(5)).crop((2, 2, support.width + 2, support.height + 2))
    return core, ImageChops.subtract(support, core)


def _fringe_mask(layer, displayed, core, edge):
    # A tinted background alone is insufficient. Require the projected sprite and the
    # displayed boundary to share the known forbidden backing colour. Protect a nearby
    # naturally magenta interior (for example dyed hair or a garment).
    sprite_key = _chroma(layer)
    affected = ImageChops.multiply(edge, ImageChops.multiply(sprite_key, _chroma(displayed)))
    coloured_interior = ImageChops.multiply(sprite_key, core).filter(ImageFilter.MaxFilter(5))
    return ImageChops.subtract(affected, coloured_interior)


def _inspect(background, scene, sprite, alpha, target, label, label_image_sha256, policy, matte_key, matte_policy):
    if policy not in ("exact", "envelope") or matte_key not in (None, "magenta"):
        raise ValueError("未知的布局约束或抠图色键。")
    if matte_policy not in (None, "reserved_spill") or (matte_policy and matte_key != "magenta"):
        raise ValueError("边界去色需要已保留的品红抠像底色。")
    if not isinstance(target, dict) or not isinstance(target.get("id"), str):
        raise ValueError("需要冻结的人物记录。")
    base = _read_rgba(background, ["PNG"], "插入前画面")
    frame = _read_rgba(scene, ["PNG"], "当前画面")
    native = _read_rgba(sprite, ["PNG"], "人物素材")
    if frame.size != base.size:
        raise ValueError("前后画面尺寸不一致。")
    oid = target["id"]
    plan = {"canvas_size": frame.size, "objects": [target]}
    box = _placements(plan, frame.size, {oid: sprite})[oid]
    alpha_image = _read_alpha(alpha, frame.size)
    support_box = alpha_image.getbbox()
    native_box = native.getchannel("A").getbbox()
    if native_box is None:
        raise ValueError("人物素材没有可见前景。")
    changes = _change_mask(base, frame)
    support = alpha_image.point(_NONZERO)
    inside = ImageChops.multiply(changes, support)
    visible = inside.getbbox()
    outside = ImageChops.subtract(changes, support).histogram()[255]
    visual, annotations, evidence_issues = [], [], []
    frame_sha = digest(scene)
    evidence = {
        "image_sha256": frame_sha, "background_sha256": digest(background),
        "sprite_sha256": digest(sprite), "alpha_sha256": digest(alpha),
        "planned_bbox_xyxy": list(box), "native_alpha_bbox_xyxy": list(native_box),
        "alpha_bbox_xyxy": list(support_box) if support_box else None,
        "visible_bbox_xyxy": list(visible) if visible else None,
        "protected_changed_pixels": outside, "aspect_ratio_relative_error": None,
        "core_sprite_mismatch_pixels": None, "alpha_matches_projected_sprite": None,
        "aspect_error_limit": _ASPECT_LIMIT, "magenta_edge_pixels": None,
        "coordinate_system": "absolute_pixels_xyxy_half_open",
    }
    layer = fringe = None
    guided = "actor_geometry" in target
    if outside:
        visual.append("protected_pixels_changed")
    if not visible or not support_box:
        evidence_issues.append("object_not_visible")
    else:
        l, t, r, b = support_box
        sw, sh = r-l, b-t
        if min(sw, sh) < 2:
            evidence_issues.append("insufficient_support")
        else:
            if guided:
                projected, rect, contract = project_sprite(sprite, target, base.size)
                projection_box = projected.getchannel("A").getbbox()
                expected_box = tuple(v + rect[i % 2] for i, v in enumerate(projection_box))
                layer = projected.crop(projection_box)
                if expected_box != support_box:
                    evidence_issues.append("layer_provenance_unverified")
                    # Keep auditing the provided layer without treating a mismatch
                    # with the fixed placement as permission to redraw the scene.
                    layer = _fit_sprite(sprite, oid, (sw, sh))
                try:
                    observed = observed_actor_geometry(alpha_image.crop(support_box), base.crop(support_box),
                                                       frame.crop(support_box), (l, t), contract)
                    evidence["actor_geometry"] = {**observed, "alpha_bbox_xyxy": list(support_box),
                                                  "visible_bbox_xyxy": list(visible)}
                except ValueError as error:
                    evidence["actor_geometry"] = {"status": "fail", "reason": str(error)}
                    visual.append("actor_geometry_missed")
                if any(alpha_image.crop(rect).getbbox() for rect in contract["protected_boxes"]):
                    visual.append("protected_pixels_changed")
            else:
                layer = _fit_sprite(sprite, oid, (sw, sh))
            expected_alpha = layer.getchannel("A")
            alpha_disagrees = ImageChops.difference(alpha_image.crop(support_box), expected_alpha).getbbox()
            core, edge = _edge_parts(layer)
            displayed = frame.crop(support_box)
            expected = Image.alpha_composite(base.crop(support_box), layer)
            mismatch = _change_mask(displayed, expected)
            if matte_policy == "reserved_spill":
                recovered, eligible, band, radius = matte_spill.candidate(layer, base.crop(support_box))
                pending = _change_mask(displayed, recovered)
                # Every pixel must match the projected original or the one permitted
                # corrected value. Even a change inside the boundary can be unrelated.
                if ImageChops.multiply(mismatch, pending).getbbox():
                    evidence_issues.append("unbound_boundary_pixels")
                mismatch = ImageChops.multiply(mismatch, pending)
                fringe = ImageChops.multiply(eligible, pending)
                evidence["matte_recovery"] = {
                    "method": matte_spill.METHOD, "band_width_px": radius,
                    "eligible_pixels": eligible.histogram()[255], "pending_pixels": fringe.histogram()[255],
                    "displayed_magenta_band_pixels": matte_spill.displayed_key_pixels(displayed, band),
                    "appearance_status": "requires_visual_review",
                }
                if fringe.getbbox():
                    visual.append("reserved_matte_spill")
            core_mismatch = ImageChops.multiply(mismatch, core).histogram()[255]
            evidence["core_sprite_mismatch_pixels"] = core_mismatch
            evidence["alpha_matches_projected_sprite"] = not bool(alpha_disagrees)
            if alpha_disagrees or core_mismatch or not core.getbbox():
                evidence_issues.append("layer_provenance_unverified")
            if matte_key == "magenta" and not matte_policy and not evidence_issues:
                fringe = _fringe_mask(layer, displayed, core, edge)
                evidence["magenta_edge_pixels"] = fringe.histogram()[255]
                if evidence["magenta_edge_pixels"]:
                    visual.append("matte_fringe")
            native_ratio = (native_box[2]-native_box[0]) / (native_box[3]-native_box[1])
            relative = (sw/sh) / native_ratio - 1
            evidence["aspect_ratio_relative_error"] = round(relative, 6)
            if abs(relative) > _ASPECT_LIMIT and abs(sw - sh*native_ratio) > 1:
                visual.append("aspect_distortion")
            if not guided and policy == "exact" and visible != box:
                visual.append("exact_box_missed")
            if not guided and policy == "envelope":
                if not (box[0] <= l < r <= box[2] and box[1] <= t < b <= box[3]):
                    visual.append("outside_planned_envelope")
                # This is the lower-centre *silhouette* anchor, not a floor estimator.
                if b != box[3] or abs((l+r) - (box[0]+box[2])) > 1:
                    visual.append("bottom_anchor_missed")
    if not isinstance(label, dict):
        annotations.append("missing_label")
    else:
        if label.get("id") != oid:
            annotations.append("object_id_mismatch")
        if label.get("category") != target["category"]:
            annotations.append("category_mismatch")
        reported = label.get("bbox_xyxy")
        valid = isinstance(reported, (list, tuple)) and len(reported) == 4 and all(type(v) is int for v in reported)
        if visible and (not valid or tuple(reported) != visible):
            annotations.append("visible_bbox_mismatch")
    if label_image_sha256 != frame_sha:
        annotations.append("image_binding_mismatch")
    if evidence_issues:
        classification = "needs_review"
    elif visual and annotations:
        classification = "mixed_error"
    elif visual:
        classification = "visual_error"
    elif annotations:
        classification = "annotation_error"
    else:
        classification = "pass"
    manual = ["foot_to_floor_contact", "cast_shadow_and_light_consistency", "semantic_identity_and_naturalness"]
    if matte_key is None:
        manual.append("unverified_matte_palette")
    report = {"classification": classification, "scope": "single_bound_layer_geometry_and_visible_label",
              "layout_policy": "actor_geometry" if guided else policy, "matte_key": matte_key, "visual_errors": visual,
              "annotation_errors": annotations, "evidence_issues": evidence_issues, "evidence": evidence,
              "manual_review": manual, "naturalness_status": "not_measured"}
    return report, base, frame, alpha_image, native_box, layer, fringe


def diagnose(*, background, scene, sprite, alpha, target, label, label_image_sha256, policy="exact", matte_key=None,
             matte_policy=None):
    """Check a single version-bound cutout. Background must include all protected objects.

    The image verdict covers measurable geometry and declared key contamination. For
    matte_key='magenta' the original generation brief must explicitly reserve that colour.
    Category/identity are checked against the trusted plan; no semantic detector is run.
    """
    return _inspect(background, scene, sprite, alpha, target, label, label_image_sha256, policy, matte_key, matte_policy)[0]


def _updated_label(target, previous, visible):
    if isinstance(previous, dict) and previous.get("id") == target["id"] and previous.get("category") == "people":
        result = dict(previous)
    else:
        result = {}
        if target.get("description"):
            result["attributes"] = {"description": target["description"]}
    for field in ("confidence", "bbox_confidence", "category_confidence"):
        result.pop(field, None)
    result.update(id=target["id"], category="people", bbox_xyxy=list(visible), source="verified_layout_alpha",
                  bbox_source="measured_visible_difference", category_source="frozen_plan")
    return result


def _fit_at_anchor(sprite, target, native_box):
    l, t, r, b = target["bbox_xyxy"]
    nw, nh = native_box[2]-native_box[0], native_box[3]-native_box[1]
    scale = min((r-l)/nw, (b-t)/nh)
    w, h = max(1, round(nw*scale)), max(1, round(nh*scale))
    position = (l+(r-l-w)//2, b-h)
    return _fit_sprite(sprite, target["id"], (w, h)), position


def _clean_fringe(base, frame, mask, layer, fringe):
    box = mask.getbbox()
    patch = frame.crop(box)
    # Remove only the excess red+blue from a confirmed key-coloured foreground
    # pixel. Keep its alpha, its red–blue difference, and the source background.
    r, g, b, a = layer.split()
    excess = ImageChops.subtract(ImageChops.darker(r, b), g)
    corrected = Image.merge("RGBA", (ImageChops.subtract(r, excess), g, ImageChops.subtract(b, excess), a))
    patch.paste(Image.alpha_composite(base.crop(box), corrected), mask=fringe)
    output = frame.copy()
    output.paste(patch, box[:2])
    return output


def repair_once(*, background, scene, sprite, alpha, target, label, label_image_sha256, policy="exact", matte_key=None,
                matte_policy=None):
    """Return PNG, alpha PNG, label, bound hash, receipt. At most one action is applied.

    Updating the label and version binding of a successful visual edit is part of
    committing that edit. Mixed cases correct the label on the current pixels first.
    """
    before, base, frame, mask, native_box, layer, fringe = _inspect(
        background, scene, sprite, alpha, target, label, label_image_sha256, policy, matte_key, matte_policy)
    action = "no_change"
    output, new_alpha = scene, alpha
    updated, binding = label, label_image_sha256
    visual = set(before["visual_errors"])
    planned = before["evidence"]["planned_bbox_xyxy"]
    support_box = before["evidence"]["alpha_bbox_xyxy"]
    if before["evidence_issues"] or "protected_pixels_changed" in visual:
        action = "defer"
    elif before["annotation_errors"]:
        action = "repair_annotation"
    elif (support_box[0] < planned[0] or support_box[1] < planned[1]
          or support_box[2] > planned[2] or support_box[3] > planned[3]):
        # Erasing an already misplaced sprite would change pixels outside the approved region.
        action = "defer"
    elif (not matte_policy and "actor_geometry" not in target and policy == "envelope"
          and visual.intersection({"aspect_distortion", "bottom_anchor_missed"})):
        layer, position = _fit_at_anchor(sprite, target, native_box)
        canvas = base.copy()
        canvas.alpha_composite(layer, position)
        new_mask = Image.new("L", base.size)
        new_mask.paste(layer.getchannel("A"), position)
        output, new_alpha = _png(canvas), _png(new_mask)
        action = "refit_at_anchor"
    elif "matte_fringe" in visual:
        output = _png(_clean_fringe(base, frame, mask, layer, fringe))
        action = "decontaminate_matte"
    elif "reserved_matte_spill" in visual:
        rect = mask.getbbox()
        recovered, _, _, _ = matte_spill.candidate(layer, base.crop(rect))
        canvas = frame.copy()
        canvas.paste(recovered, rect[:2], mask=fringe)
        output = _png(canvas)
        action = "recover_reserved_matte"
    elif visual:
        action = "defer"
    if action in ("no_change", "defer"):
        return scene, alpha, label, label_image_sha256, {
            "action": action, "steps_used": 0, "before": before, "after": before,
            "changed_pixels": 0, "outside_object_changed_pixels": 0}
    result = _read_rgba(output, ["PNG"], "修复画面")
    result_mask = _read_alpha(new_alpha, frame.size)
    changed = _change_mask(base, result)
    visible = ImageChops.multiply(changed, result_mask.point(_NONZERO)).getbbox()
    from . import harness_policy
    strict = harness_policy.enabled()
    if visible is None and strict:
        return scene, alpha, label, label_image_sha256, {
            "action": "rejected", "attempted_action": action, "steps_used": 1, "before": before, "after": before,
            "rollback_reasons": ["object_no_longer_visible"], "changed_pixels": 0, "outside_object_changed_pixels": 0}
    if visible is None:
        raise ValueError("修复后对象无法定位。")
    updated, binding = _updated_label(target, label, visible), digest(output)
    after = diagnose(background=background, scene=output, sprite=sprite, alpha=new_alpha, target=target,
                     label=updated, label_image_sha256=binding, policy=policy, matte_key=matte_key, matte_policy=matte_policy)
    delta = _change_mask(frame, result)
    allowed = ImageChops.lighter(mask, result_mask).point(_NONZERO)
    outside = ImageChops.subtract(delta, allowed).histogram()[255]
    # Revalidate the proposed edit before publishing a new version.
    remaining = set(after["visual_errors"])
    reasons = []
    if outside:
        reasons.append("protected_pixels_changed")
    if after["evidence_issues"]:
        reasons.append("unverified_evidence")
    if remaining - visual:
        reasons.append("new_visual_defect")
    if after["annotation_errors"]:
        reasons.append("invalid_annotation")
    if strict and action != "repair_annotation" and not visual - remaining:
        reasons.append("no_visual_defect_resolved")
    if reasons:
        return scene, alpha, label, label_image_sha256, {
            "action": "rejected", "attempted_action": action, "steps_used": 1, "before": before, "after": before,
            **({"rollback_reasons": reasons} if strict else {}),
            "candidate_diagnosis": after, "changed_pixels": 0, "outside_object_changed_pixels": 0}
    return output, new_alpha, updated, binding, {
        "action": action, "steps_used": 1,
        "before": before, "after": after, "changed_pixels": delta.histogram()[255],
        "outside_object_changed_pixels": outside,
    }


def main():
    import argparse
    import json
    from pathlib import Path
    from tempfile import TemporaryDirectory

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("diagnose", "repair"))
    parser.add_argument("manifest", type=Path, help="JSON with background, scene, alpha, sprite paths, target, label, "
                        "label_image_sha256 and optional policy/matte_key. Paths are relative to the JSON file.")
    parser.add_argument("--out", type=Path, help="New output directory for the diagnosis or single repair.")
    args = parser.parse_args()
    if args.operation == "repair" and args.out is None:
        parser.error("repair requires --out")
    try:
        data = json.loads(args.manifest.read_bytes())
        for name in ("background", "scene", "alpha", "sprite"):
            data[name] = (args.manifest.parent / data[name]).read_bytes()
        if args.operation == "repair":
            image, alpha, label, image_sha, report = repair_once(**data)
        else:
            report = diagnose(**data)
        encoded = json.dumps(report, ensure_ascii=False, indent=2)
        if args.out is None:
            print(encoded)
            return
        if args.out.exists():
            raise ValueError("--out must be a new directory")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.out.parent) as tmp:
            output = Path(tmp) / "result"
            output.mkdir()
            (output / "report.json").write_text(encoded + "\n", encoding="utf-8")
            if args.operation == "repair":
                (output / "scene.png").write_bytes(image)
                (output / "alpha.png").write_bytes(alpha)
                (output / "label.json").write_text(json.dumps(
                    {"label": label, "image_sha256": image_sha}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            output.rename(args.out)
    except (OSError, TypeError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
