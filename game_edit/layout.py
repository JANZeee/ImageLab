"""Freeze instance labels on a source scene before any appearance is synthesized."""

import json
import math
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from .model_policy import provider_for
from PIL import Image, ImageDraw

from .catalog import (
    MAX_PIXELS,
    Catalog,
    EditSource,
    RevisionConflict,
    clean_text,
    digest,
    upload_png,
)
from .images import as_png, publish_bytes
from .gemini import GeminiError
from .gemini_plan import planner_model, plan_from_image
from .layout_guard import actor_contract


@contextmanager
def _render_lock(path, busy_message="此布局正在生成，请稍后查看。"):
    """Separate service processes share the lock, which the OS releases on exit."""
    path.parent.mkdir(exist_ok=True)
    with path.open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError) as exc:
            raise RevisionConflict(busy_message) from exc
        yield


def _hash(data: dict) -> str:
    return digest(
        json.dumps(
            data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    )


def _source(catalog, payload):
    frame = payload.get("frame", "before")
    if "source_plan_id" in payload:
        folder, saved = read_plan(catalog, payload["source_plan_id"])
        if frame != "upload" or payload.get("source_image") is not None:
            raise ValueError("复用上传底图时只需提供对应的布局和摘要。")
        png = (folder / "source.png").read_bytes()
        if (
            payload.get("source_sha256") != saved["source_sha256"]
            or digest(png) != saved["source_sha256"]
        ):
            raise RevisionConflict("保存的上传底图与布局不一致。")
        frame = saved["source_frame"]
        context = saved.get("context_objects", [])
        source = EditSource(
            png,
            "image/png",
            saved["source_origin"],
            {"has_object_reference": bool(context), "objects": context},
        )
    else:
        source = catalog.edit_source(payload)
        png = as_png(source.pixels)
    sha = digest(png)
    if payload.get("source_sha256", sha) != sha:
        raise RevisionConflict("底图已变化，请重新核对布局。")
    with Image.open(BytesIO(png)) as im:
        w, h = im.size
    if w * h > MAX_PIXELS:
        raise ValueError("底图过大。")
    return (
        source,
        png,
        {
            "source_case_id": source.origin.get("parent_case_id"),
            "source_frame": frame,
            "source_origin": source.origin,
            "source_sha256": sha,
            "canvas_size": [w, h],
            "instruction": clean_text(payload.get("instruction"), "场景指令"),
        },
    )


def _objects(items, size):
    if not isinstance(items, list) or not 1 <= len(items) <= 6:
        raise ValueError("布局需要 1 至 6 个独立人物。")
    ids, objects = set(), []
    w, h = size
    for item in items:
        if not isinstance(item, dict) or item.get("category") != "people":
            raise ValueError("当前严格布局支持 people 类别。")
        oid = item.get("id")
        if (
            not isinstance(oid, str)
            or not re.fullmatch(r"[A-Za-z0-9][\w-]{0,47}", oid, re.ASCII)
            or oid in ids
        ):
            raise ValueError("实例 ID 必须唯一，使用字母、数字、下划线或连字符。")
        box = item.get("bbox_xyxy")
        if (
            not isinstance(box, list)
            or len(box) != 4
            or any(type(n) is not int for n in box)
        ):
            raise ValueError("每个人物框需要四个整数像素坐标。")
        l, t, r, b = box
        if not 0 <= l < r <= w or not 0 <= t < b <= h:
            raise ValueError(f"{oid} 的目标框越界或面积为零。")
        for other in objects:
            x, y, x2, y2 = other["bbox_xyxy"]
            if max(l, x) < min(r, x2) and max(t, y) < min(b, y2):
                raise ValueError(f"{oid} 与 {other['id']} 重叠，请分开人物框。")
        desc = item.get("description", "")
        if not isinstance(desc, str) or len(desc) > 500:
            raise ValueError("人物描述最多 500 个字符。")
        ids.add(oid)
        objects.append(
            {
                "id": oid,
                "category": "people",
                "bbox_xyxy": box.copy(),
                "description": desc.strip(),
                **({"actor_geometry": actor_contract(item["actor_geometry"], size, box)}
                   if "actor_geometry" in item else {}),
            }
        )
    return objects


def freeze(catalog: Catalog, payload: dict) -> dict:
    edit_source, png, source = _source(catalog, payload)
    plan = {
        "schema_version": 1,
        "plan_id": uuid4().hex,
        "created_at": datetime.now(UTC).isoformat(),
        **source,
        "coordinate_system": "absolute_pixels_xyxy_half_open",
        "objects": _objects(payload.get("objects"), source["canvas_size"]),
    }
    if source["source_frame"] == "after" and source["source_case_id"]:
        # Keep only reference objects known to be clear of all new slots.
        parent = edit_source.parent
        if parent.get("has_object_reference"):
            mask = Image.new("L", tuple(source["canvas_size"]))
            draw = ImageDraw.Draw(mask)
            for obj in plan["objects"]:
                if "actor_geometry" in obj:
                    # An envelope may include a neighbour in its empty margins.
                    # Keep its annotation and protect it against the actual layer.
                    continue
                l, t, r, b = obj["bbox_xyxy"]
                draw.rectangle((l, t, r - 1, b - 1), fill=255)
            kept = edit_source.preserved_objects(mask)
            if {o["id"] for o in kept}.intersection(o["id"] for o in plan["objects"]):
                raise ValueError("新人物 ID 与底图已标注对象重复，请使用新的实例 ID。")
            plan["context_objects"] = kept
    plan["plan_sha256"] = _hash(plan)
    root = catalog.runs / "layouts"
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "layout"
        stage.mkdir()
        (stage / "plan.json").write_text(
            json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        (stage / "source.png").write_bytes(png)
        with Image.open(BytesIO(png)) as original:
            preview = original.convert("RGBA")
        draw = ImageDraw.Draw(preview)
        for obj in plan["objects"]:
            x, y, r, b = obj["bbox_xyxy"]
            draw.rectangle(
                (x, y, r - 1, b - 1),
                outline="#b2ff68",
                width=max(1, round(preview.width / 550)),
            )
            draw.text(
                (max(0, min(preview.width - 56, x)), max(0, y - 13)),
                obj["id"],
                fill="white",
                stroke_width=1,
                stroke_fill="#122114",
            )
        preview.save(stage / "preview.png")
        stage.rename(root / plan["plan_id"])
    return plan


def read_plan(catalog, plan_id):
    if not isinstance(plan_id, str) or not re.fullmatch(r"[0-9a-f]{32}", plan_id):
        raise KeyError("布局 ID 无效。")
    folder = catalog.runs / "layouts" / plan_id
    value = json.loads((folder / "plan.json").read_bytes())
    signature = value.pop("plan_sha256")
    if value["plan_id"] != plan_id or _hash(value) != signature:
        raise RevisionConflict("冻结布局的摘要校验失败。")
    value["plan_sha256"] = signature
    return folder, value


def list_plans(catalog, case_id):
    if case_id:
        catalog.get(case_id)
    output = []
    for path in (catalog.runs / "layouts").glob("*/plan.json"):
        _, plan = read_plan(catalog, path.parent.name)
        if not case_id or case_id == plan["source_case_id"]:
            output.append(
                {
                    key: plan[key]
                    for key in (
                        "plan_id",
                        "plan_sha256",
                        "created_at",
                        "instruction",
                        "source_case_id",
                        "canvas_size",
                        "objects",
                    )
                }
            )
    return sorted(output, key=lambda p: p["created_at"], reverse=True)


def propose(catalog, payload):
    model = planner_model(payload)
    _, png, source = _source(catalog, payload)
    count = payload.get("count")
    if type(count) is not int or not 1 <= count <= 6:
        raise ValueError("请指定 1 至 6 个人物。")
    w, h = source["canvas_size"]
    with Image.open(BytesIO(png)) as im:
        rgb = im.convert("RGB")
        rgb.thumbnail((896, 896))
        buf = BytesIO()
        rgb.save(buf, format="JPEG", quality=90)
    schema = {
        "type": "object",
        "properties": {
            "people": {
                "type": "array",
                "minItems": count,
                "maxItems": count,
                "items": {
                    "type": "object",
                    "properties": {
                        "bbox_xyxy": {
                            "type": "array",
                            "minItems": 4,
                            "maxItems": 4,
                            "items": {"type": "integer", "minimum": 0, "maximum": 1000},
                        },
                        "description": {"type": "string"},
                    },
                    "required": ["bbox_xyxy", "description"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["people"],
        "additionalProperties": False,
    }
    prompt = (
        "你是游戏场景的构图师。为即将新加入的人逐个规划紧致全身框。先选每人的脚底接触点，"
        "再参照同深度的树木、岩石、道路宽度和镜头距离估计身高。远景中的路人通常显著矮于树木，"
        "远处的人要比近处小，不要机械地排成同一大小或齐底的一排。"
        "各框分开，脚底落地。bbox_xyxy 是 [左,上,右,下]，均为相对于整幅图的 0..1000 坐标。"
        f"\n请规划 {count} 人。{source['instruction']}"
    )
    reply = plan_from_image(buf.getvalue(), prompt, schema, model=model)
    try:
        people = reply["people"]
        if not isinstance(people, list) or len(people) != count:
            raise ValueError()
        items = []
        for i, person in enumerate(people, 1):
            if not isinstance(person, dict) or person.keys() != {"bbox_xyxy", "description"}:
                raise ValueError()
            coords = person["bbox_xyxy"]
            if not isinstance(coords, list) or len(coords) != 4 or any(
                type(v) is not int or not 0 <= v <= 1000 for v in coords
            ):
                raise ValueError()
            l, t, r, b = coords
            if l >= r or t >= b:
                raise ValueError()
            box = [
                l * w // 1000,
                t * h // 1000,
                math.ceil(r * w / 1000),
                math.ceil(b * h / 1000),
            ]
            items.append(
                {
                    "id": f"people-{i}",
                    "category": "people",
                    "bbox_xyxy": box,
                    "description": person["description"],
                }
            )
        objects = _objects(items, [w, h])
    except (KeyError, ValueError, TypeError) as exc:
        raise GeminiError(
            "模型未给出完整且互不重叠的布局，请重试或手动框选。"
        ) from exc
    return {**source, "provider": provider_for(model), "model": model, "objects": objects}


def execute(
    catalog: Catalog, plan_id: str, payload: dict, *, api_key: str, model: str
) -> dict:
    from .layout_render import render_layout
    from .layout_contact import METHOD, contact_options

    folder, plan = read_plan(catalog, plan_id)
    if payload.get("plan_sha256") != plan["plan_sha256"]:
        raise RevisionConflict("执行需要与当前冻结布局一致的 plan_sha256。")
    source = (folder / "source.png").read_bytes()
    if digest(source) != plan["source_sha256"]:
        raise RevisionConflict("底图快照与冻结布局不一致。")
    provider = payload.get("provider", "gemini")
    new_sheet = payload.get("new_sheet", False)
    if type(new_sheet) is not bool or (new_sheet and provider != "gemini"):
        raise ValueError("重新请求人物素材图仅适用于 Gemini，且需要布尔值。")
    sprites = {}
    ids = [o["id"] for o in plan["objects"]]
    if provider == "assets":
        inputs = payload.get("assets")
        if not isinstance(inputs, dict) or set(inputs) != set(ids):
            raise ValueError("请为布局中的每个人物提供一份透明 PNG 素材。")
        for oid in ids:
            entry = inputs[oid]
            if not isinstance(entry, str) or not entry.startswith(
                "data:image/png;base64,"
            ):
                raise ValueError("人物素材须为透明 PNG。")
            sprites[oid] = upload_png(entry)
    elif provider == "gemini":
        if payload.get("model", model) != model:
            raise ValueError("请选择已配置的图像模型。")
        if payload.get("assets"):
            raise ValueError("生成外观时无需同时提交自备素材。")
    else:
        raise ValueError("请选择 assets 或 gemini 作为人物外观来源。")
    ground = contact_options(payload.get("ground_contact"), plan["canvas_size"])
    guarded = any("actor_geometry" in obj for obj in plan["objects"])
    material_key = _hash(
        {
            "plan_sha256": plan["plan_sha256"],
            "provider": provider,
            "model": model if provider == "gemini" else None,
            "assets": {oid: digest(raw) for oid, raw in sprites.items()},
        }
    )
    recipe = material_key if ground is None else _hash({
        "material_key": material_key, "ground_contact_method": METHOD, "options": ground,
    })
    with _render_lock(folder / "locks" / material_key):
        for pair in catalog.entries().values():
            if pair.data.get("layout_render_key") == recipe:
                if (
                    digest(pair.asset("after").read_bytes())
                    != pair.data["after_sha256"]
                    or digest(pair.asset("before").read_bytes())
                    != plan["source_sha256"]
                    or (ground is not None and any(digest(pair.asset(role).read_bytes())
                                                   != pair.data[role + "_sha256"] for role in ("alpha", "shadow")))
                    or (guarded and ground is None and digest(pair.asset("alpha").read_bytes()) != pair.data["alpha_sha256"])
                ):
                    raise RevisionConflict("已有成图或其底图与保存记录不一致。")
                return pair.public()
        started_at = datetime.now(UTC).isoformat()
        requests = folder / "sheets" / material_key
        sheet = max(
            requests.glob("*.png"), key=lambda p: p.stat().st_mtime_ns, default=None
        )
        materials = folder / "materials" / material_key
        cached = materials.is_dir()
        if cached:
            manifest = json.loads((materials / "manifest.json").read_bytes())
            sprites = {
                oid: (materials / manifest[oid]["file"]).read_bytes() for oid in ids
            }
            if any(digest(sprites[oid]) != manifest[oid]["sha256"] for oid in ids):
                raise RevisionConflict("保存的人物素材校验失败。")
        else:
            if provider == "gemini":
                from .layout_cloud import generate_layout_sprites, split_layout_sheet

                try:
                    if sheet is not None and not new_sheet:
                        sprites = split_layout_sheet(sheet.read_bytes(), ids)
                    else:
                        if not api_key.strip():
                            raise ValueError("外观生成需要先配置图像服务。")
                        requests.mkdir(parents=True, exist_ok=True)
                        sheet = requests / f"{uuid4().hex}.png"
                        sprites = generate_layout_sprites(
                            source,
                            plan,
                            api_key=api_key,
                            model=model,
                            sheet_sink=lambda data: publish_bytes(data, sheet),
                        )
                except ValueError as exc:
                    if sheet is not None and sheet.is_file():
                        raise ValueError(
                            f"{exc} 素材图已保存，可本地重新解析、换用透明 PNG，或显式请求新素材。"
                        ) from exc
                    raise
            if set(sprites) != set(ids):
                raise ValueError("人物外观未覆盖冻结布局中的全部 ID。")
        attachments = {}
        try:
            output, evidence = render_layout(source, plan, sprites, ground_contact=ground, mask_sink=attachments.update)
        except ValueError as exc:
            if sheet is not None and sheet.is_file():
                raise ValueError(
                    f"{exc} 素材图已保存，可调整外观素材后继续使用此布局。"
                ) from exc
            raise
        evidence.update(
            status="pass", plan_sha256=plan["plan_sha256"], image_sha256=digest(output)
        )
        observations = {o["id"]: o for o in evidence["objects"]}
        verified_plans = {oid: o.get("planned_bbox_xyxy", o["bbox_xyxy"]) for oid, o in observations.items()}
        if (
            verified_plans != {o["id"]: o["bbox_xyxy"] for o in plan["objects"]}
            or evidence.get("outside_allowed_support_changed_pixels", evidence["outside_changed_pixels"]) != 0
        ):
            raise ValueError("成图几何与冻结布局未通过一致性检查。")
        if not cached:
            materials.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=materials.parent) as tmp:
                stage = Path(tmp) / "assets"
                stage.mkdir()
                manifest = {}
                for i, oid in enumerate(ids):
                    filename = f"{i + 1}.png"
                    (stage / filename).write_bytes(sprites[oid])
                    manifest[oid] = {"file": filename, "sha256": digest(sprites[oid])}
                (stage / "manifest.json").write_text(
                    json.dumps(manifest), encoding="utf-8"
                )
                stage.rename(materials)
        objects = [
            {
                "id": o["id"],
                "category": o["category"],
                "bbox_xyxy": observations[o["id"]]["bbox_xyxy"],
                "source": "verified_layout_alpha",
                "category_source": "frozen_plan",
                "bbox_source": "measured_visible_difference" if "actor_geometry" in o else "verified_layout_alpha",
                "attributes": {"description": o["description"]},
            }
            for o in plan["objects"]
        ]
        return catalog.save(
            source,
            output,
            {
                **plan["source_origin"],
                "source_kind": "layout_edit",
                "source": model if provider == "gemini" else "用户人物素材",
                "editor_provider": provider_for(model) if provider == "gemini" else provider,
                "title": plan["instruction"][:80],
                "instruction": plan["instruction"],
                "layout_plan_id": plan_id,
                "layout_plan_sha256": plan["plan_sha256"],
                "layout_render_started_at": started_at,
                "layout_render_completed_at": datetime.now(UTC).isoformat(),
                **(
                    {
                        "layout_appearance_sheet": {
                            "file": sheet.relative_to(folder).as_posix(),
                            "sha256": digest(sheet.read_bytes()),
                            "received_at": datetime.fromtimestamp(
                                sheet.stat().st_mtime, UTC
                            ).isoformat(),
                        }
                    }
                    if sheet is not None and sheet.is_file()
                    else {}
                ),
                "layout_render_key": recipe,
                **({"layout_material_key": material_key} if ground is not None else {}),
                "layout_verification": evidence,
                "has_object_reference": True,
                "annotation_source": "verified_layout_alpha",
                "target_ids": ids,
                "objects": [*objects, *plan.get("context_objects", [])],
            },
            attachments=attachments,
        )
