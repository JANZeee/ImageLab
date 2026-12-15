"""Shared access for local servers, exclusive access for offline snapshots."""

import os
from contextlib import contextmanager

from . import storage_path


@contextmanager
def workspace_lock(runs, *, exclusive: bool):
    path = storage_path(runs) / ".workspace.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    # The OS releases the byte-range lock on close, including abnormal exit.
    with path.open("a+b") as handle:
        if os.name == "nt":
            import ctypes
            import msvcrt
            from ctypes import wintypes

            class Overlapped(ctypes.Structure):
                _fields_ = [("internal", ctypes.c_size_t), ("high", ctypes.c_size_t),
                            ("offset", wintypes.DWORD), ("upper", wintypes.DWORD),
                            ("event", wintypes.HANDLE)]

            lock = ctypes.WinDLL("kernel32", use_last_error=True).LockFileEx
            lock.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                             wintypes.DWORD, ctypes.POINTER(Overlapped)]
            lock.restype = wintypes.BOOL
            if not lock(msvcrt.get_osfhandle(handle.fileno()), 3 if exclusive else 1,
                        0, 1, 0, ctypes.byref(Overlapped())):
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            import fcntl

            mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            fcntl.flock(handle, mode | fcntl.LOCK_NB)
        yield
