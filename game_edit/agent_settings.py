"""Verify Gemini access, persist compatible agent routes and snapshot them for each job."""

import json
import re
from contextlib import contextmanager
from datetime import UTC, datetime
from http.client import HTTPException
from io import BytesIO
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from PIL import Image

from . import gemini, settings_store
from .catalog import RevisionConflict
from .gemini_credential import key_fingerprint, resolve_key
from .layout import _render_lock
from .model_policy import DEFAULT_IMAGE_MODEL, DEFAULT_VISION_MODEL, IMAGE_ROLES, VISION_ROLES, agent_models


class SettingsConflict(ValueError):
    """Another desktop or browser tab changed the same settings."""


@contextmanager
def runtime_snapshot(state=None):
    """Keep key and model routing consistent across a multi-stage request."""
    token = settings_store.request_state.set(dict(settings_store.read() if state is None else state))
    try:
        yield
    finally:
        settings_store.request_state.reset(token)


def _public(state):
    try:
        key, source = resolve_key(state)
    except OSError:
        # A copied DPAPI profile is recoverable by enrolling a new key.
        key, source = "", "none"
    verified = bool(key and state.get("key_hash") == key_fingerprint(key))
    with runtime_snapshot(state if verified else {}):
        roles = agent_models()
    return {"provider": "gemini", "configured": bool(key), "source": source,
            "verified": verified, "verified_at": state.get("verified_at") if verified else None,
            "probe_model": state.get("probe_model") if verified else None,
            "revision": state.get("revision", "initial"),
            "roles": {role: roles[role] for role in (*IMAGE_ROLES, *VISION_ROLES)},
            "models": state["models"] if verified else {"image": [], "vision": []}}


def get_settings():
    return _public(settings_store.read())


def _request_page(key, token):
    params = {"pageSize": 1000}
    if token:
        params["pageToken"] = token
    request = Request("https://generativelanguage.googleapis.com/v1beta/models?" + urlencode(params))
    request.add_unredirected_header("x-goog-api-key", key)
    try:
        with urlopen(request, timeout=25) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise gemini.GeminiError("Gemini 模型目录超过大小上限。")
        page = json.loads(raw)
    except HTTPError as exc:
        raise gemini.GeminiError(gemini.http_error_summary(exc)) from None
    except (OSError, HTTPException):
        raise gemini.GeminiError("无法连接 Gemini 模型目录，请检查网络后重试。") from None
    except (ValueError, RecursionError):
        raise gemini.GeminiError("Gemini 返回的模型目录格式无效。") from None
    if not isinstance(page, dict) or not isinstance(page.get("models"), list):
        raise gemini.GeminiError("Gemini 返回的模型目录格式无效。")
    return page


# Models.list does not consistently publish input/output modalities. Match supported
# multimodal model families, then require the endpoint used by this workbench.
_SUFFIX = r"(?:-preview)?(?:-[0-9]{2,4}(?:-[0-9]{2})*)?(?:-latest)?"
_IMAGE = re.compile(r"(?:gemini-\d+(?:\.\d+)?-(?:flash(?:-lite)?|pro)-image|(?:gemini-)?nano-banana(?:-pro|-\d+(?:\.\d+)?)?)" + _SUFFIX)
_VISION = re.compile(r"gemini-(?:[2-9](?:\.\d+)?-(?:flash(?:-lite)?|pro|argon|hydrogen)|(?:flash(?:-lite)?|pro)-latest)" + _SUFFIX)


def _catalog(key):
    buckets = {"image": set(), "vision": set()}
    seen, token = set(), ""
    while True:
        page = _request_page(key, token)
        for row in page["models"]:
            if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                continue
            name = row["name"].removeprefix("models/")
            methods = row.get("supportedGenerationMethods")
            if (not isinstance(methods, list) or len(name) > 100
                    or not re.fullmatch(r"[a-z0-9][a-z0-9.-]+", name)):
                continue
            if _IMAGE.fullmatch(name) and "generateContent" in methods:
                buckets["image"].add(name)
            elif _VISION.fullmatch(name) and any(x in methods for x in ("generateContent", "interact", "createInteraction")):
                buckets["vision"].add(name)
        token = page.get("nextPageToken")
        if not token:
            break
        if not isinstance(token, str) or len(token) > 2048 or token in seen or len(seen) >= 20:
            raise gemini.GeminiError("Gemini 返回的模型目录分页无效。")
        seen.add(token)
    if not all(buckets.values()):
        raise gemini.GeminiError("账户目录缺少工作台所需的图像生成或视觉推理模型，请检查模型权限。")
    return {kind: sorted(names) for kind, names in buckets.items()}


