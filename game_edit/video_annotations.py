"""On-demand, profile-scoped analysis for an immutable generated video."""
import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from weakref import WeakValueDictionary
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
from PIL import Image

from . import (
    harness_policy,
    model_compat,
    people_detector,
    perception_models,
    resource_scheduler,
    video_frames,
    video_labels,
    video_mask_repair,
    video_preview,
    video_text_review,
)
from .catalog import RevisionConflict, digest
from .layout import _render_lock
from .video_frames import FEATURES
from .workflow import write_json

_PENDING = {}  # Insertion order is the FIFO. A single daemon drains it, then exits.
_SERVERS = WeakValueDictionary()
_RUNNING = {}
_STATE = threading.Lock()
LOG = logging.getLogger(__name__)
FILES = ("preview.mp4", "annotations.zip")
ACTIVE = ("queued", "analyzing", "exporting")
_SELECTION = "analysis-selection.json"
_CANCEL = "cancel.pending"


def normalize(features):
    if (not isinstance(features, list) or not features or len(features) > len(FEATURES)
            or any(name not in FEATURES for name in features) or len(set(features)) != len(features)):
        raise ValueError("请至少选择一种有效的视频分析内容。")
    return [name for name in FEATURES if name in features]


def output_dir(folder, sha, features):
    """Keep full v1 outputs at their existing paths. Never overwrite a different selection."""
    selected = normalize(list(features))
    if selected == list(FEATURES):
        return folder
    if not sha or not sha.isalnum():
        raise ValueError("无效的视频摘要。")
    return folder / "analysis-v2" / sha / "-".join(selected)


def read_receipt(path):
    """An atomic receipt replacement can briefly deny reads on Windows."""
    for attempt in range(5):
        try:
            return json.loads(path.read_bytes())
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(.005 * 2**attempt)


def _selection(folder, sha):
    path = folder / _SELECTION
    if path.is_file():
        item = read_receipt(path)
        if item["video_sha256"] == sha:
            return normalize(item["features"]), [normalize(v) for v in item.get("cached_features", [])]
    return list(FEATURES), []


def attempt(folder, sha, features, *, selection=None):
    """Read the active selection, with a deterministic token for older workspaces."""
    if selection is None:
        selection = read_receipt(folder / _SELECTION)
    if selection["video_sha256"] != sha or normalize(selection["features"]) != features:
        raise RevisionConflict("已选择其他视频或分析内容，请刷新后重试。")
    return digest(json.dumps([str(folder.resolve()), sha, features, selection.get("attempt")]).encode())[:32]


def _save(folder, sha, status, **values):
    record = dict(status=status, video_sha256=sha, updated_at=datetime.now(UTC).isoformat(), **values)
    write_json(folder / "annotations.json", record)
    with _STATE:
        if folder in _RUNNING:
            _RUNNING[folder] = record


def status(folder, sha):
    try:
        selected, cached = _selection(folder, sha)
        dest = output_dir(folder, sha, selected)
        record = _status(folder, dest, sha)
        if record["status"] == "idle":
            return record
        if "features" in record and normalize(record["features"]) != selected:
            return {"status": "interrupted", "features": selected, "cached_features": cached}
        if record["status"] in (*ACTIVE, "interrupted") and (dest / _CANCEL).is_file():
            try:
                with _render_lock(folder / "annotations.lock"):
                    record = {**record, "status": "cancelled"}
            except RevisionConflict:
                record = {**record, "status": "cancelling"}
        return {**record, "features": selected, "cached_features": cached}
    except (OSError, ValueError, KeyError, TypeError):
        return {"status": "interrupted"}


