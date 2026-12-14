"""Persist Gemini's semantic verdict separately from immutable images and reference labels."""

import json
from datetime import UTC, datetime
from io import BytesIO

from PIL import Image

from . import scene_quality
from .catalog import RevisionConflict, digest
from .gemini import GeminiError
from .images import as_png, publish_bytes, read_source
from .layout import _render_lock
from .model_policy import gemini_key, vision_model, provider_for
from .review import review_edit
from .workflow import write_json

ROI_REVIEW_VERSION = "registered-roi-v2"
HUD_REVIEW_VERSION = "registered-hud-v3"
HUD_EDGE_REVIEW_VERSION = "registered-hud-v4"


def _folder(catalog, case):
    return catalog.runs / "semantic-reviews" / case["id"] / case["after_sha256"]


def public_reviews(catalog, case):
    if not case.get("after_sha256"):
        return case
    view = dict(case)
    for role in ("review", "recheck"):
        path = _folder(catalog, case) / (role + ".json")
        if path.is_file():
            record = json.loads(path.read_bytes())
            if record.get("reference_sha256") != case.get("reference_sha256") and case.get("source_kind") == "generated_scene":
                continue
            if record.get("before_sha256") == case.get("before_sha256") and record.get("after_sha256") == case["after_sha256"]:
                if "checked_label_revision" in record:
                    record["geometry_labels_current"] = record["checked_label_revision"] == case.get("label_revision")
                view["semantic_" + role] = record
                view.update(review_status=record["status"], review_reasons=record["reasons"])
                if record.get("geometry_labels_current") is False and record["status"] == "pass":
                    view.update(review_status="needs_review",
                                review_reasons=["当前标签已修订，请重新核验人物几何。"])
                if focus := record.get("focus"):
                    current = (record.get("instruction") == case.get("instruction")
                               and focus.get("mask_sha256") == case.get("mask_sha256")
                               and (focus["kind"] != "native_bar" or focus.get("label_revision") == case.get("label_revision"))
                               and (focus["kind"] != "registered_bar" or focus.get("registration") == case.get("hud_registration")))
                    if not current:
                        record["request_current"] = False
                        view.update(review_status="needs_review", review_reasons=["目标请求或所选几何已更新，请重新核验。"])
    from .page_image_review import attach_results_evidence
    from . import cs2_page_audit, cs2_feedback
    cs2_report = cs2_page_audit.saved(catalog, view)
    if cs2_report:
        view["cs2_page_audit"] = cs2_report
        if cs2_report["status"] != "passed" and view.get("review_status") == "pass":
            view["review_status"] = "needs_review"
    feedback = cs2_feedback.latest(catalog, view)
    if feedback is None and view.get("cs2_feedback", {}).get("trace", {}).get("feedback_id") and view.get("parent_case_id"):
        try:
            parent = catalog.get(view["parent_case_id"])
            parent_feedback = cs2_feedback.latest(catalog, parent.data)
            if parent_feedback and parent_feedback["selected_case_id"] == view["id"]:
                feedback = parent_feedback
        except (KeyError, FileNotFoundError):
            pass
    if feedback:
        view["cs2_feedback_report"] = feedback
    return attach_results_evidence(catalog, view)


def _intent(case):
    if case.get("source_kind") == "generated_scene":
        generation = case["generation"]
        return generation.get("effective_brief", generation["prompt"])
    instruction = case.get("instruction") or case.get("title") or "核查画面的编辑效果"
    if case.get("operation") == "remove" and case.get("removal"):
        geometry = case["removal"]["geometry"]
        instruction += f" 检查选区 {geometry['allowed_bbox_xyxy']} 内的人物或物体残留、接缝、投影和背景连续性。"
    if case.get("layout_verification"):
        for obj in case["layout_verification"]["objects"]:
            if measured := obj.get("actor_geometry"):
                instruction += (f"\n冻结实例 {obj['id']}，类别 {obj['category']}，放置区 {obj['planned_bbox_xyxy']}。"
                                f"目标脚点区域 {measured['foot_region_xyxy']}，身高范围 {measured['height_range_px']}。"
                                f"像素实测可见框 {obj['bbox_xyxy']}。检查真实人物、姿态、接地、光照和场景融合。")
            else:
                instruction += f"\n冻结实例 {obj['id']}，类别 {obj['category']}，计划框 {obj['bbox_xyxy']}。"
    if case.get("object_repair"):
        instruction += "\n对象：" + str(case.get("target_ids")) + "；修复动作：" + case["object_repair"]["action"]
    return instruction


