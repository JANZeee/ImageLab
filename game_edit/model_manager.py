"""Per-user, local-only model management. Credentials never enter this registry."""
import hashlib
import json
import os
import re
import threading
import time
import zipfile
from pathlib import Path
from uuid import uuid4

from . import inference_runtime, model_cache, model_compat, model_packages as packages, settings_store

_LOCK = threading.RLock()
_JOB = None
ROLES = packages.ROLES
_FIELDS = {
    "install": {"role"}, "verify": {"role"}, "import": {"path", "sha256"},
    "register": {"role", "path", "name", "sha256"},
    "select": {"role", "profile"}, "remove": {"role", "profile"},
}


def _file():
    return settings_store.directory() / "local-models.json"


def _read():
    try:
        # Windows can briefly deny a read while another desktop process
        # publishes its selection. Keep the current choice on persistent errors.
        with _LOCK:
            for attempt in range(6):
                try:
                    state = json.loads(_file().read_text("utf-8-sig"))
                    break
                except PermissionError:
                    if attempt == 5:
                        raise
                    time.sleep(0.01 * 2**attempt)
        if (not isinstance(state, dict) or state.get("schema") != 1
                or not isinstance(state.get("profiles"), dict) or not isinstance(state.get("selected"), dict)
                or not isinstance(state.get("revision"), str)):
            raise ValueError
        return state
    except FileNotFoundError:
        return {"schema": 1, "revision": "0", "profiles": {}, "selected": {}}
    except (ValueError, RecursionError):
        raise ValueError("Cannot read local-models.json. Restore the model settings file.") from None


def builtin_ocr_dir():
    if folder := packages.external_ocr():
        return folder
    folder = packages.managed_ocr()
    if not any((folder / name).exists() for name in packages.OCR_FILES):
        return None
    if not all(model_cache.verified_identity(folder / f.name, f.sha) for f in packages.catalog()["ocr"][2]):
        raise ValueError("PP-OCR files have changed. Reinstall in Model Manager.")
    return folder


def _local_path(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 2048 or not Path(value).is_absolute()
            or value.replace("\\", "/").startswith("//") or ":" in value[2:]
            or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in value)):
        raise ValueError("Use an absolute local path.")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(Path(value).anchor) == 4:
            raise ValueError("Mapped network drives are not supported.")
    path = Path(value).resolve()
    if str(path).startswith("\\\\"):
        raise ValueError("Network shares are not supported.")
    return path


def _inputs(role, path):
    if role != "ocr":
        if path.suffix.lower() != ".onnx":
            raise ValueError("A single .onnx file is required.")
        return {path.name: path}
    files = {name: (path / name).resolve() for name in packages.OCR_FILES}
    if any(not p.is_relative_to(path) for p in files.values()):
        raise ValueError("OCR files must be inside the selected directory.")
    return files


def _checked(role, entry, force=False):
    try:
        files = _inputs(role, _local_path(entry["path"]))
        if files.keys() != entry["files"].keys():
            return "invalid"
        for name, path in files.items():
            if not path.is_file():
                return "missing"
            sha = entry["files"][name]
            if not (model_cache.checksum(path) == sha if force else model_cache.verified_identity(path, sha)):
                return "invalid"
        return "ready"
    except (KeyError, ValueError, OSError, RuntimeError):
        return "invalid"


def active(role):
    """Runtime interface. An invalid custom choice must never select a different model."""
    if role not in ROLES:
        raise ValueError("Unknown model role.")
    state = _read()
    key = state["selected"].get(role, "builtin")
    if key == "builtin":
        return None
    profile = state["profiles"].get(role, {}).get(key)
    if not profile or _checked(role, profile) != "ready":
        raise ValueError(f"Selected {role} model has changed or is unavailable. Check Model Manager.")
    return profile


def _builtin(role, force=False):
    name, version, items = packages.defaults(role)
    files = []
    for item in items:
        path = packages.path_for(role, item.name)
        status = "missing"
        if path.is_file():
            valid = (model_cache.checksum(path) == item.sha if force else
                     model_cache.verified_identity(path, item.sha))
            status = "ready" if valid else "invalid"
        files.append(dict(name=item.name, bytes=item.size, sha256=item.sha, status=status))
    status = max((f["status"] for f in files), key=("ready", "missing", "invalid").index)
    return dict(id=role, name=name, version=version, files=files, status=status,
                bytes=sum(i.size for i in items), adapter=model_compat.ADAPTERS[role],
                downloadable=not packages.external(role))


def snapshot():
    # Reading files can take longer than an install. A final job status must
    # always come with the new registry and file identities, never the old ones.
    with _LOCK:
        job = dict(_JOB) if _JOB else None
    try:
        import onnxruntime
        providers = onnxruntime.get_available_providers()
    except (OSError, ImportError, AttributeError, RuntimeError):
        providers = []
    state = _read()
    models = []
    for role in ROLES:
        profiles = []
        for entry in state["profiles"].get(role, {}).values():
            public = {k: entry[k] for k in ("id", "name", "version", "sha256", "bytes")}
            profiles.append(dict(**public, status=_checked(role, entry)))
        models.append(dict(**_builtin(role), profiles=profiles, active=state["selected"].get(role, "builtin")))
    effective = inference_runtime.providers()
    if effective.get("ocr_detect") and effective.get("ocr_read"):
        effective["ocr"] = " / ".join(dict.fromkeys([effective["ocr_detect"], effective["ocr_read"]]))
    return dict(revision=state["revision"], models=models, providers=providers, effective=effective, job=job)


