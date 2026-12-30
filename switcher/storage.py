"""Windows data protection and atomic local file writes."""

from __future__ import annotations

import base64
from contextlib import contextmanager
import json
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import tempfile
import time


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
    atomic_bytes(path, value.encode("utf-8"))


def atomic_bytes(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def exclusive_lock(path: Path, busy: str):
    """A Windows byte-range lock is released by the OS even after abnormal exit."""
    import msvcrt

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        handle.seek(0)
        # Windows can finish releasing an exited process's locks after wait() returns.
        for attempt in range(6):
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if attempt == 5:
                    raise SwitcherError(busy) from None
                time.sleep(0.05)
        # Never unlink a lock file. Closing the handle releases the byte.
        yield


def _read_optional(path: Path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


@contextmanager
def switch_files(root: Path, home: Path):
    """Hold the write lock until launch verification or the entire rollback finishes."""
    with exclusive_lock(root / "switch.lock", "其他操作正在修改账户配置，请稍后重试。"):
        files = (
            home / "auth.json",
            home / "config.toml",
            root / "official.dpapi",
            root / "active-relay.dpapi",
            home / "config.toml.bak",
            root / "original-config.toml",
            root / "original-config.missing",
        )
        before = {path: _read_optional(path) for path in files}
        try:
            yield
        except Exception as error:
            failures = []
            for path, original in before.items():
                try:
                    if _read_optional(path) == original:
                        continue
                    if original is None:
                        path.unlink(missing_ok=True)
                    else:
                        atomic_bytes(path, original)
                except OSError:
                    failures.append(path.name)
            if failures:
                # Do not discard the only usable copy if, for example, auth.json is locked.
                try:
                    snapshot = {
                        str(p): base64.b64encode(b).decode("ascii") if b is not None else None
                        for p, b in before.items()
                    }
                    name = "recovery-" + os.urandom(8).hex() + ".dpapi"
                    atomic_write(root / name, encrypt_key(json.dumps(snapshot)))
                    hint = f"切换前的文件已加密保存到数据目录的 {name}。"
                except (SwitcherError, OSError):
                    hint = "无法保存加密副本，请检查数据目录权限和可用空间。"
                raise SwitcherError(
                    "未能完整回滚（" + "、".join(failures) + "）。" + hint
                ) from None
            if isinstance(error, SwitcherError):
                raise
            raise SwitcherError("操作失败，已恢复切换前的配置和认证文件。") from error
