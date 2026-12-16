"""Offline, read-only diagnostics for a single frame and its annotation ZIP.

This checks stored evidence, never starts inference or grants training approval.
Independent branches are isolated so a corrupt mask cannot invalidate valid OCR.
"""
import json
from io import BytesIO
from zipfile import BadZipFile, ZipFile

import numpy as np

from . import (
    annotation_targets,
    frame_annotations,
    hud_annotations,
    hud_reader,
    perception,
    perception_pages,
)
from . import training_export as training
from .catalog import SINGLE_FRAME_KINDS, RevisionConflict, digest, visible_image_key

_DATA_ERRORS = (AttributeError, BadZipFile, EOFError, IndexError, KeyError, OSError, OverflowError, TypeError, ValueError)
_DENSE = {"depth": "depth", "segmentation": "semantic", "instances": "instances"}


def _row(kind, status="passed", code="ok", count=None):
    result = {"kind": kind, "status": status, "code": code}
    if count is not None:
        result["count"] = count
    return result


def _check(kind, fn, *args):
    try:
        return fn(kind, *args)
    except RevisionConflict:
        return _row(kind, "failed", "stale")
    except FileNotFoundError:
        return _row(kind, "failed", "missing")
    except _DATA_ERRORS:
        return _row(kind, "failed", "invalid")


def _identity(row, cid, sha, size):
    if (row.get("case_id", cid) != cid or row.get("image_sha256", sha) != sha
            or row.get("image_size", size) != size):
        raise RevisionConflict("标注与图像版本不一致。")


def _boxes(kind, rows, size, *, text=None):
    if not isinstance(rows, list):
        return _row(kind, "failed", "invalid")
    seen = set()
    for row in rows:
        box = row.get("bbox_xyxy")
        value = row.get(text or "category")
        if not training._box_ok(box, size) or not isinstance(value, str) or not value.strip():
            return _row(kind, "failed", "invalid", len(rows))
        key = tuple(box) if text else (value, *box)
        if key in seen:
            return _row(kind, "failed", "duplicate", len(rows))
        seen.add(key)
    return _row(kind, count=len(rows))