def _status(folder, dest, sha):
    # Poll in-memory state in the originating process. In particular, Windows
    # sharing violations during a receipt replacement are not interrupted jobs.
    with _STATE:
        current = _RUNNING.get(dest)
        if current and current["video_sha256"] == sha:
            return current.copy()
    path = dest / "annotations.json"
    if not path.exists():
        return {"status": "idle"}
    try:
        info = read_receipt(path)
        if info["video_sha256"] != sha:
            return {"status": "idle"}
        if info["status"] in ACTIVE:
            with _STATE:
                if dest in _PENDING:
                    return {**info, "status": "queued"}
            # A peer's queued request may be waiting for the workspace slot.
            # A receipt alone cannot prove liveness if writing a failure failed.
            try:
                if info["status"] == "queued" and (folder / _SELECTION).is_file():
                    with _render_lock(_workspace(folder) / "video-analysis.lock"):
                        pass
                with _render_lock(folder / "annotations.lock"):
                    info = read_receipt(path)
                    if info["status"] in ACTIVE:
                        return {"status": "interrupted"}
            except RevisionConflict:
                pass
        if info["status"] == "ready" and any((dest / name).stat().st_size != info["sizes"][name]
                                              for name in FILES):
            return {"status": "interrupted"}
        return info
    except (OSError, ValueError, KeyError, TypeError):
        return {"status": "interrupted"}


def _png(image):
    out = BytesIO()
    image.save(out, format="PNG", compress_level=1)
    return out.getvalue()


def _archive_frame(archive, row, image, depth, sem, inst):
    prefix = f"frames/{row['index']:04d}/"
    if depth is not None:
        buf = BytesIO()
        np.save(buf, depth, allow_pickle=False)
        archive.writestr(prefix+"depth.npy", buf.getvalue(), compress_type=ZIP_DEFLATED, compresslevel=1)
    archive.writestr(prefix+"rgb.png", _png(image))
    if sem is not None:
        archive.writestr(prefix+"semantic.png", _png(Image.fromarray(sem)))
        archive.writestr(prefix+"instances.png", _png(Image.fromarray(inst)))
    archive.writestr(prefix+"labels.json", json.dumps(row, ensure_ascii=False, indent=2))


