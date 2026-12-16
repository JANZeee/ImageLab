"""Preflight and read back training samples using evidence for the requested task."""
import json
import re
from collections import Counter
from io import BytesIO
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo

import numpy as np
from PIL import Image, ImageOps

from . import hud_annotations, human_review, perception, pixel_labels, split_registry
from .catalog import RevisionConflict, SINGLE_FRAME_KINDS, digest, reference_objects, visible_image_key
from .case_review import public_reviews
from .layout import _render_lock
from .training_release import accepted_fields, json_bytes
from .workflow import write_json


SCHEMA = "razerimagelab.purpose-dataset"
PURPOSES = {"detection", "hud_ocr", "depth", "segmentation", "edit_pairs"}
MAX_EXPORT_BYTES = 384 * 1024**2  # Uncompressed sample bytes per volume, excluding the manifest.


def _receipt_path(catalog, cid, sha, kind):
    return catalog.runs / "training-evidence" / cid / sha / (kind + ".json")


def _check_receipt(record, sha, hud, bundle=None):
    if (record.get("image_sha256") != sha or not hud or record.get("hud_sha256") != hud
            or not record.get("model") or record.get("error")
            or (bundle is not None and record.get("perception_zip_sha256") != digest(bundle))):
        raise ValueError("独立复核与当前图像、标签或感知包不一致。")


def persist_evidence(catalog, cid, *, judge=None, dense=None):
    """Register archived independent judge receipts in this catalog, without drawing or inferring."""
    pair = catalog.get(cid)
    sha = digest(pair.asset("after").read_bytes())
    if sha != pair.data.get("after_sha256", sha):
        raise RevisionConflict("成图版本已改变。")
    readings = hud_annotations.report_for(catalog, cid)
    signature = perception._hud_signature(readings)
    for kind, record in (("hud", judge), ("dense", dense)):
        if record is None:
            continue
        bundle = perception.artifact(catalog, cid, sha, "perception.zip") if kind == "dense" else None
        _check_receipt(record, sha, signature, bundle)
        if kind == "hud":
            accepted_fields(readings, record)
        elif not isinstance(record.get("checks"), dict):
            raise ValueError("缺少感知图逐项复核记录。")
        path = _receipt_path(catalog, cid, sha, kind)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, record)


def _receipt(catalog, cid, sha, kind):
    path = _receipt_path(catalog, cid, sha, kind)
    return json.loads(path.read_bytes()) if path.is_file() else None


def _box_ok(box, size):
    return (isinstance(box, list) and len(box) == 4 and all(type(n) is int for n in box)
            and 0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1])


def _review(catalog, pair):
    if human_review._latest(human_review._path(catalog, pair.data["id"])) is None:
        return None
    record = human_review.get_review(catalog, pair.data["id"], pair=pair)
    if record["stale"] or record["status"] != "approved":
        raise ValueError("该图的人工审核已过期或尚未通过。")
    return record


def _objects(pair, review):
    if review:
        rows = [r["value"] for r in review["labels"] if r["kind"] == "object" and r["action"] != "delete"]
        known = bool(rows) or review["has_object_reference"]
        origin = "human_review"
    else:
        known, saved = reference_objects(pair.data, "after")
        rows = list(saved.values())
        # Never present a partly filtered frame as a complete detection annotation.
        if len(rows) != len(pair.data.get("objects", [])):
            known = False
        origin = pair.data.get("annotation_source") or "saved_reference"
    size = pair.data["width"], pair.data["height"]
    _check_boxes(rows, size)
    return {"state": ("labeled" if rows else "confirmed_empty") if known else "unlabeled",
            "source": origin if known else None, "objects": rows if known else []}


def _engine_numeric(catalog, cid, sha, size):
    """A new engine receipt can veto an automatic label, never approve it alone."""
    from . import cs2_page_audit, frame_annotations
    report = frame_annotations.status(catalog, cid, sha, published=True)
    if report.get("status") == "not_started":
        return None  # Archived examples can have independent evidence only.
    if report.get("status") not in ("ready", "partial"):
        return set()  # In progress or stale policy. Don't use an older decision.
    ocr = report.get("ocr") or {}
    if "data_engine" not in ocr:
        return None
    if ((report.get("case_id"), report.get("image_sha256"), report.get("image_size")) != (cid, sha, size)
            or not isinstance(ocr["data_engine"], dict) or not isinstance(ocr.get("numeric_checks"), list)):
        return set()
    approved, rejected = set(), set()
    for check in ocr["numeric_checks"]:
        if not isinstance(check, dict) or not isinstance(check.get("claim"), list):
            return set()
        target = approved if check.get("status") == "supported" else rejected
        target.add(cs2_page_audit.fingerprint(check["claim"]))
    return approved - rejected