def _labels(kind, report, cid, sha, size):
    errors = report.get("errors", {})
    if kind == "objects":
        targets = report.get("targets")
        discovery = report.get("discovery")
        discovered = (targets or {}).get("scope") == "discovery"
        if (discovery is not None or discovered) and not report.get("annotation_policy"):
            raise RevisionConflict("自动发现记录缺少标注规则。")
        players = report.get("players", {})
        _identity(players, cid, sha, size)
        checked = [o for o in players.get("objects", []) if o.get("status") == "supported"]
        result = _boxes(kind, checked, size)
        if result["status"] == "failed":
            return result
        if report.get("annotation_policy"):
            annotation_targets.validate_export(targets, report["annotation_policy"], cid, sha, size,
                                               discovery=discovery)
            if discovered and discovery.get("coordinate_system", frame_annotations.COORDINATES) != frame_annotations.COORDINATES:
                raise ValueError("自动发现坐标系与图像不一致。")
            if discovered and (discovery.get("error") or "discovery" in errors):
                return _row(kind, "failed", "incomplete", len(targets["objects"]))
            if targets["scope"] == "none" or (discovered and not targets["classes"] and not targets["review_reasons"]):
                return _row(kind, "skipped", "disabled")
            result = _boxes(kind, targets["objects"], size)
            uncertain = not targets["yolo_available"]
        else:
            uncertain = players.get("coverage") != "supported"
        if result["status"] != "failed":
            if not discovered and errors.keys() & {"players", "vehicles"}:
                return _row(kind, "failed", "incomplete", result["count"])
            if uncertain:
                return _row(kind, "review", "uncertain", result["count"])
        return result

    ocr = report.get("ocr", {})
    _identity(ocr, cid, sha, size)
    if kind == "ocr":
        result = _boxes(kind, ocr.get("words", []), size, text="text")
        incomplete = "words" in errors or ocr.get("word_status") == "partial"
        uncertain = bool(ocr.get("unresolved_words")) or any(
            (w.get("cross_view") or {}).get("status") == "conflict" for w in ocr.get("words", []))
    else:
        hud = ocr.get("hud") or {}
        _identity(hud, cid, sha, size)
        fields = ocr.get("verified_hud_numbers", [])
        result = _boxes(kind, fields, size, text="raw_text")
        if result["status"] == "failed":
            return result
        # Region readbacks can be literal strings with units. Do not coerce them
        # to numbers or require the richer manually reviewed HUD field schema.
        if any(not f.get("key") or f.get("status") != "observed"
               or f.get("binding_status") == "rejected" for f in fields):
            return _row(kind, "failed", "invalid", len(fields))
        for f in fields:
            if type(f.get("value")) in (int, float) and f.get("field_type") in {"number", "timer", "ratio"}:
                value = hud_reader.adaptive_value(f["field_type"], f["key"], f["raw_text"], f.get("unit"))
                if value is not None and value != f["value"]:
                    return _row(kind, "failed", "invalid", len(fields))
        observed = [f for f in hud.get("fields", []) if f.get("status") == "observed"]
        if any("bbox_xyxy" in f and not training._box_ok(f["bbox_xyxy"], size) for f in observed):
            return _row(kind, "failed", "invalid")
        incomplete = "ocr" in errors or bool(ocr.get("error"))
        uncertain = (any(c.get("status") != "supported" for c in ocr.get("numeric_checks", []))
                     or any(f.get("binding_status") == "needs_review" or f.get("value") is None for f in fields))
        if not fields and observed:
            return _row(kind, "review", "incomplete" if incomplete else "unverified", len(observed))
    if result["status"] == "failed":
        return result
    if incomplete or uncertain or not result["count"]:
        code = "incomplete" if incomplete else "uncertain" if uncertain else "empty"
        return _row(kind, "failed" if incomplete and not result["count"] else "review", code, result["count"])
    return result


def _annotated(catalog, pair, sha, size):
    cid = pair.data["id"]
    kinds = ("objects", "ocr", "hud")
    try:
        if not pair.data.get("after_sha256"):
            raise FileNotFoundError
        report = frame_annotations.status(catalog, cid, sha, published=True)
        state = report["status"]
        if state in ("ready", "partial") and report.get("image_size") != size:
            raise RevisionConflict
        _identity(report, cid, sha, size)
        if report.get("coordinate_system", frame_annotations.COORDINATES) != frame_annotations.COORDINATES:
            raise ValueError
    except FileNotFoundError:
        state = "not_started"
    except RevisionConflict:
        return [_row(k, "failed", "stale") for k in kinds]
    except _DATA_ERRORS:
        return [_row(k, "failed", "invalid") for k in kinds]
    if state in ("ready", "partial"):
        rows = [_check(k, _labels, report, cid, sha, size) for k in kinds]
        expected = (pair.data.get("generation") or {}).get("hud_expectations") or {}
        if rows[2]["code"] == "empty" and expected.get("mode") == "hidden":
            rows[2] = _row("hud", "skipped", "not_applicable")
        return rows
    if state == "failed":
        stale = "policy" in (report.get("errors") or {})
        return [_row(k, "failed", "stale" if stale else "incomplete") for k in kinds]
    rows = [_row(k, "review", "pending" if state == "processing" else "missing") for k in kinds]
    if state == "not_started":
        data = pair.data
        if data.get("has_object_reference", data.get("ground_truth")):
            rows[0] = _check("objects", _boxes, data.get("objects", []), size)
        try:
            reading = hud_annotations.report_for(catalog, cid)
        except FileNotFoundError:
            pass
        except _DATA_ERRORS:
            rows[2] = _row("hud", "failed", "invalid")
        else:
            rows[2] = _check("hud", _labels, {"ocr": {"hud": reading}}, cid, sha, size)
    return rows


