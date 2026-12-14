"""Ask Gemini to plan an edit from a source screenshot and a structured prompt."""

import json
from io import BytesIO
from time import perf_counter

from PIL import Image

from . import gemini, model_policy


def planner_model(payload: dict) -> str:
    model = model_policy.vision_model("planner")
    if payload.get("provider", "gemini") not in ("gemini", model_policy.provider_for(model)) or payload.get("model", model) != model:
        raise ValueError("请选择已配置的规划模型。")
    return model


def plan_from_image(preview_jpeg: bytes, prompt: str, schema: dict, *, model: str) -> dict:
    blocks = gemini.interact(
        api_key=model_policy.gemini_key(),
        model=model,
        parts=[{"type": "text", "text": prompt}, gemini.image_part(preview_jpeg, "image/jpeg")],
        response_format={"type": "text", "mime_type": "application/json", "schema": schema},
    )
    texts = [block.get("text") for block in blocks if block.get("type") == "text"]
    try:
        result = json.loads("".join(texts))
        if not isinstance(result, dict) or result.keys() != schema["properties"].keys():
            raise ValueError()
        return result
    except (TypeError, ValueError, RecursionError) as exc:
        raise gemini.GeminiError("Gemini 未返回有效且完整的编辑计划。") from exc


_BAR_OPERATIONS = ("set_energy", "set_health", "unsupported")
_BAR_SCHEMA = {
    "type": "object",
    "properties": {
        "operation": {"type": "string", "enum": list(_BAR_OPERATIONS)},
        "requested_percent": {"type": "integer", "minimum": 0, "maximum": 100},
    },
    "required": ["operation", "requested_percent"],
    "additionalProperties": False,
}


def infer_bar_plan(before_png: bytes, instruction: str) -> dict:
    model = model_policy.vision_model("planner")
    preview = BytesIO()
    with Image.open(BytesIO(before_png)) as source:
        image = source.convert("RGB")
        image.thumbnail((768, 512), Image.Resampling.LANCZOS)
        image.save(preview, format="JPEG", quality=90)
    prompt = (
        "你是游戏截图编辑意图规划器。根据图像与用户请求输出工具操作和目标数值。"
        "将用户明确期望的最终百分比填入 requested_percent。能量条用 set_energy，血条用 set_health。"
        "无法识别时填 unsupported。\n用户请求：" + instruction
    )
    start = perf_counter()
    result = plan_from_image(preview.getvalue(), prompt, _BAR_SCHEMA, model=model)
    operation, percent = result["operation"], result["requested_percent"]
    if operation not in _BAR_OPERATIONS or type(percent) is not int or not 0 <= percent <= 100:
        raise gemini.GeminiError("Gemini 未返回有效且完整的编辑计划。")
    if operation == "unsupported":
        raise ValueError("Gemini 无法识别该指令对应的血条或能量条。")
    return {
        "provider": model_policy.provider_for(model),
        "model": model,
        "elapsed_ms": round(1000 * (perf_counter() - start)),
        "target_kind": {"set_energy": "energy", "set_health": "health"}[operation],
        "requested_percent": percent,
    }
