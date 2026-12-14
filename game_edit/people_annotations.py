"""Image-bound person detections. Model proposals stay separate from reference labels."""

import json
import math
import tempfile
from pathlib import Path
from threading import Lock
from weakref import WeakValueDictionary

from PIL import ImageDraw, ImageFont

from .catalog import Catalog, Pair, RevisionConflict, digest
from .gemini_people import detect_people, displayed_frame
from .model_policy import vision_model, provider_for


_LEGACY_DETECTOR = "opencv-zoo-yolox-s-2022nov-people-v1"
_locks = WeakValueDictionary()
_locks_guard = Lock()


def _case_dir(catalog: Catalog, pair: Pair, namespace="gemini-people-v1") -> Path:
    case = pair.data["id"]
    # Compact new paths leave room for atomic staging under long Windows workspace paths.
    name = case if namespace == _LEGACY_DETECTOR else digest(case.encode())[:16]
    return catalog.runs / "detections" / namespace / name


def _model_dir(parent, model):
    # The requested model is part of the cache identity. The display name lives in the report.
    return parent / digest(model.encode("utf-8"))[:16]


def detection_bundle(catalog: Catalog, pair: Pair) -> Path:
    """Only serve cached annotations for the exact bytes currently displayed."""
    directory = _case_dir(catalog, pair)
    legacy = _case_dir(catalog, pair, _LEGACY_DETECTOR)
    if directory.is_dir() or legacy.is_dir():
        sha = digest(pair.asset("after").read_bytes())
        parent = directory / sha
        if parent.is_dir():
            current = _model_dir(parent, vision_model("review"))
            for path in [current, *sorted(parent.iterdir())]:
                if (path / "annotations.json").is_file():
                    return path
        if (legacy / sha / "annotations.json").is_file():
            return legacy / sha
    raise FileNotFoundError("该成图还没有人物检测记录。")


def public_with_people(catalog: Catalog, pair: Pair) -> dict:
    public = pair.public()
    try:
        bundle = detection_bundle(catalog, pair)
    except FileNotFoundError:
        return public
    public["people_detection"] = json.loads((bundle / "annotations.json").read_bytes())
    return public


def _objects(detections: list[dict], width: int, height: int) -> list[dict]:
    objects = []
    for item in detections:
        box = item["bbox_xyxy"]
        if (item["category"] != "people" or len(box) != 4
                or not all(type(p) is int for p in box)
                or not (0 <= box[0] < box[2] <= width and 0 <= box[1] < box[3] <= height)):
            raise ValueError("检测器返回了无效的人物框。")
        obj = {"category": "people", "bbox_xyxy": list(box)}
        if "score" in item:
            value = item["score"]
            if type(value) not in {int, float} or not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError("人物置信度须在 0 到 1 之间。")
            obj["score"] = value
        objects.append(obj)
    objects.sort(key=lambda o: (o["bbox_xyxy"][1], o["bbox_xyxy"][0]))
    return [dict(obj, id=f"people-{i}") for i, obj in enumerate(objects, start=1)]


def _overlay(image, objects: list[dict], output: Path) -> None:
    draw = ImageDraw.Draw(image)
    w, h = image.size
    stroke = max(2, round(min(w, h) / 400))
    font_size = max(12, min(38, round(min(w, h) / 68)))
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", font_size)
    except OSError:
        font = ImageFont.load_default(size=font_size)
    for obj in objects:
        x1, y1, x2, y2 = obj["bbox_xyxy"]
        draw.rectangle((x1, y1, x2 - 1, y2 - 1), outline="#aaff60", width=stroke)
        label = obj["id"]
        tw = math.ceil(draw.textlength(label, font=font)) + 12
        th = font_size + 9
        x = x2 + 4 if x2 + 4 + tw <= w else max(0, x1 - tw - 4)
        y = max(0, min(h - th, y1))
        draw.rounded_rectangle((x, y, x + tw - 1, y + th - 1), radius=4,
                               fill="#142019", outline="#aaff60")
        draw.text((x + 6, y + th // 2), label, fill="white", font=font, anchor="lm")
    image.save(output, format="PNG")


def annotate_people(catalog: Catalog, payload: dict) -> dict:
    pair = catalog.get(payload.get("case_id"))
    raw = pair.asset("after").read_bytes()
    sha = digest(raw)
    if (payload.get("after_sha256", sha) != sha
            or pair.data.get("after_sha256", sha) != sha
            or payload.get("annotation_revision", pair.data.get("label_revision")) != pair.data.get("label_revision")):
        raise RevisionConflict("成图或标注已更新，请刷新后重试。")
    model = vision_model("review")
    parent = _case_dir(catalog, pair) / sha
    dest = _model_dir(parent, model)
    with _locks_guard:
        pending = _locks.setdefault(dest, Lock())
    with pending:
        if not dest.is_dir():
            image = displayed_frame(raw)
            objects = _objects(detect_people(raw, model=model), *image.size)
            report = {
                "schema_version": 1,
                "case_id": pair.data["id"],
                "image_sha256": sha,
                "image_size": list(image.size),
                "coordinate_system": "absolute_pixels_xyxy_half_open",
                "source": "model_detection",
                "provider": provider_for(model),
                "model": model,
                "objects": objects,
            }
            parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=parent) as staging:
                bundle = Path(staging) / "bundle"
                bundle.mkdir()
                (bundle / "annotations.json").write_text(
                    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
                _overlay(image, objects, bundle / "preview.png")
                try:
                    bundle.rename(dest)
                except OSError:
                    # Another workbench process may have published the same bundle.
                    if not (dest / "annotations.json").is_file():
                        raise
    current = catalog.get(pair.data["id"])
    result = public_with_people(catalog, current)
    report = result.get("people_detection", {})
    if (report.get("image_sha256") != sha or report.get("model") != model
            or current.data.get("label_revision") != pair.data.get("label_revision")):
        raise RevisionConflict("检测期间成图发生变化，请刷新后重试。")
    return result
