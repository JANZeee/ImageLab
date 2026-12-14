"""Per-frame features for ImageLab videos. The cache is scoped to the original MP4 hash."""
import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import numpy as np
from PIL import Image

from . import hud_ocr, people_detector, perception_models
from .catalog import digest
from .workflow import write_json


def _features(image):
    sem, inst, objects, labels = perception_models.panoptic(image)
    return sem, inst, [{"id": i, "class_id": c, "score": p} for i, (c, p) in objects.items()], labels


def _detect(image):
    session, anchors = people_detector._runtime(people_detector.model_path())
    return people_detector._suppress_duplicates(
        row for view in people_detector._views(*image.size)
        for row in people_detector._predict_view(image, view, session, anchors)
    )


def _ocr(image):
    if os.name != "nt":
        return None
    try:
        lines = hud_ocr._words(image, original_coords=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return [{"text": word["text"], "bbox_xyxy": word["box"]} for line in lines for word in line
            if word["text"].strip() and _valid(word["box"], *image.size)]


def _valid(box, w, h):
    x, y, r, b = box
    return 0 <= x < r <= w and 0 <= y < b <= h


def analyze(src, work, progress):
    import imageio_ffmpeg as ff
    work.mkdir(exist_ok=True, parents=True)
    people_detector.install_model()
    with closing(ff.read_frames(str(src), pix_fmt="rgb24")) as frames, ThreadPoolExecutor(3) as pool:
        meta = next(frames)
        w, h = meta["size"]
        fps = meta["fps"]
        if w * h > 1920 * 1080 or not 1 <= fps <= 60:
            raise ValueError("Unsupported dimensions or rate")
        estimate, _ = ff.count_frames_and_secs(str(src))
        count = 0
        for i, pixels in enumerate(frames):
            if i >= 660:
                raise ValueError("Video longer than expected")
            path = work / f"{i:04d}.npz"
            record = path.with_suffix(".json")
            sha = digest(pixels)
            item = json.loads(record.read_bytes()) if path.is_file() and record.is_file() else {}
            if item.get("rgb_sha256") != sha or item.get("words") is None:
                image = Image.frombytes("RGB", (w, h), pixels)
                if item.get("rgb_sha256") != sha:
                    dense = pool.submit(_features, image)
                    depth = pool.submit(perception_models.depth, image)
                    people = pool.submit(_detect, image)
                    words = _ocr(image)
                    sem, inst, objects, labels = dense.result()
                    if not i:
                        write_json(work / "classes.json", labels)
                    with tempfile.NamedTemporaryFile(dir=work, delete=False) as out:
                        np.savez(out, semantic=sem.astype("uint8"), instances=inst.astype("uint8"),
                                 depth=depth.result().astype("<f4"))
                    os.replace(out.name, path)
                    item = dict(index=i, time_s=round(i/fps, 6), rgb_sha256=sha,
                                instances=objects, people=people.result(), words=words)
                else:
                    item["words"] = _ocr(image)
                write_json(record, item)
            count = i + 1
            progress(count, max(count, estimate))
        if not count:
            raise ValueError("Empty video")
    return {"width": w, "height": h, "fps": fps, "frames": count}
