"""Tie exportable HUD transcriptions to a blind reading of the same frame and region."""

import json
import re
from io import BytesIO
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from . import hud_annotations, hud_digit_audit
from .case_review import public_reviews
from .catalog import RevisionConflict, digest
from .gemini_people import displayed_frame
from .hud_glyph_inspection import _read_regions
from .layout import _render_lock
from .model_policy import vision_model
from .workflow import write_json


def _key(value):
    return digest(json.dumps(value, ensure_ascii=False, sort_keys=True).encode())


def _claims(case):
    items = list(case.get("objects") or [])
    if not case.get("has_object_reference"):
        items.extend((case.get("semantic_review") or {}).get("annotations") or [])
    claims = []
    for obj in items:
        attrs = obj.get("attributes") or {}
        category = obj.get("category", "").casefold()
        label = str(attrs.get("label", "")).strip()
        if not re.search(
            r"hud|health|counter|score|combo|timer|ammo|text|ui_element|readout|血量|数字",
            category + " " + label,
            re.IGNORECASE,
        ):
            continue
        wanted = label if re.fullmatch(r"(?=.*[0-9])[A-Za-z0-9 %:./+-]{1,32}", label) else ""
        if obj.get("source") == "hud_renderer" and 0 < len(label) <= 32 and label.isprintable():
            wanted = label
        if type(attrs.get("hp_percent")) is int and 0 <= attrs["hp_percent"] <= 100:
            wanted = str(attrs["hp_percent"])
        box = obj.get("bbox_xyxy")
        if not wanted or not isinstance(box, list) or len(box) != 4 or any(type(i) is not int for i in box):
            continue
        l, t, r, b = box
        if 0 <= l < r <= case["width"] and 0 <= t < b <= case["height"]:
            claim = {"field": obj["id"], "bbox_xyxy": box, "candidate": wanted}
            if obj.get("source") == "hud_renderer":
                claim.update(field=attrs["field"], source="hud_renderer")
            if claim not in claims:
                claims.append(claim)
    hud = case.get("hud_readings") or {}
    if (hud and hud.get("case_id") == case.get("id") and hud.get("image_sha256") == case.get("after_sha256")
            and hud.get("image_size") == [case["width"], case["height"]]):
        for field in hud["fields"]:
            text, box = field.get("raw_text"), field.get("bbox_xyxy")
            if (field.get("status") != "observed" or field.get("evidence_type") != "text"
                    or not isinstance(text, str) or not 0 < len(text) <= 32 or not isinstance(box, list)
                    or len(box) != 4 or any(type(n) is not int for n in box)):
                continue
            l, t, r, b = box
            if 0 <= l < r <= case["width"] and 0 <= t < b <= case["height"]:
                claims.append({"field": field["key"], "owner": field.get("owner"), "source": "hud_reading",
                               "bbox_xyxy": box, "candidate": text})
    return claims


def anchored(catalog, case, *, read_pixels):
    claims = _claims(case)
    if not claims:
        return []
    sha = case.get("after_sha256")
    model = vision_model("recheck")
    folder = catalog.runs / "pixel-labels" / "v1"
    path = folder / (_key([case["id"], sha, model, claims]) + ".json")
    if path.is_file():
        return json.loads(path.read_bytes())["rows"]
    if not read_pixels:
        return [{**c, "status": "pending"} for c in claims]
    folder.mkdir(parents=True, exist_ok=True)
    with _render_lock(path.with_suffix(".lock"), "数字标签正在复读。"):
        if path.is_file():
            return json.loads(path.read_bytes())["rows"]
        raw = catalog.get(case["id"]).asset("after").read_bytes()
        if digest(raw) != sha:
            raise RevisionConflict("数字标签所绑定的成图已变化。")
        image = displayed_frame(raw)
        boxes = sorted({tuple(c["bbox_xyxy"]) for c in claims}, key=lambda b: _key([sha, b]))
        planned_boxes = {tuple(c["bbox_xyxy"]) for c in claims if c.get("source") == "hud_renderer"}
        chosen = sorted(boxes, key=lambda box: box not in planned_boxes)[:12]
        readings = dict(zip(chosen, _read_regions(image, chosen, model), strict=True))
        rows = []
        for claim in claims:
            observed = readings.get(tuple(claim["bbox_xyxy"]))
            if observed is None:
                rows.append({**claim, "status": "outside_budget"})
                continue
            ambiguous = claim.get("source") == "hud_reading" and any(
                c is not claim and c.get("source") == "hud_reading" and c["bbox_xyxy"] == claim["bbox_xyxy"]
                for c in claims
            )
            match = not ambiguous and observed["legibility"] == "clear" and observed["observed_text"] == claim["candidate"]
            rows.append(
                {**claim, **observed, "model": model, "status": "matched" if match else "needs_review"}
            )
        write_json(path, {"image_sha256": sha, "rows": rows})
        return rows


