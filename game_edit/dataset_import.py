"""Reopen workbench exports as isolated, atomically published local datasets."""

import json
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from PIL import Image

from .catalog import MAX_PIXELS, _validate_case_id, digest
from .human_review import _HUD_KEY, _check_hud, _check_object, _check_owners, _text
from .images import publish_bytes
from .workflow import write_json

MAX_ARCHIVE = 256 * 1024**2


def _json_member(z, name):
    if z.getinfo(name).file_size > 8 * 1024**2:
        raise ValueError("标注清单超过 8 MiB。")
    data = json.loads(z.read(name))
    json.dumps(data, allow_nan=False)
    if not isinstance(data, dict):
        raise TypeError("标注清单需要 JSON 对象。")
    return data


def _specs(z, manifest):
    if (
        manifest.get("schema_version") != 1
        or manifest.get("coordinate_system") != "absolute_pixels_xyxy_half_open"
        or manifest.get("image_orientation") != "exif_display"
    ):
        raise ValueError("数据版本或坐标系不受支持。")
    if manifest["schema"] == "framelab.frame-annotations":
        img = manifest["image"]
        hud = None
        if "hud_readings_file" in manifest:
            hud = _json_member(z, manifest["hud_readings_file"])
            if (
                hud["case_id"] != manifest["case_id"]
                or hud["image_sha256"] != img["sha256"]
                or hud["image_size"] != [img["width"], img["height"]]
            ):
                raise ValueError("HUD 记录与成图不符。")
        yield (
            manifest["case_id"],
            img["file_name"],
            img["width"],
            img["height"],
            img["sha256"],
            manifest,
            hud,
            manifest["has_object_reference"],
            manifest.get("provenance", {}),
        )
    elif manifest["schema"] == "razerimagelab.reviewed-dataset":
        samples = manifest["samples"]
        if not isinstance(samples, list) or not 1 <= len(samples) <= 1024:
            raise ValueError("数据包需要 1–1024 个样本。")
        for s in samples:
            labels = _json_member(z, s["annotations"])
            if (
                labels["case_id"] != s["case_id"]
                or labels["after_sha256"] != s["after_sha256"]
                or labels["detection_labeled"] != s["detection_labeled"]
                or labels["review_status"] != "approved"
                or len(labels["objects"]) != s["objects"]
                or len(labels["hud_fields"]) != s["hud_fields"]
                or ("has_hud_readings" in labels and (type(labels["has_hud_readings"]) is not bool or
                    (not labels["has_hud_readings"] and (labels["hud_fields"] or "hud_screen" in labels))))
            ):
                raise ValueError("审核清单与标注不一致。")
            yield (
                s["case_id"],
                s["image"],
                s["width"],
                s["height"],
                s["after_sha256"],
                labels,
                {**labels.get("hud_screen", {}), "fields": labels["hud_fields"]}
                if labels.get("has_hud_readings", bool(labels["hud_fields"])) else None,
                s["detection_labeled"],
                labels.get("provenance", {}),
            )
    else:
        raise ValueError("请选择含 RAZERImageLab 标注清单的 ZIP。")


def imported_hud(hud, cid, sha, width, height):
    fields = hud["fields"]
    if not isinstance(fields, list) or len(fields) > 512:
        raise ValueError("HUD 字段列表无效。")
    for f in fields:
        _check_hud(f, (width, height))
    if len({(f["key"], f.get("owner")) for f in fields}) != len(fields):
        raise ValueError("同一归属的 HUD 字段重复。")
    record = {"source": "dataset_import", "case_id": cid, "image_sha256": sha,
              "image_size": [width, height], "frame": "after", "fields": fields}
    if "screen_type" in hud or "regions" in hud or any("region_id" in f for f in fields):
        regions, screen = hud.get("regions"), hud.get("screen_type")
        if (not isinstance(screen, str) or not _HUD_KEY.fullmatch(screen)
                or not isinstance(regions, list) or len(regions) > 128):
            raise ValueError("HUD 画面类型或区域列表无效。")
        ids = set()
        for region in regions:
            rid = region["id"]
            if (not isinstance(rid, str) or not _HUD_KEY.fullmatch(rid) or rid in ids
                    or not _text(region["label"], 160) or ("label_zh" in region and not _text(region["label_zh"], 160))):
                raise ValueError("HUD 区域标识或名称无效。")
            _check_object({"id": rid, "category": "hud", "bbox_xyxy": region["bbox_xyxy"]}, width, height)
            ids.add(rid)
        if any(f.get("region_id") not in ids for f in fields if "region_id" in f):
            raise ValueError("HUD 字段所属区域不存在。")
        record.update(screen_type=screen, regions=regions)
        if "visible_world_boxes_xyxy" in hud:
            boxes = hud["visible_world_boxes_xyxy"]
            if not isinstance(boxes, list) or len(boxes) > 8:
                raise ValueError("可见场景区域列表无效。")
            for box in boxes:
                _check_object({"id": "world", "category": "world", "bbox_xyxy": box}, width, height)
            record["visible_world_boxes_xyxy"] = boxes
        for key in ("screen_label", "screen_label_zh"):
            if key in hud:
                if not _text(hud[key], 160):
                    raise ValueError("HUD 画面类型名称无效。")
                record[key] = hud[key]
    for key in ("reader_revision", "localization_revision"):
        if key not in hud:
            continue
        if type(hud[key]) is not int or hud[key] < 1:
            raise ValueError("HUD 读取版本无效。")
        record[key] = hud[key]
    if hud.get("detail_status") == "partial":
        if not _text(hud.get("detail_note"), 500):
            raise ValueError("HUD 局部读取状态说明无效。")
        record.update(detail_status="partial", detail_note=hud["detail_note"])
    return record


