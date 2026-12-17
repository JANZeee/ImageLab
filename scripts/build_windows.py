"""Build the self-contained Windows x64 release with the project's locked runtime."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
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
FFMPEG_SOURCES = {
    "ffmpeg-9.0.2.tar.xz": "8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e",
    "x264-b35605ac.tar.bz2": "6eeb82934e69fd51e043bd8c5b0d152839638d1ce7aa4eea65a3fedcf83ff224",
}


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


def stage_ffmpeg(directory, app):
    """Bundle only our standalone helper, its matching sources and build instructions."""
    binary = directory / "ffmpeg.exe"
    if not binary.is_file():
        raise SystemExit(f"Missing {binary}. Run scripts/build_ffmpeg_windows.sh in Linux or WSL first.")
    checksum = hashlib.sha256(binary.read_bytes()).hexdigest()
    if (directory / "ffmpeg.sha256").read_text(encoding="ascii").split() != [checksum, "ffmpeg.exe"]:
        raise ValueError("FFmpeg changed after compilation.")
    store = app / "licenses/ffmpeg"
    (store / "source").mkdir(parents=True, exist_ok=True)
    for name in ("mingw-w64.txt", "gcc-runtime.txt"):
        shutil.copyfile(directory / name, store / name)
    for name, source_digest in FFMPEG_SOURCES.items():
        source = directory / "source" / name
        with source.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != source_digest:
                raise ValueError(f"Unexpected source archive: {name}")
        shutil.copyfile(source, store / "source" / name)
        license_file = "COPYING.GPLv2" if name.startswith("ffmpeg-") else "COPYING"
        with tarfile.open(source) as archive:
            member = next(m for m in archive if m.isfile() and m.name.split("/")[1:] == [license_file])
            (store / license_file).write_bytes(archive.extractfile(member).read())

    recipe = ROOT / "scripts/build_ffmpeg_windows.sh"
    (store / recipe.name).write_text(recipe.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    target = app / "_internal/ffmpeg/ffmpeg.exe"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(binary, target)
    version = subprocess.check_output([target, "-version"], timeout=10, text=True)
    required = ("--disable-network", "--enable-gpl", "--enable-libx264", "--disable-autodetect")
    protocols = subprocess.check_output([target, "-hide_banner", "-protocols"], timeout=10, text=True)
    if (not version.startswith("ffmpeg version 9.0.2 ") or not all(option in version for option in required)
            or {line.strip() for line in protocols.splitlines() if line.startswith("  ")} != {"file", "pipe", "fd"}):
        raise ValueError("Unexpected FFmpeg build. Use scripts/build_ffmpeg_windows.sh.")
    license_info = subprocess.check_output([target, "-hide_banner", "-L"], timeout=10, text=True)
    (store / "README.txt").write_text(
        "ImageLab uses a separate FFmpeg executable with the x264 encoder (GPL-2.0-or-later).\n"
        "FFmpeg license: COPYING.GPLv2. VideoLAN x264 license: COPYING.\n"
        "Complete sources are in source/. To rebuild offline with the tools listed in the script,\n"
        "copy this directory to Linux or WSL and run bash build_ffmpeg_windows.sh .\n"
        "Set IMAGEIO_FFMPEG_EXE to use your own executable.\n"
        f"SHA-256  {checksum}  _internal/ffmpeg/ffmpeg.exe\n\n{version}\n{license_info}", encoding="utf-8")


def build(ffmpeg_dir):
    if sys.platform != "win32" or sys.maxsize < 2**32:
        raise SystemExit("Build this release with 64-bit Python on Windows.")
    if DIRECTML:
        import onnxruntime
        if "DmlExecutionProvider" not in onnxruntime.get_available_providers():
            raise SystemExit("DirectML builds require onnxruntime-directml in a separate build environment.")
    BUILD.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(parents=True, exist_ok=True)
    if not (ffmpeg_dir / "ffmpeg.exe").is_file():
        raise SystemExit(f"Run scripts/build_ffmpeg_windows.sh in Linux or WSL first. Expected {ffmpeg_dir}/ffmpeg.exe")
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
    notices(app)
    stage_ffmpeg(ffmpeg_dir, app)
    if list(app.rglob("ffmpeg*.exe")) != [app / "_internal/ffmpeg/ffmpeg.exe"]:
        raise RuntimeError("The portable app must contain exactly one FFmpeg executable.")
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg-dir", type=Path, default=OUTPUT_ROOT / "ffmpeg",
                        help="Directory prepared by scripts/build_ffmpeg_windows.sh")
    build(parser.parse_args().ffmpeg_dir.resolve())
