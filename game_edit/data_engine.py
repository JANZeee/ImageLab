"""Route numeric HUD claims, retaining both evidence and omissions for each frame."""
import json
from collections import Counter
from datetime import UTC, datetime
from math import ceil

from . import api_usage, hud_history
from . import cs2_page_audit as audit
from .job_progress import checkpoint
from .model_policy import gemini_key, provider_for
from .workflow import write_json

VERSION = "numeric-routing-v1"
LIMIT = 2  # Independent numeric ownership batches, shared by initial and extra fields.
BATCH = audit.CLAIM_BATCH_SIZE


def _box(b):
    return (isinstance(b, list) and len(b) == 4 and all(type(x) is int for x in b)
            and 0 <= b[0] < b[2] and 0 <= b[1] < b[3])


def _strong(n):
    return type(n) in (int, float) and .90 <= n <= 1


def _evidence(field, words):
    """2 = cross-view agreement, 1 = aligned single read, 0 = weak or conflicting."""
    b = field.get("bbox_xyxy")
    text = field.get("raw_text")
    if not _box(b) or not isinstance(text, str) or not any(c.isdigit() for c in text):
        return 0
    area = (b[2] - b[0]) * (b[3] - b[1])
    found = 0
    for w in words:
        if not isinstance(w, dict) or not _box(a := w.get("bbox_xyxy")):
            continue
        overlap = (max(0, min(a[2], b[2]) - max(a[0], b[0])) *
                   max(0, min(a[3], b[3]) - max(a[1], b[1])))
        other = (a[2] - a[0]) * (a[3] - a[1])
        if overlap < .5 * min(area, other):
            continue
        view = w.get("cross_view")
        if (found or overlap < .5 * (area + other - overlap)
                or audit.normalized(w.get("text")) != audit.normalized(text)
                or not _strong(w.get("score"))):
            return 0
        found = 1
        if (isinstance(view, dict) and view.get("status") == "supported" and
                type(view.get("views")) is int and view["views"] >= 2 and
                not view.get("alternatives") and _strong(view.get("score"))):
            found = 2
    return found


def local_support(field, words):
    """Corroborate printed digits only. This never establishes semantic ownership."""
    return _evidence(field, words) == 2


def cheaper_review(review, recheck):
    """Only use a known cheaper model within the already configured provider."""
    provider = provider_for(review)
    if review == recheck or provider != provider_for(recheck):
        return False
    now = datetime.now(UTC)
    low, high = (api_usage.rate(provider, m.split(":", 1)[-1], now) for m in (review, recheck))
    return all(low.get(k) and high.get(k) and low[k] < high[k] for k in ("input", "output"))


def signature(mode, review, recheck, word_recipe):
    return audit.fingerprint([VERSION, audit.RECIPE, mode, review, recheck, word_recipe, LIMIT, BATCH])


def candidates(fields):
    # A failed first read can still have localized text worth verifying blindly.
    return [({**f, "status": "observed"} if f.get("status") == "unreadable"
             and f.get("evidence_type") == "text" and f.get("field_type") in {"number", "ratio", "timer"}
             else f) for f in fields]


def _resolved(check):
    return (check.get("status") == "supported" and check.get("literal_match") is True
            and check.get("judge_decision") == "supported"
            and all(isinstance(check.get(k), str) and check[k].strip()
                    for k in ("visible_owner", "evidence", "observed_literal"))
            and audit.normalized(check["observed_literal"]) == audit.normalized(check["claim"][2]))


def _defer(index, field, reason):
    return {"index": index, "claim": audit.claim(field), "status": "deferred", "reason": reason,
                "literal_match": False, "visible_owner": "", "evidence": ""}