_KIND = {
    "health": "health",
    "round_timer": "timer",
    "ammo_clip": "ammo",
    "ammo_reserve": "ammo",
    "score_left": "score",
    "score_right": "score",
    "player_score": "score",
}


def report(catalog, cid, sha, *, read_pixels=False):
    pair = catalog.get(cid)
    raw = pair.asset("after").read_bytes()
    if digest(raw) != sha or pair.data.get("after_sha256", sha) != sha:
        raise RevisionConflict("成图已变化，请重新打开。")
    case = hud_annotations.with_saved(catalog, public_reviews(catalog, pair.data), pair)
    rows = anchored(catalog, case, read_pixels=read_pixels)
    audit = hud_digit_audit.get(catalog, cid) or {}
    regions = audit.get("regions", []) if audit.get("image_sha256") == sha else []
    reader = case.get("hud_readings") or {}
    fields = reader.get("fields", []) if reader.get("image_sha256") == sha else []
    w, h = case["width"], case["height"]
    anchored_fields = {(r["field"], r.get("owner")) for r in rows if r.get("source") == "hud_reading"}
    for f in fields:
        if f.get("status") != "observed" or (f["key"], f.get("owner")) in anchored_fields:
            continue
        row = {
            "field": f["key"],
            "owner": f.get("owner"),
            "candidate": f.get("raw_text"),
            "status": "needs_review",
        }
        if "region_id" in f:
            # The adaptive reader located this specific instance. A digit elsewhere
            # in the same 3x3 sector cannot verify its value.
            row.update(region_id=f["region_id"], bbox_xyxy=f["bbox_xyxy"])
            rows.append(row)
            continue
        # Match semantics and sector before considering text; repeated digits elsewhere are insufficient.
        matches = []
        for r in regions:
            if not _KIND.get(f["key"]) or r["kind"] != _KIND[f["key"]]:
                continue
            l, t, right, b = r["bbox_xyxy"]
            sector = (
                ("top", "middle", "bottom")[min(2, 3 * (t + b) // (2 * h))]
                + "_"
                + ("left", "center", "right")[min(2, 3 * (l + right) // (2 * w))]
            )
            if sector == f.get("region"):
                matches.append(r)
        # A coarse scoreboard sector cannot establish ownership or distinguish
        # two roles (e.g. clip vs reserve) with the same type and location.
        rivals = [
            g
            for g in fields
            if g.get("status") == "observed"
            and _KIND.get(g["key"]) == _KIND.get(f["key"])
            and g.get("region") == f.get("region")
        ]
        if len(matches) == len(rivals) == 1 and not f.get("owner"):
            r = matches[0]
            row.update(
                bbox_xyxy=r["bbox_xyxy"], observed_text=r.get("observed_text", ""), model=audit.get("model")
            )
            if (
                r.get("status") == "readable"
                and r.get("legibility") == "clear"
                and row["candidate"]
                and row["candidate"] == row["observed_text"]
            ):
                row["status"] = "matched"
        rows.append(row)
    result = {
        "case_id": cid,
        "image_sha256": sha,
        "image_size": [w, h],
        "rows": rows,
        "digit_audit": audit.get("status", "unavailable"),
    }
    if plan := (case.get("generation") or case).get("hud_plan"):
        actual = {r["field"]: r for r in rows if r.get("source") == "hud_renderer"}
        checks = []
        for f in plan["fields"]:
            row = actual.get(f["key"], {})
            status = row.get("status", "missing")
            if row and row["candidate"] != f["text"]:
                status = "needs_review"
            checks.append({**f, "bbox_xyxy": row.get("bbox_xyxy"), "observed_text": row.get("observed_text"),
                           "status": status})
        result["hud_plan"] = {**plan, "fields": checks}
    return result


def export(catalog, cid, sha):
    evidence = report(catalog, cid, sha)
    verified = [r for r in evidence["rows"] if r["status"] == "matched"]
    if not verified:
        raise ValueError("此图尚无通过像素复读的 HUD 标签。")
    pair = catalog.get(cid)
    raw = pair.asset("after").read_bytes()
    if digest(raw) != sha:
        raise RevisionConflict("成图在导出时发生变化。")
    # Full-frame HUD reading often rediscovers the same printed value with a looser box.
    # Use the rendered ink extent for that instance and retain the second observation in evidence.json.
    rendered = [r for r in verified if r.get("source") == "hud_renderer"]
    def same_print(a, b):
        x, y, r, s = a["bbox_xyxy"]
        l, t, u, v = b["bbox_xyxy"]
        intersection = max(0, min(r,u)-max(x,l))*max(0, min(s,v)-max(y,t))
        union = (r-x)*(s-y) + (u-l)*(v-t) - intersection
        return a["observed_text"] == b["observed_text"] and intersection >= .60*union
    by_box = {}
    for r in verified:
        if r.get("source") != "hud_renderer" and any(same_print(r, original) for original in rendered):
            continue
        by_box.setdefault(tuple(r["bbox_xyxy"]), []).append(r)
    objects = []
    for box, items in by_box.items():
        if len({r["observed_text"] for r in items}) != 1:
            continue
        attributes = {"raw_text": items[0]["observed_text"], "fields": [r["field"] for r in items]}
        if any(r.get("owner") for r in items):
            attributes["field_instances"] = [{"field": r["field"], "owner": r.get("owner")} for r in items]
        objects.append(
            {
                "id": "hud-" + str(len(objects) + 1),
                "category": "hud_text",
                "bbox_xyxy": list(box),
                "attributes": attributes,
                "source": "pixel_crosscheck",
            }
        )
    if not objects:
        raise ValueError("同一区域读数存在冲突，请复核。")
    name = "images/frame" + pair.asset("after").suffix.lower()
    manifest = {
        "schema": "framelab.frame-annotations",
        "schema_version": 1,
        "case_id": cid,
        "frame": "after",
        "annotation_scope": "pixel_checked_hud",
        "has_object_reference": True,
        "coordinate_system": "absolute_pixels_xyxy_half_open",
        "image_orientation": "exif_display",
        "image": {
            "file_name": name,
            "width": evidence["image_size"][0],
            "height": evidence["image_size"][1],
            "sha256": sha,
        },
        "objects": objects,
        "target_ids": [o["id"] for o in objects],
    }
    reading = hud_annotations.with_saved(catalog, pair.data, pair).get("hud_readings") or {}
    checked = {(r["field"], r.get("owner"), tuple(r["bbox_xyxy"]), r["observed_text"])
               for r in verified if r.get("source") == "hud_reading"}
    fields = [f for f in reading.get("fields", []) if (
        f["key"], f.get("owner"), tuple(f.get("bbox_xyxy", [])), f.get("raw_text")) in checked]
    if fields:
        manifest["hud_readings_file"] = "hud.json"
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_STORED) as z:
        z.writestr(ZipInfo(name), raw)
        z.writestr(ZipInfo("manifest.json"), json.dumps(manifest, ensure_ascii=False, indent=2))
        z.writestr(ZipInfo("evidence.json"), json.dumps(evidence, ensure_ascii=False, indent=2))
        if fields:
            z.writestr(ZipInfo("hud.json"), json.dumps({**reading, "fields": fields}, ensure_ascii=False, indent=2))
    return out.getvalue()