def _local_evidence(catalog, pair, before, after):
    case = pair.data
    if case.get("source_kind") == "user_import" and "hud_registration" in case:
        from .hud_review import measure_registered_health

        registration = case["hud_registration"]
        evidence = measure_registered_health(before, after, case["instruction"], registration)
        return {"kind": "registered_bar", "bbox_xyxy": evidence.get("track_xyxy"),
                "registration": registration, "resource": "health", "pixel_evidence": evidence}
    if case.get("source_kind") == "local_intent":
        from .intent import parse_bar_intent, resolve_target, verify_case

        plan = case.get("intent_plan", {})
        focus = {"kind": "native_bar", "target_id": plan.get("target_id"),
                 "resource": plan.get("resource"), "mask_sha256": case.get("mask_sha256")}
        if case.get("label_revision"):
            focus["label_revision"] = case["label_revision"]
        try:
            request = parse_bar_intent(case["instruction"])
            if (plan["operation"] != "set_bar_percent" or request.kind != plan["resource"]
                    or request.requested != plan["requested_percent"]
                    or request.previous != plan.get("asserted_previous_percent")):
                raise ValueError("执行计划与用户指令不一致。")
            target, _ = resolve_target(request, case["objects"], plan["target_id"])
            if target["id"] != plan["target_id"] or target.get("owner_id") != plan.get("owner_id"):
                raise ValueError("请求与被核验的目标或归属不一致。")
            box = target["bbox_xyxy"]
            if (box != case["verification"]["bbox_xyxy"] or len(box) != 4 or any(type(x) is not int for x in box)
                    or not (0 <= box[0] < box[2] <= case["width"] and 0 <= box[1] < box[3] <= case["height"])):
                raise ValueError("请求与选区边界不一致。")
            focus["bbox_xyxy"] = box
            checked = verify_case(catalog, case["id"])
            if (checked["before_sha256"] != case["before_sha256"]
                    or checked["after_sha256"] != case["after_sha256"]
                    or checked["before_sha256"] != case["verification"]["before_sha256"]):
                raise ValueError("像素证据与当前图片摘要不一致。")
            delta = checked["filled_pixels"] - checked["previous_filled_pixels"]
            previous = request.previous
            if ((previous is not None and checked["previous_filled_pixels"] != round(checked["capacity_pixels"] * previous / 100))
                    or (request.direction == "increase" and delta < 0)
                    or (request.direction == "decrease" and delta > 0)):
                raise ValueError("原数值或升降方向与用户指令不一致。")
            focus["pixel_evidence"] = checked
        except (ValueError, KeyError, TypeError, FileNotFoundError) as exc:
            focus["pixel_evidence"] = {"status": "unverified", "reason": str(exc)}
        return focus
    if case.get("operation") == "remove" and case.get("removal"):
        mask = pair.asset("mask").read_bytes()
        box = case["removal"]["geometry"]["allowed_bbox_xyxy"]
        with Image.open(BytesIO(mask)) as allowed:
            if (digest(mask) != case.get("mask_sha256") or allowed.getbbox() != tuple(box)
                    or allowed.size != (case["width"], case["height"])):
                raise RevisionConflict("移除选区与保存的掩膜或图像尺寸不一致。")
        return {"kind": "removal", "bbox_xyxy": box, "mask_sha256": digest(mask)}
    return None


