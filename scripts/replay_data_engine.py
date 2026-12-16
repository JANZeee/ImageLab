"""Replay the local HUD evidence gate on saved frame reports, without model calls.

Example: python scripts/replay_data_engine.py --runs runs --runs runs/study/w --out build/replay.json
The saved reviewer is a comparison signal. This does not measure accuracy or API savings.
"""

import argparse
import json
import re
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game_edit import cs2_page_audit as audit
from game_edit import data_engine, storage_path
from game_edit.workflow import write_json

GROUPS = ("matched", "unmatched", "unavailable")
REASONS = {"wrong_owner", "unconfirmed_reading", "uncertain", "budget", "unverified", "conflict", "unavailable"}
MODES = ("full", "adaptive", "limited")
PROFILE = {"review": "gemini-3.1-flash-lite", "recheck": "gemini-4-argon"}
METRICS = ("full_batches", "standard_batches", "supported", "deferred", "deferred_supported")


def _counts(verdicts):
    total = sum(verdicts.values())
    return {
        "total": total,
        "supported": verdicts["supported"],
        "non_supported": total - verdicts["supported"],
        "reasons": {k: verdicts[k] for k in sorted(verdicts) if k != "supported"},
    }


def _summarize(groups):
    by_group = {name: _counts(groups[name]) for name in GROUPS}
    matched = by_group["matched"]["total"]
    eligible = matched + by_group["unmatched"]["total"]
    return {
        "checks": eligible + by_group["unavailable"]["total"],
        "eligible": eligible,
        "match_rate": matched / eligible if eligible else None,
        **by_group,
    }


def _evaluate(report):
    ocr = report["ocr"]
    fields = (ocr.get("hud") or {}).get("fields", [])
    checks = ocr.get("numeric_checks", [])
    words = ocr.get("words")
    local = (ocr.get("word_source") == "local_ppocr" and ocr.get("word_status", "ready") == "ready"
             and isinstance(words, list))
    groups = {name: Counter() for name in GROUPS}
    rejected = Counter()
    indices = Counter(c["index"] for c in checks if isinstance(c, dict) and type(c.get("index")) is int)
    for check in checks:
        index = check.get("index") if isinstance(check, dict) else None
        if type(index) is not int or not 0 <= index < len(fields) or not isinstance(fields[index], dict):
            rejected["invalid_index"] += 1
            continue
        if indices[index] > 1:
            rejected["duplicate_index"] += 1
            continue
        field = fields[index]
        if check.get("claim") != audit.claim(field):
            rejected["claim_mismatch"] += 1
            continue
        group = "unavailable"
        if local:
            group = "matched" if data_engine.local_support(field, words) else "unmatched"
        status = check.get("status")
        groups[group][status if status == "supported" or status in REASONS else "other"] += 1
    return groups, rejected, local


class _StoredReview(data_engine.NumericReview):
    """Keep the actual router, replacing both model calls with the same saved verdict."""

    def _batch(self, batch, role):
        self.count[role + "_batches"] += 1
        self.count[role] += len(batch)
        return [{**self.verdicts[self.offset + i], "index": j} for j, (i, _) in enumerate(batch)], role


def _simulate(report, local):
    ocr = report["ocr"]
    checks = ocr.get("numeric_checks")
    if report.get("status") != "ready" or not checks or ocr.get("error"):
        return None
    hud, size = ocr["hud"], report["image_size"]
    if (hud.get("detail_status") == "partial" or hud.get("image_size", size) != size
            or len(size) != 2 or not all(type(n) is int and n > 0 for n in size)):
        return None
    fields = hud["fields"]
    rows = audit.numeric_rows(data_engine.candidates(fields), size)
    verdicts = {c["index"]: c for c in checks}
    if (len(rows) != len(checks) or set(verdicts) != {i for i, _ in rows}
            or any(c["status"] not in ("supported", "wrong_owner", "uncertain", "unconfirmed_reading")
                   for c in checks)):
        return None
    # The second discovery pass appends its own numeric fields. It shares the
    # same budget, but starts a new batch and resets its field indices to zero.
    split = next((i for i, f in enumerate(fields) if f.get("source") == "gemini_region_reading"), len(fields))
    if any(f.get("source") != "gemini_region_reading" for f in fields[split:]):
        return None
    result = {}
    for mode in MODES:
        router = _StoredReview(SimpleNamespace(size=size), hud.get("screen_type", "unclassified"),
                               mode=mode, signature="offline", words=ocr["words"] if local else (), **PROFILE)
        router.verdicts, router.offset = verdicts, 0
        judged = router.run(fields[:split])
        router.offset = split
        judged.extend({**c, "index": split + c["index"]} for c in router.run(fields[split:], extra=True))
        if mode == "full" and any(c["status"] != verdicts[c["index"]]["status"] for c in judged):
            return None
        pending = [c["index"] for c in judged if c["status"] == "deferred"]
        result[mode] = {
            "full_batches": router.count["full_batches"], "standard_batches": router.count["standard_batches"],
            "supported": sum(c["status"] == "supported" for c in judged),
            "deferred": len(pending),
            "deferred_supported": sum(verdicts[i]["status"] == "supported" for i in pending),
        }
    return result


