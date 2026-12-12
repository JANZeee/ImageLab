"""Replay fixed image pairs and score class-agnostic boxes against independent labels."""

import hashlib
import json
import os
import re
import tempfile
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from PIL import Image, ImageChops, ImageOps
from PIL import __version__ as pillow_version

from .catalog import SINGLE_FRAME_KINDS
from .grounding import STRATEGIES, Box, max_channel_change

SPLITS = ("all", "dev", "test")
EXTERNAL_STRATEGY = "external"
PROTOCOL = "paired-grounding-v1"
IOU_THRESHOLD = 0.5
TRUSTED_REGIONS = {"predeclared_region", "upstream_edit_region"}
SCORES = ("precision", "recall", "f1", "mean_iou", "background_preservation")


def _ratio(count: float, total: int):
    return count / total if total else None


def _iou(a: Box, b: Box) -> float:
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return intersection / (area_a + area_b - intersection)


def _assignment(rows: int, cols: int, cost: Callable[[int, int], float]) -> list[tuple[int, int]]:
    """Minimum-cost rectangular assignment using linear working space."""
    row_price = [0.0] * (rows + 1)
    col_price = [0.0] * (cols + 1)
    owner = [0] * (cols + 1)
    previous = [0] * (cols + 1)
    for row in range(1, rows + 1):
        owner[0] = row
        slack = [float("inf")] * (cols + 1)
        visited = [False] * (cols + 1)
        col = 0
        while owner[col]:
            visited[col] = True
            active_row = owner[col]
            step = float("inf")
            next_col = 0
            for j in range(1, cols + 1):
                if visited[j]:
                    continue
                reduced = cost(active_row - 1, j - 1) - row_price[active_row] - col_price[j]
                if reduced < slack[j]:
                    slack[j], previous[j] = reduced, col
                if slack[j] < step:
                    step, next_col = slack[j], j
            for j in range(cols + 1):
                if visited[j]:
                    row_price[owner[j]] += step
                    col_price[j] -= step
                else:
                    slack[j] -= step
            col = next_col
        while col:
            predecessor = previous[col]
            owner[col] = owner[predecessor]
            col = predecessor
    return [(owner[j] - 1, j - 1) for j in range(1, cols + 1) if owner[j]]


def _candidate_groups(predictions: list[Box], references: list[Box]):
    """Disconnected match groups can be optimized independently. Keep no dense overlap matrix."""
    by_area = sorted(((b[2] - b[0]) * (b[3] - b[1]), i) for i, b in enumerate(predictions))
    areas = [area for area, _ in by_area]
    parents = {}

    def root(node):
        parents.setdefault(node, node)
        while parents[node] != node:
            parents[node] = parents[parents[node]]
            node = parents[node]
        return node

    for ref, box in enumerate(references):
        area = (box[2] - box[0]) * (box[3] - box[1])
        # Even a fully contained smaller box cannot clear the threshold outside this range.
        start = bisect_left(areas, area * IOU_THRESHOLD)
        end = bisect_right(areas, area / IOU_THRESHOLD)
        for index in range(start, end):
            pred = by_area[index][1]
            if _iou(box, predictions[pred]) >= IOU_THRESHOLD:
                parents[root(~pred)] = root(ref)

    groups = {}
    for node in parents:
        ref_ids, pred_ids = groups.setdefault(root(node), ([], []))
        if node >= 0:
            ref_ids.append(node)
        else:
            pred_ids.append(~node)
    return groups.values()


def _match_group(predictions, references, ref_ids, pred_ids):
    rows, columns = (ref_ids, pred_ids) if len(ref_ids) <= len(pred_ids) else (pred_ids, ref_ids)

    def indices(i, j):
        return (rows[i], columns[j]) if rows is ref_ids else (columns[j], rows[i])

    def cost(i, j):
        ref, pred = indices(i, j)
        overlap = _iou(references[ref], predictions[pred])
        return -(len(rows) + 1 + overlap) if overlap >= IOU_THRESHOLD else 0.0

    for i, j in _assignment(len(rows), len(columns), cost):
        ref, pred = indices(i, j)
        overlap = _iou(references[ref], predictions[pred])
        if overlap >= IOU_THRESHOLD:
            yield {"reference_index": ref, "prediction_index": pred, "iou": overlap}


def score_boxes(predictions: list[Box], references: list[Box]) -> dict:
    """Maximize the number of threshold-qualified matches, then total matched IoU."""
    matches = []
    for refs, preds in _candidate_groups(predictions, references):
        matches.extend(_match_group(predictions, references, refs, preds))
    matches.sort(key=lambda m: m["reference_index"])
    tp = len(matches)
    return {"tp": tp, "fp": len(predictions) - tp, "fn": len(references) - tp,
            "matches": matches, "matched_ious": [match["iou"] for match in matches]}


