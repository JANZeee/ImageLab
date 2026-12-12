"""Verify OCR, player boxes and perception against every packed RGB frame."""
import argparse
import json
from collections import Counter
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from PIL import Image

from audit_batch import MAPS, STAGES, require, valid_box
from game_edit import perception
from game_edit.catalog import digest
from game_edit.frame_annotations import COORDINATES
from game_edit.workflow import write_json


def audit_frame(package, slug, stage):
    path = f"games/{slug}/{stage}"
    case = json.loads(package.read(path + "-case.json"))
    rgb = package.read(path + ".png")
    sha = digest(rgb)
    with Image.open(BytesIO(rgb)) as image:
        image.load()
        width, height = image.size
    size = [width, height]
    with ZipFile(BytesIO(package.read(path + ".zip"))) as frame:
        manifest = json.loads(frame.read("manifest.json"))
        cid = case["id"]
        require(frame.read("image.png") == rgb and case["after_sha256"] == sha, "RGB differs from case or frame ZIP.")
        require((manifest["case_id"], manifest["image_sha256"], manifest["image_size"]) == (cid, sha, size),
                "Frame manifest does not identify the RGB.")
        require((manifest["schema_version"], manifest["coordinate_system"]) == (1, COORDINATES),
                "Unsupported frame schema or coordinate convention.")
        ocr = json.loads(frame.read(manifest["ocr"]))
        players = json.loads(frame.read(manifest["players"]))
        require((players["case_id"], players["image_sha256"], players["image_size"], players["coordinate_system"]) ==
                (cid, sha, size, COORDINATES), "Player labels do not identify the RGB.")
        hud = ocr["hud"]
        if hud is not None:
            require((hud["case_id"], hud["image_sha256"], hud["image_size"]) == (cid, sha, size),
                    "HUD report does not identify the RGB.")
            require(all(row.get("bbox_xyxy") is None or valid_box(row["bbox_xyxy"], width, height)
                        for row in hud["fields"] if row["status"] == "observed"), "Invalid observed HUD bounds.")

        words = ocr["words"]
        require(all(isinstance(row["text"], str) and row["text"].strip() and row.get("crop_reading") for row in words),
                "Confirmed words require a transcription and crop reading.")
        numbers = ocr["verified_hud_numbers"]
        objects = players["objects"]
        groups = {"words": words, "unresolved": ocr["unresolved_words"], "verified HUD": numbers, "players": objects}
        for key, rows in groups.items():
            require(all(valid_box(row["bbox_xyxy"], width, height) for row in rows), f"Invalid {key} bounds.")
        require(all(valid_box(row["proposal_bbox_xyxy"], width, height) for row in words), "Invalid OCR proposal bounds.")
        require(len({row["id"] for row in objects}) == len(objects), "Duplicate player IDs.")
        supported = [row for row in objects if row["status"] == "supported"]
        eligible = players["coverage"] == "supported" and all(
            row["status"] == "supported" or row["category"] == "non_player" for row in objects)
        require(eligible == manifest["yolo_available"] == ("yolo/labels/image.txt" in frame.namelist()),
                "YOLO availability disagrees with player review.")
        require(manifest["yolo_player_count"] == (len(supported) if eligible else 0), "YOLO manifest count mismatch.")
        if eligible:
            require(frame.read("yolo/classes.txt").decode().splitlines() == ["player"], "Unexpected YOLO classes.")
            rows = frame.read("yolo/labels/image.txt").decode().splitlines()
            for line, row in zip(rows, supported, strict=True):
                category, x, y, w, h = line.split()
                x, y, w, h = map(float, (x, y, w, h))
                require(category == "0" and 0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1,
                        "YOLO class or normalized values are invalid.")
                box = ((x-w/2)*width, (y-h/2)*height, (x+w/2)*width, (y+h/2)*height)
                require(all(abs(actual-expected) < .001 for actual, expected in zip(box, row["bbox_xyxy"], strict=True)),
                        "YOLO coordinates fail round trip to RGB pixels.")

        with ZipFile(BytesIO(frame.read(manifest["perception"]))) as dense:
            dense_manifest = json.loads(dense.read("manifest.json"))
            require(dense.read("rgb.png") == rgb and dense_manifest["case_id"] == cid,
                    "Perception archive is for a different RGB.")
            with TemporaryDirectory() as temporary:
                perception.import_frame(dense, dense_manifest, Path(temporary))
            maps = {key: {"status": dense_manifest["modalities"][key]["status"], "file": name in dense.namelist()}
                    for key, name in MAPS.items()}

    return {"game_id": slug, "stage": stage, "case_id": cid, "sha256": sha, "size": size,
            "parent_case_id": case.get("parent_case_id"), "before_sha256": case.get("before_sha256"),
            "annotation_status": manifest["status"], "errors": manifest["errors"],
            "ocr_word_status": ocr["word_status"], "ocr_word_model": ocr["word_model"],
            "ocr_words": len(words), "unresolved_words": len(ocr["unresolved_words"]), "verified_hud": len(numbers),
            "player_provider": players["provider"], "player_model": players["model"],
            "player_review_model": players.get("review_model"), "player_coverage": players["coverage"],
            "player_candidates": len(objects), "supported_players": len(supported),
            "yolo_available": eligible, "yolo_rows": manifest["yolo_player_count"], "maps": maps}


