"""Locate and independently read numeric HUD regions on published game frames."""

import json
import logging
import math
import re
from datetime import UTC, datetime
from statistics import median

from . import gemini
from .catalog import RevisionConflict, digest
from .gemini_people import displayed_frame
from .hud_glyph_inspection import _read_regions
from .hud_reader import _image_part
from .job_progress import Cancelled, checkpoint
from .layout import _render_lock
from .model_policy import gemini_key, vision_model
from .workflow import write_json


REVISION = 4
PENDING = "hud-digits.pending"
MEMORY_PENDING = "hud-memory.pending"


def frame_memory(case):
    return (case.get("generation") or case.get("generation_origin") or {}).get("game_memory")
_KINDS = ["squad_slot", "equipment_key", "counter", "timer", "ammo", "health", "score", "other"]
_SCHEMA = {"type": "object", "required": ["layout", "more_visible", "regions"], "properties": {
    "layout": {"type": "string", "enum": ["pubg_squad", "other_or_unknown"]},
    "more_visible": {"type": "boolean"},
    "regions": {"type": "array", "maxItems": 12, "items": {"type": "object",
        "required": ["kind", "box_2d"], "properties": {
            "kind": {"type": "string", "enum": _KINDS},
            "box_2d": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4}}}}}}
_LOCATE = """Locate visible numeric/short key HUD strings in this single gameplay frame.
The supplied image is the whole frame.
Return tight boxes enclosing the strokes with a tiny margin; exclude neighboring names, icons and bars.
box_2d is [y_min,x_min,y_max,x_max] normalized 0..1000 relative to the entire image.
Report each printed occurrence only once. Do not transcribe any values.
Use squad_slot only for an actual printed slot number. Exclude names and portraits.
Then prioritize degraded/corrupted numerical fields, countdowns, ammo, scores and counters.
Use pubg_squad only for a recognizable PUBG-style squad panel. Do not confuse player names containing
numbers, compass tick marks, distant terrain/signs or weapon icons with numeric fields.
Use [] if no visible numeric HUD or short equipment key. Limit to 12; more_visible=true if other
eligible fields remain outside the sample."""