def _member(archive, manifest, name):
    raw = archive.read(name)
    if digest(raw) != manifest["files"][name]:
        raise ValueError("感知文件摘要不符。")
    return raw


def _dense_check(kind, z, manifest, details, valid, shape):
    key = _DENSE[kind]
    name = "depth.npy" if key == "depth" else key + ".png"
    status = manifest.get("modalities", {}).get(key, {}).get("status")
    if status in {"not_applicable", "insufficient_evidence", "error"}:
        if name in manifest["files"]:
            return _row(kind, "failed", "invalid")
        if status == "not_applicable":
            return _row(kind, "skipped", "not_applicable")
        if status == "insufficient_evidence":
            return _row(kind, "review", "unverified")
        return _row(kind, "failed", "incomplete")
    if name not in manifest["files"]:
        return _row(kind, "failed", "missing")
    raw = _member(z, manifest, name)
    if key == "instances":
        ids = np.asarray(training._read_image(raw))
        world = np.asarray(training._read_image(valid))
        instances = details["instances"]
        if (ids.shape != shape or world.shape != shape or ids.dtype != np.uint16 or ids[world == 0].any()
                or len(instances) > 100 or len({obj["instance_id"] for obj in instances}) != len(instances)
                or set(np.unique(ids[ids > 0])) != {obj["instance_id"] for obj in instances}):
            return _row(kind, "failed", "invalid")
        for obj in instances:
            y, x = np.nonzero(ids == obj["instance_id"])
            if (obj["area"] != x.size or str(obj["category_id"]) not in details["semantic_classes"]
                    or obj["bbox_xyxy"] != [x.min(), y.min(), x.max() + 1, y.max() + 1]):
                return _row(kind, "failed", "invalid")
        if "supported-instances.png" in manifest["files"]:
            supported = np.asarray(training._read_image(_member(z, manifest, "supported-instances.png")))
            allowed = {r["id"] for r in details["instance_review"]["rows"] if r["status"] == "supported"}
            if (allowed != set(details["supported_instance_ids"]) or supported.dtype != np.uint16
                    or not allowed <= {o["instance_id"] for o in instances}
                    or not np.array_equal(supported, np.where(np.isin(ids, list(allowed)), ids, 0))):
                return _row(kind, "failed", "invalid")
        if "instance_review" in manifest.get("errors", {}):
            return _row(kind, "review", "unverified", len(instances))
        return _row(kind, count=len(instances))
    labels = {"metadata": manifest[kind], "semantic_classes": details.get("semantic_classes")}
    values = training._verify_dense(kind, labels, {name: raw, "world-valid.png": valid}, shape)
    if key == "depth":
        if values.max() == values.min():
            return _row(kind, "review", "flat")
        return _row(kind)
    return _row(kind, count=len(details["semantic_classes"]))