def audit_archive(archive, output):
    rows, problems = [], []
    pairs = 0
    with ZipFile(archive) as package:
        require(package.testzip() is None, "Batch ZIP failed CRC validation.")
        plan = json.loads(package.read("prompts.json"))
        seen = set()
        for game in plan:
            slug = game["id"]
            pair = {}
            for stage in STAGES:
                try:
                    row = audit_frame(package, slug, stage)
                    require(row["case_id"] not in seen, "Case was reused across different exported frames.")
                    seen.add(row["case_id"])
                    rows.append(row)
                    pair[stage] = row
                except (BadZipFile, ValueError, KeyError, TypeError, OSError) as error:
                    problems.append({"game_id": slug, "stage": stage, "error": str(error)})
            if len(pair) == 2:
                parent, child = pair["generated"], pair["edited"]
                if (child["parent_case_id"], child["before_sha256"]) == (parent["case_id"], parent["sha256"]):
                    pairs += 1
                else:
                    problems.append({"game_id": slug, "error": "Edit points to the wrong parent RGB."})
    by_stage = {}
    for stage in STAGES:
        group = [row for row in rows if row["stage"] == stage]
        by_stage[stage] = {"validated": len(group), "annotation_status": Counter(r["annotation_status"] for r in group),
                           "ocr_status": Counter(r["ocr_word_status"] for r in group),
                           "player_review_status": Counter(r["player_coverage"] for r in group)}
    summary = {"expected_frames": len(plan)*2, "validated_frames": len(rows), "validated_pairs": pairs,
               "frames_with_words": sum(r["ocr_words"] > 0 for r in rows),
               "yolo_with_boxes": sum(r["yolo_available"] and r["yolo_rows"] > 0 for r in rows),
               "yolo_empty": sum(r["yolo_available"] and r["yolo_rows"] == 0 for r in rows),
               "yolo_omitted": sum(not r["yolo_available"] for r in rows),
               "maps_with_files": {key: sum(row["maps"][key]["file"] for row in rows) for key in MAPS},
               **{key: sum(row[key] for row in rows) for key in
                  ("ocr_words", "unresolved_words", "verified_hud", "player_candidates", "supported_players", "yolo_rows")},
               "by_stage": by_stage}
    write_json(output, {"summary": summary, "frames": rows, "problems": problems})
    print(json.dumps(summary, ensure_ascii=False))
    if problems:
        print(json.dumps(problems, ensure_ascii=False))
    return not problems


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raise SystemExit(0 if audit_archive(args.archive, args.output) else 1)
