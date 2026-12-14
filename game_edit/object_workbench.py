"""Bind object diagnostics to a frozen layout, its verified materials, and one image revision."""

import json
import re
from io import BytesIO

from PIL import Image, ImageChops

from . import layout, object_diagnostics
from .catalog import RevisionConflict, digest
from .layout_render import _read_rgba, _verify_instance, project_sprite, render_layout
from .layout_contact import apply_contact


def _png(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _evidence(catalog, pair, oid):
    record = pair.data
    if record.get("source_kind") != "layout_edit":
        raise ValueError("对象诊断需要包含冻结布局和原始素材的人物插入案例。")
    folder, plan = layout.read_plan(catalog, record["layout_plan_id"])
    key = record.get("layout_material_key", record["layout_render_key"])
    if record["layout_plan_sha256"] != plan["plan_sha256"] or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise RevisionConflict("成图和冻结布局不匹配。")
    scene = pair.asset("after").read_bytes()
    original = (folder / "source.png").read_bytes()
    if digest(original) != plan["source_sha256"] or digest(scene) != record["after_sha256"]:
        raise RevisionConflict("成图或布局底图已发生变化。")
    targets = {obj["id"]: obj for obj in plan["objects"]}
    if oid not in targets:
        raise ValueError("请选择冻结布局中的一个人物。")
    materials = folder / "materials" / key
    manifest = json.loads((materials / "manifest.json").read_bytes())
    proof = {obj["id"]: obj for obj in record["layout_verification"]["objects"]}
    with Image.open(BytesIO(original)) as image:
        background = image.convert("RGBA")
    guarded = any("actor_geometry" in obj for obj in targets.values())
    if guarded:
        stored = pair.asset("alpha").read_bytes()
        if digest(stored) != record.get("alpha_sha256"):
            raise RevisionConflict("人物轮廓蒙版摘要与布局不符。")
        stored_alpha = object_diagnostics._read_alpha(stored, background.size)
        reconstructed = Image.new("L", background.size)
    if contact := record["layout_verification"].get("ground_contact"):
        raw_shadow = pair.asset("shadow").read_bytes()
        if (digest(raw_shadow) != contact["shadow_opacity_sha256"]
                or digest(pair.asset("alpha").read_bytes()) != record["alpha_sha256"]):
            raise RevisionConflict("地面接触层摘要与渲染记录不一致。")
        shadow = object_diagnostics._read_alpha(raw_shadow, background.size)
        background = apply_contact(background, shadow)
    alpha = Image.new("L", background.size)
    sprites = {}
    for obj_id, obj in targets.items():
        entry = manifest[obj_id]
        # Layout writes numbered PNGs, never accept an arbitrary path from the manifest.
        if not re.fullmatch(r"[1-9][0-9]*\.png", entry["file"]):
            raise RevisionConflict("人物素材清单无效。")
        raw = (materials / entry["file"]).read_bytes()
        if digest(raw) != entry["sha256"] or entry["sha256"] != proof[obj_id]["sprite_sha256"]:
            raise RevisionConflict("人物素材与原始渲染记录不匹配。")
        sprites[obj_id] = raw
        layer, rect, contract = project_sprite(raw, obj, background.size)
        l, t = rect[:2]
        if guarded:
            reconstructed.paste(layer.getchannel("A"), (l, t))
        if obj_id == oid:
            sprite = raw
            alpha.paste(layer.getchannel("A"), (l, t))
            selected_layer, selected_box, selected_contract = layer, rect, contract
        else:
            background.alpha_composite(layer, (l, t))
    if guarded and ImageChops.difference(stored_alpha, reconstructed).getbbox():
        raise RevisionConflict("保存的人物蒙版与冻结布局及其素材不符。")
    if selected_contract:
        with Image.open(BytesIO(scene)) as decoded:
            measurement = _verify_instance(background.crop(selected_box), decoded.convert("RGBA").crop(selected_box),
                                           selected_layer.getchannel("A"), oid, selected_box,
                                           contract=selected_contract)
        expected = {**measurement, "planned_bbox_xyxy": targets[oid]["bbox_xyxy"],
                    "layer_bbox_xyxy": list(selected_box)}
        if any(proof[oid].get(key) != value for key, value in expected.items()):
            raise RevisionConflict("人物测量记录与成图、素材和冻结条件不符。")
    return plan, targets[oid], scene, sprite, _png(background), _png(alpha), original, sprites


def _refit_contact(original, sprites, plan, corrected, args, contact, prior_shadow, new_alpha, receipt):
    # A refit moves the soles as well as the body. Rebuild the validated ground
    # layer from the new feet before checking the derived image and its label.
    oid = corrected["id"]
    revised = [{**obj, "bbox_xyxy": corrected["bbox_xyxy"]} if obj["id"] == oid else obj
               for obj in plan["objects"]]
    attachments = {}
    output, proof = render_layout(original, {**plan, "objects": revised}, sprites,
                                  ground_contact=contact["options"], mask_sink=attachments.update)
    base = _read_rgba(original, ["PNG"], "插入前画面")
    shadow = object_diagnostics._read_alpha(attachments["shadow.png"], base.size)
    background = apply_contact(base, shadow)
    for other in revised:
        if other["id"] != oid:
            layer, rect, _ = project_sprite(sprites[other["id"]], other, base.size)
            background.alpha_composite(layer, rect[:2])
    binding = digest(output)
    report = object_diagnostics.diagnose(**{
        **args, "background": _png(background), "scene": output, "alpha": new_alpha,
        "label": corrected, "label_image_sha256": binding,
    })
    old_body = object_diagnostics._read_alpha(args["alpha"], base.size)
    new_body = object_diagnostics._read_alpha(new_alpha, base.size)
    prior_ground = object_diagnostics._read_alpha(prior_shadow, base.size)
    body_union = ImageChops.lighter(old_body, new_body).point(object_diagnostics._NONZERO)
    ground_union = ImageChops.lighter(prior_ground, shadow).point(object_diagnostics._NONZERO)
    delta = object_diagnostics._change_mask(
        _read_rgba(args["scene"], ["PNG"], "修复前画面"),
        _read_rgba(output, ["PNG"], "修复画面"))
    outside_body = ImageChops.subtract(delta, body_union)
    outside_allowed = ImageChops.subtract(outside_body, ground_union).histogram()[255]
    if outside_allowed or report["classification"] != "pass":
        raise RevisionConflict("重新放置人物与接触阴影后未通过像素校验。")
    receipt.update(after=report, ground_contact=proof["ground_contact"], changed_pixels=delta.histogram()[255],
                   outside_object_changed_pixels=outside_body.histogram()[255],
                   outside_object_and_ground_changed_pixels=outside_allowed)
    return output, binding, attachments["shadow.png"]


def run_diagnostics(catalog, payload, *, repair=False):
    if payload.keys() - {"case_id", "object_id", "after_sha256", "label_revision", "policy", "matte_policy"}:
        raise ValueError("对象诊断参数无效。")
    case_id, oid = payload.get("case_id"), payload.get("object_id")
    if not isinstance(case_id, str) or not isinstance(oid, str):
        raise ValueError("请选择案例和人物。")
    policy = payload.get("policy", "exact")
    if policy not in ("exact", "envelope"):
        raise ValueError("请选择精确框或允许放置区。")
    pair = catalog.get(case_id)
    record = pair.data
    revision = record.get("label_revision")
    if (payload.get("after_sha256") != record["after_sha256"] or payload.get("label_revision") != revision
            or pair.last_revision_on_disk != revision):
        raise RevisionConflict("图像或标注已更新，请刷新后再诊断。")
    plan, target, scene, sprite, background, alpha, original, sprites = _evidence(catalog, pair, oid)
    matte_policy = payload.get("matte_policy")
    if matte_policy is not None:
        info = record.get("layout_appearance_sheet") or {}
        path = info.get("file", "")
        if (matte_policy != "reserved_spill" or record.get("editor_provider") not in ("gemini", "openai", "compatible")
                or not re.fullmatch(r"sheets/[0-9a-f]{64}/[0-9a-f]{32}\.png", path)):
            raise ValueError("边界去色需要原始品红素材图和保留底色的生成记录。")
        raw = (catalog.runs / "layouts" / plan["plan_id"] / path).read_bytes()
        if digest(raw) != info.get("sha256"):
            raise RevisionConflict("原始抠像素材图的摘要与渲染记录不符。")
        from .layout_cloud import split_layout_sheet
        sheet = _read_rgba(raw, ["PNG"], "原始抠像素材图")
        if sheet.getchannel("A").getextrema() != (255, 255):
            raise ValueError("这份素材图已经带有透明通道，无法核实原始抠像底色。")
        recovered = split_layout_sheet(raw, [obj["id"] for obj in plan["objects"]])
        if recovered[oid] != sprite:
            raise RevisionConflict("从原始品红素材图提取的人物与所选图层不一致。")
    objects = list(record.get("objects", []))
    indices = [i for i, obj in enumerate(objects) if obj["id"] == oid]
    if not indices:
        known = {o["id"] for o in plan["objects"] + plan.get("context_objects", [])}
        unbound = [i for i, obj in enumerate(objects) if obj["id"] not in known]
        if unbound:
            if len(plan["objects"]) == 1 and len(unbound) == 1 and not plan.get("context_objects"):
                indices = unbound
            else:
                raise ValueError("无法唯一关联原有标注与该人物，请人工核对对象 ID。")
    if len(indices) > 1:
        raise ValueError("存在重复的人物 ID，请先核对标注。")
    label = objects[indices[0]] if indices else None
    args = dict(background=background, scene=scene, sprite=sprite, alpha=alpha, target=target,
                label=label, label_image_sha256=record["after_sha256"] if label else None,
                policy=policy, matte_key="magenta" if record.get("editor_provider") in ("gemini", "openai", "compatible") else None,
                matte_policy=matte_policy)
    if not repair:
        diagnostic = object_diagnostics.diagnose(**args)
        proof = record["layout_verification"]
        if "ground_contact" in proof:
            diagnostic["evidence"].update(
                background_includes_bound_shadow=True,
                shadow_opacity_sha256=proof["ground_contact"]["shadow_opacity_sha256"],
                scene_vs_source_outside_all_body_alpha_changed_pixels=proof["outside_body_alpha_changed_pixels"],
                scene_vs_source_outside_allowed_support_changed_pixels=proof["outside_allowed_support_changed_pixels"],
            )
        return {"diagnostic": diagnostic}
    # Derivations have one immutable parent; duplicate clicks recover the same result.
    recipe = layout._hash({"version": 1, "parent": case_id, "image": digest(scene), "target": oid,
                           "plan": plan["plan_sha256"], "revision": revision, "policy": policy,
                           **({"matte_policy": matte_policy} if matte_policy else {})})
    derived_id = "local-" + recipe[:32]
    with layout._render_lock(catalog.runs / "object-locks" / recipe):
        try:
            existing = catalog.get(derived_id)
        except KeyError:
            existing = None
        if existing is not None:
            if existing.last_revision_on_disk is not None:
                raise RevisionConflict("派生案例已有新的标注版本，原验收仅适用于首次保存的标注。")
            if (existing.data.get("object_repair_key") != recipe
                    or digest(existing.asset("after").read_bytes()) != existing.data["after_sha256"]
                    or digest(existing.asset("alpha").read_bytes()) != existing.data["alpha_sha256"]):
                raise RevisionConflict("已保存修复与原始记录不匹配。")
            return {"case": existing.public(), "receipt": existing.data["object_repair"]}
        output, support, corrected, bound, receipt = object_diagnostics.repair_once(**args)
        attachments = {"alpha.png": support}
        contact = record["layout_verification"].get("ground_contact")
        if contact and receipt["action"] == "refit_at_anchor":
            output, bound, attachments["shadow.png"] = _refit_contact(
                original, sprites, plan, corrected, args, contact, pair.asset("shadow").read_bytes(), support, receipt
            )
        if catalog.get(case_id).last_revision_on_disk != revision:
            raise RevisionConflict("诊断期间标注已更新，请重新诊断。")
        if output == scene and corrected == label and bound == args["label_image_sha256"]:
            return {"case": None, "receipt": receipt}
        if corrected is None or bound != digest(output):
            raise RevisionConflict("修复后缺少与新图像绑定的对象标注。")
        if indices:
            objects[indices[0]] = corrected
        else:
            objects.append(corrected)
        saved = catalog.save(scene, output, {
            **{k: record[k] for k in ("group", "scene_group", "split", "source_url", "attribution", "license") if k in record},
            **({"generation_origin": origin} if (origin := catalog.generation_origin(pair)) else {}),
            "source_kind": "object_repair", "source": "对象级局部修复",
            "title": record["title"][:130] + " · " + oid[:23], "instruction": "对选定人物执行一次局部修复。",
            "parent_case_id": case_id, "parent_frame": "after", "parent_label_revision": revision,
            "origin_layout_plan_id": plan["plan_id"], "object_repair_key": recipe,
            "object_repair": receipt, "object_policy": policy, "has_object_reference": True,
            "annotation_source": "verified_layout_alpha", "objects": objects, "target_ids": [oid],
        }, attachments=attachments, case_id=derived_id)
        return {"case": saved, "receipt": receipt}