def _probe(key, model):
    tile = BytesIO()
    Image.new("RGB", (32, 32), "red").save(tile, format="PNG")
    blocks = gemini.interact(
        api_key=key, model=model,
        parts=[{"type": "text", "text": "Return the solid tile's color as JSON."},
               gemini.image_part(tile.getvalue(), "image/png")],
        response_format={"type": "text", "mime_type": "application/json",
                         "schema": {"type": "object", "properties": {"color": {
                             "type": "string", "enum": ["red", "green", "blue"]}}, "required": ["color"]}})
    try:
        output = json.loads("".join(block["text"] for block in blocks if block.get("type") == "text"))
    except (ValueError, TypeError, KeyError, RecursionError):
        output = None
    if output != {"color": "red"}:
        raise gemini.GeminiError("Gemini 未通过视觉与结构化输出校验，请核对模型访问权限后重试。")


@contextmanager
def _mutation(data, allowed):
    if not isinstance(data, dict) or set(data) - allowed - {"revision"} or not isinstance(data.get("revision"), str):
        raise ValueError("设置请求缺少版本或包含未知字段。")
    directory = settings_store.directory()
    directory.mkdir(parents=True, exist_ok=True)
    try:
        with _render_lock(directory / "agents.lock"):
            state = settings_store.read()
            if data["revision"] != state.get("revision", "initial"):
                raise SettingsConflict("设置已更新，请重新打开设置并重试。")
            yield state
    except RevisionConflict:
        raise SettingsConflict("设置正在更新，请稍后重试。") from None


def smoke_settings(data):
    with _mutation(data, {"api_key"}) as old:
        raw = data.get("api_key", "")
        if not isinstance(raw, str):
            raise ValueError("请输入有效的 Gemini API Key。")
        key = raw.strip()
        replacement = bool(key)
        if not replacement:
            key, _ = resolve_key(old)
        if not key or not re.fullmatch(r"[!-~]{1,512}", key):
            raise ValueError("请输入有效的 Gemini API Key。")
        models = _catalog(key)
        probe = next((name for name in (DEFAULT_VISION_MODEL, "gemini-2.5-flash-lite", "gemini-flash-lite-latest")
                      if name in models["vision"]), models["vision"][0])
        _probe(key, probe)
        current = _public(old)["roles"]
        image_default = next((name for name in (DEFAULT_IMAGE_MODEL, "gemini-3.1-flash-lite-image",
                             "gemini-3.1-flash-image", "gemini-2.5-flash-image")
                             if name in models["image"]), models["image"][0])
        roles = {}
        for role, model in current.items():
            choices = models["image" if role in IMAGE_ROLES else "vision"]
            roles[role] = model if model in choices else (image_default if role in IMAGE_ROLES else probe)
        new = {"version": 1, "roles": roles, "models": models, "key_hash": key_fingerprint(key),
               "probe_model": probe, "verified_at": datetime.now(UTC).isoformat(), "revision": uuid4().hex}
        if replacement:
            new["protected_key"] = settings_store.seal(key)
            if settings_store.unseal(new["protected_key"]) != key:
                raise OSError("Windows 无法核对加密后的工作台凭据。")
        elif old.get("protected_key"):
            new["protected_key"] = old["protected_key"]
        new["credential_source"] = "workbench" if new.get("protected_key") else "external"
        settings_store.write(new)
        return _public(new)


def save_models(data):
    with _mutation(data, {"roles"}) as state:
        current = _public(state)
        if not current["verified"]:
            raise ValueError("请先运行 API 冒烟测试，再配置模型。")
        roles = data.get("roles")
        if not isinstance(roles, dict) or roles.keys() != current["roles"].keys() or any(
            not isinstance(model, str) or model not in current["models"]["image" if role in IMAGE_ROLES else "vision"]
            for role, model in roles.items()
        ):
            raise ValueError("请为全部六个角色选择相应类别的可用模型。")
        if roles == current["roles"]:
            return current
        new = {**state, "roles": roles, "revision": uuid4().hex}
        settings_store.write(new)
        return _public(new)
