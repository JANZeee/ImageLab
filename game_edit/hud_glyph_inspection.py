"""Blind readings of small HUD text, tied to the pixels of one saved version."""

import json
import re
from datetime import UTC, datetime
from io import BytesIO

from PIL import Image, ImageDraw, ImageOps

from . import gemini
from .catalog import RevisionConflict, digest
from .gemini_people import displayed_frame
from .layout import _render_lock
from .model_policy import gemini_key, vision_model, provider_for
from .workflow import write_json


_REVISION = 2
_ID = re.compile(r"[A-Za-z0-9_-]{1,48}")
_SCHEMA = {"type": "object", "properties": {"readings": {"type": "array", "items": {
    "type": "object", "properties": {"index": {"type": "integer"},
        "legibility": {"type": "string", "enum": ["clear", "ambiguous", "absent"]},
        "transcription": {"type": "string"}, "evidence": {"type": "string"}},
    "required": ["index", "legibility", "transcription", "evidence"]}}},
    "required": ["readings"]}
_PROMPT = """Blindly transcribe each numbered image of an isolated HUD text region independently.
The crops are enlargements of source pixels. Read only what the strokes support.
Do not complete sequences, infer game keybinds, normalize characters, or guess from the other tiles.
Use clear only if every character is distinguishable. Use ambiguous for degraded or malformed
strokes or multiple plausible readings, absent for no visible glyph. For ambiguous or absent
return an empty transcription. Give short visual evidence in Chinese describing the actual strokes
or ambiguity. Preserve case, punctuation and leading zeros. Return exactly one reading per index."""


def _hash(value):
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())


def _source(catalog, case_id, expected=None):
    if not isinstance(case_id, str) or not case_id:
        raise ValueError("请选择要校对的图像版本。")
    pair = catalog.get(case_id)
    raw = pair.asset("after").read_bytes()
    sha = digest(raw)
    if (expected is not None and sha != expected) or sha != pair.data.get("after_sha256", sha):
        raise RevisionConflict("成图已更改，请刷新后重新校对。")
    root = catalog.runs / "hud-glyph-inspections" / f"v{_REVISION}"
    directory = root / _hash([case_id, sha])[:32]
    legacy = root / digest(case_id.encode()) / sha
    if not directory.exists() and legacy.is_dir():
        directory = legacy
    return pair, raw, sha, directory


def _regions(items, size):
    if not isinstance(items, list) or not 1 <= len(items) <= 12:
        raise ValueError("每次可校对 1 至 12 个字符区域。")
    regions, ids, boxes = [], set(), set()
    for item in items:
        if not isinstance(item, dict) or item.keys() - {"id", "bbox_xyxy", "expected_text"}:
            raise ValueError("字符区域格式无效。")
        name, box, expected = item.get("id"), item.get("bbox_xyxy"), item.get("expected_text", "")
        if not isinstance(name, str) or not _ID.fullmatch(name) or name in ids:
            raise ValueError("字符区域需要唯一的区域 ID。")
        if not isinstance(box, list) or len(box) != 4 or any(type(n) is not int for n in box):
            raise ValueError("字符区域需要四个整数像素坐标。")
        l, t, r, b = box
        if not (0 <= l < r <= size[0] and 0 <= t < b <= size[1]) or tuple(box) in boxes:
            raise ValueError("字符区域越界、为空或重复。")
        if not isinstance(expected, str) or len(expected) > 32 or (expected and not expected.isprintable()):
            raise ValueError("预期文字最多 32 个可显示字符。")
        ids.add(name)
        boxes.add(tuple(box))
        regions.append({"id": name, "bbox_xyxy": box, "expected_text": expected})
    return regions


def _read(image, boxes, model, *, context=False):
    key = gemini_key()
    if not key:
        raise ValueError("请在 API 设置中配置 Gemini 后进行字符盲读。")
    prompt = _PROMPT
    if context:
        prompt += " Each outlined rectangle locates the target; ignore all adjacent characters outside it."
    parts = [{"type": "text", "text": prompt}]
    for idx, box in enumerate(boxes):
        l, t, r, b = box
        margin = max(4, min(20, b - t)) if context else 0
        crop = image.crop((l - margin, t - margin, r + margin, b + margin))
        factor = min(16, 768 / crop.width, 400 / crop.height)
        tile = crop.resize((max(1, round(crop.width * factor)), max(1, round(crop.height * factor))),
                           Image.Resampling.BILINEAR if context else Image.Resampling.NEAREST)
        if context:
            ImageDraw.Draw(tile).rectangle((round(margin * factor) - 2, round(margin * factor) - 2,
                                            round((margin + r - l) * factor) + 1,
                                            round((margin + b - t) * factor) + 1), outline="#42baff", width=2)
        out = BytesIO()
        ImageOps.expand(tile, border=12, fill="#303030").save(out, format="PNG")
        parts.extend([{"type": "text", "text": f"Image {idx}"}, gemini.image_part(out.getvalue(), "image/png")])
    blocks = gemini.interact(api_key=key, model=model, parts=parts,
                             response_format={"type": "text", "mime_type": "application/json", "schema": _SCHEMA})
    try:
        rows = json.loads("".join(x["text"] for x in blocks if x.get("type") == "text"))["readings"]
        if not isinstance(rows, list) or len(rows) != len(boxes):
            raise ValueError
        indexed = {}
        for row in rows:
            i, leg, value, evidence = (row[k] for k in ("index", "legibility", "transcription", "evidence"))
            if (type(i) is not int or not 0 <= i < len(boxes) or i in indexed
                    or leg not in ("clear", "ambiguous", "absent") or not isinstance(value, str)
                    or len(value) > 32 or (value and not value.isprintable())
                    or not isinstance(evidence, str) or not 0 < len(evidence.strip()) <= 500):
                raise ValueError
            if leg == "clear" and not value.strip():
                raise ValueError
            indexed[i] = {"legibility": leg, "observed_text": value if leg == "clear" else "", "evidence": evidence}
        return [indexed[i] for i in range(len(boxes))]
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise gemini.GeminiError("模型未返回完整、可匹配的局部字符读数，请重试。") from exc


