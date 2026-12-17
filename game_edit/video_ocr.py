"""Track proposals between detection passes. Every read still uses current pixels."""
import re
import unicodedata

import numpy as np

from . import annotation_policy, harness_policy, local_ppocr
from .experiment import _iou


VERSION = "video-ocr-v5"
WINDOWS = "Windows.Media.Ocr"
PP = "PP-OCR"


def allow_ppocr():
    # Legacy Windows jobs can use the old OS-only reader. On other platforms
    # PP-OCR is the only local reader, including with enhanced scoring disabled.
    return harness_policy.enabled() or not annotation_policy.has_windows_ocr()


def profile():
    """Resolve local files only for a requested OCR job. Never install or call a provider."""
    folder = None
    if allow_ppocr():
        try:
            if "ppocr" in annotation_policy.available():
                folder = annotation_policy.model_dir()
        except (OSError, ValueError):
            pass  # Keep the built-in recognizer available if local settings cannot be read.
    if not annotation_policy.has_windows_ocr():
        # Do not reuse Windows-fused checkpoints when moving a task to a Mac.
        if not folder:
            return None, f"{VERSION}/unavailable"
        return folder, f"{VERSION}/local-only/{annotation_policy.local_recipe('ppocr')}"
    recipe = annotation_policy.local_recipe("ppocr" if folder else "windows")
    return folder, f"{VERSION}/{recipe}"


def _counter(text):
    """Keep visible separators. Never invent punctuation between separate numbers."""
    text = unicodedata.normalize("NFKC", text).strip()
    text = re.sub(r"\s*([:/])\s*", r"\1", text)
    return text if re.fullmatch(r"(?:[0-9]{1,5}/[0-9]{1,5}|[0-9]{1,3}(?::[0-9]{1,2}){1,2})", text) else None


def _join_fragments(rows):
    """Keep separators physically bracketed by two unambiguous digit boxes."""
    for sep in list(rows):
        if unicodedata.normalize("NFKC", sep["text"]).strip() not in (":", "/"):
            continue
        x, y, r, b = sep["bbox_xyxy"]
        left, right = [], []
        for w in rows:
            if not w["text"].isdecimal():
                continue
            l,t,u,d = w["bbox_xyxy"]
            h = d-t
            if not (t <= (y+b)/2 <= d and b-y <= 1.5*h):
                continue
            if -.2*h <= x-u <= .35*h:
                left.append(w)
            if -.2*h <= l-r <= .35*h:
                right.append(w)
        if len(left) != 1 or len(right) != 1 or left[0] is right[0]:
            continue
        before, after = left[0], right[0]
        l,t,_,d = before["bbox_xyxy"]
        _,a,u,c = after["bbox_xyxy"]
        text = _counter(before["text"] + sep["text"] + after["text"])
        if text and abs(t-a)+abs(d-c) <= .6*(d-t):
            rows.remove(before)
            rows.remove(after)
            rows.remove(sep)
            rows.append(dict(text=text, bbox_xyxy=[l, min(t,a,y), u, max(d,c,b)], source=WINDOWS))


def _counter_part(word, box, text):
    """Windows may pad a digit group beyond a tighter, punctuated PP box."""
    bounds = word["bbox_xyxy"]
    overlap = local_ppocr._within(bounds, box)
    if overlap >= .7:
        return True
    if overlap < .55 or word.get("source") != WINDOWS or word.get("review_reason"):
        return False
    raw = word["text"]
    if not raw.isdecimal():
        return False
    x, y, r, b = box
    l, t, u, d = bounds
    if not (x < (l+u)/2 < r and y < (t+d)/2 < b and u-l < .8*(r-x)):
        return False
    groups = re.split(r"[:/]", text)
    return ((raw == groups[0] and abs(l-x) <= .35*(b-y))
            or (raw == groups[-1] and abs(u-r) <= .35*(b-y)))


def _merge_counters(rows, extra):
    """Prefer a compact current-frame reading to fragments of the very same field."""
    rest = []
    for candidate in extra:
        text = _counter(candidate["text"])
        if not text:
            rest.append(candidate)
            continue
        box = candidate["bbox_xyxy"]
        x, y, r, b = box
        evidence = candidate.get("cross_view", {})
        supported = evidence.get("status") == "supported"
        if (candidate["score"] < (.93 if supported else .96)
                or evidence.get("status") == "conflict"
                or not .24 <= (r-x) / (max(1, b-y)*len(text)) <= 1.05):
            continue
        parts = sorted((word for word in rows if
                        _counter_part(word, box, text)),
                       key=lambda w: w["bbox_xyxy"][0])
        seen = "".join(unicodedata.normalize("NFKC", w["text"]).strip() for w in parts)
        if any(c.isalpha() for c in seen) and (
                len(parts) < 2 or not any(c.isdecimal() for c in seen)
                or any(c.isalpha() and c.isascii() for c in seen)):
            continue  # Never erase an unrelated ID.
        current = {**candidate, "text": text, "source": PP}
        raw_digits = "".join(c for c in seen if c.isdigit())
        digits = "".join(c for c in text if c.isdigit())
        if (any(c.isalpha() for c in seen) or (raw_digits and raw_digits not in digits)
                or (_counter(seen) and _counter(seen) != text)):
            for w in parts:
                w["review_reason"] = "ocr_conflict"
            if not supported:
                current["review_reason"] = "ocr_conflict"
        else:
            if seen == text and any(WINDOWS in w.get("source", "") for w in parts):
                current["source"] = WINDOWS + "+" + PP
            for w in parts:
                rows.remove(w)
        rows.append(current)
    return rest


