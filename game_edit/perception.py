"""Versioned visual annotations for one selected frame. Jobs survive server restarts."""

import json
import logging
import re
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import numpy as np
from PIL import Image, ImageDraw

from . import game_segmentation, hud_annotations, hud_plan, perception_models as models, perception_review, perception_pages, pixel_labels
from . import model_compat
from .catalog import MAX_PIXELS, RevisionConflict, _validate_case_id, digest
from .job_progress import Cancelled, checkpoint
from .layout import _render_lock
from .workflow import publish_path, write_json


DIRECTORY = "perception-v1"
SCHEMA = "razerimagelab.perception"
PAGE_PERCEPTION_REVISION = 2
PREVIEWS = {"depth-preview.png", "semantic-preview.png", "instances-preview.png", "supported-preview.png", "hud-mask.png", "world-valid.png"}


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


def _png(data):
    out = BytesIO()
    Image.fromarray(data).save(out, format="PNG")
    return out.getvalue()


def _location(catalog, cid, sha):
    pair = catalog.get(cid)
    if not re.fullmatch("[0-9a-f]{64}", sha or "") or pair.data.get("after_sha256") != sha:
        raise RevisionConflict("感知标注与当前成图的版本不符。")
    return catalog.runs / DIRECTORY / cid / sha, pair


def _published(pair, folder):
    if pair.data.get("perception_import") and (pair.root / "archive.zip").is_file():
        return pair.root / "archive.zip"
    return folder / "perception.zip"


def _manifest(path):
    with ZipFile(path) as z:
        return json.loads(z.read("manifest.json"))


def _hud_signature(reading):
    if reading and "screen_type" in reading:
        return digest(json.dumps(reading, sort_keys=True, ensure_ascii=False).encode())
    return None


def _current_hud(catalog, pair, manifest):
    if pair.data.get("perception_import"):
        return True
    if (manifest.get("case_id"), manifest.get("after_sha256")) != (pair.data["id"], pair.data["after_sha256"]):
        return False
    report = hud_annotations.with_saved(catalog, pair.data, pair).get("hud_readings")
    plan = perception_pages.effective_plan(pair.data, report or {})
    ignored = perception_pages.viewport_region_ids(plan, report or {}, (pair.data["width"], pair.data["height"]))
    return (manifest.get("hud_readings_sha256") == _hud_signature(report) and manifest.get("page_plan") == plan
            and manifest.get("viewport_regions", []) == ignored
            and (not plan or manifest.get("page_perception_revision") == (PAGE_PERCEPTION_REVISION if game_segmentation.applies(plan) else 1)))


def status(catalog, cid, sha):
    folder, pair = _location(catalog, cid, sha)
    path = _published(pair, folder)
    reply = {"case_id": cid, "after_sha256": sha, "status": "not_started"}
    if path.is_file():
        try:
            manifest = _manifest(path)
        except (OSError, ValueError, KeyError, BadZipFile):
            reply.update(status="failed", errors={"bundle": "感知数据包无法读取，可重新生成感知标注。"})
            manifest = None
        if manifest and _current_hud(catalog, pair, manifest):
            reply.update(status=manifest["status"], previews=sorted(PREVIEWS.intersection(manifest["files"])),
                         errors=manifest["errors"], counts=manifest["counts"], download=True)
            if "modalities" in manifest:
                reply.update(modalities=manifest["modalities"], page_type=manifest["page_plan"]["page_type"])
            reply["archived"] = bool(pair.data.get("perception_import"))
        elif manifest:
            # A refresh may have changed the regions excluded from world estimation.
            # Do not advertise the stale ZIP, but allow an explicit rebuild.
            reply.update(stale=True, reason="hud_changed")
    if (folder / "pending.json").exists():
        reply["status"] = "processing"
    elif (folder / "failure.json").exists():
        errors = json.loads((folder / "failure.json").read_bytes())
        cancelled = errors.pop("cancelled", False) is True
        if cancelled and reply.get("download"):
            reply["previous_status"] = reply["status"]
        reply.update(status="cancelled" if cancelled else "failed", errors=errors)
    return reply


def enqueue(catalog, cid, sha, *, retry=False):
    folder, _ = _location(catalog, cid, sha)
    state = status(catalog, cid, sha)
    if not state.get("archived") and (state["status"] == "not_started" or
                                      (retry and state["status"] in {"partial", "failed", "cancelled"})):
        folder.mkdir(parents=True, exist_ok=True)
        write_json(folder / "pending.json", {"case_id": cid, "after_sha256": sha})
        from .job_scheduler import notify
        notify(catalog, "perception", cid, sha, folder / "pending.json")
        state["status"] = "processing"
    return state