def _reference_boxes(case: dict, size: tuple[int, int]) -> list[Box] | None:
    annotated = case.get("has_object_reference", case.get("ground_truth", False))
    if type(annotated) is not bool:
        raise ValueError(f"{case['id']} 的 has_object_reference 应为 JSON 布尔值。")
    if not annotated:
        return None
    objects = case.get("objects")
    if not isinstance(objects, list) or any(not isinstance(obj, dict) or "id" not in obj for obj in objects):
        raise ValueError(f"{case['id']} 缺少实例参考列表。")
    indexes = {obj["id"]: obj for obj in objects}
    ids = case.get("target_ids", list(indexes))
    if len(indexes) != len(objects) or not isinstance(ids, list) or len(set(ids)) != len(ids) or set(ids) - indexes.keys():
        raise ValueError(f"{case['id']} 的目标实例引用无效。")
    return [_checked_box(indexes[obj_id].get("bbox_xyxy"), size, case["id"]) for obj_id in ids]


def _checked_box(box: object, size: tuple[int, int], case_id: str) -> Box:
    width, height = size
    if (not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box)
            or not 0 <= box[0] < box[2] <= width or not 0 <= box[1] < box[3] <= height):
        raise ValueError(f"{case_id} 的边界框无效或超出最终图像。")
    return tuple(box)


def _external_batch(path: Path, cases: list[dict], selected: list[dict]) -> tuple[dict, dict]:
    content = path.read_bytes()
    data = json.loads(content)
    if (not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("method"), str)
            or not data["method"].strip() or not isinstance(data.get("cases"), list)):
        raise ValueError("外部预测需要 version=1、method 和 cases。")
    catalog = {case["id"]: case for case in cases}
    batch = {}
    for row in data["cases"]:
        if not isinstance(row, dict) or not isinstance(row.get("case_id"), str) or not row["case_id"]:
            raise ValueError("外部预测缺少 case_id。")
        case_id = row["case_id"]
        if case_id not in catalog or case_id in batch:
            raise ValueError(f"外部预测包含未知或重复的样本 {case_id}。")
        case = catalog[case_id]
        digest = row.get("after_sha256")
        if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or (case.get("after_sha256") and case["after_sha256"] != digest)):
            raise ValueError(f"{case_id} 的外部预测未绑定正确的成图摘要。")
        predictions = row.get("predictions")
        if not isinstance(predictions, list) or any(not isinstance(p, dict) for p in predictions):
            raise ValueError(f"{case_id} 的 predictions 必须是框数组。")
        size = (case["width"], case["height"])
        batch[case_id] = (digest, [_checked_box(p.get("bbox_xyxy"), size, case_id) for p in predictions])
    missing = [case["id"] for case in selected if case["id"] not in batch]
    if missing:
        raise ValueError(f"所选划分缺少 {len(missing)} 条外部预测，包括 {missing[0]}。没有检测到目标时请显式提交空列表。")
    return batch, {"method": data["method"].strip(), "predictions_sha256": hashlib.sha256(content).hexdigest()}


def _params_for(strategy: str, overrides: dict | None) -> dict:
    params = dict(STRATEGIES[strategy].params) if strategy in STRATEGIES else {}
    if overrides is None:
        return params
    if not isinstance(overrides, dict) or overrides.keys() - params.keys():
        raise ValueError("定位策略参数包含未知字段。")
    params.update(overrides)
    if strategy in {"components", "hysteresis-components", "object-regions"} and (any(type(v) is not int for v in params.values())
            or not 1 <= params["channel_threshold"] <= 255 or params["closing_window"] not in (1, 3, 5, 7)
            or params["min_area_px"] < 1):
        raise ValueError("连通区域参数要求通道阈值 1–255、正整数像素面积、奇数窗口 1/3/5/7。")
    if strategy in {"hysteresis-components", "object-regions"} and not 1 <= params["low_threshold"] <= params["channel_threshold"]:
        raise ValueError("low_threshold 需要介于 1 与 channel_threshold 之间。")
    if strategy == "object-regions" and not 1 <= params["blur_radius"] <= 5:
        raise ValueError("blur_radius 应为 1 至 5 像素。")
    return params


def _asset(dataset_dir: Path, name: str) -> bytes:
    path = (dataset_dir / name).resolve()
    if not path.is_relative_to(dataset_dir) or Path(name).is_absolute():
        raise ValueError("数据集资产路径必须位于数据目录内。")
    return path.read_bytes()


def _open_pixels(data: bytes) -> Image.Image:
    with Image.open(BytesIO(data)) as src:
        displayed = ImageOps.exif_transpose(src).convert("RGBA")
        return Image.alpha_composite(Image.new("RGBA", displayed.size, "black"), displayed).convert("RGB")


