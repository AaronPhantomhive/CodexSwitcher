from __future__ import annotations

import csv
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import tomlkit

from . import __version__
from .routing import LOCAL_URL, TOKEN_PREFIX, Route, configure, route_matches, start_relay
from .storage import SwitcherError, atomic_write, decrypt_key, encrypt_key


DEFAULT_ROOT = (
    Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "CodexSwitcher"
)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class DesktopExitTimeout(SwitcherError):
    """The app remained in the tray after a normal close request."""


def make_profile(kind: str = "api", name: str = "") -> dict:
    return {
        "id": str(uuid.uuid4()),
        "name": name or ("ChatGPT 官方账号" if kind == "chatgpt" else "API Key 账户"),
        "kind": kind,
        "base_url": "https://api.openai.com/v1" if kind == "api" else "",
        "model": "",
        "effort": "high",
        "project": str(Path.home()),
        "api_key": "",
        "last_test": "",
        "last_test_at": "",
    }


def validate_profile(profile: dict, require_key: bool = True) -> None:
    if not profile.get("name", "").strip():
        raise SwitcherError("请为这个账户填写一个名称。")
    if profile.get("kind") not in ("api", "chatgpt"):
        raise SwitcherError("请选择有效的账户类型。")
    if profile["kind"] == "api":
        validate_url(profile.get("base_url", ""))
        binding = profile.get("key_endpoint")
        if binding and decrypt_key(binding) != profile["base_url"].rstrip("/"):
            raise SwitcherError("密钥保存时的接口与当前地址不一致，请核对并重新输入密钥。")
        key = decrypt_key(profile.get("api_key", ""))
        if key and (not key.isascii() or not key.isprintable() or any(c.isspace() for c in key)):
            raise SwitcherError("密钥含空格或无效字符，请核对后重新输入。")
        if key.startswith(TOKEN_PREFIX):
            raise SwitcherError("不能将本机转发凭据用作 API Key。")
        if not profile.get("model", "").strip():
            raise SwitcherError("请填写服务商提供的模型名称。")
        if require_key and not key:
            raise SwitcherError("请先输入 API Key，再启动这个账户。")
    if profile.get("effort", "high") not in ("minimal", "low", "medium", "high", "xhigh"):
        raise SwitcherError("推理强度设置无效。")


def validate_url(url: str) -> None:
    try:
        parsed = urllib.parse.urlsplit(url)
        if parsed.port == 0:
            raise ValueError()
    except ValueError:
        raise SwitcherError("API 地址或端口无效。") from None
    if parsed.scheme not in ("https", "http") or not parsed.hostname or not url.isprintable():
        raise SwitcherError("请填写完整的 API 地址，例如 https://api.example.com/v1。")
    if (
        "@" in parsed.netloc
        or parsed.query
        or parsed.fragment
        or "\\" in url
        or any(c.isspace() for c in url)
    ):
        raise SwitcherError("API 地址中请不要包含密码、查询参数或锚点。")
    if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise SwitcherError("远程 API 地址请使用 HTTPS；本机接口可以使用 HTTP。")


def has_chatgpt_login(data: object) -> bool:
    """Recognize local credential shape only. No remote validity check."""
    if not isinstance(data, dict) or data.get("OPENAI_API_KEY"):
        return False
    if data.get("auth_mode") not in (None, "chatgpt", "chatgptAuthTokens", "chatgpt_auth_tokens"):
        return False
    tokens = data.get("tokens")
    token = tokens.get("access_token") if isinstance(tokens, dict) else None
    return isinstance(token, str) and bool(token.strip())


def official_route_warning(doc: dict) -> str:
    if doc.get("model_provider", "openai") != "openai":
        return "当前默认接口非官方"
    if not route_matches(doc) or doc.get("chatgpt_base_url"):
        return "存在自定义 OpenAI 接口"
    return ""