def artifact(catalog, cid, sha, name):
    folder, pair = _location(catalog, cid, sha)
    path = _published(pair, folder)
    if digest(pair.asset("after").read_bytes()) != sha:
        raise RevisionConflict("当前 RGB 像素已变化，请重新绑定标签。")
    if not _current_hud(catalog, pair, _manifest(path)):
        raise RevisionConflict("HUD 读数或页面方案已更新，请重新生成此帧的感知标注。")
    if name == "perception.zip":
        return path.read_bytes()
    if name not in PREVIEWS | {"manifest.json", "labels.json", "ui-layout.json"}:
        raise KeyError(name)
    with ZipFile(path) as z:
        return z.read(name)


def _native_plate(frame, polygon, *, refine):
    """Follow an opaque HUD plate's actual edges when the local point segmenter is available."""
    from . import point_segmenter
    l, t = map(min, zip(*polygon))
    r, b = map(max, zip(*polygon))
    pad = max(6, round(max(r-l,b-t)*.28))
    crop = (max(0,l-pad), max(0,t-pad), min(frame.width,r+pad+1), min(frame.height,b+pad+1))
    x, y, right, bottom = crop
    prior = Image.new("L", (right-x, bottom-y))
    ImageDraw.Draw(prior).polygon([(px-x, py-y) for px,py in polygon], fill=255)
    if refine and point_segmenter.is_available():
        try:
            seed = ((l+r)//2-x, (t+b)//2-y)
            if prior.getpixel(seed):
                support = np.asarray(prior) != 0
                for score, mask in point_segmenter.segment_candidates(frame.crop(crop), seed):
                    candidate = np.asarray(mask) != 0
                    iou = (candidate & support).sum() / (candidate | support).sum()
                    if score >= .8 and iou >= .7:
                        return crop, mask, "reader_outline_and_mobilesam"
        except (RuntimeError, OSError, ValueError):
            pass
    return crop, prior, "reader_outline_estimate"


def _coverage(frame, rendered_fields, evidence, readings):
    w, h = size = frame.size
    mask = np.zeros((h, w), dtype=np.uint8)
    def cover(box):
        if isinstance(box, (list, tuple)) and len(box) == 4 and all(type(v) is int for v in box):
            l, t, r, b = box
            if 0 <= l < r <= w and 0 <= t < b <= h:
                mask[t:b, l:r] = 255
    # Only the renderer's own panels have known full coverage. For baked HUD,
    # exclude observed bounds conservatively; unidentified widgets may remain.
    for item in rendered_fields:
        cover(hud_plan.panel_box(item, size))
    plates = {}
    for f in readings:
        if f.get("status") not in {"observed", "unreadable"}:
            continue
        outline = f.get("panel_outline_xy")
        if (isinstance(outline, list) and 3 <= len(outline) <= 24 and
                all(isinstance(p, list) and len(p) == 2 and all(type(i) is int for i in p)
                    and 0 <= p[0] < w and 0 <= p[1] < h for p in outline)):
            polygon = tuple(map(tuple, outline))
            if polygon not in plates:
                crop, region, method = _native_plate(frame, polygon, refine=len(plates)<8)
                l,t,r,b = crop
                mask[t:b,l:r] |= np.asarray(region)
                plates[polygon] = {"fields": [], "outline_xy": outline, "source": method}
            plates[polygon]["fields"].append(f["key"])
    for row in evidence.get("rows", []):
        if row.get("status") != "matched":
            continue
        box = row.get("bbox_xyxy")
        if isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box):
            l,t,r,b = box
            if 0 <= l < r <= w and 0 <= t < b <= h and mask[t:b,l:r].mean() > .75*255:
                continue
        cover(box)
    return mask, list(plates.values())


def _color(idx):
    import colorsys
    return [round(v * 255) for v in colorsys.hsv_to_rgb((idx * .618034) % 1, .66, .95)]


def _feature_png(pixels, coverage):
    # Keep unknown world pixels transparent in the visualization. The training
    # arrays retain NaN/void and the independent HUD mask identifies the cause.
    image = Image.fromarray(pixels)
    image.putalpha(Image.fromarray(255 - coverage))
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _preview(ids, coverage):
    palette = np.zeros((int(ids.max()) + 1, 3), dtype=np.uint8)
    for i in np.unique(ids):
        if i:
            palette[i] = _color(int(i))
    return _feature_png(palette[ids], coverage)


