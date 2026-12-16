"""Durable workbench image requests. A lost HTTP reply must never buy a second draw."""

import json
import logging
import re
import sqlite3
import time
from uuid import uuid4

from . import agent_settings, batch_meter, job_scheduler, resource_scheduler, worker_health
from .catalog import RevisionConflict, digest, timestamp_title
from .gemini import GeminiError
from .job_progress import Cancelled, MissingModel, render_journal
from .workflow import write_json

LOG = logging.getLogger(__name__)
_ROUTES = {"/api/generations": "image_generation", "/api/screenshots": "image_import", "/api/pairs": "image_import",
           **{"/api/edits/" + k: "image_edit" for k in
              ("gemini", "remove", "hud", "hud-glyphs", "composite", "intent", "intent/gemini")}}
_LOCAL = {"/api/screenshots", "/api/pairs", "/api/edits/hud", "/api/edits/composite", "/api/edits/intent"}
_ID = re.compile("[a-f0-9]{32}")
_ACTIVE = {"queued", "running"}


def supported(route):
    return route in _ROUTES or bool(re.fullmatch(r"/api/layouts/[a-f0-9]{32}/render", route))


def _pack(catalog):
    return catalog.runs.name if catalog.root_catalog else "base"


def _folder(catalog, ident):
    if not _ID.fullmatch(ident):
        raise ValueError("无效的图像任务。")
    return catalog.runs / "image-requests" / ident


def _hash(data):
    return digest(json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())


