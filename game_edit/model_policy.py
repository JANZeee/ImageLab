"""Model selection for the workbench, CLI and production agents."""

import os
import re

from .gemini_credential import key_fingerprint, resolve_key
from . import settings_store

DEFAULT_IMAGE_MODEL = "gemini-nano-banana-2.1"
DEFAULT_VISION_MODEL = "gemini-3.1-flash-lite"
DEFAULT_PROFILE = "baseline"
IMAGE_ROLES = ("generation", "edit", "removal")
VISION_ROLES = ("planner", "review", "recheck")
EXTERNAL = {"openai": "OPENAI_API_KEY", "deepseek": "DEEPSEEK_API_KEY", "compatible": "IMAGELAB_API_KEY"}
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
    if isinstance(value, str) and ":" in value:
        provider, name = value.split(":", 1)
        if provider in EXTERNAL and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", name):
            return value
        raise ValueError("无效的模型 ID。")
    if not isinstance(value, str) or not re.fullmatch(r"nano-banana|(?:gemini-|nano-banana-)[A-Za-z0-9][A-Za-z0-9._-]{0,100}", value):
        raise ValueError("请指定 Gemini 模型 ID。")
    return value


def provider_for(model):
    return model.split(":", 1)[0] if ":" in model else "gemini"


def profiles(state):
    if state.get("version") == 2:
        return state["connections"]
    if state.get("version") != 1:
        return {}
    return {"gemini": {k: v for k, v in state.items() if k not in ("version", "roles", "revision", "_request_key")}}


def credential(provider, profile):
    if provider == "gemini":
        return resolve_key(profile)
    if profile.get("protected_key"):
        return settings_store.unseal(profile["protected_key"]), "workbench"
    key = os.getenv(EXTERNAL[provider], "").strip()
    if provider == "compatible" and profile.get("base_url") != os.getenv("IMAGELAB_BASE_URL", "").rstrip("/"):
        return "", "none"
    return (key, "environment") if key else ("", "none")


def model_key(model, state=None):
    state = settings_store.active() if state is None else state
    provider = provider_for(model)
    if state.get("version") != 2 and provider == "gemini":
        return resolve_key(state)[0]
    profile = profiles(state).get(provider, {})
    key, _ = credential(provider, profile)
    if not key or key_fingerprint(key) != profile.get("key_hash"):
        return ""
    return key


def image_key(role, default_key):
    if settings_store.active().get("version") == 2:
        return model_key(image_model(role))
    return default_key()


def gemini_key():
    """Default vision credential for legacy callers. Adapters bind each call to its own route."""
    return model_key(vision_model("review"))


def model_profile():
    name = os.getenv("GEMINI_MODEL_PROFILE", "").strip() or DEFAULT_PROFILE
    if name not in MODEL_PROFILES:
        raise ValueError("GEMINI_MODEL_PROFILE 必须是 baseline 或 quality。")
    return name


def _selected(role):
    state = settings_store.active()
    if state.get("version") == 2:
        return state["roles"].get(role)
    if state.get("roles") and (state.get("protected_key") or state.get("key_hash") == key_fingerprint(resolve_key(state)[0])):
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
    roles = {
        **{role: image_model(role) for role in IMAGE_ROLES},
        **{role: vision_model(role) for role in VISION_ROLES},
    }
    providers = {provider_for(model) for model in roles.values()}
    return {"provider": next(iter(providers)) if len(providers) == 1 else "mixed", **roles}