def _verified_fields(rows, fields, size):
    """A planned speed readout can also be read as two substrings, value and unit."""
    matched = [r for r in rows if r["status"] == "matched"]
    rendered = {r["field"]: r for r in matched if r.get("source") == "hud_renderer"}
    panels = [(hud_plan.panel_box(f, size), rendered[f["key"]].get("candidate", "").casefold())
              for f in fields if f["key"] in rendered]
    def inside_panel(row):
        text = row.get("candidate", "").casefold()
        if text and row.get("source") == "hud_reading" and row.get("bbox_xyxy"):
            l, t, r, b = row["bbox_xyxy"]
            return any(text in printed and x <= (l+r)/2 < right and y <= (t+b)/2 < bottom
                       for (x, y, right, bottom), printed in panels)
        return False
    return [r for r in matched if not inside_panel(r)]


def _load_step(path, identity, shape, names):
    """A private checkpoint is disposable. Never deserialize Python objects from it."""
    try:
        with np.load(path, allow_pickle=False) as item:
            if str(item["identity"]) != identity:
                return None
            arrays = [item[name] for name in names]
            if any(a.shape != shape for a in arrays):
                return None
            if names == ("depth",):
                values, = arrays
                if values.dtype.kind == "f" and np.isfinite(values).all():
                    return values
                return None
            if any(a.dtype != np.uint16 for a in arrays):
                return None
            instances, classes = json.loads(str(item["metadata"]))
            return (*arrays, {int(k): v for k, v in instances.items()}, {int(k): v for k, v in classes.items()})
    except (OSError, ValueError, KeyError, AttributeError, TypeError, EOFError, BadZipFile):
        return None


def _save_step(path, identity, **arrays):
    try:
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            out = Path(tmp) / "stage.npz"
            # Integer masks compress well. Keep the float depth write fast.
            save = np.savez if "depth" in arrays else np.savez_compressed
            save(out, identity=identity, **arrays)
            publish_path(out, path, replace=True)
    except OSError as exc:
        # A cache failure must not invalidate valid inference or hide the old bundle.
        logging.getLogger(__name__).warning("Cannot save perception checkpoint (%s)", type(exc).__name__)


