"""Offline, read-only consistency checks for image and extracted-frame pairs.

Run from the project root:
    python experiments/game-coverage-20/inspect_multimedia.py RUN --output qa.json

Without --output, print JSON to stdout. No remote calls, image generation or
changes to the inputs. A successful readback establishes structural integrity,
not recognition accuracy, HUD ownership, scene realism or perceptual quality.
"""
import argparse
import hashlib
import json
import re
import sys
import tempfile
import unicodedata
from collections import Counter
from contextlib import closing
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from game_edit import annotation_targets, perception


STAGES = ("generated", "edited")
MAPS = {"depth": "depth.npy", "semantic": "semantic.png", "instances": "instances.png"}


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def valid_box(box, w, h):
    return (isinstance(box, list) and len(box) == 4 and all(type(x) is int for x in box)
            and 0 <= box[0] < box[2] <= w and 0 <= box[1] < box[3] <= h)


def normalize(value):
    return unicodedata.normalize("NFC", str(value)).strip()


def matches(rows, text_key, expected):
    """Keep exact whole-field evidence separate from a weaker token match."""
    if expected is None or not normalize(expected):
        return None, None, []
    want = normalize(expected)
    pattern = re.compile(r"(?<![0-9A-Za-z])" + re.escape(want) + r"(?![0-9A-Za-z])")
    hits = []
    for row in rows:
        raw = normalize(row.get(text_key) or "")
        if pattern.search(raw):
            hits.append({"raw": raw, "exact": raw == want, "box": row.get("bbox_xyxy"),
                         "field": row.get("key"), "owner": row.get("visible_owner")})
    return any(h["exact"] for h in hits), bool(hits), hits


def verify_yolo(archive, prefix, enabled, rows, classes, size):
    path = f"{prefix}/labels/image.txt"
    names = f"{prefix}/classes.txt"
    check((path in archive.namelist()) == (names in archive.namelist()) == bool(enabled),
          f"{prefix}: class and label files must match the export gate")
    if not enabled:
        return 0
    check(archive.read(names).decode().splitlines() == classes, f"{prefix}: wrong classes")
    lines = archive.read(path).decode().splitlines()
    check(len(lines) == len(rows), f"{prefix}: wrong count")
    w, h = size
    for row, line in zip(rows, lines):
        label, x, y, width, height = line.split()
        x, y, width, height = map(float, (x, y, width, height))
        rect = [(x-width/2)*w, (y-height/2)*h, (x+width/2)*w, (y+height/2)*h]
        check(label == str(classes.index(row["category"])) and
              np.allclose(rect, row["bbox_xyxy"], rtol=0, atol=.001),
              f"{prefix}: decoded pixels or class differ from annotations")
    return len(lines)


def inspect_perception(outer, result):
    if "perception.zip" not in outer.namelist():
        result["warnings"].append("missing_perception")
        return
    with ZipFile(BytesIO(outer.read("perception.zip"))) as arc:
        manifest = json.loads(arc.read("manifest.json"))
        check(len(arc.namelist()) == len(set(arc.namelist())), "duplicate dense file")
        check((manifest["case_id"], manifest["after_sha256"]) ==
              (result["case_id"], result["image_sha256"]), "wrong perception source")
        # Reuse the production importer, including pixel masks, hashes, dimensions,
        # instance IDs and HUD-zone exclusion. Only temporary files are written.
        with tempfile.TemporaryDirectory() as temp:
            perception.import_frame(arc, manifest, Path(temp))
        labels = json.loads(arc.read("labels.json"))
        result["perception_status"] = manifest["status"]
        result["perception_errors"] = sorted(manifest.get("errors", {}))
        result["page_type"] = (manifest.get("page_plan") or {}).get("page_type")
        result["supported_instances"] = len(labels.get("supported_instance_ids", []))
        for key, filename in MAPS.items():
            default = "available" if filename in arc.namelist() else "missing"
            state = (manifest.get("modalities") or {}).get(key, {}).get("status", default)
            result[key] = state
            if state != "available":
                if state != "not_applicable":
                    result["warnings"].append(key + "_" + state)
                continue
            if key == "depth":
                depth = np.load(BytesIO(arc.read(filename)), allow_pickle=False)
                finite = depth[np.isfinite(depth)]
                result["depth_valid_fraction"] = round(finite.size/depth.size, 5)
                if finite.size:
                    result["depth_range"] = [float(finite.min()), float(finite.max())]
                if not finite.size or finite.min() == finite.max():
                    result["warnings"].append("depth_has_no_variation")
            else:
                with Image.open(BytesIO(arc.read(filename))) as im:
                    ids = np.asarray(im)
                    unique = np.unique(ids)
                    result[key+"_count"] = int(np.count_nonzero(unique))
                    result[key+"_fraction"] = round(np.count_nonzero(ids)/ids.size, 5)
                    if key == "semantic" and not np.any(ids):
                        result["warnings"].append("semantic_empty")
        result["semantic_names"] = [r["name"] for r in labels["semantic_classes"].values()]
        result["instance_names"] = dict(Counter(r["category"] for r in labels["instances"]))


