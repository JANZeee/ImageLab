"""RAZERImageLab local game image studio."""

from hashlib import sha256
from pathlib import Path
import os

PRODUCT_NAME = "RAZERImageLab"
__version__ = "0.18.1"


def workspace_id(runs: Path) -> str:
    """Identify a local data directory at startup without publishing its path."""
    path = os.path.normcase(str(runs.resolve()))
    if os.name == "nt" and path.startswith("\\\\?\\"):
        path = "\\\\" + path[8:] if path.startswith("\\\\?\\unc\\") else path[4:]
    return sha256(os.fsencode(path)).hexdigest()


def storage_path(path: Path) -> Path:
    """Use Win32 extended paths for nested study assets and immutable receipts."""
    resolved = path.resolve()
    name = str(resolved)
    if os.name != "nt" or name.startswith("\\\\?\\"):
        return resolved
    if name.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + name[2:])
    return Path("\\\\?\\" + name)
