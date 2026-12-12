"""Re-review a completed candidate without invoking its editor."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .demo import demo_review
from .images import compare_pixels, read_source
from .model_policy import gemini_key, vision_model
from .review import review_edit
from .workflow import write_json


def review_saved(run: Path, mode: str = "auto") -> tuple[Path, str]:
    meta = json.loads((run / "run.json").read_text(encoding="utf-8"))
    if (
        meta.get("input") not in {"source.png", "source.jpg", "source.webp"}
        or meta.get("output") != "edited.png"
    ):
        raise ValueError("该运行缺少可供重审的原图或成图。")
    before, mime = read_source(run / meta["input"])
    after = (run / "edited.png").read_bytes()
    for data, field in ((before, "input_sha256"), (after, "output_sha256")):
        if hashlib.sha256(data).hexdigest() != meta.get(field):
            raise ValueError("图像摘要与原运行不符，无法关联重审报告。")
    pixels = compare_pixels(before, after)
    if mode == "auto":
        mode = "fixture" if meta["editor"] == "local-hud" else "gemini"
    if mode == "fixture":
        result = demo_review(before, after, meta["intent"])
    elif mode == "gemini":
        key = gemini_key()
        if not key:
            raise ValueError("VLM 重审需要 Gemini 凭据。请配置 GEMINI_API_KEY，或在 Windows 运行 python -m game_edit.gemini_credential。")
        result = review_edit(
            before,
            mime,
            after,
            meta["intent"],
            api_key=key,
            model=vision_model("recheck"),
        )
    elif mode == "pixels":
        result = {
            "source": "pixel_comparison",
            "status": "needs_review",
            "annotations": [],
            "reasons": ["已比较图像尺寸与像素；语义编辑效果待复核。"],
        }
    else:
        raise ValueError("未知审查方式。")
    if result["status"] == "pass" and pixels["pixels_identical"]:
        result["status"] = "needs_review"
        result["reasons"].append("图像像素完全相同。")
    folder = run / "reviews"
    folder.mkdir(exist_ok=True)
    path = folder / (uuid4().hex + ".json")
    write_json(
        path,
        {
            **result,
            "mode": mode,
            "pixel_checks": pixels,
            "created_at": datetime.now(UTC).isoformat(),
            "image_sha256": meta["output_sha256"],
        },
    )
    return path, result["status"]