def export(src, work, target, sha, meta, progress):
    import imageio_ffmpeg as ff
    rows, scale = video_labels.collect(work, meta)
    features = meta.get("features", list(FEATURES))
    summary = {**meta, "features": features}
    models = meta.get("local_models", {})
    enhanced = harness_policy.enabled()
    repair = (video_mask_repair.MaskRepair(rows, lambda j: video_labels.maps_for(work, meta, j)[2])
              if enhanced and "people" in features
              and "segmentation" in features else None)
    colors = None
    manifest = {"schema": "imagelab.video.v1" if features == list(FEATURES) else "imagelab.video.v2",
                    "video_sha256": sha, "coordinates": "xyxy half-open in original RGB pixels, top-left origin",
                    "frames_path": "frames/{zero_based_index:04d}/", "timebase": "constant fps, time_s = index / fps",
                    "images": "rgb.png (SHA-256 of decoded RGB24 pixels in labels.json)",
                    "notes": ["Model estimates include visible UI and can contain errors."]}
    if "depth" in features:
        manifest["depth"] = {"file": "depth.npy", "units": "relative inverse depth, float32, larger is closer",
                                 "display_range": scale,
                                 "model": models.get("depth", {}).get("name", perception_models.DEPTH[0])}
    if "segmentation" in features:
        colors = video_preview.palette()
        labels = json.loads((work / "classes.json").read_bytes())
        manifest["segmentation"] = {"model": models.get("segmentation", {}).get("name", perception_models.PANOPTIC[0]),
                                        "void": 0, "classes": labels,
                                        "recipe": rows[0].get("segment_recipe"),
                                        "semantic": "semantic.png", "instances": "instances.png, frame-local IDs",
                                        "palette": {k: colors[int(k)].tolist() for k in labels}}
    if "people" in features:
        summary["tracks"] = len({p["track_id"] for r in rows for p in r["people"]})
        manifest["detection"] = models.get("people", {}).get("name", people_detector.DETECTOR_NAME)
        manifest["notes"].append("Track IDs represent overlap matches across frames.")
    if "ocr" in features:
        if enhanced:
            manifest["ocr_temporal"] = video_text_review.review(rows, src, (meta["width"], meta["height"]))
        scans = [r.get("ocr_scan") for r in rows]
        if any(scans):
            manifest["ocr_scans"] = {mode: scans.count(mode) for mode in ("full", "regions", "fallback")}
        for row in rows:
            row.pop("ocr_regions", None)  # proposals are job state, never export them as annotations
        summary.update(ocr=sum(len(r["ocr"]) for r in rows),
                       ocr_frames=sum(bool(r["ocr"]) for r in rows),
                       ocr_missing=sum(not r["ocr_available"] for r in rows))
        engines = {r.get("ocr_engine") for r in rows if r.get("ocr_engine")}
        manifest["ocr_engine"] = " / ".join(sorted(engines)) or "unavailable"
        manifest["ocr_recipe"] = rows[0].get("ocr_recipe")
        manifest["notes"].append("OCR uses current-frame evidence and nearby observations. Review lists hold uncertain candidates.")
    preview = target / FILES[0]
    recovered = 0
    with ZipFile(target / FILES[1], "w", allowZip64=True) as out:
        out.write(src, "clip.mp4")
        size = (meta["width"], meta["height"])
        with video_preview.decode(src, size) as frames, \
                video_preview.encoder(src, preview, meta["fps"], video_preview.size_for(features)) as pipe:
            for row, raw in zip(rows, frames, strict=True):
                if digest(raw) != row["rgb_sha256"]:
                    raise ValueError("Frame changed between passes")
                rgb = Image.frombytes("RGB", size, raw)
                depth, sem, inst = video_labels.maps_for(work, meta, row["index"])
                if "people" in features:
                    video_labels.recover_gaps(rows, row["index"], rgb)
                if repair:
                    recovered += repair.apply(row, rgb, sem, inst, depth)
                _archive_frame(out, row, rgb, depth, sem, inst)
                page = video_preview.draw(rgb, row, depth, sem, scale, colors, len(rows))
                pipe.write(page.tobytes())
                progress(row["index"]+1, len(rows))
        count, _ = ff.count_frames_and_secs(str(preview))
        if count != len(rows):
            raise ValueError("Preview frame count mismatch")
        if "people" in features:
            summary["people"] = sum(len(r["people"]) for r in rows)
        if repair:
            manifest["segmentation"]["temporal"] = {"recipe": video_mask_repair.RECIPE, "recovered": recovered}
            manifest["notes"].append("Temporal masks fill void pixels only. Their scores measure support, not detector confidence.")
            if any(p.get("review_recommended") for r in rows for p in r.get("people", ())):
                manifest["notes"].append(
                    "Review two-anchor contrast masks and temporal_contrast boxes. "
                    "They cover visible evidence during short gaps and may be partial.")
        manifest.update(summary)
        out.write(preview, FILES[0])
        out.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return summary


class _Paused(Exception):
    """The last frame is durable and can be resumed by the next worker."""


class _Cancelled(Exception):
    """Frame checkpoints stay available for an explicit retry, not auto recovery."""


@contextmanager
def _publishing(folder, dest):
    # Serialize a late cancel with the final pair of file replacements, never
    # with an inference. If cancellation wins, no previous export is replaced.
    with ExitStack() as locks:
        for attempt_no in range(50):
            if (dest / _CANCEL).exists():
                raise _Cancelled
            try:
                locks.enter_context(_render_lock(folder / "analysis-control.lock"))
                break
            except RevisionConflict:
                if attempt_no == 49:
                    raise OSError("Analysis publication busy") from None
                time.sleep(.01)
        if (dest / _CANCEL).exists():
            raise _Cancelled
        yield