class Store:
    def __init__(self, root: Path = DEFAULT_ROOT):
        self.root = Path(root)
        self.path = self.root / "settings.json"
        self.root.mkdir(parents=True, exist_ok=True)
        default_home = (
            Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
            if self.root == DEFAULT_ROOT
            else self.root / "codex-home"
        )
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(self.data, dict) or not isinstance(
                    self.data.get("profiles"), list
                ):
                    raise ValueError()
                for p in self.data["profiles"]:
                    if (
                        not isinstance(p, dict)
                        or not isinstance(p.get("id"), str)
                        or str(uuid.UUID(p["id"])) != p["id"]
                    ):
                        raise ValueError()
                    if p.get("kind") not in ("api", "chatgpt") or not isinstance(
                        p.get("name"), str
                    ):
                        raise ValueError()
                    if any(
                        not isinstance(p.get(field, ""), str)
                        for field in (
                            "model",
                            "base_url",
                            "api_key",
                            "key_endpoint",
                            "project",
                            "effort",
                        )
                    ):
                        raise ValueError()
                    p.setdefault("effort", "high")
                ids = [p["id"] for p in self.data["profiles"]]
                if len(ids) != len(set(ids)):
                    raise ValueError()
            except (ValueError, KeyError, TypeError):
                raise SwitcherError(
                    "设置文件损坏，原文件已保留。请先备份 settings.json，再重新创建配置。"
                ) from None
        else:
            profiles = [make_profile("chatgpt"), make_profile("api")]
            self.data = {
                "profiles": profiles,
                "selected": profiles[0]["id"],
                "desktop_path": "",
                "codex_home": str(default_home),
            }
            self.save()
        self.data.setdefault("codex_home", str(default_home))
        for p in self.profiles:
            if p["kind"] == "api" and p.get("api_key") and "key_endpoint" not in p:
                p["key_endpoint"] = encrypt_key(p.get("base_url", "").rstrip("/"))
        if not isinstance(self.data["codex_home"], str) or not isinstance(
            self.data.get("desktop_path", ""), str
        ):
            raise SwitcherError("设置文件中的路径格式无效。")
        if self.data.get("selected") not in [p["id"] for p in self.profiles]:
            self.data["selected"] = self.profiles[0]["id"] if self.profiles else ""

    @property
    def profiles(self) -> list[dict]:
        return self.data["profiles"]

    @property
    def selected(self) -> dict | None:
        return next((p for p in self.profiles if p["id"] == self.data.get("selected")), None)

    def save(self) -> None:
        atomic_write(self.path, json.dumps(self.data, ensure_ascii=False, indent=2))

    def select(self, profile_id: str) -> None:
        if profile_id not in [p["id"] for p in self.profiles]:
            raise SwitcherError("找不到这个账户。")
        self.data["selected"] = profile_id
        self.save()

    def put(self, profile: dict) -> None:
        profile["revision"] = uuid.uuid4().hex
        if profile["kind"] == "api" and profile.get("api_key"):
            validate_profile(profile)
            profile["key_endpoint"] = encrypt_key(profile["base_url"].rstrip("/"))
        old = next((i for i, p in enumerate(self.profiles) if p["id"] == profile["id"]), None)
        if old is None:
            self.profiles.append(profile)
        else:
            self.profiles[old] = profile
        self.data["selected"] = profile["id"]
        self.save()

    def remove(self, profile_id: str) -> None:
        self.data["profiles"] = [p for p in self.profiles if p["id"] != profile_id]
        if self.data.get("selected") == profile_id:
            self.data["selected"] = self.profiles[0]["id"] if self.profiles else ""
        self.save()

    def profile_dir(self, profile: dict) -> Path:
        try:
            profile_id = str(uuid.UUID(profile["id"]))
        except (KeyError, ValueError):
            raise SwitcherError("账户目录标识无效。") from None
        path = self.root / "profiles" / profile_id
        if not path.resolve().is_relative_to((self.root / "profiles").resolve()):
            raise SwitcherError("账户目录超出了允许的位置。")
        return path

    def codex_home(self) -> Path:
        home = Path(self.data.get("codex_home", str(Path.home() / ".codex"))).expanduser()
        if not home.is_absolute():
            raise SwitcherError("Codex 环境目录必须是绝对路径。")
        return home.resolve()

    def home(self, profile: dict | None = None) -> Path:
        """Return the one shared Codex environment used by every account."""
        return self.codex_home()

    def legacy_home(self, profile: dict) -> Path:
        """Locate OAuth credentials from the first isolated-profile release."""
        return self.profile_dir(profile) / "codex"

    def auth_payload(self, profile: dict, route: Route | None = None) -> dict:
        if profile["kind"] == "api":
            if not route:
                raise SwitcherError("API 模式需要先启动本机转发。")
            return route.auth

        for directory in (self.codex_home(), self.root, self.legacy_home(profile)):
            try:
                if directory == self.root:
                    data = json.loads(
                        decrypt_key((self.root / "official.dpapi").read_text("utf-8"))
                    )
                else:
                    data = json.loads((directory / "auth.json").read_text(encoding="utf-8"))
            except (OSError, ValueError, SwitcherError):
                continue
            if has_chatgpt_login(data):
                return data
        raise SwitcherError(
            "这个官方账户还没有可用的 ChatGPT 登录凭据。请先点击「登录 ChatGPT」并完成浏览器授权，再启动切换。"
        )

    def can_activate_chatgpt(self, profile: dict) -> bool:
        try:
            self.auth_payload(profile)
            return True
        except SwitcherError:
            return False

    def official_provider_override(self) -> str:
        """Only report configuration state, never endpoints or credentials."""
        try:
            data = tomlkit.parse((self.codex_home() / "config.toml").read_text(encoding="utf-8"))
            return official_route_warning(data)
        except FileNotFoundError:
            return ""
        except (OSError, ValueError, SwitcherError, tomlkit.exceptions.TOMLKitError):
            return "无法核对接口配置"

    def ensure_original_backup(self, existing: str) -> None:
        backup = self.root / "original-config.toml"
        marker = self.root / "original-config.missing"
        if backup.exists() or marker.exists():
            return
        if existing:
            atomic_write(backup, existing)
        else:
            atomic_write(
                marker,
                "The shared config.toml did not exist when Codex Switcher first managed it.\n",
            )

    def prepare(
        self, profile: dict, apply_auth: bool = True, *, route: Route | None = None
    ) -> Path:
        validate_profile(profile)
        home = self.codex_home()
        home.mkdir(parents=True, exist_ok=True)
        auth = self.auth_payload(profile, route) if apply_auth else None
        path = home / "config.toml"
        existing = path.read_bytes().decode("utf-8") if path.exists() else ""
        try:
            doc = tomlkit.parse(existing)
        except Exception:
            raise SwitcherError(
                "这个账户的 config.toml 无法解析。请修复配置后重试，原文件未修改。"
            ) from None
        doc["cli_auth_credentials_store"] = "file"
        if profile.get("model"):
            doc["model"] = profile["model"]
        else:
            doc.pop("model", None)
        doc["model_reasoning_effort"] = profile.get("effort", "high")
        if (profile["kind"] == "api") != bool(route):
            raise SwitcherError("认证方式与目标接口不一致，已停止切换。")
        doc.pop("chatgpt_base_url", None)
        configure(doc, route)
        rendered = tomlkit.dumps(doc)
        if not route_matches(tomlkit.parse(rendered), route.url if route else ""):
            raise SwitcherError("无法确认服务商接口配置，已停止切换。")
        changed = rendered != existing
        existed = path.exists()
        auth_path = home / "auth.json"
        if auth is not None and auth_path.exists():
            try:
                previous = json.loads(auth_path.read_text(encoding="utf-8"))
                if not isinstance(previous, dict):
                    raise ValueError()
            except (ValueError, OSError):
                raise SwitcherError("无法读取当前认证文件，已停止切换。") from None
            if route and has_chatgpt_login(previous):
                atomic_write(self.root / "official.dpapi", encrypt_key(json.dumps(previous)))
            if previous == auth:
                auth = None
        if changed:
            self.ensure_original_backup(existing)
            if existing:
                atomic_write(home / "config.toml.bak", existing)
            atomic_write(path, rendered)
        if auth is not None:
            try:
                atomic_write(auth_path, json.dumps(auth, ensure_ascii=False, indent=2))
            except OSError:
                if changed:
                    try:
                        if existed:
                            atomic_write(path, existing)
                        else:
                            path.unlink(missing_ok=True)
                    except OSError:
                        raise SwitcherError(
                            "认证写入失败且配置恢复失败，请检查配置备份。"
                        ) from None
                raise SwitcherError("无法写入认证文件，已保留原配置。") from None
        if apply_auth and not route:
            (self.root / "official.dpapi").unlink(missing_ok=True)
        return home


