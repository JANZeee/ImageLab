"""Admission and publication for image-bound, independently checked UI fields and estimated world maps."""
import json
from collections import Counter
from io import BytesIO
from zipfile import ZipFile

from . import hud_annotations, perception
from .human_review import _check_hud
from .scene_generation import saved_reference
from .training_dataset import WORLD_FILES, decode_sample, digest


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + "\n").encode()


def accepted_fields(readings, judge):
    """Admit individual text fields only when the blind reviewer read the exact printed string."""
    checks = judge.get("checks", [])
    seen, accepted = set(), []
    if not isinstance(checks, list):
        raise ValueError("Invalid visual check list")
    for check in checks:
        index = check.get("field_index")
        if type(index) is not int or index in seen or not 0 <= index < len(readings["fields"]):
            raise ValueError("Invalid or duplicated field index in visual review")
        seen.add(index)
        field = readings["fields"][index]
        if any(check.get(key) is not True for key in ("legible", "location_correct", "owner_correct")):
            continue
        if (field["status"] != "observed" or not field.get("raw_text") or field.get("evidence_type") != "text"
                or field.get("binding_status") in ("rejected", "needs_review")
                or field["raw_text"] != check.get("raw_text")):
            continue
        _check_hud(field, readings["image_size"])
        accepted.append({**field, "quality": {"source_field_index": index, "primary": check.get("primary") is True,
                           "second_read": check["raw_text"], "method": "independent_visual_review"}})
    return accepted


def lineage_keys(spec, generation, frame_sha):
    keys = {"rgb:" + frame_sha,
            "prompt:" + digest(" ".join(spec["prompt"].split()).casefold().encode())}
    reference = generation.get("reference") or {}
    if reference.get("sha256"):
        keys.add("rgb:" + reference["sha256"])
    # Source page and normalised reference pixels can both identify re-encoded siblings.
    if reference.get("source_url"):
        keys.add("source:" + reference["source_url"])
    if spec.get("source_group"):
        keys.add("group:" + spec["source_group"])
    return sorted(keys)


def assign_splits(samples):
    """Keep every connected lineage component in one split, including repeated prompts."""
    parents = {}

    def root(key):
        parents.setdefault(key, key)
        while parents[key] != key:
            parents[key] = parents[parents[key]]
            key = parents[key]
        return key

    for row in samples:
        leader = root(row["lineage"][0])
        for tag in row["lineage"]:
            parents[root(tag)] = leader
    groups = {}
    for row in samples:
        groups.setdefault(root(row["lineage"][0]), []).append(row)
    ordered = sorted(groups.values(), key=lambda group: (
        -len(group), digest(json_bytes(sorted(tag for r in group for tag in r["lineage"])))))
    # Reserve whole independent components for holdouts. One lineage can only form one split.
    if not ordered:
        return
    # Make each split readable from the strict dataset when there are three independent
    # strict groups. Supplemental-only frames may share any of those same source groups.
    strict_groups = [g for g in ordered if any(r.get("tier","strict") == "strict" for r in g)]
    training_anchor = (strict_groups or ordered)[0]
    remaining = [g for g in ordered if g is not training_anchor]
    # Track source-group support, not sample counts: many sibling depth maps
    # from the same reference cannot provide an independent depth test set.
    coverage = {}
    for group in ordered:
        supported = set()
        for row in group:
            for kind, state in row.get("modalities", {}).items():
                if state["status"] == "available":
                    supported.add(("combined", kind))
                    if row.get("tier","strict") == "strict":
                        supported.add(("strict", kind))
        coverage[id(group)] = supported
    in_train = Counter(cap for caps in coverage.values() for cap in caps)
    holdouts = {}
    def eligible_groups():
        return [g for g in remaining if all(in_train[cap] > 1 for cap in coverage[id(g)])]

    def move(group, split):
        holdouts[id(group)] = split
        remaining.remove(group)
        in_train.subtract(coverage[id(group)])

    for split in ("test", "val"):
        pool = eligible_groups()
        if pool:
            eligible = [g for g in pool if g in strict_groups]
            move((eligible or pool)[-1], split)
    # Additional independent supplemental groups can give the holdouts e.g.
    # semantic supervision even when depth must stay entirely in train.
    for split in ("val", "test"):
        present = {cap for key, target in holdouts.items() if target == split for cap in coverage[key]}
        for group in reversed(ordered):
            if coverage[id(group)] - present and group in eligible_groups():
                move(group, split)
                present.update(coverage[id(group)])
    for group in ordered:
        split = holdouts.get(id(group), "train")
        group_id = digest(json_bytes(sorted({t for r in group for t in r["lineage"]})))[:16]
        for row in group:
            row.update(split=split, lineage_group=group_id)