def _register(role, data, profiles):
    name = data["name"].strip()
    if any(p["name"].casefold() == name.casefold() for p in profiles.values()):
        raise ValueError("Choose a different model name.")
    if len(profiles) >= 32:
        raise ValueError("Remove an unused profile before adding another.")
    path = _local_path(data["path"])
    files = _inputs(role, path)
    if any(not p.is_file() or not 0 < p.stat().st_size <= (4 << 20 if p.suffix == ".txt" else 1 << 30)
           for p in files.values()):
        raise ValueError("Check the model file names and sizes.")
    hashes = {k: model_cache.checksum(p) for k, p in files.items()}
    sha = (hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
           if role == "ocr" else next(iter(hashes.values())))
    if data.get("sha256") and data["sha256"].lower() != sha:
        raise ValueError("Model SHA-256 mismatch.")
    key = uuid4().hex
    entry = dict(id=key, name=name, path=str(path), version=sha[:12], files=hashes, sha256=sha,
                 bytes=sum(p.stat().st_size for p in files.values()))
    model_compat.validate(role, path)
    if _checked(role, entry, force=True) != "ready":
        raise ValueError("Model changed during registration.")
    profiles[key] = entry
    return key


def _apply(state, data, progress):
    from .workflow import write_json
    action, role = data["action"], data.get("role")
    roles = ROLES if role == "all" else (role,)
    if action == "import":
        return packages.install([], progress, _local_path(data["path"]), data.get("sha256", "").lower())
    if action == "install":
        if role == "all":
            roles = [r for r in roles if not packages.external(r)]
        return packages.install(roles, progress)
    if action == "verify":
        errors = []
        for index, r in enumerate(roles):
            status = _builtin(r, force=True)["status"]
            if status == "invalid" or (status == "missing" and role != "all"
                                       and state["selected"].get(r, "builtin") == "builtin"):
                errors.append(r)
            for p in state["profiles"].get(r, {}).values():
                if _checked(r, p, force=True) != "ready":
                    errors.append(r)
            progress(index + 1, len(roles))
        if errors:
            raise ValueError("Check model files: " + ", ".join(sorted(set(errors))))
        return
    profiles = state["profiles"].setdefault(role, {})
    selected = state["selected"]
    key = data.get("profile")
    if action == "register":
        selected[role] = _register(role, data, profiles)
    elif action == "remove":
        if key not in profiles or selected.get(role) == key:
            raise ValueError("Only inactive custom profiles can be removed.")
        del profiles[key]
    elif key == "builtin":
        selected.pop(role, None)
    else:
        if key not in profiles or _checked(role, profiles[key], force=True) != "ready":
            raise ValueError("Profile unavailable. Check the model files.")
        model_compat.validate(role, Path(profiles[key]["path"]))
        selected[role] = key
    state["revision"] = uuid4().hex
    with _LOCK:
        write_json(_file(), state)


def _run(data, job):
    from .layout import _render_lock
    from .catalog import RevisionConflict

    def progress(done, total):
        with _LOCK:
            job.update(done=done, total=total)

    error = None
    try:
        _file().parent.mkdir(exist_ok=True, parents=True)
        with _render_lock(_file().with_suffix(".lock"), "Model Manager is busy."):
            state = _read()
            if data["revision"] != state["revision"]:
                raise ValueError("Settings changed. Refresh Model Manager.")
            _apply(state, data, progress)
    except (zipfile.BadZipFile, json.JSONDecodeError, UnicodeError):
        error = "Invalid model package or metadata."
    except RevisionConflict:
        error = "Model Manager is busy."
    except ValueError as exc:
        error = str(exc)[:240]
    except Exception as exc:
        error = f"Model operation failed ({type(exc).__name__}). Check the files, connection and disk space."
    with _LOCK:
        if error is not None:
            job.update(state="failed", error=error)
        else:
            job.update(state="succeeded", done=job["total"])


def submit(data):
    from .agent_settings import SettingsConflict
    global _JOB
    action = data.get("action")
    role = data.get("role")
    if (not isinstance(action, str) or action not in _FIELDS
            or data.keys() - {"action", "revision"} - _FIELDS[action]
            or not isinstance(data.get("revision"), str)
            or ("role" in _FIELDS[action] and role not in ROLES
                and not (action in ("verify", "install") and role == "all"))):
        raise ValueError("Invalid model request.")
    if "path" in _FIELDS[action]:
        path = _local_path(data.get("path"))
        if action == "import" and path.suffix.lower() != ".zip":
            raise ValueError("Select a model ZIP.")
        if "sha256" in data and (not isinstance(data["sha256"], str)
                                 or not re.fullmatch(r"[0-9a-fA-F]{64}", data["sha256"])):
            raise ValueError("Invalid SHA-256.")
    if action == "register":
        name = data.get("name")
        if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 64
                or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in name)):
            raise ValueError("Enter a model name (1–64 characters).")
    if "profile" in _FIELDS[action] and not isinstance(data.get("profile"), str):
        raise ValueError("Choose a profile.")
    with _LOCK:
        if (_JOB and _JOB["state"] == "running") or data["revision"] != _read()["revision"]:
            raise SettingsConflict("Refresh Model Manager before retrying.")
        _JOB = dict(id=uuid4().hex, action=action, role=role or "all", state="running", done=0, total=0)
        threading.Thread(target=_run, args=(dict(data), _JOB), name="local-model-manager", daemon=True).start()
    return snapshot()