def _screen_icons(rows):
    # A round stopwatch next to a time can be read as a separate zero by
    # Windows. Keep an ambiguous isolated glyph in review, never delete it.
    clocks = [w["bbox_xyxy"] for w in rows if not w.get("review_reason")
              and ":" in w["text"] and _counter(w["text"])]
    for word in rows:
        if word.get("source") != WINDOWS or word["text"] not in ("0", "O", "Ö", "〇"):
            continue
        x, y, r, b = word["bbox_xyxy"]
        h = b-y
        if r-x >= .8*h and any(0 <= l-r <= h and abs(t+d-y-b) <= h*.6
                              and .6*h <= d-t <= 1.7*h for l,t,_,d in clocks):
            word["review_reason"] = "possible_timer_icon"


def _verify_counters(rows, image, folder):
    """Escalate only current-frame counter conflicts to a distinct recognition crop."""
    pending = {}
    for word in rows:
        if (word.get("source") != PP or word.get("review_reason") != "ocr_conflict"
                or not _counter(word["text"])):
            continue
        x, y, r, b = word["bbox_xyxy"]
        h = b-y
        if h >= 14 and r-x >= 18:
            pad = max(1, round(h*.06))
            pending[x+pad,y+pad,r-pad,b-pad] = word
    if not pending:
        return
    try:
        checked = local_ppocr.read_regions(image, folder, list(pending)[:12])
    except (OSError, RuntimeError, ValueError, ImportError):
        return
    for hit in checked:
        word = pending.get(tuple(hit["bbox_xyxy"]))
        if word and hit["score"] >= .96 and _counter(hit["text"]) == word["text"]:
            word.pop("review_reason", None)
            word["region_check"] = {"bbox_xyxy": hit["bbox_xyxy"], "score": round(hit["score"], 5)}
    _screen_icons(rows)


def _tighten(rows, gray):
    """Shrink detector padding around high-contrast glyphs on uniform HUD panels."""
    for row in rows:
        if row.get("review_reason") or not (_counter(row["text"]) or (
                row.get("source") == PP and row.get("score", 0) >= .96 and row["text"].isalpha())):
            continue
        x,y,r,b = row["bbox_xyxy"]
        a = gray[y:b, x:r]
        if min(a.shape) < 12 or a.size > 60000:
            continue
        edges = np.concatenate((a[0], a[-1], a[:,0], a[:,-1]))
        if np.std(edges) > 20:
            continue
        delta = np.abs(a.astype(np.float32) - np.median(edges))
        mask = delta > max(40., float(np.percentile(delta, 95))*.45)
        if .12 < mask.mean() < .65:
            ys, xs = np.nonzero(mask)
            if np.ptp(ys)+1 >= .5*(b-y) and np.ptp(xs)+1 >= .6*(r-x):
                row["bbox_xyxy"] = [x+int(xs.min()), y+int(ys.min()),
                                    x+int(xs.max())+1, y+int(ys.max())+1]


def _merge(system, extra):
    # Preserve multilingual word boxes. A PP-OCR line spanning several separate
    # counters must not overwrite any one of their readings or duplicate them.
    rows = [{**w, "source": WINDOWS} for w in system or ()]
    _join_fragments(rows)
    additions = []
    for candidate in _merge_counters(rows, extra):
        text, box = candidate["text"], candidate["bbox_xyxy"]
        score = candidate["score"]
        evidence = candidate.get("cross_view", {})
        numeric = text.isdecimal()
        # Allow independently recognized words, never a compound line covering
        # multiple counters or a partial ID mixed with numbers.
        word = len(text) >= 3 and text.isalpha() and score >= .94
        if system is not None and not (numeric or word):
            continue
        supported = evidence.get("status") == "supported"
        conflicts = evidence.get("status") == "conflict"
        strong = not conflicts and (score >= .96 or (supported and score >= .93))
        peers = [w for w in rows if _iou(w["bbox_xyxy"], box) >= .30]
        if peers:
            if len(peers) > 1:
                continue
            peer = peers[0]
            if peer["text"] == text:
                if peer["source"] == WINDOWS:
                    peer["source"] = WINDOWS + "+" + PP
                continue
            # A numeric disagreement cannot be resolved just because the same
            # misread occurred on several frames. Keep the evidence for review.
            if not numeric or not any(c.isdigit() for c in peer["text"]) or not (strong or supported):
                continue
            raw = peer["text"]
            mixed_counter = (len(raw) == len(text) and raw[0].isdecimal() and raw[-1].isdecimal()
                             and sum(c.isalpha() for c in raw) == 1
                             and all(a.isalpha() or a == b for a, b in zip(raw, text)))
            peer["review_reason"] = "ocr_conflict"
            if not mixed_counter:
                strong = False
        entry = {"text": text, "bbox_xyxy": box, "source": PP, "score": round(score, 5)}
        if evidence:
            entry["cross_view"] = evidence
        if not strong:
            entry["review_reason"] = "ocr_conflict" if peers or conflicts else "weak_read"
        additions.append(entry)
    _screen_icons(rows)
    return rows + additions


