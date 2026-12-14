"""Exercise the running workbench and read back the two README demo frames."""
import argparse
import json
import time
from pathlib import Path
from tempfile import mkdtemp
from zipfile import ZipFile

from audit_annotations import audit_archive
from audit_batch import STAGES
from run_batch import Batch, write_bytes

from game_edit import PRODUCT_NAME, workspace_id
from game_edit.workflow import write_json


SCENE = {
    "id": "vesper-ash",
    "game": "Vesper Ash Relay",
    "generation_prompt": (
        "Generate one realistic 16:9 gameplay screenshot from the original storm survival game Vesper Ash Relay. "
        "Third-person view of a courier in a saffron orange rain shell and loaded backpack in the near left "
        "foreground on a broken salt-flat causeway. A second courier wearing graphite is clearly visible across "
        "the gap on the right. Violet dust wall in the distance. At lower left show two separate, legible white "
        "HUD readouts FILTER 64% and WATER 82%. Original characters, environment and interface. No external logos."
    ),
    "edit_prompt": (
        "Set the lower-left FILTER readout to 48%. Keep WATER at 82%. Preserve both characters, the framing, "
        "lighting and the rest of the scene."
    ),
}


def export_frame(batch, folder, stage, case):
    cid, sha = case["id"], case["after_sha256"]
    query = f"?case_id={cid}&after_sha256={sha}"
    deadline = time.monotonic() + 900
    while True:
        frame = batch.request("/api/frame-annotations" + query)["report"]
        dense = batch.request(f"/api/perception/{cid}/{sha}")
        states = {frame["status"], dense["status"]}
        if "failed" in states or time.monotonic() >= deadline:
            raise RuntimeError(f"{stage}: annotations={frame['status']}, perception={dense['status']}. "
                               "Check the workbench for errors.")
        if states <= {"ready", "partial"}:
            break
        time.sleep(3)

    blob = batch.request("/api/frame-annotations/export.zip" + query, binary=True)
    target = folder / f"{stage}.zip"
    write_bytes(target, blob)
    with ZipFile(target) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        ocr = json.loads(archive.read("ocr.json"))
    print(stage, "OCR:", [word["text"] for word in ocr["words"]], flush=True)
    return manifest["status"] == manifest["perception_status"] == "ready"


def run(runs):
    port = int((runs / ".workbench-port").read_text(encoding="ascii"))
    if not 1 <= port <= 65535:
        raise ValueError("Invalid workbench port.")
    output = Path(mkdtemp(prefix="vesper-", dir=runs))
    print("Demo output:", output.resolve(), flush=True)
    batch = Batch(output, f"http://127.0.0.1:{port}", catalog=None)
    health = batch.request("/api/health")
    if health["app"] != PRODUCT_NAME or health["workspace_id"] != workspace_id(runs):
        raise ValueError("The running workbench belongs to a different workspace.")
    config = batch.request("/api/config")
    if not config["gemini_available"]:
        raise ValueError("Configure Gemini in API & model settings first.")
    write_json(output / "models.json", config["agents"])
    print("Models:", config["agents"], flush=True)
    task = batch.request("/api/tasks", {"request_id": output.name, "title": SCENE["game"]})["task"]
    row = {**SCENE, "generation_parameters": {
        "task_id": task["id"], "aspect_ratio": "16:9", "reference_policy": "none",
        "use_game_memory": False, "plan_hud": False,
        "page_plan_override": {"game": SCENE["game"], "page_type": "gameplay"},
    }}
    write_json(output / "prompts.json", [row])
    folder = output / "games" / row["id"]
    cases = dict(batch.draw(row))
    if set(cases) != set(STAGES):
        raise RuntimeError(f"Drawing failed. Inspect the error report in {folder}.")

    # Observe the normal background workers without starting annotation jobs here.
    ready = [export_frame(batch, folder, stage, cases[stage]) for stage in STAGES]
    package = output / "dataset.zip"
    with ZipFile(package, "x") as archive:
        for filename in ("prompts.json", "models.json"):
            archive.write(output / filename, filename)
        for stage in STAGES:
            for suffix in ("-case.json", ".png", ".zip"):
                path = folder / (stage + suffix)
                archive.write(path, path.relative_to(output))

    report = output / "readback.json"
    if not audit_archive(package, report):
        raise RuntimeError(f"Archive validation failed. See {report}.")
    frames = json.loads(report.read_bytes())["frames"]
    if not all(ready) or any(
        not frame["ocr_words"] or not frame["verified_hud"] or not frame["player_candidates"]
        or not all(layer["file"] for layer in frame["maps"].values()) for frame in frames
    ):
        raise RuntimeError(f"Archive readable, but demo annotations are incomplete. See {report}.")
    print("Readback passed. Inspect FILTER, WATER and player coverage in the workbench.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs-dir", type=Path, default=Path("runs"))
    args = parser.parse_args()
    try:
        run(args.runs_dir)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"Demo failed: {error}\n")
