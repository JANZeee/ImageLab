"""Offline, checksummed snapshots of the local runs and datasets directories."""

import argparse
import hashlib
import http.client
import json
import os
import shutil
import sqlite3
import stat
import sys
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from . import PRODUCT_NAME, __version__, storage_path, workspace_id
from .jobs import _inspect
from .split_registry import DATABASE as REGISTRY
from .workspace_lock import workspace_lock

SCHEMA = "imagelab.workspace.v1"
ROOTS = ("runs", "datasets")
LOCK = ".workspace.lock"
MANIFEST = "manifest.json"
CHECKSUM = "manifest.sha256"


def _stat(path):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
        raise ValueError(f"Unexpected link, junction or special file: {path}")
    return info


def _directory(value):
    # Extend only the drive root. Resolving the full name would hide a user-supplied link.
    path = Path(os.path.abspath(value))
    if os.name == "nt":
        path = storage_path(Path(path.anchor)).joinpath(*path.parts[1:])
    for part in (*reversed(path.parents), path):
        if not stat.S_ISDIR(_stat(part).st_mode):
            raise NotADirectoryError(part)
    return path


def _destination(value, sources):
    path = Path(value)
    if not path.name or path.name in (".", "..") or ":" in path.name:
        raise ValueError("Provide a new folder name")
    target = _directory(path.parent) / path.name
    if os.path.lexists(target):
        raise FileExistsError(f"Destination must not exist: {target}")
    if any(target.resolve().is_relative_to(src.resolve()) for src in sources):
        raise ValueError("Destination is inside a source directory")
    # A restored version must not be interpreted as new input inside another live
    # workspace. Also protect a pre-existing backup from being used as staging space.
    for parent in target.parents:
        if (any((parent / name).is_file() for name in
                (LOCK, ".workbench-port", "work-queue.sqlite3", "task-index.sqlite3", "pairs.json"))
                or ((parent / MANIFEST).is_file() and (parent / CHECKSUM).is_file())):
            raise ValueError("Choose a directory outside existing workspaces and snapshots")
    return target


def _check_legacy_server(runs):
    """Older desktop versions have no workspace lock. Check their local identity."""
    marker = runs / ".workbench-port"
    if not os.path.lexists(marker):
        return
    _stat(marker)
    port = int(marker.read_text(encoding="ascii").strip())
    if not 1 <= port <= 65535:
        raise ValueError("Invalid workbench port marker")
    # On Windows the loopback TCP stack may take just over 2 s to report
    # connection refused after a clean exit. A real timeout still blocks backup.
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=6)) as conn:
        try:
            conn.request("GET", "/api/health")
        except ConnectionRefusedError:
            return
        response = conn.getresponse()
        if response.status == 200:
            body = json.loads(response.read(65536))
            if not isinstance(body, dict):
                raise ValueError("Unrecognized service on the workbench port")
            if body.get("app") == PRODUCT_NAME and body.get("workspace_id") == workspace_id(runs):
                raise OSError("Stop the running workbench before taking a snapshot")


def _raise(error):
    raise error


def _scan(roots, *, live=False):
    """Names always come from a physical directory walk, never from manifest paths."""
    folders, files = [], {}
    for key, root in roots.items():
        _stat(root)
        for folder, dirs, names in os.walk(root, onerror=_raise):
            base = Path(folder)
            rel = Path(key) / base.relative_to(root)
            folders.append(rel.as_posix())
            for name in dirs:
                _stat(base / name)
            for name in names:
                path = base / name
                info = _stat(path)
                relative = (rel / name).as_posix()
                if relative == f"runs/{LOCK}":
                    if live:
                        continue
                    raise ValueError("Snapshot must not contain the workspace lock")
                files[relative] = (path, info.st_size, info.st_mtime_ns, info.st_ino, info.st_ctime_ns)
    if "datasets/pairs.json" not in files:
        raise ValueError("Missing dataset pairs.json")
    data = json.loads(files["datasets/pairs.json"][0].read_bytes())
    if not isinstance(data, dict) or not isinstance(data.get("cases"), list):
        raise ValueError("Invalid dataset pairs.json")
    return sorted(folders), files