def _protected_pixels(before: Image.Image, after: Image.Image, mask_bytes: bytes) -> tuple[int, int]:
    with Image.open(BytesIO(mask_bytes)) as source:
        mask = source.convert("L")
    if mask.size != after.size or sum(mask.histogram()[1:255]):
        raise ValueError("允许编辑区必须为与成图同尺寸的 0/255 二值图。")
    outside = ImageOps.invert(mask)
    protected_count = outside.histogram()[255]
    changed = max_channel_change(before, after).point([0] + [255] * 255)
    changed_count = ImageChops.multiply(changed, outside).histogram()[255]
    return protected_count, protected_count - changed_count


def _evaluate_case(root: Path, case: dict, strategy: str, params: dict, external: tuple | None) -> dict:
    data = {role: _asset(root, case[role]) for role in ("before", "after")}
    if case.get("mask"):
        data["mask"] = _asset(root, case["mask"])
    digests = {role: hashlib.sha256(blob).hexdigest() for role, blob in data.items()}
    for role, digest in digests.items():
        expected = case.get(f"{role}_sha256")
        if expected and expected != digest:
            raise ValueError(f"{case['id']} 的 {role} 图像摘要与记录不符。")
    before, after = _open_pixels(data["before"]), _open_pixels(data["after"])
    if (case["width"], case["height"]) != after.size:
        raise ValueError(f"{case['id']} 的宽高与显示方向下的成图不符。")
    aligned = before.size == after.size
    inference_ms = None
    if external is not None:
        digest, boxes = external
        if digest != digests["after"]:
            raise ValueError(f"{case['id']} 的外部预测与实际成图摘要不一致。")
        prediction_status = "provided"
    else:
        started = perf_counter()
        boxes = STRATEGIES[strategy].predict(before, after, params) if aligned else []
        inference_ms = round((perf_counter() - started) * 1000, 3)
        prediction_status = "computed" if aligned else "skipped_dimension_mismatch"
    # The predictor only receives images and configuration, never either reference channel.
    reference = _reference_boxes(case, after.size)
    metrics = score_boxes(boxes, reference) if reference is not None else None
    protected = unchanged = 0
    if aligned and "mask" in data and case.get("mask_evidence") in TRUSTED_REGIONS:
        protected, unchanged = _protected_pixels(before, after, data["mask"])
    return {
        "case_id": case["id"], "title": case["title"], "group": case["group"], "split": case["split"],
        "scene_group": case["scene_group"], "size": list(after.size), "hashes": digests,
        "geometry_status": "aligned_size" if aligned else "dimension_mismatch",
        "predictions": [{"bbox_xyxy": list(box)} for box in boxes],
        "metrics": metrics, "has_object_reference": reference is not None,
        "reference_boxes_xyxy": [list(box) for box in reference] if reference is not None else None,
        "annotation_source": _annotation_source(case) if reference is not None else None,
        "label_revision": _label_revision(case, reference),
        "protected_pixels": protected, "unchanged_protected_pixels": unchanged,
        "background_preservation": _ratio(unchanged, protected),
        "prediction_status": prediction_status, "inference_ms": inference_ms,
    }


def _annotation_source(case: dict) -> str | None:
    if case.get("annotation_source"):
        return case["annotation_source"]
    sources = sorted({obj["source"] for obj in case.get("objects", []) if obj.get("source")})
    return ", ".join(sources) or "dataset_reference"


def _label_revision(case: dict, reference: list[Box] | None) -> str | None:
    if reference is None:
        return None
    if case.get("label_revision"):
        return case["label_revision"]
    fields = {key: case.get(key) for key in ("objects", "target_ids", "annotation_source")}
    encoded = json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _aggregate(rows: list[dict]) -> dict:
    scored = [r["metrics"] for r in rows if r["metrics"] is not None]
    tp, fp, fn = (sum(m[key] for m in scored) for key in ("tp", "fp", "fn"))
    protected = sum(r["protected_pixels"] for r in rows)
    return {
        "case_count": len(rows), "scored_cases": len(scored),
        "predicted_count": sum(len(r["predictions"]) for r in rows),
        "reference_count": tp + fn, "scored_prediction_count": tp + fp, "tp": tp, "fp": fp, "fn": fn,
        "precision": _ratio(tp, tp + fp), "recall": _ratio(tp, tp + fn), "f1": _ratio(2 * tp, 2 * tp + fp + fn),
        "mean_iou": _ratio(sum(sum(m["matched_ious"]) for m in scored), tp),
        "masked_cases": sum(r["protected_pixels"] > 0 for r in rows),
        "protected_pixels": protected,
        "background_preservation": _ratio(sum(r["unchanged_protected_pixels"] for r in rows), protected),
        "incompatible_cases": sum(r["geometry_status"] != "aligned_size" for r in rows),
    }


