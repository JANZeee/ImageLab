"""Build a portable, architecture-specific Mac ZIP from a committed checkout.

Use an extracted python-build-standalone runtime, exact locked wheel hashes
and the project's sources. No local virtualenv, app settings or model cache.
"""
import argparse
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_edit import PRODUCT_NAME, __version__

RELEASE = "20261215"
PYTHON = "3.12.16"
TARGETS = {
    "arm64": ("aarch64", 0x100000C, "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255"),
    "x86_64": ("x86_64", 0x1000007, "c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995"),
}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def python_tar(cache, arch, digest):
    name = f"cpython-{PYTHON}+{RELEASE}-{arch}-apple-darwin-install_only_stripped.tar.gz"
    path = cache / name
    if not path.is_file() or sha(path) != digest:
        url = ("https://github.com/astral-sh/python-build-standalone/releases/download/"
               + RELEASE + "/" + name.replace("+", "%2B"))
        with urllib.request.urlopen(url, timeout=180) as response, path.open("wb") as target:
            shutil.copyfileobj(response, target)
    if sha(path) != digest:
        raise ValueError(f"Incorrect CPython digest for {arch}")
    return path


def check_arch(data, cpu, name):
    magic = data[:4]
    if magic == b"\xcf\xfa\xed\xfe":
        cpus = {struct.unpack_from("<I", data, 4)[0]}
    elif magic in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        stride = 20 if magic[-1] == 190 else 32
        cpus = {struct.unpack_from(">I", data, 8 + i * stride)[0]
                for i in range(struct.unpack_from(">I", data, 4)[0])}
    else:
        raise ValueError(f"Not a Mach-O executable: {name}")
    if cpu not in cpus:
        raise ValueError(f"Wrong architecture: {name}")


def build(target, out, cache):
    arch, cpu, digest = TARGETS[target]
    cache.mkdir(exist_ok=True, parents=True)
    out.mkdir(exist_ok=True, parents=True)
    runtime = python_tar(cache, arch, digest)
    path = out / f"{PRODUCT_NAME}-{__version__}-macos-{target}.zip"
    prefix = path.stem + "/"
    seen = set()
    binaries = 0
    # Archive only committed files and refuse to mix the lock with a dirty tree.
    for diff in (["diff", "--quiet"], ["diff", "--cached", "--quiet"]):
        subprocess.run(["git", *diff], check=True, cwd=ROOT)
    snapshot = subprocess.check_output(["git", "archive", "--format=zip", "HEAD"], cwd=ROOT)
    with tempfile.TemporaryDirectory(dir=cache) as stage:
        temp = Path(stage)
        requirements = temp / "requirements.txt"
        subprocess.run(["uv", "export", "--locked", "--no-dev", "--no-emit-project", "--extra", "ocr",
                        "--no-header", "--output-file", requirements], cwd=ROOT, stdout=subprocess.DEVNULL, check=True)
        libs = temp / "lib"
        subprocess.run(["uv", "pip", "install", "--python", sys.executable, "--target", libs,
                        "--python-version", "3.12", "--python-platform", arch + "-apple-darwin",
                        "--no-build", "--no-deps", "--link-mode", "copy", "--require-hashes", "-r", requirements],
                       cwd=ROOT, env={**os.environ, "MACOSX_DEPLOYMENT_TARGET": "14.0"}, check=True)
        with zipfile.ZipFile(temp / path.name, "w") as archive:
            def add(name, data, executable=False):
                nonlocal binaries
                rel = PurePosixPath(name)
                if (not name or rel.is_absolute() or ".." in rel.parts or "\\" in name
                        or ":" in name or name.casefold() in seen or rel.name in (".env", "agents.json")
                        or name.startswith(("runs/", "build/", ".venv/", "dist/", ".git/"))):
                    raise ValueError(f"Unsafe or duplicate path: {name}")
                seen.add(name.casefold())
                if name.endswith((".so", ".dylib", "/bin/python3.12")) or rel.name.startswith("ffmpeg-macos-"):
                    check_arch(data, cpu, name)
                    binaries += 1
                    executable = True
                info = zipfile.ZipInfo(prefix + name)
                info.create_system = 3
                info.external_attr = (0o100755 if executable else 0o100644) << 16
                archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=4)

            with zipfile.ZipFile(io.BytesIO(snapshot)) as project:
                for item in project.infolist():
                    if item.is_dir() or item.filename.startswith(".github/"):
                        continue
                    add(item.filename, project.read(item), item.filename.endswith(".command"))
            add("runtime/architecture", (target + "\n").encode())
            with tarfile.open(runtime) as tar:
                for entry in tar:
                    if entry.isfile():
                        add("runtime/" + entry.name, tar.extractfile(entry).read(), bool(entry.mode & 0o111))
            for file in sorted(libs.rglob("*")):
                rel = file.relative_to(libs)
                if file.is_file() and rel.parts[0] not in (".lock", "bin", "Scripts") and "__pycache__" not in rel.parts:
                    add("runtime/python/lib/python3.12/site-packages/" + rel.as_posix(), file.read_bytes())
        with zipfile.ZipFile(temp / path.name) as archive:
            if archive.testzip() or binaries < 10:
                raise ValueError("Runtime or ZIP integrity check failed")
            for entry in ("Start ImageLab.command", "runtime/python/bin/python3.12"):
                if not archive.getinfo(prefix + entry).external_attr >> 16 & 0o111:
                    raise ValueError(f"Executable bit missing: {entry}")
        shutil.copyfile(temp / path.name, path)
    path.with_suffix(".zip.sha256").write_text(sha(path) + "  " + path.name + "\n", encoding="ascii")
    print(f"Verified {path.name}: {len(seen)} files, {binaries} Mach-O binaries, {path.stat().st_size} bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", choices=list(TARGETS), default=platform.machine())
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--cache", type=Path, default=ROOT / "build/mac")
    args = parser.parse_args()
    if args.arch not in TARGETS:
        parser.error("Select --arch arm64 or --arch x86_64")
    build(args.arch, args.out.resolve(), args.cache.resolve())