def inspect_labels(archive, result, unchanged):
    size = result["size"]
    identity = result["case_id"], result["image_sha256"]
    check(len(archive.namelist()) == len(set(archive.namelist())), "duplicate file in export")
    check(archive.testzip() is None, "CRC mismatch")
    m = json.loads(archive.read("manifest.json"))
    check((m["case_id"], m["image_sha256"]) == identity and size == m["image_size"], "manifest mismatch")
    check(digest(archive.read("image.png")) == identity[1], "RGB differs from exported image")
    result.update(annotation_status=m["status"], annotation_errors=sorted(m.get("errors", {})),
                  perception_status=m["perception_status"])
    if m["status"] != "ready":
        result["warnings"].append("annotations_" + m["status"])
    ocr = json.loads(archive.read("ocr.json"))
    reading = ocr.get("hud") or {}
    if reading:
        check((reading["case_id"], reading["image_sha256"]) == identity and reading["image_size"] == size,
              "HUD from another frame")
    words, verified = ocr.get("words", []), ocr.get("verified_hud_numbers", [])
    result.update(ocr_count=len(words), hud_count=len(verified), ocr_source=ocr.get("word_source"),
                  ocr_status=ocr.get("word_status"), hud_checks=len(ocr.get("numeric_checks", [])),
                  hud_fields=len(reading.get("fields", [])))
    if not words:
        result["warnings"].append("no_ocr_text")
    for name, rows, key in (("ocr", words, "text"), ("hud", verified, "raw_text")):
        check(all(valid_box(r["bbox_xyxy"], *size) for r in rows), f"{name}: invalid box")
        exact, token, hits = matches(rows, key, result["expected"])
        result[name+"_exact"] = exact
        result[name+"_token"] = token
        result[name+"_hits"] = hits
        result[name+"_unchanged_exact"] = matches(rows, key, unchanged)[0]
    if result["expected"] is not None and not (result["ocr_token"] or result["hud_token"]):
        result["warnings"].append("requested_literal_not_found")
    for field in reading.get("fields", []):
        if field.get("bbox_xyxy") is not None:
            check(valid_box(field["bbox_xyxy"], *size), "invalid HUD field box")

    people = json.loads(archive.read("players.json"))
    if "case_id" in people or people.get("objects"):
        check((people["case_id"], people["image_sha256"]) == identity, "people from another frame")
    check(all(valid_box(r["bbox_xyxy"], *size) for r in people.get("objects", [])), "invalid person box")
    result["player_coverage"] = people.get("coverage")
    players = [r for r in people.get("objects", []) if r["status"] == "supported" and r["category"] == "player"]
    result["player_yolo_count"] = verify_yolo(archive, "yolo", m["yolo_available"], players, ["player"], size)
    check(result["player_yolo_count"] == m["yolo_player_count"], "player export count mismatch")
    if "targets.json" in archive.namelist():
        targets = json.loads(archive.read("targets.json"))
        annotation_targets.validate_export(targets, m["annotation_policy"], *identity, size)
        rows = targets["objects"]
        check(m["target_classes"] == targets["classes"] and m["target_count"] == len(rows)
              and targets["yolo_available"] == m["target_yolo_available"], "target count or schema mismatch")
        check(all(valid_box(r["bbox_xyxy"], *size) for r in rows), "invalid target box")
        result.update(target_count=len(rows), target_yolo=targets["yolo_available"],
                      scope=targets["scope"], target_classes=dict(Counter(r["category"] for r in rows)),
                      review_reasons=targets["review_reasons"], not_seen=len(targets["not_seen"]),
                      tracks=dict(Counter(r["track_status"] for r in rows)),
                      track_ids=[r["track_id"] for r in rows],
                      matched_ids=[r["track_id"] for r in rows if r["track_status"] == "matched"],
                      tracked_parent=targets.get("parent_case_id"),
                      tracked_parent_sha=targets.get("parent_image_sha256"))
        result["target_yolo_count"] = verify_yolo(archive, "targets_yolo", targets["yolo_available"],
                                                  rows, targets["classes"], size)
        if result["review_reasons"]:
            result["warnings"].append("target_review")
    else:
        check(not m.get("annotation_policy"), "missing targets.json")
        result["warnings"].append("legacy_export_no_targets")
    inspect_perception(archive, result)


