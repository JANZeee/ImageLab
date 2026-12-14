"""Persistent annotation choices keyed by the task's source frame, independent of API credentials."""
import json
import os
from importlib.util import find_spec
from pathlib import Path
from uuid import uuid4

from . import harness_policy, settings_store
from .agent_settings import SettingsConflict
from .catalog import RevisionConflict, digest
from .layout import _render_lock
from .workflow import write_json

CLASSES = {"people": ["person"], "players": ["player"], "pedestrians": ["pedestrian"],
           "vehicles": ["vehicle"], "people_vehicles": ["person", "vehicle"], "none": []}
ENGINES = ("windows", "ppocr", "vlm")
MODEL_FILES = ("onnx/det_medium.onnx", "onnx/ppocr_rec_batch_en.onnx", "en_dict.txt")


def model_dir():
    value = os.getenv("RAZERIMAGELAB_OCR_MODELS", "").strip()
    if not value:
        try:
            value = (settings_store.directory() / "local-ocr-models.txt").read_text("utf-8-sig").strip()
        except FileNotFoundError:
            return None
    return Path(value) if value else None


def available():
    root = model_dir()
    result = []
    if (root and root.is_dir() and all((root / f).is_file() for f in MODEL_FILES)
            and find_spec("cv2") and find_spec("onnxruntime")):
        result.append("ppocr")
    if os.name == "nt":
        result.append("windows")
    return [*result, "vlm"]


def _load(path):
    data = json.loads(path.read_bytes())
    if (not isinstance(data, dict) or not isinstance(data.get("targets"),str) or data.get("targets") not in CLASSES
            or data.get("ocr_engine") not in ENGINES or not isinstance(data.get("revision"), str)):
        raise ValueError("标注设置损坏，请检查本机配置。")
    return {k:data[k] for k in ("targets","ocr_engine","revision")}


def _validate(data):
    if (not isinstance(data, dict) or set(data) != {"targets","ocr_engine","revision"}
            or not isinstance(data["targets"], str) or data["targets"] not in CLASSES
            or data["ocr_engine"] not in available() or not isinstance(data["revision"], str)):
        raise ValueError("请选择可用的目标类别和 OCR 引擎。")


def defaults():
    try:
        stored = _load(settings_store.directory() / "annotation-defaults.json")
    except FileNotFoundError:
        # An explicitly installed local model must never fall back to paid calls on failure.
        stored = {"targets":"people", "ocr_engine":"ppocr" if model_dir() else "vlm", "revision":"initial"}
    return {**stored, "available_ocr":available()}


def save_defaults(data):
    _validate(data)
    directory = settings_store.directory()
    directory.mkdir(parents=True, exist_ok=True)
    try:
        with _render_lock(directory / "annotation-defaults.lock"):
            if data["revision"] != defaults()["revision"]:
                raise SettingsConflict("标注设置已更新，请刷新。")
            write_json(directory / "annotation-defaults.json", {**data,"revision":uuid4().hex})
    except RevisionConflict:
        raise SettingsConflict("标注设置正在更新，请稍后重试。") from None
    return defaults()


def root_case(catalog, pair):
    seen = set()
    while pair.data.get("parent_case_id") and pair.data.get("parent_frame") in ("before","after"):
        cid = pair.data["id"]
        if cid in seen:
            raise ValueError("版本关系中存在循环。")
        seen.add(cid)
        parent_id = pair.data["parent_case_id"]
        if not parent_id.startswith("local-"):
            break  # Separate edits of a bundled demo do not constitute one user task.
        try:
            pair = catalog.get(parent_id)
        except KeyError:
            break
    return pair


def _path(catalog, pair):
    root = root_case(catalog, pair).data
    handle = digest(json.dumps([root["id"],root.get("after_sha256")]).encode())
    return catalog.runs / "annotation-policy-v1" / (handle + ".json")


def policy(catalog, pair, *, freeze=False):
    path = _path(catalog, pair)
    try:
        return _load(path)
    except FileNotFoundError:
        config = defaults()
        config.pop("available_ocr")
        if not freeze:
            return config
    with _render_lock(path.with_suffix(".lock"), "正在设置任务标注。"):
        if path.exists():
            return _load(path)
        config["revision"] = uuid4().hex
        write_json(path, config)
        return config


def is_cs2(catalog, pair):
    from .game_memory import detect_game
    data = root_case(catalog, pair).data
    generation = data.get("generation") or data.get("generation_origin") or {}
    plan = generation.get("page_plan") or data.get("page_plan") or {}
    game = plan.get("game") or data.get("game")
    if game:
        return detect_game(str(game)) == "cs2"
    # Only use source metadata, never an edit instruction or text from the pixels.
    source = generation.get("prompt") or data.get("title") or ""
    return detect_game(str(source)) == "cs2"


def local_words(image, engine, *, cs2_counters=False):
    if engine == "windows":
        from .hud_ocr import _words
        if os.name != "nt":
            raise RuntimeError("当前系统不支持 Windows OCR。")
        lines = _words(image, original_coords=True)
        return [{"text":word["text"].strip(), "bbox_xyxy":word["box"], "line":i}
                for i,line in enumerate(lines) for word in line if word["text"].strip()
                and 0 <= word["box"][0] < word["box"][2] <= image.width
                and 0 <= word["box"][1] < word["box"][3] <= image.height]
    if engine == "ppocr":
        from .local_ppocr import read
        root = model_dir()
        if not root:
            raise RuntimeError("未配置本地 PP-OCR 模型。")
        return read(image, root, tiled=True, cs2_counters=cs2_counters)
    raise ValueError("请选择本地 OCR 引擎。")


def local_recipe(engine):
    if engine == "windows":
        return "windows-ocr-deskew-v1"
    root = model_dir()
    try:
        version = [(root/f).stat().st_mtime_ns for f in MODEL_FILES] if root else []
    except OSError:
        version = []
    prefix = "ppocr-cross-view-v2/" if harness_policy.enabled() else "ppocr-tiled-v1/"
    return prefix + digest(str(version).encode())[:16]


def save_task(catalog, pair, data):
    _validate(data)
    path = _path(catalog, pair)
    with _render_lock(path.with_suffix(".lock"), "正在设置任务标注。"):
        current = policy(catalog, pair)
        if data["revision"] != current["revision"]:
            raise RevisionConflict("任务的标注规则已变化，请刷新。")
        config = {**data, "revision":uuid4().hex}
        write_json(path,config)
    return config
