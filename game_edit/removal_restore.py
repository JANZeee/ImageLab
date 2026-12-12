"""Remove one recorded addition by recovering its image before compositing."""

from io import BytesIO

from PIL import Image, ImageChops

from .catalog import RevisionConflict, digest, visible_image_key
from .pixel_regions import max_channel_change


def restore_target_id(case):
    """Advertise eligible saved edits. Pixel and attachment evidence is checked on execution."""
    kind = case.get("source_kind")
    if kind not in {"local_hud", "local_composite", "layout_edit"}:
        return None
    targets = case.get("target_ids")
    if (not isinstance(targets, list) or len(targets) != 1 or case.get("label_revision")
            or not case.get("before_sha256") or not case.get("after_sha256")
            or not any(obj.get("id") == targets[0] for obj in case.get("objects", []))):
        return None
    if kind in {"local_hud", "local_composite"} and case.get("mask_sha256"):
        return targets[0]
    if kind == "layout_edit":
        proof = case.get("layout_verification", {})
        if (proof.get("status") == "pass" and proof.get("target_ids") == targets
                and proof.get("image_sha256") == case["after_sha256"] and proof.get("source_sha256") == case["before_sha256"]
                and proof.get("plan_sha256") == case.get("layout_plan_sha256")
                and [obj.get("id") for obj in proof.get("objects", [])] == targets):
            return targets[0]
    return None


def _checked_asset(pair, role):
    try:
        data = pair.asset(role).read_bytes()
    except (KeyError, FileNotFoundError, ValueError) as exc:
        raise RevisionConflict("添加案例缺少可核验的底图、成图或图层。") from exc
    if digest(data) != pair.data.get(role + "_sha256"):
        raise RevisionConflict("添加案例的底图、成图或图层摘要发生变化，请重新核对。")
    return data


def _support(pair, size):
    from .removal import _checked_box

    record = pair.data
    if record["source_kind"] == "layout_edit":
        proof = record["layout_verification"]
        # Early exact-box renderers verified the body rectangle without saving an alpha plane.
        if not record.get("alpha"):
            if proof.get("ground_contact") or proof.get("outside_changed_pixels") != 0 or record.get("alpha_sha256"):
                raise RevisionConflict("未找到与该人物绑定的轮廓或投影。")
            allowed = Image.new("L", size)
            allowed.paste(255, _checked_box(proof["objects"][0]["bbox_xyxy"], size))
            return allowed, "verified_layout_bbox"
        roles = ["alpha", "shadow"] if proof.get("ground_contact") else ["alpha"]
    else:
        roles = ["mask"]
    allowed = Image.new("L", size)
    for role in roles:
        with Image.open(BytesIO(_checked_asset(pair, role)), formats=["PNG"]) as layer:
            if layer.size != size or layer.mode != "L":
                raise RevisionConflict("保存的图层尺寸或通道无法与成图对齐。")
            allowed = ImageChops.lighter(allowed, layer.point([0] + [255] * 255))
    if roles == ["mask"]:
        obj = next(o for o in record["objects"] if o["id"] == record["target_ids"][0])
        if allowed.getbbox() != _checked_box(obj["bbox_xyxy"], size):
            raise RevisionConflict("记录的新增对象与保存的选区边界不符。")
    return allowed, "+".join(roles)


def _background_annotations(catalog, case, clean):
    from .removal import _input_annotations

    parent = case.get("parent_case_id")
    frame = case.get("parent_frame")
    if parent is None:
        return {"image_sha256": digest(clean), "case_id": None, "frame": "upload", "has_object_reference": False,
                "objects": [], "annotation_source": None, "label_revision": None}
    background = catalog.edit_source({"case_id": parent, "frame": frame})
    # Parent frames may be JPEGs, or their equivalent PNG can have different compression.
    if background.pixels != clean and visible_image_key(BytesIO(background.pixels)) != visible_image_key(BytesIO(clean)):
        raise RevisionConflict("添加前的底图与来源案例不符。")
    revision = background.parent.get("label_revision") if frame == "after" else None
    return _input_annotations(background, frame, digest(clean), revision)