@model_compat.pinned()
def _process(folder, sha, features, stop=None):
    src = folder / "clip.mp4"
    with src.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha:
            raise ValueError("Source video changed")
    dest = output_dir(folder, sha, features)
    work = dest / "features-v1" / sha

    def progress(stage):
        def checkpoint(n, total):
            _save(dest, sha, stage, features=features, done=n, total=total)
            if (dest / _CANCEL).exists():
                raise _Cancelled
            if stop is not None and stop.is_set():
                raise _Paused
        return checkpoint

    progress("analyzing")(0, 0)
    meta = video_frames.analyze(src, work, progress("analyzing"), features)
    progress("exporting")(0, meta["frames"])
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        staging = Path(tmp)
        summary = export(src, work, staging, sha, meta, progress("exporting"))
        sizes = {name: (staging / name).stat().st_size for name in FILES}
        # Keep a retry's previous pair intact if either file is open on Windows.
        with _publishing(folder, dest):
            backups = {}
            try:
                for name in FILES:
                    if (dest / name).exists():
                        backup = staging / ("old-" + name)
                        os.replace(dest / name, backup)
                        backups[name] = backup
                    os.replace(staging / name, dest / name)
                _save(dest, sha, "ready", **summary, sizes=sizes)
            except OSError:
                for name, backup in backups.items():
                    os.replace(backup, dest / name)
                raise
    if summary.get("ocr_missing"):
        # Keep checkpoints so retrying missing OCR never reruns dense models.
        return
    # Retain checkpoints on failure, but don't double storage for finished clips.
    for i in range(meta["frames"]):
        for suffix in (".npz", ".json"):
            try:
                (work / f"{i:04d}{suffix}").unlink(missing_ok=True)
            except OSError:
                pass


class _Ticket(threading.Event):
    """Retain the per-request join/is_alive interface without spawning a thread."""

    def join(self, timeout=None):
        self.wait(timeout)

    def is_alive(self):
        return not self.is_set()


def _workspace(folder):
    if folder.parent.name != "videos":  # Standalone analysis outside the workbench.
        return folder
    runs = folder.parent.parent
    return runs.parent.parent if runs.parent.name == "packs" else runs


def _pending_profile(folder, sha):
    # Never use _selection's legacy all-features default to infer consent.
    selection = read_receipt(folder / _SELECTION)
    if selection["video_sha256"] != sha:
        return
    features = normalize(selection["features"])
    dest = output_dir(folder, sha, features)
    if (dest / _CANCEL).exists():
        return
    record = read_receipt(dest / "annotations.json")
    if (record["video_sha256"] == sha and record["status"] in ACTIVE
            and normalize(record["features"]) == features):
        return features


def _finish(dest, sha, features, state, **values):
    try:
        previous = read_receipt(dest / "annotations.json")
        if previous.get("video_sha256") == sha:
            values.update({key: previous[key] for key in ("done", "total") if key in previous})
            values["stage"] = previous["status"]
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    _save(dest, sha, state, features=features, **values)


def _failure(dest, sha, features, prior, error):
    if prior.get("status") == "ready":
        # A failed OCR retry must not invalidate earlier, usable results.
        write_json(dest / "annotations.json", prior)
    else:
        _finish(dest, sha, features, "failed", reason=type(error).__name__)