def _split_lines(candidates, anchors):
    """Use prior *geometry* only for a newly read, unchanged multi-word line."""
    for candidate in candidates:
        parts = candidate["text"].split()
        if len(parts) < 2 or candidate["score"] < .94:
            yield candidate
            continue
        l, t, r, b = candidate["bbox_xyxy"]
        matched = []
        for token in parts:
            options = []
            for anchor in anchors:
                x, y, u, v = anchor["bbox_xyxy"]
                if (anchor["text"] == token and l-2 <= x < u <= r+2 and t-2 <= y < v <= b+2
                        and v-y >= (b-t)*.5 and (not matched or x >= matched[-1][2])):
                    options.append([x, y, u, v])
            if len(options) != 1:
                break
            matched.append(options[0])
        if len(matched) == len(parts) and _iou([matched[0][0], min(q[1] for q in matched),
                                                matched[-1][2], max(q[3] for q in matched)],
                                               candidate["bbox_xyxy"]) >= .52:
            for part, box in zip(parts, matched, strict=True):
                yield dict(text=part, bbox_xyxy=box, score=candidate["score"])
        else:
            yield candidate


class RegionTracker:
    """Job-scoped proposal state. Resume from the same durable per-frame records."""
    def __init__(self, fps):
        self.interval = min(10, max(2, round(fps / 3)))
        self.gray = None
        self.boxes = []
        self.anchors = []

    def proposals(self, index, gray):
        if self.gray is None:
            return None
        import cv2 as cv

        change = cv.absdiff(gray[::8, ::8], self.gray[::8, ::8])
        if change.mean() > 32 or (change > 48).mean() > .35:
            self.anchors = []
            return None
        if index % self.interval == 0 or not self.boxes:
            return None
        height, width = gray.shape
        tracked = []
        for x, y, r, b in self.boxes:
            if not (0 <= x < r <= width and 0 <= y < b <= height):
                continue
            # A tight search follows small moving labels. A stable region keeps
            # its original geometry, even when the value changes in place.
            prior = self.gray[y:b, x:r]
            if prior.std() < 5:
                continue
            radius = max(4, min(16, (b-y)//2))
            l, t = max(0, x-radius), max(0, y-radius)
            area = gray[t:b+radius, l:r+radius]
            scores = cv.matchTemplate(area, prior, cv.TM_CCOEFF_NORMED)
            _, peak, _, (dx, dy) = cv.minMaxLoc(scores)
            if peak >= .70 and peak > scores[y-t, x-l]+.06:
                dx, dy = dx+l-x, dy+t-y
                tracked.append([x+dx, y+dy, r+dx, b+dy])
            elif scores[y-t, x-l] >= .32:
                tracked.append([x, y, r, b])
        return tracked if len(tracked) >= len(self.boxes)*.5 else None

    def remember(self, gray, item):
        self.gray = gray
        self.boxes = item.get("ocr_regions", [])
        self.anchors = [w for w in item.get("words") or [] if not w.get("review_reason")][:96]


def read(image, pool, system_reader, folder, *, tracker=None, index=0, gray=None, record=None):
    """Overlap the optional Windows reader with local PP-OCR where available."""
    if not folder:
        words = system_reader(image) if system_reader else None
        return words, WINDOWS if words is not None else None
    future = pool.submit(system_reader, image) if system_reader else None
    try:
        boxes = tracker.proposals(index, gray) if tracker else None
        if boxes:
            extra = local_ppocr.read_regions(image, folder, boxes)
            # A changed layout or a disappearing panel must not strand the reader.
            if len(extra) < .35 * len(boxes):
                boxes = None
        if not boxes:
            extra = local_ppocr.read(image, folder, tiled=True)
        if record is not None:
            record["ocr_scan"] = "regions" if boxes else "full"
            record["ocr_regions"] = boxes or [w["bbox_xyxy"] for w in extra][:80]
    except (OSError, RuntimeError, ValueError, ImportError):
        words = future.result() if future else None
        if record is not None:
            record.update(ocr_regions=[], ocr_scan="fallback")
        return words, WINDOWS if words is not None else None
    system = future.result() if future else None
    if tracker and system is not None:
        extra = list(_split_lines(extra, tracker.anchors))
    rows = _merge(system, extra)
    _verify_counters(rows, image, folder)
    if gray is not None:
        _tighten(rows, gray)
    return rows, PP if system is None else WINDOWS + "+" + PP
