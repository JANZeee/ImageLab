"""Track proposals between detection passes. Every read still uses current pixels."""
import numpy as np

from . import annotation_policy, harness_policy, local_ppocr
from .experiment import _iou


VERSION = "video-ocr-v3"
WINDOWS = "Windows.Media.Ocr"
PP = "PP-OCR"


def profile():
    """Resolve local files only for a requested OCR job. Never install or call a provider."""
    folder = None
    if harness_policy.enabled():
        try:
            if "ppocr" in annotation_policy.available():
                folder = annotation_policy.model_dir()
        except (OSError, ValueError):
            pass  # Keep the built-in recognizer available if local settings cannot be read.
    recipe = annotation_policy.local_recipe("ppocr" if folder else "windows")
    return folder, f"{VERSION}/{recipe}"


def _merge(system, extra):
    # Preserve multilingual word boxes. A PP-OCR line spanning several separate
    # counters must not overwrite any one of their readings or duplicate them.
    rows = [{**w, "source": WINDOWS} for w in system or ()]
    additions = []
    for candidate in extra:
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
    """Use the existing analysis pool, overlapping Windows OCR with CPU inference."""
    if not folder:
        words = system_reader(image)
        return words, WINDOWS if words is not None else None
    future = pool.submit(system_reader, image)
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
        words = future.result()
        if record is not None:
            record.update(ocr_regions=[], ocr_scan="fallback")
        return words, WINDOWS if words is not None else None
    system = future.result()
    if tracker and system is not None:
        extra = list(_split_lines(extra, tracker.anchors))
    return _merge(system, extra), PP if system is None else WINDOWS + "+" + PP