def _ocr(catalog, pair, sha, review):
    cid = pair.data["id"]
    size = [pair.data["width"], pair.data["height"]]
    if review:
        fields = [r["value"] for r in review["labels"] if r["kind"] == "hud" and r["action"] != "delete"]
        method = "human_review"
    else:
        try:
            reader = hud_annotations.report_for(catalog, cid)
        except FileNotFoundError:
            raise ValueError("当前图像还没有 HUD 读数。") from None
        if (reader.get("image_sha256") != sha or reader.get("case_id") != cid or reader.get("image_size") != size):
            raise ValueError("HUD 读数与当前图像不一致。")
        judge = _receipt(catalog, cid, sha, "hud")
        if judge and judge.get("hud_sha256") == perception._hud_signature(reader):
            _check_receipt(judge, sha, perception._hud_signature(reader))
            fields = accepted_fields(reader, judge)
            method = "independent_visual_review"
        else:
            fields = []
            claims = []
            if any(f.get("binding_status") == "supported" for f in reader["fields"]):
                claims = pixel_labels.anchored(catalog, {**pair.data, "after_sha256": sha, "hud_readings": reader},
                                               read_pixels=False)
            matched = {(c.get("field"), c.get("owner"), tuple(c["bbox_xyxy"]), c.get("observed_text")) for c in claims
                       if c["status"] == "matched" and c.get("source") == "hud_reading"}
            for f in reader["fields"]:
                cue = f.get("bbox_evidence") or {}
                if (reader.get("source") != "dataset_import" and f.get("bbox_source") == "local_ocr" and cue.get("method") == "caption_alignment"
                        and cue.get("caption") and _box_ok(cue.get("caption_bbox_xyxy"), size)):
                    fields.append({**f, "verification": "local_ocr_caption_alignment"})
                elif (f.get("binding_status") == "supported" and f.get("binding_cue")
                      and (f["key"], f.get("owner"), tuple(f.get("bbox_xyxy") or []), f.get("raw_text")) in matched):
                    fields.append({**f, "verification": "bound_crop_readback"})
            method = "local_ocr_caption_alignment"
    valid = []
    excluded = set()
    allowed_numeric = None
    if not review:
        from . import cs2_page_audit
        page_audit = cs2_page_audit.saved(catalog, pair.data)
        if page_audit:
            excluded = {cs2_page_audit.fingerprint(c["claim"]) for c in page_audit["numeric_checks"]
                        if c["status"] != "supported"}
        generation = pair.data.get("generation") or {}
        plan = generation.get("page_plan") or {}
        if (plan.get("game") == "cs2" and plan.get("page_subtype")
                and (generation.get("reference_selection") or {}).get("policy") == "auto"):
            allowed_numeric = {cs2_page_audit.fingerprint(c["claim"]) for c in (page_audit or {}).get("numeric_checks", [])
                               if c["status"] == "supported"}
        if pair.data.get("after_sha256") and cs2_page_audit.numeric_rows(fields, size):
            engine = _engine_numeric(catalog, cid, sha, size)
            if engine is not None:
                allowed_numeric = engine if allowed_numeric is None else allowed_numeric & engine
    for field in fields:
        if excluded and cs2_page_audit.fingerprint(cs2_page_audit.claim(field)) in excluded:
            continue
        if (allowed_numeric is not None and cs2_page_audit.numeric_rows([field],size) and
                cs2_page_audit.fingerprint(cs2_page_audit.claim(field)) not in allowed_numeric):
            continue
        if (field.get("status") != "observed" or field.get("evidence_type") != "text"
                or field.get("binding_status") in {"needs_review", "rejected"}
                or not field.get("raw_text") or field.get("value") is None
                or not _box_ok(field.get("bbox_xyxy"), size)):
            continue
        human_review._check_hud(field, size)
        control = (field.get("bbox_evidence") or {}).get("caption") or field.get("label") or field["key"]
        verification = field.get("verification", method) if method == "local_ocr_caption_alignment" else method
        valid.append({**field, "control": control, "verification": verification})
    # A single physical text box must not supervise conflicting meanings.
    boxes = Counter(tuple(f["bbox_xyxy"]) for f in valid)
    valid = [f for f in valid if boxes[tuple(f["bbox_xyxy"])] == 1]
    if not valid:
        raise ValueError("没有同时核对文字、位置与归属的字段。可在人工审核中核对并保存。")
    return valid


class DenseReviewNeeded(ValueError):
    def __init__(self, message, view):
        super().__init__(message)
        self.view = view


def _dense_context(catalog, pair, purpose):
    if purpose not in {"depth", "segmentation"}:
        raise ValueError("请选择分割或深度用途。")
    cid = pair.data["id"]
    sha = pair.data.get("after_sha256") or digest(pair.asset("after").read_bytes())
    try:
        manifest = json.loads(perception.artifact(catalog, cid, sha, "manifest.json"))
    except FileNotFoundError:
        raise ValueError("尚无当前图像的感知数据包。") from None
    if manifest.get("case_id") != cid or manifest.get("after_sha256") != sha:
        raise ValueError("感知包绑定的成图不一致。")
    kind = "depth" if purpose == "depth" else "semantic"
    state = manifest.get("modalities", {}).get(kind, {}).get("status")
    if state == "not_applicable":
        raise ValueError("当前页面不适用此类场景标注。")
    if state != "available":
        raise ValueError("该模态缺少可用的训练数据。")
    signature = digest(json_bytes(manifest))
    path = _receipt_path(catalog, cid, sha, f"human-{kind}-{signature}")
    saved = json.loads(path.read_bytes()) if path.is_file() else {}
    if saved and (saved.get("case_id") != cid or saved.get("purpose") != purpose
                  or saved.get("image_sha256") != sha or saved.get("manifest_sha256") != signature
                  or saved.get("preview_sha256") != manifest["files"].get(kind + "-preview.png")
                  or type(saved.get("approved")) is not bool or saved.get("source") != "human_visual_review"):
        raise ValueError("感知复核记录与当前图像版本不一致。")
    revision = saved.get("revision", 0)
    token = digest(json_bytes([cid, sha, purpose, signature, revision]))
    view = {"purpose": purpose, "image_sha256": sha, "token": token, "approved": saved.get("approved"),
            "preview_url": f"/api/training/dense-preview/{cid}/{purpose}/{token}.png"}
    if kind == "semantic":
        details = perception.artifact(catalog, cid, sha, "labels.json")
        if digest(details) != manifest["files"].get("labels.json"):
            raise ValueError("分割类别表与清单不匹配。")
        view["legend"] = list(json.loads(details)["semantic_classes"].values())
    return sha, kind, manifest, path, saved, view


