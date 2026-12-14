"""Gemini API adapters for image generation, editing and visual review."""

import base64
import json
from http.client import HTTPException
from io import BytesIO
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from .catalog import MAX_PIXELS
from .images import INPUT_FORMATS, as_png
from .model_policy import DEFAULT_IMAGE_MODEL, checked_model, model_key, provider_for
from . import settings_store

DEFAULT_MODEL = DEFAULT_IMAGE_MODEL
INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
_MAX_RESPONSE_BYTES = 64 * 1024 * 1024


class GeminiError(RuntimeError):
    """An API call failed or its result could not be used."""


def http_error_summary(exc: HTTPError) -> str:
    """Expose Google status, not upstream free text (which can contain credentials)."""
    status_codes = {"INVALID_ARGUMENT", "FAILED_PRECONDITION", "UNAUTHENTICATED", "PERMISSION_DENIED",
                    "NOT_FOUND", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "INTERNAL", "DEADLINE_EXCEEDED"}
    interaction_codes = {"invalid_request", "unauthenticated", "permission_denied", "resource_exhausted",
                         "rate_limit_exceeded", "model_not_found", "not_found", "internal_error"}
    reasons = {
        "API_KEY_INVALID": "Google 未接受此密钥。",
        "API_KEY_EXPIRED": "Google 报告密钥已过期。",
        "API_KEY_SERVICE_BLOCKED": "密钥的 API 使用限制阻止了此服务。",
        "API_KEY_IP_ADDRESS_BLOCKED": "密钥的 IP 使用限制阻止了此请求。",
        "API_KEY_HTTP_REFERRER_BLOCKED": "密钥的来源限制阻止了此请求。",
        "SERVICE_DISABLED": "项目未启用 Generative Language API。",
        "BILLING_DISABLED": "项目计费未启用。",
        "CONSUMER_INVALID": "请核对密钥所属的 Google Cloud 项目。",
    }
    try:
        raw = json.loads(exc.read(32769))
        error = raw.get("error") if isinstance(raw, dict) else None
    except (OSError, HTTPException, ValueError, RecursionError):
        error = None
    finally:
        exc.close()
    status = reason = hint = ""
    if isinstance(error, dict):
        if isinstance(error.get("status"), str) and error["status"] in status_codes:
            status = error["status"]
        elif isinstance(error.get("code"), str) and error["code"] in interaction_codes:
            status = error["code"]
        details = error.get("details")
        for item in details if isinstance(details, list) else []:
            if isinstance(item, dict) and isinstance(item.get("reason"), str) and item["reason"] in reasons:
                reason = item["reason"]
                hint = reasons[reason]
                break
        message = error.get("message")
        if isinstance(message, str):
            msg = message.lower()
            if "reported as leaked" in msg:
                hint = "Google 已报告此密钥泄露并拒绝调用，请在 AI Studio 换用新密钥。"
            elif ("billing" in msg and ("enable billing" in msg or "paid" in msg)) or "only available for paid" in msg:
                hint = "Google 要求为密钥所属项目启用计费。"
            elif "quota" in msg and "limit: 0" in msg:
                hint = "Google 报告当前模型至少一项请求配额为 0。"
    defaults = {400: "请检查请求格式、模型支持的输入和凭据。", 401: "请检查 Gemini API Key。",
                403: "请检查 API Key 权限与模型可用性。", 404: "请检查模型 ID 和该模型的访问权限。",
                413: "请缩小输入图片后重试。", 429: "请检查配额，稍后重试。"}
    flags = " / ".join(v for v in (status, reason) if v)
    suffix = f"，{flags}" if flags else ""
    return f"Gemini 请求失败（HTTP {exc.code}{suffix}）。{hint or defaults.get(exc.code, '请检查服务状态后重试。')}"


def image_part(data: bytes, mime_type: str) -> dict:
    return {
        "type": "image",
        "mime_type": mime_type,
        "data": base64.b64encode(data).decode("ascii"),
    }


