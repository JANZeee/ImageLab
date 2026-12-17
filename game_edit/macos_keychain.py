"""Local generic passwords via macOS Security.framework. No shell or plaintext files."""

import ctypes as ct
import hashlib
import sys
import threading
from contextlib import ExitStack, contextmanager, suppress
from functools import cache


NOT_FOUND = -25300
DUPLICATE = -25299
CLI_ACCOUNT = "GeminiAPIKey"
_P = ct.c_void_p


def service(directory=None):
    """Use a separate namespace for each settings directory and for CLI enrollment."""
    if directory is None:
        return "RAZERImageLab CLI"
    suffix = hashlib.sha256(bytes(directory.resolve())).hexdigest()[:24]
    return "RAZERImageLab " + suffix


@cache
def _frameworks():
    if sys.platform != "darwin":
        raise OSError("macOS Keychain is unavailable.")
    root = "/System/Library/Frameworks/"
    cf = ct.CDLL(root + "CoreFoundation.framework/CoreFoundation")
    sec = ct.CDLL(root + "Security.framework/Security")
    for fn, result, args in (
        (cf.CFStringCreateWithCString, _P, (_P, ct.c_char_p, ct.c_uint32)),
        (cf.CFDataCreate, _P, (_P, _P, ct.c_ssize_t)),
        (cf.CFDataGetLength, ct.c_ssize_t, (_P,)),
        (cf.CFDataGetBytePtr, _P, (_P,)),
        (cf.CFDictionaryCreate, _P, (_P, ct.POINTER(_P), ct.POINTER(_P), ct.c_ssize_t, _P, _P)),
        (cf.CFRelease, None, (_P,)),
        (sec.SecItemCopyMatching, ct.c_int32, (_P, ct.POINTER(_P))),
        (sec.SecItemAdd, ct.c_int32, (_P, ct.POINTER(_P))),
        (sec.SecItemUpdate, ct.c_int32, (_P, _P)),
        (sec.SecItemDelete, ct.c_int32, (_P,)),
    ):
        fn.restype = result
        fn.argtypes = args
    return cf, sec


def _check(status):
    if status:
        raise OSError(f"macOS Keychain operation failed (OSStatus {status}).")


def _item(action, namespace, account, key=None):
    cf, sec = _frameworks()
    with ExitStack() as lifetime:
        def own(ref):
            if not ref:
                raise OSError("macOS Keychain returned an invalid object.")
            lifetime.callback(cf.CFRelease, ref)
            return ref

        def string(value):
            return own(cf.CFStringCreateWithCString(None, value.encode("utf-8"), 0x08000100))

        def dictionary(fields):
            count = len(fields)
            keys = (_P * count)(*(_P.in_dll(sec, name).value for name in fields))
            values = (_P * count)(*fields.values())
            return own(cf.CFDictionaryCreate(
                None, keys, values, count,
                ct.byref(ct.c_char.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")),
                ct.byref(ct.c_char.in_dll(cf, "kCFTypeDictionaryValueCallBacks")),
            ))

        fields = {"kSecClass": _P.in_dll(sec, "kSecClassGenericPassword").value,
                  "kSecAttrService": string(namespace), "kSecAttrAccount": string(account)}
        if action == "get":
            fields["kSecReturnData"] = _P.in_dll(cf, "kCFBooleanTrue").value
            result = _P()
            status = sec.SecItemCopyMatching(dictionary(fields), ct.byref(result))
            if status == NOT_FOUND:
                return ""
            _check(status)
            data = own(result)
            size = cf.CFDataGetLength(data)
            ptr = cf.CFDataGetBytePtr(data)
            if not ptr or not 0 < size <= 2560:
                raise OSError("Invalid macOS Keychain item.")
            try:
                return ct.string_at(ptr, size).decode("ascii")
            except UnicodeError:
                raise OSError("Invalid macOS Keychain item.") from None
        if action == "delete":
            status = sec.SecItemDelete(dictionary(fields))
            if status != NOT_FOUND:
                _check(status)
            return
        if action not in ("add", "replace") or not key or not key.isascii():
            raise ValueError("Invalid macOS Keychain request.")
        buffer = ct.create_string_buffer(key.encode("ascii"))
        lifetime.callback(ct.memset, buffer, 0, len(buffer))
        secret = {"kSecValueData": own(cf.CFDataCreate(None, buffer, len(key)))}
        status = sec.SecItemAdd(dictionary({**fields, **secret}), None)
        if status == DUPLICATE and action == "replace":
            status = sec.SecItemUpdate(dictionary(fields), dictionary(secret))
        _check(status)


def get(namespace, account):
    return _item("get", namespace, account)


def put(namespace, account, key, *, replace=False):
    _item("replace" if replace else "add", namespace, account, key)


def delete(namespace, account):
    _item("delete", namespace, account)


# A running job may first access its old key long after the settings file was
# replaced. Delay removal until all jobs using existing snapshots have exited.
_lock = threading.Lock()
_readers = 0
_retired = set()


def retire(namespace, account):
    with _lock:
        if _readers:
            _retired.add((namespace, account))
            return
    with suppress(OSError):
        delete(namespace, account)


@contextmanager
def snapshot():
    global _readers
    with _lock:
        _readers += 1
    try:
        yield
    finally:
        with _lock:
            _readers -= 1
            pending = list(_retired) if not _readers else []
            _retired.difference_update(pending)
        for namespace, account in pending:
            with suppress(OSError):
                delete(namespace, account)