def dense_preview(catalog, cid, purpose, token):
    sha, kind, manifest, _, _, view = _dense_context(catalog, catalog.get(cid), purpose)
    if token != view["token"]:
        raise RevisionConflict("感知图或审核状态已更新，请重新预检。")
    name = kind + "-preview.png"
    raw = perception.artifact(catalog, cid, sha, name)
    if digest(raw) != manifest["files"].get(name):
        raise RevisionConflict("预览与待审核的数据不一致。")
    return raw


def save_dense_review(catalog, params):
    if (params.keys() != {"case_id", "purpose", "token", "approved"} or type(params["approved"]) is not bool
            or not isinstance(params["token"], str)):
        raise ValueError("请对当前分割图或深度图提交明确的审核结果。")
    pair = catalog.get(params["case_id"])
    _review(catalog, pair)
    folder = _receipt_path(catalog, pair.data["id"], pair.data["after_sha256"], "dense").parent
    folder.mkdir(parents=True, exist_ok=True)
    with _render_lock(folder / "human-dense.lock"):
        sha, kind, manifest, path, saved, view = _dense_context(catalog, pair, params["purpose"])
        if view["token"] != params["token"]:
            raise RevisionConflict("图像、感知数据或审核已变化，请重新预检。")
        name = kind + "-preview.png"
        if digest(perception.artifact(catalog, pair.data["id"], sha, name)) != manifest["files"].get(name):
            raise RevisionConflict("预览与待审核的数据不一致。")
        result = {"case_id": pair.data["id"], "purpose": params["purpose"], "image_sha256": sha,
                  "manifest_sha256": digest(json_bytes(manifest)), "preview_sha256": manifest["files"][kind+"-preview.png"],
                  "approved": params["approved"], "source": "human_visual_review", "revision": saved.get("revision",0)+1}
        write_json(path, result)
        return result


def _dense(catalog, pair, sha, purpose):
    cid = pair.data["id"]
    _, kind, manifest, _, saved, view = _dense_context(catalog, pair, purpose)
    filename = "depth.npy" if kind == "depth" else "semantic.png"
    record = _receipt(catalog, cid, sha, "dense")
    if saved.get("approved") is False:
        raise DenseReviewNeeded("人工复核未通过。", view)
    if record is None and not saved:
        raise DenseReviewNeeded("请对照成图核对该模态。", view)
    bundle = perception.artifact(catalog, cid, sha, "perception.zip")
    with ZipFile(BytesIO(bundle)) as z:
        if json.loads(z.read("manifest.json")) != manifest:
            raise RevisionConflict("打包期间感知数据发生变化。")
        if (len(z.namelist()) != len(set(z.namelist()))
                or manifest["files"].get("rgb.png", sha) != sha
                or ("rgb.png" in manifest["files"] and digest(z.read("rgb.png")) != sha)):
            raise ValueError("感知包 RGB 摘要不匹配或存在重复文件。")
        if manifest["modalities"][kind]["status"] != "available" or filename not in manifest["files"]:
            raise ValueError("该模态缺少可用的训练数据。")
        if record and (record.get("image_sha256"), record.get("hud_sha256"), record.get("perception_zip_sha256")) != (
                sha, manifest.get("hud_readings_sha256"), digest(bundle)):
            # A receipt for an older mask cannot either approve or veto this new mask.
            record = None
            if not saved:
                raise DenseReviewNeeded("已有复核属于旧版感知图，请对照当前成图重新核对。", view)
        if record:
            _check_receipt(record, sha, manifest.get("hud_readings_sha256"), bundle)
            check = record.get("checks", {}).get(kind, {})
            if check.get("pass") is not True or not check.get("reason"):
                raise ValueError("该模态未通过复核。 " + str(check.get("reason") or "缺少复核结论。"))
            check = {**check, "model": record["model"], "source": "independent_visual_review"}
        else:
            check = {"pass": True, **saved}
        assets = {}
        for name in (filename, "world-valid.png", "labels.json"):
            raw = z.read(name)
            if digest(raw) != manifest["files"].get(name):
                raise ValueError("感知数据摘要不一致。")
            assets[name] = raw
        details = json.loads(assets.pop("labels.json"))
        if details.get("case_id", cid) != cid or details.get("image_sha256", sha) != sha:
            raise ValueError("感知标签引用了其他版本的成图。")
    labels = {"kind": kind, "model": manifest["models"].get(purpose), "review": check,
              "metadata": manifest["depth" if purpose == "depth" else "segmentation"]}
    if kind == "semantic":
        labels["semantic_classes"] = details["semantic_classes"]
    _verify_dense(purpose, labels, assets, (pair.data["height"], pair.data["width"]))
    return labels, assets, None if record else view


