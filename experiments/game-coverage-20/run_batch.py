"""Generate and run paired screenshot prompts through the local workbench."""
import argparse
import json
import re
import sys
import threading
from tempfile import NamedTemporaryFile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from game_edit import agent_settings, frame_annotations, perception
from game_edit.catalog import Catalog, default_dataset, digest
from game_edit.lab import LabServer
from game_edit.layout import _render_lock
from game_edit.model_policy import agent_models, gemini_key
from game_edit.workflow import publish_path, write_json

GAMES = Path(__file__).with_name("fictional-games.json")


def prompts(source=GAMES):
    entries = json.loads(source.read_bytes())
    if len({row["id"] for row in entries}) != len(entries):
        raise ValueError("Game IDs must be unique.")
    result = []
    for row in entries:
        if not re.fullmatch(r"[a-z0-9-]+", row["id"]):
            raise ValueError("Game IDs must be safe path names.")
        page = row.get("page_type", "gameplay")
        page_hint = "active gameplay" if page == "gameplay" else "a live game interface"
        identity = (f"Generate one 16:9 PC screenshot from the fictional game {row['game']}, an entirely original "
                    f"{row['style']} game. Invent its visual identity. Use no imagery or interface from existing titles. "
                    if row.get("fictional") else
                    f"Generate one 16:9 PC screenshot of an original {row['style']} game inspired by "
                    f"the {page_hint} conventions of {row['game']}. ")
        generation = (
            f"{identity}Show {row['scene']}. "
            f"Include {row['hud']}. Render the indicated values only once per widget, legible at "
            "screenshot scale. Use normal gameplay framing with native-looking interface proportions. "
            "Use original assets, locations, typography and player names. No watermarks or surrounding desktop."
        )
        edit = (
            f"{row['edit']} Use the attached source screenshot as the master. Match the existing "
            "glyph height, weight, color, spacing and alignment. Preserve all other visible content "
            "including scene geometry, framing, layout, and unrelated HUD values."
        )
        # Preserve a typed page (including settings or shop). A generic UI tag
        # must not turn an active game into a results page.
        page_override = page if page != "other_ui" else None
        result.append({**row, "page_type": page, "generation_prompt": generation, "edit_prompt": edit,
                       "generation_parameters": {
                           "aspect_ratio": "16:9", "reference_policy": "none", "use_game_memory": False,
                           "plan_hud": False,
                           "page_plan_override": {"game": row["game"], **({"page_type": page_override} if page_override else {})},
                       }})
    return result