def inspect_stage(folder, stage, expected, unchanged):
    result = dict(stage=stage, expected=expected, readback="missing", warnings=[], errors=[],
                  target_yolo=None, target_count=None, review_reasons=[], annotation_status=None,
                  ocr_count=None, hud_count=None, ocr_exact=None, hud_exact=None, ocr_token=None,
                  hud_token=None, **dict.fromkeys(MAPS, "missing"))
    try:
        png, case, archive = (folder / (stage+suffix) for suffix in (".png", "-case.json", ".zip"))
        result["missing_files"] = [p.name for p in (png, case, archive) if not p.is_file()]
        if not png.is_file():
            return result
        frame = png.read_bytes()
        with Image.open(BytesIO(frame), formats=("PNG",)) as image:
            image.load()
            result.update(image_sha256=digest(frame), size=list(image.size))
        if not case.is_file():
            return result
        c = json.loads(case.read_bytes())
        result.update(case_id=c["id"], parent_case_id=c.get("parent_case_id"), before_sha256=c.get("before_sha256"))
        check(c["after_sha256"] == result["image_sha256"] and [c["width"], c["height"]] == result["size"],
              "case/image mismatch")
        if not archive.is_file():
            return result
        result["archive_sha256"] = digest(archive.read_bytes())
        with ZipFile(archive) as z:
            inspect_labels(z, result, unchanged)
        result["readback"] = "passed"
    except Exception as exc:
        result["readback"] = "failed"
        result["errors"].append(f"{type(exc).__name__}: {exc}")
    return result


