"""Pack-local, rebuildable SQLite projection of the immutable task and case archives.

Only published JSON files are authoritative. A crash between publication and
indexing is repaired on the next read. No images, prompts or model receipts
are needed to reconstruct the project list.
"""

import json
import logging
import os
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from .catalog import _validate_case_id, case_user_title, timestamp_title

_LOG = logging.getLogger(__name__)
_VERSION = 1
TASK_ID = re.compile(r"task-[a-f0-9]{32}")
_INVALID = (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError,
            RecursionError, sqlite3.IntegrityError)


def _schema(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == _VERSION:
        return
    if version:
        raise sqlite3.DatabaseError("unsupported task index version")
    db.execute("""CREATE TABLE tasks (
        id TEXT PRIMARY KEY, title TEXT, created_at TEXT NOT NULL, stamp TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE versions (
        id TEXT PRIMARY KEY, folder TEXT NOT NULL UNIQUE, parent_case_id TEXT,
        title TEXT, created_at TEXT NOT NULL, stamp TEXT NOT NULL
    )""")
    db.execute("CREATE INDEX versions_parent ON versions(parent_case_id)")
    db.execute("CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    db.execute(f"PRAGMA user_version = {_VERSION}")


def _stamp(info):
    return f"{info.st_ino}:{info.st_ctime_ns}:{info.st_mtime_ns}:{info.st_size}"


def _folder_stamp(folder):
    try:
        return _stamp(folder.stat())
    except FileNotFoundError:
        return "absent"


def _names(folder, accept):
    try:
        with os.scandir(folder) as entries:
            return {entry.name for entry in entries if accept(entry)}
    except FileNotFoundError:
        return set()


def _last_scan(db, folder):
    row = db.execute("SELECT value FROM state WHERE key=?", (folder.name,)).fetchone()
    return row[0] if row else None


def _remember(db, folder, stamp):
    if stamp != _last_scan(db, folder):
        db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (folder.name, stamp))


def _sync_tasks(db, folder, task_id):
    if task_id:
        ids = {task_id}
        known = dict(db.execute("SELECT id, stamp FROM tasks WHERE id=?", (task_id,)))
    else:
        known = dict(db.execute("SELECT id, stamp FROM tasks"))
        directory = _folder_stamp(folder)
        if directory == _last_scan(db, folder):
            ids = known.keys()
        else:
            names = _names(folder, lambda e: e.name.endswith(".json") and TASK_ID.fullmatch(e.name[:-5]))
            ids = {name[:-5] for name in names}
    complete = True
    for tid in ids:
        if not TASK_ID.fullmatch(tid):
            raise sqlite3.DatabaseError("invalid task index key")
        path = folder / f"{tid}.json"
        try:
            stamp = _stamp(path.stat())
            if known.get(tid) == stamp:
                continue
            task = json.loads(path.read_bytes())
            if task["id"] != tid or not isinstance(task.get("title"), (str, type(None))):
                raise ValueError("invalid task metadata")
            timestamp_title(task["created_at"])
            db.execute("INSERT OR REPLACE INTO tasks VALUES (?, ?, ?, ?)",
                       (tid, task.get("title"), task["created_at"], stamp))
        except _INVALID as error:
            complete = False
            if not isinstance(error, FileNotFoundError):
                _LOG.warning("Ignoring unreadable task %s (%s)", tid, type(error).__name__)
            db.execute("DELETE FROM tasks WHERE id=?", (tid,))
    for tid in known.keys() - ids:
        db.execute("DELETE FROM tasks WHERE id=?", (tid,))
    if not task_id:
        _remember(db, folder, directory if complete else "")
    elif not complete and task_id in known:
        _remember(db, folder, "")
    query = "SELECT id, title, created_at FROM tasks"
    rows = db.execute(query + " WHERE id=?", (task_id,)) if task_id else db.execute(query)
    return [dict(row) for row in rows]


def case_summary(path, modified_ns):
    case = json.loads(path.read_bytes())
    cid, parent = case["id"], case.get("parent_case_id")
    _validate_case_id(cid, ())
    if parent is not None:
        _validate_case_id(parent, ())
    title = case_user_title(case)
    if title is not None and not isinstance(title, str):
        raise ValueError("invalid case title")
    created = case.get("created_at") or datetime.fromtimestamp(modified_ns / 1e9, UTC).isoformat()
    datetime.fromisoformat(created)
    return cid, parent, created, title


def _sync_version(db, path, previous):
    folder = path.parent.name
    try:
        info = path.stat()
        stamp = _stamp(info)
        if stamp == previous:
            return True
        cid, parent, created, title = case_summary(path, info.st_mtime_ns)
        # A conflicting ID from another archive must not evict a good record.
        db.execute("""INSERT INTO versions VALUES (?, ?, ?, ?, ?, ?)
                      ON CONFLICT(folder) DO UPDATE SET id=excluded.id,
                      parent_case_id=excluded.parent_case_id, title=excluded.title,
                      created_at=excluded.created_at, stamp=excluded.stamp""",
                   (cid, folder, parent, title, created, stamp))
        return True
    except _INVALID as error:
        if not isinstance(error, FileNotFoundError):
            _LOG.warning("Ignoring unreadable version %s (%s)", folder, type(error).__name__)
        db.execute("DELETE FROM versions WHERE folder=?", (folder,))
        return False


_BRANCH = """WITH RECURSIVE branch(id) AS (
    SELECT id FROM versions WHERE id=?
    UNION SELECT v.id FROM versions v JOIN branch b ON v.parent_case_id=b.id
) SELECT v.* FROM versions v JOIN branch b ON v.id=b.id"""


def _sync_versions(db, folder, task_id):
    root = "local-" + task_id[5:] if task_id else None
    stamp = _folder_stamp(folder)
    unchanged = stamp == _last_scan(db, folder)
    # Catalog.save publishes by renaming a whole directory under pairs. On
    # unchanged detail reads check only that branch's archived JSON files.
    # A list read also picks up manual, in-place edits to other branches.
    if root and unchanged:
        rows = db.execute(_BRANCH, (root,)).fetchall()
        if all(_stamp_matches(folder / row["folder"] / "case.json", row["stamp"]) for row in rows):
            return rows

    known = dict(db.execute("SELECT folder, stamp FROM versions"))
    names = known.keys() if unchanged else _names(
        folder, lambda e: e.name.startswith("local-") and e.is_dir(follow_symlinks=False))
    for name in known.keys() - names:
        db.execute("DELETE FROM versions WHERE folder=?", (name,))
    complete = True
    for name in names:
        if not name.startswith("local-") or "/" in name or "\\" in name:
            raise sqlite3.DatabaseError("invalid version index key")
        if not _sync_version(db, folder / name / "case.json", known.get(name)):
            complete = False
    # A partially copied folder can gain case.json without touching pairs/.
    # Recheck until all archives are visible, including repaired ones.
    _remember(db, folder, stamp if complete else "")
    if root:
        return db.execute(_BRANCH, (root,)).fetchall()
    return db.execute("SELECT * FROM versions").fetchall()


def _stamp_matches(path, previous):
    try:
        return _stamp(path.stat()) == previous
    except OSError:
        return False


def _read(catalog, task_id, database):
    with closing(sqlite3.connect(database, timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=5000")
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            db.execute("PRAGMA journal_mode=WAL")
        # Serialize reconciliation across threads and processes; never hold
        # this lock while rendering or reading live video state.
        db.execute("BEGIN IMMEDIATE")
        _schema(db)
        tasks = _sync_tasks(db, catalog.runs / "tasks", task_id)
        versions = _sync_versions(db, catalog.imports, task_id) if tasks else []
        return tasks, versions


def snapshot(catalog, task_id=None):
    if task_id is not None and not TASK_ID.fullmatch(task_id):
        raise ValueError("无效的任务 ID。")
    if not catalog.runs.is_dir():
        return [], []
    try:
        return _read(catalog, task_id, catalog.runs / "task-index.sqlite3")
    except sqlite3.DatabaseError as error:
        # Read-only deployments, newer schemas and damaged indexes must not
        # destroy user data or block access to the existing archives.
        _LOG.warning("Reading task archives without persistent index (%s)", type(error).__name__)
        return _read(catalog, task_id, ":memory:")
