"""Package edited outputs or summarize official GEdit-Bench subject-add/en scores."""

import argparse
import csv
import hashlib
import json
import math
import re
import sys
import tempfile
from collections import Counter, defaultdict
from io import BytesIO, StringIO
from pathlib import Path
from statistics import fmean

from PIL import Image

MANIFEST = Path(__file__).resolve().parents[1] / "benchmarks" / "gedit-subject-add.en.json"
FORMATS = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
JUDGES = ("qwen25vl", "gpt4o")  # Official --backbone identifiers.


def _frozen_slice():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    keys = data["keys"]
    if (len(keys) != 60 or len(set(keys)) != 60 or data["count"] != len(keys)
            or data["task_type"] != "subject-add" or data["instruction_language"] != "en"):
        raise ValueError("冻结的 GEdit 英文主体添加切片无效。")
    metadata = {field: data[field] for field in ("dataset", "revision", "split", "task_type", "instruction_language")}
    return keys, metadata


def pack_results(source: Path, output: Path, method: str) -> dict:
    """Preserve submitted image bytes, stage atomically and freeze a receipt per method."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", method):
        raise ValueError("方法名可使用英文字母、数字、点、连字符和下划线，首字符需为字母或数字。")
    keys, metadata = _frozen_slice()
    submitted = {}
    ignored = []
    for path in sorted(source.iterdir()):
        if not path.is_file() or path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
            continue
        if path.stem not in keys:
            ignored.append(path.name)
            continue
        if path.stem in submitted:
            raise ValueError(f"同一任务存在多份图片：{path.stem}")
        submitted[path.stem] = path

    output.mkdir(parents=True, exist_ok=True)
    destination = output / method
    layout = Path("fullset") / "subject-add" / "en"
    with tempfile.TemporaryDirectory(dir=output) as temp:
        staged = Path(temp) / method
        image_dir = staged / layout
        image_dir.mkdir(parents=True)
        entries = []
        for key in keys:
            if key not in submitted:
                continue
            content = submitted[key].read_bytes()
            with Image.open(BytesIO(content), formats=list(FORMATS)) as image:
                if getattr(image, "is_animated", False):
                    raise ValueError(f"{key} 需要单帧图片。")
                image.load()
                filename = key + FORMATS[image.format]
                entries.append({"key": key, "file": filename, "sha256": hashlib.sha256(content).hexdigest(),
                                "size": list(image.size)})
            (image_dir / filename).write_bytes(content)
        receipt = {**metadata, "method": method, "total": len(keys), "packed": len(entries),
                   "coverage": len(entries) / len(keys), "missing_keys": [k for k in keys if k not in submitted],
                   "files": entries}
        receipt_path = staged / "pack.json"
        receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if destination.exists():
            prior = destination / "pack.json"
            existing_dir = destination / layout
            if (not prior.is_file() or prior.read_bytes() != receipt_path.read_bytes()
                    or not existing_dir.is_dir()
                    or {p.name for p in existing_dir.iterdir()} != {e["file"] for e in entries}
                    or any(hashlib.sha256((existing_dir / e["file"]).read_bytes()).hexdigest() != e["sha256"]
                           for e in entries)):
                raise ValueError("已有同名提交且内容或摘要不一致，请使用新的方法名或输出目录。")
        else:
            staged.rename(destination)
    return {**receipt, "ignored_files": ignored, "receipt": str(destination / "pack.json")}


def summarize_scores(path: Path, judge: str) -> dict:
    """Aggregate one upstream CSV. Ambiguous duplicate keys contribute no score."""
    if judge not in JUDGES or (path.parent.name in JUDGES and path.parent.name != judge):
        raise ValueError("评审器须与官方 CSV 的 backbone 一致。")
    keys, metadata = _frozen_slice()
    content = path.read_bytes()
    reader = csv.DictReader(StringIO(content.decode("utf-8-sig"), newline=""))
    required = {"key", "instruction_language", "sementics_score", "quality_score"}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError("CSV 缺少官方评分字段 key / instruction_language / sementics_score / quality_score。")
    rows = list(reader)
    entries = defaultdict(list)
    bad = []
    ignored_languages = Counter()
    for line, row in enumerate(rows, 2):
        key = (row["key"] or "").strip()
        if any(row.get(name) and row[name].strip() != judge for name in ("backbone", "judge")):
            raise ValueError("同一文件包含与声明不一致的评审器，请分文件统计。")
        lang = (row["instruction_language"] or "").strip()
        if lang == "cn":
            ignored_languages[lang] += 1
            continue
        if lang != "en" or key not in keys:
            bad.append({"row": line, "key": key, "reason": "unknown_language" if lang != "en" else "unknown_key"})
            continue
        entries[key].append((line, row))
    valid = {}
    for key, group in entries.items():
        if len(group) != 1:
            bad.extend({"row": line, "key": key, "reason": "duplicate_key"} for line, _ in group)
            continue
        line, row = group[0]
        try:
            sc, pq = float(row["sementics_score"]), float(row["quality_score"])
        except (TypeError, ValueError):
            sc = pq = float("nan")
        if not 0 <= sc <= 10 or not 0 <= pq <= 10:
            bad.append({"row": line, "key": key, "reason": "invalid_score"})
            continue
        valid[key] = {"SC": sc, "PQ": pq, "O": math.sqrt(sc * pq)}
    return {
        **metadata, "judge_backbone": judge, "csv_sha256": hashlib.sha256(content).hexdigest(),
        "total": len(keys), "scored": len(valid), "coverage": len(valid) / len(keys),
        "scores": {name: fmean(row[name] for row in valid.values()) if valid else None for name in ("SC", "PQ", "O")},
        "missing_keys": [key for key in keys if key not in valid],
        "ignored_languages": dict(ignored_languages), "bad_rows": bad, "per_key": valid,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="准备 GEdit-Bench subject-add 英文提交，或汇总官方打分 CSV。")
    commands = parser.add_subparsers(dest="command", required=True)
    pack = commands.add_parser("pack", help="按官方目录组织候选图片")
    pack.add_argument("--input", type=Path, required=True)
    pack.add_argument("--output", type=Path, required=True)
    pack.add_argument("--method", required=True)
    score = commands.add_parser("score", help="汇总单个评审器的官方 CSV")
    score.add_argument("--csv", type=Path, required=True)
    score.add_argument("--judge", choices=JUDGES, required=True)
    score.add_argument("--output", type=Path, help="将完整报告写入一个新的 JSON 文件")
    args = parser.parse_args(argv)
    try:
        if args.command == "pack":
            result = pack_results(args.input, args.output, args.method)
            print(json.dumps({k: v for k, v in result.items() if k not in ("files", "missing_keys")},
                             ensure_ascii=False, indent=2))
        else:
            result = summarize_scores(args.csv, args.judge)
            text = json.dumps(result, ensure_ascii=False, indent=2)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                with args.output.open("x", encoding="utf-8") as out:
                    out.write(text + "\n")
            print(text)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