def _read_regions(image, boxes, model):
    readings = _read(image, boxes, model)
    small = [i for i, (l, t, r, b) in enumerate(boxes) if min(r - l, b - t) <= 16]
    if small:
        alternate = _read(image, [boxes[i] for i in reversed(small)], model, context=True)
        for i, other in zip(reversed(small), alternate, strict=True):
            first = readings[i]
            agreed = (first["legibility"] == other["legibility"] == "clear"
                      and first["observed_text"] == other["observed_text"])
            readings[i] = {**first, "crosscheck": {"isolated": first, "with_context": other, "agreed": agreed}}
            if not agreed:
                readings[i].update(legibility="ambiguous", observed_text="",
                                   evidence="两次独立放大盲读未能一致确认这个字符。")
    return readings


def inspect(catalog, payload):
    if set(payload) != {"case_id", "after_sha256", "regions"} or not isinstance(payload["after_sha256"], str):
        raise ValueError("请指定成图、摘要和校对区域。")
    cid = payload["case_id"]
    pair, raw, sha, directory = _source(catalog, cid, payload["after_sha256"])
    image = displayed_frame(raw)
    regions = _regions(payload["regions"], image.size)
    role = "recheck" if pair.data.get("hud_glyph_edit") else "review"
    model = vision_model(role)
    # Shuffle by content binding. Exclude field IDs, row order and expected answers from the blind call.
    boxes = sorted((r["bbox_xyxy"] for r in regions), key=lambda b: _hash([sha, b]))
    reading_id = _hash([_REVISION, sha, model, boxes])
    receipt = _hash([cid, reading_id, role, regions])
    blind = directory / "readings"
    blind.mkdir(parents=True, exist_ok=True)
    report_path = directory / (receipt + ".json")
    with _render_lock(blind / (reading_id + ".lock"), "这些字符区域正在校对，请稍后重试。"):
        if report_path.is_file():
            return json.loads(report_path.read_bytes())
        path = blind / (reading_id + ".json")
        if path.is_file():
            readings = json.loads(path.read_bytes())["readings"]
        else:
            readings = _read_regions(image, boxes, model)
            if digest(catalog.get(cid).asset("after").read_bytes()) != sha:
                raise RevisionConflict("校对期间成图发生变化。")
            write_json(path, {"boxes": boxes, "readings": readings})
        mapped = dict(zip(map(tuple, boxes), readings, strict=True))
        for region in regions:
            region.update(mapped[tuple(region["bbox_xyxy"])])
            observed, expected = region["observed_text"], region["expected_text"]
            if region["legibility"] != "clear":
                status = "uncertain"
            elif not expected:
                status = "readable"
            else:
                status = "match" if observed == expected else "mismatch"
            region["status"] = status
        report = {"id": receipt, "reader_revision": _REVISION, "case_id": cid, "frame": "after",
                  "image_sha256": sha, "image_size": list(image.size), "model": model, "model_role": role,
                  "provider": provider_for(model), "reading_id": reading_id, "regions": regions,
                  "created_at": datetime.now(UTC).isoformat()}
        write_json(report_path, report)
        return report


def latest(catalog, case_id):
    _, _, _, directory = _source(catalog, case_id)
    newest = max(directory.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, default=None)
    return json.loads(newest.read_bytes()) if newest else None


def validate_binding(catalog, payload):
    """A selected subset may use an earlier inspection only at its original coordinates."""
    if "inspection_id" not in payload:
        return
    rid = payload["inspection_id"]
    if not isinstance(rid, str) or not re.fullmatch("[a-f0-9]{64}", rid):
        raise ValueError("局部字符校对记录 ID 无效。")
    _, _, _, directory = _source(catalog, payload.get("case_id"), payload.get("after_sha256"))
    path = directory / (rid + ".json")
    if not path.is_file():
        raise RevisionConflict("校对记录与所选成图不匹配，请重新校对。")
    report = json.loads(path.read_bytes())
    recorded = {r["id"]: r["bbox_xyxy"] for r in report["regions"]}
    if not isinstance(payload.get("regions"), list) or any(
            not isinstance(r, dict) or not isinstance(r.get("id"), str) or r["id"] not in recorded
            or recorded[r["id"]] != r.get("bbox_xyxy") for r in payload["regions"]):
        raise RevisionConflict("字符选框已变化，请重新校对或取消关联原记录。")