def _check_fields(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if re.sub("[^a-z]", "", key.lower()) in {"apikey", "geminiapikey", "openaiapikey", "authorization",
                                                    "accesstoken", "password", "secret", "credentials"}:
                raise ValueError("请勿在图像任务中传入凭据。")
            _check_fields(value)
    elif isinstance(obj, list):
        for value in obj:
            _check_fields(value)


def _binding(catalog, data):
    """Freeze the actual case pixels at enqueue, including non-local source assets."""
    cid = data.get("case_id")
    if not cid:
        return None
    pair = catalog.get(cid)
    hashes = {}
    for frame in ("before", "after"):
        sha = digest(pair.asset(frame).read_bytes())
        if pair.data.get(frame + "_sha256", sha) != sha:
            raise RevisionConflict("来源图像已变化，请刷新后重试。")
        hashes[frame] = sha
    return hashes


def submit(catalog, route, data, *, batch_step=None):
    from . import annotation_policy, tasks

    if not supported(route):
        raise ValueError("不支持此图像任务。")
    _check_fields(data)
    if request := annotation_policy.source_request(route, data):
        data = {**data, "annotation_request": request}
    tid, rid = data.get("task_id"), data.get("request_id")
    if "task_id" in data:
        if route not in {"/api/generations", "/api/screenshots"}:
            raise ValueError("请使用来源案例在任务内继续编辑。")
        tasks.get(catalog, tid)
    if "request_id" in data and (not isinstance(rid, str) or not re.fullmatch(r"[\w-]{1,64}", rid, re.ASCII)):
        raise ValueError("无效的请求编号。")
    lane = _ROUTES.get(route, "image_edit")
    identity = _hash([route, tid, rid]) if rid else None
    fingerprint = _hash([route, data])
    queue, pack = catalog.job_queue, _pack(catalog)
    ident = uuid4().hex
    folder = _folder(catalog, ident)
    request = {"route": route, "data": data, "source": _binding(catalog, data)}
    folder.mkdir(parents=True)
    inserted = False
    try:
        write_json(folder / "request.json", request)
        with queue.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if identity:
                old = db.execute("SELECT * FROM renders WHERE pack=? AND request_key=?", (pack, identity)).fetchone()
                if old:
                    if batch_step:
                        raise RevisionConflict("该批次步骤已入队。")
                    if old["fingerprint"] != fingerprint:
                        raise RevisionConflict("此请求编号已用于不同的任务参数。")
                    return {"job_id": "render:" + old["id"], "state": old["state"]}
            if tid:
                # Two tabs can be open on the same draft. Only one may create its root.
                active = db.execute("""SELECT * FROM renders WHERE pack=? AND task_id=?
                    AND state IN ('queued','running')""", (pack, tid)).fetchone()
                if active:
                    if active["fingerprint"] == fingerprint:
                        return {"job_id": "render:" + active["id"], "state": active["state"]}
                    raise RevisionConflict("此任务正在创建首张图像，请在任务中心查看。")
            now = time.time()
            db.execute("""INSERT INTO renders(id,pack,lane,request_key,fingerprint,task_id,source,state,stage,updated,due)
                          VALUES (?,?,?,?,?,?,?,'queued','preparing',?,?)""",
                       (ident, pack, lane, identity, fingerprint, tid, data.get("case_id"), now, now))
            if batch_step:
                from . import batch_jobs
                batch_jobs.attach(db, batch_step, ident, pack, request["source"])
        inserted = True
    finally:
        if not inserted:
            (folder / "request.json").unlink(missing_ok=True)
            folder.rmdir()
    queue.events["render"].set()
    return {"job_id": "render:" + ident, "state": "queued"}


def _read_row(db, catalog, ident):
    return db.execute("SELECT * FROM renders WHERE pack=? AND id=?", (_pack(catalog), ident)).fetchone()


def _retryable(row):
    return row["state"] == "cancelled" or (row["state"] == "failed" and row["reason"] in {
        "checkpoint", "storage_unavailable", "pack_unavailable", "preflight_failed"})


def retry_in(db, row):
    now = time.time()
    db.execute("""UPDATE renders SET state='queued',stage='preparing',reason=NULL,updated=?,due=?,
                   attempts=attempts+1,cancel=0 WHERE id=?""", (now, now, row["id"]))


def control(catalog, ident, action):
    queue = catalog.job_queue
    with queue.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = _read_row(db, catalog, ident)
        if row and action == "cancel" and row["state"] in _ACTIVE and row["stage"] != "publishing":
            db.execute("""UPDATE renders SET cancel=1,updated=?,
                       state=CASE WHEN state='queued' THEN 'cancelled' ELSE state END WHERE id=?""",
                       (time.time(), ident))
        elif row and action == "retry" and _retryable(row):
            if db.execute("SELECT 1 FROM batch_steps WHERE render_id=?", (ident,)).fetchone():
                raise RevisionConflict("请在批量生产中重试本步骤，以核对批次预算。")
            retry_in(db, row)
        else:
            raise RevisionConflict("任务状态已变化或没有可安全恢复的步骤。")
    queue.events["render"].set()


def _summary(row):
    state = "cancelling" if row["state"] in _ACTIVE and row["cancel"] else row["state"]
    return {"state": state, "reason": row["reason"], "stage": row["stage"]}


def list_jobs(catalog, paused, titles):
    from datetime import UTC, datetime

    with catalog.job_queue.connect() as db:
        rows = db.execute("""SELECT r.*, s.batch_id, CASE WHEN i.checked>=r.updated AND NOT EXISTS(
                          SELECT 1 FROM jobs j WHERE j.pack=r.pack AND j.cid=r.cid AND j.sha=r.sha
                          AND j.updated>i.checked) THEN i.status END AS integrity
                          FROM renders r LEFT JOIN integrity_reports i USING(pack,cid,sha)
                          LEFT JOIN batch_steps s ON s.render_id=r.id
                          WHERE r.pack=?""", (_pack(catalog),)).fetchall()
    drafts = {}
    for row in rows:
        cid = row["cid"]
        title, tid, version = titles.get(cid, (None, row["task_id"], None))
        if not title and row["source"] in titles:
            title, tid, _ = titles[row["source"]]
        if not title and tid:
            if tid not in drafts:
                try:
                    info = json.loads((catalog.runs / "tasks" / (tid + ".json")).read_bytes())
                    drafts[tid] = info.get("title") or timestamp_title(info["created_at"])
                except (OSError, ValueError, TypeError, KeyError):
                    drafts[tid] = None
            title = drafts[tid]
        row_info = _summary(row)
        if row_info["state"] == "queued" and "render" in paused:
            row_info["reason"] = "paused"
        title = title or timestamp_title(datetime.fromtimestamp(row["updated"], UTC).isoformat())
        yield {**row_info, "id": "render:" + row["id"], "case_id": cid, "task_id": tid, "version": version,
               "title": title, "lane": row["lane"], "updated": row["updated"], "done": 0, "total": 0,
               "can_cancel": row_info["state"] in _ACTIVE and row["stage"] != "publishing",
               "can_retry": _retryable(row) and not row["batch_id"], "integrity": row["integrity"],
               **({"batch_id": row["batch_id"]} if row["batch_id"] else {})}


def _verified(catalog, cid, sha):
    pair = catalog.get(cid)
    if pair.data.get("after_sha256") != sha or digest(pair.asset("after").read_bytes()) != sha:
        raise RevisionConflict("已保存的成图与任务记录不一致。")
    return pair


def status(catalog, ident):
    with catalog.job_queue.connect() as db:
        row = _read_row(db, catalog, ident)
        paused = row and row["state"] == "queued" and db.execute("SELECT 1 FROM paused WHERE lane='render'").fetchone()
    if not row:
        raise KeyError(ident)
    info = _summary(row)
    if paused:
        info["reason"] = "paused"
    elif info["state"] == "queued":
        disk = resource_scheduler.disk_snapshot((catalog.root_catalog or catalog).runs)
        info["reason"] = resource_scheduler.disk_pressure(disk) or info["reason"]
    folder = _folder(catalog, ident)
    if row["state"] in {"ready", "needs_review"}:
        case = _verified(catalog, row["cid"], row["sha"])
        result = json.loads((folder / "result.json").read_bytes())
        saved = result["case"]
        if (saved["id"], saved["after_sha256"]) != (row["cid"], row["sha"]):
            raise RevisionConflict("成图与任务不匹配。")
        if case.data.get("label_revision") != saved.get("label_revision"):
            result["case"].update(case.public())
        info["result"] = result
    elif row["state"] == "failed":
        info.update(error="图像处理未完成，请在任务中心查看。", status=500)
        try:
            error = json.loads((folder / "error.json").read_bytes())
            if error.get("attempt") == row["attempts"]:
                info.update({k: error[k] for k in ("error", "status", "code") if k in error})
        except (OSError, ValueError):
            pass
    elif row["state"] == "cancelled":
        info.update(error="任务已取消。", status=409)
    return info


_ADMITTED = """NOT EXISTS(SELECT 1 FROM paused WHERE lane='render')
    AND NOT EXISTS(SELECT 1 FROM batch_steps s JOIN batches b ON s.batch_id=b.id
                   WHERE s.render_id=renders.id AND b.state!='running')"""


def _claim(queue):
    with queue.connect() as db:
        now = time.time()
        row = db.execute(f"""SELECT id FROM renders WHERE state='queued' AND due<=?
                          AND {_ADMITTED}
                          ORDER BY due,rowid LIMIT 1""", (now,)).fetchone()
        if row:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(f"""UPDATE renders SET state='running',updated=?,token=?,reason=NULL
                    WHERE id=? AND state='queued' AND {_ADMITTED}""",
                    (now, uuid4().hex, row[0])).rowcount:
                return db.execute("SELECT * FROM renders WHERE id=?", row).fetchone()


_CANCELLED = """(cancel=1 OR EXISTS (SELECT 1 FROM batch_steps s JOIN batches b
               ON b.id=s.batch_id WHERE s.render_id=renders.id AND b.state='cancelled'))"""


def _finish(queue, row, state, reason=None):
    now = time.time()
    with queue.connect() as db:
        db.execute(f"""UPDATE renders SET
            state=CASE WHEN ?='queued' AND {_CANCELLED} THEN 'cancelled' ELSE ? END,
            reason=?,updated=?,due=?,token=NULL WHERE id=? AND token=? AND state='running'""",
            (state, state, reason, now, now + .6, row["id"], row["token"]))


class Uncertain(Exception):
    """An interrupted paid draw has no proven local result. Never re-POST."""


class InterruptedCheck(Exception):
    """An explicit resume is required to repeat a possibly billable check."""


def _queue_digits(catalog, case):
    from . import hud_digit_audit as audit
    from .images import publish_bytes

    cid, sha = case["id"], case["after_sha256"]
    if not case.get("hud_digit_audit_scheduled") or audit.get(catalog, cid, current_only=True):
        return
    marker = catalog.imports / cid / (audit.MEMORY_PENDING if audit.frame_memory(case) else audit.PENDING)
    try:
        publish_bytes(sha.encode("ascii"), marker)
    except FileExistsError:
        pass
    job_scheduler.notify(catalog, "digits", cid, sha, marker)


class Journal:
    """One atomic receipt per completed stage. No database lock spans a model call."""

    def __init__(self, catalog, row):
        self.catalog = catalog
        self.row = row
        self.folder = _folder(catalog, row["id"])
        self.step_name = None
        self.has_image = False
        self.start_file = self.folder / "inflight.json"

    def progress(self, stage, case=None):
        cid, sha = (case["id"], case["after_sha256"]) if case else (None, None)
        with self.catalog.job_queue.connect() as db:
            current = db.execute("""UPDATE renders SET stage=?,updated=?,cid=coalesce(?,cid),sha=coalesce(?,sha)
                WHERE id=? AND token=? AND state='running' RETURNING cancel""",
                (stage, time.time(), cid, sha, self.row["id"], self.row["token"])).fetchone()
        if not current or current["cancel"]:
            raise Cancelled()
        worker_health.beat("busy")

    def plan_hud(self, prepare, inputs):
        """A cancelled draw may already have paid for a HUD plan."""
        path = self.folder / "hud-plan.json"
        fingerprint = _hash(inputs)
        if path.is_file():
            saved = json.loads(path.read_bytes())
            if saved["fingerprint"] == fingerprint:
                return saved["plan"]
        plan = prepare()
        write_json(path, {"fingerprint": fingerprint, "plan": plan})
        return plan

    def publishing(self, cid, sha):
        """Capture identity before the catalog's atomic directory rename."""
        if self.step_name == "draw":
            write_json(self.folder / "candidate.json", {"id": cid, "sha": sha})

    def _candidate(self):
        path = self.folder / "candidate.json"
        if path.exists():
            candidate = json.loads(path.read_bytes())
            if (self.catalog.imports / candidate["id"] / "case.json").is_file():
                return _verified(self.catalog, candidate["id"], candidate["sha"]).public()
        if self.route == "/api/edits/gemini":
            # run_edit writes edited.png before calling its reviewer. Only the
            # replay path may run here. It can publish that PNG without editing.
            token = self.payload["request_id"]
            path = self.catalog.runs / "edit-requests" / (digest(token.encode()) + ".json")
            if path.exists():
                from .lab import gemini_edit
                return gemini_edit(self.catalog, self.payload, recover_only=True)
        return None

    def step(self, name, fn, *args, **kwargs):
        path = self.folder / (name + ".json")
        if path.is_file():
            result = json.loads(path.read_bytes())
            if name == "draw":
                _verified(self.catalog, result["id"], result["after_sha256"])
                self.has_image = True
                self.progress("checking", result)
            return result
        self.step_name = name
        self.progress("drawing" if name == "draw" else "checking")
        result = None
        if self.start_file.exists():
            active = json.loads(self.start_file.read_bytes())
            if name == "draw":
                result = self._candidate()
                if not result and self.route not in _LOCAL:
                    raise Uncertain()
            elif name == active["step"]:
                if name in ("feedback", "fidelity"):
                    raise Uncertain()
                elif active["attempt"] == self.row["attempts"]:
                    raise InterruptedCheck()
        if result is None:
            write_json(self.start_file, {"step": name, "attempt": self.row["attempts"]})
            result = fn(*args, **kwargs)
        write_json(path, result)
        if name == "draw":
            self.has_image = True
            self.progress("checking", result)
        return result

    def run(self):
        from .lab import process_image, queue_frame
        final = self.folder / "result.json"
        if final.exists():
            result = json.loads(final.read_bytes())
        else:
            request = json.loads((self.folder / "request.json").read_bytes())
            self.route, self.payload = request["route"], request["data"]
            if not supported(self.route) or _hash([self.route, self.payload]) != self.row["fingerprint"]:
                raise RevisionConflict("图像任务参数已变化。")
            if _binding(self.catalog, self.payload) != request["source"]:
                raise RevisionConflict("来源图像已变化。")
            if self.route in {"/api/generations", "/api/edits/gemini"}:
                self.payload.setdefault("request_id", self.row["id"])
            token = render_journal.set(self)
            try:
                result = process_image(self.catalog, self.route, dict(self.payload), self.step)
            finally:
                render_journal.reset(token)
        case = result["case"]
        _verified(self.catalog, case["id"], case["after_sha256"])
        self.progress("saving", case)
        self.progress("publishing", case)
        if not final.exists():
            _queue_digits(self.catalog, case)
            queue_frame(self.catalog, result)
            write_json(final, result)
        return result


def _failed(journal, exc):
    from .lab import EditAttemptClosed

    row, folder = journal.row, journal.folder
    reason, status, error = "step_failed", 500, "图像任务未完成，请检查原始输入。"
    code = None
    if isinstance(exc, Uncertain) or (not journal.has_image and isinstance(exc, (GeminiError, EditAttemptClosed))):
        reason, status = "uncertain_result", 502
        error = "未取得可恢复的绘图结果。请先核对服务商记录，重新提交可能再次扣费。"
        if isinstance(exc, EditAttemptClosed):
            code = "edit_attempt_closed"
    elif journal.has_image or (folder / "draw.json").is_file():
        reason = "checkpoint"
        error = "成图已保存。可在任务中心继续后续步骤，无需重新绘图。"
    elif isinstance(exc, (ValueError, TypeError, RevisionConflict)):
        status = 409 if isinstance(exc, RevisionConflict) else 400
        error = str(exc) if isinstance(exc, (ValueError, RevisionConflict)) else "请检查图像参数。"
        if isinstance(exc, MissingModel):
            reason = "preflight_failed"
            journal.start_file.unlink(missing_ok=True)
    elif isinstance(exc, (KeyError, FileNotFoundError)):
        status, error = 404, "找不到来源图像或任务记录。"
    elif journal.step_name == "draw" and journal.route not in _LOCAL:
        reason, error = "uncertain_result", "绘图结果未知，请先核对服务商记录。"
    elif isinstance(exc, OSError):
        reason = "storage_unavailable"
    try:
        write_json(folder / "error.json", {"attempt": row["attempts"], "error": error, "status": status, "code": code})
    except OSError:
        pass
    LOG.warning("Image request %s: %s (%s)", row["id"], reason, type(exc).__name__)
    _finish(journal.catalog.job_queue, row, "failed", reason)


def dispatch(root, row):
    from . import batch_jobs
    queue = root.job_queue
    try:
        catalog = root.select_pack(row["pack"])
    except (KeyError, ValueError, OSError):
        return _finish(queue, row, "failed", "pack_unavailable")
    with resource_scheduler.try_reserve(root.runs, "render") as pressure:
        if pressure:
            return _finish(queue, row, "queued", pressure)
        journal = Journal(catalog, row)
        try:
            journal.progress("preparing")
            batch = batch_jobs.linked(queue, render_id=row["id"])
            with agent_settings.runtime_snapshot(), batch_meter.track(queue, row["id"] if batch else None):
                if batch and not batch_jobs.check_dispatch(catalog, batch[0], row["id"]):
                    return _finish(queue, row, "queued", "paused")
                result = journal.run()
        except Cancelled:
            return _finish(queue, row, "cancelled")
        except sqlite3.Error:
            raise
        except Exception as exc:  # noqa: BLE001 - isolate provider and image plugin failures per request
            return _failed(journal, exc)
        case = result["case"]
        issue = (case.get("review_status") in ("fail", "error", "needs_review")
                 or any(k.endswith("_error") for obj in (result, case) for k in obj))
        _finish(queue, row, "needs_review" if issue else "ready")
        # Never keep a second copy of a successful upload. The published case
        # and result receipt are sufficient to replay a lost client response.
        try:
            for path in journal.folder.glob("*.json"):
                if path.name != "result.json":
                    path.unlink(missing_ok=True)
        except OSError:
            LOG.warning("Cannot release image request scratch files")


def _inspect_next(root):
    """Idle-time local readback after all submitted lanes settle, repeated on retry."""
    from .dataset_integrity import inspect_case

    queue = root.job_queue
    with queue.connect() as db:
        pending = db.execute("""SELECT r.pack, r.cid, r.sha FROM renders r
            LEFT JOIN integrity_reports i USING(pack,cid,sha)
            WHERE r.state IN ('ready','needs_review') AND r.cid IS NOT NULL
            AND (i.checked IS NULL OR i.checked<r.updated OR EXISTS(
                SELECT 1 FROM jobs j WHERE j.pack=r.pack AND j.cid=r.cid AND j.sha=r.sha
                    AND j.updated>i.checked))
            AND NOT EXISTS(SELECT 1 FROM jobs j WHERE j.pack=r.pack AND j.cid=r.cid AND j.sha=r.sha
                AND j.state IN ('queued','running')) ORDER BY r.updated LIMIT 1""").fetchone()
    if pending is None:
        return False
    pack, cid, sha = pending
    with resource_scheduler.try_reserve(root.runs, "integrity") as pressure:
        if pressure:
            return False
        started = time.time()
        try:
            report = inspect_case(root.select_pack(pack), cid)
            status = report["status"] if report["image_sha256"] == sha else "failed"
        except Exception as exc:  # noqa: BLE001 - report bad archives without blocking the next image
            LOG.warning("Frame inspection unavailable (%s)", type(exc).__name__)
            status = "failed"
        with queue.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("""SELECT 1 FROM jobs WHERE pack=? AND cid=? AND sha=?
                    AND (state IN ('queued','running') OR updated>?)""", (pack, cid, sha, started)).fetchone():
                db.execute("INSERT OR REPLACE INTO integrity_reports VALUES (?,?,?,?,?)",
                           (pack, cid, sha, started, status))
        return True


def _drain(root, lane, stop):
    from . import batch_jobs
    queue = root.job_queue
    with queue.connect() as db:
        # Held exclusively by the OS lane leader. Interrupted requests resume
        # through the journal, never by blindly submitting their payload again.
        db.execute(f"""UPDATE renders SET state=CASE WHEN {_CANCELLED} THEN 'cancelled' ELSE 'queued' END,
                    token=NULL,due=?,reason='interrupted' WHERE state='running'""", (time.time(),))
    wake = queue.events[lane]
    while not stop.is_set():
        wake.clear()
        if not job_scheduler.ready_to_claim(root, stop):
            break
        row = _claim(queue)
        if not row:
            if _inspect_next(root):
                continue
            try:
                if batch_jobs.schedule(root):
                    continue
            except (OSError, ValueError, KeyError, RevisionConflict) as exc:
                LOG.warning("Batch waiting for dispatch (%s)", type(exc).__name__)
            wake.wait(.75)
            continue
        try:
            worker_health.beat("busy")
            dispatch(root, row)
        except sqlite3.Error:
            raise
        except Exception as exc:  # noqa: BLE001 - keep the worker alive after plugin failures
            LOG.warning("Failed to dispatch image request (%s)", type(exc).__name__)
            _finish(queue, row, "failed", "step_failed")


def start_worker(root):
    return job_scheduler.Worker(root.root_catalog or root, "render", _drain)