@model_compat.pinned()
def _build(catalog, pair, folder, sha):
    checkpoint("layout", 0, 5)
    cid = pair.data["id"]
    raw = pair.asset("after").read_bytes()
    if digest(raw) != sha:
        raise ValueError("最终 RGB 与已保存的图像摘要不一致。")
    files = {"rgb.png": raw}
    with Image.open(BytesIO(raw)) as im:
        if im.format != "PNG" or im.getexif().get(274, 1) != 1:
            raise ValueError("请先导入为正向 PNG 工作台图像。")
        final = im.convert("RGB")
    world = final
    if pair.data.get("scene_base"):
        base = pair.asset("scene_base").read_bytes()
        base_sha = digest(base)
        if base_sha != pair.data["scene_base_sha256"] or base_sha != pair.data["generation"]["background_sha256"]:
            raise ValueError("合成底图摘要不符。")
        world = Image.open(BytesIO(base)).convert("RGB")
        if world.size != final.size:
            raise ValueError("底图与最终图尺寸不符。")
        files["scene-base.png"] = base
    errors = {}
    try:
        evidence = pixel_labels.report(catalog, cid, sha)
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        logging.getLogger(__name__).warning("HUD evidence unavailable (%s)", type(exc).__name__)
        evidence = {"case_id": cid, "image_sha256": sha, "image_size": list(final.size), "rows": []}
        errors["hud"] = "HUD 读数未完成，其余感知数据可用。"
    case = hud_annotations.with_saved(catalog, pair.data, pair)
    # A winning fidelity edit can carry the protected plan directly on the
    # child; its full-frame pixels still need a fresh depth/segmentation pass.
    actual_keys = {o.get("attributes", {}).get("field") for o in case.get("objects", [])
                   if o.get("source") == "hud_renderer"}
    fields = [f for f in (case.get("generation") or case).get("hud_plan", {}).get("fields", [])
              if f["key"] in actual_keys]
    reader = case.get("hud_readings") or {}
    if (reader.get("case_id") != cid or reader.get("image_sha256") != sha
            or reader.get("image_size") != list(final.size)):
        reader = {}
    readings = reader.get("fields", [])
    coverage, plates = _coverage(final, fields, evidence, readings)
    plan = perception_pages.effective_plan(case, reader)
    ignored = perception_pages.viewport_region_ids(plan, reader, final.size)
    grounded = game_segmentation.applies(plan)
    survey = None
    scope_reader = reader
    if grounded:
        checkpoint()
        try:
            survey = game_segmentation.observe(final, sha, plan, folder)
            checkpoint()
            survey = game_segmentation.layout(final, sha, plan, folder, survey)
            scope_reader = game_segmentation.scoped_reader(reader, game_segmentation.scope_receipt(survey), sha, final.size)
        except Cancelled:
            raise
        except Exception as exc:
            logging.getLogger(__name__).warning("Game-world grounding unavailable (%s)", type(exc).__name__)
            survey = None
            errors["world_grounding"] = "游戏场景定位未完成，可重试感知标注。"
    states = {}
    usable = coverage == 0
    if plan:
        usable, states = perception_pages.masks(plan, scope_reader, coverage, viewport_regions=ignored)
        files["world-valid.png"] = _png(usable.astype(np.uint8) * 255)
        files["ui-layout.json"] = _json(perception_pages.ui_layout(reader, cid, sha, final.size))
        if not reader:
            errors["ui_layout"] = "当前成图尚无有效的界面读数，请读取 HUD 后重建数据包。"
    exclusion = np.where(usable, 0, 255).astype(np.uint8) if plan else coverage
    files["hud-mask.png"] = _png(coverage)
    labels = {"case_id": cid, "image_sha256": sha, "hud": evidence,
              "verified_hud": _verified_fields(evidence["rows"], fields, final.size),
              "hud_readings": reader or None, "localized_hud_panels": plates,
              "objects": case.get("objects", []),
              "instances": [], "semantic_classes": {}}
    if survey is not None:
        labels["world_scope"] = game_segmentation.scope_receipt(survey)
    if expectations := (case.get("generation") or {}).get("hud_expectations"):
        labels["hud_expectations"] = expectations
    def requested(modality):
        return not plan or states[modality]["status"] == "available"

    # Both masks and depth depend on this exact image, page interpretation and visibility mask.
    source = [sha, case.get("scene_base_sha256"), _hud_signature(reader), plan,
              digest(usable.tobytes()), PAGE_PERCEPTION_REVISION]
    depth_step = folder / "depth.step.npz"
    segment_step = folder / "segmentation.step.npz"
    specs = {}
    if requested("depth"):
        checkpoint("depth", 1, 5)
        try:
            specs["depth"] = models.recipe(models.DEPTH)
            depth_key = digest(_json([source, specs["depth"]]))
            values = _load_step(depth_step, depth_key, usable.shape, ("depth",))
            computed = values is None
            if computed:
                values = models.depth(world).copy()
            if values.shape != usable.shape or not np.isfinite(values).all():
                raise ValueError("深度输出尺寸或数值无效。")
            if computed:
                _save_step(depth_step, depth_key, depth=values)
            values[~usable] = np.nan
            valid = values[usable]
            if not valid.size:
                raise ValueError("当前帧没有可用于深度估计的场景像素。")
            low, high = np.percentile(valid, (2, 98))
            preview = np.zeros(coverage.shape, np.uint8)
            preview[usable] = (255 * np.clip((valid - low) / max(high - low, 1e-6), 0, 1)).astype(np.uint8)
            buf = BytesIO()
            np.save(buf, values.astype("<f4"), allow_pickle=False)
            files.update({"depth.npy": buf.getvalue(), "depth-preview.png": _feature_png(preview, exclusion)})
        except Cancelled:
            raise
        except Exception as exc:
            logging.getLogger(__name__).warning("Depth unavailable (%s): %s", type(exc).__name__, exc)
            errors["depth"] = "深度估计未完成，可单独重试感知标注。"
            if plan:
                states["depth"]["status"] = "error"
    semantic_requested, instance_requested = requested("semantic"), requested("instances")
    if semantic_requested or instance_requested:
        checkpoint("segmentation", 2, 5)
        try:
            if grounded and survey is None:
                raise ValueError("Missing grounded scene evidence")
            if survey is not None:
                from . import point_segmenter
                recipe = [survey, point_segmenter.MODEL_SHA256, game_segmentation.VERSION]
            else:
                specs["segmentation"] = models.recipe(models.PANOPTIC)
                recipe = [specs["segmentation"], models.CLASSES, models.SEGMENT_RECIPE]
            segment_key = digest(_json([source, recipe]))
            cached = _load_step(segment_step, segment_key, usable.shape, ("semantic", "instances"))
            if cached is not None:
                sem, inst, objects, classes = cached
            elif survey is not None:
                sem, inst, objects, classes = game_segmentation.panoptic(final, survey, usable)
            else:
                sem, inst, objects, classes = models.panoptic(world)
            if sem.shape != usable.shape or inst.shape != usable.shape:
                raise ValueError("分割结果与最终图尺寸不一致。")
            sem[~usable] = inst[~usable] = 0
            for idx, (cls, score) in objects.items():
                yy, xx = np.nonzero(inst == idx)
                if xx.size:
                    labels["instances"].append({"instance_id": idx, "category_id": cls, "category": classes[cls],
                        "bbox_xyxy": [int(xx.min()), int(yy.min()), int(xx.max())+1, int(yy.max())+1],
                        "area": int(xx.size), "score": score, "source": "model_estimate"})
            labels["semantic_classes"] = {str(k): {"name": classes[k], "color_rgb": _color(int(k))}
                                          for k in np.unique(sem) if k}
            if grounded:
                for kind, available in (("semantic", bool(labels["semantic_classes"])),
                                        ("instances", bool(labels["instances"]))):
                    if requested(kind) and not available:
                        states[kind].update(status="insufficient_evidence", reason="no_pixel_supported_target")
                semantic_requested, instance_requested = requested("semantic"), requested("instances")
            if semantic_requested:
                files.update({"semantic.png": _png(sem), "semantic-preview.png": _preview(sem, exclusion)})
            if instance_requested:
                files.update({"instances.png": _png(inst), "instances-preview.png": _preview(inst, exclusion)})
            else:
                labels["instances"] = []
            if cached is None:
                _save_step(segment_step, segment_key, semantic=sem, instances=inst,
                           metadata=json.dumps([objects, classes]))
        except Cancelled:
            raise
        except Exception as exc:
            logging.getLogger(__name__).warning("Segmentation unavailable (%s): %s", type(exc).__name__, exc)
            errors["segmentation"] = "分割估计未完成，可单独重试感知标注。"
            labels["instances"] = []
            labels["semantic_classes"] = {}
            for filename in ("semantic.png", "semantic-preview.png", "instances.png", "instances-preview.png"):
                files.pop(filename, None)
            if plan:
                for name in ("semantic", "instances"):
                    if requested(name):
                        states[name]["status"] = "error"
    if "instances.png" in files:
        checkpoint("review", 3, 5)
        try:
            review = perception_review.review(final, labels["instances"], sha, folder)
        except Cancelled:
            raise
        except Exception as exc:
            logging.getLogger(__name__).warning("Instance review unavailable (%s)", type(exc).__name__)
            review = {"status":"unavailable", "rows":[]}
            errors["instance_review"] = "实例复查未完成，原始预测已保存。"
        labels["instance_review"] = review
        if review["status"] == "unavailable":
            errors["instance_review"] = "实例复查未完成，原始预测已保存。"
        supported = [r["id"] for r in review["rows"] if r["status"]=="supported"]
        labels["supported_instance_ids"] = supported
        if review["status"]=="reviewed":
            checked = np.where(np.isin(inst, supported), inst, 0).astype(np.uint16)
            files.update({"supported-instances.png":_png(checked), "supported-preview.png":_preview(checked, exclusion)})
    checkpoint("bundle", 4, 5)
    files["labels.json"] = _json(labels)
    model_info = {kind: {"model": spec[0], "revision": spec[1], "weight_sha256": spec[-1]}
                  for kind, spec in specs.items()}
    if "segmentation" in model_info:
        model_info["segmentation"]["postprocess"] = models.SEGMENT_RECIPE
    generation = case.get("generation") or {}
    manifest = {"schema": SCHEMA, "schema_version": 1, "case_id": cid, "after_sha256": sha,
        "hud_readings_sha256": _hud_signature(labels["hud_readings"]),
        "width": final.width, "height": final.height, "coordinate_system": "absolute_pixels_xyxy_half_open",
        "image_orientation": "exif_display", "prompt": generation.get("prompt", case.get("instruction", "")),
        "rgb_model": generation.get("model"), "source_for_estimation": "scene-base.png" if world is not final else "rgb.png",
        "depth": {"source": "monocular_estimate", "unit": "relative", "larger_is_nearer": True,
                  "format": "float32", "invalid": "NaN",
                  "hud_exclusion": "localized_plate_estimates_and_verified_readout_boxes",
                  "preview_invalid": "transparent"},
        "segmentation": {"source": "model_estimate", "taxonomy": "COCO panoptic contiguous + 1",
                         "semantic_void": 0, "instance_zero": "stuff_or_void", "instance_scope": "this_frame"},
        "models": model_info, "status": "partial" if errors else "ready", "errors": errors,
        "counts": {"instances": len(labels["instances"]), "classes": len(labels["semantic_classes"]),
                   "supported_instances": len(labels.get("supported_instance_ids", [])),
                   "verified_hud": len(labels["verified_hud"])},
        "files": {k: digest(v) for k, v in files.items()}}
    if plan:
        manifest.update(page_perception_revision=PAGE_PERCEPTION_REVISION if grounded else 1, page_plan=plan,
                        modalities=states, world_valid_mask="world-valid.png",
                        ui_layout="ui-layout.json")
        if ignored:
            manifest["viewport_regions"] = ignored
            manifest["viewport_policy"] = perception_pages.VIEWPORT_POLICY
        if grounded:
            manifest["segmentation"].update(taxonomy="game-world-v1", source_for_estimation="rgb.png")
            from . import point_segmenter
            model_info["segmentation"] = {"model":point_segmenter.MODEL_REPOSITORY,
                "revision":point_segmenter.MODEL_REVISION,"weight_sha256":point_segmenter.MODEL_SHA256,
                "grounding_model":survey["model"] if survey else None,
                "taxonomy":"game-world-v1","grounding_revision":game_segmentation.VERSION}
        if states["depth"]["status"] != "available":
            manifest.pop("depth")
        if not (semantic_requested or instance_requested):
            manifest.pop("segmentation")
            model_info.pop("segmentation", None)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        out = Path(tmp) / "perception.zip"
        with ZipFile(out, "w", compression=ZIP_DEFLATED, compresslevel=2) as z:
            z.writestr("manifest.json", _json(manifest))
            for name, content in files.items():
                z.writestr(name, content)
        checkpoint()
        publish_path(out, folder / "perception.zip", replace=True)
    if not errors:
        for path in (depth_step, segment_step):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).warning("Cannot remove completed perception checkpoint")