def _archive(path):
    previous = path.read_bytes()
    # The case ID and image digest already consume most of a Windows path.
    # A content-derived basename also lets identical receipts share an archive.
    archive = path.with_name(digest(previous)[:20] + ".json")
    if archive.is_file():
        if archive.read_bytes() != previous:
            raise RevisionConflict("已有审查归档与原记录不一致。")
    else:
        publish_bytes(previous, archive)
    return archive.name


def _check_local_annotations(record, focus):
    """Keep a model's independent spatial guesses distinct from the registered edit geometry."""
    views = record.get("registered_views")
    if not views:
        return
    region = focus["bbox_xyxy"] if focus["kind"] in ("native_bar", "registered_bar") else views[-1]["bbox_xyxy"]
    record["annotation_scope_xyxy"] = region
    for item in record.get("annotations", []):
        left, top, right, bottom = item["bbox_xyxy"]
        if max(left, region[0]) >= min(right, region[2]) or max(top, region[1]) >= min(bottom, region[3]):
            # Publish the whole related-object set together to avoid dangling owner IDs.
            record["model_annotations"] = record["annotations"]
            record["annotations"] = []
            record["annotation_issue"] = "模型给出的对象框与被审查的原图选区不重合，未采用该组局部标注。"
            break


def _check_hud(record, evidence):
    """Replace only an explicitly isolated fill judgment; retain the raw model report."""
    record["decision_basis"] = "conservative_visual_review"
    hud = record.get("hud_checks")
    def worst(values):
        return next(v for v in ("fail", "needs_review", "pass") if v in values)
    if hud:
        record["status"] = worst((record["status"], *hud.values()))
    edge = evidence.get("vertical_registration")
    if edge and edge["status"] != "pass":
        floor = "fail" if edge["status"] == "fail" or evidence["status"] == "fail" else "needs_review"
        record["status"] = worst((record["status"], floor))
        record.update(reasons=[*record["reasons"], evidence["reason"], edge["reason"]],
                      decision_basis="registered_pixels_and_visual_checks")
        return
    if evidence["status"] == "unverified":
        if record["status"] == "pass":
            record["status"] = "needs_review"
        record["reasons"] = [*record["reasons"], "局部像素验收未通过：" + evidence["reason"]]
        return
    if evidence["status"] == "fail":
        record.update(status="fail", reasons=[*record["reasons"], evidence["reason"]],
                      decision_basis="registered_pixels_and_visual_checks")
        return
    if not hud:
        return
    checks = record["checks"]
    visual = worst((hud["hud_integrity"], checks["scene_preserved"]))
    # A broad intent concern unaccounted for by the factorized findings is
    # still a concern. Likewise, contradictory visual fields never earn a pass.
    if checks["intent_match"] != worst(hud.values()):
        record["status"] = worst((visual, record["status"], "needs_review"))
        record["reasons"] = [*record["reasons"], "视觉总判与比例、界面分项不一致，需复核。"]
        return
    record["decision_basis"] = "registered_pixels_and_visual_checks"
    record["status"] = visual
    measured = f"实测填充 {evidence['filled_pixels']}/{evidence['capacity_pixels']} 列（{evidence['observed_percent']:.2f}%）。"
    record["reasons"] = [measured, *record["reasons"]]
    if hud["fill_value"] != "pass":
        record["reasons"][0] += " 比例项采用实测值，以下为模型原始观察。"


