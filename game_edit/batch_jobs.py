"""Pack-scoped, preview-bound workbench batches. Never store provider secrets in the queue."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
import json
import re
import time
from uuid import uuid4

from . import annotation_policy, batch_inputs, batch_meter, human_review, model_policy, render_jobs
from .catalog import RevisionConflict, digest, optional_title
from .workflow import write_json

NANO = 10**9
_ID = re.compile(r"[0-9a-f]{32}")
_PREVIEW_KEYS = {"name", "source", "max_draws", "budget_usd", "reference_policy"}
_DONE = {"ready", "review"}


def _pack(catalog):
    return render_jobs._pack(catalog)


def _budget(value):
    if value is None:
        return None
    if type(value) not in (int, float) or not 0 < value <= 1_000_000:
        raise ValueError("预算须为正数，留空可取消金额限制。")
    nano = Decimal(str(value)) * NANO
    if nano != int(nano):
        raise ValueError("预算小数位数过多。")
    return int(nano)


def _limit(value):
    if type(value) is not int or not 1 <= value <= 300:
        raise ValueError("绘图上限须在 1 至 300 之间。")
    return value


def _usd(nano):
    return None if nano is None else nano / NANO


def _flatten(items):
    for i, item in enumerate(items, 1):
        calls = [("generate", item["prompt"])] if item["prompt"] else []
        calls.extend(("edit", instruction) for instruction in item["edits"])
        for j, (kind, prompt) in enumerate(calls, 1):
            yield i, j, kind, prompt


def _sum(estimates):
    return None if None in estimates else sum(estimates)


def _configured(models, kinds):
    roles = {"generation" if kind == "generate" else "edit" for kind in kinds} | {"review"}
    try:
        return all(model_policy.model_key(models[role]) for role in roles)
    except OSError:
        return False


def _annotation_defaults():
    settings = annotation_policy.defaults()
    return {key: settings[key] for key in ("targets", "ocr_engine", "hud_review")}


def _settings_changed(plan, kind):
    if model_policy.agent_models() != plan["models"] or not _configured(plan["models"], [kind]):
        return "models_changed"
    if kind == "generate" and plan.get("annotations"):
        try:
            current = _annotation_defaults()
            if "hud_review" not in plan["annotations"]:
                current.pop("hud_review", None)  # Plans saved before HUD routing was available.
            if current != plan["annotations"]:
                return "annotations_changed"
        except (OSError, ValueError):
            return "annotations_changed"
    return None


def _preview(catalog, data):
    if set(data) - _PREVIEW_KEYS or "source" not in data:
        raise ValueError("请检查批次参数。")
    items = batch_inputs.parse(data["source"])
    name = optional_title(data.get("name")) or ""
    if any(ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff for c in name):
        raise ValueError("批次名称不能包含控制字符。")
    policy = data.get("reference_policy", "text")
    if policy not in ("text", "auto"):
        raise ValueError("请选择纯文本或自动参考。")
    # Freeze every externally supplied image, including library cases without a saved hash.
    bindings = {}
    for item in items:
        cid = item["case_id"]
        if cid and cid not in bindings:
            bindings[cid] = render_jobs._binding(catalog, {"case_id": cid})
    quote = batch_meter.quote()
    kinds = [k for _, _, k, _ in _flatten(items)]
    estimate = _sum([quote[k + "_nano"] for k in kinds])
    limit = _limit(data.get("max_draws", len(kinds)))
    budget = _budget(data.get("budget_usd"))
    public = dict(name=name, items=items, planned_draws=len(kinds), reference_policy=policy,
                  max_draws=limit, budget_usd=_usd(budget), estimated_usd=_usd(estimate),
                  annotations=_annotation_defaults() if "generate" in kinds else None,
                  models=quote["models"], priced_at=quote["priced_at"], assumptions=quote["assumptions"])
    plan = {**public, "bindings": bindings, "quote": quote, "pack": _pack(catalog)}
    token = render_jobs._hash(plan)
    warning, allowed = None, True
    if not _configured(quote["models"], kinds):
        warning, allowed = "请先配置绘图与审查模型。", False
    elif budget is not None and estimate is None:
        warning, allowed = "存在未定价的模型，无法执行金额限制。", False
    elif budget is not None and budget < quote[kinds[0] + "_nano"]:
        warning, allowed = "预算不足以执行首个步骤。", False
    elif limit < len(kinds) or (budget is not None and budget < estimate):
        warning = "达到上限后会暂停，调高限额可继续执行。"
    elif estimate is None:
        warning = "存在未定价的模型，仅按绘图次数限制。"
    return {**public, "preview_id": token, "can_start": allowed, "warning": warning}, plan


def preview(catalog, data):
    return _preview(catalog, data)[0]


def _path(catalog, ident):
    if not isinstance(ident, str) or not _ID.fullmatch(ident):
        raise ValueError("无效的批次编号。")
    return catalog.runs / "batch-plans" / (ident + ".json")


def load_plan(catalog, row):
    plan = json.loads(_path(catalog, row["id"]).read_bytes())
    if render_jobs._hash(plan) != row["plan_hash"] or plan["pack"] != _pack(catalog):
        raise RevisionConflict("批次计划已变化，已阻止继续执行。")
    return plan


def _row(db, catalog, ident):
    if not isinstance(ident, str) or not _ID.fullmatch(ident):
        raise ValueError("无效的批次编号。")
    row = db.execute("SELECT * FROM batches WHERE pack=? AND id=?", (_pack(catalog), ident)).fetchone()
    if not row:
        raise KeyError(ident)
    return row


def create(catalog, data):
    key = data.get("request_id")
    if not isinstance(key, str) or not _ID.fullmatch(key):
        raise ValueError("批次请求编号须为 32 位小写十六进制字符串。")
    queue, pack = catalog.job_queue, _pack(catalog)
    fingerprint = render_jobs._hash(data)

    def existing(db):
        old = db.execute("SELECT id,fingerprint FROM batches WHERE pack=? AND request_id=?", (pack, key)).fetchone()
        if old and old["fingerprint"] != fingerprint:
            raise RevisionConflict("该请求编号已用于另一份批次。")
        return old["id"] if old else None

    with queue.connect() as db:
        previous = existing(db)
    if previous:
        return detail(catalog, previous)
    public, plan = _preview(catalog, {k: v for k, v in data.items() if k not in ("request_id", "preview_id")})
    if public["preview_id"] != data.get("preview_id"):
        raise RevisionConflict("输入、计价或模型设置已经变化，请重新预览。")
    if not public["can_start"]:
        raise ValueError(public["warning"])
    ident = uuid4().hex
    path = _path(catalog, ident)
    path.parent.mkdir(exist_ok=True, parents=True)
    write_json(path, plan)
    # The file is immutable. Only the winning transaction can make a plan dispatchable.
    try:
        with queue.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = existing(db)
            if not previous:
                now = time.time()
                title = plan["name"] or datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S")
                db.execute("""INSERT INTO batches(id,pack,request_id,fingerprint,plan_hash,name,created,updated,
                              state,max_draws,budget_nano) VALUES(?,?,?,?,?,?,?,?,'running',?,?)""",
                           (ident, pack, key, fingerprint, public["preview_id"], title, now, now,
                            plan["max_draws"], _budget(data.get("budget_usd"))))
                db.executemany("""INSERT INTO batch_steps(batch_id,item,step,kind,estimate) VALUES(?,?,?,?,?)""",
                               [(ident, i, j, k, plan["quote"][k + "_nano"]) for i,j,k,_ in _flatten(plan["items"])])
    except Exception:
        path.unlink(missing_ok=True)
        raise
    if previous:
        path.unlink(missing_ok=True)
    queue.events["render"].set()
    return detail(catalog, previous or ident)


def _records(db, ident):
    # The regular workbench remains the sole source of truth for renders, annotations and retries.
    return db.execute("""SELECT s.*,r.task_id,r.cid,r.sha,r.stage,r.reason,r.state,r.cancel,
            (SELECT count(*) FROM batch_usage WHERE render_id=s.render_id) AS calls,
            (SELECT sum(total_tokens) FROM batch_usage WHERE render_id=s.render_id) AS tokens,
            (SELECT sum(cost_nano) FROM batch_usage WHERE render_id=s.render_id) AS paid,
            (SELECT count(*) FROM batch_usage WHERE render_id=s.render_id AND cost_nano IS NULL) AS unknown,
            (SELECT count(*) FROM batch_usage WHERE render_id=s.render_id AND kind='image') AS images,
            (SELECT count(*) FROM jobs WHERE pack=r.pack AND cid=r.cid AND sha=r.sha
                AND state IN ('queued','running')) AS busy,
            (SELECT count(*) FROM jobs WHERE pack=r.pack AND cid=r.cid AND sha=r.sha
                AND state IN ('failed','cancelled','partial','superseded','needs_review')) AS issues,
            CASE WHEN a.checked>=r.updated AND NOT EXISTS(SELECT 1 FROM jobs j
                    WHERE j.pack=r.pack AND j.cid=r.cid AND j.sha=r.sha AND j.updated>a.checked)
                THEN a.status END AS integrity
        FROM batch_steps s LEFT JOIN renders r ON r.id=s.render_id
        LEFT JOIN integrity_reports a ON a.pack=r.pack AND a.cid=r.cid AND a.sha=r.sha
        WHERE s.batch_id=? ORDER BY s.item,s.step""", (ident,)).fetchall()


def _state(row):
    if row["error"]:
        return "failed", row["error"]
    state = row["state"]
    if not row["render_id"]:
        return "pending", None
    if state in ("ready", "needs_review"):
        if row["busy"] or not row["integrity"]:
            return "checking", "annotations" if row["busy"] else "integrity"
        if state == "needs_review" or row["issues"] or row["integrity"] != "passed":
            return "review", "annotations" if row["issues"] else "integrity" if row["integrity"] != "passed" else "review"
        return "ready", None
    return state or "failed", row["reason"]


def usage(rows):
    # Reserve a full estimate while evidence is outstanding. Never assume a
    # missing receipt or an unsupported model made a provider request free.
    total = reserve = unknown = draws = tokens = calls = 0
    for row in rows:
        if not row["render_id"]:
            continue
        draws += 1
        total += row["paid"] or 0
        tokens += row["tokens"] or 0
        calls += row["calls"]
        state = _state(row)[0]
        # A failure before dispatch reserves its original retry slot but does
        # not constitute a missing image receipt. Count any actual VLM use.
        not_sent = (row["reason"] in ("preflight_failed", "pack_unavailable")
                    or (row["stage"] == "preparing" and state in ("failed", "cancelled")))
        incomplete = row["unknown"] or (not row["images"] and not not_sent)
        if incomplete and state not in ("queued", "running", "checking"):
            unknown += 1
        hold = incomplete or not_sent or state in ("queued", "running", "checking")
        reserve += max(row["paid"] or 0, (row["estimate"] or 0) if hold else 0)
    return dict(draws=draws, used_usd=_usd(total), reserved_usd=_usd(reserve), unpriced=unknown,
                tokens=tokens, calls=calls), reserve


def _describe(batch, rows, plan=None):
    groups = defaultdict(list)
    tasks = {}
    steps = []
    submitted = batch["state"]
    cancelled = submitted == "cancelled"
    meter, reserve = usage(rows)
    retryable = (plan and submitted in ("running", "attention", "budget") and
                 (batch["budget_nano"] is None or reserve <= batch["budget_nano"]))
    for row in rows:
        i, j = row["item"], row["step"]
        state, reason = _state(row)
        if state == "pending" and (cancelled or any(s in ("failed", "cancelled") for s in groups[i])):
            state, reason = "cancelled", "cancelled" if cancelled else "dependency"
        groups[i].append(state)
        if plan is not None:
            if row["task_id"]:
                tasks[i] = row["task_id"]
            item = plan["items"][i-1] if plan else None
            text = ""
            if item:
                text = item["prompt"] if row["kind"] == "generate" else item["edits"][j-1-bool(item["prompt"])]
            steps.append(dict(item=i, step=j, kind=row["kind"], title=item["title"] if item else "", prompt=text,
                              state=state, reason=reason, task_id=tasks.get(i),
                              case_id=row["cid"] if row["state"] in ("ready","needs_review") else None,
                              integrity=row["integrity"], can_retry=bool(retryable and row["render_id"]
                                 and state in ("failed","cancelled") and render_jobs._retryable(row))))
    finished = sum(all(x in _DONE for x in seq) for seq in groups.values())
    review = sum("review" in seq for seq in groups.values())
    failed = sum("failed" in seq or ("cancelled" in seq and not cancelled) for seq in groups.values())
    if submitted in ("running", "completed", "attention"):
        if any(s in ("queued","running","checking","pending") for seq in groups.values() for s in seq):
            submitted = "running"
        else:
            submitted = "attention" if review or failed else "completed"
    result = dict(id=batch["id"], name=batch["name"], state=submitted, reason=batch["reason"],
                  created=batch["created"], planned_draws=len(rows), max_draws=batch["max_draws"],
                  budget_usd=_usd(batch["budget_nano"]), estimated_usd=_usd(_sum([r["estimate"] for r in rows])),
                  total=len(groups), done=finished, review=review, failed=failed, **meter)
    if plan is not None:
        result.update(steps=steps, models=plan.get("models", {}), annotations=plan.get("annotations"),
                      reference_policy=plan.get("reference_policy"),
                      case_ids=[s["case_id"] for s in steps if s["case_id"]], approved_ids=[])
        if not plan and not cancelled:
            result["reason"] = "plan_unavailable"
    return result


def detail(catalog, ident):
    with catalog.job_queue.connect() as db:
        db.execute("BEGIN")
        batch = _row(db, catalog, ident)
        rows = _records(db, ident)
    try:
        plan = load_plan(catalog, batch)
    except (OSError, ValueError, RevisionConflict):
        # Keep existing results accessible and allow cancellation.
        plan = {}
    result = _describe(batch, rows, plan)
    for step in result["steps"]:
        cid = step["case_id"]
        if not cid or not (catalog.runs / "human-review" / cid).is_dir():
            continue
        try:
            vote = human_review.get_review(catalog, cid)
            step["human_review"] = "stale" if vote["stale"] else vote["status"]
            if step["human_review"] == "approved":
                result["approved_ids"].append(cid)
        except (ValueError, KeyError, OSError, RevisionConflict):
            step["human_review"] = "stale"
    return result


def list_batches(catalog):
    with catalog.job_queue.connect() as db:
        db.execute("BEGIN")
        return [_describe(row, _records(db, row["id"])) for row in db.execute(
            "SELECT * FROM batches WHERE pack=? ORDER BY created DESC LIMIT 100", (_pack(catalog),))]


def _hold(batch, rows, next_estimate):
    meter, reserve = usage(rows)
    if meter["draws"] >= batch["max_draws"]:
        return "max_draws"
    if batch["budget_nano"] is not None:
        if next_estimate is None or meter["unpriced"]:
            return "missing_price"
        if reserve + next_estimate > batch["budget_nano"]:
            return "budget_usd"
    return None


def _update(db, ident, state, reason=None):
    db.execute("UPDATE batches SET state=?,reason=?,updated=? WHERE id=?", (state, reason, time.time(), ident))


def control(catalog, data):
    ident, action = data.get("id"), data.get("action")
    fields = set(data) - {"id", "action"}
    queue = catalog.job_queue
    with queue.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = _row(db, catalog, ident)
        state = row["state"]
        if action == "limits" and fields and fields <= {"max_draws", "budget_usd"}:
            if state not in ("paused", "budget", "running"):
                raise RevisionConflict("该批次已结束。")
            limit = _limit(data.get("max_draws", row["max_draws"]))
            budget = _budget(data["budget_usd"]) if "budget_usd" in data else row["budget_nano"]
            records = _records(db, ident)
            meter, reserve = usage(records)
            if limit < meter["draws"] or (budget is not None and budget < reserve):
                raise ValueError("新额度不能低于已使用及已预留额度。")
            if budget is not None and any(r["estimate"] is None for r in records):
                raise ValueError("未定价模型无法使用金额限制。")
            db.execute("UPDATE batches SET max_draws=?,budget_nano=?,updated=? WHERE id=?",
                       (limit, budget, time.time(), ident))
        elif action == "pause" and not fields and state == "running":
            _update(db, ident, "paused")
        elif action == "resume" and not fields and state in ("paused", "budget"):
            _update(db, ident, "running")
        elif action == "cancel" and not fields and state in ("running", "paused", "budget"):
            _update(db, ident, "cancelled")
            db.execute("""UPDATE renders SET state='cancelled',cancel=1,updated=? WHERE state='queued'
                AND id IN (SELECT render_id FROM batch_steps WHERE batch_id=?)""", (time.time(), ident))
        elif action == "retry" and fields == {"item","step"} and state in ("attention","running","budget"):
            if any(type(data[k]) is not int or not 1 <= data[k] <= 100 for k in fields):
                raise ValueError("请选择需要重试的步骤。")
            old = db.execute("""SELECT r.* FROM batch_steps s JOIN renders r ON r.id=s.render_id
                WHERE s.batch_id=? AND s.item=? AND s.step=? AND r.pack=?""",
                (ident, data["item"], data["step"], row["pack"])).fetchone()
            if not old or not render_jobs._retryable(old):
                raise RevisionConflict("该步骤无法安全重试。")
            if row["budget_nano"] is not None and usage(_records(db, ident))[1] > row["budget_nano"]:
                raise RevisionConflict("剩余额度不足。")
            render_jobs.retry_in(db, old)
            _update(db, ident, "running")
        else:
            raise RevisionConflict("批次状态已变化或不支持该操作。")
    queue.events["render"].set()
    return detail(catalog, ident)


def _next(rows):
    blocked = set()
    for row in rows:
        if row["item"] in blocked:
            continue
        state = _state(row)[0]
        if state == "pending":
            return row
        if state not in _DONE:
            blocked.add(row["item"])
    return None


def attach(db, ref, render_id, pack, source):
    """Final admission check under the same write lock as INSERT INTO renders."""
    ident, i, j, original = ref
    batch = db.execute("SELECT * FROM batches WHERE id=? AND pack=?", (ident, pack)).fetchone()
    if not batch or batch["state"] != "running" or source != original:
        raise RevisionConflict("批次或原图已变化。")
    rows = _records(db, ident)
    candidate = _next(rows)
    if not candidate or (candidate["item"], candidate["step"]) != (i, j) or _hold(batch, rows, candidate["estimate"]):
        raise RevisionConflict("等待重新核对执行顺序与额度。")
    db.execute("UPDATE batch_steps SET render_id=? WHERE batch_id=? AND item=? AND step=?",
               (render_id, ident, i, j))
    _update(db, ident, "running")


def _prepare(catalog, batch, rows, candidate, plan):
    from . import tasks

    i, j = candidate["item"], candidate["step"]
    item = plan["items"][i-1]
    key = digest(f"batch/{batch['id']}/{i}/{j}".encode())
    data = {"request_id": key}
    if candidate["kind"] == "generate":
        task = tasks.create(catalog, {"request_id": key, "title": item["title"]})
        data.update(task_id=task["id"], title=item["title"], prompt=item["prompt"], aspect_ratio="16:9",
                    reference_policy="auto" if plan["reference_policy"] == "auto" else "none")
        return "/api/generations", data, None
    if j == 1:
        source = item["case_id"]
        binding = plan["bindings"][source]
        if render_jobs._binding(catalog, {"case_id": source}) != binding:
            raise ValueError("已选图像发生变化。")
    else:
        prev = next(r for r in rows if r["item"] == i and r["step"] == j-1)
        source = prev["cid"]
        binding = render_jobs._binding(catalog, {"case_id": source})
        if binding["after"] != prev["sha"]:
            raise ValueError("上一步的图像发生变化。")
    data.update(case_id=source, frame="after", instruction=item["edits"][j - 1 - bool(item["prompt"])])
    return "/api/edits/gemini", data, binding


def _hold_state(queue, batch, state, reason=None):
    # Optimistic check so a concurrent pause, resume or budget edit wins.
    with queue.connect() as db:
        db.execute("""UPDATE batches SET state=?,reason=?,updated=? WHERE id=?
            AND state='running' AND updated=?""", (state, reason, time.time(), batch["id"], batch["updated"]))


def _schedule(root, batch):
    queue, ident = root.job_queue, batch["id"]
    with queue.connect() as db:
        db.execute("BEGIN")
        rows = _records(db, ident)
    if any(r["state"] in ("running", "queued") for r in rows):
        return False
    # Allow the annotation lanes to overlap independent rows. With a dollar
    # cap, settle the previous receipts before admitting the next draw.
    checking = sum(_state(r)[0] == "checking" for r in rows)
    if checking >= (1 if batch["budget_nano"] is not None else 3):
        return False
    candidate = _next(rows)
    if not candidate:
        if not checking:
            _hold_state(queue, batch, _describe(batch, rows)["state"])
        return False
    reason = _hold(batch, rows, candidate["estimate"])
    if reason:
        _hold_state(queue, batch, "budget", reason)
        return False
    try:
        catalog = root.select_pack(batch["pack"])
        plan = load_plan(catalog, batch)
    except (OSError, KeyError, ValueError, RevisionConflict):
        _hold_state(queue, batch, "paused", "plan_unavailable")
        return False
    reason = _settings_changed(plan, candidate["kind"])
    if reason:
        _hold_state(queue, batch, "paused", reason)
        return False
    try:
        route, payload, binding = _prepare(catalog, batch, rows, candidate, plan)
        ref = (ident, candidate["item"], candidate["step"], binding)
        render_jobs.submit(catalog, route, payload, batch_step=ref)
        return True
    except RevisionConflict:
        # Admission lost a race. A new pass will re-read the state and limits.
        with queue.connect() as db:
            if db.execute("SELECT 1 FROM batches WHERE id=? AND updated=?", (ident,batch["updated"])).fetchone():
                _hold_state(queue, batch, "paused", "source_changed")
    except (ValueError, KeyError, FileNotFoundError):
        with queue.connect() as db:
            db.execute("""UPDATE batch_steps SET error='source_unavailable' WHERE batch_id=? AND item=?
                AND step=? AND render_id IS NULL""", (ident, candidate["item"], candidate["step"]))
    except OSError:
        _hold_state(queue, batch, "paused", "storage_unavailable")
    return False


def schedule(root):
    """Called only by the existing render lane owner, never by an HTTP read."""
    from . import agent_settings
    with root.job_queue.connect() as db:
        active = db.execute("""SELECT * FROM batches WHERE state='running'
            AND NOT EXISTS(SELECT 1 FROM paused WHERE lane='render') ORDER BY updated,id""").fetchall()
    for batch in active:
        with agent_settings.runtime_snapshot():
            if _schedule(root, batch):
                return True
    return False


def linked(queue, *, render_id=None, job=None):
    with queue.connect() as db:
        if render_id:
            return db.execute("SELECT batch_id FROM batch_steps WHERE render_id=?", (render_id,)).fetchone()
        found = db.execute("""SELECT s.render_id FROM renders r JOIN batch_steps s ON r.id=s.render_id
            WHERE r.pack=? AND r.cid=? AND r.sha=? LIMIT 1""", (job.pack, job.cid, job.sha)).fetchone()
        return found[0] if found else None


def check_dispatch(catalog, batch_id, render_id):
    """A paused render may outlive an edit to the configured provider."""
    queue = catalog.job_queue
    with queue.connect() as db:
        batch = _row(db, catalog, batch_id)
        step = db.execute("SELECT kind FROM batch_steps WHERE batch_id=? AND render_id=?",
                          (batch_id, render_id)).fetchone()
    if batch["state"] != "running":
        return False
    try:
        plan = load_plan(catalog, batch)
        reason = _settings_changed(plan, step["kind"]) if step else "plan_unavailable"
        if not reason:
            return True
    except (ValueError, OSError, RevisionConflict):
        reason = "plan_unavailable"
    _hold_state(queue, batch, "paused", reason)
    return False
