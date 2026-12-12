"""Run one game's paired scene-generation experiment through workbench agents."""
import argparse
import base64
import json
import os
import sys
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_edit import agent_settings, gameplay_fidelity, scene_generation
from game_edit.catalog import Catalog, RevisionConflict, default_dataset, digest, visible_image_key
from game_edit.images import publish_bytes
from game_edit.layout import _render_lock
from game_edit.model_policy import agent_models, gemini_key
from game_edit.workflow import write_json


def immutable(path, data):
    try:
        publish_bytes(data, path)
    except FileExistsError:
        if path.read_bytes() != data:
            raise RevisionConflict(f"Experiment inputs or output bytes changed: {path.name}")


def sources(study, slug):
    directory = study / "sources" / slug
    document = json.loads((directory / "metadata.json").read_bytes())
    rows = {row["role"]: row for row in document["sources"]}
    if (document["game"] != slug or set(rows) != {"input", "audit", "holdout"}
            or len(document["sources"]) != len(rows)):
        raise ValueError("The source manifest must contain all three distinct roles.")
    evidence = {}
    unique_frames = set()
    for role, meta in rows.items():
        raw = (directory / (role + ".png")).read_bytes()
        if (meta["game"] != slug or meta["file"] != role + ".png" or meta["sha256"] != digest(raw)
                or not meta["source_url"].startswith("https://")):
            raise ValueError(f"Source manifest mismatch for {slug}/{role}.")
        pixels = visible_image_key(BytesIO(raw))
        if pixels in unique_frames:
            raise ValueError("Repeated pixels across source roles.")
        unique_frames.add(pixels)
        evidence[role] = (meta, raw)
    if len({m["source_url"] for m, _ in evidence.values()}) != len(rows):
        raise ValueError("Repeated source URL across source roles.")
    return evidence


