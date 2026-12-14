"""Single-image generation and editing through the OpenAI Images API."""

import base64
import json
from http.client import HTTPException
from io import BytesIO
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from PIL import Image

from .catalog import MAX_PIXELS

DEFAULT_MODEL = "gpt-image-2.6-sunburst"
EDITS_URL = "https://api.openai.com/v1/images/edits"
GENERATIONS_URL = "https://api.openai.com/v1/images/generations"
_MAX_RESPONSE_BYTES = 64 * 1024 * 1024
_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


class OpenAIImageError(RuntimeError):
    """The edit request failed or did not produce a usable image."""


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _edit_request(image_bytes, mime_type, instruction, api_key, model, *, background, size, quality, mask_png=None,
                  endpoint=EDITS_URL, guides=()):
    if not api_key.strip():
        raise OpenAIImageError("请设置 OPENAI_API_KEY 环境变量。")
    if not model.strip():
        raise OpenAIImageError("请指定可用的 OpenAI 图像模型 ID。")
    if not instruction.strip():
        raise OpenAIImageError("请输入编辑意图。")
    if mime_type not in _EXTENSIONS or not image_bytes:
        raise OpenAIImageError("请提供 PNG、JPEG 或 WebP 截图。")

    boundary = uuid4().hex
    parts: list[bytes] = []
    fields = {"model": model, "prompt": instruction, "output_format": "png",
              "background": background, "size": size, "quality": quality}
    for name, value in fields.items():
        if value is None:
            continue
        field = f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
        parts.append(field.encode("utf-8"))
    images = [(image_bytes, mime_type)]
    images.extend((base64.b64decode(row["data"]), row["mimeType"]) for row in guides)
    field_name = "image[]" if guides else "image"
    for index, (raw, mime) in enumerate(images):
        stem = f"guide-{index}" if index else "screenshot"
        filename = f"{stem}.{_EXTENSIONS[mime]}"
        file_header = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        )
        parts.extend((file_header.encode("ascii"), raw, b"\r\n"))
    if mask_png is not None:
        try:
            with Image.open(BytesIO(image_bytes)) as source, Image.open(BytesIO(mask_png), formats=["PNG"]) as mask:
                if source.size != mask.size or "A" not in mask.getbands() or mask.getchannel("A").getextrema() != (0, 255):
                    raise OpenAIImageError("编辑掩膜须与输入图像同尺寸，同时包含透明编辑区和不透明保护区。")
        except (OSError, ValueError, Image.DecompressionBombError):
            raise OpenAIImageError("无法读取图像或 PNG 编辑掩膜。") from None
        mask_header = (f'--{boundary}\r\nContent-Disposition: form-data; name="mask"; filename="mask.png"\r\n'
                       "Content-Type: image/png\r\n\r\n")
        parts.extend((mask_header.encode("ascii"), mask_png, b"\r\n"))
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    request = Request(endpoint, data=b"".join(parts), method="POST", headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Accept": "application/json",
    })
    request.add_unredirected_header("Authorization", f"Bearer {api_key.strip()}")
    return request


def _decode_image(raw: bytes, *, model=None, provider=None) -> bytes:
    try:
        result = json.loads(raw)
    except (ValueError, RecursionError):
        raise OpenAIImageError("OpenAI 返回了无效的 JSON 响应。") from None
    from . import api_usage
    api_usage.record(provider, model, "image", result)
    data = result.get("data") if isinstance(result, dict) else None
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise OpenAIImageError("OpenAI 未返回图片。")
    encoded = data[0].get("b64_json")
    if not isinstance(encoded, str) or not encoded:
        raise OpenAIImageError("OpenAI 返回的图片缺少内联数据。")
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
        with Image.open(BytesIO(image_bytes), formats=["PNG"]) as image:
            if image.width * image.height > MAX_PIXELS or image.is_animated:
                raise OpenAIImageError("OpenAI 返回的图片须为 1600 万像素以内的单帧 PNG。")
            image.verify()
        # Reopen after checking PNG chunk integrity to decode the compressed pixels.
        with Image.open(BytesIO(image_bytes), formats=["PNG"]) as image:
            image.load()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        raise OpenAIImageError("OpenAI 返回的图片无法解码为有效的 PNG。") from None
    return image_bytes


def _send(request: Request, *, model, provider=None) -> bytes:
    try:
        with build_opener(_NoRedirects()).open(request, timeout=300) as response:
            raw = response.read(_MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        hints = {
            400: "请检查输入图片、指令和模型 ID。",
            401: "请检查 OPENAI_API_KEY。",
            403: "请检查项目权限与模型可用性。",
            404: "请检查模型 ID 和该模型的访问权限。",
            413: "请缩小输入图片。",
            429: "请检查项目额度和速率限制。",
        }
        exc.close()
        raise OpenAIImageError(f"OpenAI 请求失败（HTTP {exc.code}）。{hints.get(exc.code, '')}") from None
    except (OSError, HTTPException):
        raise OpenAIImageError("未能接收完整的 OpenAI 响应，请检查网络连接。") from None
    except ValueError:
        raise OpenAIImageError("OpenAI 请求编码无效，请检查配置。") from None
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise OpenAIImageError("OpenAI 响应超过大小上限。")
    if not provider:
        provider = "openai" if request.full_url in (EDITS_URL, GENERATIONS_URL) else "compatible"
    return _decode_image(raw, model=model, provider=provider)


def edit_image(
    image_bytes: bytes, mime_type: str, instruction: str, *, api_key: str, model: str,
    background: str | None = None, size: str | None = None, quality: str | None = None, mask_png: bytes | None = None,
    endpoint: str = EDITS_URL, guides=(), provider=None,
) -> bytes:
    """Upload one screenshot and its instruction, returning the edited PNG bytes."""
    request = _edit_request(image_bytes, mime_type, instruction, api_key, model,
                            background=background, size=size, quality=quality, mask_png=mask_png,
                            endpoint=endpoint, guides=guides)
    return _send(request, model=model, provider=provider)


def generate_image(prompt: str, *, api_key: str, model: str, size="1536x1024", endpoint=GENERATIONS_URL, provider=None) -> bytes:
    """Request one landscape PNG from text alone."""
    if not api_key.strip() or not model.strip() or not prompt.strip():
        raise OpenAIImageError("OpenAI 场景生成需要 API Key、模型 ID 和提示词。")
    body = {"model": model, "prompt": prompt, "n": 1, "size": size, "output_format": "png"}
    request = Request(endpoint, data=json.dumps(body).encode(), method="POST",
                      headers={"Content-Type": "application/json", "Accept": "application/json"})
    request.add_unredirected_header("Authorization", f"Bearer {api_key.strip()}")
    return _send(request, model=model, provider=provider)
