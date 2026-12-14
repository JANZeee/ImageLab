"""On-demand, profile-scoped analysis for an immutable generated video."""
import hashlib
import json
import os
import tempfile
import threading
import time
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
from PIL import Image

from . import people_detector, perception_models, video_frames, video_labels, video_preview
from .catalog import RevisionConflict, digest
from .layout import _render_lock
from .video_frames import FEATURES
from .workflow import write_json

_CPU = threading.Lock()
_RUNNING = {}
_STATE = threading.Lock()
FILES = ("preview.mp4", "annotations.zip")
ACTIVE = ("queued", "analyzing", "exporting")
_SELECTION = "analysis-selection.json"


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
            # The worker owns this lock while queued and during inference. The
            # OS releases it on shutdown even if no final status was written.
            try:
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
    colors = None
    manifest = dict(schema="imagelab.video.v1" if features == list(FEATURES) else "imagelab.video.v2",
                    video_sha256=sha, coordinates="xyxy half-open in original RGB pixels, top-left origin",
                    frames_path="frames/{zero_based_index:04d}/", timebase="constant fps, time_s = index / fps",
                    images="rgb.png (SHA-256 of decoded RGB24 pixels in labels.json)",
                    notes=["Model estimates include visible UI and can contain errors."])
    if "depth" in features:
        manifest["depth"] = dict(file="depth.npy", units="relative inverse depth, float32, larger is closer",
                                 display_range=scale, model=perception_models.DEPTH[0])
    if "segmentation" in features:
        colors = video_preview.palette()
        labels = json.loads((work / "classes.json").read_bytes())
        manifest["segmentation"] = dict(model=perception_models.PANOPTIC[0], void=0, classes=labels,
                                        semantic="semantic.png", instances="instances.png, frame-local IDs",
                                        palette={k: colors[int(k)].tolist() for k in labels})
    if "people" in features:
        summary["tracks"] = len({p["track_id"] for r in rows for p in r["people"]})
        manifest["detection"] = people_detector.DETECTOR_NAME
        manifest["notes"].append("Track IDs represent overlap matches across frames.")
    if "ocr" in features:
        summary.update(ocr=sum(len(r["ocr"]) for r in rows),
                       ocr_frames=sum(bool(r["ocr"]) for r in rows),
                       ocr_missing=sum(not r["ocr_available"] for r in rows))
        manifest["ocr_engine"] = "Windows.Media.Ocr"
        manifest["notes"].append("OCR requires nearby matching text. Review lists hold uncertain candidates.")
    preview = target / FILES[0]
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
                _archive_frame(out, row, rgb, depth, sem, inst)
                page = video_preview.draw(rgb, row, depth, sem, scale, colors, len(rows))
                pipe.write(page.tobytes())
                progress(row["index"]+1, len(rows))
        count, _ = ff.count_frames_and_secs(str(preview))
        if count != len(rows):
            raise ValueError("Preview frame count mismatch")
        if "people" in features:
            summary["people"] = sum(len(r["people"]) for r in rows)
        manifest.update(summary)
        out.write(preview, FILES[0])
        out.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return summary


def _process(folder, sha, features):
    src = folder / "clip.mp4"
    with src.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha:
            raise ValueError("Source video changed")
    dest = output_dir(folder, sha, features)
    work = dest / "features-v1" / sha

    def progress(stage):
        return lambda n, total: _save(dest, sha, stage, features=features, done=n, total=total)

    _save(dest, sha, "analyzing", features=features, done=0, total=0)
    meta = video_frames.analyze(src, work, progress("analyzing"), features)
    _save(dest, sha, "exporting", features=features, done=0, total=meta["frames"])
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        staging = Path(tmp)
        summary = export(src, work, staging, sha, meta, progress("exporting"))
        sizes = {name: (staging / name).stat().st_size for name in FILES}
        # Keep a retry's previous pair intact if either file is open on Windows.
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


def enqueue(folder, sha, features=FEATURES):
    selected = normalize(list(features))
    dest = output_dir(folder, sha, selected)
    started = threading.Event()

    def run():
        try:
            with _render_lock(folder / "annotations.lock"):
                dest.mkdir(exist_ok=True, parents=True)
                try:
                    previous, cached = _selection(folder, sha)
                except (ValueError, TypeError, KeyError):
                    # An explicit request can repair a damaged profile index.
                    previous, cached = list(FEATURES), []
                # Activating an older ready profile takes no inference. Limit the
                # index to successfully published results for this video hash.
                cached = [v for v in cached if v != selected and _complete(output_dir(folder, sha, v), sha)]
                if previous != selected and previous not in cached and _complete(output_dir(folder, sha, previous), sha):
                    cached.append(previous)
                selection = dict(video_sha256=sha, features=selected, cached_features=cached)
                prior = _status(folder, dest, sha)
                if prior["status"] == "ready" and (not prior.get("ocr_missing") or previous != selected):
                    write_json(folder / _SELECTION, selection)
                    return
                with _STATE:
                    _RUNNING[dest] = {"status": "queued", "video_sha256": sha, "features": selected}
                try:
                    _save(dest, sha, "queued", features=selected)
                    write_json(folder / _SELECTION, selection)
                    started.set()
                    with _CPU:
                        _process(folder, sha, selected)
                except Exception as exc:
                    if prior["status"] == "ready":
                        # A failed OCR retry must not invalidate earlier, usable results.
                        _save(dest, sha, "ready", **{k:v for k,v in prior.items()
                                                   if k not in ("status", "video_sha256", "updated_at")})
                    else:
                        _save(dest, sha, "failed", features=selected, reason=type(exc).__name__)
                finally:
                    with _STATE:
                        _RUNNING.pop(dest, None)
        except RevisionConflict:
            pass
        finally:
            started.set()

    worker = threading.Thread(target=run, name="annotate-"+folder.name, daemon=True)
    worker.start()
    started.wait(3)
    return worker


def _complete(folder, sha):
    try:
        info = read_receipt(folder / "annotations.json")
        return (info.get("status") == "ready" and info.get("video_sha256") == sha
                and all((folder / k).stat().st_size == info["sizes"][k] for k in FILES))
    except (OSError, ValueError, KeyError, TypeError):
        return False
