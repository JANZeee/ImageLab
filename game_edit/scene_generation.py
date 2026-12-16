"""Generate a complete gameplay frame and keep HUD expectations separate from observed labels."""

import base64
import json
import re
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image

from . import (
    acceptance,
    gemini,
    harness_policy,
    hud_plan,
    page_plan,
    people_plan,
    scene_quality,
)
from .catalog import (
    MAX_PIXELS,
    Catalog,
    RevisionConflict,
    clean_text,
    digest,
    optional_title,
    upload_png,
)
from .images import as_png, publish_bytes
from .job_progress import Cancelled, MissingModel, render_journal
from .model_policy import gemini_key, image_key, image_model, provider_for, vision_model
from .workflow import write_json

PRESETS = Path(__file__).with_name("static") / "scene-presets.json"


def config() -> dict:
    return {
        "providers": {"gemini": {"available": bool(image_key("generation", gemini_key)),
                                  "model": image_model("generation")}},
        "reference_policies": ["auto", "none", "random"],
        "hud_planning": True,
        "native_hud": True,
        "page_plan_version": page_plan.VERSION,
        "plan_preview": True,
        "enhanced_harness": harness_policy.enabled(),
        "people_planning": True,
        "presets": json.loads(PRESETS.read_bytes()),
    }


def reference_options(payload):
    """Resolve effective options before both task and provider idempotency checks."""
    effective = dict(payload)
    if "page_plan_override" in effective:
        effective["page_plan_override"] = page_plan.validate_override(effective["page_plan_override"])
    if "reference" in effective:
        effective.pop("reference_policy", None)
        effective.pop("reference_seed", None)
        return effective
    if "reference_policy" in effective and effective["reference_policy"] not in ("auto", "none", "random"):
        raise ValueError("参考图策略须为 auto、none 或 random。")
    if "reference_seed" in effective:
        seed = effective["reference_seed"]
        if effective.get("reference_policy") != "random" or not isinstance(seed, str) or not 1 <= len(seed) <= 128:
            raise ValueError("随机选图种子仅适用于 random 策略，且须为 1–128 个字符。")
        clean_text(seed, "随机选图种子", 128)
    return effective


def plan_preview(catalog, data):
    from .reference_library import intent_plan

    if "prompt" not in data or data.keys() - {"prompt", "page_plan_override", "aspect_ratio"}:
        raise ValueError("请提供场景描述以预览生成计划。")
    override = page_plan.validate_override(data["page_plan_override"]) if "page_plan_override" in data else None
    clean_text(data["prompt"], "场景提示词", 8000)
    page = intent_plan(catalog.dataset, data["prompt"], override=override)
    result = {"page_plan": page, "people_plan": people_plan.prepare(data["prompt"], page, data.get("aspect_ratio", "3:2"))}
    if checklist := acceptance.plan(data["prompt"], mode="generate"):
        result["acceptance_plan"] = checklist
    return result


def reference_preview(catalog, data):
    from . import auto_reference
    from .reference_library import select_reference

    data = dict(data)
    memory = data.pop("use_game_memory", True)
    if type(memory) is not bool:
        raise ValueError("请选择是否使用游戏记忆。")
    policy = data.pop("reference_policy", "auto")
    if policy not in ("auto", "none"):
        raise ValueError("参考预览支持自动选图或纯文本。")
    result = plan_preview(catalog, data)
    correction = {"plan": result["page_plan"]} if "page_plan_override" in data else {}
    selected = select_reference(catalog.dataset, data["prompt"], policy, **correction)
    png, result["selection"] = auto_reference.extend(
        catalog, selected, result["page_plan"], data["prompt"], data.get("aspect_ratio", "3:2"), memory)
    if png:
        with Image.open(BytesIO(png)) as image:
            image.thumbnail((480, 270))
            buffer = BytesIO()
            image.convert("RGB").save(buffer, format="JPEG", quality=82)
        result["preview_url"] = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
    return result