def _post(url: str, body: dict, api_key: str, *, timeout=180, **headers) -> dict:
    if not api_key.strip():
        raise GeminiError("请设置 GEMINI_API_KEY 环境变量。")
    try:
        request = Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                          headers={"Content-Type": "application/json", **headers})
        request.add_unredirected_header("x-goog-api-key", api_key.strip())
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(_MAX_RESPONSE_BYTES + 1)
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise GeminiError("Gemini 响应超过大小上限。")
        result = json.loads(raw)
    except HTTPError as exc:
        raise GeminiError(http_error_summary(exc)) from None
    except (OSError, HTTPException):
        raise GeminiError("未能接收完整的 Gemini 响应，请检查网络连接后重试。") from None
    except (ValueError, RecursionError):
        raise GeminiError("Gemini 请求或响应的编码无效，请检查配置。") from None
    if not isinstance(result, dict):
        raise GeminiError("Gemini 返回的响应格式无效。")
    from . import api_usage
    if url == INTERACTIONS_URL:
        video = body.get("response_format", {}).get("type") == "video"
        if result.get("status") not in ("queued", "in_progress", "running"):
            api_usage.record("gemini", body.get("model"), "video" if video else "vision", result)
    elif url.endswith(":generateContent"):
        api_usage.record("gemini", url.rsplit("/", 1)[-1].split(":")[0], "image", result)
    return result


def _route(model, kind, api_key):
    """Select credentials at the transport boundary, including nested agent calls."""
    from .provider_api import base_url

    state = settings_store.active()
    provider = provider_for(checked_model(model))
    if provider == "gemini" and state.get("version") != 2:
        return None, api_key, model
    connection = state.get("connections", {}).get(provider, {})
    if model not in connection.get("models", {}).get(kind, []):
        raise GeminiError("此模型未通过对应服务的配置校验。")
    key = model_key(model, state)
    if not key:
        raise GeminiError("API 密钥已更改或不可用，请重新测试连接。")
    if provider == "gemini":
        return None, key, model
    return base_url(provider, connection.get("base_url")), key, model.split(":", 1)[1]


def interact(*, api_key: str, model: str, parts: list[dict], response_format: dict, timeout=None) -> list[dict]:
    """Return final model content blocks from one stateless request."""
    provider = provider_for(model)
    base, api_key, model = _route(model, "vision", api_key)
    if base:
        from .provider_api import analyze
        return analyze(base, api_key, model, parts, response_format, timeout, provider=provider)
    result = _post(INTERACTIONS_URL, {
        "model": checked_model(model), "input": parts, "response_format": response_format, "store": False,
    }, api_key, **{"Api-Revision": "2026-05-20"}, **({"timeout":timeout} if timeout is not None else {}))

    if result.get("status") != "completed":
        raise GeminiError("Gemini 未完成本次请求。")
    steps = result.get("steps")
    if not isinstance(steps, list):
        raise GeminiError("Gemini 响应缺少步骤列表。")

    blocks = []
    for step in steps:
        if not isinstance(step, dict) or step.get("type") != "model_output":
            continue
        content = step.get("content")
        if not isinstance(content, list) or not all(isinstance(item, dict) for item in content):
            raise GeminiError("Gemini 模型输出的内容格式无效。")
        blocks.extend(content)
    if not blocks:
        raise GeminiError("Gemini 未返回模型输出。")
    return blocks


def edit_image(
    image_bytes: bytes, mime_type: str, instruction: str, *, api_key: str, model: str
) -> bytes:
    prompt = (
        "根据下面的编辑指令修改提供的游戏截图，返回一张完成编辑的图片。"
        "保留指令范围外的构图、镜头、光照、风格以及已有的界面元素。\n"
        f"编辑指令：{instruction}"
    )
    return generate_from_reference(image_bytes, mime_type, prompt, api_key=api_key, model=model)


def _inline_image(data: bytes, mime_type: str) -> dict:
    return {"inlineData": {"mimeType": mime_type, "data": base64.b64encode(data).decode("ascii")}}


def _generate_image(parts, *, api_key, model, image_config=None):
    provider = provider_for(model)
    base, api_key, model = _route(model, "image", api_key)
    if base:
        from .provider_api import draw
        return draw(base, api_key, model, parts, image_config or {}, provider=provider)
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{checked_model(model)}:generateContent"
    config = {"responseModalities": ["IMAGE"]}
    if image_config:
        config["imageConfig"] = image_config
    result = _post(endpoint, {
        "contents": [{"role": "user", "parts": parts}], "generationConfig": config,
    }, api_key)
    details = {"request_endpoint": endpoint}
    if isinstance(version := result.get("modelVersion"), str) and version:
        details["response_model_version"] = version
    return _generated_image_bytes(result), details