def inspect_samples(root, folder):
    """Decode again to bind each sample and the edit input to the original clip."""
    import imageio_ffmpeg as ff

    result = {"readback": "missing", "samples_checked": 0, "middle_is_input": None}
    try:
        receipt = json.loads((folder/"clip.json").read_bytes())
        tid = receipt["task_id"]
        check(re.fullmatch(r"task-[0-9a-f]{32}", tid), "unexpected video task ID")
        src = root/"w"/"videos"/tid/"clip.mp4"
        check(src.stat().st_size == receipt["size"] and digest(src.read_bytes()) == receipt["sha256"],
              "video file does not match its receipt")
        data = json.loads((folder/"sample.json").read_bytes())
        count, fps = data["count"], data["fps"]
        result.update(sha256=receipt["sha256"], frames=count, fps=fps, seconds=count/fps,
                      initial_analysis=receipt["annotations"]["status"])
        positions = {0:"first", count//2:"middle", count-1:"last"}
        with closing(ff.read_frames(str(src), pix_fmt="rgb24")) as frames:
            metadata = next(frames)
            check(list(metadata["size"]) == data["size"] and fps == metadata["fps"], "video dimensions or fps differ")
            seen = 0
            for index, pixels in enumerate(frames):
                seen += 1
                if index not in positions:
                    continue
                name = positions[index]
                sample = data["samples"][name]
                check(sample["index"] == index and abs(sample["time_s"]-index/fps) < 1e-6, "wrong sample time")
                check(digest(pixels) == sample["rgb_sha256"], "decoded frame hash differs from sample")
                with Image.open(folder/(name+".png")) as png:
                    check(png.size == metadata["size"] and png.convert("RGB").tobytes() == pixels,
                          "sample PNG does not represent the expected frame")
                result["samples_checked"] += 1
                if name == "middle" and (folder/"generated.png").exists():
                    with Image.open(folder/"generated.png") as png:
                        result["middle_is_input"] = png.size == metadata["size"] and png.convert("RGB").tobytes() == pixels
                        check(result["middle_is_input"], "edit input differs from decoded middle frame")
            check(seen == count and result["samples_checked"] == 3, "unexpected decoded frame count")
        result["readback"] = "passed"
    except FileNotFoundError as exc:
        result["missing_file"] = Path(exc.filename).name
    except Exception as exc:
        result.update(readback="failed", error=f"{type(exc).__name__}: {exc}")
    return result


def inspect_pair(root, row):
    key = row["id"]
    check(re.fullmatch(r"[A-Za-z0-9_-]+", key), "invalid ID")
    folder = root / "games" / key
    pair = {k:row.get(k) for k in ("id", "game", "group_kind", "target", "unchanged", "visual_change")}
    if not pair["group_kind"]:
        pair["group_kind"] = "fictional" if row.get("fictional") else "real"
    if pair["group_kind"] == "video":
        pair["video"] = inspect_samples(root, folder)
    for stage, field in zip(STAGES, ("before", "after")):
        pair[stage] = inspect_stage(folder, stage, row.get(field), row.get("unchanged"))
    a, b = pair["generated"], pair["edited"]
    pair["lineage_ok"] = None
    if a.get("case_id") and b.get("case_id"):
        pair["lineage_ok"] = b["parent_case_id"] == a["case_id"] and b["before_sha256"] == a["image_sha256"]
        if b.get("tracked_parent"):
            pair["tracking_ok"] = (b["tracked_parent"] == a["case_id"]
                                   and b["tracked_parent_sha"] == a["image_sha256"]
                                   and set(b["matched_ids"]).issubset(a.get("track_ids", [])))
        if a["size"] == b["size"]:
            with Image.open(folder/"generated.png") as old, Image.open(folder/"edited.png") as new:
                diff = np.abs(np.asarray(old.convert("RGB"), dtype=np.int16)
                              - np.asarray(new.convert("RGB"), dtype=np.int16))
                pair["changed_pixel_fraction"] = round(float(np.mean(np.any(diff != 0, axis=-1))), 6)
                pair["rgb_mae_255"] = round(float(np.mean(diff)), 4)
        else:
            pair["size_changed"] = True
    return pair


def summarize(pairs):
    stages = [p[k] for p in pairs for k in STAGES]
    good = [s for s in stages if s["readback"] == "passed"]
    summary = dict(pairs=len(pairs), frames=len(stages), decoded_images=sum("size" in s for s in stages),
                   lineage_ok=sum(p["lineage_ok"] is True for p in pairs),
                   changed_size=sum(bool(p.get("size_changed")) for p in pairs),
                   tracking_mismatches=sum(p.get("tracking_ok") is False for p in pairs),
                   complete_pairs=sum(p["lineage_ok"] and all(p[k]["readback"] == "passed" for k in STAGES)
                                      or 0 for p in pairs),
                   readback=dict(Counter(s["readback"] for s in stages)))
    for key in ("annotation_status", "perception_status", *MAPS):
        summary[key] = dict(Counter(s[key] for s in good))
    for key in ("ocr_count", "hud_count", "target_count", "target_yolo_count", "player_yolo_count"):
        summary[key] = sum(s.get(key) or 0 for s in good)
    summary["target_review_frames"] = sum(bool(s["review_reasons"]) for s in good)
    summary["target_yolo_frames"] = sum(s["target_yolo"] is True for s in good)
    clips = [p["video"] for p in pairs if "video" in p]
    if clips:
        summary["clips"] = dict(readback=dict(Counter(v["readback"] for v in clips)),
                                samples_checked=sum(v["samples_checked"] for v in clips),
                                middle_is_input=sum(v["middle_is_input"] is True for v in clips),
                                idle_at_generation=sum(v.get("initial_analysis") == "idle" for v in clips))
    summary["warnings"] = dict(Counter(value for s in good for value in s["warnings"]))
    for key in ("ocr_exact", "hud_exact", "ocr_token", "hud_token"):
        summary[key] = dict(hits=sum(s[key] is True for s in good), tested=sum(s[key] is not None for s in good))
    summary["either_token"] = sum(bool(s["ocr_token"] or s["hud_token"]) for s in good)
    summary["either_exact"] = sum(bool(s["ocr_exact"] or s["hud_exact"]) for s in good)
    summary["literal_both_stages"] = sum(
        all(p[k]["readback"] == "passed" and (p[k]["ocr_exact"] or p[k]["hud_exact"]) for k in STAGES)
        for p in pairs)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--only", action="append", default=[])
    args = parser.parse_args()
    rows = json.loads((args.run/"prompts.json").read_text(encoding="utf-8-sig"))
    check(len(set(r["id"] for r in rows)) == len(rows), "duplicate prompt IDs")
    check(not set(args.only) - {r["id"] for r in rows}, "unknown --only ID")
    pairs = [inspect_pair(args.run, row) for row in rows if not args.only or row["id"] in args.only]
    summary = summarize(pairs)
    groups = {kind:summarize([p for p in pairs if p["group_kind"] == kind])
              for kind in sorted({p["group_kind"] for p in pairs})}
    report = dict(notes=[
        "Passed = exported data read back and validated structurally. Modalities and annotation statuses are separate.",
        "Only passed packages contribute to signal counts. No ground-truth accuracy or ownership claims.",
        "Exact = NFC, trim, case and punctuation preserved across one entire OCR span or verified HUD raw_text.",
        "Token = same literal bounded by non-ASCII-alphanumeric characters within a single span. May be unrelated.",
        "Changed pixels and mean absolute RGB difference measure change magnitude, not compliance."
    ], summary=summary, groups=groups, pairs=pairs)
    if args.output:
        dest = args.output.resolve()
        check(dest.suffix == ".json" and dest.name != "prompts.json"
              and not dest.is_relative_to((args.run/"games").resolve()), "use a separate output JSON")
        dest.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(any(s["readback"] == "failed" for p in pairs for s in (p["generated"], p["edited"]))
               or any(p.get("video", {}).get("readback") == "failed" for p in pairs)
               or any(p["lineage_ok"] is False or p.get("tracking_ok") is False for p in pairs))


if __name__ == "__main__":
    raise SystemExit(main())