def write_bytes(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_bytes(data)
        publish_path(temporary, path, replace=True)
    finally:
        temporary.unlink(missing_ok=True)


class Batch:
    def __init__(self, folder, url, catalog, *, retry_missing=False):
        self.folder = folder
        self.url = url
        self.catalog = catalog
        self.retry_missing = retry_missing

    def request(self, path, body=None, *, binary=False):
        request = Request(self.url + path, data=None if body is None else json.dumps(body).encode(),
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=1200) as response:
            raw = response.read()
        return raw if binary else json.loads(raw)

    def draw(self, row):
        folder = self.folder / "games" / row["id"]
        folder.mkdir(parents=True, exist_ok=True)
        results = {}
        for stage, route in (("generated", "/api/generations"), ("edited", "/api/edits/gemini")):
            try:
                if stage == "generated":
                    payload = {**row["generation_parameters"], "prompt": row["generation_prompt"],
                               "title": row["game"]}
                else:
                    parent = results["generated"]
                    payload = {"case_id": parent["id"], "frame": "after", "instruction": row["edit_prompt"]}
                fingerprint = digest(json.dumps(payload, sort_keys=True).encode())[:18]
                request_id = f"coverage-{row['id']}-{stage}-{fingerprint}"
                retry_marker = folder / f"{stage}-retry.json"
                error_path = folder / f"{stage}-error.json"
                if retry_marker.is_file():
                    request_id = json.loads(retry_marker.read_bytes())["request_id"]
                elif self.retry_missing and error_path.is_file() and not (folder / f"{stage}-case.json").is_file() and (
                        json.loads(error_path.read_bytes()).get("draw_closed") is True):
                    request_id += "-r1"
                    write_json(retry_marker,{"request_id":request_id})
                case = self.request(route, {**payload, "request_id": request_id})["case"]
                if stage == "edited" and (case.get("parent_case_id") != parent["id"]
                                          or case.get("before_sha256") != parent["after_sha256"]):
                    raise ValueError("Edited frame does not match its registered source.")
                write_json(folder / f"{stage}-case.json", case)
                image = self.request(case["after_url"], binary=True)
                if digest(image) != case["after_sha256"]:
                    raise ValueError("Downloaded frame differs from its receipt.")
                write_bytes(folder / f"{stage}.png", image)
                results[stage] = case
                (folder / f"{stage}-error.json").unlink(missing_ok=True)
                print(row["id"], stage, case["id"], flush=True)
                yield stage, case
            except HTTPError as error:
                with error:
                    try:
                        response = json.load(error)
                    except ValueError:
                        response = {}
                write_json(folder / f"{stage}-error.json", {"http": error.code, "error": response.get("error", "Workbench request failed."),
                    "draw_closed": (stage == "generated" and error.code == 502) or response.get("code") == "edit_attempt_closed"})
                print(row["id"], stage, "HTTP", error.code, flush=True)
                return
            except (OSError, ValueError, KeyError, RuntimeError) as error:
                write_json(folder / f"{stage}-error.json", {"type": type(error).__name__, "error": str(error)})
                print(row["id"], stage, type(error).__name__, flush=True)
                return

    def annotate(self, row, stage, case):
        folder = self.folder / "games" / row["id"]
        cid, sha = case["id"], case["after_sha256"]
        try:
            with agent_settings.runtime_snapshot():
                if self.retry_missing:
                    before=frame_annotations.status(self.catalog,cid,sha)
                    if before["status"] in {"partial","failed","not_started"}:
                        frame_annotations.enqueue(self.catalog,cid,sha,retry=True)
                    perception.enqueue(self.catalog,cid,sha,retry=True)
                frame_annotations.process(self.catalog, cid, sha)
                perception.process(self.catalog, cid, sha)
            frame = frame_annotations.status(self.catalog, cid, sha)
            dense = perception.status(self.catalog, cid, sha)
            write_json(folder / f"{stage}-status.json", {"frame":frame["status"], "dense":dense})
            params = f"?case_id={cid}&after_sha256={sha}"
            blob = self.request("/api/frame-annotations/export.zip" + params, binary=True)
            write_bytes(folder / f"{stage}.zip", blob)
            (folder / f"{stage}-annotation-error.json").unlink(missing_ok=True)
            print(row["id"], stage, "exported", frame["status"], dense["status"], flush=True)
        except (OSError, ValueError, KeyError, RuntimeError) as error:
            if isinstance(error, HTTPError):
                error.close()
            write_json(folder / f"{stage}-annotation-error.json", {"type":type(error).__name__, "error":str(error)})
            print(row["id"], stage, "annotation", type(error).__name__, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "runs/game-coverage-20")
    parser.add_argument("--catalog", type=Path, default=GAMES)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--labels-workers", type=int, default=4)
    parser.add_argument("--prompts-only", action="store_true")
    parser.add_argument("--retry-missing", action="store_true",
                        help="Retry incomplete annotation and allow one extra draw for a failed frame.")
    parser.add_argument("--only", action="append", default=[], metavar="GAME_ID",
                        help="Run or resume selected games within the frozen catalog.")
    args = parser.parse_args()
    if min(args.workers, args.labels_workers) < 1:
        parser.error("Worker counts must be positive.")
    rows = prompts(args.catalog)
    if set(args.only) - {row["id"] for row in rows}:
        parser.error("Unknown game ID in --only.")
    selected = [row for row in rows if not args.only or row["id"] in args.only]
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with _render_lock(folder / "batch.lock"):
        prompt_path = folder / "prompts.json"
        if prompt_path.exists() and json.loads(prompt_path.read_bytes()) != rows:
            parser.error("Use a new output folder for a different prompt plan.")
        write_json(prompt_path, rows)
        if args.prompts_only:
            return
        with agent_settings.runtime_snapshot():
            if not gemini_key():
                parser.error("Gemini is not configured.")
            write_json(folder / "models.json", agent_models())
        catalog = Catalog(default_dataset(), folder / "w")
        with LabServer(0, catalog) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            batch = Batch(folder, f"http://127.0.0.1:{server.server_port}", catalog,
                          retry_missing=args.retry_missing)
            annotations = []
            with ThreadPoolExecutor(max_workers=args.labels_workers) as label_pool:
                def execute(row):
                    for stage, case in batch.draw(row):
                        annotations.append(label_pool.submit(batch.annotate, row, stage, case))

                try:
                    with ThreadPoolExecutor(max_workers=args.workers) as pool:
                        for future in as_completed([pool.submit(execute, row) for row in selected]):
                            future.result()
                    for future in as_completed(annotations):
                        future.result()
                finally:
                    server.shutdown()
                    thread.join()
        from audit_batch import audit_batch
        from check_content import run as check_content

        check_content(folder, timeout=0, workers=2)
        audit_batch(folder)


if __name__ == "__main__":
    main()
