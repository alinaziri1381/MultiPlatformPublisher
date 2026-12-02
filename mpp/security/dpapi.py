from __future__ import annotations

import ctypes
import os
import threading

_LOCK = threading.Lock()
_BLOB_TYPE = None


class DPAPIUnavailable(RuntimeError):
    pass


def is_windows() -> bool:
    return os.name == "nt"


def _blob_type():
    """Return one shared DATA_BLOB class (ctypes pointer identity matters)."""
    global _BLOB_TYPE
    if _BLOB_TYPE is None:
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

        _BLOB_TYPE = DATA_BLOB
    return _BLOB_TYPE


def _blob(data: bytes):
    blob_type = _blob_type()
    buf = ctypes.create_string_buffer(data, len(data))
    return blob_type(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte))), buf


def _crypt32():
    from ctypes import wintypes

    blob_type = _blob_type()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(blob_type), wintypes.LPCWSTR, ctypes.POINTER(blob_type),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(blob_type),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(blob_type), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(blob_type),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(blob_type),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return crypt32, kernel32


def protect(data: bytes) -> bytes:
    if not is_windows():
        raise DPAPIUnavailable("DPAPI is only available on Windows")
    with _LOCK:
        blob_type = _blob_type()
        crypt32, kernel32 = _crypt32()
        src, _keep = _blob(data)
        out = blob_type()
        if not crypt32.CryptProtectData(
            ctypes.byref(src), "mpp", None, None, None, 0, ctypes.byref(out)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            kernel32.LocalFree(out.pbData)


def unprotect(blob: bytes) -> bytes:
    if not is_windows():
        raise DPAPIUnavailable("DPAPI is only available on Windows")
    with _LOCK:
        blob_type = _blob_type()
        crypt32, kernel32 = _crypt32()
        src, _keep = _blob(blob)
        out = blob_type()
        if not crypt32.CryptUnprotectData(
            ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            kernel32.LocalFree(out.pbData)