def _dense(catalog, pair, sha, size):
    cid = pair.data["id"]
    if not pair.data.get("after_sha256"):
        return [_row(k, "review", "missing") for k in _DENSE]
    try:
        state = perception.status(catalog, cid, sha)
        if state.get("stale"):
            return [_row(k, "failed", "stale") for k in _DENSE]
        if not state.get("download"):
            reading = hud_annotations.with_saved(catalog, pair.data, pair).get("hud_readings") or {}
            plan = perception_pages.effective_plan(pair.data, reading) or {}
            policies = plan.get("modalities", {})
            level = "failed" if state["status"] == "failed" else "review"
            code = {"processing": "pending", "failed": "incomplete"}.get(state["status"], "missing")
            return [_row(k, "skipped", "not_applicable") if policies.get(key) == "not_applicable"
                    else _row(k, level, code) for k, key in _DENSE.items()]
        bundle = perception.artifact(catalog, cid, sha, "perception.zip")
        with ZipFile(BytesIO(bundle)) as z:
            manifest = json.loads(z.read("manifest.json"))
            if (len(z.namelist()) != len(set(z.namelist())) or manifest["case_id"] != cid
                    or manifest["after_sha256"] != sha or manifest["files"]["rgb.png"] != sha
                    or [manifest["width"], manifest["height"]] != size):
                raise RevisionConflict
            _member(z, manifest, "rgb.png")
            details = json.loads(_member(z, manifest, "labels.json"))
            _identity(details, cid, sha, size)
            hud = np.asarray(training._read_image(_member(z, manifest, "hud-mask.png")))
            shape = tuple(reversed(size))
            if hud.shape != shape or not np.isin(hud, (0, 255)).all():
                raise ValueError
            if "modalities" in manifest:
                valid = _member(z, manifest, "world-valid.png")
                world = np.asarray(training._read_image(valid))
                if world.shape != shape or np.any((world != 0) & (hud != 0)):
                    raise ValueError
            else:
                valid = perception._png(255 - hud)
            return [_check(k, _dense_check, z, manifest, details, valid, shape) for k in _DENSE]
    except RevisionConflict:
        return [_row(k, "failed", "stale") for k in _DENSE]
    except _DATA_ERRORS:
        return [_row(k, "failed", "invalid") for k in _DENSE]


def _pair(kind, catalog, pair, sha):
    data = pair.data
    if data.get("source_kind") in SINGLE_FRAME_KINDS or data.get("before") == data.get("after"):
        return _row(kind, "skipped", "not_applicable")
    before, before_sha, _, _ = training._frame(pair, "before")
    if parent_id := data.get("parent_case_id"):
        parent = catalog.get(parent_id)
        role = data.get("parent_frame")
        if role not in ("before", "after"):
            return _row(kind, "failed", "invalid")
        source, parent_sha, _, _ = training._frame(parent, role)
        if (data.get("parent_image_sha256", parent_sha) != parent_sha
                or (parent_sha != before_sha and visible_image_key(BytesIO(before)) != visible_image_key(BytesIO(source)))):
            return _row(kind, "failed", "stale")
    if not str(data.get("instruction") or "").strip() or before_sha == sha:
        return _row(kind, "review", "unverified")
    return _row(kind)


def inspect_case(catalog, cid):
    """Return localized-by-client codes only. Never expose prompts, paths or provider diagnostics."""
    pair = catalog.get(cid)
    result = {"case_id": cid, "image_sha256": pair.data.get("after_sha256"), "status": "failed"}
    try:
        _, sha, _, size = training._frame(pair, "after")
    except _DATA_ERRORS:
        result["checks"] = [_row("rgb", "failed", "invalid")]
        return result
    result["image_sha256"] = sha
    checks = [_row("rgb") if pair.data.get("after_sha256") else _row("rgb", "review", "unverified")]
    checks.extend(_annotated(catalog, pair, sha, size))
    checks.extend(_dense(catalog, pair, sha, size))
    checks.append(_check("edit_pairs", _pair, catalog, pair, sha))
    states = {check["status"] for check in checks}
    result["checks"] = checks
    result["status"] = "failed" if "failed" in states else "review" if "review" in states else "passed"
    return result


def _check_yolo(z, folder, enabled, classes, objects, size, *, single=False):
    names, labels = folder + "/classes.txt", folder + "/labels/image.txt"
    if not enabled:
        if names in z.namelist() or labels in z.namelist():
            raise ValueError("未验收的目标不应包含 YOLO 训练文件。")
        return
    if z.read(names).decode().splitlines() != classes:
        raise ValueError("YOLO 类别表不一致。")
    lines = [line.split() for line in z.read(labels).decode().splitlines() if line.strip()]
    if len(lines) != len(objects):
        raise ValueError("YOLO 框数与已验收目标不一致。")
    w, h = size
    for fields, obj in zip(lines, objects, strict=True):
        idx, x, y, bw, bh = fields
        x, y, bw, bh = float(x) * w, float(y) * h, float(bw) * w / 2, float(bh) * h / 2
        if (int(idx) != (0 if single else classes.index(obj["category"]))
                or not np.allclose([x-bw, y-bh, x+bw, y+bh], obj["bbox_xyxy"], rtol=0, atol=0.25)):
            raise ValueError("YOLO 归一化坐标或类别与像素框不一致。")


