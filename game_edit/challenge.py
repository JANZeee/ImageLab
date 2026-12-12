"""Evaluate two frozen localizers on the same untouched public pairs."""

import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

from .catalog import Catalog
from .experiment import run_experiment
from .workflow import write_json

FROZEN_METHODS = {
    "baseline": (
        "components",
        {"channel_threshold": 24, "closing_window": 5, "min_area_px": 48},
    ),
    "candidate": (
        "hysteresis-components",
        {
            "channel_threshold": 24,
            "low_threshold": 4,
            "closing_window": 5,
            "min_area_px": 48,
        },
    ),
}
SCORE_FIELDS = ("tp", "fp", "fn")
COMPARISONS = {
    "v1-v2": FROZEN_METHODS,
    "v2-v3": {
        "baseline": FROZEN_METHODS["candidate"],
        "candidate": (
            "object-regions",
            {
                "channel_threshold": 24,
                "low_threshold": 4,
                "closing_window": 5,
                "min_area_px": 12,
                "blur_radius": 3,
            },
        ),
    },
}


def latest_challenge(catalog: Catalog, comparison: str) -> dict | None:
    if comparison not in COMPARISONS:
        raise ValueError("未知的冻结对照。")
    paths = sorted(
        (catalog.runs / "challenges").glob("*.json"),
        key=lambda path: path.stat().st_mtime_ns,
        reverse=True,
    )
    for path in paths:
        item = json.loads(path.read_text(encoding="utf-8"))
        if item.get("comparison_id", "v1-v2") == comparison:
            return item
    return None


def micro_f1(tp: int, fp: int, fn: int) -> float | None:
    total = 2 * tp + fp + fn
    return 2 * tp / total if total else None


def summarize(rows: list[dict], method: str) -> dict:
    scored = [r for r in rows if r[method] is not None]
    tp, fp, fn = (sum(r[method][key] for r in scored) for key in SCORE_FIELDS)
    negatives = [r for r in scored if r[method]["tp"] + r[method]["fn"] == 0]
    return {
        "cases": len(rows),
        "scored": len(scored),
        "reference_count": tp + fn,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "f1": micro_f1(tp, fp, fn),
        "negative_cases": len(negatives),
        "negative_cases_with_false_alarms": sum(r[method]["fp"] > 0 for r in negatives),
    }


def paired_scene_interval(
    rows: list[dict], *, draws: int = 2000, seed: int = 7061
) -> dict:
    groups = defaultdict(list)
    for row in rows:
        if row["candidate"] is not None:
            groups[row["scene_group"]].append(row)
    scores = []
    for key in sorted(groups):
        totals = [summarize(groups[key], method) for method in FROZEN_METHODS]
        scores.append([tuple(total[k] for k in SCORE_FIELDS) for total in totals])
    rng = random.Random(seed)
    deltas = []
    if len(scores) >= 2:
        for _ in range(draws):
            sample = rng.choices(scores, k=len(scores))
            values = [
                micro_f1(*map(sum, zip(*(pair[m] for pair in sample)))) for m in (0, 1)
            ]
            if None not in values:
                deltas.append(values[1] - values[0])
    deltas.sort()
    return {
        "unit": "scene_group",
        "groups": len(groups),
        "seed": seed,
        "requested_draws": draws,
        "defined_draws": len(deltas),
        "percentile_95_delta_f1": (
            [deltas[int((len(deltas) - 1) * q)] for q in (0.025, 0.975)]
            if deltas
            else None
        ),
    }


def run_challenge(
    catalog: Catalog, split: str = "test", comparison: str = "v1-v2"
) -> tuple[Path, dict]:
    if comparison not in COMPARISONS:
        raise ValueError("未知的冻结对照。")
    methods = COMPARISONS[comparison]
    with catalog.snapshot(include_local=False) as snapshot:
        cases = {
            c["id"]: c
            for c in json.loads((snapshot / "pairs.json").read_text(encoding="utf-8"))[
                "cases"
            ]
        }
        reports = {
            role: run_experiment(
                snapshot, catalog.runs, name, split, params_override=params
            )
            for role, (name, params) in methods.items()
        }
    baseline, candidate = reports["baseline"], reports["candidate"]
    if baseline["input_sha256"] != candidate["input_sha256"]:
        raise ValueError("两次实验的输入指纹不同。")
    rows = []
    for a, b in zip(baseline["per_case"], candidate["per_case"], strict=True):
        if a["case_id"] != b["case_id"] or a["label_revision"] != b["label_revision"]:
            raise ValueError("配对实验的案例或参考版本不一致。")
        case = cases[a["case_id"]]
        row = {
            "id": a["case_id"],
            "scene_group": case["scene_group"],
            "task_scope": case.get("task_scope")
            or case.get("operation")
            or "unspecified",
        }
        for role, record in (("baseline", a), ("candidate", b)):
            metrics = record["metrics"]
            row[role] = (
                {key: metrics[key] for key in SCORE_FIELDS}
                if metrics is not None
                else None
            )
            if metrics is not None and metrics["tp"] + metrics["fn"] == 0:
                width, height = record["size"]
                areas = [
                    (x1 - x0) * (y1 - y0)
                    for x0, y0, x1, y1 in (
                        prediction["bbox_xyxy"] for prediction in record["predictions"]
                    )
                ]
                row[role]["largest_false_box_image_fraction"] = max(
                    areas, default=0
                ) / (width * height)
        rows.append(row)
    by_task = {
        name: {
            role: summarize([r for r in rows if r["task_scope"] == name], role)
            for role in methods
        }
        for name in sorted({r["task_scope"] for r in rows})
    }
    result = {
        "id": uuid4().hex,
        "protocol": "frozen-transfer-v1",
        "comparison_id": comparison,
        "split": split,
        "created_at": candidate["created_at"],
        "model_calls": 0,
        "dataset_manifest_sha256": hashlib.sha256(
            (catalog.dataset / "pairs.json").read_bytes()
        ).hexdigest(),
        "input_sha256": candidate["input_sha256"],
        "local_overrides_included": False,
        "methods": {
            role: {
                k: report[k]
                for k in ("id", "strategy", "strategy_revision", "params", "aggregate")
            }
            for role, report in reports.items()
        },
        "summary": {role: summarize(rows, role) for role in reports},
        "positive_only": {
            role: summarize(
                [
                    r
                    for r in rows
                    if r[role] is not None and r[role]["tp"] + r[role]["fn"] > 0
                ],
                role,
            )
            for role in reports
        },
        "by_task": by_task,
        "paired_bootstrap": paired_scene_interval(rows),
        "per_case": rows,
    }
    path = catalog.runs / "challenges" / (result["id"] + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, result)
    return path, result
