"""Export the effective annotations of approved frames from the selected catalog."""
import json
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from PIL import Image

from . import human_review
from .catalog import RevisionConflict, digest


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def _export_image(pair, review):
    raw = pair.asset("after").read_bytes()
    if digest(raw) != review["after_sha256"]:
        raise RevisionConflict("成图在导出期间发生变化，请重新审核。")
    with Image.open(BytesIO(raw)) as image:
        size = image.size
        if image.getexif().get(274) in (5, 6, 7, 8):
            size = size[::-1]
        extension = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}.get(image.format)
        if size != (review["width"], review["height"]) or not extension:
            raise ValueError("审核记录与成图尺寸或格式不匹配。")
    return raw, extension


def _effective(labels, kind):
    return [row["value"] for row in labels if row["kind"] == kind and row["action"] != "delete"]


def build(catalog, *, scope, case_id=None, format="yolo"):
    if format not in ("yolo", "coco", "json") or scope not in ("pack", "case"):
        raise ValueError("审核导出格式或范围无效。")
    if (scope == "case") != bool(case_id):
        raise ValueError("审核导出的案例 ID 与范围不匹配。")
    if scope == "case":
        entries = {case_id: catalog.get(case_id)}
    else:
        entries = catalog.entries()
    saved = set(human_review.saved_ids(catalog))
    skipped = {"pending": 0, "rejected": 0, "stale": 0}
    cases = []
    for cid, pair in sorted(entries.items()):
        if cid not in saved:
            skipped["pending"] += 1
            continue
        try:
            review = human_review.get_review(catalog, cid, pair=pair)
        except RevisionConflict:
            if scope == "case":
                raise
            skipped["stale"] += 1
            continue
        if review["stale"]:
            skipped["stale"] += 1
        elif review["status"] != "approved":
            skipped[review["status"]] += 1
        else:
            objects = _effective(review["labels"], "object")
            fields = _effective(review["labels"], "hud")
            cases.append((pair, review, objects, fields))
    if not cases:
        if scope == "case":
            raise ValueError("当前成图没有有效的审核通过记录。请先保存人工审核。")
        raise ValueError("当前数据包没有可导出的审核通过成图。")

    types = sorted({obj["category"] for _, _, objects, _ in cases for obj in objects})
    class_ids = {name: index for index, name in enumerate(types)}
    pack_id = catalog.dataset.name if catalog.root_catalog else "base"
    manifest = {"schema": "razerimagelab.reviewed-dataset", "schema_version": 1, "pack_id": pack_id,
                "selection": "approved", "scope": scope, "format": format, "skipped": skipped,
                "coordinate_system": "absolute_pixels_xyxy_half_open", "image_orientation": "exif_display",
                "categories": [{"name": name, "yolo_id": i, "coco_id": i + 1} for name, i in class_ids.items()],
                "samples": []}
    coco = {"images": [], "annotations": [], "categories": [{"id": i + 1, "name": name} for name, i in class_ids.items()]}
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for index, (pair, review, objects, fields) in enumerate(cases, 1):
            cid = review["case_id"]
            # The numeric prefix also handles case-insensitive names and Windows device names.
            stem = f"{index:05d}-{cid}"
            raw, ext = _export_image(pair, review)
            width, height = review["width"], review["height"]
            # An unannotated detection frame must not become a training negative through discovery in images/.
            detection = bool(objects) or review["has_object_reference"]
            image_path = ("images" if detection else "frames") + f"/{stem}.{ext}"
            archive.writestr(image_path, raw, compress_type=ZIP_STORED)
            label_path = f"annotations/{stem}.json"
            sample = {"case_id": cid, "image": image_path, "width": width, "height": height,
                      "after_sha256": review["after_sha256"], "annotations": label_path,
                      "detection_labeled": detection, "objects": len(objects), "hud_fields": len(fields),
                      "review_revision": review["revision"], "source_digest": review["source_digest"]}
            manifest["samples"].append(sample)
            archive.writestr(label_path, _json({"case_id": cid, "after_sha256": review["after_sha256"],
                "review_revision": review["revision"], "review_status": "approved", "objects": objects,
                "hud_fields": fields, "has_hud_readings": review["has_hud_readings"], "detection_labeled": detection,
                **({"hud_screen": review["hud_screen"]} if "hud_screen" in review else {}),
                "provenance": {k: pair.data[k] for k in ("title", "instruction", "source_kind", "source_url", "license", "attribution") if pair.data.get(k)}}))
            if not detection or format == "json":
                continue
            if format == "coco":
                coco["images"].append({"id": index, "file_name": image_path, "width": width, "height": height})
            lines = []
            for obj in objects:
                x1, y1, x2, y2 = obj["bbox_xyxy"]
                w, h = x2 - x1, y2 - y1
                category = class_ids[obj["category"]]
                if format == "yolo":
                    lines.append(f"{category} {(x1 + x2) / (2 * width):.8f} {(y1 + y2) / (2 * height):.8f} "
                                 f"{w / width:.8f} {h / height:.8f}\n")
                else:
                    coco["annotations"].append({"id": len(coco["annotations"]) + 1, "image_id": index,
                        "category_id": category + 1, "bbox": [x1, y1, w, h], "area": w * h, "iscrowd": 0})
            if format == "yolo":
                archive.writestr(f"labels/{stem}.txt", "".join(lines))
        if format == "coco":
            archive.writestr("annotations/instances.json", _json(coco))
        elif format == "yolo":
            archive.writestr("classes.txt", "".join(t + "\n" for t in types))
        archive.writestr("manifest.json", _json(manifest))
    # Discard the archive if someone revoked or changed an included review while its images were packed.
    for _, old, _, _ in cases:
        latest = human_review.get_review(catalog, old["case_id"])
        if (latest["status"] != "approved" or latest["stale"] or latest["revision"] != old["revision"]
                or latest["source_digest"] != old["source_digest"] or latest["after_sha256"] != old["after_sha256"]):
            raise RevisionConflict("审核记录在导出期间发生变化，请重新导出。")
    return output.getvalue(), f"{case_id or pack_id}-approved-{format}.zip"
