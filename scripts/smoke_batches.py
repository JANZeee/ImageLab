"""Offline, end-to-end batch smoke. No provider access or persistent workbench data."""
import argparse
from collections import Counter, defaultdict
from io import BytesIO
import json
from pathlib import Path
import tempfile
import time
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from smoke_image_pipeline import check_archive, digest, fixture, frame_annotations, gemini, lab, offline, poll, server
from game_edit import api_usage, training_export


def receipt():
    api_usage.record("gemini", "gemini-nano-banana-2.1", "image", {"usageMetadata": {
        "promptTokenCount": 100, "candidatesTokenCount": 1000, "totalTokenCount": 1100,
        "candidatesTokensDetails": [{"modality": "IMAGE", "tokenCount": 1000}]}})


def wait_batch(work, ident, goal, timeout):
    deadline = time.monotonic() + timeout
    last = -1
    while time.monotonic() < deadline:
        data = work.request("batches/" + ident)
        if data["draws"] // 10 != last or data["state"] != "running":
            print(data["state"], data["draws"], Counter(s["state"] for s in data["steps"]), flush=True)
            last = data["draws"] // 10
        bad = [s for s in data["steps"] if s["state"] in {"failed", "review", "cancelled"}]
        assert not bad, bad[:2]
        if data["state"] == goal:
            return data
        assert data["state"] == "running", (data["state"], data["reason"])
        time.sleep(.6)
    raise AssertionError(("Timeout", data["draws"], data["state"], data["reason"]))


