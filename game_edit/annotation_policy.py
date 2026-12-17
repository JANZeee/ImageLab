"""Persistent annotation choices keyed by the task's source frame, independent of API credentials."""
import json
import os
from importlib.util import find_spec
from pathlib import Path
from uuid import uuid4

from . import harness_policy, model_compat, settings_store
from .agent_settings import SettingsConflict
from .catalog import RevisionConflict, digest
from .layout import _render_lock
from .model_packages import OCR_FILES as MODEL_FILES
from .workflow import write_json

CLASSES = {"people": ["person"], "players": ["player"], "pedestrians": ["pedestrian"],
           "vehicles": ["vehicle"], "people_vehicles": ["person", "vehicle"], "none": []}
ENGINES = ("windows", "ppocr", "vlm")
HUD_REVIEW = ("adaptive", "limited", "full")
INITIAL_POLICY = "initial-annotation-policy.json"
PROMPT_LIMIT = 2000


def validate_annotation_request(value):
    """Only accept discovery instructions, never tool, provider or drawing options."""
    if (not isinstance(value, dict) or value.keys() - {"mode", "prompt"}
            or value.get("mode") not in ("auto", "custom", "preset")):
        raise ValueError("请选择自动发现、自定义标注或预设类别。")
    mode, prompt = value["mode"], value.get("prompt", "")
    if (not isinstance(prompt, str) or len(prompt) > PROMPT_LIMIT
            or any((ord(c) < 32 and c not in "\r\n\t") or 0xD800 <= ord(c) <= 0xDFFF for c in prompt)):
        raise ValueError(f"标注指令须为不超过 {PROMPT_LIMIT} 个字符的文本。")
    prompt = prompt.strip()
    if (mode == "custom") != bool(prompt):
        raise ValueError("仅自定义标注需要填写标注指令。")
    return {"mode": mode, "prompt": prompt}


def source_request(route, data):
    """Validate both before enqueue and when a durable request is replayed."""
    if "annotation_request" not in data:
        return None
    if route not in ("/api/screenshots", "/api/generations"):
        raise ValueError("编辑会继承任务的标注规则。请在任务中修改标注设置。")
    return validate_annotation_request(data["annotation_request"])


def model_dir():
    from . import model_manager
    profile = model_compat.selected("ocr")
    return Path(profile["path"]) if profile else model_manager.builtin_ocr_dir()


def has_windows_ocr():
    """The Windows.Media.Ocr bridge requires Windows, even with PowerShell installed."""
    return os.name == "nt"


def available():
    try:
        root = model_dir()
    except (ValueError, OSError):
        # Keep settings usable so a broken selection can be repaired.
        root = None
    result = []
    if (root and root.is_dir() and all((root / f).is_file() for f in MODEL_FILES)
            and find_spec("cv2") and find_spec("onnxruntime")):
        result.append("ppocr")
    if has_windows_ocr():
        result.append("windows")
    return [*result, "vlm"]


def _load(path, *, task=False, source=None):
    data = json.loads(path.read_bytes())
    if (not isinstance(data, dict) or not isinstance(data.get("targets"),str) or data.get("targets") not in CLASSES
            or data.get("ocr_engine") not in ENGINES or not isinstance(data.get("revision"), str)):
        raise ValueError("标注设置损坏，请检查本机配置。")
    config = {k: data[k] for k in ("targets", "ocr_engine", "revision")}
    # Keep old frozen policies byte-for-byte comparable with published reports.
    if "hud_review" in data:
        if data["hud_review"] not in HUD_REVIEW:
            raise ValueError("HUD 复核设置无效。")
        config["hud_review"] = data["hud_review"]
    if task and "annotation_request" in data:
        config["annotation_request"] = validate_annotation_request(data["annotation_request"])
    if source is not None and (data.get("case_id") != source["id"]
                               or data.get("after_sha256") != source["after_sha256"]
                               or "annotation_request" not in config):
        raise RevisionConflict("初始标注规则与来源图像不匹配。")
    return config


