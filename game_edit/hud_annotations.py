"""Read and preserve semantic HUD labels for a specific saved frame."""

import json
import logging
import re
from datetime import UTC, datetime

from .case_review import public_reviews
from .catalog import RevisionConflict, digest
from .gemini import GeminiError
from .gemini_credential import gemini_key
from . import hud_reader
from .layout import _render_lock
from .model_policy import vision_model
from .people_annotations import public_with_people
from .workflow import write_json


_VERSION = 1
_HUD = re.compile(
    r"(?<![a-z0-9])(?:hud|ui|heads?[- ]up display|round (?:clock|timer|score)|countdown|scoreboard|"
    r"health (?:bars?|points)|ammo (?:counter|count)|weapon (?:icon|slot)|(?:money|cash) (?:counter|balance)|"
    r"remaining (?:money|cash)|team scores?|(?:money|cash) (?:in|at|on) the (?:lower|bottom)[- ]left|"
    r"(?:money|cash|score|ammo|ammunition|armor|health)(?=\s+(?:to|at|from)\s*[$€£¥]?\s*\d))(?![a-z0-9])"
    r"|抬头显示|游戏界面|回合时间|倒计时|计时器|比分|计分板|血条|血量|生命值|剩余金钱|金钱数|金钱读数|护甲值|弹药数|武器栏|武器图标"
    r"|右下角(?:显示|的)?(?:当前)?武器|左下角(?:显示|剩余|的)*(?:金钱|钱|余额)"
    r"|(?:钱|弹药|护甲)(?=(?:值|数量|数字)?(?:改成|改为|设成|设为|设置为|调成|调到)\s*[$¥￥]?\s*\d)",
    re.I,
)
_NEGATIVE_AFTER = re.compile(r"^\s*[- ]?(?:free\b|(?:is\s+)?(?:hidden|disabled|unchanged|absent|off)\b"
                             r"|保持不变|不变|不显示|隐藏|关掉|(?:全部)?(?:删除|移除))", re.I)
_ACTION = re.compile(
    r"(?P<negative>\b(?:do not|don't|never)\s+(?:add|show|include|display|change|adjust)|"
    r"\b(?:no|without|remove|delete|hide|omit|exclude|preserve|retain|unchanged|keep|avoid)\b|"
    r"(?:不要|不再|不应|不)(?:添加|加入|加上|加|改变|调整|显示|包含)|不要|没有|无|删掉|删除|去掉|去除|移除|隐藏|保留|保持)"
    r"|\b(?:add|show|include|display|change|update|restore|set|adjust|with)\b|添加|加入|加上|加回|显示|改为|改成|恢复|调整|生成|增加", re.I,
)


def requests_hud(text):
    """Recognize edits that ask to add or change HUD content."""
    if not isinstance(text, str):
        return False
    # Keep comma-separated lists together so 'no labels, crosshair, or HUD' stays negative.
    for clause in re.split(r"[。；;.!?！？\n]", text):
        start, positive = 0, True
        for match in _HUD.finditer(clause):
            before, after = clause[start:match.start()], clause[match.end():]
            for action in _ACTION.finditer(before):
                positive = not action.group("negative")
            if _NEGATIVE_AFTER.match(after):
                positive = False
            elif positive or re.match(r"^\s*(?:加回|加上|改为|改成|重新显示)", after):
                return True
            start = match.end()
    return False


def _directory(catalog, case_id, revision):
    root = catalog.runs / "hud-readings" / f"v{_VERSION}"
    if revision > 1:
        root = root / f"reader-{revision}"
    return root / digest(case_id.encode())[:20]


def _model_file(model):
    return digest(model.encode())[:20] + ".json"


def _load_report(path, case_id, sha, revision):
    try:
        record = json.loads(path.read_bytes())
    except (FileNotFoundError, ValueError, RecursionError):
        return None
    if (not isinstance(record, dict) or record.get("schema_version") != _VERSION
            or record.get("reader_revision", 1) != revision or record.get("case_id") != case_id
            or record.get("image_sha256") != sha or not isinstance(record.get("model"), str)
            or _model_file(record["model"]) != path.name):
        return None
    return record if isinstance(record.get("fields"), list) or isinstance(record.get("error"), str) else None


