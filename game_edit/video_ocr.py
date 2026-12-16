"""Frame-local OCR evidence. Temporal checks may reject a read, never invent one."""
from . import annotation_policy, harness_policy, local_ppocr
from .experiment import _iou


VERSION = "video-ocr-v2"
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
        if system is not None and not numeric:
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
            if not any(c.isdigit() for c in peer["text"]) or not (strong or supported):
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


def read(image, pool, system_reader, folder):
    """Use the existing analysis pool, overlapping Windows OCR with CPU inference."""
    if not folder:
        words = system_reader(image)
        return words, WINDOWS if words is not None else None
    future = pool.submit(system_reader, image)
    try:
        extra = local_ppocr.read(image, folder, tiled=True)
    except (OSError, RuntimeError, ValueError, ImportError):
        words = future.result()
        return words, WINDOWS if words is not None else None
    system = future.result()
    return _merge(system, extra), PP if system is None else WINDOWS + "+" + PP
