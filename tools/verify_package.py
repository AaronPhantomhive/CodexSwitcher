"""Launch the built EXE and close only its own verified test window."""

import ctypes
import os
import tempfile
from ctypes import wintypes
from pathlib import Path
import subprocess
import sys
import time

exe = (
    Path(sys.argv[1]).resolve()
    if len(sys.argv) > 1
    else Path(__file__).resolve().parents[1] / "dist" / "CodexSwitcher-Windows.exe"
)
assert exe.is_file(), "Build the EXE first"
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
sandbox = tempfile.TemporaryDirectory()
environment = dict(
    os.environ, LOCALAPPDATA=sandbox.name, CODEX_HOME=str(Path(sandbox.name) / "codex-home")
)
process = subprocess.Popen(
    [str(exe)], env=environment, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
)
handle = None
try:
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline and not handle:
        windows = []

        @callback_type
        def collect(hwnd, _):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                title = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, title, length + 1)
                if title.value == "Codex Switcher":
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    windows.append((hwnd, pid.value))
            return True

        user32.EnumWindows(collect, 0)
        for hwnd, pid in windows:
            if pid == process.pid:
                handle = hwnd
                break
            parent = subprocess.check_output(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').ParentProcessId",
                ],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                text=True,
                timeout=8,
            ).strip()
            if parent == str(process.pid):
                handle = hwnd
                break
        if process.poll() is not None:
            raise AssertionError("EXE exited before its window was shown")
        time.sleep(0.2)
    assert handle, "No GUI window was created by the built EXE"
    time.sleep(4)
    assert process.poll() is None, "EXE exited unexpectedly"
    user32.PostMessageW(handle, 0x0010, 0, 0)
    code = process.wait(timeout=20)
    assert code == 0, f"EXE exited with code {code}"
    print(
        "Packaged EXE opened a real window and closed normally. Size:",
        round(exe.stat().st_size / 1024 / 1024, 1),
        "MiB",
    )
finally:
    if process.poll() is None:
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            capture_output=True,
            timeout=10,
        )
    sandbox.cleanup()
