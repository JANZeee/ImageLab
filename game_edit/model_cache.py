"""Local ONNX model locations and checks shared by the offline tools."""

import hashlib
import importlib
import os
import stat
import sys
from functools import lru_cache
from pathlib import Path

from . import PRODUCT_NAME


def override_path(name: str, legacy_name: str) -> Path | None:
    value = os.environ.get("RAZERIMAGELAB_" + name) or os.environ.get(legacy_name)
    return Path(value).expanduser().resolve() if value else None


def cached_file(filename: str) -> Path:
    if sys.platform == "darwin":
        from .platform_paths import mac_models_dir
        current = mac_models_dir() / filename
        legacy = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "game-edit-harness/models" / filename
        return legacy if not current.is_file() and legacy.is_file() else current
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        root = Path(os.environ["LOCALAPPDATA"])
        suffix = Path("cache/models") / filename
    else:
        root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        suffix = Path("models") / filename
    current = root / PRODUCT_NAME / suffix
    legacy = root / "game-edit-harness" / suffix
    return legacy if not current.is_file() and legacy.is_file() else current


def install_command(extra: str, module: str) -> str:
    if getattr(sys, "frozen", False):
        return rf".\{PRODUCT_NAME}.exe --install-models"
    return f"uv run --extra {extra} python -m game_edit.{module} --install"


def checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# Keep a complete Windows runtime manifest, its weights and the other local
# models warm together. Each key includes the file's current stat identity.
@lru_cache(maxsize=256)
def _matches(path, identity, expected):
    return checksum(path) == expected


def verified_identity(path: Path, expected: str) -> tuple | None:
    """Bind checks and warmed sessions to the installed model file."""
    try:
        info = path.stat()
        if stat.S_ISREG(info.st_mode):
            identity = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            if _matches(path, identity, expected):
                return identity
    except OSError:
        pass
    return None


def cpu_runtime_available() -> bool:
    try:
        importlib.import_module("numpy")
        ort = importlib.import_module("onnxruntime")
        return "CPUExecutionProvider" in ort.get_available_providers()
    except (AttributeError, ImportError, OSError, RuntimeError, ValueError):
        return False