def _pixel_tags(labels, assets):
    """Use the displayed pixels, including dimensions, independently of file encoding."""
    tags = set()
    for frame in (labels, labels.get("before")):
        if frame:
            (width, height), key = visible_image_key(BytesIO(assets[frame["image"]]))
            tags.add(f"pixels:{width}x{height}:{key}")
    return tags


def _lineage(catalog, pair, sha, labels, assets):
    data = pair.data
    # Keep byte hashes for version checks and existing registry pins. A re-encoded
    # image or an edit of the same visible source must also share its split.
    tags = {"rgb:" + sha, *_pixel_tags(labels, assets)}
    if scene := data.get("scene_group"):
        tags.add("group:" + scene)
    parent = data.get("parent_case_id")
    seen = {data["id"]}
    while parent:
        if parent in seen:
            raise ValueError("图像版本关系存在循环。")
        seen.add(parent)
        tags.add("case:" + parent)
        try:
            ancestor = catalog.get(parent).data
        except (KeyError, FileNotFoundError):
            break  # Imported data may reference an external source.
        if ancestor.get("after_sha256"):
            tags.add("rgb:" + ancestor["after_sha256"])
        parent = ancestor.get("parent_case_id")
    tags.add("case:" + data["id"])
    origin = data.get("generation") or data.get("generation_origin") or {}
    for value in ((origin.get("reference") or {}).get("sha256"), origin.get("image_sha256"),
                  labels.get("before", {}).get("image_sha256"), labels.get("before", {}).get("parent_sha256")):
        if value:
            tags.add("rgb:" + value)
    if origin.get("prompt"):
        tags.add("prompt:" + digest(" ".join(origin["prompt"].split()).casefold().encode()))
    for source in (data.get("source_url"), (origin.get("reference") or {}).get("source_url")):
        if source:
            tags.add("source:" + source)
    return sorted(tags)


def _sample(catalog, pair, purpose, *, require_approved=False):
    cid = pair.data["id"]
    review = _review(catalog, pair)
    frame, sha, filename, size = _frame(pair, "after")
    if require_approved and (not review or review["after_sha256"] != sha):
        raise ValueError("此图尚未通过人工审核。")
    labels = {"case_id": cid, "image_sha256": sha, "image": filename, "image_size": size,
              "coordinate_system": "absolute_pixels_xyxy_half_open", "image_orientation": "exif_display"}
    if review:
        labels["review_revision"] = review["revision"]
    assets = {filename: frame}
    from . import acceptance, frame_annotations, harness_policy
    plan = pair.data.get("acceptance_plan") or (pair.data.get("generation") or {}).get("acceptance_plan")
    if harness_policy.enabled() and plan:
        result = frame_annotations.status(catalog, cid, sha)
        audit = acceptance.attach(catalog, pair, result).get("acceptance")
        if audit:
            labels["acceptance"] = audit
        if not review:
            # An incomplete annotation job must never hide an existing image rejection.
            if (audit and audit["route"] == "image") or public_reviews(catalog, pair.data).get("review_status") == "fail":
                raise ValueError("画面验收未通过，请检查成图或完成人工审核。")
            field_kind = {"hud_ocr":"hud", "detection":"count"}.get(purpose)
            if field_kind and any(item["kind"] == field_kind for item in plan["items"]):
                if not audit or any(c["kind"] == field_kind and c["annotation"] != "pass"
                                    for c in audit["checks"]):
                    raise ValueError("本次训练用途的标签未通过逐项验收，请复核对应字段。")
    review_view = None
    if purpose == "edit_pairs":
        extra, images = _edit(catalog, pair, frame, sha, filename, review, require_approved=require_approved)
        labels.update(extra)
        assets.update(images)
    elif purpose == "detection":
        labels.update(_objects(pair, review))
        if labels["state"] == "unlabeled":
            raise ValueError("当前图像没有已核对的对象框或确认的空标注。")
    elif purpose == "hud_ocr":
        labels["fields"] = _ocr(catalog, pair, sha, review)
    else:
        extra, images, review_view = _dense(catalog, pair, sha, purpose)
        labels.update(extra)
        assets.update(images)
    assets["annotations.json"] = json_bytes(labels)
    sample = {"case_id": cid, "image_sha256": sha, "lineage": _lineage(catalog, pair, sha, labels, assets),
              "files": {k: digest(v) for k, v in assets.items()}}
    return sample, labels, assets, review_view


