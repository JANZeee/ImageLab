"""Local queue controls and SQLite health checks. No server or model required."""

import argparse
import json
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from . import split_registry
from .job_queue import CONTROL_LANES, SCHEMA, JobQueue
from .task_index import _VERSION as TASK_SCHEMA


def _databases(root):
    paths = [root / "work-queue.sqlite3"]
    for name in ("task-index.sqlite3", split_registry.DATABASE):
        paths.append(root / name)
        paths.extend(sorted(root.glob(f"packs/*/{name}")))
    return [p for p in paths if p.is_file() and p.resolve().is_relative_to(root)]


def _inspect(db, filename):
    db.execute("BEGIN")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if filename == "work-queue.sqlite3":
        supported, required = (1, 2, 3, SCHEMA), {"jobs", "paused"}
        if version >= 3:
            required.update(("renders", "integrity_reports"))
        if version >= 4:
            required.update(("batches", "batch_steps", "batch_usage"))
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("invalid batch reference")
    elif filename == split_registry.DATABASE:
        supported, required = (split_registry.VERSION,), {"assignments", "releases"}
    else:
        supported, required = (TASK_SCHEMA,), {"tasks", "versions", "state"}
    if version not in supported or not required <= tables:
        raise ValueError("unknown schema")
    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise ValueError("integrity check failed")
    if filename == split_registry.DATABASE:
        split_registry.audit(db)
    return {name: db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in sorted(required)}


def inspect(root, destination=None):
    """Check each database independently. Use the online backup API to include WAL data."""
    root = Path(root).resolve()
    databases = _databases(root)
    if not databases:
        raise ValueError("No workbench SQLite databases in this directory")
    report = {}
    for path in databases:
        rel = path.relative_to(root)
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src:
                if destination:
                    target = destination / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with closing(sqlite3.connect(target)) as out:
                        src.backup(out)
                        counts = _inspect(out, path.name)
                else:
                    counts = _inspect(src, path.name)
            report[rel.as_posix()] = {"status": "ok", "rows": counts}
        except (sqlite3.Error, ValueError) as exc:
            report[rel.as_posix()] = {"status": "failed", "reason": type(exc).__name__}
    return report


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", required=True, type=Path, help="Existing workbench runs directory")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("status")
    commands.add_parser("check")
    commands.add_parser("backup").add_argument("destination", type=Path, help="New directory for database copies")
    for name in ("pause", "resume"):
        commands.add_parser(name).add_argument("lane", choices=CONTROL_LANES)
    options = parser.parse_args(args)
    root = options.runs.resolve()
    try:
        if options.action == "backup":
            dest = options.destination.resolve()
            if dest.exists():
                raise FileExistsError("Backup destination already exists")
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                stage = Path(tmp) / "databases"
                result = inspect(root, stage)
                if all(row["status"] == "ok" for row in result.values()):
                    stage.rename(dest)
        elif options.action == "check":
            result = inspect(root)
        else:
            if not (root / "work-queue.sqlite3").is_file():
                raise ValueError("No queue in this runs directory")
            queue = JobQueue(root)
            if options.action != "status":
                queue.pause(options.lane, options.action == "pause")
            result = queue.snapshot()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(any(v.get("status") == "failed" for v in result.values()))
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