def run_arm(study, catalog, game, arm, stage, evidence, conditions, *, preflight=None):
    slug = game["slug"]
    folder = study / "outputs" / slug / arm
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "result.json"
    prompt = game["prompt"]
    request_id = f"multigen-v1-{slug}-{arm}"
    case_id = "local-" + digest(request_id.encode())[:32]
    with _render_lock(folder / "run.lock", "This experimental arm is currently running."):
        result = json.loads(path.read_bytes()) if path.exists() else {
            "game": slug, "arm": arm, "case_id": case_id, "status": "pending",
            "models": conditions["models"], "requested_aspect_ratio": conditions["aspect_ratio"],
            "generation_reference_sha256": evidence["input"][0]["sha256"] if arm == "reference" else None,
            "audit_evidence_sha256": evidence["audit"][0]["sha256"],
            "holdout_sha256": evidence["holdout"][0]["sha256"],
        }
        if result.get("before_sha256") and digest((folder / "before.png").read_bytes()) != result["before_sha256"]:
            raise ValueError("Published experiment artifact digest mismatch: before")
        if result.get("status") == "audit_complete":
            for name in ["after"] + (["candidate"] if result.get("candidate_sha256") else []):
                if digest((folder / (name + ".png")).read_bytes()) != result[name + "_sha256"]:
                    raise ValueError("Published experiment artifact digest mismatch: " + name)
            return result
        if stage == "generate" and result.get("before_sha256"):
            return result
        if stage == "audit" and not result.get("before_sha256"):
            raise ValueError("Generate this arm before running the audit.")
        phase = "generation"
        try:
            immutable(folder / "prompt.txt", prompt.encode("utf-8"))
            if preflight:
                phase = "preflight"
                preflight()
                phase = "generation"
            if not result.get("before_sha256"):
                payload = {"request_id": request_id, "prompt": prompt, "aspect_ratio": conditions["aspect_ratio"],
                           "title": game["title"] + " · " + arm, "provider": "gemini"}
                if arm == "reference":
                    payload["reference"] = {"frame": "upload", "source_image": "data:image/png;base64," +
                                            base64.b64encode(evidence["input"][1]).decode("ascii")}
                case = scene_generation.generate(catalog, payload, case_id=case_id, verbatim_prompt=True)
                pair = catalog.get(case["id"])
                before = pair.asset("after").read_bytes()
                if case["id"] != case_id or case["after_sha256"] != digest(before):
                    raise ValueError("Generated frame differs from its case receipt.")
                generation = pair.data["generation"]
                if generation["model"] != conditions["models"]["generation"] or generation["model_prompt"] != prompt:
                    raise ValueError("The generator's model or exact prompt does not match the frozen conditions.")
                immutable(folder / "before.png", before)
                result.update(status="generated", generation=generation, before_sha256=digest(before),
                              before_size=[case["width"], case["height"]])
                result.pop("error", None)
                result.pop("error_stage", None)
                write_json(path, result)
            if stage == "generate":
                return result
            phase = "audit"
            reviewed = gameplay_fidelity.run(catalog, {"case_id": case_id, "after_sha256": result["before_sha256"],
                                             "game": slug, "repair": True}, frozen_evidence=[evidence["audit"]])
            report, selected = reviewed["report"], reviewed["case"]
            after = catalog.get(selected["id"]).asset("after").read_bytes()
            if selected["after_sha256"] != digest(after):
                raise ValueError("Selected frame differs from its catalog receipt.")
            immutable(folder / "after.png", after)
            if report.get("candidate_sha256"):
                candidate = gameplay_fidelity.artifact(catalog, report["id"], "candidate.png")
                immutable(folder / "candidate.png", candidate)
            write_json(folder / "report.json", report)
            result.update(status="error" if report["status"] == "error" else "audit_complete",
                          audit_status=report["status"], scope=(report.get("initial_review") or {}).get("scope"),
                          usage=report["usage"], report_id=report["id"], selected_case_id=selected["id"],
                          after_sha256=digest(after), after_size=[selected["width"], selected["height"]],
                          candidate_sha256=report.get("candidate_sha256"))
            if report.get("error"):
                result.update(error_stage=phase, error=report["error"])
            else:
                result.pop("error", None)
                result.pop("error_stage", None)
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            result.update(status="error", error_stage=phase, error=str(exc))
            write_json(path, result)
            raise
        write_json(path, result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game")
    parser.add_argument("--arm", choices=("no_reference", "reference"))
    parser.add_argument("--stage", choices=("generate", "audit", "all"), default="all")
    parser.add_argument("--study", type=Path, default=ROOT / "experiments/multigen-fidelity")
    parser.add_argument("--runs-dir", type=Path, default=ROOT / "runs")
    args = parser.parse_args()
    study = args.study.resolve()
    protocol = json.loads((study / "protocol.json").read_bytes())
    matched = [game for game in protocol["games"] if game["slug"] == args.game]
    if len(matched) != 1:
        parser.error("Choose a game from the study protocol.")
    game = matched[0]
    evidence = sources(study, game["slug"])
    os.environ.setdefault("GEMINI_MODEL_PROFILE", "quality")
    with agent_settings.runtime_snapshot():
        roles = agent_models()
        conditions = {"game": game["slug"], "prompt": game["prompt"], "version": protocol["version"],
                      "aspect_ratio": game.get("aspect_ratio", protocol["aspect_ratio"]),
                      "models": {role: roles[role] for role in ("generation", "edit", "review", "recheck")},
                      "audit_protocol": gameplay_fidelity.VERSION,
                      "sources": {role: {"sha256": m["sha256"], "source_url": m["source_url"]}
                                  for role, (m, _) in evidence.items()}}
        output = study / "outputs" / game["slug"]
        output.mkdir(parents=True, exist_ok=True)
        immutable(output / "conditions.json", (json.dumps(conditions, ensure_ascii=False, sort_keys=True, indent=2)
                                              + "\n").encode("utf-8"))
        catalog = Catalog(default_dataset(), args.runs_dir)
        checked = False
        def preflight():
            nonlocal checked
            if not checked:
                key = gemini_key()
                if not key:
                    raise ValueError("Configure the workbench Gemini credential before running the experiment.")
                # Check connectivity without consuming an inference. A completed arm can replay offline.
                agent_settings._request_page(key, None)
                checked = True
        failed = False
        for arm in ([args.arm] if args.arm else ["no_reference", "reference"]):
            try:
                row = run_arm(study, catalog, game, arm, args.stage, evidence, conditions, preflight=preflight)
                print(game["slug"], arm, row["status"], row.get("audit_status", ""), flush=True)
                failed |= row["status"] == "error"
            except (OSError, ValueError, KeyError, RuntimeError) as exc:
                print(game["slug"], arm, type(exc).__name__, str(exc), file=sys.stderr, flush=True)
                failed = True
        return int(failed)


if __name__ == "__main__":
    sys.exit(main())