def verify_frame_archive(raw):
    """Read an automatic annotation ZIP back, including its optional perception ZIP."""
    try:
        with ZipFile(BytesIO(raw)) as z:
            if len(z.namelist()) != len(set(z.namelist())):
                raise ValueError("自动标注包存在重复文件。")
            record = json.loads(z.read("manifest.json"))
            cid, sha, size = record["case_id"], record["image_sha256"], record["image_size"]
            rgb = z.read("image.png")
            if (digest(rgb) != sha or list(training._read_image(rgb).size) != size
                    or record["coordinate_system"] != frame_annotations.COORDINATES):
                raise RevisionConflict("自动标注与成图不匹配。")
            if "discovery" in record or "discovery.json" in z.namelist():
                if (record.get("discovery") != "discovery.json" or "discovery.json" not in z.namelist()
                        or record.get("targets") != "targets.json" or "targets.json" not in z.namelist()
                        or record.get("yolo_available") or record.get("people_yolo_available")):
                    raise ValueError("自动发现附件或导出范围与清单不一致。")
            for key in ("ocr", "players", "targets", "vehicles", "discovery"):
                name = key + ".json"
                if key in ("ocr", "players") or name in z.namelist():
                    record[key] = json.loads(z.read(name))
            for kind in ("objects", "ocr", "hud"):
                item = _labels(kind, record, cid, sha, size)
                # Partial jobs can still export their working branches and diagnostics.
                if item["status"] == "failed" and item["code"] != "incomplete":
                    raise ValueError("自动标注中有无效或重复的内容，请复核该图像版本。")
            supported = [o for o in record["players"].get("objects", []) if o["status"] == "supported"]
            people = [o for o in supported if o["category"] in frame_annotations.people_plan.CATEGORIES]
            players = [o for o in supported if o["category"] == "player"]
            _check_yolo(z, "yolo", record["yolo_available"], ["player"], players, size, single=True)
            _check_yolo(z, "people_yolo", record.get("people_yolo_available"), ["person"], people, size, single=True)
            targets = record.get("targets") or {}
            if (targets and (targets["classes"] != record["target_classes"]
                             or len(targets["objects"]) != record["target_count"]
                             or targets["yolo_available"] != record["target_yolo_available"])):
                raise ValueError("目标标注与清单不一致。")
            _check_yolo(z, "targets_yolo", record.get("target_yolo_available"),
                        targets.get("classes"), targets.get("objects"), size)
            if "perception" in record:
                with ZipFile(BytesIO(z.read("perception.zip"))) as nested:
                    manifest = json.loads(nested.read("manifest.json"))
                    if (manifest["case_id"] != cid or manifest["after_sha256"] != sha
                            or len(nested.namelist()) != len(set(nested.namelist()))):
                        raise RevisionConflict("感知包与标注图像不匹配。")
                    perception.import_frame(nested, manifest)
            result = {"case_id": cid, "image_sha256": sha, "words": len(record["ocr"].get("words", [])),
                      "players": len(players), "perception": "perception" in record}
            if "discovery" in record:
                result.update(discovered_objects=len(targets["objects"]),
                              discovered_texts=sum(t["status"] == "supported" for t in record["discovery"]["texts"]))
            return result
    except (AttributeError, BadZipFile, EOFError, IndexError, KeyError, OSError, OverflowError, TypeError) as exc:
        raise ValueError("自动标注包缺少附件或数据格式无效。") from exc