def _execute(folder, sha, features, prior, stop):
    dest = output_dir(folder, sha, features)
    cancelled = dest / _CANCEL

    def stopped():
        return stop.is_set() or cancelled.exists()

    def waiting(reason):
        _save(dest, sha, "queued", features=features, reason=reason)

    while not stopped():
        try:
            with _render_lock(_workspace(folder) / "video-analysis.lock"), \
                    _render_lock(folder / "annotations.lock"):
                # A second server may have finished this profile while we waited.
                if stop.is_set() or _pending_profile(folder, sha) != features:
                    return
                with _STATE:
                    _RUNNING[dest] = {"status": "queued", "video_sha256": sha, "features": features}
                try:
                    with resource_scheduler.reserve(_workspace(folder), "video_analysis",
                                                    stop=stopped, on_wait=waiting) as acquired:
                        if cancelled.exists():
                            raise _Cancelled
                        if acquired and not stop.is_set():
                            _process(folder, sha, features, stop)
                except _Cancelled:
                    _finish(dest, sha, features, "cancelled")
                except _Paused:
                    return
                except Exception as exc:  # noqa: BLE001 - retain the previous result on any model failure
                    if not stop.is_set():
                        try:
                            if cancelled.exists():
                                _finish(dest, sha, features, "cancelled")
                            else:
                                _failure(dest, sha, features, prior, exc)
                        except OSError as error:
                            # Dispatch retries must never replay completed inference.
                            raise RuntimeError("Cannot publish analysis failure") from error
                finally:
                    with _STATE:
                        _RUNNING.pop(dest, None)
                return
        except RevisionConflict:
            stop.wait(.25)


def _run_job(folder, sha, features, prior, stop):
    for delay in (.05, .15, 0):
        try:
            return _execute(folder, sha, features, prior, stop)
        except OSError as exc:
            if stop.wait(delay):
                return
            if not delay:
                # Recheck under the video lock. A peer may have taken over.
                with _render_lock(folder / "annotations.lock"):
                    if not stop.is_set() and _pending_profile(folder, sha) == features:
                        _failure(output_dir(folder, sha, features), sha, features, prior, exc)


def _drain():
    while True:
        with _STATE:
            dest = next(iter(_PENDING))
            job, ticket = _PENDING[dest]
        try:
            _run_job(*job)
        except Exception as exc:  # noqa: BLE001 - release each waiter before running the next clip
            LOG.warning("Video analysis unavailable (%s)", type(exc).__name__)
        with _STATE:
            del _PENDING[dest]
            ticket.set()
            if not _PENDING:
                return


def _schedule(folder, sha, features, prior):
    dest = output_dir(folder, sha, features)
    with _STATE:
        if dest not in _PENDING:
            stop = _SERVERS.get(_workspace(folder)) or threading.Event()
            _PENDING[dest] = (folder, sha, features, prior, stop), _Ticket()
            if len(_PENDING) == 1:
                threading.Thread(target=_drain, name="video-analysis", daemon=True).start()
        return _PENDING[dest][1]


def cancel(folder, sha, features, expected_attempt):
    """Persist cancellation across processes even if the current worker exits."""
    dest = output_dir(folder, sha, features)
    with _render_lock(folder / "analysis-control.lock", "视频分析正在发布，请刷新后重试。"):
        if attempt(folder, sha, features) != expected_attempt:
            raise RevisionConflict("视频分析任务已更新，请刷新后重试。")
        current = read_receipt(dest / "annotations.json")
        if (current["status"] not in ACTIVE or current["video_sha256"] != sha
                or normalize(current["features"]) != features):
            raise RevisionConflict("当前视频分析无法取消。")
        (dest / _CANCEL).touch()
        try:
            with _render_lock(folder / "annotations.lock"):
                _finish(dest, sha, features, "cancelled")
                with _STATE:
                    # The FIFO head may already be waiting for the workspace
                    # lock. Its owner releases the ticket on observing the flag.
                    if dest in _PENDING and next(iter(_PENDING)) != dest:
                        _, ticket = _PENDING.pop(dest)
                        ticket.set()
        except RevisionConflict:
            pass  # The worker checkpoints the frame and publishes cancellation.