def auth_status(home: Path) -> tuple[str, str]:
    path = home / "auth.json"
    if not path.exists():
        return "pending", "尚未登录"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError()
        if has_chatgpt_login(data):
            return "ready", "已保存登录凭据"
        return "pending", "需要 ChatGPT 登录"
    except (ValueError, OSError, AttributeError):
        return "error", "登录文件无法读取"


def import_current(path: Path | None = None, *, home: Path | None = None) -> dict:
    """Explicit file imports use only the selected TOML, never adjacent files or environment variables."""
    config = path if path is not None else (home or Path.home() / ".codex") / "config.toml"
    try:
        data = tomlkit.parse(config.read_text(encoding="utf-8-sig")).unwrap()
        provider_id = data.get("model_provider", "openai")
        provider = data.get("model_providers", {}).get(provider_id, {})
        if not isinstance(provider, dict):
            raise ValueError()
        key = provider.get("experimental_bearer_token", "")
        model = data.get("model", provider.get("model", ""))
        effort = data.get("model_reasoning_effort", "high")
        url = provider.get("base_url", data.get("openai_base_url", "https://api.openai.com/v1"))
        if isinstance(url, str) and LOCAL_URL.fullmatch(url):
            raise SwitcherError("当前是临时转发地址，请直接编辑原 API 档案。")
        if not all(isinstance(value, str) for value in (provider_id, key, model, effort, url)):
            raise ValueError()
    except (ValueError, TypeError, AttributeError, OSError, tomlkit.exceptions.TOMLKitError):
        raise SwitcherError("无法读取所选 TOML 配置，请检查文件内容和读取权限。") from None
    is_api = bool(
        provider_id != "openai"
        or data.get("openai_base_url")
        or provider.get("base_url")
        or provider.get("env_key")
        or key
    )
    if is_api:
        if not provider.get("base_url") and provider_id != "openai":
            raise SwitcherError("自定义服务缺少 API 地址，请手动填写。")
        validate_url(url)
    if path is None and not is_api:
        try:
            auth = json.loads((config.parent / "auth.json").read_text(encoding="utf-8"))
            if isinstance(auth, dict) and auth.get("auth_mode") in (None, "apikey"):
                saved = auth.get("OPENAI_API_KEY")
                if isinstance(saved, str) and saved and not saved.startswith(TOKEN_PREFIX):
                    key, is_api = saved, True
        except (OSError, ValueError):
            pass
    profile = make_profile(
        "api" if is_api else "chatgpt", "当前 API 配置" if is_api else "导入的 ChatGPT 账户"
    )
    profile.update(
        base_url=url if is_api else "", model=model, effort=effort, api_key=encrypt_key(key)
    )
    return profile


