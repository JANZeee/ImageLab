"""Resolve Gemini credentials and enroll a Windows or macOS user in a terminal."""

import ctypes
import getpass
import hashlib
import os
import sys
import warnings
from ctypes import wintypes
from functools import cache

from . import settings_store


TARGET_NAME = "RAZERImageLab/GeminiAPIKey"
_GENERIC = 1
_PERSIST_LOCAL_MACHINE = 2
_MAX_BLOB_BYTES = 2560


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.c_void_p),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


@cache
def _wincred():
    if sys.platform != "win32":
        raise OSError("Windows Credential Manager is unavailable")
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    pointer = ctypes.POINTER(_Credential)
    api.CredReadW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(pointer))
    api.CredReadW.restype = wintypes.BOOL
    api.CredWriteW.argtypes = (pointer, wintypes.DWORD)
    api.CredWriteW.restype = wintypes.BOOL
    api.CredFree.argtypes = (ctypes.c_void_p,)
    api.CredFree.restype = None
    return api


def _read_saved_key() -> str:
    if sys.platform == "darwin":
        from . import macos_keychain
        try:
            return macos_keychain.get(macos_keychain.service(), macos_keychain.CLI_ACCOUNT)
        except OSError:
            return ""
    try:
        api = _wincred()
    except OSError:
        return ""
    record = ctypes.POINTER(_Credential)()
    if not api.CredReadW(TARGET_NAME, _GENERIC, 0, ctypes.byref(record)):
        # A missing entry, denied access or a logon without a vault is unconfigured.
        return ""
    try:
        size = record.contents.CredentialBlobSize
        blob = record.contents.CredentialBlob
        if not blob or not 0 < size <= _MAX_BLOB_BYTES:
            return ""
        return ctypes.string_at(blob, size).decode("utf-16-le").strip()
    except UnicodeDecodeError:
        return ""
    finally:
        api.CredFree(record)


def resolve_key(state):
    """Use an explicitly enrolled desktop key before legacy configuration."""
    if state.get("damaged"):
        return "", "none"
    if state.get("version") == 2:
        state = state["connections"].get("gemini", {})
    if state.get("protected_key"):
        return settings_store.unseal(state["protected_key"]), "workbench"
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        key = os.getenv(name, "").strip()
        if key:
            return key, "environment"
    # An explicitly isolated profile never borrows the desktop user's legacy key.
    key = "" if os.getenv(settings_store.SETTINGS_DIR_ENV) else _read_saved_key()
    source = "keychain" if sys.platform == "darwin" else "windows"
    return (key, source) if key else ("", "none")


def gemini_key() -> str:
    state = settings_store.request_state.get()
    if state is None:
        return resolve_key(settings_store.read())[0]
    if "_request_key" not in state:
        state["_request_key"] = resolve_key(state)[0]
    return state["_request_key"]


def key_fingerprint(key):
    return hashlib.sha256(key.encode()).hexdigest() if key else ""


def save_gemini_key(key: str) -> None:
    """Write a generic credential, then verify it directly in the same user's vault."""
    key = key.strip()
    if not key or not key.isascii() or not key.isprintable() or len(key) * 2 > _MAX_BLOB_BYTES:
        raise ValueError("Invalid Gemini credential")
    if sys.platform == "darwin":
        from . import macos_keychain
        macos_keychain.put(macos_keychain.service(), macos_keychain.CLI_ACCOUNT, key, replace=True)
        if _read_saved_key() != key:
            raise OSError("macOS Keychain verification failed")
        return
    raw = bytearray(key, "utf-16-le")
    buffer = (ctypes.c_ubyte * len(raw)).from_buffer(raw)
    record = _Credential(Type=_GENERIC, TargetName=TARGET_NAME, UserName="Gemini",
                         Persist=_PERSIST_LOCAL_MACHINE, CredentialBlobSize=len(raw),
                         CredentialBlob=ctypes.addressof(buffer))
    try:
        if not _wincred().CredWriteW(ctypes.byref(record), 0):
            raise OSError("Windows Credential Manager write failed")
    finally:
        ctypes.memset(buffer, 0, len(raw))
    if _read_saved_key() != key:
        raise OSError("Windows Credential Manager verification failed")


def main() -> int:
    try:
        if sys.platform not in {"win32", "darwin"} or not sys.stdin.isatty():
            raise OSError("Interactive Windows or macOS terminal required")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            key = getpass.getpass("Gemini API key: ")
        save_gemini_key(key)
    except (OSError, ValueError, EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        print("Gemini credential setup failed.", file=sys.stderr)
        return 1
    print("Gemini credential saved and verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