def _locate(image, model, memory=None):
    if not gemini_key():
        raise ValueError("请在设置中配置 Gemini 后重新检查。")
    w, h = image.size
    prompt = _LOCATE
    if memory:
        from .game_memory import guidance
        prompt += "\n" + guidance(memory, locating=True)
    parts = [{"type": "text", "text": prompt}, _image_part(image.copy(), (1920, 1440))]
    blocks = gemini.interact(api_key=gemini_key(), model=model, parts=parts,
                             response_format={"type": "text", "mime_type": "application/json", "schema": _SCHEMA})
    try:
        raw = json.loads("".join(b["text"] for b in blocks if b.get("type") == "text"))
        rows, layout, more = raw["regions"], raw["layout"], raw["more_visible"]
        if (not isinstance(rows, list) or len(rows) > 12 or layout not in ("pubg_squad", "other_or_unknown")
                or type(more) is not bool):
            raise ValueError
        regions = []
        for item in rows:
            coords, kind = item["box_2d"], item["kind"]
            if kind not in _KINDS or not isinstance(coords, list) or len(coords) != 4 or any(type(n) is not int for n in coords):
                raise ValueError
            y1, x1, y2, x2 = coords
            if not (0 <= x1 < x2 <= 1000 and 0 <= y1 < y2 <= 1000):
                raise ValueError
            box = [max(0, x1*w//1000 - 1), max(0, y1*h//1000 - 1),
                   min(w, math.ceil(x2*w/1000) + 1), min(h, math.ceil(y2*h/1000) + 1)]
            if any(_same_box(row["bbox_xyxy"], box) for row in regions):
                continue
            regions.append({"id": f"{kind}_{len(regions)+1}", "kind": kind, "bbox_xyxy": box})
        return layout, regions, more
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise gemini.GeminiError("数字定位结果无效，可重新检查。") from exc


def _same_box(a, b):
    intersection = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    return intersection > .65 * ((a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - intersection)


def _align_badges(image, rows):
    """Refine an aligned PUBG roster against visible badge edges, never assigning a slot value."""
    slots = sorted((r for r in rows if r["kind"] == "squad_slot"), key=lambda r: r["bbox_xyxy"][1])
    if not 3 <= len(slots) <= 4:
        return
    boxes = [r["bbox_xyxy"] for r in slots]
    widths = [r-l for l, t, r, b in boxes]
    centers = [(l+r)//2 for l, t, r, b in boxes]
    ys = [(t+b)//2 for l, t, r, b in boxes]
    width, cx = round(median(widths)), round(median(centers))
    pitch = (ys[-1] - ys[0]) / (len(ys)-1)
    if (not 6 <= width <= 55 or max(centers)-min(centers) > width*.6 or not width*.9 <= pitch <= width*4
            or any(abs(y-(ys[0]+i*pitch)) > pitch*.65 for i,y in enumerate(ys))):
        return
    pixels = image.load()
    def edge(x, y, dx, dy):
        a, b = pixels[x,y], pixels[x+dx,y+dy]
        return sum(max(0, a[k]-b[k]) for k in range(3))/3
    # Fit a column of equal-size badges jointly. A bright health bar has strong
    # horizontal edges, but does not have four nearby, repeating square borders.
    best, fit = 0, []
    reach = round(.7*pitch)
    for side in range(max(6, round(width*.62)), round(width*1.06)+1, 2):
        probes = (side//4, side//2, 3*side//4)
        for x in range(cx - int(width*.18), cx + int(width*.18)+1, 2):
            l = x-side//2
            r = l+side
            if l < 2 or r+2 >= image.width:
                continue
            scores = {}
            for y in range(max(side//2+2,ys[0]-reach), min(image.height-side-2,ys[-1]+reach)+1):
                t, b = y-side//2, y-side//2+side
                edges = [median(edge(l+1,t+j,-3,0) for j in probes), median(edge(r-2,t+j,3,0) for j in probes),
                         median(edge(l+j,t+1,0,-3) for j in probes), median(edge(l+j,b-2,0,3) for j in probes)]
                scores[y] = sorted(edges)[1] + .4*min(edges)
            for first in range(ys[0]-reach, ys[0]+reach+1):
                for step in range(max(side+3,round(pitch*.62)), round(pitch*1.32)+1):
                    centers_y = [first+i*step for i in range(len(slots))]
                    strengths = [scores.get(c,0) for c in centers_y]
                    if min(strengths)<20:
                        continue
                    score = sum(min(160,s) for s in strengths) - .6*sum(abs(a-b) for a,b in zip(ys,centers_y))
                    if score > best:
                        best = score
                        fit = [[l+1,y-side//2+1,r-1,y-side//2+side-1] for y in centers_y]
    for row, box in zip(slots, fit):
        row["locator_bbox_xyxy"] = row["bbox_xyxy"]
        row["bbox_xyxy"] = box


def _requested_timer(case):
    brief = (case.get("generation") or {}).get("prompt") or case.get("instruction") or ""
    values = set()
    for clause in re.split(r"[。；;.!?！？\n]", brief):
        if re.search(r"\b(?:no|not|without|avoid|hide|remove|instead of|from)\b|不要|不显示|取消|去掉|从", clause, re.I):
            continue
        for value in re.findall(r"(?:\btimer\s+(?:reading(?:\s+exactly)?|set\s+to|showing)|"
                                r"(?:计时器|倒计时)(?:显示为?|设为|改成|为))\s*([0-9]{1,3}:[0-5][0-9])(?![0-9:])",
                                clause, re.I):
            values.add(value)
    return values.pop() if len(values) == 1 else None


def _classify(layout, rows, timer=None):
    slots = [r for r in rows if r["kind"] == "squad_slot"]
    timers = [r for r in rows if r["kind"] == "timer"]
    for row in rows:
        value = row["observed_text"]
        reasons = []
        if row["legibility"] != "clear":
            reasons.append("unreadable")
        elif layout == "pubg_squad" and row["kind"] == "squad_slot" and len(slots) <= 4:
            if value not in ("1", "2", "3", "4"):
                reasons.append("slot_range")
            if any(other is not row and other["observed_text"] == value for other in slots):
                reasons.append("duplicate_slot")
        elif row["kind"] == "timer" and re.fullmatch(r"\d{1,3}:\d{2}", value) and int(value[-2:]) >= 60:
            reasons.append("clock_seconds")
        if timer and row["kind"] == "timer" and len(timers) == 1:
            row["expected_text"] = timer
            row["expected_source"] = "explicit_instruction"
            if row["legibility"] == "clear" and value != timer:
                reasons.append("expected_mismatch")
        row["reasons"] = reasons
        row["status"] = "uncertain" if "unreadable" in reasons else "suspect" if reasons else "readable"


def _path(catalog, case, sha, memory=None, revision=REVISION):
    uid = digest((case + "/" + sha).encode())[:40]
    version = f"v{revision}-memory" if memory else f"v{revision}"
    return catalog.runs / "hud-digit-audits" / version / (uid + ".json")


def get(catalog, cid, *, current_only=False, prefer_pending=False):
    pair = catalog.get(cid)
    sha = pair.data.get("after_sha256")
    memory = frame_memory(pair.data)
    path = _path(catalog, cid, sha or "", memory)
    if prefer_pending and (catalog.imports / cid / (MEMORY_PENDING if memory else PENDING)).is_file():
        return {"case_id": cid, "image_sha256": sha, "status": "pending"}
    if path.is_file():
        report = json.loads(path.read_bytes())
        if report.get("image_sha256") == sha and report.get("case_id") == cid:
            return report
    if (catalog.imports / cid / (MEMORY_PENDING if memory else PENDING)).is_file():
        return {"case_id": cid, "image_sha256": sha, "status": "pending"}
    if not current_only:
        older = _path(catalog,cid,sha or "",memory,revision=3)
        if older.is_file():
            report = json.loads(older.read_bytes())
            if (report.get("image_sha256"),report.get("case_id")) == (sha,cid):
                return report
    return None


def _located(path, image, model, memory, sha):
    """Resume the region read after a failed/cancelled audit of the identical frame."""
    identity = digest(json.dumps([sha, model, memory, REVISION, _LOCATE], sort_keys=True).encode())
    try:
        cached = json.loads(path.read_bytes())
        if cached["identity"] == identity and cached["regions"]:
            checksum = digest(json.dumps([cached["layout"], cached["regions"], cached["more"]]).encode())
            if checksum == cached["checksum"]:
                return cached["layout"], cached["regions"], cached["more"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    layout, rows, more = _locate(image, model, memory) if memory else _locate(image, model)
    if rows:
        write_json(path, {"identity": identity, "layout": layout, "regions": rows, "more": more,
                          "checksum": digest(json.dumps([layout, rows, more]).encode())})
    return layout, rows, more


def run(catalog, cid, sha, *, retry=False):
    pair = catalog.get(cid)
    raw = pair.asset("after").read_bytes()
    if not sha or digest(raw) != sha or pair.data.get("after_sha256", sha) != sha:
        raise RevisionConflict("成图已更改，无法使用旧版本的数字检查。")
    memory = frame_memory(pair.data)
    path = _path(catalog, cid, sha, memory)
    path.parent.mkdir(parents=True, exist_ok=True)
    marker = catalog.imports / cid / (MEMORY_PENDING if memory else PENDING)
    with _render_lock(path.with_suffix(".lock"), "这张图的数字检查正在运行。"):
        previous = get(catalog, cid, current_only=True)
        if previous and previous["status"] not in (("pending", "error", "incomplete") if retry else ("pending",)):
            marker.unlink(missing_ok=True)
            return previous
        base = {"schema_version": REVISION, "case_id": cid, "image_sha256": sha, "frame": "after",
                "created_at": datetime.now(UTC).isoformat(), "regions": [], "region_limit": 12}
        locator = path.with_suffix(".regions.json")
        checkpoint("locate", 0, 3)
        try:
            image = displayed_frame(raw)
            model = vision_model("recheck")
            base.update(model=model, image_size=list(image.size))
            if memory:
                base["memory_source_hashes"] = memory["source_hashes"]
                base["memory_check_hashes"] = memory.get("check_hashes", [])
            layout, rows, more = _located(locator, image, model, memory, sha)
            timer = _requested_timer(pair.data)
            if rows:
                checkpoint("digits", 1, 3)
                if layout == "pubg_squad":
                    _align_badges(image, rows)
                # Present tiles in content-bound order, with no locator roles or expected values in the reading.
                order = sorted(range(len(rows)), key=lambda i: digest(f"{sha}:{rows[i]['bbox_xyxy']}".encode()))
                readings = _read_regions(image, [rows[i]["bbox_xyxy"] for i in order], model)
                checkpoint("verify", 2, 3)
                for i, reading in zip(order, readings, strict=True):
                    rows[i].update(reading)
                _classify(layout, rows, timer)
            if digest(catalog.get(cid).asset("after").read_bytes()) != sha:
                raise RevisionConflict("检查期间成图发生变化。")
            frame_issues = ["timer_not_located"] if timer and not any(r["kind"] == "timer" for r in rows) else []
            status = ("needs_review" if frame_issues or any(r["reasons"] for r in rows) else
                      "checked" if rows else "incomplete" if more else "no_digits")
            report = {**base, "layout": layout, "more_visible": more, "regions": rows, "status": status,
                      "frame_issues": frame_issues, "requested_timer": timer}
        except (Cancelled, RevisionConflict):
            raise
        except Exception as exc:
            logging.getLogger(__name__).warning("HUD digit audit incomplete (%s)", type(exc).__name__)
            report = {**base, "status": "error", "error": str(exc) if isinstance(exc, (gemini.GeminiError, ValueError))
                      else "数字检查未完成，可对已保存的图像重试。"}
        checkpoint("verify", 2, 3)
        write_json(path, report)
        marker.unlink(missing_ok=True)
        if report["status"] != "error":
            locator.unlink(missing_ok=True)
        return report


def start_worker(root):
    from .job_scheduler import start_worker as start
    return start(root, "digits")