def _capacity(tree, target):
    dirs, files = tree
    total = sum(row[1] for row in files.values())
    # Allow for allocation units, directory entries, the manifest and SQLite scratch copies.
    scratch = max((row[1] for name, row in files.items()
                   if name.endswith((".sqlite3", ".sqlite3-wal", ".sqlite3-journal"))), default=0)
    needed = total + (len(dirs) + len(files)) * 8192 + 3 * scratch + 16 * 1024**2
    free = shutil.disk_usage(target.parent).free
    return {"files": len(files), "bytes": total, "required_bytes": needed,
            "free_bytes": free, "fits": free >= needed}


def _check_sqlite(files, scratch=None):
    # Opening a WAL database may create -shm or checkpoint it. Inspect only a scratch
    # copy, including committed pages in a left-over WAL. Never write to the backup.
    results = {}
    for name, (path, size, *_) in files.items():
        if not name.endswith(".sqlite3"):
            continue
        if size < 100:
            raise ValueError(f"Truncated SQLite database: {name}")
        with tempfile.TemporaryDirectory(dir=scratch, prefix="imagelab-db-") as temp:
            copy = Path(temp) / "data.sqlite3"
            for suffix in ("", "-wal", "-journal"):
                if name + suffix in files:
                    shutil.copyfile(files[name + suffix][0], copy.with_name(copy.name + suffix))
            with closing(sqlite3.connect(copy)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                if path.name in ("work-queue.sqlite3", "task-index.sqlite3", REGISTRY):
                    results[name] = _inspect(db, path.name)
                elif db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise ValueError(f"SQLite integrity check failed: {name}")
                else:
                    results[name] = {}
    return results


def _hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _metadata(snapshot, expected):
    if {f.name for f in snapshot.iterdir()} != {*ROOTS, MANIFEST, CHECKSUM}:
        raise ValueError("Unexpected or missing files in snapshot root")
    for name in (MANIFEST, CHECKSUM):
        _stat(snapshot / name)
    raw = (snapshot / MANIFEST).read_bytes()
    checksum = hashlib.sha256(raw).hexdigest()
    if ((expected is not None and expected.lower() != checksum)
            or (snapshot / CHECKSUM).read_text("ascii").strip() != f"{checksum}  {MANIFEST}"):
        raise ValueError("Manifest checksum mismatch")
    manifest = json.loads(raw)
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise ValueError("Unknown workspace snapshot format")
    return manifest, checksum


def _inventory_matches(tree, manifest):
    folders, files = tree
    listed = manifest.get("files")
    if (not isinstance(listed, dict) or manifest.get("directories") != folders
            or set(files) != set(listed)):
        raise ValueError("Snapshot tree and manifest differ")


def _verify_payload(tree, manifest, scratch=None):
    _inventory_matches(tree, manifest)
    for name, (path, size, *_) in tree[1].items():
        if manifest["files"][name] != [size, _hash(path)]:
            raise ValueError(f"File checksum mismatch: {name}")
    return _check_sqlite(tree[1], scratch)


def _roots(folder):
    return {name: folder / name for name in ROOTS}


def verify(snapshot, *, expected=None):
    base = _directory(snapshot)
    manifest, checksum = _metadata(base, expected)
    tree = _scan(_roots(base))
    databases = _verify_payload(tree, manifest)
    return {"files": len(tree[1]), "bytes": sum(row[1] for row in tree[1].values()),
            "databases": databases, "manifest_sha256": checksum}


def _copy(tree, stage):
    for folder in tree[0]:
        (stage / folder).mkdir()
    records = {}
    for name, (path, size, modified, *_) in tree[1].items():
        out = stage / name
        h = hashlib.sha256()
        with path.open("rb") as source, out.open("xb") as output:
            while chunk := source.read(1024 * 1024):
                output.write(chunk)
                h.update(chunk)
        os.utime(out, ns=(modified, modified))
        records[name] = [size, h.hexdigest()]
    return records


def _publish(roots, target, tree, *, snapshot=None, expected=None):
    report = _capacity(tree, target)
    if not report["fits"]:
        raise OSError(f"Insufficient disk space. Need {report['required_bytes']} bytes")
    if snapshot:
        manifest, checksum = _metadata(snapshot, expected)
        _inventory_matches(tree, manifest)
    # The staging directory is a sibling of the target, so publication is one rename.
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".imagelab-") as temp:
        stage = Path(temp) / "workspace"
        stage.mkdir(mode=0o700)
        records = _copy(tree, stage)
        if snapshot:
            if records != manifest["files"]:
                raise ValueError("Snapshot checksum mismatch")
            _metadata(snapshot, checksum)
        else:
            manifest = {"schema": SCHEMA, "app_version": __version__,
                        "created_at": datetime.now(timezone.utc).isoformat(),
                        "directories": tree[0], "files": records}
            (stage / MANIFEST).write_bytes(json.dumps(manifest, sort_keys=True).encode())
            checksum = _hash(stage / MANIFEST)
            (stage / CHECKSUM).write_text(f"{checksum}  {MANIFEST}\n", encoding="ascii")
            _metadata(stage, checksum)
        report["databases"] = _verify_payload(_scan(_roots(stage)), manifest, temp)
        if _scan(roots, live=snapshot is None) != tree:
            raise ValueError("Source files changed while copying. Stop all writers and retry.")
        _publish_folder(stage, target)
    return {**report, "manifest_sha256": checksum}


