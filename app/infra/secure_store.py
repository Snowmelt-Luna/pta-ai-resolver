"""Windows DPAPI protected secret storage (user-scoped, machine-bound)."""

from __future__ import annotations

import ctypes
import json
import os
from ctypes import wintypes
from pathlib import Path

from app.infra.config import data_dir


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


class SecretStore:
    """Stores key/value secrets in a DPAPI-encrypted blob under %LOCALAPPDATA%."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_dir() / "secrets.bin"
        if os.name != "nt":
            raise RuntimeError("SecretStore 仅支持 Windows DPAPI")

        self._crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        self._crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DataBlob), wintypes.LPCWSTR, ctypes.POINTER(_DataBlob),
            wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(_DataBlob),
        ]
        self._crypt32.CryptProtectData.restype = wintypes.BOOL
        self._crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_DataBlob), wintypes.LPWSTR, ctypes.POINTER(_DataBlob),
            wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(_DataBlob),
        ]
        self._crypt32.CryptUnprotectData.restype = wintypes.BOOL
        self._kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
        self._kernel32.LocalFree.restype = wintypes.HLOCAL

    def _protect(self, plaintext: bytes) -> bytes:
        src = _DataBlob(len(plaintext), ctypes.cast(ctypes.create_string_buffer(plaintext, len(plaintext)),
                                                    ctypes.POINTER(ctypes.c_ubyte)))
        dst = _DataBlob()
        if not self._crypt32.CryptProtectData(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(dst)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(dst.pbData, dst.cbData)
        finally:
            self._kernel32.LocalFree(dst.pbData)

    def _unprotect(self, ciphertext: bytes) -> bytes:
        src = _DataBlob(len(ciphertext), ctypes.cast(ctypes.create_string_buffer(ciphertext, len(ciphertext)),
                                                    ctypes.POINTER(ctypes.c_ubyte)))
        dst = _DataBlob()
        if not self._crypt32.CryptUnprotectData(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(dst)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(dst.pbData, dst.cbData)
        finally:
            self._kernel32.LocalFree(dst.pbData)

    def _load(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self._unprotect(self.path.read_bytes()).decode("utf-8"))
        except (OSError, ValueError, ctypes.WinError):
            return {}

    def _save(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = self._protect(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(payload)
        os.replace(tmp, self.path)

    def get(self, key: str, default: str = "") -> str:
        return self._load().get(key, default)

    def set(self, key: str, value: str) -> None:
        data = self._load()
        if value:
            data[key] = value
        else:
            data.pop(key, None)
        self._save(data)

    def delete(self, key: str) -> None:
        data = self._load()
        data.pop(key, None)
        self._save(data)