def _check_geometry(catalog, case, result):
    if case.get("source_kind") == "layout_edit":
        from .object_workbench import run_diagnostics
        checks = {}
        for item in case["layout_verification"]["objects"]:
            try:
                diagnostic = run_diagnostics(catalog, {
                    "case_id": case["id"], "object_id": item["id"], "policy": "exact",
                    "after_sha256": case["after_sha256"], "label_revision": case.get("label_revision"),
                })["diagnostic"]
            except (RevisionConflict, ValueError, FileNotFoundError, KeyError) as error:
                diagnostic = {"classification": "needs_review", "evidence_issues": [str(error)]}
            checks[item["id"]] = diagnostic
    elif case.get("object_repair"):
        oid = case["target_ids"][0]
        check = case["object_repair"]["after"]
        if case.get("label_revision"):
            evidence = check.get("evidence", {})
            labels = [o for o in case.get("objects", []) if o["id"] == oid]
            if evidence.get("image_sha256") != case["after_sha256"] or not evidence.get("visible_bbox_xyxy"):
                check = {"classification": "needs_review", "evidence_issues": ["image_binding_mismatch"]}
            elif len(labels) != 1 or labels[0]["category"] != "people" or labels[0]["bbox_xyxy"] != evidence["visible_bbox_xyxy"]:
                check = {**check, "classification": "mixed_error" if check.get("visual_errors") else "annotation_error",
                         "annotation_errors": ["missing_label" if not labels else
                                               "category_mismatch" if labels[0]["category"] != "people" else "visible_bbox_mismatch"]}
        checks = {oid: check}
    else:
        return result
    result["object_checks"] = checks
    result["checked_label_revision"] = case.get("label_revision")
    result["status"] = result["model_status"]
    result["reasons"] = [v for v in result["reasons"] if v != "对象级验收仍有未通过项。"]
    if any(d["classification"] != "pass" for d in checks.values()) and result["status"] == "pass":
        result.update(status="needs_review", reasons=[*result["reasons"], "对象级验收仍有未通过项。"])
    return result


