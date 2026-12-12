"""Select a localizer on development data, freeze the decision, then evaluate on test."""

from uuid import uuid4

from .catalog import Catalog
from .experiment import run_experiment
from .workflow import write_json

DEFAULT_GRID = [
    {"strategy": "diff-envelope", "params": {}},
    {"strategy": "components", "params": {}},
    {"strategy": "components", "params": {"min_area_px": 48}},
    {
        "strategy": "components",
        "params": {"channel_threshold": 24, "min_area_px": 48, "closing_window": 5},
    },
]


def run_study(catalog: Catalog, grid: list[dict] | None = None, *, include_local: bool = True) -> dict:
    configs = DEFAULT_GRID if grid is None else grid
    if (
        not isinstance(configs, list)
        or not configs
        or any(
            not isinstance(c, dict)
            or "strategy" not in c
            or set(c) - {"strategy", "params"}
            or not isinstance(c.get("params", {}), dict)
            for c in configs
        )
    ):
        raise ValueError("实验配置需要包含策略和参数的非空数组。")
    study_id = uuid4().hex
    directory = catalog.runs / "studies" / study_id
    directory.mkdir(parents=True, exist_ok=False)
    plan = {
        "id": study_id,
        "status": "development",
        "grid": configs,
        "selection_rule": "highest dev micro F1@0.5; then TP mean IoU; then earliest grid entry",
        "dev_runs": [],
        "test_run": None,
    }
    path = directory / "study.json"
    write_json(path, plan)
    with catalog.snapshot(include_local=include_local) as snapshot:
        try:
            for config in configs:
                result = run_experiment(
                    snapshot,
                    catalog.runs,
                    config["strategy"],
                    "dev",
                    params_override=config.get("params") or None,
                )
                scores = result["aggregate"]
                if scores["reference_count"] == 0 or scores["f1"] is None:
                    raise ValueError("开发集需要至少一个已标注目标才能选择定位策略。")
                plan["dev_runs"].append(
                    {
                        "id": result["id"],
                        "strategy": result["strategy"],
                        "params": result["params"],
                        "f1": scores["f1"],
                        "mean_iou": scores["mean_iou"],
                        "input_sha256": result["input_sha256"],
                    }
                )
                write_json(path, plan)
            selected = max(
                plan["dev_runs"], key=lambda r: (r["f1"], r["mean_iou"] or 0)
            )
            plan.update(status="selection_frozen", selected=selected)
            write_json(path, plan)
            result = run_experiment(
                snapshot,
                catalog.runs,
                selected["strategy"],
                "test",
                params_override=selected["params"] or None,
            )
            plan.update(
                status="completed",
                test_run=result["id"],
                test_aggregate=result["aggregate"],
                test_input_sha256=result["input_sha256"],
            )
            write_json(path, plan)
        except Exception as exc:
            plan.update(status="failed", error=str(exc))
            write_json(path, plan)
            raise
    return plan