def process(catalog, cid, sha):
    from . import frame_annotations

    folder, pair = _location(catalog, cid, sha)
    with _render_lock(folder / "build.lock"):
        pending = folder / "pending.json"
        if not pending.exists() or frame_annotations.awaiting_hud(catalog, pair, sha):
            return
        try:
            _build(catalog, pair, folder, sha)
            (folder / "failure.json").unlink(missing_ok=True)
        except Cancelled:
            raise
        except Exception as exc:
            logging.getLogger(__name__).exception("Perception job %s failed", cid)
            write_json(folder / "failure.json", {"bundle": f"生成感知数据包失败 ({type(exc).__name__})。"})
            pending.unlink(missing_ok=True)
            return
        pending.unlink(missing_ok=True)
        # A HUD retry can finish while estimation is in flight. Check after
        # releasing the queue marker so a later HUD write can also enqueue.
        if not _current_hud(catalog, pair, _manifest(folder / "perception.zip")):
            enqueue(catalog, cid, sha)


def start_worker(root):
    from .job_scheduler import start_worker as start
    return start(root, "perception")


def import_frame(z, manifest, directory=None):
    """Validate dense arrays against the same RGB. Without a directory this only reads."""
    cid, sha = manifest["case_id"], manifest["after_sha256"]
    _validate_case_id(cid, set())
    w, h = manifest["width"], manifest["height"]
    if (manifest["schema_version"] != 1 or type(w) is not int or type(h) is not int
            or min(w, h) < 1 or w*h > MAX_PIXELS or manifest["coordinate_system"] != "absolute_pixels_xyxy_half_open"):
        raise ValueError("感知包版本、尺寸或坐标系无效。")
    required = {"rgb.png", "hud-mask.png", "labels.json"}
    groups = {"depth":{"depth.npy", "depth-preview.png"}, "semantic":{"semantic.png", "semantic-preview.png"},
              "instances":{"instances.png", "instances-preview.png"}}
    files = set(manifest["files"])
    reviewed = {"supported-instances.png", "supported-preview.png"}
    plan, states = manifest.get("page_plan"), manifest.get("modalities")
    if plan is not None:
        required |= {"world-valid.png", "ui-layout.json"}
        if (manifest.get("page_perception_revision") not in {1, PAGE_PERCEPTION_REVISION}
                or not isinstance(plan, dict) or not isinstance(states, dict) or set(states) != set(groups)
                or not isinstance(plan.get("modalities"), dict)
                or manifest.get("world_valid_mask") != "world-valid.png" or manifest.get("ui_layout") != "ui-layout.json"):
            raise ValueError("感知包的页面模态声明无效。")
        for name, group in groups.items():
            state = states[name]
            if (not isinstance(state, dict) or state.get("policy") not in perception_pages.POLICIES
                    or plan["modalities"].get(name) != state["policy"]
                    or state.get("status") not in {"available","error","insufficient_evidence","not_applicable"}
                    or (state["status"] == "not_applicable") != (state["policy"] == "not_applicable")
                    or (state["status"] == "available") != (group <= files)
                    or (state["status"] == "error" and ("depth" if name == "depth" else "segmentation") not in manifest["errors"])):
                raise ValueError("页面模态状态与感知文件不符。")
    elif (states is not None or any((key in manifest["errors"]) == (groups[name] <= files)
          for key, name in (("depth","depth"),("segmentation","semantic"),("segmentation","instances")))):
        raise ValueError("感知包缺少相应模态或文件声明不符。")
    if (not required <= files or files - required - set.union(*groups.values()) - {"scene-base.png"} - reviewed
            or (files & reviewed and not (reviewed | groups["instances"]) <= files)
            or any(g.intersection(files) and not g <= files for g in groups.values())
            or set(z.namelist()) != files | {"manifest.json"} or manifest["files"]["rgb.png"] != sha
            or manifest["source_for_estimation"] not in ({"rgb.png", "scene-base.png"} & files)
            or not isinstance(manifest["errors"], dict) or not isinstance(manifest["counts"], dict)
            or manifest["status"] != ("partial" if manifest["errors"] else "ready")):
        raise ValueError("感知包缺少相应模态或文件声明不符。")
    ids = {}
    depth_values = None
    for name, sha256 in manifest["files"].items():
        raw = z.read(name)
        if digest(raw) != sha256:
            raise ValueError("感知数据文件摘要不符。")
        if name.endswith(".png"):
            with Image.open(BytesIO(raw), formats=("PNG",)) as im:
                if im.size != (w,h) or im.getexif().get(274,1) != 1:
                    raise ValueError("感知图层像素坐标不符。")
                if name in {"semantic.png", "instances.png", "supported-instances.png", "hud-mask.png", "world-valid.png"}:
                    arr = np.asarray(im)
                    if arr.ndim != 2 or arr.dtype != (np.uint8 if name in {"hud-mask.png","world-valid.png"} else np.uint16):
                        raise ValueError("感知 ID 图的格式无效。")
                    ids[name] = arr
                else:
                    im.load()
            if name == "rgb.png" and directory is not None:
                (directory / name).write_bytes(raw)
        elif name == "depth.npy":
            stream = BytesIO(raw)
            if np.lib.format.read_magic(stream) != (1, 0):
                raise ValueError("深度数组版本无效。")
            shape, fortran, dtype = np.lib.format.read_array_header_1_0(stream)
            if shape != (h, w) or dtype != np.dtype("<f4") or fortran or len(raw)-stream.tell() != h*w*4:
                raise ValueError("深度数组与 RGB 尺寸或类型不符。")
            depth_values = np.frombuffer(raw, dtype=dtype, offset=stream.tell()).reshape(h, w)
    labels = json.loads(z.read("labels.json"))
    hud = ids["hud-mask.png"]
    covered = hud != 0
    if plan is not None:
        reading = labels.get("hud_readings") or {}
        layout = json.loads(z.read("ui-layout.json"))
        marked = hud.copy()
        scoped = reading
        if "world_scope" in labels:
            if manifest.get("page_perception_revision") != PAGE_PERCEPTION_REVISION or not game_segmentation.applies(plan):
                raise ValueError("场景区域证据与页面版本不符。")
            scoped = game_segmentation.scoped_reader(reading, labels["world_scope"], sha, (w,h))
        ignored = manifest.get("viewport_regions", [])
        if "viewport_regions" in manifest:
            policy = manifest.get("viewport_policy", 1)
            if (type(policy) is not int or policy not in {1, perception_pages.VIEWPORT_POLICY}
                    or ignored != perception_pages.viewport_region_ids(plan, reading, (w,h), policy=policy)):
                raise ValueError("视口区域声明与当前成图不符。")
        valid, expected_states = perception_pages.masks(plan, scoped, marked, viewport_regions=ignored)
        def evidence_absent(k):
            return ("world_scope" in labels and k in {"semantic","instances"} and
                    states[k].get("reason") == "no_pixel_supported_target" and states[k]["status"] == "insufficient_evidence"
                    and not labels["semantic_classes" if k == "semantic" else "instances"])
        if (not np.array_equal(marked, hud) or not np.array_equal(ids["world-valid.png"], valid.astype(np.uint8)*255)
                or layout != perception_pages.ui_layout(reading, cid, sha, (w,h))
                or any(states[k]["status"] != expected_states[k]["status"] and not
                       ((states[k]["status"] == "error" or evidence_absent(k)) and expected_states[k]["status"] == "available") for k in states)):
            raise ValueError("页面可监督区域、布局与对应成图的读数不符。")
        covered = ~valid
    if (labels["case_id"] != cid or labels["image_sha256"] != sha or ((hud != 0) & (hud != 255)).any()
            or (depth_values is not None and (not np.isnan(depth_values[covered]).all()
                                              or not np.isfinite(depth_values[~covered]).all()
                                              or not depth_values[~covered].any()))):
        raise ValueError("标签或深度有效区域与成图不符。")
    sem = ids.get("semantic.png")
    game_taxonomy = manifest.get("page_perception_revision") == PAGE_PERCEPTION_REVISION
    if game_taxonomy:
        if not game_segmentation.applies(plan) or ("world_scope" not in labels and "world_grounding" not in manifest["errors"]):
            raise ValueError("游戏语义分割缺少相应页面或成图定位证据。")
        if sem is not None:
            names = {str(k): name for k, name in game_segmentation.CLASSES.items()}
            if (manifest.get("segmentation", {}).get("taxonomy") != "game-world-v1" or "world_scope" not in labels
                    or any(k not in names or item.get("name") != names[k] for k,item in labels["semantic_classes"].items())):
                raise ValueError("游戏语义类别与词表或定位证据不符。")
    if sem is not None and (not sem.any() or sem[covered].any() or (not game_taxonomy and sem.max() > 133)
            or set(map(str, np.unique(sem[sem > 0]))) != set(labels["semantic_classes"])):
        raise ValueError("分割像素与类别不一致。")
    if "instances.png" in ids:
        inst = ids["instances.png"]
        if (not isinstance(labels["instances"], list) or len(labels["instances"]) > 100
                or inst[covered].any()
                or set(np.unique(inst[inst > 0])) != {o["instance_id"] for o in labels["instances"]}):
            raise ValueError("分割像素与标签 ID 不一致。")
        for obj in labels["instances"]:
            yy, xx = np.nonzero(inst == obj["instance_id"])
            if (not xx.size or obj["bbox_xyxy"] != [int(xx.min()),int(yy.min()),int(xx.max())+1,int(yy.max())+1]
                    or obj["area"] != xx.size or str(obj["category_id"]) not in labels["semantic_classes"]
                    or (game_taxonomy and game_segmentation.CLASSES.get(obj["category_id"]) != obj["category"])
                    or (sem is not None and not (sem[yy,xx] == obj["category_id"]).all())):
                raise ValueError("实例框或类别与实际掩膜不一致。")
        if "supported-instances.png" in ids:
            allowed = {r["id"] for r in labels["instance_review"]["rows"] if r["status"] == "supported"}
            if (allowed != set(labels["supported_instance_ids"])
                    or not allowed <= {o["instance_id"] for o in labels["instances"]}
                    or not np.array_equal(ids["supported-instances.png"], np.where(np.isin(inst, list(allowed)), inst, 0))):
                raise ValueError("复查实例图与裁片验收记录不一致。")
    record = {"id": cid, "title": str(manifest.get("prompt") or cid)[:100], "source_kind": "dataset_import",
            "source": "RAZERImageLab ZIP", "width": w, "height": h, "before": "rgb.png", "after": "rgb.png",
            "before_sha256": sha, "after_sha256": sha, "perception_import": True, "group": "local",
            "split": "unassigned", "scene_group": sha, "objects": [], "has_object_reference": False}
    if reading := labels.get("hud_readings"):
        from .dataset_import import imported_hud
        if reading.get("case_id") != cid or reading.get("image_sha256") != sha or reading.get("image_size") != [w, h]:
            raise ValueError("HUD 读数与感知包成图不符。")
        record["hud_readings"] = imported_hud(reading, cid, sha, w, h)
    return record