def check_case(catalog, case, role, *, retry=False):
    """Automatic stages reuse existing receipts. An explicit recheck can retry an upstream failure."""
    if role not in {"review", "recheck"}:
        raise ValueError("未知的审查阶段。")
    pair = catalog.get(case["id"])
    if (case.get("after_sha256") != pair.data.get("after_sha256")
            or case.get("before_sha256") != pair.data.get("before_sha256")):
        raise RevisionConflict("成图已更新，请刷新并重新核验。")
    case = pair.public()
    before, mime = read_source(pair.asset("before"))
    after = pair.asset("after").read_bytes()
    if digest(after) != case["after_sha256"] or digest(before) != case["before_sha256"]:
        raise RevisionConflict("图片内容与保存的版本不一致。")
    standalone = case.get("source_kind") == "generated_scene"
    reference = None
    if standalone and case.get("generation", {}).get("reference"):
        from .scene_generation import saved_reference
        reference = saved_reference(pair)
    style_only = reference is not None and bool(
        (case["generation"].get("reference_selection") or {}).get("style_only"))
    folder = _folder(catalog, case)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (role + ".json")
    model = vision_model(role)
    with _render_lock(folder / (role + ".lock")):
        focus = _local_evidence(catalog, pair, before, after)
        intent = _intent(case)
        scene_profile = scene_quality.profile_for(intent) if standalone else None
        request_hash = None
        if scene_profile:
            binding = [scene_quality.VERSION, scene_profile, model, role, case["id"], case["after_sha256"],
                       case.get("reference_sha256"), intent]
            request_hash = digest(json.dumps(binding, ensure_ascii=False).encode())
        elif reference is not None:
            binding = ["reference-scene-v1", model, role, case["id"], case["after_sha256"], case["reference_sha256"], intent]
            request_hash = digest(json.dumps(binding, ensure_ascii=False).encode())
        elif focus:
            version = HUD_REVIEW_VERSION if focus["kind"] in ("native_bar", "registered_bar") else ROI_REVIEW_VERSION
            if focus["kind"] == "registered_bar":
                version = HUD_EDGE_REVIEW_VERSION
            binding = [version, model, role, case["id"], case["before_sha256"], case["after_sha256"], intent, focus]
            request_hash = digest(json.dumps(binding, ensure_ascii=False, sort_keys=True).encode())
        if style_only:
            request_hash = digest(("style-only-v1/" + request_hash).encode())
        archived = None
        if path.is_file():
            existing = json.loads(path.read_bytes())
            if (existing["model"] == model and existing["before_sha256"] == digest(before) and
                    existing.get("after_sha256") == digest(after) and
                    existing.get("review_request_sha256") == request_hash and
                    (existing["status"] != "error" or not retry)):
                if focus and existing.get("registered_views") and "annotation_scope_xyxy" not in existing:
                    existing["unfiltered_receipt"] = _archive(path)
                    _check_local_annotations(existing, focus)
                    write_json(path, existing)
                revision_changed = existing.get("checked_label_revision") != case.get("label_revision")
                if ((case.get("source_kind") == "layout_edit" or case.get("object_repair")) and existing["status"] != "error"
                        and ("object_checks" not in existing or (retry and revision_changed))):
                    if revision_changed and "object_checks" in existing:
                        _archive(path)
                    write_json(path, _check_geometry(catalog, case, existing))
                return public_reviews(catalog, case)
            archived = _archive(path)
            # V4 adds a local edge measurement. The V3 visual prompt and crops
            # were already independent of instrument values. Reuse ONLY that
            # precise visual observation, with its old full binding verified.
            if (focus and focus["kind"] == "registered_bar"
                    and existing.get("review_strategy") == HUD_REVIEW_VERSION
                    and existing.get("model_status") in ("pass", "fail", "needs_review")):
                prior_focus = {**focus, "pixel_evidence": {
                    k: v for k, v in focus["pixel_evidence"].items() if k != "vertical_registration"}}
                prior_binding = [HUD_REVIEW_VERSION, *binding[1:-1], prior_focus]
                prior_hash = digest(json.dumps(prior_binding, ensure_ascii=False, sort_keys=True).encode())
                if (existing.get("review_request_sha256") == prior_hash and existing.get("focus") == prior_focus
                        and existing.get("model") == model and existing.get("role") == role
                        and existing.get("before_sha256") == case["before_sha256"]
                        and existing.get("after_sha256") == case["after_sha256"]
                        and existing.get("instruction") == case["instruction"]):
                    existing.update(review_strategy=version, review_request_sha256=request_hash, focus=focus,
                                    previous_receipt=archived, reused_visual_receipt=archived,
                                    decision_recomputed_at=datetime.now(UTC).isoformat(),
                                    status=existing["model_status"], reasons=list(existing["model_reasons"]))
                    _check_hud(existing, focus["pixel_evidence"])
                    write_json(path, existing)
                    return public_reviews(catalog, case)
        record = {"provider": provider_for(model), "model": model, "role": role, "before_sha256": digest(before),
                  "after_sha256": digest(after), "reference": "prompt" if standalone else "before_and_after",
                  "created_at": datetime.now(UTC).isoformat()}
        if reference is not None:
            record.update(reference="style_only" if style_only else "reference_image_and_prompt",
                          reference_sha256=case["reference_sha256"],
                          review_request_sha256=request_hash)
        if scene_profile:
            record.update(quality_profile=scene_profile, review_strategy=scene_quality.VERSION,
                          review_request_sha256=request_hash)
        if archived:
            record["previous_receipt"] = archived
        if focus:
            record.update(review_strategy=version, review_request_sha256=request_hash,
                          focus=focus, instruction=case["instruction"])
        try:
            result = review_edit(reference if standalone else before, "image/png" if standalone else mime,
                                 as_png(after), intent, api_key=gemini_key(), model=model, focus=focus,
                                 **({"scene_profile": scene_profile} if scene_profile else {}),
                                 **({"scene_reference": True} if reference is not None else {}),
                                 **({"style_only": True} if style_only else {}))
        except GeminiError as exc:
            record.update(status="error", reasons=[str(exc)])
        else:
            record.update(result, model_status=result["status"], model_reasons=list(result["reasons"]))
            if focus:
                _check_local_annotations(record, focus)
            if focus and focus["kind"] in ("native_bar", "registered_bar"):
                _check_hud(record, focus["pixel_evidence"])
            _check_geometry(catalog, case, record)
        write_json(path, record)
        return public_reviews(catalog, case)
