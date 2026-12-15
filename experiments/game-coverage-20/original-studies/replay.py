"""List the original prompts offline or replay generation and annotation in order.

The recorded runs used background workers. This replay processes one scene at a
time and excludes separate digit audits, diagnostic retries and paired edits.
"""
import argparse
import json
import re
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
OPTIONS = {"aspect_ratio": "16:9", "reference_policy": "none",
           "use_game_memory": False, "plan_hud": False}


def select(suite, only):
    rows = json.loads((HERE / "prompts.json").read_bytes())
    if not isinstance(rows, list):
        raise ValueError("Expected a JSON array of prompts.")
    seen = set()
    selected = []
    for row in rows:
        if not isinstance(row, dict) or any(
            not isinstance(row.get(k), str) or not row[k].strip()
            for k in ("id", "game", "suite", "prompt")
        ):
            raise ValueError("Each prompt needs an id, game, suite and prompt.")
        key = row["id"]
        if (not re.fullmatch(r"[0-9]{2}-[a-z0-9-]+", key) or key in seen
                or row["suite"] not in ("six", "eight") or len(row["prompt"]) > 8000):
            raise ValueError(f"Invalid or duplicate prompt entry: {key}")
        seen.add(key)
        if (suite is None or row["suite"] == suite) and (only is None or key == only):
            selected.append(row)
    if not selected:
        raise ValueError("No entry matches the selected suite and ID.")
    return selected


def replay(rows, output):
    sys.path.insert(0, str(HERE.parent))
    from run_batch import Batch, Catalog, LabServer, default_dataset, write_json
    from game_edit import agent_settings, dataset_integrity
    from game_edit.model_policy import agent_models, gemini_key, image_key

    with agent_settings.runtime_snapshot():
        if not image_key("generation", gemini_key) or not gemini_key():
            raise ValueError("Configure generation and review credentials in the workbench first.")
        models = agent_models()
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "models.json", models)
    write_json(output / "prompts.json", rows)
    catalog = Catalog(default_dataset(), output / "w")
    failed = []
    with LabServer(0, catalog) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            batch = Batch(output, f"http://127.0.0.1:{server.server_port}", catalog)
            for item in rows:
                row = {**item, "generation_prompt": item["prompt"], "generation_parameters": OPTIONS}
                # Resuming this generator a second time would request a paid edit.
                result = next(batch.draw(row), None)
                if result is None:
                    failed.append(item["id"])
                    continue
                stage, case = result
                batch.annotate(row, stage, case)
                folder = output / "games" / item["id"]
                check = dataset_integrity.inspect_case(catalog, case["id"])
                write_json(folder / "integrity.json", check)
                archive = folder / "generated.zip"
                if not archive.exists():
                    failed.append(item["id"])
                    continue
                readback = dataset_integrity.verify_frame_archive(archive.read_bytes())
                if readback["image_sha256"] != case["after_sha256"] or readback["case_id"] != case["id"]:
                    raise ValueError(f"Archive does not match {item['id']}.")
                write_json(folder / "readback.json", readback)
                print(item["id"], "integrity", check["status"])
                if check["status"] == "failed":
                    failed.append(item["id"])
        finally:
            server.shutdown()
            thread.join()
    if failed:
        print("Generation, annotation or export failed for", ", ".join(failed), file=sys.stderr)
    return int(bool(failed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("six", "eight"), help="Default: both prompt sets.")
    parser.add_argument("--only", metavar="ID", help="Run one entry, e.g. 01-sunfold.")
    parser.add_argument("--live", action="store_true", help="Call configured models. Charges may apply.")
    parser.add_argument("--output", type=Path, help="New directory for a live run, e.g. runs/sunfold.")
    args = parser.parse_args()
    if args.live != (args.output is not None):
        parser.error("Use --live and --output together.")
    if args.live and args.output.exists():
        parser.error("Choose a new output directory to preserve existing runs.")
    try:
        rows = select(args.suite, args.only)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    for row in rows:
        print(row["suite"], row["id"], row["game"])
    if not args.live:
        print(f"Validated {len(rows)} prompts offline.")
        return 0
    try:
        return replay(rows, args.output.resolve())
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"Replay failed: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
