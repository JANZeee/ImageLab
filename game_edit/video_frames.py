"""Per-frame features for ImageLab videos. The cache is scoped to the original MP4 hash."""
import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext

import numpy as np
from PIL import Image

from . import annotation_policy, hud_ocr, people_detector, perception_models, video_ocr, video_windows_ocr, inference_runtime
from . import model_compat
from .catalog import digest
from .workflow import write_json


def _features(image):
    sem, inst, objects, labels = perception_models.panoptic(image)
    return sem, inst, [{"id": i, "class_id": c, "score": p} for i, (c, p) in objects.items()], labels


def _detect(image):
    session, anchors = people_detector._runtime(people_detector.model_path())
    return people_detector._multiview_people(image, session, anchors, flag_uncertain=True)


def _ocr(image, worker=None):
    if not annotation_policy.has_windows_ocr():
        return None
    try:
        lines = worker.read(image) if worker else hud_ocr._words(image, original_coords=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return [{"text": word["text"], "bbox_xyxy": word["box"]} for line in lines for word in line
            if word["text"].strip() and _valid(word["box"], *image.size)]


def _valid(box, w, h):
    x, y, r, b = box
    return 0 <= x < r <= w and 0 <= y < b <= h


FEATURES = ("people", "ocr", "depth", "segmentation")
PEOPLE_RECIPE = "view-fusion-v2"


def local_models(features):
    """Public provenance. Neither absolute paths nor unopened roles belong in a job."""
    return {role: {key: profile[key] for key in ("id", "name", "version", "sha256")}
            for role in features if (role != "ocr" or video_ocr.allow_ppocr())
            and (profile := model_compat.selected(role))}


@model_compat.pinned()
def analyze(src, work, progress, features=FEATURES):
    """Decode once and invoke only opted-in models. Each profile has its own checkpoints."""
    import imageio_ffmpeg as ff
    work.mkdir(exist_ok=True, parents=True)
    models = local_models(features)
    profiles = {role: model_compat.selected(role) for role in features if role != "ocr"}

    def predict(call, image):
        # Thread pools don't inherit context variables. All frames, including
        # resumed ones, must use the weights named in the checkpoint recipe.
        with model_compat.pinned(profiles):
            return call(image)

    def recipe_for(role, default):
        return default + "/" + models[role]["sha256"] if role in models else default

    people_recipe = recipe_for("people", PEOPLE_RECIPE)
    segment_recipe = recipe_for("segmentation", perception_models.SEGMENT_RECIPE)
    depth_recipe = models.get("depth", {}).get("sha256")
    if "people" in features:
        people_detector.install_model()
    ocr = "ocr" in features
    model_dir, recipe = video_ocr.profile() if ocr else (None, None)
    segmentation = "segmentation" in features
    depth = "depth" in features
    # Keep the Windows reader off the queue behind all three dense/detection jobs.
    windows = ocr and annotation_policy.has_windows_ocr()
    workers = 4 if windows and model_dir and segmentation and depth and "people" in features else 3
    with (closing(ff.read_frames(str(src), pix_fmt="rgb24")) as frames,
          (closing(video_windows_ocr.Reader()) if windows else nullcontext()) as reader,
          ThreadPoolExecutor(workers) as pool):
        system_reader = None if model_dir and not windows else lambda im: _ocr(im, reader)
        meta = next(frames)
        w, h = meta["size"]
        fps = meta["fps"]
        if w * h > 1920 * 1080 or not 1 <= fps <= 60:
            raise ValueError("Unsupported dimensions or rate")
        estimate, _ = ff.count_frames_and_secs(str(src))
        tracker = video_ocr.RegionTracker(fps) if model_dir else None
        count = 0
        for i, pixels in enumerate(frames):
            if i >= 660:
                raise ValueError("Video longer than expected")
            path = work / f"{i:04d}.npz"
            record = path.with_suffix(".json")
            sha = digest(pixels)
            item = json.loads(record.read_bytes()) if record.is_file() else {}
            changed = item.get("rgb_sha256") != sha
            if changed:
                item = dict(index=i, time_s=round(i/fps, 6), rgb_sha256=sha)
            missing_maps = (depth or segmentation) and (changed or not path.is_file())
            need_seg = segmentation and (missing_maps or item.get("segment_recipe") != segment_recipe
                                         or (not i and not (work / "classes.json").is_file()))
            need_depth = depth and (missing_maps or item.get("depth_recipe") != depth_recipe)
            need_people = "people" in features and (item.get("people") is None
                                                      or item.get("people_recipe") != people_recipe)
            need_ocr = ocr and (item.get("words") is None or item.get("ocr_recipe") != recipe)
            gray = None
            if tracker:
                gray = np.asarray(Image.frombytes("RGB", (w, h), pixels).convert("L"))
            if need_seg or need_depth or need_people or need_ocr:
                image = Image.frombytes("RGB", (w, h), pixels)
                seg_job = pool.submit(predict, _features, image) if need_seg else None
                depth_job = pool.submit(predict, perception_models.depth, image) if need_depth else None
                people_job = pool.submit(predict, _detect, image) if need_people else None
                if need_ocr:
                    item.pop("ocr_regions", None)
                    item.pop("ocr_scan", None)
                    item["words"], item["ocr_engine"] = video_ocr.read(
                        image, pool, system_reader, model_dir,
                        tracker=tracker, index=i, gray=gray, record=item)
                    item["ocr_recipe"] = recipe
                maps = {}
                if seg_job is not None:
                    sem, inst, item["instances"], labels = seg_job.result()
                    if not i:
                        write_json(work / "classes.json", labels)
                    item["segment_recipe"] = segment_recipe
                    maps.update(semantic=sem.astype("uint8"), instances=inst.astype("uint8"))
                if depth_job is not None:
                    maps["depth"] = depth_job.result().astype("<f4")
                    item["depth_recipe"] = depth_recipe
                if people_job is not None:
                    item["people"] = people_job.result()
                    item["people_recipe"] = people_recipe
                if maps:
                    if segmentation and depth and need_seg != need_depth:
                        # Preserve the unaffected modality in the shared checkpoint.
                        with np.load(path, allow_pickle=False) as stored:
                            keys = ("depth",) if need_seg else ("semantic", "instances")
                            maps.update({k: stored[k] for k in keys})
                    with tempfile.NamedTemporaryFile(dir=work, delete=False) as out:
                        np.savez(out, **maps)
                    os.replace(out.name, path)
                write_json(record, item)
            if tracker:
                tracker.remember(gray, item)
            count = i + 1
            progress(count, max(count, estimate))
        if not count:
            raise ValueError("Empty video")
    providers = {name: value for name, value in inference_runtime.providers().items()
                 if name.split("_")[0] in features}
    return {"width": w, "height": h, "fps": fps, "frames": count, "features": list(features),
            "providers": providers, "local_models": models}