def replay(roots, *, simulate=False):
    """One report per image. Prefer usable local evidence, then a stable path order."""
    selected = {}
    skipped = Counter()
    scanned = 0
    for root in sorted({storage_path(Path(path)) for path in roots}):
        folder = root / "frame-labels-v5"
        if not folder.is_dir():
            raise ValueError("Each --runs directory must contain frame-labels-v5")
        for path in sorted(folder.glob("*/*/report.json")):
            scanned += 1
            case, digest = path.parts[-3:-1]
            try:
                report = json.loads(path.read_bytes())
                if (not re.fullmatch("[0-9a-f]{64}", digest) or report.get("image_sha256") != digest
                        or report.get("case_id") != case
                        or (report["ocr"].get("hud") or {}).get("image_sha256", digest) != digest):
                    skipped["identity_mismatch"] += 1
                    continue
                groups, rejected, local = _evaluate(report)
            except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError):
                skipped["invalid_report"] += 1
                continue
            has_checks = any(groups.values())
            rank = (has_checks, local, report.get("status") == "ready")
            if digest in selected:
                skipped["duplicate_image"] += 1
                if selected[digest][0] >= rank:
                    continue
            simulation = None
            if simulate and not rejected:
                try:
                    simulation = _simulate(report, local)
                except (ValueError, TypeError, AttributeError, KeyError, IndexError):
                    # Historical reports can lack metadata needed to reconstruct the two passes.
                    pass
            selected[digest] = (rank, sha256(case.encode()).hexdigest(), groups, rejected, simulation)

    combined = {name: Counter() for name in GROUPS}
    cases = []
    excluded = Counter()
    for digest, (_, case_hash, groups, rejected, simulation) in sorted(selected.items()):
        cases.append({"image_sha256": digest, "case_sha256": case_hash, **_summarize(groups),
                      "excluded_checks": dict(rejected)})
        if simulate:
            cases[-1]["simulation"] = simulation
        excluded.update(rejected)
        for name in GROUPS:
            combined[name].update(groups[name])
    result = {
        "schema_version": 1,
        "scope": "Saved numeric judgments only. Local PP-OCR match rate excludes unavailable evidence.",
        "comparison": "Historical reviewer verdicts may be wrong. No inference, accuracy or cost measurement.",
        "reports_scanned": scanned, "skipped_reports": dict(skipped), "unique_images": len(cases),
        "excluded_checks": dict(excluded), "totals": _summarize(combined), "cases": cases,
    }
    if simulate:
        comparable = [c for c in cases if c["simulation"] is not None]
        result["simulation"] = {
            "assumption": "Both judges return the same historical verdict. No cache or parent reuse. "
                          "Batch counts are simulated, not measured costs or accuracy.",
            "profile": PROFILE, "version": data_engine.VERSION, "batch_size": data_engine.BATCH,
            "limited_full_batches_per_frame": data_engine.LIMIT, "comparable_images": len(comparable),
            "skipped_images": len(cases) - len(comparable), "checks": sum(c["checks"] for c in comparable),
            "totals": {mode: {k: sum(c["simulation"][mode][k] for c in comparable) for k in METRICS}
                       for mode in MODES},
        }
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", action="append", type=Path, required=True, help="Repeat for each runs directory")
    parser.add_argument("--out", type=Path, required=True, help="Destination JSON file")
    parser.add_argument("--simulate", action="store_true", help="Replay the three numeric review budgets offline")
    args = parser.parse_args(argv)
    out = storage_path(args.out)
    if out.suffix.lower() != ".json" or "frame-labels-v5" in (p.lower() for p in out.parts):
        parser.error("Choose a JSON output file outside the saved frame reports")
    try:
        result = replay(args.runs, simulate=args.simulate)
    except ValueError as exc:
        parser.error(str(exc))
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, result)
    print(json.dumps({k: v for k, v in result.items() if k != "cases"}, sort_keys=True))


if __name__ == "__main__":
    main()