class NumericReview:
    """One budget for a whole frame. Each judge sees pixels, never the OCR answer."""

    def __init__(self, image, subtype, *, mode, review, recheck, signature, words=(),
                 parent_image=None, parent_report=None, cache=None, sha=None):
        self.image, self.subtype = image, subtype
        self.mode, self.review, self.recheck = mode, review, recheck
        self.signature = signature
        self.words = words if mode != "full" else ()
        self.light = bool(self.words) and cheaper_review(review, recheck)
        self.parent_image, self.parent_report = parent_image, parent_report
        self.cache, self.sha = cache, sha
        self.count = Counter()
        self.limit = LIMIT if mode == "limited" else None
        self.failed = False

    def _batch(self, batch, role):
        """Resume successful batches after cancellation or an interrupted request."""
        rows = [field for _, field in batch]
        model = self.review if role == "standard" else self.recheck
        # Switching Limited → Full need not pay a second time for exactly the
        # same independent batch. A standard review cannot satisfy a full one.
        key = audit.fingerprint([VERSION, audit.RECIPE, self.sha, self.subtype, role, model,
                                 audit.reading_signature(rows)])
        # Keep the filename short for portable workspaces. Validate the full
        # digest below even if two batches have the same filename prefix.
        path = self.cache / (key[:24] + ".json") if self.cache and self.sha else None
        checkpoint()
        if path and path.is_file():
            try:
                saved = json.loads(path.read_bytes())
                checks = saved["checks"]
                if (saved["checksum"] == audit.fingerprint([key, checks])
                        and len(checks) == len(rows)
                        and all(c["claim"] == audit.claim(rows[i]) and c["index"] == i
                                for i, c in enumerate(checks))):
                    return checks, "cache"
            except (OSError, KeyError, TypeError, ValueError):
                pass
        self.count[role + "_batches"] += 1
        self.count[role] += len(rows)
        try:
            checks = audit.verify_claims(self.image, rows, self.subtype, model, gemini_key())
            if len(checks) != len(rows) or any(
                    c.get("index") != i or c.get("claim") != audit.claim(rows[i])
                    for i, c in enumerate(checks)):
                raise ValueError("Incomplete or mismatched numeric review")
        except (OSError, ValueError, RuntimeError):
            if role == "full":
                self.failed = True
            return [_defer(i, f, "unavailable") for i, f in enumerate(rows)], role
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json(path, {"checks": checks, "checksum": audit.fingerprint([key, checks])})
        return checks, role

    def _send(self, pending, role, result):
        escalate = {}
        for start in range(0, len(pending), BATCH):
            batch = pending[start:start+BATCH]
            if role == "full" and self.limit is not None:
                if self.limit == 0:
                    for i, f in batch:
                        result[i] = _defer(i, f, "budget")
                    continue
                # Count cached batches against the same frame allowance on retries.
                self.limit -= 1
            checks, source = self._batch(batch, role)
            for (i, f), c in zip(batch, checks, strict=True):
                if role == "standard" and not _resolved(c):
                    escalate[i] = c
                    continue
                if c["status"] == "supported" and not _resolved(c):
                    c = {**c, "status": "uncertain"}
                result[i] = {**c, "index": i, "route": source}
        return escalate

    def run(self, fields, existing=None, *, extra=False):
        rows = audit.numeric_rows(candidates(fields), self.image.size)
        result = {}
        if self.mode != "full" and not extra:
            inherited = hud_history.reusable_checks(
                self.image, self.parent_image, self.parent_report, fields, self.subtype, signature=self.signature)
            result = {i: {**inherited[i], "route": "parent"} for i, _ in rows if i in inherited}
        if existing and existing.get("model") == self.recheck and existing.get("page_subtype") == self.subtype:
            for c in existing.get("numeric_checks", []):
                i = c.get("index")
                if (type(i) is int and 0 <= i < len(fields) and c.get("claim") == audit.claim(fields[i])
                        and (c.get("status") != "supported" or _resolved(c))):
                    result[i] = {**c, "route": "page_audit"}
        pending = [(i, f) for i, f in rows if i not in result]
        easy = []
        if self.light:
            keys = Counter(f.get("key") for _, f in rows)
            for i, f in pending:
                if (fields[i].get("status") == "observed" and
                        (f.get("owner") or (keys[f["key"]] == 1 and f.get("label")))
                        and f.get("binding_status") in (None, "supported") and local_support(f, self.words)):
                    easy.append((i, f))
        # Avoid paying for an extra pass when it cannot eliminate a recheck batch.
        if self.mode == "adaptive" and ceil((len(pending)-len(easy))/BATCH) == ceil(len(pending)/BATCH):
            easy = []
        escalated = self._send(easy, "standard", result)
        direct = [(i, f) for i, f in pending if i not in result]
        if self.mode == "limited" and self.words and len(direct) > self.limit * BATCH:
            # A crowded grid may list cropped or unreadable cells first.
            # Rank evidence, never the proposed value or the historical verdict.
            direct.sort(key=lambda row: (row[0] in escalated, _evidence(row[1], self.words)), reverse=True)
        self._send(direct, "full", result)
        for i, first in escalated.items():
            final = result[i]
            if final.get("reason") != "budget":
                self.count["escalated"] += 1
            if (final["status"] == "supported" and
                    first["status"] in ("wrong_owner", "unconfirmed_reading")):
                final.update(status="conflict", first_verdict=first["status"])
        return [result[i] for i, _ in rows]

    def receipt(self, checks, fields):
        hard = []
        for c in checks:
            if c["status"] == "supported":
                continue
            i = c["index"]
            hard.append({"index": i, "reason": c.get("reason", c["status"]),
                         **{k: fields[i].get(k) for k in ("key", "owner", "raw_text", "bbox_xyxy")}})
        return {"version": VERSION, "signature": self.signature, "subtype": self.subtype,
                "mode": self.mode, "total": len(checks), "hard_examples": hard,
                "reused": sum(c.get("route") in ("parent", "page_audit", "cache") for c in checks),
                "pending": sum(h["reason"] == "budget" for h in hard),
                "batch_limit": LIMIT if self.mode == "limited" else None,
                **{k: self.count[k] for k in ("standard", "full", "escalated", "standard_batches", "full_batches")}}
