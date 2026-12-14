"""OpenAI-compatible model discovery, vision inference and image requests."""
import base64
import json
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from . import openai_images
from .gemini import GeminiError

BASES = {"openai": "https://api.openai.com/v1", "deepseek": "https://api.deepseek.com"}
VISION = re.compile(r"gpt-(?:4o|4\.1|5(?:\.\d+)?)(?:-mini|-nano|-chat-latest)?(?:-\d{4}-\d\d-\d\d)?")
IMAGE = re.compile(r"gpt-image-\d+(?:\.\d+)?(?:-(?:mini|flare|sunburst))?(?:-\d{4}-\d\d-\d\d)?")


def base_url(provider, custom=""):
    if provider in BASES:
        return BASES[provider]
    if provider != "compatible" or not isinstance(custom, str):
        raise ValueError("请选择有效的 API 服务。")
    value = custom.strip().rstrip("/")
    parsed = urlsplit(value)
    local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if (not parsed.hostname or parsed.username is not None or parsed.query or parsed.fragment
            or not re.fullmatch(r"[A-Za-z0-9:/._\[\]~-]{1,400}", value)
            or parsed.scheme != "https" and not (local and parsed.scheme == "http")
            or parsed.port == 0):
        raise ValueError("请填写 HTTPS 服务地址，或本机 HTTP 地址，包含 API 路径。")
    return value


def _json(url, key, body=None, timeout=45):
    request = Request(url, data=None if body is None else json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"})
    request.add_unredirected_header("Authorization", "Bearer " + key)
    try:
        with build_opener(openai_images._NoRedirects()).open(request, timeout=timeout) as response:
            raw = response.read(8_000_001)
        if len(raw) <= 8_000_000:
            result = json.loads(raw)
            if isinstance(result, dict):
                return result
    except HTTPError as exc:
        exc.close()
        raise GeminiError(f"API 请求失败（HTTP {exc.code}），请检查地址、密钥和模型权限。") from None
    except (OSError, HTTPException, ValueError, RecursionError):
        pass
    raise GeminiError("API 连接失败或响应无效。")


def catalog(provider, base, key):
    rows = _json(base + "/models", key).get("data")
    if not isinstance(rows, list):
        raise GeminiError("API 未返回模型列表。")
    names = {row["id"] for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)}
    if provider == "deepseek":
        vision = [name for name in ("deepseek-flash", "deepseek-v4-flash-vision-exp") if name in names]
        images = []
    else:
        vision = sorted(filter(VISION.fullmatch, names), reverse=True)
        images = sorted(filter(IMAGE.fullmatch, names), reverse=True)
    if not vision:
        raise GeminiError("当前账号缺少兼容的视觉模型。")
    return {"image": images, "vision": vision}


def analyze(base, key, model, parts, response_format, timeout=None, *, provider=None):
    content = []
    for part in parts:
        if part["type"] == "image":
            uri = f"data:{part['mime_type']};base64,{part['data']}"
            content.append({"type": "image_url", "image_url": {"url": uri}})
        elif part["type"] == "text":
            content.append({"type": "text", "text": part["text"]})
        else:
            raise GeminiError("视觉接口不支持此输入类型。")
    schema = response_format.get("schema", {})
    content.append({"type": "text", "text": "Return only JSON matching this schema:\n" + json.dumps(schema)})
    body = {"model": model, "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_object"}}
    if base == BASES["deepseek"]:
        body["thinking"] = {"type": "disabled"}
    reply = _json(base + "/chat/completions", key, body, timeout or 180)
    from . import api_usage
    vendor = provider or next((k for k, url in BASES.items() if base == url), "compatible")
    api_usage.record(vendor, model, "vision", reply)
    try:
        choice = reply["choices"][0]
        text = choice["message"]["content"]
        if choice.get("finish_reason") in (None, "stop") and isinstance(text, str):
            json.loads(text)
            return [{"type": "text", "text": text}]
    except (KeyError, ValueError, TypeError, IndexError, RecursionError):
        pass
    raise GeminiError("视觉模型未返回完整的 JSON。")


def draw(base, key, model, parts, config, *, provider=None):
    images = [part["inlineData"] for part in parts if "inlineData" in part]
    prompt = "\n".join(part["text"] for part in parts if "text" in part)
    ratio = config.get("aspectRatio")
    sizes = {"1:1": "1024x1024", "3:2": "1536x1024", "2:3": "1024x1536"}
    if model.startswith("gpt-image-2"):
        sizes.update({"16:9": "1536x864", "9:16": "864x1536", "4:3": "1536x1152"})
    size = sizes.get(ratio, "auto")
    try:
        if images:
            first, *guides = images
            endpoint = base + "/images/edits"
            data = openai_images.edit_image(
                base64.b64decode(first["data"]), first["mimeType"], prompt, api_key=key, model=model,
                size=size, endpoint=endpoint, guides=guides, provider=provider)
        else:
            endpoint = base + "/images/generations"
            data = openai_images.generate_image(prompt, api_key=key, model=model, size=size, endpoint=endpoint, provider=provider)
    except openai_images.OpenAIImageError as exc:
        raise GeminiError(str(exc)) from None
    return data, {"request_endpoint": endpoint, "requested_size": size}
