"""Frame-bound UI layout and valid world pixels for a page-aware perception bundle."""

import numpy as np


WORLD_MODALITIES = ("depth", "semantic", "instances")
POLICIES = {"scene", "visible_world", "not_applicable"}
VIEWPORT_POLICY = 2


def _screen_text(report):
    return " ".join(str(report.get(k, "")) for k in ("screen_type", "screen_label", "screen_label_zh")).replace("_", " ")


def effective_plan(case, report):
    from .page_plan import classify, classify_page

    observed = _screen_text(report)
    observed_type = classify_page(observed)
    plan = (case.get("generation") or {}).get("page_plan")
    if plan and (plan["page_type"] != "unknown" or observed_type == "unknown"):
        return plan
    origin = case.get("generation_origin") or {}
    parent = origin.get("page_plan")
    if not parent:
        if observed_type == "unknown":
            return None
        game = (plan or {}).get("game") or ""
        world = " visible world" if report.get("visible_world_boxes_xyxy") else ""
        return classify(f"{game} {observed}{world}", override={"page_type": observed_type})
    if origin.get("image_sha256") == case["after_sha256"]:
        return parent
    # A free edit may replace the entire screen. Never reuse parent geometry.
    # A generic origin may be reclassified from the current frame's evidence.
    if observed_type == parent["page_type"] and observed_type != "unknown":
        return parent
    world = " visible world" if report.get("visible_world_boxes_xyxy") else ""
    result = classify(f"{parent['game']} {observed}{world}", override={"page_type": observed_type})
    if observed_type == "unknown":
        result = {**result, "page_type":"unknown", "modalities":dict.fromkeys(WORLD_MODALITIES, "not_applicable")}
    return result


def valid_box(box, w, h):
    return (isinstance(box, (list, tuple)) and len(box) == 4 and all(type(v) is int for v in box)
            and 0 <= box[0] < box[2] <= w and 0 <= box[1] < box[3] <= h)


def ui_layout(reader, case_id, sha, size):
    return {"case_id":case_id, "image_sha256":sha, "image_size":list(size),
            "coordinate_system":"absolute_pixels_xyxy_half_open", "source":"final_frame_reader",
            "screen_type":reader.get("screen_type"), "detail_status":reader.get("detail_status"),
            "regions":reader.get("regions", []),
            "fields":[f for f in reader.get("fields", []) if f.get("status") == "observed"
                      and valid_box(f.get("bbox_xyxy"), *size)]}


def viewport_region_ids(plan, reader, size, *, policy=VIEWPORT_POLICY):
    """A scene-sized gameplay summary is not an opaque HUD panel."""
    from .page_plan import classify_page

    if not plan or plan["page_type"] != "gameplay" or classify_page(_screen_text(reader)) != "gameplay":
        return []
    w, h = size
    thresholds = {"main_view": .9, "screen_header": .9} if policy == 1 else {
        "main_view": .7, "game_screen": .7, "screen_header": .9, "full_ui": 1.0,
    }
    result = []
    for region in reader.get("regions", []):
        key, box = region.get("id"), region.get("bbox_xyxy")
        if key in thresholds and valid_box(box, w, h):
            l, t, r, b = box
            if (r-l)*(b-t) >= thresholds[key]*w*h:
                result.append(key)
    return sorted(set(result))


def masks(plan, reader, coverage, *, viewport_regions=()):
    """HUD bounds are estimates; mixed pages also require positive evidence of world pixels."""
    from .page_plan import classify_page

    h, w = coverage.shape
    regions = [region for region in reader.get("regions", []) if region.get("id") not in viewport_regions]
    for region in [*regions, *reader.get("fields", [])]:
        box = region.get("bbox_xyxy")
        if valid_box(box, w, h):
            l,t,r,b = box
            coverage[t:b,l:r] = 255
    valid = coverage == 0
    policies = {name:plan["modalities"][name] for name in WORLD_MODALITIES}
    if any(p not in POLICIES for p in policies.values()):
        raise ValueError("未知页面感知策略。")
    observed = classify_page(_screen_text(reader))
    conflicting = observed != "unknown" and plan["page_type"] not in {observed, "unknown"}
    if "visible_world" in policies.values():
        world = np.zeros(coverage.shape, dtype=bool)
        for box in reader.get("visible_world_boxes_xyxy", []):
            if valid_box(box, w, h):
                l,t,r,b = box
                world[t:b,l:r] = True
        valid &= world
    elif all(p == "not_applicable" for p in policies.values()):
        valid[:] = False
    if conflicting:
        valid[:] = False
    has_world = bool(valid.any())
    states = {}
    for name, policy in policies.items():
        status = "not_applicable" if policy == "not_applicable" else "available" if has_world else "insufficient_evidence"
        states[name] = {"policy":policy, "status":status}
        if status == "insufficient_evidence":
            states[name]["reason"] = "final_screen_contradicts_page_plan" if conflicting else "no_localized_visible_world_pixels"
    return valid, states
