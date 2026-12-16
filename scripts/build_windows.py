"""Build the self-contained Windows x64 release with the project's locked runtime."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_edit import PRODUCT_NAME, __version__
from scripts.render_quickstart import render

OUTPUT_ROOT = Path(os.environ.get("IMAGELAB_BUILD_ROOT", ROOT)).resolve()
DIRECTML = os.environ.get("IMAGELAB_BUILD_DIRECTML") == "1"
VARIANT = "-directml" if DIRECTML else ""
BUILD = OUTPUT_ROOT / "build/windows" / (__version__ + VARIANT)
DIST = OUTPUT_ROOT / "dist" / ("directml" if DIRECTML else "")


def demo_dataset(store):
    """Stage procedural fixtures and any example packs present in the checkout."""
    source = ROOT / "datasets"
    store.mkdir(parents=True, exist_ok=True)
    table = json.loads((source / "pairs.json").read_bytes())
    table["cases"] = [r for r in table["cases"] if r["source_kind"] == "procedural_game"]
    (store / "pairs.json").write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    for row in table["cases"]:
        for role in ("before", "after", "mask"):
            target = store / row[role]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / row[role], target)
    for pack in ("public-scenes-01", "generated-scenes-01"):
        pack_dir = source / "packs" / pack
        if pack_dir.is_dir():
            shutil.copytree(pack_dir, store / "packs" / pack)


def notices(app):
    store = app / "licenses"
    store.mkdir(exist_ok=True)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", store / "Python.txt")
    runtime = "onnxruntime-directml" if DIRECTML else "onnxruntime"
    names = ["pillow", "imageio-ffmpeg", "numpy", runtime, "protobuf", "packaging", "flatbuffers", "pyinstaller"]
    if (app / "_internal/cv2").is_dir():
        names.append("opencv-python-headless")
    for name in names:
        dist = metadata.distribution(name)
        for item in dist.files or []:
            if item.name.lower().startswith(("license", "copying", "thirdpartynotice", "notice")):
                dest = store / name / Path(item)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dist.locate_file(item), dest)
    # The flatbuffers wheel declares Apache-2.0 but omits a copy of the license.
    path = store / "flatbuffers" / "LICENSE.txt"
    path.parent.mkdir(exist_ok=True)
    apache = next((store / "packaging").rglob("LICENSE.APACHE"))
    shutil.copyfile(apache, path)


def build():
    if sys.platform != "win32" or sys.maxsize < 2**32:
        raise SystemExit("Build this release with 64-bit Python on Windows.")
    if DIRECTML:
        import onnxruntime
        if "DmlExecutionProvider" not in onnxruntime.get_available_providers():
            raise SystemExit("DirectML builds require onnxruntime-directml in a separate build environment.")
    BUILD.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, ROOT / "scripts/build_ui.py", "--check"], check=True)
    version = tuple(map(int, __version__.split("."))) + (0,)
    fields = {"FileDescription": "Local game image editing and annotation workbench",
              "ProductName": PRODUCT_NAME, "FileVersion": __version__, "ProductVersion": __version__,
              "InternalName": PRODUCT_NAME, "OriginalFilename": PRODUCT_NAME + ".exe"}
    strings = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in fields.items())
    version_file = BUILD / "version.txt"
    version_file.write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers={version}, prodvers={version}, fileType=1), "
        f"kids=[StringFileInfo([StringTable('040904B0', [{strings}])]), "
        "VarFileInfo([VarStruct('Translation', [1033, 1200])])])", encoding="utf-8",
    )
    with tempfile.TemporaryDirectory(dir=BUILD, prefix="dataset-") as data:
        demo_dataset(Path(data))
        subprocess.run([
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--console",
            "--name", PRODUCT_NAME, "--paths", str(ROOT), "--icon", str(ROOT / "game_edit/static/brand.ico"),
            "--version-file", str(version_file),
            "--specpath", str(BUILD), "--workpath", str(BUILD / "analysis"), "--distpath", str(BUILD / "release"),
            "--additional-hooks-dir", str(ROOT / "scripts/packaging-hooks"),
            "--collect-binaries", "onnxruntime", "--add-data", f"{ROOT / 'game_edit/static'}:game_edit/static",
            "--add-data", f"{ROOT / 'game_edit/gameplay_references.json'}:game_edit",
            "--add-data", f"{ROOT / 'game_edit/hud_ocr_words.ps1'}:game_edit",
            "--add-data", f"{data}:datasets", str(ROOT / "scripts/desktop_entry.py"),
        ], check=True, cwd=ROOT)
    app = BUILD / "release" / PRODUCT_NAME
    if DIRECTML and not (app / "_internal/onnxruntime/capi/DirectML.dll").is_file():
        raise SystemExit("DirectML runtime missing from the packaged application.")
    shutil.copyfile(ROOT / "docs/windows-workbench.md", app / "README.md")
    for name in ("batch-production.zh-CN.md", "batch-budget.zh-CN.md", "batch-inputs.zh-CN.md",
                 "workspace-backup.zh-CN.md", "worker-health.zh-CN.md", "split-registry.zh-CN.md"):
        shutil.copyfile(ROOT / "docs" / name, app / name)
    (app / "examples").mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "docs/examples/image-batch.csv", app / "examples/image-batch.csv")
    shutil.copyfile(ROOT / "scripts/try_imagelab.cmd", app / "Try-ImageLab.cmd")
    render(ROOT / "docs", app)
    if any(app.rglob("ffmpeg*.exe")):
        raise RuntimeError("Portable builds use external FFmpeg.")
    notices(app)
    output = DIST / f"{PRODUCT_NAME}-{__version__}-windows-x64.zip"
    temporary = output.with_suffix(".zip.tmp")
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as bundle:
            for path in sorted(app.rglob("*")):
                if path.is_file():
                    bundle.write(path, path.relative_to(app.parent))
        with zipfile.ZipFile(temporary) as bundle:
            if bundle.testzip() is not None:
                raise ValueError("Release archive failed its integrity check.")
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    with output.open("rb") as handle:
        checksum = hashlib.file_digest(handle, "sha256").hexdigest()
    output.with_suffix(".sha256").write_text(f"{checksum}  {output.name}\n", encoding="ascii")
    print(output, flush=True)


if __name__ == "__main__":
    build()