def enqueue(folder, sha, features=FEATURES, *, expected_attempt=None):
    selected = normalize(list(features))
    dest = output_dir(folder, sha, selected)
    finished = _Ticket()
    finished.set()
    if (dest / _CANCEL).exists():
        with _STATE:
            old = _PENDING.get(dest)
        if old and not old[1].wait(.4):
            raise RevisionConflict("上一次分析正在停止，请稍后重试。")
    try:
        with _render_lock(folder / "annotations.lock"), _render_lock(folder / "analysis-control.lock"):
            if expected_attempt is not None:
                if attempt(folder, sha, selected) != expected_attempt:
                    raise RevisionConflict("视频分析任务已更新，请刷新后重试。")
                current = _status(folder, dest, sha)
                # This thread owns annotations.lock now, so a leftover ACTIVE
                # receipt may belong to an interrupted process.
                if (current["status"] not in ("failed", "cancelled", "interrupted", *ACTIVE)
                        and not (current["status"] == "ready" and current.get("ocr_missing"))):
                    raise RevisionConflict("当前视频分析无需重试。")
            with _STATE:
                if dest in _PENDING:
                    return _PENDING[dest][1]
            dest.mkdir(exist_ok=True, parents=True)
            try:
                previous, cached = _selection(folder, sha)
            except (ValueError, TypeError, KeyError):
                # An explicit request can repair a damaged profile index.
                previous, cached = list(FEATURES), []
            if previous != selected and _status(folder, output_dir(folder, sha, previous), sha)["status"] == "queued":
                raise RevisionConflict("视频正在分析，请等待当前任务完成。")
            # Activating an older ready profile takes no inference.
            cached = [v for v in cached if v != selected and _complete(output_dir(folder, sha, v), sha)]
            if previous != selected and previous not in cached and _complete(output_dir(folder, sha, previous), sha):
                cached.append(previous)
            selection = {"video_sha256": sha, "features": selected, "cached_features": cached,
                         "attempt": uuid4().hex}
            prior = _status(folder, dest, sha)
            if (prior["status"] == "ready" and (not prior.get("ocr_missing") or previous != selected)
                    and prior.get("local_models", {}) == video_frames.local_models(selected)):
                write_json(folder / _SELECTION, selection)
                return finished
            (dest / _CANCEL).unlink(missing_ok=True)
            _save(dest, sha, "queued", features=selected)
            write_json(folder / _SELECTION, selection)
    except RevisionConflict:
        if expected_attempt is not None:
            raise
        with _STATE:
            if dest in _PENDING:
                return _PENDING[dest][1]
        current = status(folder, sha)
        if current["status"] in ACTIVE and current.get("features") == selected:
            return finished
        raise
    return _schedule(folder, sha, selected, prior)


def start_worker(root):
    """Recover only interrupted, explicitly selected analyses on server startup."""
    stop = threading.Event()
    with _STATE:
        previous = _SERVERS.get(root.runs)
        retiring = [ticket for dest, (_, ticket) in _PENDING.items()
                    if previous and previous.is_set() and dest.is_relative_to(root.runs)]
        _SERVERS[root.runs] = stop

    def recover():
        # An in-process restart can overlap the previous queue's shutdown.
        for ticket in retiring:
            ticket.wait()
        for pattern in ("videos/task-*/", "packs/*/videos/task-*/"):
            for path in sorted(root.runs.glob(pattern + _SELECTION)):
                if stop.is_set():
                    return
                folder = path.parent
                try:
                    video = read_receipt(folder / "video.json")
                    if (video["status"] != "ready" or not (folder / "clip.mp4").is_file()
                            or not folder.resolve().is_relative_to(root.runs.resolve())):
                        continue
                    sha = video["sha256"]
                    features = _pending_profile(folder, sha)
                    if features:
                        _schedule(folder, sha, features, {})
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    continue  # Missing, malformed, or stale receipts cannot authorize analysis.

    threading.Thread(target=recover, name="video-analysis-recovery", daemon=True).start()
    return stop


def _complete(folder, sha):
    try:
        info = read_receipt(folder / "annotations.json")
        return (info.get("status") == "ready" and info.get("video_sha256") == sha
                and all((folder / k).stat().st_size == info["sizes"][k] for k in FILES))
    except (OSError, ValueError, KeyError, TypeError):
        return False
