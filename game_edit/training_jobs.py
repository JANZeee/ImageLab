"""Durable, volume-level training exports. No model inference or browser session required."""
import hashlib
import json
import logging
import re
import threading
import time
from zipfile import ZipFile, BadZipFile

from . import resource_scheduler, split_registry, training_export as export
from .catalog import RevisionConflict
from .layout import _render_lock
from .workflow import write_json
from .workspace_lock import workspace_lock

LOG = logging.getLogger(__name__)
ACTIVE = {"queued", "running"}
ID = re.compile("[0-9a-f]{64}")


class _Stop(Exception):
    pass


def _folder(catalog, job_id):
    if not isinstance(job_id, str) or not ID.fullmatch(job_id):
        raise ValueError("无效的导出编号。")
    return catalog.runs / "training-exports" / job_id


def _state(folder):
    return json.loads((folder / "status.json").read_bytes())


def _save(folder, row, **changes):
    row.update(changes, updated=time.time())
    write_json(folder / "status.json", row)
    return dict(row)


def _public(folder, state):
    row = dict(state)
    if state["state"] in ACTIVE and (folder / "cancel").exists():
        row["state"] = "cancelling"
    return row


def submit(catalog, params):
    export._selection(catalog, params, True)
    key = params.get("preflight_id")
    folder = _folder(catalog, key)
    folder.mkdir(parents=True, exist_ok=True)
    with _render_lock(folder / "control.lock", "导出状态正在变化，请稍后重试。"):
        previous = _state(folder) if (folder / "status.json").exists() else None
        if previous:
            if previous["state"] in ACTIVE:
                return _public(folder, previous)
            if previous["state"] == "ready":
                # Keep previously published files available even when a client
                # replays an expired token or submits a different selection.
                export.checked_plan(catalog, params)
                return previous
        write_json(folder / "selection.json", params)
        (folder / "cancel").unlink(missing_ok=True)
        row = {"id": key, "purpose": params["purpose"], "state": "queued",
               "done": 0, "total": 0, "stage": "pending"}
        if previous and previous.get("parts"):
            row["parts"] = previous["parts"]
        return _save(folder, row)


def status(catalog, job_id):
    folder = _folder(catalog, job_id)
    return _public(folder, _state(folder))


def recent(catalog, limit=8):
    base = catalog.runs / "training-exports"
    rows = []
    if base.is_dir():
        files = [p for p in base.glob("*/status.json") if ID.fullmatch(p.parent.name)]
        for path in sorted(files, key=lambda p: p.stat().st_mtime_ns, reverse=True)[:limit]:
            try:
                rows.append(status(catalog, path.parent.name))
            except (KeyError, ValueError, OSError, TypeError):
                continue
    return rows


def releases(catalog):
    history = split_registry.history(catalog)
    for release in history:
        try:
            job = status(catalog, release["preflight_id"])
            if job["state"] == "ready" and job["release"]["revision"] == release["revision"]:
                release["parts"] = job["parts"]
        except (KeyError, ValueError, OSError, TypeError):
            # Legacy synchronous releases have a manifest but no managed files.
            continue
    return {"history": history, "jobs": recent(catalog)}


def control(catalog, data):
    if set(data) != {"id", "action"} or data["action"] not in ("cancel", "retry"):
        raise ValueError("无效的导出操作。")
    folder = _folder(catalog, data["id"])
    if not folder.is_dir():
        raise KeyError(data["id"])
    with _render_lock(folder / "control.lock", "导出正在完成，请刷新。"):
        state = _state(folder)
        if data["action"] == "cancel" and state["state"] in ACTIVE:
            if state["state"] == "queued":
                return _save(folder, state, state="cancelled")
            (folder / "cancel").touch()
            return _public(folder, state)
        if data["action"] == "retry" and state["state"] in {"cancelled", "failed"}:
            (folder / "cancel").unlink(missing_ok=True)
            return _save(folder, state, state="queued", stage="pending", error=None)
        raise RevisionConflict("导出状态已更新，请刷新。")


def _volume(folder, number, expected, catalog, checkpoint, saved_sha=None):
    """A complete volume must match the plan and pass actual pixel/label readback on resume."""
    target = folder / f"{number}.zip"
    temp = target.with_suffix(".partial")
    valid = False
    sha = None
    if target.is_file():
        try:
            with target.open("rb") as stream:
                sha = hashlib.file_digest(stream, "sha256").hexdigest()
            if saved_sha and sha != saved_sha:
                raise ValueError("分卷文件摘要已变化。")
            with ZipFile(target) as z:
                valid = json.loads(z.read("manifest.json")) == expected
            if valid:
                export.verify_archive(target)
        except (KeyError, ValueError, OSError, BadZipFile, RuntimeError):
            valid = False
    if not valid:
        try:
            export.write_volume(catalog, temp, expected, checkpoint)
            export.verify_archive(temp)
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
        with target.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"number": number, "size": target.stat().st_size, "sha256": sha,
            "samples": len(expected["samples"]), "reused": valid}


