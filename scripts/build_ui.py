"""Bundle the offline browser entry points. Use --check to verify the shipped assets."""

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "frontend"
STATIC = ROOT / "game_edit/static"
BUNDLES = {
    "app.js": ("i18n.js", "i18n-main.js", "i18n-edit.js", "annotation-export.js", "training-export.js", "hud-readings.js", "hud-glyphs.js", "human-review.js", "point-removal.js", "removal.js", "gameplay-fidelity.js", "game-memory.js", "pubg-validation.js", "person-plan.js", "scene-generation.js", "perception.js", "annotation-options.js", "frame-annotations.js", "object-diagnostics.js", "task-views.js", "video-generation.js", "video-analysis.js", "tasks.js", "batches.js", "job-center.js", "workbench-host.js", "model-manager.js", "windows-setup.js", "api-settings.js", "api-usage.js", "edit-requests.js", "workspace.js"),
    "blind.js": ("i18n.js", "i18n-main.js", "blind.js"),
}


def build(check=False):
    valid = True
    for entry, parts in BUNDLES.items():
        banner = "// Generated with scripts/build_ui.py from frontend/.\n"
        content = banner + "\n;\n".join((SOURCE / part).read_text(encoding="utf-8").rstrip() for part in parts) + "\n"
        target = STATIC / entry
        if check:
            if not target.is_file() or target.read_text(encoding="utf-8") != content:
                print(f"Outdated bundle: {entry}")
                valid = False
        else:
            target.write_bytes(content.encode("utf-8"))
    return valid


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    raise SystemExit(0 if build(parser.parse_args().check) else 1)