def _selection(catalog, params, exporting):
    allowed = {"purpose", "scope", "case_ids", "require_approved"} | ({"preflight_id"} if exporting else set())
    if type(params.get("require_approved", False)) is not bool:
        raise ValueError("仅导出已审核样本选项须为布尔值。")
    if params.keys() - allowed or params.get("purpose") not in PURPOSES:
        raise ValueError("请选择有效的训练用途。")
    scope = params.get("scope", "selected")
    if scope == "pack" and "case_ids" not in params:
        return sorted(catalog.entries())
    ids = params.get("case_ids")
    if (scope != "selected" or not isinstance(ids, list) or not ids
            or not all(isinstance(cid, str) and re.fullmatch(r"[\w-]{1,128}", cid, re.ASCII) for cid in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("请选择当前图像、任务版本或数据包。")
    return sorted(ids)


def _member(archive, name, raw):
    # Identical evidence and selection yield the same downloadable bytes.
    archive.writestr(ZipInfo(name, (1980, 1, 1, 0, 0, 0)), raw, compress_type=ZIP_DEFLATED, compresslevel=1)


def _volumes(rows, samples):
    """Keep each family together where possible. Never split an individual sample."""
    sizes = {r["case_id"]: r["asset_bytes"] for r in rows if r["eligible"]}
    families = {}
    for sample in samples:
        families.setdefault(sample["lineage_group"], []).append(sample["case_id"])
    plan, volumes = {}, []
    for group in families.values():
        family_size = sum(sizes[cid] for cid in group)
        start_new = family_size <= MAX_EXPORT_BYTES
        for cid in group:
            needed = family_size if start_new else sizes[cid]
            if not volumes or volumes[-1]["asset_bytes"] + needed > MAX_EXPORT_BYTES:
                volumes.append({"number": len(volumes) + 1, "asset_bytes": 0, "count": 0})
            start_new = False
            plan[cid] = len(volumes)
            volumes[-1]["asset_bytes"] += sizes[cid]
            volumes[-1]["count"] += 1
    return plan, volumes


def _evaluate(catalog, params, exporting=False, checkpoint=None):
    ids = _selection(catalog, params, exporting)
    purpose = params["purpose"]
    rows, samples = [], []
    total_bytes = 0
    for cid in ids:
        if checkpoint:
            checkpoint()
        row = {"case_id": cid, "eligible": False, "reasons": [], "field_count": 0, "object_count": 0}
        rows.append(row)
        try:
            pair = catalog.get(cid)
            sample, labels, assets, review_view = _sample(
                catalog, pair, purpose, require_approved=params.get("require_approved", False))
        except DenseReviewNeeded as exc:
            row.update(reasons=[str(exc)], dense_review=exc.view)
            continue
        except KeyError:
            row["reasons"] = ["案例、父版本或所需标注附件缺失。"]
            continue
        except (AttributeError, TypeError, IndexError, EOFError, OverflowError):
            row["reasons"] = ["该版本的标注或附件格式无效。"]
            continue
        except (ValueError, OSError, BadZipFile) as exc:
            row["reasons"] = [str(exc)]
            continue
        row["asset_bytes"] = sum(map(len, assets.values()))
        if row["asset_bytes"] > MAX_EXPORT_BYTES:
            row["reasons"] = ["单个样本超过每卷素材上限，请缩小此样本后重新预检。"]
            continue
        total_bytes += row["asset_bytes"]
        samples.append(sample)
        row.update(eligible=True, image_sha256=sample["image_sha256"], label_digest=sample["files"]["annotations.json"])
        if review_view:
            row["dense_review"] = review_view
        if "fields" in labels:
            fields = [{k: f.get(k) for k in ("key", "owner", "control", "raw_text", "bbox_xyxy", "verification")}
                      for f in labels["fields"]]
            row.update(field_count=len(fields), fields=fields)
        if "state" in labels:
            row.update(object_count=len(labels["objects"]), object_state=labels["state"])
        if "before" in labels:
            row.update(before_case_id=labels["before"]["parent_case_id"], before_sha256=labels["before"]["image_sha256"],
                       before_object_state=labels["before"]["state"], after_object_state=labels["after"]["state"],
                       object_count=len(labels["after"]["objects"]), instruction=labels["instruction"],
                       visual_status=labels["visual_status"])
    registry = split_registry.plan(catalog, samples)
    assignment, volumes = _volumes(rows, samples)
    by_id = {s["case_id"]: s for s in samples}
    for row in rows:
        if sample := by_id.get(row["case_id"]):
            row.update(split=sample["split"], lineage_group=sample["lineage_group"],
                       volume=assignment[row["case_id"]])
    pack = catalog.dataset.name if catalog.root_catalog else "base"
    report = {"purpose": purpose, "pack": pack, "total": len(ids), "accepted": len(samples),
              "excluded": len(ids) - len(samples), "rows": rows, "volumes": volumes,
              "asset_bytes": total_bytes, "volume_limit": MAX_EXPORT_BYTES}
    if params.get("require_approved"):
        report["require_approved"] = True
    report["preflight_id"] = digest(json_bytes([SCHEMA, 1, report, samples]))
    report["registry"] = registry  # A successful replay must not change the preflight ID.
    return report, samples


def preflight(catalog, params):
    return _evaluate(catalog, params)[0]


def checked_plan(catalog, params, checkpoint=None):
    token = params.get("preflight_id")
    if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{64}", token):
        raise ValueError("请先运行导出预检。")
    report, samples = _evaluate(catalog, params, exporting=True, checkpoint=checkpoint)
    if report["preflight_id"] != token:
        raise RevisionConflict("图像、划分、审核或标注已变化，请重新预检。")
    if not samples:
        raise ValueError("没有满足此用途的样本。")
    return report, samples


def volume_manifest(report, samples, number):
    members = {r["case_id"] for r in report["rows"] if r.get("volume") == number}
    return {"schema": SCHEMA, "schema_version": 1, "purpose": report["purpose"],
            "preflight_id": report["preflight_id"], "pack": report["pack"],
            **({"require_approved": True} if report.get("require_approved") else {}),
            "volume": number, "volume_count": len(report["volumes"]),
            "samples": [s for s in samples if s["case_id"] in members],
            "excluded": [r for r in report["rows"] if not r["eligible"]]}


def write_volume(catalog, destination, manifest, checkpoint=None):
    with ZipFile(destination, "w", compression=ZIP_DEFLATED, compresslevel=1) as archive:
        for expected in manifest["samples"]:
            if checkpoint:
                checkpoint()
            cid = expected["case_id"]
            current, _, assets, _ = _sample(catalog, catalog.get(cid), manifest["purpose"],
                                             require_approved=manifest.get("require_approved", False))
            if any(expected[k] != v for k, v in current.items()):
                raise RevisionConflict("预检后样本已变化，请重新预检。")
            for name, raw in assets.items():
                _member(archive, f"samples/{cid}/{name}", raw)
        _member(archive, "manifest.json", json_bytes(manifest))


def build(catalog, params):
    """Compatibility endpoint for clients expecting a single in-memory ZIP."""
    report, samples = checked_plan(catalog, params)
    if len(report["volumes"]) > 1:
        raise ValueError("所选训练数据需要分卷，请使用工作台后台导出。")
    out = BytesIO()
    write_volume(catalog, out, volume_manifest(report, samples, 1))
    raw = out.getvalue()
    verify_archive(raw)
    split_registry.publish(catalog, samples, report)
    return raw, f"training-{params['purpose']}-{report['preflight_id'][:12]}.zip"


def _read_image(raw):
    with Image.open(BytesIO(raw)) as im:
        im.load()
        return ImageOps.exif_transpose(im).copy()


def _verify_objects(record, size):
    objects, state = record["objects"], record["state"]
    if state not in {"labeled", "confirmed_empty", "unlabeled"} or (state == "labeled") != bool(objects):
        raise ValueError("对象标注状态与对象列表不一致。")
    _check_boxes(objects, size)


def _check_boxes(objects, size):
    for obj in objects:
        human_review._check_object(obj, *size)
    if (len({row["id"] for row in objects}) != len(objects)
            or len({(row["category"], tuple(row["bbox_xyxy"])) for row in objects}) != len(objects)):
        raise ValueError("对象 ID 或同类别边界框重复。")
    human_review._check_owners(objects)


def _depth_array(raw, shape):
    # Validate the header before allocating any memory based on the declared dimensions.
    stream = BytesIO(raw)
    if np.lib.format.read_magic(stream) != (1, 0):
        raise ValueError("深度数组版本无效。")
    declared, fortran, dtype = np.lib.format.read_array_header_1_0(stream)
    if (declared != shape or fortran or dtype != np.dtype("<f4")
            or len(raw) - stream.tell() != shape[0] * shape[1] * 4):
        raise ValueError("深度数组与 RGB 尺寸或类型不符。")
    return np.frombuffer(raw, dtype=dtype, offset=stream.tell()).reshape(shape)


def _verify_dense(purpose, labels, files, shape):
    valid = np.asarray(_read_image(files["world-valid.png"]))
    if valid.shape != shape or not np.isin(valid, (0,255)).all() or not valid.any():
        raise ValueError("有效场景掩膜的尺寸或像素值无效。")
    world = valid > 0
    if purpose == "depth":
        values = _depth_array(files["depth.npy"], shape)
        visible = values[world]
        if (labels["metadata"].get("unit") != "relative" or not visible.any()
                or not np.isfinite(visible).all() or not np.isnan(values[~world]).all()):
            raise ValueError("相对深度数据无效。")
        return visible
    else:
        sem = np.asarray(_read_image(files["semantic.png"]))
        if (sem.shape != shape or sem.dtype != np.uint16 or not sem[world].any() or sem[~world].any()
                or set(str(v) for v in np.unique(sem) if v) != set(labels["semantic_classes"])
                or any(not isinstance(c.get("name"), str) or not c["name"].strip()
                       for c in labels["semantic_classes"].values())):
            raise ValueError("语义分割像素与类别表不一致。")
        return sem


def verify_archive(raw):
    """Read the exported pixel data and labels for every sample exactly as a consumer would."""
    try:
        return _read_archive(raw)
    except (AttributeError, BadZipFile, KeyError, TypeError, IndexError, EOFError, OSError, OverflowError) as exc:
        raise ValueError("训练包内容不完整或格式无效。") from exc


def _read_archive(raw):
    counts = {"samples": 0, "pairs": 0, "fields": 0, "objects": 0}
    with ZipFile(BytesIO(raw) if isinstance(raw, (bytes, bytearray, memoryview)) else raw) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        purpose = manifest["purpose"]
        if manifest["schema"] != SCHEMA or manifest["schema_version"] != 1 or purpose not in PURPOSES:
            raise ValueError("训练包格式无效。")
        expected = {"manifest.json"}
        for item in manifest["samples"]:
            cid = item["case_id"]
            if (not re.fullmatch(r"[\w-]{1,128}", cid, re.ASCII)
                    or any(not re.fullmatch(r"[\w-]+[.](?:json|png|jpg|webp|npy)", n, re.ASCII)
                           for n in item["files"])):
                raise ValueError("训练包文件名无效。")
            expected.update(f"samples/{cid}/{name}" for name in item["files"])
        if (not manifest["samples"] or set(archive.namelist()) != expected or len(archive.namelist()) != len(expected)
                or sum(i.file_size for i in archive.infolist() if i.filename != "manifest.json") > MAX_EXPORT_BYTES):
            raise ValueError("训练包包含重复、缺失、超限或未登记的文件。")
        by_case = {s["case_id"]: s for s in manifest["samples"]}
        if purpose == "edit_pairs":
            counts.update(before_objects=0, after_objects=0)
        splits, ids = {}, set()
        for sample in manifest["samples"]:
            cid = sample["case_id"]
            if cid in ids or sample["split"] not in {"train", "val", "test"} or not sample["lineage"]:
                raise ValueError("重复样本或数据划分无效。")
            ids.add(cid)
            for tag in [sample["lineage_group"], *sample["lineage"]]:
                if splits.setdefault(tag, sample["split"]) != sample["split"]:
                    raise ValueError("同源图像被分配到不同子集。")
            files = {n: archive.read(f"samples/{cid}/{n}") for n in sample["files"]}
            if any(digest(v) != sample["files"][n] for n, v in files.items()):
                raise ValueError("训练数据摘要不一致。")
            labels = json.loads(files["annotations.json"])
            if manifest.get("require_approved"):
                if type(labels.get("review_revision")) is not int or labels["review_revision"] < 1:
                    raise ValueError("训练样本缺少人工审核版本。")
                if purpose == "edit_pairs":
                    for side in (labels["before"], labels["after"]):
                        if (side.get("review_status") != "approved" or type(side.get("review_revision")) is not int
                                or side["review_revision"] < 1):
                            raise ValueError("编辑前后图均须通过人工审核。")
                    if (not labels["before"].get("parent_case_id")
                            or labels["after"]["review_revision"] != labels["review_revision"]):
                        raise ValueError("编辑前后图审核记录与图像版本不一致。")
            # Old releases have no pixel tags. Check real pixels across their
            # samples too, without modifying the archived manifest.
            pixels = _pixel_tags(labels, files)
            declared = {tag for tag in sample["lineage"] if tag.startswith("pixels:")}
            if declared and declared != pixels:
                raise ValueError("训练样本的显示像素与来源指纹不一致。")
            for tag in pixels:
                if splits.setdefault(tag, sample["split"]) != sample["split"]:
                    raise ValueError("相同显示像素被分配到不同子集。")
            img = files[labels["image"]]
            size = list(_read_image(img).size)
            if (labels["case_id"] != cid or labels["image_sha256"] != digest(img)
                    or labels["coordinate_system"] != "absolute_pixels_xyxy_half_open"
                    or labels["image_orientation"] != "exif_display"
                    or sample["image_sha256"] != digest(img) or labels["image_size"] != size):
                raise ValueError("训练标签未绑定到当前成图。")
            if purpose == "edit_pairs":
                if not labels["instruction"].strip():
                    raise ValueError("配对样本缺少指令。")
                for role in ("before", "after"):
                    side = labels[role]
                    pixels = files[side["image"]]
                    if side["image_sha256"] != digest(pixels) or list(_read_image(pixels).size) != side["image_size"]:
                        raise ValueError("配对的图片与标签不匹配。")
                    _verify_objects(side, side["image_size"])
                    counts[role + "_objects"] += len(side["objects"])
                source = labels["before"]
                parent = by_case.get(source.get("parent_case_id"))
                if parent and source.get("parent_frame") == "after" and (
                        parent["image_sha256"] != source["parent_sha256"] or parent["split"] != sample["split"]):
                    raise ValueError("前后图与包内父版本的关联不正确。")
                if (labels["after"]["image_sha256"] != sample["image_sha256"]
                        or labels["before"]["image_sha256"] == sample["image_sha256"]
                        or any(list(_read_image(files[n]).size) != labels["before"]["image_size"] for n in labels["masks"])):
                    raise ValueError("编辑前后图或掩膜不匹配。")
                counts["pairs"] += 1
                counts["objects"] += len(labels["after"]["objects"])
            elif purpose == "detection":
                _verify_objects(labels, size)
                if labels["state"] == "unlabeled":
                    raise ValueError("检测样本尚未核对。")
                counts["objects"] += len(labels["objects"])
            elif purpose == "hud_ocr":
                if (not labels["fields"]
                        or len({tuple(f["bbox_xyxy"]) for f in labels["fields"]}) != len(labels["fields"])):
                    raise ValueError("HUD 样本缺少字段或多个文本字段共用同一个框。")
                for f in labels["fields"]:
                    human_review._check_hud(f, size)
                    if (not _box_ok(f.get("bbox_xyxy"), size) or not f["control"] or not f["verification"]
                            or f["status"] != "observed" or f["evidence_type"] != "text" or not f["raw_text"]
                            or f.get("binding_status") in {"rejected", "needs_review"}):
                        raise ValueError("HUD 读数缺少定位或归属依据。")
                counts["fields"] += len(labels["fields"])
            else:
                _verify_dense(purpose, labels, files, tuple(size[::-1]))
            counts["samples"] += 1
    return counts


def _frame(pair, role):
    raw = pair.asset(role).read_bytes()
    sha = digest(raw)
    if pair.data.get(role + "_sha256", sha) != sha:
        raise ValueError("图像或附件字节与保存的版本不一致。")
    with Image.open(BytesIO(raw)) as im:
        suffix = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}.get(im.format)
        size = list(im.size)
        if im.getexif().get(274, 1) in (5, 6, 7, 8):
            size.reverse()
        # Header-only reads miss truncated pixels and can otherwise invalidate a whole batch at download.
        im.load()
    if not suffix or (role == "after" and size != [pair.data["width"], pair.data["height"]]):
        raise ValueError("当前图像的格式或显示尺寸不一致。")
    return raw, sha, role + suffix, size


def _edit(catalog, pair, after, sha, target, review, *, require_approved=False):
    data = pair.data
    if data.get("source_kind") in SINGLE_FRAME_KINDS or not str(data.get("instruction") or "").strip():
        raise ValueError("需要含输入图、编辑结果和指令的配对版本。")
    visual = public_reviews(catalog, data)
    visual_status = visual.get("review_status") or "unreviewed"
    if visual_status == "fail" and not review:
        raise ValueError("已有编辑质量复核判定失败，请先检查画面。")
    before, old_sha, source, size = _frame(pair, "before")
    if old_sha == sha or visible_image_key(BytesIO(before)) == visible_image_key(BytesIO(after)):
        raise ValueError("编辑前后的显示像素相同。")
    parent_id, parent_frame = data.get("parent_case_id"), data.get("parent_frame")
    before_labels = {"state": "unlabeled", "objects": [], "source": None}
    parent_sha = None
    parent_review = None
    if require_approved and not parent_id:
        raise ValueError("编辑前图缺少可核验的父版本，无法确认人工审核。")
    if parent_id or parent_frame:
        if not parent_id or parent_frame not in {"after", "before"}:
            raise ValueError("缺少有效的父版本或输入帧。")
        parent = catalog.get(parent_id)
        raw, parent_sha, _, _ = _frame(parent, parent_frame)
        if data.get("parent_image_sha256", parent_sha) != parent_sha:
            raise ValueError("输入图引用了过期的父版本。")
        if old_sha != parent_sha and visible_image_key(BytesIO(raw)) != visible_image_key(BytesIO(before)):
            raise ValueError("存档中的输入图与指定父版本像素不一致。")
        if require_approved:
            # Votes always cover a case's after pixels. A link to its before
            # frame is only evidence if both frames display the same pixels.
            parent_review = _review(catalog, parent)
            if not parent_review:
                raise ValueError("编辑前图尚未通过人工审核。")
            if parent_review["after_sha256"] != parent_sha:
                approved, approved_sha, _, _ = _frame(parent, "after")
                if (approved_sha != parent_review["after_sha256"]
                        or visible_image_key(BytesIO(approved)) != visible_image_key(BytesIO(before))):
                    raise ValueError("编辑前图与父版本已审核的画面不一致。")
            before_labels = _objects(parent, parent_review)
        elif parent_frame == "after" or parent.data.get("source_kind") in SINGLE_FRAME_KINDS:
            before_labels = _objects(parent, _review(catalog, parent))
    elif not data.get("before") or not data.get("after"):
        raise ValueError("缺少记录在同一案例的原始配对图像。")
    assets = {source: before}
    mask_names = []
    for role in ("mask", "alpha", "shadow"):
        if data.get(role):
            raw, _, name, mask_size = _frame(pair, role)
            if mask_size != size:
                raise ValueError("掩膜与编辑输入尺寸不匹配。")
            mask_names.append(name)
            assets[name] = raw
    labels = {"instruction": data["instruction"], "source_kind": data.get("source_kind"),
              "admission": "paired_pixels_instruction_and_frame_labels", "visual_status": visual_status,
              "visual_review_reasons": visual.get("review_reasons", []),
              "before": {**before_labels, "image": source, "image_sha256": old_sha, "image_size": size,
                         "parent_case_id": parent_id, "parent_frame": parent_frame, "parent_sha256": parent_sha},
              "after": {**_objects(pair, review), "image": target, "image_sha256": sha,
                        "image_size": [data["width"], data["height"]]}, "masks": mask_names}
    if require_approved:
        # The annotations digest pins both votes even if a re-review leaves all boxes unchanged.
        for role, vote in (("before", parent_review), ("after", review)):
            labels[role].update(review_revision=vote["revision"], review_status=vote["status"])
    return labels, assets