def _process(catalog, folder, stop):
    """Called only under the workspace export lane lock. A dead writer leaves resumable files."""
    with _render_lock(folder / "control.lock"):
        state = _state(folder)
        if state["state"] not in ACTIVE:
            return
        _save(folder, state, state="running", stage="checking", done=0)
    cancel = folder / "cancel"

    def stopping():
        return stop.is_set() or cancel.exists()

    def checkpoint():
        if stopping():
            raise _Stop()

    def waiting(reason):
        _save(folder, state, stage=reason)

    try:
        params = json.loads((folder / "selection.json").read_bytes())
        if params["preflight_id"] != folder.name:
            raise ValueError("导出编号与预检记录不一致。")
        root = (catalog.root_catalog or catalog).runs
        with resource_scheduler.reserve(root, "training_export", stop=stopping, on_wait=waiting) as admitted:
            if not admitted:
                raise _Stop()
            checkpoint()
            report, samples = export.checked_plan(catalog, params, checkpoint)
            parts = []
            stamps = {p["number"]:p for p in state.get("parts", [])}
            _save(folder, state, stage="packing", total=len(report["volumes"]))
            for spec in report["volumes"]:
                checkpoint()
                n = spec["number"]
                disk = resource_scheduler.disk_snapshot(root)
                if disk["disk_available_mb"] is None:
                    raise ValueError("无法读取剩余磁盘空间，请检查工作目录。")
                if ((disk["disk_available_mb"] - disk["disk_reserve_mb"]) * 1024**2
                        < spec["asset_bytes"] + 1024**2):
                    raise ValueError("分卷空间不足，请释放磁盘空间后重试。")
                manifest = export.volume_manifest(report, samples, n)
                saved_sha = stamps.get(n, {}).get("sha256")
                part = _volume(folder, n, manifest, catalog, checkpoint, saved_sha)
                parts.append(part)
                stamps[n] = part
                _save(folder, state, done=n, parts=list(stamps.values()))
            # Re-evaluate after lengthy packing. A changed vote, map or input invalidates the whole release.
            _save(folder, state, stage="verifying")
            current, _ = export.checked_plan(catalog, params, checkpoint)
            if current["registry"] != report["registry"]:
                raise RevisionConflict("打包期间已发布其他版本，请重新预检。")
            with _render_lock(folder / "control.lock"):
                checkpoint()
                release = split_registry.publish(catalog, samples, report)
                _save(folder, state, state="ready", stage="verified", parts=parts, release=release)
    except _Stop:
        _save(folder, state, state="cancelled" if cancel.exists() else "queued", stage="pending")
    except RevisionConflict:
        _save(folder, state, state="stale", error="样本或划分已变化，请重新预检。")
    except Exception as exc:
        LOG.warning("Training export %s failed (%s)", folder.name[:12], type(exc).__name__)
        msg = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError) else "导出未完成，请检查磁盘与样本后重试。"
        _save(folder, state, state="failed", error=msg)


def _candidates(root):
    paths = [*root.runs.glob("training-exports/*/status.json"),
             *root.runs.glob("packs/*/training-exports/*/status.json")]
    for path in sorted(paths, key=lambda p: p.stat().st_mtime_ns):
        folder = path.parent
        if not ID.fullmatch(folder.name):
            continue
        try:
            if _state(folder)["state"] not in ACTIVE:
                continue
            pack = path.relative_to(root.runs).parts
            catalog = root.select_pack(pack[1]) if pack[0] == "packs" else root
            yield catalog, folder
        except (ValueError, OSError, KeyError, TypeError):
            continue


def start_worker(root):
    stop = threading.Event()

    def run():
        gate = root.runs / "worker-locks" / "training-export.lock"
        gate.parent.mkdir(exist_ok=True, parents=True)
        while not stop.is_set():
            try:
                with workspace_lock(root.runs, exclusive=False), _render_lock(gate):
                    for catalog, folder in _candidates(root):
                        if stop.is_set():
                            return
                        _process(catalog, folder, stop)
            except RevisionConflict:
                pass
            except Exception as exc:
                LOG.warning("Export queue unavailable (%s)", type(exc).__name__)
            stop.wait(1)

    threading.Thread(name="training-export", target=run, daemon=True).start()
    return stop


def download(catalog, job_id, number):
    """Open the verified file and stream that very handle, without building a second ZIP in RAM."""
    folder = _folder(catalog, job_id)
    state = _state(folder)
    if state["state"] != "ready" or not 1 <= number <= len(state["parts"]):
        raise KeyError(number)
    expected = state["parts"][number - 1]
    stream = None
    try:
        stream = (folder / f"{number}.zip").open("rb")
        if (stream.seek(0, 2) != expected["size"] or stream.seek(0) != 0 or
                hashlib.file_digest(stream, "sha256").hexdigest() != expected["sha256"]):
            raise RevisionConflict("导出文件已损坏，请重新校验。")
        stream.seek(0)
        name = f"training-{state['purpose']}-{job_id[:12]}-{number:03d}.zip"
        return stream, expected["size"], name
    except (OSError, RevisionConflict) as exc:
        if stream is not None:
            stream.close()
        with _render_lock(folder / "control.lock"):
            if _state(folder) == state:
                _save(folder, state, state="failed", error="分卷缺失或校验失败，请重试以重新打包。")
        raise RevisionConflict("分卷校验未通过，请在任务中心重试。") from exc
    except BaseException:
        if stream is not None:
            stream.close()
        raise