def _reference_input(catalog, spec):
    if not isinstance(spec, dict) or spec.get("frame") not in ("before", "after", "upload"):
        raise ValueError("请选择参考案例帧或上传参考图。")
    frame = spec["frame"]
    required = {"frame", "source_image"} if frame == "upload" else {"frame", "case_id"}
    optional = set() if frame == "upload" else {"source_sha256"}
    if not required <= spec.keys() or spec.keys() - required - optional:
        raise ValueError("参考图的来源参数不完整或互相冲突。")
    if frame != "upload" and not isinstance(spec["case_id"], str):
        raise ValueError("请指定有效的参考案例 ID。")
    if "source_sha256" in spec and (not isinstance(spec["source_sha256"], str)
                                    or not re.fullmatch(r"[a-f0-9]{64}", spec["source_sha256"])):
        raise ValueError("参考帧的 SHA-256 无效。")
    info, origin = {"frame": frame}, {}
    if frame == "upload":
        png = upload_png(spec["source_image"])
    else:
        source = catalog.edit_source(spec)
        original_sha = digest(source.pixels)
        recorded = source.parent.get(frame + "_sha256")
        if (recorded and recorded != original_sha) or spec.get("source_sha256", original_sha) != original_sha:
            raise RevisionConflict("参考帧内容已改变，请刷新案例再生成。")
        with Image.open(BytesIO(source.pixels)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValueError("参考图最多 1600 万像素。")
        # Case-file digests can differ from the oriented PNG supplied to Gemini.
        png = as_png(source.pixels)
        info.update(case_id=spec["case_id"], source_sha256=original_sha)
        origin = {k: source.origin[k] for k in ("group", "split", "scene_group", "attribution", "license", "source_url")
                  if k in source.origin}
    with Image.open(BytesIO(png)) as image:
        width, height = image.size
    info.update(width=width, height=height, sha256=digest(png))
    return png, info, origin


def saved_reference(pair):
    """Read the immutable model input for a generated case, verifying both records."""
    generation = pair.data.get("generation", {})
    if guide := generation.get("people_guide"):
        try:
            actual = digest(pair.asset("people-guide").read_bytes())
        except (KeyError, ValueError, OSError):
            raise RevisionConflict("找不到该次生成的人物轮廓图。") from None
        if actual != guide.get("sha256") or actual != pair.data.get("people-guide_sha256"):
            raise RevisionConflict("人物轮廓图与生成记录不一致。")
    reference = generation.get("reference")
    selection = generation.get("reference_selection", {})
    if selection.get("status") == "selected" and (
        reference is None or selection.get("sha256") != reference.get("sha256")
    ):
        raise RevisionConflict("参考图选取记录与生成输入不一致。")
    if reference is None:
        return None
    try:
        raw = pair.asset("reference").read_bytes()
    except (KeyError, ValueError, OSError):
        raise RevisionConflict("找不到该次生成绑定的参考图。") from None
    sha = digest(raw)
    if sha != reference.get("sha256") or sha != pair.data.get("reference_sha256"):
        raise RevisionConflict("已保存的参考图与生成记录不一致。")
    return raw


def _replay(catalog, receipt_path, fingerprint, provider, legacy_fingerprint=None):
    receipt = json.loads(receipt_path.read_bytes())
    if receipt["fingerprint"] != fingerprint and (receipt.get("title_policy") or receipt["fingerprint"] != legacy_fingerprint):
        raise RevisionConflict("同一请求 ID 已用于不同的场景生成参数。")
    if "error" in receipt:
        if provider in ("gemini", "openai", "compatible"):
            raise gemini.GeminiError(receipt["error"])
        raise ValueError(receipt["error"])
    case_id = receipt["case_id"]
    if not (catalog.imports / case_id / "case.json").is_file():
        raise RevisionConflict("本次生成正在进行或上次生成被中断。请刷新案例库查看结果。")
    pair = catalog.get(case_id)
    if digest(pair.asset("before").read_bytes()) != pair.data["before_sha256"]:
        raise RevisionConflict("已保存的场景图片与生成记录不一致。")
    saved_reference(pair)
    return pair.public()


def generate(catalog: Catalog, payload: dict, *, case_id=None, task_input_sha256=None, verbatim_prompt=False,
             paired_text_case=None, annotation_request=None) -> dict:
    if annotation_request is not None:
        from .annotation_policy import validate_annotation_request
        annotation_request = validate_annotation_request(annotation_request)
    payload = reference_options(payload)
    if payload.keys() - {"prompt", "provider", "title", "preset_id", "request_id", "seed", "aspect_ratio", "reference",
                         "reference_policy", "reference_seed", "use_game_memory", "plan_hud", "page_plan_override",
                         "people_layout", "people_guide"}:
        raise ValueError("场景生成请求包含未知参数。")
    guide_enabled = payload.get("people_guide", False)
    if type(guide_enabled) is not bool or (guide_enabled and (verbatim_prompt or paired_text_case is not None)):
        raise ValueError("当前生成模式不支持人物轮廓引导。")
    if "people_layout" in payload and (not isinstance(payload["people_layout"], list)
                                      or verbatim_prompt or paired_text_case is not None):
        raise ValueError("请检查人物布局参数或生成模式。")
    use_memory = payload.get("use_game_memory", True)
    override = payload.get("page_plan_override")
    if override and verbatim_prompt:
        raise ValueError("原始提示词对照模式不支持手动生成计划。")
    plan_hud = payload.get("plan_hud", False)
    if type(plan_hud) is not bool or (verbatim_prompt and plan_hud):
        raise ValueError("HUD 规划选项与生成模式不兼容。")
    if type(use_memory) is not bool:
        raise ValueError("游戏记忆开关需要布尔值。")
    prompt = payload.get("prompt")
    clean_text(prompt, "场景提示词", 8000)
    # Preserve the original brief separately from the fully assembled model prompt.
    title = optional_title(payload.get("title"))
    for value in (title or "", prompt):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("标题和提示词需要有效的 Unicode 文本。") from None
    provider = payload.get("provider", "gemini")
    active_provider = provider_for(image_model("generation"))
    if provider == "gemini":
        provider = active_provider
    seed = payload.get("seed")
    ratio = payload.get("aspect_ratio", "3:2")
    if ratio not in ("3:2", "16:9"):
        raise ValueError("支持的场景比例为 3:2 或 16:9。")
    preset_id = payload.get("preset_id")
    if preset_id is not None and not isinstance(preset_id, str):
        raise ValueError("场景预设不存在。")

    reference_png, reference, selection, origin = None, None, None, {}
    policy = payload.get("reference_policy")
    if "reference" in payload:
        reference_png, reference, origin = _reference_input(catalog, payload["reference"])
    paired_generation = None
    if paired_text_case is not None:
        # Research runs replay the actual text sent in an earlier text-only task.
        # The normal workbench request cannot set this internal argument.
        paired_generation = catalog.get(paired_text_case).data["generation"]
        if (not reference or use_memory or plan_hud or override or verbatim_prompt
                or paired_generation["mode"] != "text" or paired_generation["prompt"] != prompt
                or paired_generation["aspect_ratio"] != ratio or paired_generation["provider"] != provider
                or paired_generation["model"] != image_model("generation")
                or paired_generation.get("game_memory") or paired_generation.get("hud_expectations")):
            raise ValueError("The reference experiment must use the same brief, model and settings as its text control.")
    case_id = case_id or "local-" + uuid4().hex
    if not re.fullmatch(r"local-[0-9a-f]{32}", case_id):
        raise ValueError("无效的本地案例 ID。")
    request_id = payload.get("request_id")
    receipt_path = None
    if request_id is not None:
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id):
            raise ValueError("请求 ID 须为 1–64 位字母、数字、下划线或连字符。")
        fields = [provider, prompt, title, preset_id, seed]
        if annotation_request and annotation_request["mode"] != "preset":
            fields.append({"annotation_request": annotation_request})
        if paired_generation:
            fields.append({"paired_text_case": paired_text_case,
                           "model_prompt_sha256": digest(paired_generation["model_prompt"].encode())})
        if override:
            fields.append({"page_plan_override": override})
        if guide_enabled:
            fields.append("people_guide_v1")
        if "people_layout" in payload:
            fields.append({"people_layout":payload["people_layout"]})
        if plan_hud:
            fields.append("planned_hud_v1")
        if not use_memory:
            fields.append("game_memory_disabled_v1")
        if verbatim_prompt:
            fields.append("verbatim_prompt_v1")
        if ratio != "3:2":
            fields.append(ratio)
        if reference:
            fields.append(reference)
        if policy:
            fields.append({k: payload[k] for k in ("reference_policy", "reference_seed") if k in payload})
        fingerprint = digest(json.dumps(fields).encode())
        legacy_fingerprint = None
        if title is None:
            fields[2] = prompt.strip()[:80].strip()
            legacy_fingerprint = digest(json.dumps(fields).encode())
        receipt_path = catalog.runs / "generations" / (digest(request_id.encode()) + ".json")
        if receipt_path.is_file():
            return _replay(catalog, receipt_path, fingerprint, provider, legacy_fingerprint)
    if provider != active_provider:
        raise ValueError("请选择已配置的图像生成服务（Gemini、OpenAI 或兼容服务）。")
    if "seed" in payload:
        raise ValueError("Gemini 场景生成不接受随机种子。")
    if preset_id is not None and preset_id not in [p["id"] for p in json.loads(PRESETS.read_bytes())]:
        raise ValueError("场景预设不存在。")
    if reference and reference["frame"] == "upload":
        origin = {"attribution": "用户提供", "license": "用户管理",
                  **catalog.known_origin((reference_png,), allow_unassigned=True)}
        if known_cases := origin.pop("source_case_ids", None):
            reference["source_case_ids"] = known_cases
    from .reference_library import intent_plan
    plan = None if verbatim_prompt else intent_plan(catalog.dataset, prompt, override=override)
    placement = (paired_generation.get("people_plan") if paired_generation else
                 people_plan.prepare(prompt, plan, ratio, payload.get("people_layout")))
    if guide_enabled and not placement:
        raise ValueError("请先设置人物框再启用轮廓引导。")
    if plan and plan["game"] == "cs2" and not reference and policy is None:
        policy = "none"
    lookup_policy = policy or ("auto" if plan and not reference else None)
    if lookup_policy in ("auto", "random"):
        from .reference_library import select_reference

        selection_seed = payload.get("reference_seed", request_id or case_id) if policy == "random" else ""
        reference_png, selection = select_reference(catalog.dataset, prompt, lookup_policy, selection_seed,
                                                    **({"plan": plan} if override else {}))
        if policy == "auto" and plan:
            from . import auto_reference
            reference_png, selection = auto_reference.extend(
                catalog, (reference_png, selection), plan, prompt, ratio, use_memory)
        if policy == "random":
            selection = {**selection, "selection_seed": selection_seed}
        if (selection["status"] == "selected") != (reference_png is not None):
            raise ValueError("知识库参考图与选图记录不一致。")
        if reference_png is not None:
            if digest(reference_png) != selection["sha256"]:
                raise ValueError("知识库参考图与选图记录不一致。")
            with Image.open(BytesIO(reference_png)) as image:
                if image.format != "PNG" or image.width * image.height > MAX_PIXELS:
                    raise ValueError("知识库参考图格式或尺寸无效。")
                reference = {"frame": "library", "selected_id": selection["selected_id"], "sha256": selection["sha256"],
                             "width": image.width, "height": image.height}
            origin = {k: selection[k] for k in ("attribution", "license", "source_url") if selection.get(k)}
            reference.update(origin)
    elif policy == "none":
        selection = {"policy": "none", "status": "disabled", "selected_id": None, "sha256": None,
                     "reason": "已选择仅使用文字描述。", "reason_en": "Text-only generation was selected."}
    elif reference:
        selection = {"policy": "manual", "status": "selected", "sha256": reference["sha256"],
                     "selected_id": reference.get("case_id"), "reason": "使用手动指定的参考图。",
                     "reason_en": "The manually supplied reference was used."}
    from . import game_memory
    memory = None
    if use_memory and plan and plan["page_type"] in ("gameplay", "unknown"):
        rw, rh = map(int, ratio.split(":"))
        memory = game_memory.recall(catalog, prompt, rw / rh,
                                    **({"game": plan["game"]} if override and "game" in override else {}))
    key = image_key("generation", gemini_key)
    if not key:
        raise MissingModel("请在工作台左下角的 API 设置中配置图像生成服务。")
    model = image_model("generation")
    if receipt_path is not None:
        # Claim before the model call. A disconnected/restarted client can recover a
        # published case, even when it never received the original HTTP response.
        receipt = {"case_id": case_id, "fingerprint": fingerprint, "title_policy": "explicit_or_timestamp"}
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            publish_bytes(json.dumps(receipt).encode(), receipt_path)
        except FileExistsError:
            return _replay(catalog, receipt_path, fingerprint, provider, legacy_fingerprint)

    effective_brief = prompt
    if override:
        corrected = {k: plan[k] for k in override}
        if "game" in override:
            corrected["game"] = {"fh5":"Forza Horizon 5", "lol":"League of Legends"}.get(plan["game"], override["game"])
        effective_brief += ("\nApply the following user correction to the scene description: "
                            + json.dumps(corrected, ensure_ascii=False))
    model_prompt = effective_brief
    profile = None
    if not verbatim_prompt:
        guidance = (
            "Generate one frame from a running game. Follow the brief's camera, composition, art style "
            "and HUD choices. Where unspecified, use the camera and zoom of ordinary play: show enough "
            "of the playable area for the next action to be readable, and keep objects at their usual "
            "on-screen size. Anchor screen-space HUD elements to the viewport and world-space labels "
            "to their owners when those elements are visible. Draw the complete gameplay screenshot, "
            "including requested native HUD widgets once, with the game's own typography, silhouettes and scale."
        )
        page_guidance = page_plan.draw_guidance(plan)
        if page_guidance:
            guidance = page_guidance
        elif selection and selection.get("style_only"):
            from .auto_reference import STYLE
            guidance += "\n" + STYLE
        elif policy:
            guidance += (
                " If a reference image is supplied, use its gameplay camera, screen-space scale, rendering "
                "and HUD placement where consistent with the brief. Create an original scene with the "
                "HUD visibility and values requested in the brief."
            )
        elif reference:
            guidance += (
                " For details left open, use the supplied frame's player view, screen-space scale, "
                "lighting and in-game rendering. Apply the scene and viewpoint changes in the brief."
            )
        profile = scene_quality.profile_for(prompt) if not page_guidance and not (override and "game" in override) else None
        if profile:
            guidance += "\n" + scene_quality.GUIDANCE[profile]
        if memory:
            guidance += "\n" + game_memory.guidance(memory)
        model_prompt = guidance + "\n\nScene brief:\n" + effective_brief

    if paired_generation:
        model_prompt = paired_generation["model_prompt"]
    generation = {"provider": provider, "model": model, "prompt": prompt, "model_prompt": model_prompt,
                  "mode": "reference" if reference else "text", "preset_id": preset_id, "aspect_ratio": ratio}
    if not verbatim_prompt and (checklist := acceptance.plan(effective_brief, mode="generate")):
        generation["acceptance_plan"] = checklist
    if placement:
        generation["people_plan"] = placement
    if paired_generation:
        generation["paired_text_case"] = paired_text_case
    if plan:
        generation["page_plan"] = plan
    if override:
        generation.update(page_plan_override=override, effective_brief=effective_brief)
    if selection:
        generation["reference_selection"] = selection
    if memory:
        generation["game_memory"] = memory
    if profile:
        generation.update(quality_profile=profile, quality_version=scene_quality.VERSION)
    attachments = {"reference.png": reference_png} if reference else {}
    journal = render_journal.get()
    try:
        if plan_hud:
            if journal:
                journal.progress("preparing")
            hud_reference = None if selection and selection.get("style_only") else reference_png
            def prepare():
                return hud_plan.prepare(effective_brief, key, reference=hud_reference, memory=memory, ratio=ratio, page=plan)

            if journal:
                requested = journal.plan_hud(prepare, [effective_brief, digest(hud_reference or b""), memory,
                                                       ratio, plan, vision_model("planner")])
            else:
                requested = prepare()
            expectations = {"mode": requested["mode"], "model": requested["model"], "fields": [
                {k: f[k] for k in ("key", "text", "region")} for f in requested["fields"]]}
            if expectations["fields"]:
                model_prompt += ("\nNative readouts for this page. "
                                 "Use each value in its original widget, row or option.\n"
                                 + json.dumps(expectations["fields"], ensure_ascii=False))
            elif expectations["mode"] == "hidden":
                model_prompt += "\nShow the requested HUD-free gameplay view."
            generation.update(hud_expectations=expectations, model_prompt=model_prompt)
        if placement and not paired_generation:
            model_prompt += people_plan.guidance(placement)
            generation["model_prompt"] = model_prompt
        if journal:
            journal.progress("drawing")
        if guide_enabled:
            guide = people_plan.silhouette_guide(placement, ratio)
            attachments["people-guide.png"] = guide
            model_prompt += ("\nThe last input is a spatial control mask in exact image coordinates. "
                "Fill the entire canvas with the original game scene. Replace each white silhouette "
                "with a realistic in-world character at EXACTLY the same position and scale. Lock "
                "the crown of the head and contact points of the feet. Preserve the gaps between "
                "bodies. Do not zoom, crop or shift the mask. Render the full scene in color, "
                "without any traces of the mask, outlines or extra human figures anywhere."
                + (" Use the first input only for visual style, not character locations." if reference else ""))
            raw, details = gemini.generate_with_people_guide(guide, model_prompt, reference=reference_png,
                                                           api_key=key, model=model, aspect_ratio=ratio)
            image = as_png(raw, preserve_png=True)
            generation.update(people_guide={"sha256":digest(guide),"version":1}, model_prompt=model_prompt,
                              mode="reference" if reference else "layout", native_output_sha256=digest(raw),
                              provider_receipt=details)
            if reference:
                generation["reference"] = reference
        elif reference:
            raw, details = gemini.generate_from_reference_with_details(
                reference_png, "image/png", model_prompt, api_key=key, model=model, aspect_ratio=ratio)
            image = as_png(raw, preserve_png=True)
            generation.update(reference=reference, native_output_sha256=digest(raw), provider_receipt=details)
        elif verbatim_prompt or policy:
            raw, details = gemini.generate_image_with_details(model_prompt, api_key=key, model=model, aspect_ratio=ratio)
            image = as_png(raw, preserve_png=True)
            generation.update(native_output_sha256=digest(raw), provider_receipt=details)
        elif ratio == "3:2":
            image = gemini.generate_image(model_prompt, api_key=key, model=model)
        else:
            image = gemini.generate_image(model_prompt, api_key=key, model=model, aspect_ratio=ratio)
    except Cancelled:
        # Both cancellation points precede the paid image call. Release only
        # our own unconsumed receipt, so a later explicit resume can draw once.
        if receipt_path is not None and journal:
            receipt_path.unlink(missing_ok=True)
            journal.start_file.unlink(missing_ok=True)
        raise
    except (gemini.GeminiError, ValueError, OSError) as exc:
        if receipt_path is not None:
            write_json(receipt_path, {**receipt, "error": str(exc)})
        raise
    generation["created_at"] = datetime.now(UTC).isoformat()
    generation.update(hud_output="native_read_only", generated_rgb_sha256=digest(image))
    return catalog.save(image, image, {
        **({"task_input_sha256": task_input_sha256} if task_input_sha256 else {}),
        "title": title, "title_source": "user" if title else "timestamp",
        "instruction": "", "source": model, "source_kind": "generated_scene",
        "generation": generation, "group": "game", "split": "dev", **origin,
        "has_object_reference": False, "objects": [], "target_ids": [],
    }, case_id=case_id, attachments=attachments, annotation_request=annotation_request)