def _saved(catalog, case, pair=None, *, include_older=True, include_errors=True):
    current = hud_reader.HUD_READER_REVISION
    revisions = range(current, 0, -1) if include_older else [current]
    sha = None
    result = {}
    for revision in revisions:
        directory = _directory(catalog, case["id"], revision)
        if not directory.is_dir():
            continue
        if sha is None:
            pair = pair or catalog.get(case["id"])
            sha = digest(pair.asset("after").read_bytes())
            if case.get("after_sha256", sha) != sha:
                return {}
        preferred = _model_file(vision_model("review"))
        paths = sorted((directory / sha).glob("*.json"),
                       key=lambda p: (p.name == preferred, p.stat().st_mtime_ns), reverse=True)
        for path in paths:
            report = _load_report(path, case["id"], sha, revision)
            if report is None:
                continue
            if "fields" in report:
                return {"hud_readings": report}
            if revision == current and include_errors:
                result.setdefault("hud_readings_error", report["error"])
        if result:
            return result
    return result


def _replace_reading(case, result):
    return {**{k: v for k, v in case.items() if k not in ("hud_readings", "hud_readings_error")}, **result}


def screen_metadata(report):
    if not report or "screen_type" not in report:
        return {}
    keys = ("screen_type", "screen_label", "screen_label_zh", "regions", "reader_revision", "localization_revision", "detail_status", "detail_note")
    return {key: report[key] for key in keys if key in report}


def with_saved(catalog, case, pair=None, *, include_errors=True):
    try:
        saved = _saved(catalog, case, pair, include_older="hud_readings_error" not in case or not include_errors,
                       include_errors=include_errors)
        return _replace_reading(case, saved) if saved else case
    except OSError:
        return _replace_reading(case, {"hud_readings_error": "无法读取已保存的 HUD 标签。"})


def report_for(catalog, case_id):
    pair = catalog.get(case_id)
    saved = _saved(catalog, pair.data, pair, include_errors=False)
    if "hud_readings" in saved:
        return saved["hud_readings"]
    report = pair.data.get("hud_readings")
    if (isinstance(report, dict) and report.get("source") in ("unchanged_pixels", "dataset_import", "cs2_feedback")
            and report.get("case_id") == case_id and isinstance(report.get("fields"), list)
            and report.get("image_sha256") == digest(pair.asset("after").read_bytes())
            and report.get("image_size") == [pair.data["width"], pair.data["height"]]):
        return report
    raise FileNotFoundError("该成图尚无 HUD 读数。")


