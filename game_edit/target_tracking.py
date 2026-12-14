"""Associate observed targets across adjacent edits without changing any measured labels."""

from hashlib import sha256

from .experiment import _iou, score_boxes


def _boxes(rows, size):
    width, height = size
    if width <= 0 or height <= 0:
        raise ValueError("目标跟踪需要有效的图像尺寸。")
    boxes = []
    for row in rows:
        x, y, r, b = row["bbox_xyxy"]
        if not (0 <= x < r <= width and 0 <= y < b <= height):
            raise ValueError("目标跟踪框超出图像范围。")
        boxes.append((x, y, r, b))
    return boxes


def _initial_ids(rows, cid):
    # Independent of detector order and frame-local proposal IDs. A later birth at
    # the same location gets its own identity even if the intervening frame is empty.
    counts, ids = {}, []
    for row in rows:
        key = (cid, row["category"], tuple(row["bbox_xyxy"]))
        counts[key] = counts.get(key, 0) + 1
        ids.append("t-" + sha256(repr((key, counts[key])).encode()).hexdigest()[:12])
    return ids


def link(current, size, cid, *, previous=None):
    """Link supported observations to one direct parent. Positions alone cannot prove identity.

    An uncertain association starts a separate track. A previous target without a
    confident match stays in not_seen in its original pixel coordinates, never as
    a box in the new frame. The caller must verify parent provenance first.
    """
    boxes = _boxes(current, size)
    parent = previous["case_id"] if previous else None
    prior = previous["objects"] if previous else []
    parent_size = previous["image_size"] if previous else size
    old = _boxes(prior, parent_size)
    sx, sy = size[0] / parent_size[0], size[1] / parent_size[1]
    scaled = [(l*sx, t*sy, r*sx, b*sy) for l, t, r, b in old]
    prior_ids = [row.get("track_id") or fallback for row, fallback in zip(prior, _initial_ids(prior, parent))]
    if len(set(prior_ids)) != len(prior_ids):
        raise ValueError("上一版本存在重复的目标跟踪编号。")

    # First solve for all eligible pairs together. A greedy match could allow an
    # inserted body to steal the identity of an unchanged one.
    matches = score_boxes(boxes, scaled)["matches"]
    paired = {m["prediction_index"]: m["reference_index"] for m in matches}
    records, continued = [], set()
    for i, (row, fresh) in enumerate(zip(current, _initial_ids(current, cid))):
        obs = {**row, "track_id": fresh, "track_status": "new"}
        for key in ("track_iou", "track_reason", "previous_track_id"):
            obs.pop(key, None)
        records.append(obs)
        if not prior:
            continue
        overlaps = [_iou(boxes[i], candidate) for candidate in scaled]
        j = paired[i] if i in paired else max(range(len(prior)), key=overlaps.__getitem__)
        score = overlaps[j]
        if score < .2:
            continue
        obs.update(track_iou=round(score, 4), previous_track_id=prior_ids[j])
        if row["category"] != prior[j]["category"]:
            reason = "class_conflict"
        elif i not in paired:
            reason = "weak_or_contested_overlap"
        elif (any(k != j and v >= score - .1 for k, v in enumerate(overlaps))
              or any(k != i and _iou(candidate, scaled[j]) >= score - .1 for k, candidate in enumerate(boxes))):
            reason = "ambiguous_overlap"
        else:
            obs.update(track_id=prior_ids[j], track_status="matched")
            continued.add(j)
            continue
        obs.update(track_status="uncertain", track_reason=reason)

    missing = [{"id": row.get("id"), "category": row["category"], "bbox_xyxy": list(old[j]),
                "track_id": prior_ids[j], "track_status": "not_seen"}
               for j, row in enumerate(prior) if j not in continued]
    return {"case_id": cid, "image_size": list(size), "parent_case_id": parent,
            "parent_image_size": list(parent_size) if previous else None,
            "objects": records, "not_seen": missing}