def admission(catalog, spec, run, judge, dense_review=None):
    """Return the audit row and, on success, the checked bytes that may be published."""
    audit = {"id": spec["id"], "game": spec["game"], "page_type": spec["page_type"], "prompt": spec["prompt"],
             "case_id": run.get("case_id"), "passed": False, "reasons": [], "observed_fields": 0,
             "checked_fields": 0, "accepted_fields": [], "checks": []}
    problems = audit["reasons"]
    if not run.get("case_id"):
        problems.append("generation_failed" if run.get("error") else "missing_generation")
        audit["detail"] = str(run.get("error") or "No generated case was saved")[:1000]
        return audit, None
    pair = catalog.get(run["case_id"])
    sha = pair.data["after_sha256"]
    audit["image_sha256"] = sha
    generation = pair.data.get("generation", {})
    plan = generation.get("page_plan", {})
    audit["route"] = {k: plan.get(k) for k in ("game", "page_type", "fields", "modalities")}
    audit["reference"] = generation.get("reference_selection", {})
    if sha != run.get("after_sha256") or sha != digest(pair.asset("after").read_bytes()):
        problems.append("stale_frame")
    if generation.get("prompt") != spec["prompt"] or generation.get("provider") != "gemini":
        problems.append("generation_receipt_mismatch")
    if plan.get("page_type") != spec["page_type"] or plan.get("game") != spec["game"]:
        problems.append("wrong_page_route")
    selection = audit["reference"]
    if spec.get("reference_required", True):
        if (selection.get("policy") != "auto" or selection.get("status") != "selected"
                or (selection.get("game"),selection.get("page_type")) != (spec["game"],spec["page_type"])
                or saved_reference(pair) is None):
            problems.append("wrong_page_reference")
    if not judge or judge.get("error") or not judge.get("model"):
        problems.append("missing_visual_review")
        audit["detail"] = str((judge or {}).get("error") or "Independent review unavailable")[:1000]
        return audit, None
    audit.update(visual={k: judge.get(k) for k in ("page_correct", "game_fidelity", "instruction_met")},
                 detail=str(judge.get("reason", ""))[:1500], checks=judge.get("checks", []))
    if judge.get("image_sha256") != sha:
        problems.append("stale_visual_review")
    for key, value in audit["visual"].items():
        if value is not True:
            problems.append(key)
    readings = hud_annotations.report_for(catalog, pair.data["id"])
    signature = perception._hud_signature(readings)
    if (not signature or judge.get("hud_sha256") != signature or readings.get("image_sha256") != sha
            or readings.get("case_id") != pair.data["id"]):
        problems.append("stale_hud_review")
        return audit, None
    fields = accepted_fields(readings, judge)
    audit.update(observed_fields=sum(f["status"] == "observed" for f in readings["fields"]),
                 checked_fields=len(judge["checks"]),
                 accepted_fields=[{k: f.get(k) for k in ("key", "owner", "raw_text", "bbox_xyxy", "quality")} for f in fields])
    if not any(f["quality"]["primary"] for f in fields):
        problems.append("no_verified_primary_field")
    audit["image_and_ui_passed"] = not problems
    if problems:
        return audit, None
    # A raw on-disk ZIP can predate a HUD correction. Go through the normal workbench freshness check.
    bundle = perception.artifact(catalog, pair.data["id"], sha, "perception.zip")
    with ZipFile(BytesIO(bundle)) as z:
        manifest = json.loads(z.read("manifest.json"))
        if manifest["after_sha256"] != sha or manifest.get("hud_readings_sha256") != signature:
            raise ValueError("Stale perception bundle")
        if manifest.get("page_plan") != plan:
            raise ValueError("Perception plan differs from generation plan")
        mods = {k: dict(v) for k,v in manifest["modalities"].items()}
        audit["modalities"] = manifest["modalities"]
        assets = ["rgb.png", "hud-mask.png", "ui-layout.json"]
        for name, filename in WORLD_FILES.items():
            policy = plan["modalities"][name]
            status = mods[name]["status"]
            if mods[name]["policy"] != policy:
                problems.append("modality_policy_mismatch:" + name)
                return audit, None
            elif policy == "not_applicable":
                if status != "not_applicable" or filename in manifest["files"]:
                    problems.append("unexpected_modality:" + name)
                    return audit, None
            elif status == "available" and filename not in manifest["files"]:
                problems.append("missing_bytes:" + name)
                return audit, None
            elif status in ("insufficient_evidence","error"):
                problems.append(name + ":" + status)
            elif status != "available":
                raise ValueError("Unknown modality state: " + str(status))
        required = {kind for kind in WORLD_FILES if mods[kind]["status"] == "available"}
        reviewed = bool(required and dense_review and dense_review.get("model"))
        if reviewed:
            audit["dense_review"] = dense_review.get("checks", {})
            if (dense_review.get("image_sha256") != sha or dense_review.get("hud_sha256") != signature
                    or dense_review.get("perception_zip_sha256") != digest(bundle)):
                problems.append("stale_dense_review")
                return audit, None
            if set(audit["dense_review"]) != required:
                problems.append("incomplete_dense_review")
                return audit, None
            for name in sorted(required):
                check = audit["dense_review"][name]
                if check.get("pass") is not True or not check.get("reason"):
                    problems.append(name + ":visual_review_failed")
                    mods[name].update(status="review_rejected", inference_status="available", reason=check.get("reason"))
                else:
                    assets.append(WORLD_FILES[name])
        elif required:
            problems.append("missing_dense_review")
            for name in required:
                mods[name].update(status="unverified", inference_status="available", reason="missing_dense_review")
        if any(name in assets for name in WORLD_FILES.values()):
            assets.append("world-valid.png")
        if "supported-instances.png" in manifest["files"] and "instances.png" in assets:
            assets.append("supported-instances.png")
        raw = {}
        for name in [*assets, "labels.json"]:
            data = z.read(name)
            if digest(data) != manifest["files"][name]:
                raise ValueError("Invalid perception artifact digest: " + name)
            raw[name] = data
    dense_labels = json.loads(raw.pop("labels.json"))
    layout = json.loads(raw["ui-layout.json"])
    if layout["case_id"] != pair.data["id"] or layout["image_sha256"] != sha:
        raise ValueError("UI layout does not match the final frame")
    # The full workbench layout contains unverified reads. Publish only the admitted subset.
    raw["ui-layout.json"] = json_bytes({k: layout[k] for k in ("case_id","image_sha256","image_size","coordinate_system")}
        | {"coverage": "verified_subset", "fields": fields})
    tier = "supplemental" if problems else "strict"
    labels = {"image_sha256": sha, "image_size": [manifest["width"], manifest["height"]], "tier": tier,
              "case_id": pair.data["id"], "game": plan["game"], "page_type": plan["page_type"],
              "modalities": mods, "fields": fields, "ui_exhaustive": False,
              "coordinate_system": "absolute_pixels_xyxy_half_open",
              "semantic_classes": dense_labels["semantic_classes"] if "semantic.png" in raw else {},
              "instances": dense_labels["instances"] if "instances.png" in raw else [], "depth": manifest.get("depth"),
              "segmentation": manifest.get("segmentation"), "models": manifest["models"],
              "supported_instance_ids": dense_labels.get("supported_instance_ids", []) if "instances.png" in raw else [],
              "instance_review_status": dense_labels.get("instance_review", {}).get("status") if "instances.png" in raw else None,
              "evidence": {"image_model": generation["model"], "hud_model": readings["model"],
                           "hud_sha256": signature, "judge_model": judge["model"], "judge_sha256": digest(json_bytes(judge)),
                           "perception_manifest_sha256": digest(json_bytes(manifest))}}
    if reviewed:
        labels["evidence"]["dense_checks"] = dense_review["checks"]
        labels["evidence"]["dense_judge_model"] = dense_review["model"]
        labels["evidence"]["dense_review_sha256"] = digest(json_bytes(dense_review))
    raw["annotations.json"] = json_bytes(labels)
    row = {"id": spec["id"], "case_id": pair.data["id"], "game": spec["game"], "page_type": spec["page_type"],
           "prompt": spec["prompt"], "image_sha256": sha, "reference": audit["reference"],
           "lineage": lineage_keys(spec, generation, sha), "files": {k: digest(v) for k,v in raw.items()},
           "hud_sha256": signature, "verified_ui_fields": len(fields), "modalities": mods, "tier": tier}
    decode_sample(row, raw.__getitem__)
    audit["passed"] = tier == "strict"
    audit["tier"] = tier
    audit["published_world_modalities"] = [k for k,v in mods.items() if v["status"]=="available"]
    return audit, (row, raw)