def _publish_folder(stage, target):
    # Windows indexing can briefly keep a handle open on a just-verified file.
    for delay in (0, .05, .15, .3, .5):
        if delay:
            time.sleep(delay)
        if os.path.lexists(target):
            raise FileExistsError("Destination already exists")
        try:
            stage.rename(target)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or delay == .5:
                raise


def backup(runs, dataset, destination, *, plan=False):
    sources = {"runs": _directory(runs), "datasets": _directory(dataset)}
    root, data = sources.values()
    if root.is_relative_to(data) or data.is_relative_to(root):
        raise ValueError("Runs and dataset directories must be separate")
    target = _destination(destination, sources.values())
    if plan:
        return _capacity(_scan(sources, live=True), target)
    if os.path.lexists(root / LOCK):
        _stat(root / LOCK)
    with workspace_lock(root, exclusive=True):
        _check_legacy_server(root)
        return _publish(sources, target, _scan(sources, live=True))


def restore(snapshot, destination, *, expected=None):
    base = _directory(snapshot)
    target = _destination(destination, (base,))
    roots = _roots(base)
    return _publish(roots, target, _scan(roots), snapshot=base, expected=expected)


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("plan", "backup"):
        sub = commands.add_parser(action)
        sub.add_argument("--runs", type=Path, required=True)
        sub.add_argument("--dataset", type=Path, required=True)
        sub.add_argument("destination", type=Path)
    for action in ("verify", "restore"):
        sub = commands.add_parser(action)
        sub.add_argument("snapshot", type=Path)
        sub.add_argument("--expected-sha256", help="Manifest digest saved separately when taking the snapshot")
        if action == "restore":
            sub.add_argument("destination", type=Path)
    options = parser.parse_args(args)
    try:
        if options.action == "verify":
            result = verify(options.snapshot, expected=options.expected_sha256)
        elif options.action == "restore":
            result = restore(options.snapshot, options.destination, expected=options.expected_sha256)
        else:
            result = backup(options.runs, options.dataset, options.destination, plan=options.action == "plan")
        print(json.dumps({"action": options.action, **result}, ensure_ascii=True))
        return 0 if result.get("fits", True) else 1
    except (ValueError, OSError, RuntimeError, sqlite3.Error, http.client.HTTPException) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