def restore_source(catalog, payload):
    from .removal import _annotation_checksum, _png, _verify_source

    # A mask, prompt, feather or proposal describes a different edit from an exact layer removal.
    if (payload.get("frame", "after") != "after" or payload.keys() - {
        "provider", "frame", "case_id", "target_id", "after_sha256", "annotation_revision"
    }):
        raise ValueError("原底图还原需要从添加案例的成图选择单个新增对象。")
    pair = catalog.get(payload.get("case_id"))
    case = pair.data
    current = _checked_asset(pair, "after")
    sha = digest(current)
    _verify_source(case, "after", sha, case.get("label_revision"), payload)
    target = restore_target_id(case)
    if not target or target != payload.get("target_id"):
        raise ValueError("该成图缺少可独立还原的单一新增对象；可使用掩膜移除。")
    clean = _checked_asset(pair, "before")
    with Image.open(BytesIO(current)) as after, Image.open(BytesIO(clean)) as before:
        if before.size != after.size:
            raise RevisionConflict("添加前后的图像尺寸不一致。")
        size = before.size
        one, two = before.convert("RGBA"), after.convert("RGBA")
        difference = max_channel_change(one.convert("RGB"), two.convert("RGB"))
        difference = ImageChops.lighter(difference, ImageChops.difference(one.getchannel("A"), two.getchannel("A")))
    changed = difference.point([0] + [255] * 255)
    allowed, support_role = _support(pair, size)
    if not changed.getbbox() or ImageChops.subtract(changed, allowed).getbbox():
        raise RevisionConflict("成图变化与保存的对象或投影范围不一致。")
    annotations = _background_annotations(catalog, case, clean)
    # The bound frame may contain genuine objects that were hidden by the inserted layer.
    # Restore labels from that actual frame, including an explicitly confirmed empty set.
    source = catalog.edit_source({"case_id": case["id"], "frame": "after"})
    if source.pixels != current or source.parent.get("label_revision") != case.get("label_revision"):
        raise RevisionConflict("还原期间成图或标注发生变化。")
    mask = _png(allowed)
    rect = list(allowed.getbbox())
    checks = {"input_size": list(size), "output_size": list(size), "same_dimensions": True, "pixels_identical": False,
              "changed_bbox_xyxy": list(changed.getbbox()), "allowed_pixels": allowed.histogram()[255],
              "changed_pixels": changed.histogram()[255], "outside_changed_pixels": 0, "source_restored_exactly": True}
    geometry = {"selection": "source_layer", "target_id": target, "coordinate_system": "absolute_pixels_xyxy_half_open",
                "selection_bbox_xyxy": rect, "allowed_bbox_xyxy": rect, "selection_sha256": digest(mask)}
    metadata = {
        **source.origin, "parent_image_sha256": sha, "parent_label_revision": case.get("label_revision"),
        "title": case.get("title", target) + " · 还原新增对象", "instruction": f"移除新增的 {target}，还原添加前的画面。",
        "source": "已保存的添加前底图", "source_kind": "restored_source", "operation": "remove",
        "task_scope": "masked_removal", "editor_provider": "restore_source", "pixel_checks": checks,
        "removal": {"method": "restore_source", "model": None, "inference_calls": 0,
                    "geometry": geometry, "support_role": support_role, "restored_image_sha256": digest(clean),
                    "background_annotations": annotations, "background_annotations_sha256": _annotation_checksum(annotations),
                    "removed_object_ids": [target], "review_object_ids": []},
        "target_ids": [], "objects": annotations["objects"], "has_object_reference": annotations["has_object_reference"],
        "annotation_source": "restored_source_reference" if annotations["has_object_reference"] else "unlabeled",
    }
    # Commit once per image, target, edit support and source-label revision. A retry
    # returns the current public labels of the previously saved result.
    recipe = _annotation_checksum({"version": 1, "parent": case["id"], "frame": sha, "target": target,
                                   "mask": digest(mask), "background": metadata["removal"]["background_annotations_sha256"]})
    metadata["removal"]["restore_key"] = recipe
    cid = "local-" + recipe[:32]
    saved_case = catalog.imports / cid / "case.json"
    if not saved_case.is_file():
        try:
            return catalog.save(current, clean, metadata, mask, case_id=cid)
        except OSError:
            if not saved_case.is_file():
                raise
    previous = catalog.get(cid)
    if (previous.data.get("removal", {}).get("restore_key") != recipe
            or _checked_asset(previous, "after") != clean or _checked_asset(previous, "before") != current
            or _checked_asset(previous, "mask") != mask):
        raise RevisionConflict("已保存的还原记录与此次请求不匹配。")
    return previous.public()