@dataclass(frozen=True)
class Installation:
    desktop: Path
    cli: Path | None
    version: str
    isolation_recognized: bool


def discover_installation(override: str = "") -> Installation | None:
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override))
    if sys.platform == "win32":
        try:
            output = subprocess.check_output(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "(Get-AppxPackage -Name OpenAI.Codex).InstallLocation",
                ],
                creationflags=NO_WINDOW,
                timeout=15,
                text=True,
            )
            for location in output.splitlines():
                if location.strip():
                    folder = Path(location.strip())
                    candidates.extend(
                        (folder / "app" / "ChatGPT.exe", folder / "app" / "Codex.exe")
                    )
        except (OSError, subprocess.SubprocessError):
            pass
    root = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "WindowsApps"
    try:
        roots = list(root.glob("OpenAI.Codex_*__*"))

        def version_key(p):
            try:
                return tuple(int(n) for n in p.name.split("_")[1].split("."))
            except (ValueError, IndexError):
                return (0,)

        for folder in sorted(roots, key=version_key, reverse=True):
            candidates.extend((folder / "app" / "ChatGPT.exe", folder / "app" / "Codex.exe"))
    except OSError:
        pass
    for prefix in (
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
    ):
        candidates.extend((prefix / "Codex" / "Codex.exe", prefix / "ChatGPT" / "ChatGPT.exe"))
    for desktop in candidates:
        if desktop.is_file():
            cli = desktop.parent / "resources" / "codex.exe"
            recognized = False
            try:
                code = (desktop.parent / "resources" / "app.asar").read_bytes()
                recognized = b"CODEX_ELECTRON_USER_DATA_PATH" in code and b"CODEX_HOME" in code
            except OSError:
                pass
            version = (
                desktop.parent.parent.name.split("_")[1]
                if desktop.parent.parent.name.startswith("OpenAI.Codex_")
                else "已安装"
            )
            return Installation(desktop, cli if cli.is_file() else None, version, recognized)
    return None


def process_started(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return time.time()
    try:
        values = [ctypes.c_ulonglong() for _ in range(4)]
        if kernel.GetProcessTimes(wintypes.HANDLE(handle), *[ctypes.byref(v) for v in values]):
            return values[0].value / 10_000_000 - 11644473600
        return time.time()
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))


