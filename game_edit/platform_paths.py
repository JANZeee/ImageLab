"""macOS locations for new installs, respecting legacy source checkouts."""

import os
from pathlib import Path

from . import PRODUCT_NAME


def mac_data_root() -> Path:
    return Path.home() / "Library" / "Application Support" / PRODUCT_NAME


def _existing_or_new(variable, default, subdir):
    override = os.environ.get(variable)
    root = Path(override).expanduser() if override else Path.home() / default
    old = root / PRODUCT_NAME
    new = mac_data_root()
    if override or (not (new / subdir).exists() and (old / subdir).exists()):
        return old
    return new


def mac_runs_dir():
    root = _existing_or_new("XDG_DATA_HOME", ".local/share", "runs")
    old_profile = Path.home() / ".local/share" / PRODUCT_NAME / "workbench.json"
    if not os.environ.get("XDG_DATA_HOME") and not (root / "workbench.json").exists() and old_profile.is_file():
        root = old_profile.parent
    return root / "runs"


def mac_settings_dir():
    return _existing_or_new("XDG_CONFIG_HOME", ".config", "settings") / "settings"


def mac_models_dir():
    # Downloaded weights should survive an OS cache purge.
    return _existing_or_new("XDG_CACHE_HOME", ".cache", "models") / "models"