def generate_from_reference(
    image_bytes: bytes, mime_type: str, prompt: str, *, api_key: str, model: str,
    aspect_ratio: str | None = None,
) -> bytes:
    """Generate one image conditioned on the supplied reference and exact prompt."""
    image, _ = generate_from_reference_with_details(
        image_bytes, mime_type, prompt, api_key=api_key, model=model, aspect_ratio=aspect_ratio
    )
    return image


def generate_from_reference_with_details(
    image_bytes: bytes, mime_type: str, prompt: str, *, api_key: str, model: str,
    aspect_ratio: str | None = None,
) -> tuple[bytes, dict]:
    """Make one reference-image draw and retain the provider receipt."""
    parts = [_inline_image(image_bytes, mime_type), {"text": prompt}]
    return _generate_image(parts, api_key=api_key, model=model,
                           image_config={"aspectRatio": aspect_ratio} if aspect_ratio else None)


def generate_with_people_guide(guide, prompt, *, reference, api_key, model, aspect_ratio):
    """A single draw with a pose guide and an optional, separate style reference."""
    parts = [_inline_image(reference, "image/png")] if reference else []
    parts.extend([_inline_image(guide, "image/png"), {"text":prompt}])
    return _generate_image(parts, api_key=api_key, model=model, image_config={"aspectRatio":aspect_ratio})


def generate_image_with_details(prompt: str, *, api_key: str, model: str, aspect_ratio: str = "3:2") -> tuple[bytes, dict]:
    """Request the native text-conditioned image and provider receipt."""
    if not prompt.strip():
        raise GeminiError("Gemini 场景生成需要有效的模型 ID 和提示词。")
    return _generate_image([{"text": prompt}], api_key=api_key, model=model,
                           image_config={"aspectRatio": aspect_ratio})


def generate_image(prompt: str, *, api_key: str, model: str, aspect_ratio: str = "3:2") -> bytes:
    """Request a landscape image from a text-only generateContent message."""
    image, _ = generate_image_with_details(prompt, api_key=api_key, model=model, aspect_ratio=aspect_ratio)
    return as_png(image, preserve_png=True)


def edit_with_mask_reference(
    source_png: bytes, mask_png: bytes, prompt: str, *, api_key: str, model: str
) -> tuple[bytes, dict]:
    """Request one square edit with a separate registered black-and-white guide."""
    parts = [_inline_image(source_png, "image/png"), _inline_image(mask_png, "image/png"), {"text": prompt}]
    return _generate_image(parts, api_key=api_key, model=model,
                           image_config={"aspectRatio": "1:1", "imageSize": "1K"})


def _generated_image_bytes(result: dict) -> bytes:
    candidates = result.get("candidates")
    for candidate in candidates if isinstance(candidates, list) else []:
        if not isinstance(candidate, dict) or candidate.get("finishReason") != "STOP":
            continue
        content = candidate.get("content")
        parts = content.get("parts") if isinstance(content, dict) else None
        for part in parts if isinstance(parts, list) else []:
            if not isinstance(part, dict) or part.get("thought"):
                continue
            inline = part.get("inlineData")
            if not isinstance(inline, dict) or inline.get("mimeType") not in INPUT_FORMATS.values():
                continue
            try:
                raw = base64.b64decode(inline["data"], validate=True)
                with Image.open(BytesIO(raw), formats=list(INPUT_FORMATS)) as image:
                    if image.width * image.height > MAX_PIXELS:
                        raise GeminiError("Gemini 返回的图片超过 1600 万像素。")
                    if getattr(image, "is_animated", False):
                        raise GeminiError("Gemini 返回的图片无法解码为有效的单帧图片。")
                    image.load()
                return raw
            except (KeyError, TypeError, ValueError, OSError, SyntaxError, Image.DecompressionBombError):
                raise GeminiError("Gemini 返回的图片无法解码为有效的单帧图片。") from None
    raise GeminiError("Gemini 未返回完整的场景图片，请检查提示词和图像模型。")
