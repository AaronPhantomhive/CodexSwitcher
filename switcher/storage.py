"""Windows data protection and atomic local file writes."""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import tempfile


class SwitcherError(Exception):
    """An actionable error that contains no credentials."""


class Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _crypt(value: bytes, decrypt: bool = False) -> bytes:
    if sys.platform != "win32":
        raise SwitcherError("此版本使用 Windows 系统加密，请在 Windows 上保存账户。")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    buffer = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
    source, result = Blob(len(value), buffer), Blob()
    function = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    function.argtypes = [
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(Blob),
    ]
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise SwitcherError(
            "Windows 无法解密此密钥，请在当前 Windows 账户下重新输入。"
            if decrypt
            else "Windows 系统加密失败，密钥未保存。"
        )
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(result.pbData, ctypes.c_void_p))


def encrypt_key(value: str) -> str:
    return (
        "dpapi:" + base64.b64encode(_crypt(value.encode("utf-8"))).decode("ascii") if value else ""
    )


def decrypt_key(value: str) -> str:
    if not value:
        return ""
    if not value.startswith("dpapi:"):
        raise SwitcherError("此密钥使用了旧的存储格式，请重新输入后保存。")
    try:
        return _crypt(base64.b64decode(value[6:], validate=True), decrypt=True).decode("utf-8")
    except (ValueError, UnicodeError):
        raise SwitcherError("密钥记录无法读取，请重新输入后保存。") from None


def atomic_write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
