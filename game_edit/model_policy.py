"""Model selection for the workbench, CLI and production agents."""

import os
import re

from .gemini_credential import gemini_key, key_fingerprint
from . import settings_store

DEFAULT_IMAGE_MODEL = "gemini-nano-banana-2.1"
DEFAULT_VISION_MODEL = "gemini-3.1-flash-lite"
DEFAULT_PROFILE = "baseline"
IMAGE_ROLES = ("generation", "edit", "removal")
VISION_ROLES = ("planner", "review", "recheck")
MODEL_PROFILES = {
    "baseline": {
        **dict.fromkeys(IMAGE_ROLES, DEFAULT_IMAGE_MODEL),
        **dict.fromkeys(VISION_ROLES, DEFAULT_VISION_MODEL),
    },
    "quality": {
        "generation": DEFAULT_IMAGE_MODEL,
        "edit": DEFAULT_IMAGE_MODEL,
        "removal": "gemini-3-pro-image",
        "planner": "gemini-4-argon",
        "review": DEFAULT_VISION_MODEL,
        "recheck": "gemini-4-argon",
    },
}


def checked_model(value):
    if not isinstance(value, str) or not re.fullmatch(r"nano-banana|(?:gemini-|nano-banana-)[A-Za-z0-9][A-Za-z0-9._-]{0,100}", value):
        raise ValueError("请指定 Gemini 模型 ID。")
    return value


def model_profile():
    name = os.getenv("GEMINI_MODEL_PROFILE", "").strip() or DEFAULT_PROFILE
    if name not in MODEL_PROFILES:
        raise ValueError("GEMINI_MODEL_PROFILE 必须是 baseline 或 quality。")
    return name


def _selected(role):
    state = settings_store.active()
    if state.get("roles") and (state.get("protected_key") or state.get("key_hash") == key_fingerprint(gemini_key())):
        return checked_model(state["roles"][role])
    return None


def image_model(role="edit"):
    if role not in IMAGE_ROLES:
        raise ValueError("未知图像模型角色。")
    if saved := _selected(role):
        return saved
    default = MODEL_PROFILES[model_profile()][role]
    model = os.getenv(f"GEMINI_{role.upper()}_MODEL", "").strip() or os.getenv("GEMINI_IMAGE_MODEL", "").strip()
    return checked_model(model or default)


def vision_model(role="review"):
    if role not in VISION_ROLES:
        raise ValueError("未知视觉模型角色。")
    if saved := _selected(role):
        return saved
    default = MODEL_PROFILES[model_profile()][role]
    model = os.getenv(f"GEMINI_{role.upper()}_MODEL", "").strip()
    if role == "recheck" and not model:
        model = os.getenv("GEMINI_REVIEW_MODEL", "").strip()
    return checked_model(model or default)


def agent_models():
    return {
        "provider": "gemini",
        **{role: image_model(role) for role in IMAGE_ROLES},
        **{role: vision_model(role) for role in VISION_ROLES},
    }