def _validate(data):
    if (not isinstance(data, dict) or set(data) - {"hud_review"} != {"targets","ocr_engine","revision"}
            or data.get("hud_review", "adaptive") not in HUD_REVIEW
            or not isinstance(data["targets"], str) or data["targets"] not in CLASSES
            or data["ocr_engine"] not in available() or not isinstance(data["revision"], str)):
        raise ValueError("请选择可用的目标类别和 OCR 引擎。")


def defaults():
    try:
        stored = _load(settings_store.directory() / "annotation-defaults.json")
    except FileNotFoundError:
        # A local-first launcher (macOS) can reserve PP-OCR even before the
        # first install. A missing pack must not silently opt users into VLM.
        try:
            local_first = os.getenv("RAZERIMAGELAB_DEFAULT_OCR", "").strip().lower() == "ppocr"
            engine = "ppocr" if local_first or model_dir() else "vlm"
        except (ValueError, OSError):
            engine = "ppocr"
        stored = {"targets":"people", "ocr_engine":engine, "revision":"initial"}
    return {"hud_review": "adaptive", **stored, "available_ocr":available()}


def save_defaults(data):
    _validate(data)
    directory = settings_store.directory()
    directory.mkdir(parents=True, exist_ok=True)
    try:
        with _render_lock(directory / "annotation-defaults.lock"):
            current = defaults()
            if data["revision"] != current["revision"]:
                raise SettingsConflict("标注设置已更新，请刷新。")
            write_json(directory / "annotation-defaults.json", {
                "hud_review":current["hud_review"], **data, "revision":uuid4().hex})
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


def stage_initial_policy(bundle, record, request):
    """Publish the initial rules and pixels atomically, outside of public case metadata."""
    request = validate_annotation_request(request)
    if request["mode"] == "preset":
        return
    config = defaults()
    write_json(bundle / INITIAL_POLICY, {
        "case_id": record["id"], "after_sha256": record["after_sha256"],
        "targets": config["targets"], "ocr_engine": config["ocr_engine"], "hud_review": config["hud_review"],
        "annotation_request": request, "revision": uuid4().hex,
    })


def _path(catalog, root):
    handle = digest(json.dumps([root["id"],root.get("after_sha256")]).encode())
    return catalog.runs / "annotation-policy-v1" / (handle + ".json")


def policy(catalog, pair, *, freeze=False):
    root = root_case(catalog, pair)
    path = _path(catalog, root.data)
    try:
        return _load(path, task=True)
    except FileNotFoundError:
        pass
    if root.data.get("source_kind") in ("generated_scene", "screenshot") and root.root.parent == catalog.imports:
        try:
            return _load(root.root / INITIAL_POLICY, task=True, source=root.data)
        except FileNotFoundError:
            pass  # Legacy sources and preset requests keep the original freeze-on-enqueue behavior.
    config = defaults()
    config.pop("available_ocr")
    if not freeze:
        return config
    with _render_lock(path.with_suffix(".lock"), "正在设置任务标注。"):
        if path.exists():
            return _load(path, task=True)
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
        if not has_windows_ocr():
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
    prefix = "ppocr-cross-view-v2/" if harness_policy.enabled() else "ppocr-tiled-v1/"
    if profile := model_compat.selected("ocr"):
        return prefix + profile["sha256"]
    root = model_dir()
    try:
        version = [(root/f).stat().st_mtime_ns for f in MODEL_FILES] if root else []
    except OSError:
        version = []
    return prefix + digest(str(version).encode())[:16]


def save_task(catalog, pair, data):
    fields = data.copy() if isinstance(data, dict) else {}
    request = validate_annotation_request(fields.pop("annotation_request")) if "annotation_request" in fields else None
    _validate(fields)
    path = _path(catalog, root_case(catalog, pair).data)
    with _render_lock(path.with_suffix(".lock"), "正在设置任务标注。"):
        current = policy(catalog, pair)
        if fields["revision"] != current["revision"]:
            raise RevisionConflict("任务的标注规则已变化，请刷新。")
        config = {**fields, "revision":uuid4().hex}
        if "hud_review" in current:
            config.setdefault("hud_review", current["hud_review"])
        # Updating only the OCR engine or class preset must preserve a custom request.
        request = request or current.get("annotation_request")
        if request and request["mode"] != "preset":
            config["annotation_request"] = request
        write_json(path,config)
    return config
