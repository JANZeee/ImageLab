"""Local, frame-specific HUD evidence for OCR. Never extrapolate across a cut."""
import re
from collections import defaultdict

import numpy as np
from PIL import Image, ImageFilter

from . import video_preview
from .experiment import _iou


VERSION = "video-glyphs-v2"
_FRACTION = re.compile(r"[0-9]{1,5}/[0-9]{1,5}")
_RADIUS = 18


def _pane(word, gray):
    """Repeated zeroes over solid rectangles with no interior strokes."""
    text = word["text"]
    if len(text) < 2 or set(text) != {"0"} or "+" in word.get("source", ""):
        return False
    x, y, r, b = word["bbox_xyxy"]
    if (r - x) / len(text) < 8 or b - y < 12:
        return False
    patch = gray[y:b, x:r]
    lo, hi = np.percentile(patch, [10, 90])
    if hi - lo < 45:
        return False
    light = patch > (lo + hi) / 2
    # A real zero has a hole. Window panes have nearly uniform horizontal
    # cross sections and an uninterrupted solid middle in every cell.
    for cell in np.array_split(light, len(text), axis=1):
        h, w = cell.shape
        center = cell[h//3:2*h//3, w//6:-max(1, w//6)]
        if center.mean() < .95:
            return False
        if np.mean(np.count_nonzero(cell[:, 1:] != cell[:, :-1], axis=1) >= 3) > .15:
            return False
    return True


def _templates(rows):
    """Find stationary text from separate accepted observations only."""
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        for word in row["ocr"]:
            text, box = word["text"], word["bbox_xyxy"]
            x, y, r, b = box
            if (not (text.isdecimal() and len(text) >= 2 or text.isalpha() and len(text) >= 3
                     or _FRACTION.fullmatch(text))
                    or len(text) > 16 or len(set(text)) == 1 or b-y < 12 or r-x < 4*len(text)
                    or (text.isdecimal() and r-x < 7*len(text))
                    or word.get("review_reason") or word.get("temporal")):
                continue
            for anchor, members in groups[text]:
                if _iou(anchor, box) >= .68:
                    members[i] = box
                    break
            else:
                groups[text].append((box, {i: box}))
    eligible = [(text, obs) for text, sets in groups.items() for _, obs in sets if len(obs) >= 3]
    for text, obs in sorted(eligible, key=lambda x: -len(x[1]))[:24]:
        box = np.median(list(obs.values()), axis=0).round().astype(int).tolist()
        yield text, box, set(obs)


def _embedding(gray, box, count):
    """Normalize high-frequency contrast separately in every glyph band."""
    x, y, r, b = box
    patch = Image.fromarray(gray[y:b, x:r])
    patch = patch.resize((count * 10, 20), Image.Resampling.BILINEAR)
    band = np.asarray(patch, dtype=np.float32) - np.asarray(patch.filter(ImageFilter.GaussianBlur(1.4)))
    features = band.reshape(20, count, 10).transpose(1, 0, 2).reshape(count, -1)
    return features / np.maximum(24, np.linalg.norm(features, axis=1, keepdims=True))


def _check(row, text, box, features, i, refs):
    """Recognize a static word only with fresh pixels matching two observations."""
    if not row["ocr_available"] or len(refs) < 2:
        return None
    fraction = _FRACTION.fullmatch(text)
    matching = []
    fragments = []
    for word in row["ocr"] + row["ocr_review"]:
        other = word["text"]
        if _iou(box, word["bbox_xyxy"]) < .24:
            continue
        if fraction and other != text and any(c.isdigit() for c in other):
            return None
        if word.get("review_reason") == "ocr_conflict":
            return None
        if other == text:
            if word in row["ocr"]:
                return None
            matching.append(word)
        elif len(other) < len(text) and other in text:
            if word in row["ocr"]:
                fragments.append(word)
        elif (word in row["ocr"] or (other.isdecimal() and text.isdecimal())
              or word.get("score", 0) >= .94):
            return None
    # A weak current-frame candidate needs independent pixel confirmation.
    # Without one, insist on a much stronger match, including *every* digit.
    floor, mean = ((.94, .96) if fraction else
                   (.74, .85) if matching else
                   (.94, .96) if text.isdecimal() else
                   (.76, .91) if fragments else (.80, .92))
    similarities = np.sum(features[refs] * features[i], axis=2)
    valid = np.where((similarities.min(axis=1) >= floor) & (similarities.mean(axis=1) >= mean))[0]
    if len(valid) < 2:
        return None
    best = sorted(valid, key=lambda k: -similarities[k].mean())[:2]
    if fraction:
        # Only bridge a gap between two independent reads of a stable field.
        left = [k for k in valid if refs[k] < i]
        right = [k for k in valid if refs[k] > i]
        if not left or not right:
            return None
        best = [max(side, key=lambda k: similarities[k].mean()) for side in (left, right)]
    evidence = {"method": VERSION, "frames": [refs[k] for k in best],
                "min_glyph_similarity": round(float(similarities[best].min()), 4)}
    if matching:
        w = max(matching, key=lambda s: _iou(s["bbox_xyxy"], box))
        row["ocr_review"].remove(w)
        result = {**w, "temporal": evidence}
        if "review_reason" in result:
            evidence["previous_reason"] = result.pop("review_reason")
    else:
        result = {"text": text, "bbox_xyxy": box, "source": "local_glyph_match", "temporal": evidence}
    row["ocr"].append(result)
    for w in fragments:
        row["ocr"].remove(w)
        row["ocr_review"].append({**w, "review_reason": "partial_word"})
    return "verified" if matching else "matched"


def review(rows, src, size):
    """Recheck collected OCR without altering frame caches or tracking output."""
    stats = {"recipe": VERSION, "verified": 0, "matched": 0, "rejected": 0}
    if len(rows) < 3:
        return stats
    candidates = list(_templates(rows))
    # A changing timer or unstable read is not a safe reference dictionary.
    sites = [(text, box, ids) for text, box, ids in candidates
             if not any(t != text and _iou(b, box) >= .55 for t, b, _ in candidates)]
    signatures = [np.empty((len(rows), len(text), 200), np.float32) for text, _, _ in sites]
    scenes = []
    previous = None
    scene = 0
    with video_preview.decode(src, size) as frames:
        for i, (row, raw) in enumerate(zip(rows, frames, strict=True)):
            gray = np.asarray(Image.frombytes("RGB", size, raw).convert("L"))
            thumb = gray[::16, ::16].astype(np.int16)
            if previous is not None and np.mean(np.abs(thumb - previous)) > 35:
                scene += 1
            previous = thumb
            scenes.append(scene)
            for w in list(row["ocr"]):
                if _pane(w, gray):
                    row["ocr"].remove(w)
                    row["ocr_review"].append({**w, "review_reason": "solid_cells"})
                    stats["rejected"] += 1
            for (text, box, _), features in zip(sites, signatures):
                features[i] = _embedding(gray, box, len(text))
    for (text, box, anchors), features in zip(sites, signatures):
        for i, row in enumerate(rows):
            if i in anchors:
                continue
            refs = [k for k in range(max(0, i-_RADIUS), min(len(rows), i+_RADIUS+1))
                    if k in anchors and scenes[i] == scenes[k]]
            before = len(row["ocr_review"])
            action = _check(row, text, box, features, i, refs)
            if action:
                stats[action] += 1
                stats["rejected"] += len(row["ocr_review"]) - before + int(action == "verified")
    return stats
