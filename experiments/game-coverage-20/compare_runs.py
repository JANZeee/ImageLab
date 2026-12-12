"""Compare two completed runs of the same frozen generation/edit prompts."""
import argparse
from collections import Counter
from pathlib import Path
from statistics import median

import numpy as np
from PIL import Image

from audit_batch import STAGES, load, require
from game_edit.catalog import digest
from game_edit.workflow import write_json


def outside_widget_change(folder, generated, edited):
    """Absolute RGB change outside both independently located target regions."""
    boxes = [item.get("visual_read", {}).get("bbox_xyxy") for item in (generated, edited)]
    if not all(boxes) or generated.get("image_size") != edited.get("image_size"):
        return None
    w, h = generated["image_size"]
    # Disregard the immediate widget, including changes to shadows and adjacent glyphs.
    keep = np.ones((h, w), dtype=bool)
    dx, dy = round(w*.04), round(h*.04)
    for l, t, r, b in boxes:
        keep[max(0, t-dy):min(h, b+dy), max(0, l-dx):min(w, r+dx)] = False
    if not keep.any():
        return None
    with Image.open(folder / "generated.png") as before, Image.open(folder / "edited.png") as after:
        require(before.size == after.size == (w, h), "Pair sizes differ from the audit.")
        delta = np.abs(np.asarray(before.convert("RGB"), dtype=np.int16) - np.asarray(after.convert("RGB"), dtype=np.int16))
    selected = delta[keep]
    return {"mean_absolute_rgb": round(float(selected.mean()), 4),
            "pixels_delta_gt_12_pct": round(float((selected.max(axis=1) > 12).mean()*100), 4)}


def inspect_run(folder, plan):
    receipt = load(folder / "annotation-readback.json")
    audit = load(folder / "audit.json")
    require(not receipt["problems"] and receipt["summary"]["validated_pairs"] == len(plan),
            f"{folder} needs a clean archive readback first.")
    metrics = dict(receipt["summary"])
    metrics["nonempty_semantic"] = 0
    metrics["nonempty_instances"] = 0
    metrics["expected_visible_auto"] = 0
    metrics["target_localized_auto"] = 0
    models = load(folder / "models.json")
    require(all(row["ocr_word_model"] == row["player_review_model"] == models["recheck"] for row in receipt["frames"]),
            f"{folder} has OCR or player review receipts from a different model.")
    cases = []
    maps_skipped = Counter()
    for spec, result in zip(plan, audit["games"], strict=True):
        slug = spec["id"]
        require(result["id"] == slug and all(result[key] == spec[key] for key in ("generation_prompt", "edit_prompt")),
                f"Prompt mismatch for {slug}.")
        item = {"id": slug, "game": spec["game"], "frames": {}}
        for stage, role in zip(STAGES, ("generation", "edit"), strict=True):
            frame = result["frames"][stage]
            require(frame["generation_or_edit_model"] == models[role], f"Unexpected image model in {slug} {stage}.")
            if stage == "generated":
                generation = load(folder / "games" / slug / "generated-case.json")["generation"]
                require(generation["reference_selection"]["policy"] == "none" and not generation.get("reference"),
                        f"Reference used in nominally text-only case {slug}.")
            maps = frame.get("modalities", {})
            semantic_usable = maps["semantic"].get("nonzero_pixels", 0) > 0
            instances_usable = maps["instances"].get("nonzero_pixels", 0) > 0
            metrics["nonempty_semantic"] += semantic_usable
            metrics["nonempty_instances"] += instances_usable
            metrics["expected_visible_auto"] += frame.get("expected_visible") is True
            metrics["target_localized_auto"] += bool(frame.get("matching_labels"))
            for name, state in maps.items():
                if state["status"] != "available":
                    maps_skipped[f"{name}:{state['status']}"] += 1
            item["frames"][stage] = {"expected": frame["expected"], "visual_read": frame.get("visual_read"),
                                     "localized_labels": frame.get("matching_labels", []),
                                     "supported_players": frame["supported_players"], "yolo": frame["yolo_available"],
                                     "semantic_nonempty": semantic_usable, "instances_nonempty": instances_usable,
                                     "verified_hud_count": len(frame["verified_hud"]), "maps": maps}
        item["outside_widget_change"] = outside_widget_change(folder / "games" / slug, *[result["frames"][stage] for stage in STAGES])
        cases.append(item)
    changes = [case["outside_widget_change"] for case in cases if case["outside_widget_change"] is not None]
    metrics["outside_widget_pairs"] = len(changes)
    metrics["outside_widget_median_mean_abs_rgb"] = median(row["mean_absolute_rgb"] for row in changes) if changes else None
    metrics["outside_widget_median_pixels_delta_gt_12_pct"] = median(row["pixels_delta_gt_12_pct"] for row in changes) if changes else None
    metrics["map_status_exceptions"] = maps_skipped
    return {"models": models, "metrics": metrics, "games": cases}


def compare(baseline, candidate, output):
    frozen = (baseline / "prompts.json").read_bytes()
    require(frozen == (candidate / "prompts.json").read_bytes(), "The two runs do not share the exact frozen prompt plan.")
    plan = load(candidate / "prompts.json")
    older, newer = (inspect_run(folder, plan) for folder in (baseline, candidate))
    require(all(older["models"][role] == newer["models"][role] for role in ("planner", "review", "recheck")),
            "The planning and review role assignments must match.")
    common = [(a, b) for a, b in zip(older["games"], newer["games"], strict=True)
              if a["outside_widget_change"] is not None and b["outside_widget_change"] is not None]
    common_metrics = {"game_ids": [a["id"] for a, _ in common]}
    if common:
        for index, label in enumerate(("baseline", "candidate")):
            common_metrics[label] = {key: median(pair[index]["outside_widget_change"][key] for pair in common)
                                     for key in ("mean_absolute_rgb", "pixels_delta_gt_12_pct")}
    write_json(output, {"shared_prompt_sha256": digest(frozen), "baseline": older, "candidate": newer,
                        "common_outside_widget_metrics": common_metrics})
    for label, run in (("baseline", older), ("candidate", newer)):
        print(label, {k: v for k, v in run["metrics"].items() if k not in {"by_stage", "map_status_exceptions"}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    compare(args.baseline, args.candidate, args.output)