def desktop_processes() -> list[dict]:
    if sys.platform != "win32":
        return []
    result = []
    try:
        raw = subprocess.check_output(
            ["tasklist", "/FO", "CSV", "/NH"], creationflags=NO_WINDOW, timeout=5
        )
        for row in csv.reader(io.StringIO(raw.decode("mbcs", errors="replace"))):
            if len(row) >= 2 and row[0].lower() == "chatgpt.exe":
                result.append(
                    {"name": row[0], "pid": int(row[1]), "started": process_started(int(row[1]))}
                )
        return result
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SwitcherError("暂时无法检测桌面端进程，请稍后刷新。") from None


def process_image(pid: int) -> Path | None:
    """Resolve a running executable before sending it an exit request."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        length = wintypes.DWORD(len(buffer))
        return (
            Path(buffer.value)
            if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(length))
            else None
        )
    finally:
        kernel.CloseHandle(handle)


def post_close_windows(pids: list[int]) -> int:
    """Post normal close messages to windows owned by the verified processes."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    sent = []

    @callback_type
    def close(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value in pids:
            if user32.PostMessageW(hwnd, 0x0010, 0, 0):
                sent.append(hwnd)
        return True

    user32.EnumWindows(close, 0)
    return len(sent)


def verified_desktop_pids(installation: Installation) -> list[int]:
    verified = []
    for item in desktop_processes():
        path = process_image(item["pid"])
        if path is None:
            if any(p["pid"] == item["pid"] for p in desktop_processes()):
                raise SwitcherError(
                    "无法确认正在运行的桌面端程序路径，未执行退出。请手动退出后重试。"
                )
            continue
        same = path.resolve() == installation.desktop.resolve()
        known_package = (
            path.name.lower() in ("chatgpt.exe", "codex.exe")
            and path.parent.name.lower() == "app"
            and path.parent.parent.name.startswith("OpenAI.Codex_")
            and path.parent.parent.parent.name.lower() == "windowsapps"
        )
        if not same and not known_package:
            raise SwitcherError(
                "检测到其他安装位置的 ChatGPT，未自动关闭。请手动退出或检查应用路径。"
            )
        verified.append(item["pid"])
    return verified


def force_exit_desktop(installation: Installation) -> None:
    """Force-close only verified Codex PIDs after an explicit user choice."""
    verified = verified_desktop_pids(installation)
    if not verified:
        return
    args = ["taskkill"]
    for pid in verified:
        args.extend(["/PID", str(pid)])
    args.append("/F")
    try:
        subprocess.run(args, capture_output=True, creationflags=NO_WINDOW, timeout=12)
    except (OSError, subprocess.TimeoutExpired):
        raise SwitcherError("强制退出请求未完成，请在任务管理器中退出 ChatGPT 后重试。") from None
    deadline = time.monotonic() + 8
    while desktop_processes():
        if time.monotonic() >= deadline:
            raise SwitcherError("强制退出后仍检测到桌面端进程，请稍后重试。")
        time.sleep(0.3)


def exit_desktop(installation: Installation, timeout: float = 20) -> None:
    """Request normal Windows app closure; never escalate to forced termination."""
    running = desktop_processes()
    if not running:
        return
    verified = verified_desktop_pids(installation)
    if verified and not post_close_windows(verified):
        args = ["taskkill"]
        for pid in verified:
            args.extend(["/PID", str(pid)])
        # Without /F, Windows asks the application to close normally.
        try:
            subprocess.run(args, capture_output=True, creationflags=NO_WINDOW, timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            raise SwitcherError(
                "未能发送退出请求，配置尚未切换。请手动退出桌面端后重试。"
            ) from None
    deadline = time.monotonic() + timeout
    while True:
        if not desktop_processes():
            return
        if time.monotonic() >= deadline:
            raise DesktopExitTimeout("ChatGPT 关闭了窗口，但进程仍留在托盘中。")
        time.sleep(0.4)


def child_environment(store: Store, profile: dict) -> dict:
    env = dict(os.environ)
    for name in list(env):
        upper = name.upper()
        if upper in (
            "OPENAI_API_KEY",
            "OPENAI_BASE_URL",
            "OPENAI_API_BASE",
            "CHATGPT_BASE_URL",
            "SWITCHER_LAUNCH",
            "ELECTRON_RUN_AS_NODE",
            "NODE_OPTIONS",
        ) or upper.startswith(("CODEX_", "BROWSER_USE_", "SKY_", "NODE_REPL_")):
            env.pop(name, None)
    env["CODEX_HOME"] = str(store.home(profile))
    env.pop("CODEX_ELECTRON_USER_DATA_PATH", None)
    return env


def launch_desktop(
    store: Store, profile: dict, installation: Installation, force: bool = False
) -> subprocess.Popen:
    validate_profile(profile)
    project = Path(profile.get("project") or str(Path.home()))
    if not project.is_dir():
        raise SwitcherError("项目目录不存在，请在账户设置中重新选择。")
    if not installation.desktop.is_file():
        raise SwitcherError("桌面端程序不存在，请重新选择安装路径。")
    # Validate credentials before closing the user's current application.
    env = child_environment(store, profile)
    if profile["kind"] == "chatgpt":
        store.auth_payload(profile)
    try:
        exit_desktop(installation)
    except DesktopExitTimeout:
        if not force:
            raise
        force_exit_desktop(installation)
    route = helper = None
    if profile["kind"] == "api":
        route, helper = start_relay(store, profile)
    try:
        home = store.prepare(profile, route=route)
        if route:
            if helper.poll() is not None or not route.active(home):
                raise SwitcherError("本机转发或密钥与接口不匹配，已停止启动。")
        elif store.official_provider_override() or auth_status(home)[0] != "ready":
            raise SwitcherError("未能确认官方登录和接口配置，已停止启动。")
        return subprocess.Popen(
            [str(installation.desktop)],
            cwd=project,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )
    except Exception:
        if helper:
            helper.terminate()
        raise


def login_parameters(
    store: Store, profile: dict, installation: Installation, device: bool = False
) -> tuple[list[str], Path, dict]:
    if profile["kind"] != "chatgpt":
        raise SwitcherError("请选择 ChatGPT 类型的账户。")
    if installation.cli is None:
        raise SwitcherError("未找到桌面端自带的 Codex 登录程序，请检查安装路径。")
    store.prepare(profile, apply_auth=False)
    args = [str(installation.cli), "login"]
    if device:
        args.append("--device-auth")
    return args, store.home(profile), child_environment(store, profile)


def start_chatgpt_login(
    store: Store, profile: dict, installation: Installation, device: bool = False
) -> subprocess.Popen:
    args, home, env = login_parameters(store, profile, installation, device)
    return subprocess.Popen(
        args,
        env=env,
        cwd=home,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=NO_WINDOW,
    )


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def test_connection(profile: dict) -> tuple[str, str]:
    validate_profile(profile)
    request = urllib.request.Request(
        profile["base_url"].rstrip("/") + "/models",
        headers={
            "Authorization": "Bearer " + decrypt_key(profile["api_key"]),
            "Accept": "application/json",
            "User-Agent": f"CodexSwitcher/{__version__}",
        },
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=15) as response:
            payload = response.read(2_000_001)
            if len(payload) > 2_000_000:
                return "error", "模型列表超过可读取大小，请检查接口地址。"
            data = json.loads(payload)
            models = data.get("data", data.get("models")) if isinstance(data, dict) else None
            if not isinstance(models, list):
                return "error", "接口返回了非标准模型列表，请检查 API 地址。"
            ids = {item.get("id") for item in models if isinstance(item, dict)}
            if profile["model"] in ids:
                return (
                    "ok",
                    f"已连接，模型列表包含 {profile['model']}。实际对话仍需服务支持 Responses API。",
                )
            return (
                "partial",
                "模型列表可以访问，但未找到所填模型。请核对模型名称；部分服务商不会列出所有模型。",
            )
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return "error", "认证失败，请检查 API Key 和账户权限。"
        if exc.code in (404, 405):
            return "partial", "服务没有提供 /models 接口。可继续保存，实际对话兼容性尚未验证。"
        if 300 <= exc.code < 400:
            return "error", "接口发生重定向，已停止发送密钥。请填写最终 API 地址。"
        return "error", f"接口返回 HTTP {exc.code}，请检查服务状态。"
    except (urllib.error.URLError, TimeoutError, OSError):
        return "error", "连接失败或超时，请检查 API 地址、代理和网络。"
    except (ValueError, UnicodeError):
        return "error", "接口没有返回 JSON 模型列表，请检查 API 地址。"


def time_label() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