def extract(catalog, payload, *, retry_error=True, binding_only=False):
    if set(payload) != {"case_id", "after_sha256"} or not isinstance(payload.get("after_sha256"), str):
        raise ValueError("请提供案例 ID 和成图摘要以读取 HUD。")
    pair = catalog.get(payload["case_id"])
    raw = pair.asset("after").read_bytes()
    sha = digest(raw)
    if sha != payload["after_sha256"] or sha != pair.data.get("after_sha256", sha):
        raise RevisionConflict("成图已更改，请刷新后读取 HUD。")
    case_id, model = pair.data["id"], vision_model("review")
    revision = hud_reader.HUD_READER_REVISION
    directory = _directory(catalog, case_id, revision) / sha
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / _model_file(model)
    with _render_lock(path.with_suffix(".lock"), "此成图正在读取 HUD，请稍后刷新。"):
        cached = _load_report(path, case_id, sha, revision)
        if binding_only and (not cached or "fields" not in cached):
            raise ValueError("请先用当前模型读取此帧 HUD。")
        if (cached and isinstance(cached.get("fields"), list) and cached.get("screen_type")
                and cached.get("localization_revision", 0) < hud_reader.HUD_LOCALIZATION_REVISION):
            # Keep the paid transcription and its original positions. A localizer update
            # only replays the final pixels, including when there is no provider key.
            previous = directory / f"localization-{cached.get('localization_revision', 0)}" / path.name
            if not previous.is_file():
                previous.parent.mkdir(parents=True, exist_ok=True)
                write_json(previous, cached)
            image = hud_reader.displayed_frame(raw)
            if cached.get("localization_revision") == 2:
                hud_reader.hud_ocr.refine_status_strip(image, cached)
            else:
                lines = hud_reader.hud_ocr.evidence(image, cached["fields"])
                hud_reader.finalize(cached, image, lines)
            cached["localization_revision"] = hud_reader.HUD_LOCALIZATION_REVISION
            if digest(catalog.get(case_id).asset("after").read_bytes()) != sha:
                raise RevisionConflict("读取期间成图已更改，请刷新后重试。")
            write_json(path, cached)
            if not binding_only:
                return {"hud_readings": cached}
        if binding_only:
            review = cached.get("binding_review", {})
            if review.get("status") in ("pending", "unavailable"):
                key = gemini_key()
                if not key:
                    raise ValueError("请先在 API 设置中配置 Gemini，再复核标签归属。")
                review["status"] = "pending"
                hud_reader.hud_binding.resolve(cached, hud_reader.displayed_frame(raw), model=model, api_key=key)
                if digest(catalog.get(case_id).asset("after").read_bytes()) != sha:
                    raise RevisionConflict("读取期间成图已更改，请刷新后重试。")
                write_json(path, cached)
            return {"hud_readings": cached}
        if cached and "error" in cached and not retry_error:
            return {"hud_readings_error": cached["error"]}
        retry_partial = cached and cached.get("detail_status") == "partial" and retry_error
        if not cached or "error" in cached or retry_partial:
            key = gemini_key()
            if not key:
                raise ValueError("请先在 API 设置中配置 Gemini，再读取 HUD。")
            record = {"schema_version": _VERSION, "reader_revision": revision,
                      "case_id": case_id, "image_sha256": sha, "frame": "after",
                      "provider": "gemini", "model": model, "model_role": "review", "agent": "hud_reader", "source": "model_reading",
                      "image_size": [pair.data["width"], pair.data["height"]],
                      "created_at": datetime.now(UTC).isoformat()}
            # If the process exits after dispatch, replay the saved frame without buying another read.
            if not retry_partial:
                write_json(path, {**record, "error": "HUD 读取尚未完成，请稍后刷新或重试读取。"})
            try:
                page = (pair.data.get("generation") or {}).get("page_plan")
                reading = hud_reader.read_hud(raw, model=model, api_key=key, include_screen=True,
                                              **({"page": page} if page else {}))
                record.update(reading)
                record["localization_revision"] = hud_reader.HUD_LOCALIZATION_REVISION
            except GeminiError as exc:
                if not retry_partial:
                    write_json(path, {**record, "error": str(exc)})
                raise
            if digest(catalog.get(case_id).asset("after").read_bytes()) != sha:
                raise RevisionConflict("读取期间成图已更改，请刷新后重试。")
            write_json(path, record)
        else:
            record = cached
    return {"hud_readings": record}


def annotate(catalog, payload):
    binding_only = payload.get("binding_only", False)
    if type(binding_only) is not bool:
        raise ValueError("归属复核开关需要布尔值。")
    result = extract(catalog, {k:v for k,v in payload.items() if k != "binding_only"}, binding_only=binding_only)
    pair = catalog.get(payload["case_id"])
    return {**public_reviews(catalog, public_with_people(catalog, pair)), **result}


def read_visible(catalog, case):
    """Bind a reading to the selected output pixels; a reader failure preserves the frame."""
    try:
        saved = _saved(catalog, case, include_older=False)
        existing = saved.get("hud_readings", {})
        if not saved or (existing.get("model") == vision_model("review") and existing.get("screen_type")
                         and existing.get("localization_revision",0) < hud_reader.HUD_LOCALIZATION_REVISION):
            saved = extract(catalog, {"case_id": case["id"], "after_sha256": case["after_sha256"]}, retry_error=False)
    except (GeminiError, ValueError) as exc:
        saved = {"hud_readings_error": str(exc)}
    except OSError:
        saved = {"hud_readings_error": "HUD 读数未能保存，请稍后重试。"}
    except Exception as exc:
        # The generation has already been persisted; manual reading can retry independently.
        logging.getLogger(__name__).warning("HUD reading interrupted for %s (%s)", case.get("id"), type(exc).__name__)
        saved = {"hud_readings_error": "HUD 读取尚未完成，请稍后刷新或重试读取。"}
    return _replace_reading(case, saved)


def after_edit(catalog, case, intent):
    return read_visible(catalog, case)