def paired_export(work, cases, parents, out):
    params = {"purpose": "edit_pairs", "case_ids": list(cases)}
    report = work.request("training/preflight", params)
    print("Pair preflight", report["accepted"], report["total"], flush=True)
    assert {row["case_id"] for row in report["rows"] if row["eligible"]} == set(parents), report["rows"][:3]
    key = report["preflight_id"]
    work.request("training/jobs", {**params, "preflight_id": key}, expected=(202,))

    def ready():
        result = work.request("training/jobs/" + key)
        assert result["state"] in ("ready", "queued", "running"), result.get("error")
        return result if result["state"] == "ready" else None

    job = poll(ready)
    seen = set()
    for part in job["parts"]:
        n = part["number"]
        raw = work.request(f"training/jobs/{key}/{n}.zip")
        assert digest(raw) == part["sha256"]
        training_export.verify_archive(raw)
        with ZipFile(BytesIO(raw)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            for sample in manifest["samples"]:
                cid = sample["case_id"]
                assert cid not in seen
                seen.add(cid)
                labels = json.loads(archive.read(f"samples/{cid}/annotations.json"))
                assert labels["before"]["parent_case_id"] == parents[cid]
                assert labels["before"]["image_sha256"] == cases[parents[cid]]["after_sha256"]
                assert labels["after"]["image_sha256"] == cases[cid]["after_sha256"]
        if out:
            (out / f"pairs-{n}.zip").write_bytes(raw)
    assert seen == set(parents)
    return {"accepted": len(seen), "selected": report["total"], "parts": len(job["parts"]),
            "revision": job["release"]["revision"]}


def run(folder, count, timeout, out):
    edits = ["Change the background tint.", "Change the tint again."]
    items = [{"title": f"Sample {i}", "prompt": f"Offline demo scene {i}.",
              "edits": edits if i <= 5 else []} for i in range(1, count + 1)]
    plan = {"name": "Offline load", "source": {"items": items}, "reference_policy": "text",
            "max_draws": 3, "budget_usd": None}
    total = count + 10

    def draw(*args, **kwargs):
        calls["draw"] += 1
        receipt()
        return fixture(calls["draw"]), {"provider": "fixture"}

    def edit(*args, **kwargs):
        calls["edit"] += 1
        receipt()
        return fixture(150 + calls["edit"])

    def words(*args, **kwargs):
        api_usage.record("gemini", "gemini-3.1-flash-lite", "vision", {"usageMetadata": {
            "promptTokenCount": 80, "candidatesTokenCount": 20, "totalTokenCount": 100}})
        return mock_words(*args, **kwargs)

    with offline(folder) as calls, patch.object(gemini, "generate_image_with_details", draw), \
            patch.object(lab, "edit_image", edit):
        mock_words = frame_annotations._gemini_words
        with patch.object(frame_annotations, "_gemini_words", words), server(folder) as work:
            # Freeze the dollar cap to exactly one generation at the active test rates.
            single = work.request("batches/preview", {"source": {"items": [{"prompt": "Offline demo."}]}})
            plan["budget_usd"] = single["estimated_usd"]
            assert plan["budget_usd"] > 0
            preview = work.request("batches/preview", plan)
            assert preview["can_start"] and preview["planned_draws"] == total, preview.get("warning")
            request = {**plan, "preview_id": preview["preview_id"], "request_id": uuid4().hex}
            ident = work.request("batches", request, expected=(202,))["id"]
            assert work.request("batches", request, expected=(202,))["id"] == ident
            initial = wait_batch(work, ident, "budget", timeout)
            assert (initial["draws"], initial["reason"], initial["calls"]) == (1, "budget_usd", 2)
            work.request("batches/control", {"id": ident, "action": "limits", "budget_usd": None})
            work.request("batches/control", {"id": ident, "action": "resume"})
            hold = wait_batch(work, ident, "budget", timeout)
            assert (hold["draws"], hold["reason"]) == (3, "max_draws")
            assert calls["draw"] + calls["edit"] == 3

        with patch.object(frame_annotations, "_gemini_words", words), server(folder) as work:
            restored = work.request("batches/" + ident)
            assert restored["state"] == "budget" and restored["draws"] == 3
            work.request("batches/control", {"id": ident, "action": "limits", "max_draws": total})
            work.request("batches/control", {"id": ident, "action": "resume"})
            data = wait_batch(work, ident, "completed", timeout)
            assert data["done"] == data["total"] == count and not data["failed"] and not data["review"]
            assert data["draws"] == total and data["calls"] == 2 * total and not data["unpriced"]
            ledger = api_usage.summary()["totals"]
            assert ledger["total_tokens"] == data["tokens"] == total * 1200 and ledger["calls"] == total * 2
            assert ledger["cost_nano"] / 1e9 == data["used_usd"] > 0
            cases = {row["id"]: row for row in work.request("cases")["cases"]}
            assert len(cases) == len(data["case_ids"]) == total and set(cases) == set(data["case_ids"])
            assert len({case["after_sha256"] for case in cases.values()}) == total
            groups = defaultdict(list)
            tasks = {}
            parents = {}
            for step in data["steps"]:
                assert step["state"] == "ready" and step["integrity"] == "passed", step
                cid = step["case_id"]
                family = groups[step["item"]]
                if step["kind"] == "edit":
                    assert step["task_id"] == tasks[step["item"]]
                    parents[cid] = family[-1]
                    assert cases[cid]["parent_case_id"] == family[-1]
                else:
                    assert not family
                    tasks[step["item"]] = step["task_id"]
                family.append(cid)
                assert check_archive(work, cases[cid], cases.get(parents.get(cid))) == "passed"
            assert Counter(map(len, groups.values())) == Counter({1: count - 5, 3: 5})
            assert len(set(tasks.values())) == count
            for item, family in groups.items():
                if len(family) > 1:
                    assert work.request("tasks/" + tasks[item])["task"]["case_ids"] == family
            assert calls["draw"] == count and calls["edit"] == 10
            assert calls["words"] == calls["players"] == calls["segment"] == total
            assert not calls["external_attempts"]
            pairs = paired_export(work, cases, parents, out)
            return {"offline": True, "state": data["state"], "tasks": count, "edits": 10,
                    "budget_usd": plan["budget_usd"], "first_pause_draws": initial["draws"],
                    "draw_limit_before_restart": 3, "draw_limit_resumed": total, "duplicate_submit": "deduplicated",
                    "fixture_calls": dict(calls), "external_connections": 0, "verified_image_exports": len(cases),
                    "checked_per_image": ["image hash", "OCR", "HUD", "player", "YOLO", "depth", "semantic", "instance"],
                    "integrity_passed": len(cases), "pair_export": pairs, "simulated_tokens": data["tokens"],
                    "simulated_usd": data["used_usd"], "simulated_receipts": data["calls"]}


def main():
    if not __debug__:
        raise RuntimeError("Assertions are required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not 5 <= args.count <= 100 or args.timeout < 1:
        parser.error("Use 5–100 items and a positive timeout in seconds")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="imagelab-batches-") as tmp:
        report = run(Path(tmp), args.count, args.timeout, args.out)
    report["seconds"] = round(time.monotonic() - start, 2)
    summary = json.dumps(report, indent=2)
    if args.out:
        (args.out / "report.json").write_text(summary + "\n", encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