def _summary(report: dict) -> dict:
    return {key: value for key, value in report.items() if key != "per_case"}


def get_experiment(runs_dir: Path, run_id: str) -> dict:
    if not re.fullmatch("[0-9a-f]{32}", run_id):
        raise ValueError("无效的实验 ID。")
    return json.loads((runs_dir / "experiments" / f"{run_id}.json").read_text(encoding="utf-8"))


def list_experiments(runs_dir: Path) -> list[dict]:
    reports = [_summary(get_experiment(runs_dir, path.stem)) for path in (runs_dir / "experiments").glob("*.json")
               if re.fullmatch("[0-9a-f]{32}", path.stem)]
    return sorted(reports, key=lambda r: (r["created_at"], r["id"]), reverse=True)


def run_experiment(dataset_dir: Path, runs_dir: Path, strategy: str, split: str = "all", *,
                   predictions_file: Path | None = None, params_override: dict | None = None) -> dict:
    if (strategy not in STRATEGIES and strategy != EXTERNAL_STRATEGY) or split not in SPLITS:
        raise ValueError("未知的定位策略或数据划分。")
    if (strategy == EXTERNAL_STRATEGY) != (predictions_file is not None):
        raise ValueError("external 策略需要提供预测文件，内置像素策略仅接受图像对。")
    params = _params_for(strategy, params_override)
    started = perf_counter()
    root = dataset_dir.resolve()
    manifest_bytes = (root / "pairs.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest.get("version") != 1 or not isinstance(manifest.get("cases"), list):
        raise ValueError("需要版本 1 的图像对索引。")
    cases = sorted(
        (row for row in manifest["cases"] if row.get("source_kind") not in SINGLE_FRAME_KINDS),
        key=lambda case: case["id"],
    )
    groups = {}
    ids = set()
    selected = []
    for case in cases:
        if case["id"] in ids:
            raise ValueError("图像对索引包含重复 ID。")
        ids.add(case["id"])
        scene = (case["group"], case["scene_group"])
        claim = groups.setdefault(scene, case["split"])
        if claim != case["split"] or claim not in ("dev", "test"):
            raise ValueError("同一来源场景必须属于同一个有效划分。")
        if split == "all" or split == claim:
            selected.append(case)
    if not selected:
        raise ValueError("所选划分没有图像对。")
    batch, origin = _external_batch(predictions_file, cases, selected) if predictions_file is not None else ({}, {})
    rows = [_evaluate_case(root, case, strategy, params, batch.get(case["id"])) for case in selected]
    fingerprint = hashlib.sha256()
    for case, row in zip(selected, rows, strict=True):
        fingerprint.update(json.dumps([case, row["hashes"]], ensure_ascii=False, sort_keys=True,
                                      separators=(",", ":")).encode("utf-8"))
    inputs_hash = fingerprint.hexdigest()
    aggregate = _aggregate(rows)
    aggregate["elapsed_ms"] = round((perf_counter() - started) * 1000, 3)
    previous = [r for r in list_experiments(runs_dir)
                if r["input_sha256"] == inputs_hash and r["split"] == split and r["protocol"] == PROTOCOL]
    comparison = None
    if previous:
        baseline = next((r for r in previous if r["strategy"] != strategy), previous[0])
        prior = baseline["aggregate"]
        comparison = {
            "baseline_id": baseline["id"], "baseline_strategy": baseline["strategy"],
            "deltas": {key: aggregate[key] - prior[key] if aggregate[key] is not None
                       and prior[key] is not None else None for key in SCORES},
        }
    local = strategy != EXTERNAL_STRATEGY
    result = {
        "id": uuid4().hex, "created_at": datetime.now(UTC).isoformat(), "protocol": PROTOCOL,
        "strategy": strategy, "strategy_revision": STRATEGIES[strategy].revision if local else None,
        "method": origin.get("method", strategy), "predictions_sha256": origin.get("predictions_sha256"), "params": params,
        "split": split, "dataset_version": manifest["version"], "dataset_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "input_sha256": inputs_hash, "pillow_version": pillow_version, "iou_threshold": IOU_THRESHOLD,
        "mode": "offline_fixed_pair_grounding" if local else "external_prediction_replay",
        "coordinate_system": "absolute_pixels_xyxy_half_open", "scoring_api_calls": 0,
        "model_calls": 0 if local else None, "api_cost_usd": 0 if local else None, "aggregate": aggregate,
        "coverage": dict(Counter(row["group"] for row in rows)), "per_case": rows, "comparison": comparison,
    }
    directory = runs_dir / "experiments"
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as temporary_dir:
        temporary = Path(temporary_dir) / "experiment.json"
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False)
            stream.write("\n")
        os.replace(temporary, directory / f"{result['id']}.json")
    return result