def _unpack(z, directory, fingerprint):
    members = z.infolist()
    names = {m.filename.casefold() for m in members}
    if (
        len(members) > 4200
        or len(names) != len(members)
        or sum(m.file_size for m in members) > MAX_ARCHIVE * 2
        or any(
            m.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
            or m.flag_bits & 1
            or m.file_size > (MAX_PIXELS * 4 + 4096 if m.filename == "depth.npy" else 32 * 1024**2)
            or "\\" in m.filename
            or ":" in m.filename
            or any(part in ("..", ".", "") for part in m.filename.rstrip("/").split("/"))
            for m in members
        )
    ):
        raise ValueError("ZIP 的路径、大小或压缩格式无效。")
    manifest = _json_member(z, "manifest.json")
    if manifest.get("schema") == "razerimagelab.perception":
        from .perception import import_frame
        row = import_frame(z, manifest, directory)
        write_json(directory / "pairs.json", {"version": 1, "title": row["title"],
                   "archive_sha256": fingerprint, "cases": [row]})
        return
    cases = []
    ids = set()
    for cid, path, width, height, sha, labels, hud, detection, provenance in _specs(z, manifest):
        _validate_case_id(cid, ids)
        ids.add(cid)
        if (
            type(width) is not int
            or type(height) is not int
            or width <= 0
            or height <= 0
            or width * height > MAX_PIXELS
            or type(detection) is not bool
        ):
            raise ValueError("图片尺寸或检测标注范围无效。")
        raw = z.read(path)
        if digest(raw) != sha:
            raise ValueError("图像 SHA-256 与清单不一致。")
        with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as image:
            size = image.size[::-1] if image.getexif().get(274) in (5, 6, 7, 8) else image.size
            if size != (width, height) or getattr(image, "n_frames", 1) != 1:
                raise ValueError("成图的显示尺寸或帧数不符。")
            image.load()
            ext = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[image.format]
        objects = labels["objects"]
        if not isinstance(objects, list) or len(objects) > 1024 or (objects and not detection):
            raise ValueError("对象列表无效。")
        for obj in objects:
            _check_object(obj, width, height)
        obj_ids = [o["id"] for o in objects]
        if len(set(obj_ids)) != len(obj_ids):
            raise ValueError("对象 ID 重复。")
        _check_owners(objects)
        targets = labels.get("target_ids", obj_ids)
        if (
            not isinstance(targets, list)
            or len(targets) != len(set(targets))
            or not set(targets) <= set(obj_ids)
        ):
            raise ValueError("目标标签不属于当前成图。")
        filename = f"frame-{len(cases) + 1:05d}.{ext}"
        (directory / filename).write_bytes(raw)
        row = {
            "id": cid,
            "title": cid,
            "before": filename,
            "after": filename,
            "width": width,
            "height": height,
            "before_sha256": sha,
            "after_sha256": sha,
            "objects": objects,
            "target_ids": targets,
            "instruction": "",
            "source_kind": "dataset_import",
            "source": "RAZERImageLab ZIP",
            "group": "local",
            "scene_group": sha,
            "split": "unassigned",
            "has_object_reference": detection,
            "imported_annotation_scope": manifest.get("annotation_scope", manifest.get("selection")),
        }
        for field in ("license", "license_url", "source_url", "attribution", "title", "instruction"):
            if isinstance(provenance.get(field), str) and provenance[field]:
                row[field] = provenance[field]
        if hud is not None:
            row["hud_readings"] = imported_hud(hud, cid, sha, width, height)
        cases.append(row)
    title = "导入 · " + str(manifest.get("pack_id") or cases[0]["id"])[:80]
    write_json(
        directory / "pairs.json",
        {"version": 1, "title": title, "archive_sha256": fingerprint, "cases": cases},
    )


def load(catalog, raw):
    if not raw or len(raw) > MAX_ARCHIVE:
        raise ValueError("数据 ZIP 最大为 256 MiB。")
    sha = digest(raw)
    key = "data-" + sha[:32]
    root = (catalog.root_catalog or catalog).runs / "imported-datasets"
    dest = root / key
    root.mkdir(parents=True, exist_ok=True)
    if not dest.is_dir():
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            stage = Path(tmp) / "dataset"
            stage.mkdir()
            try:
                with ZipFile(BytesIO(raw)) as z:
                    _unpack(z, stage, sha)
                (stage / "archive.zip").write_bytes(raw)
            except (
                BadZipFile,
                KeyError,
                OSError,
                TypeError,
                AttributeError,
                IndexError,
                RecursionError,
                Image.DecompressionBombError,
            ) as exc:
                raise ValueError("数据包的图片、清单或标注无效。") from exc
            try:
                stage.rename(dest)
            except OSError:
                if not (dest / "pairs.json").is_file():
                    raise
    saved = json.loads((dest / "pairs.json").read_bytes())
    if saved["archive_sha256"] != sha:
        raise ValueError("数据包 ID 冲突。")
    if not (dest / "archive.zip").exists():
        try:
            publish_bytes(raw, dest / "archive.zip")
        except FileExistsError:
            pass
    return {
        "pack": key,
        "count": len(saved["cases"]),
        "case_id": saved["cases"][0]["id"],
        "title": saved["title"],
    }


def original(catalog):
    if (
        catalog.root_catalog is None
        or catalog.dataset.parent != catalog.root_catalog.runs / "imported-datasets"
    ):
        raise ValueError("当前数据包没有归档的导入 ZIP。")
    raw = (catalog.dataset / "archive.zip").read_bytes()
    if digest(raw) != json.loads((catalog.dataset / "pairs.json").read_bytes())["archive_sha256"]:
        raise ValueError("归档 ZIP 已变化。")
    return raw
