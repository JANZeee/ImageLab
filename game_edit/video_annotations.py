"""An independent, resumable local job for each immutable generated video."""
import hashlib
import json
import os
import tempfile
import threading
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
from PIL import Image

from . import people_detector, perception_models, video_frames, video_labels, video_preview
from .catalog import RevisionConflict, digest
from .layout import _render_lock
from .workflow import write_json

_CPU = threading.Lock()
_RUNNING = {}
_STATE = threading.Lock()
FILES = ("preview.mp4", "annotations.zip")
ACTIVE = ("queued", "analyzing", "exporting")


def _save(folder, sha, status, **values):
    record = dict(status=status, video_sha256=sha, updated_at=datetime.now(UTC).isoformat(), **values)
    write_json(folder / "annotations.json", record)
    with _STATE:
        if folder in _RUNNING:
            _RUNNING[folder] = record


def status(folder, sha):
    # Poll in-memory state in the originating process. In particular, Windows
    # sharing violations during a receipt replacement are not interrupted jobs.
    with _STATE:
        current = _RUNNING.get(folder)
        if current and current["video_sha256"] == sha:
            return current.copy()
    path = folder / "annotations.json"
    if not path.exists():
        return {"status": "idle"}
    try:
        info = json.loads(path.read_bytes())
        if info["video_sha256"] != sha:
            return {"status": "idle"}
        if info["status"] in ACTIVE:
            # The worker owns this lock while queued and during inference. The
            # OS releases it on shutdown even if no final status was written.
            try:
                with _render_lock(folder / "annotations.lock"):
                    info = json.loads(path.read_bytes())
                    if info["status"] in ACTIVE:
                        return {"status": "interrupted"}
            except RevisionConflict:
                pass
        if info["status"] == "ready" and any((folder / name).stat().st_size != info["sizes"][name]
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
    buf = BytesIO()
    np.save(buf, depth, allow_pickle=False)
    archive.writestr(prefix+"depth.npy", buf.getvalue(), compress_type=ZIP_DEFLATED, compresslevel=1)
    archive.writestr(prefix+"rgb.png", _png(image))
    archive.writestr(prefix+"semantic.png", _png(Image.fromarray(sem)))
    archive.writestr(prefix+"instances.png", _png(Image.fromarray(inst)))
    archive.writestr(prefix+"labels.json", json.dumps(row, ensure_ascii=False, indent=2))


def export(src, work, target, sha, meta, progress):
    import imageio_ffmpeg as ff
    rows, scale = video_labels.collect(work, meta)
    colors = video_preview.palette()
    labels = json.loads((work / "classes.json").read_bytes())
    summary = {**meta, "people": sum(len(r["people"]) for r in rows),
               "tracks": len({p["track_id"] for r in rows for p in r["people"]}),
               "ocr": sum(len(r["ocr"]) for r in rows),
               "ocr_frames": sum(bool(r["ocr"]) for r in rows),
               "ocr_missing": sum(not r["ocr_available"] for r in rows)}
    manifest = dict(schema="imagelab.video.v1", video_sha256=sha, **summary,
                    coordinates="xyxy half-open in original RGB pixels, top-left origin",
                    frames_path="frames/{zero_based_index:04d}/", timebase="constant fps, time_s = index / fps",
                    images="rgb.png (SHA-256 of decoded RGB24 pixels in labels.json)",
                    depth=dict(file="depth.npy", units="relative inverse depth, float32, larger is closer",
                               display_range=scale, model=perception_models.DEPTH[0]),
                    segmentation=dict(model=perception_models.PANOPTIC[0], void=0, classes=labels,
                                      semantic="semantic.png", instances="instances.png, frame-local IDs",
                                      palette={k: colors[int(k)].tolist() for k in labels}),
                    detection=people_detector.DETECTOR_NAME, ocr_engine="Windows.Media.Ocr",
                    notes=["Model estimates including visible UI, not ground truth.",
                           "Track IDs use overlap matching, not persistent identities.",
                           "OCR requires nearby matching text. Review lists hold uncertain candidates."])
    preview = target / FILES[0]
    with ZipFile(target / FILES[1], "w", allowZip64=True) as out:
        out.write(src, "clip.mp4")
        size = (meta["width"], meta["height"])
        with video_preview.decode(src, size) as frames, \
                video_preview.encoder(src, preview, meta["fps"]) as pipe:
            for row, raw in zip(rows, frames, strict=True):
                if digest(raw) != row["rgb_sha256"]:
                    raise ValueError("Frame changed between passes")
                rgb = Image.frombytes("RGB", size, raw)
                with np.load(work / f"{row['index']:04d}.npz") as data:
                    depth, sem, inst = data["depth"], data["semantic"], data["instances"]
                    video_labels.recover_gaps(rows, row["index"], rgb)
                    _archive_frame(out, row, rgb, depth, sem, inst)
                    page = video_preview.draw(rgb, row, depth, sem, scale, colors, len(rows))
                    pipe.write(page.tobytes())
                progress(row["index"]+1, len(rows))
        count, _ = ff.count_frames_and_secs(str(preview))
        if count != len(rows):
            raise ValueError("Preview frame count mismatch")
        summary["people"] = sum(len(r["people"]) for r in rows)
        manifest.update(summary)
        out.write(preview, FILES[0])
        out.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return summary


def _process(folder, sha):
    src = folder / "clip.mp4"
    with src.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha:
            raise ValueError("Source video changed")
    work = folder / "features-v1" / sha

    def progress(stage):
        return lambda n, total: _save(folder, sha, stage, done=n, total=total)

    _save(folder, sha, "analyzing", done=0, total=0)
    meta = video_frames.analyze(src, work, progress("analyzing"))
    _save(folder, sha, "exporting", done=0, total=meta["frames"])
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        summary = export(src, work, Path(tmp), sha, meta, progress("exporting"))
        for name in FILES:
            os.replace(Path(tmp) / name, folder / name)
    _save(folder, sha, "ready", **summary, sizes={name: (folder / name).stat().st_size for name in FILES})
    # Retain checkpoints on failure, but don't double storage for finished clips.
    for i in range(meta["frames"]):
        for suffix in (".npz", ".json"):
            try:
                (work / f"{i:04d}{suffix}").unlink(missing_ok=True)
            except OSError:
                pass


def enqueue(folder, sha):
    started = threading.Event()

    def run():
        try:
            with _render_lock(folder / "annotations.lock"):
                path = folder / "annotations.json"
                if path.is_file() and _complete(folder, sha):
                    return
                with _STATE:
                    _RUNNING[folder] = {"status": "queued", "video_sha256": sha}
                try:
                    _save(folder, sha, "queued")
                    started.set()
                    with _CPU:
                        _process(folder, sha)
                except Exception as exc:
                    _save(folder, sha, "failed", reason=type(exc).__name__)
                finally:
                    with _STATE:
                        _RUNNING.pop(folder, None)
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
        info = json.loads((folder / "annotations.json").read_bytes())
        return (info.get("status") == "ready" and info.get("video_sha256") == sha
                and not info.get("ocr_missing") and all((folder / k).stat().st_size == info["sizes"][k] for k in FILES))
    except (OSError, ValueError, KeyError, TypeError):
        return False
