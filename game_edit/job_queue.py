"""Durable, single-host dispatch index. Images and model results stay in the workspace."""

import re
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

LANES = ("annotations", "perception", "digits")
CONTROL_LANES = (*LANES, "render")
TERMINAL = {"ready", "partial", "failed", "needs_review", "superseded", "cancelled"}
SCHEMA = 4


@dataclass(frozen=True)
class Job:
    id: int
    lane: str
    pack: str
    cid: str
    sha: str
    marker: str
    revision: str
    token: str | None
    waits: int
    run_id: str
    cancel_requested: int


def _job(row):
    return Job(**{field: row[field] for field in Job.__dataclass_fields__})


def revision(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return f"{info.st_ino}:{info.st_mtime_ns}:{info.st_size}"


def validate(lane, pack, cid, sha):
    if (lane not in LANES or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", pack)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", cid)
            or not re.fullmatch(r"[0-9a-f]{64}", sha)):
        raise ValueError("Invalid job identity")


class JobQueue:
    """One queue per runs directory. No transaction spans inference or a network call."""

    def __init__(self, runs):
        self.path = Path(runs) / "work-queue.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.events = {lane: threading.Event() for lane in CONTROL_LANES}
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2, 3, SCHEMA):
                raise RuntimeError(f"Unsupported queue schema {version}")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY, lane TEXT NOT NULL, pack TEXT NOT NULL,
                cid TEXT NOT NULL, sha TEXT NOT NULL, marker TEXT NOT NULL, revision TEXT NOT NULL,
                state TEXT NOT NULL, token TEXT, due REAL NOT NULL, updated REAL NOT NULL,
                claims INTEGER NOT NULL DEFAULT 0, waits INTEGER NOT NULL DEFAULT 0,
                reason TEXT, UNIQUE(lane,pack,cid,sha))""")
            if version < 2:
                # Existing claims and pauses survive the upgrade. A run ID is
                # stable across deferrals, but changes on every new request.
                for column in ("run_id TEXT", "stage TEXT", "done INTEGER NOT NULL DEFAULT 0",
                               "total INTEGER NOT NULL DEFAULT 0", "cancel_requested INTEGER NOT NULL DEFAULT 0"):
                    db.execute(f"ALTER TABLE jobs ADD COLUMN {column}")
                db.execute("UPDATE jobs SET run_id=lower(hex(randomblob(16)))")
            db.execute("CREATE INDEX IF NOT EXISTS dispatch ON jobs(lane,state,due,id)")
            db.execute("CREATE INDEX IF NOT EXISTS job_pack ON jobs(pack,updated DESC)")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS job_run ON jobs(run_id)")
            db.execute("CREATE TABLE IF NOT EXISTS paused(lane TEXT PRIMARY KEY)")
            # Requests may not have an image or a case ID yet. Keep their private
            # inputs and large receipts outside the dispatch index.
            db.execute("""CREATE TABLE IF NOT EXISTS renders (
                id TEXT PRIMARY KEY, pack TEXT NOT NULL, lane TEXT NOT NULL, request_key TEXT,
                fingerprint TEXT NOT NULL, task_id TEXT, source TEXT, cid TEXT, sha TEXT,
                state TEXT NOT NULL, stage TEXT NOT NULL, reason TEXT, updated REAL NOT NULL,
                due REAL NOT NULL, token TEXT, cancel INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0, UNIQUE(pack,request_key))""")
            db.execute("CREATE INDEX IF NOT EXISTS render_next ON renders(state,due)")
            db.execute("CREATE INDEX IF NOT EXISTS render_pack ON renders(pack,updated DESC)")
            db.execute("CREATE INDEX IF NOT EXISTS render_pixels ON renders(pack,cid,sha)")
            db.execute("CREATE INDEX IF NOT EXISTS job_version ON jobs(pack,cid,sha,updated)")
            db.execute("""CREATE TABLE IF NOT EXISTS integrity_reports (
                pack TEXT NOT NULL, cid TEXT NOT NULL, sha TEXT NOT NULL, checked REAL NOT NULL,
                status TEXT NOT NULL, PRIMARY KEY(pack,cid,sha))""")
            # A batch owns a sequence of ordinary renders. The link and the
            # render are published in one SQLite transaction, including retries.
            db.execute("""CREATE TABLE IF NOT EXISTS batches (
                id TEXT PRIMARY KEY, pack TEXT NOT NULL, request_id TEXT NOT NULL,
                fingerprint TEXT NOT NULL, plan_hash TEXT NOT NULL, name TEXT NOT NULL,
                created REAL NOT NULL, updated REAL NOT NULL, state TEXT NOT NULL, reason TEXT,
                max_draws INTEGER NOT NULL, budget_nano INTEGER, UNIQUE(pack,request_id))""")
            db.execute("CREATE INDEX IF NOT EXISTS batch_pack ON batches(pack,created DESC)")
            db.execute("CREATE INDEX IF NOT EXISTS batch_next ON batches(state,updated)")
            db.execute("""CREATE TABLE IF NOT EXISTS batch_steps (
                batch_id TEXT NOT NULL REFERENCES batches(id), item INTEGER NOT NULL,
                step INTEGER NOT NULL, kind TEXT NOT NULL, estimate INTEGER, error TEXT,
                render_id TEXT UNIQUE REFERENCES renders(id), PRIMARY KEY(batch_id,item,step))""")
            from . import batch_meter
            batch_meter.init(db)
            db.execute(f"PRAGMA user_version={SCHEMA}")

    @contextmanager
    def connect(self):
        # A fresh connection per operation is safe across the HTTP and worker threads.
        with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def put(self, lane, pack, cid, sha, marker):
        """An atomic marker replacement represents a new request for the same image."""
        validate(lane, pack, cid, sha)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            stamp = revision(marker)
            if stamp is None:
                return False
            now = time.time()
            changed = db.execute("""INSERT INTO jobs
                (lane,pack,cid,sha,marker,revision,state,due,updated,run_id)
                VALUES (?,?,?,?,?,?,'queued',?,?,?)
                ON CONFLICT(lane,pack,cid,sha) DO UPDATE SET
                    state='queued',token=NULL,waits=0,reason=NULL,
                    run_id=excluded.run_id,cancel_requested=0,stage=NULL,done=0,total=0,
                    marker=excluded.marker,revision=excluded.revision,
                    due=excluded.due,updated=excluded.updated
                WHERE jobs.revision<>excluded.revision OR jobs.marker<>excluded.marker""",
                (lane, pack, cid, sha, marker.name, stamp, now, now, uuid4().hex)).rowcount
        if changed:
            self.events[lane].set()
        return bool(changed)

    def recover(self, lane):
        """Only the holder of the OS lane lock may recover the previous owner's claims."""
        now = time.time()
        with self.connect() as db:
            return db.execute("""UPDATE jobs SET state='queued',token=NULL,
                reason='interrupted',due=?,updated=? WHERE lane=? AND state='running'""",
                (now, now, lane)).rowcount

    def claim(self, lane):
        now = time.time()
        with self.connect() as db:
            row = db.execute("""SELECT id FROM jobs WHERE lane=? AND state='queued'
                AND due<=? AND (cancel_requested=1 OR NOT EXISTS(SELECT 1 FROM paused WHERE lane=?))
                ORDER BY due,id LIMIT 1""", (lane, now, lane)).fetchone()
            if row is None:
                return None
            # Recheck under the writer lock, including a pause or replacement
            # arriving between the read-only fast path above and this transaction.
            db.execute("BEGIN IMMEDIATE")
            token = uuid4().hex
            n = db.execute("""UPDATE jobs SET state='running',claims=claims+1,token=?,updated=?,reason=NULL
                WHERE id=? AND state='queued' AND due<=?
                AND (cancel_requested=1 OR NOT EXISTS(SELECT 1 FROM paused WHERE lane=?))""",
                (token, now, row["id"], now, lane)).rowcount
            if n:
                return _job(db.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone())

    def progress(self, job, stage, done, total):
        """Fencing and cancellation check at each model or publication boundary."""
        with self.connect() as db:
            return bool(db.execute("""UPDATE jobs SET stage=?,done=?,total=?,updated=?
                WHERE id=? AND token=? AND state='running' AND cancel_requested=0""",
                (stage, done, total, time.time(), job.id, job.token)).rowcount)

    def request_cancel(self, pack, run_id):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            n = db.execute("""UPDATE jobs SET cancel_requested=1,due=?,updated=?
                WHERE pack=? AND run_id=? AND state IN ('running','queued')""",
                (now, now, pack, run_id)).rowcount
            if not n:
                return None
            row = db.execute("SELECT * FROM jobs WHERE pack=? AND run_id=?", (pack, run_id)).fetchone()
        self.events[row["lane"]].set()
        return _job(row)

    def rows(self, pack, run_id=None):
        with self.connect() as db:
            if run_id is not None:
                return db.execute("SELECT * FROM jobs WHERE pack=? AND run_id=?", (pack, run_id)).fetchall()
            return db.execute("SELECT * FROM jobs WHERE pack=? ORDER BY updated DESC", (pack,)).fetchall()

    def finish(self, job, state, reason=None, *, delay=0):
        """A late completion cannot overwrite a newer retry or a recovered claim."""
        if state not in TERMINAL and state != "queued":
            raise ValueError("Invalid queue state")
        now = time.time()
        with self.connect() as db:
            changed = bool(db.execute("""UPDATE jobs SET state=?,reason=?,updated=?,due=?,
                token=NULL,waits=waits+? WHERE id=? AND run_id=? AND
                ((state='running' AND token=?) OR
                 (state='queued' AND cancel_requested=1 AND ?='cancelled'))""",
                (state, reason, now, now + delay, int(state == "queued"), job.id,
                 job.run_id, job.token, state)).rowcount)
        if changed and state != "queued":
            self.events["render"].set()
        return changed

    def pause(self, lane, value=True):
        if lane not in CONTROL_LANES:
            raise ValueError("Unknown lane")
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO paused VALUES (?)" if value
                       else "DELETE FROM paused WHERE lane=?", (lane,))
        self.events[lane].set()

    def snapshot(self):
        with self.connect() as db:
            db.execute("BEGIN")
            paused = {r[0] for r in db.execute("SELECT lane FROM paused")}
            lanes = {name: {"paused": name in paused, "counts": {}} for name in CONTROL_LANES}
            for row in db.execute("SELECT lane,state,count(*) AS n FROM jobs GROUP BY lane,state"):
                lanes[row["lane"]]["counts"][row["state"]] = row["n"]
            for state, count in db.execute("SELECT state,count(*) FROM renders GROUP BY state"):
                lanes["render"]["counts"][state] = count
            return lanes
