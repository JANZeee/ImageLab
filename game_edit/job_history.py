"""Import existing image receipts into the task center without scheduling inference."""

import json
import zlib
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from . import frame_annotations, hud_digit_audit, perception
from .catalog import FRAME_REQUEST, _manifest_records
from .job_queue import LANES, validate

_VERSION = 1
_MAX_RECORD = 8 * 1024 * 1024
_BAD = (OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError, BadZipFile, EOFError, zlib.error)
_STATES = {
    "ready": "ready", "partial": "partial", "needs_review": "needs_review",
    "failed": "failed", "cancelled": "cancelled", "error": "failed",
    "checked": "ready", "no_digits": "ready", "incomplete": "partial",
}


def _read(path):
    if path.stat().st_size > _MAX_RECORD:
        raise ValueError("oversize receipt")
    return json.loads(path.read_bytes())


def _cases(catalog, pack):
    # Catalog.get applies human labels by hashing the RGB. Here only the
    # immutable case metadata is needed, even on very large frames.
    try:
        dataset = _manifest_records((catalog.dataset / "pairs.json").read_bytes())
    except _BAD:
        dataset = {}
    for case in dataset.values():
        try:
            validate("annotations", pack, case["id"], case["after_sha256"])
            yield case
        except _BAD:
            continue
    for path in catalog.imports.glob("local-*/case.json"):
        try:
            case = _read(path)
            if path.parent.name == case["id"] and case["id"] not in dataset:
                validate("annotations", pack, case["id"], case["after_sha256"])
                yield case
        except _BAD:
            continue


def _receipt(catalog, lane, case):
    cid, sha = case["id"], case["after_sha256"]
    pair = catalog.imports / cid
    failure = None
    if lane == "digits":
        if any((pair / p).exists() for p in (hud_digit_audit.PENDING, hud_digit_audit.MEMORY_PENDING)):
            return None
        memory = hud_digit_audit.frame_memory(case)
        marker = hud_digit_audit.MEMORY_PENDING if memory else hud_digit_audit.PENDING
        path = hud_digit_audit._path(catalog, cid, sha, memory)
        if not path.is_file():
            path = hud_digit_audit._path(catalog, cid, sha, memory, revision=3)
        if not path.is_file():
            return None
        data = _read(path)
    else:
        marker = "pending.json"
        directory = frame_annotations.DIRECTORY if lane == "annotations" else perception.DIRECTORY
        folder = catalog.runs / directory / cid / sha
        legacy = catalog.runs / "frame-labels-v4" / cid / sha
        if not folder.is_dir() and (lane == "perception" or not legacy.is_dir()):
            return None
        if (folder / marker).exists() or (pair / FRAME_REQUEST).exists():
            return None
        if (folder / "failure.json").is_file():
            failure = folder / "failure.json"
            # Legacy failure records omit identity. Their folder has already
            # been derived from both the case ID and its exact image digest.
            error = _read(failure)
            if (error.get("case_id", cid) != cid or error.get("image_sha256", sha) != sha
                    or error.get("after_sha256", sha) != sha):
                return None
            if error.get("cancelled") is True:
                return failure, marker, "cancelled"
            if not error.get("job" if lane == "annotations" else "bundle"):
                return None
            if lane == "perception":
                return failure, marker, "failed"
        if lane == "annotations":
            path = folder / "report.json"
            if not path.is_file():
                if (legacy / marker).exists():
                    return None
                path = legacy / "report.json"
            if not path.is_file():
                return (failure, marker, "failed") if failure else None
            data = _read(path)
        else:
            path = folder / "perception.zip"
            if not path.is_file():
                return None
            with ZipFile(path) as archive:
                if archive.getinfo("manifest.json").file_size > _MAX_RECORD:
                    return None
                data = json.loads(archive.read("manifest.json"))
    key = "after_sha256" if lane == "perception" else "image_sha256"
    if (data.get("case_id"), data.get(key)) != (cid, sha):
        return None
    if failure:
        return failure, marker, "partial"
    status = "cancelled" if data.get("cancelled") is True else _STATES[data["status"]]
    return path, marker, status


def _records(catalog, pack, existing):
    for case in _cases(catalog, pack):
        cid, sha = case["id"], case["after_sha256"]
        for lane in LANES:
            if (lane, cid, sha) in existing:
                continue
            try:
                receipt = _receipt(catalog, lane, case)
                if receipt:
                    path, marker, state = receipt
                    timestamp = path.stat().st_mtime
                    yield lane, pack, cid, sha, marker, state, timestamp, timestamp, uuid4().hex
            except _BAD:
                continue  # An unreadable archive must not hide other versions.


def import_once(catalog):
    """Backfill one pack in a short atomic batch. Live queue rows always win."""
    pack = catalog.runs.name if catalog.root_catalog is not None else "base"
    queue = catalog.job_queue
    with queue.connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS job_history_imports (pack TEXT PRIMARY KEY, revision INTEGER NOT NULL)")
        previous = db.execute("SELECT revision FROM job_history_imports WHERE pack=?", (pack,)).fetchone()
        if previous and previous[0] >= _VERSION:
            return 0
        existing = {tuple(r) for r in db.execute("SELECT lane,cid,sha FROM jobs WHERE pack=?", (pack,))}
    rows = list(_records(catalog, pack, existing))
    with queue.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        claimed = db.execute("""INSERT INTO job_history_imports VALUES (?,?) ON CONFLICT(pack)
                          DO UPDATE SET revision=excluded.revision WHERE revision<excluded.revision""", (pack, _VERSION))
        if not claimed.rowcount:
            return 0
        return db.executemany("""INSERT OR IGNORE INTO jobs
            (lane,pack,cid,sha,marker,state,due,updated,run_id,revision)
            VALUES (?,?,?,?,?,?,?,?,?,'history')""", rows).rowcount
