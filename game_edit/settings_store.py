"""Atomic per-user settings with Windows DPAPI or macOS Keychain protection."""

import base64
import ctypes
import hashlib
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from ctypes import wintypes
from pathlib import Path
from uuid import uuid4


SETTINGS_DIR_ENV = "RAZERIMAGELAB_SETTINGS_DIR"
request_state = ContextVar("razer_agent_settings", default=None)


def directory():
    override = os.getenv(SETTINGS_DIR_ENV)
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "darwin":
        from .platform_paths import mac_settings_dir
        return mac_settings_dir()
    base = os.getenv("LOCALAPPDATA") or os.getenv("XDG_CONFIG_HOME")
    if not base:
        try:
            home = Path.home()
        except RuntimeError:
            raise FileNotFoundError("无法定位当前用户的设置目录。") from None
        base = home / ("AppData/Local" if os.name == "nt" else ".config")
    return Path(base) / "RAZERImageLab" / "settings"


def read():
    try:
        raw = (directory() / "agents.json").read_bytes()
    except FileNotFoundError:
        return {}
    try:
        state = json.loads(raw)
        from .model_policy import EXTERNAL, IMAGE_ROLES, VISION_ROLES, checked_model, provider_for
        if isinstance(state, dict) and state.get("version") == 2:
            connections = state["connections"]
            roles = state["roles"]
            if not (isinstance(connections, dict) and connections and isinstance(roles, dict)
                    and isinstance(state["revision"], str) and state["revision"]):
                raise ValueError
            if state["last_provider"] not in connections or not set(VISION_ROLES).issubset(roles):
                raise ValueError
            for provider, profile in connections.items():
                if provider not in {"gemini", *EXTERNAL} or not isinstance(profile, dict):
                    raise ValueError
                if not all(isinstance(profile[k], str) and profile[k] for k in ("key_hash", "verified_at", "probe_model")):
                    raise ValueError
                if provider in EXTERNAL:
                    from .provider_api import base_url
                    if base_url(provider, profile["base_url"]) != profile["base_url"]:
                        raise ValueError
                if not profile["models"]["vision"] or ("protected_key" in profile and not isinstance(profile["protected_key"], str)):
                    raise ValueError
                if profile.get("credential_source") == "workbench" and not profile.get("protected_key"):
                    raise ValueError
                for kind in ("image", "vision"):
                    names = profile["models"][kind]
                    if not isinstance(names, list) or any(provider_for(checked_model(m)) != provider for m in names):
                        raise ValueError
            for role, model in roles.items():
                provider = provider_for(checked_model(model))
                if role not in IMAGE_ROLES + VISION_ROLES or model not in connections[provider]["models"][
                        "image" if role in IMAGE_ROLES else "vision"]:
                    raise ValueError
            return state
        if isinstance(state, dict) and state.get("version") == 1:
            roles, models = state["roles"], state["models"]
            if (isinstance(roles, dict) and roles.keys() == set(IMAGE_ROLES + VISION_ROLES)
                    and isinstance(models, dict) and all(isinstance(models.get(kind), list)
                    and models[kind] for kind in ("vision", "image"))
                    and all(checked_model(model) in models["image" if role in IMAGE_ROLES else "vision"]
                            for role, model in roles.items())
                    and all(isinstance(state.get(k), str) and state[k]
                            for k in ("revision", "key_hash", "verified_at", "probe_model"))
                    and (state.get("credential_source") != "workbench" or state.get("protected_key"))):
                return state
    except (KeyError, TypeError, ValueError, RecursionError):
        pass
    # A damaged profile must not silently borrow a different account. Its
    # content revision still lets a deliberate re-enrollment replace it safely.
    return {"damaged": True, "revision": "damaged-" + hashlib.sha256(raw).hexdigest()}


def active():
    state = request_state.get()
    return read() if state is None else state


def write(state):
    from .workflow import publish_path

    parent = directory()
    parent.mkdir(parents=True, exist_ok=True)
    path = None
    try:
        with tempfile.NamedTemporaryFile(dir=parent, delete=False) as handle:
            path = Path(handle.name)
            handle.write(json.dumps(state, ensure_ascii=False, allow_nan=False).encode())
            handle.flush()
            os.fsync(handle.fileno())
        # A short Windows sharing lock must not repeat a successful API probe.
        publish_path(path, parent / "agents.json", replace=True)
    finally:
        if path is not None:
            path.unlink(missing_ok=True)


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def _protect(data, encrypt):
    if sys.platform != "win32":
        raise OSError("此平台不支持本地凭据存储，可配置对应服务的环境变量后测试。")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    operation.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob),
                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    operation.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    output = _Blob()
    buf = ctypes.create_string_buffer(data, len(data))
    source = _Blob(len(data), ctypes.addressof(buf))
    try:
        if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
            raise OSError("Windows 无法加密或读取此用户的工作台凭据。")
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.memset(buf, 0, len(buf))
        if output.data:
            ctypes.memset(output.data, 0, output.size)
            kernel.LocalFree(output.data)


def _keychain_account(encoded):
    if isinstance(encoded, str) and re.fullmatch(r"keychain:v1:[a-f0-9]{32}", encoded):
        return encoded.rsplit(":", 1)[1]
    return None


def credential_snapshot():
    if sys.platform == "darwin":
        from . import macos_keychain
        return macos_keychain.snapshot()
    return nullcontext()


def seal(key):
    if sys.platform == "darwin":
        from . import macos_keychain
        account = uuid4().hex
        macos_keychain.put(macos_keychain.service(directory()), account, key)
        return "keychain:v1:" + account
    return base64.b64encode(_protect(key.encode("ascii"), True)).decode("ascii")


def unseal(encoded):
    if sys.platform == "darwin":
        from . import macos_keychain
        account = _keychain_account(encoded)
        if account and (key := macos_keychain.get(macos_keychain.service(directory()), account)):
            return key
        raise OSError("macOS 无法读取此用户的工作台凭据。")
    try:
        return _protect(base64.b64decode(encoded, validate=True), False).decode("ascii")
    except (TypeError, ValueError):
        raise OSError("Windows 无法读取此用户的工作台凭据。") from None


def _retire(encoded):
    if sys.platform == "darwin" and (account := _keychain_account(encoded)):
        from . import macos_keychain
        macos_keychain.retire(macos_keychain.service(directory()), account)


@contextmanager
def enrolled_key(key, previous):
    """Publish a fresh Keychain reference only when the settings commit succeeds."""
    if not key:
        yield previous
        return
    encoded = seal(key)
    try:
        if unseal(encoded) != key:
            raise OSError("无法核对保存后的工作台凭据。")
        yield encoded
    except BaseException:
        _retire(encoded)
        raise
    else:
        _retire(previous)
