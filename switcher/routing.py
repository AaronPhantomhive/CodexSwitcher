"""Manage a per-launch loopback endpoint. Never hand the upstream key to Codex."""

from __future__ import annotations

from dataclasses import dataclass, field
import hmac
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import tomllib
from urllib.parse import urlsplit

from .storage import SwitcherError, atomic_write, decrypt_key, encrypt_key, exclusive_lock

ALIASES = ("OpenAI", "switcher_api")
TOKEN_PREFIX = "cs-local-"
LOCAL_URL = re.compile(r"http://127\.0\.0\.1:(\d{1,5})/switcher/([a-f0-9]{32})/v1")
OFFICIAL = {"name": "OpenAI", "wire_api": "responses", "requires_openai_auth": True}


def alias_config(endpoint=""):
    return dict(OFFICIAL, base_url=endpoint) if endpoint else dict(OFFICIAL)


def configure(doc, route):
    import tomlkit

    providers = doc.setdefault("model_providers", tomlkit.table())
    if not isinstance(providers, dict):
        raise SwitcherError("model_providers 格式错误，请检查 config.toml。")
    aliases = set(ALIASES)
    for key in list(providers):
        if key.casefold() == "openai" or key == "switcher_api":
            if key != "openai":
                aliases.add(key)
            else:
                del providers[key]
    doc["model_provider"] = "openai"
    if route:
        doc["openai_base_url"] = route.url
    else:
        doc.pop("openai_base_url", None)
    expected = alias_config(route.url if route else "")
    for key in sorted(aliases):
        table = providers.setdefault(key, tomlkit.table())
        if not isinstance(table, dict):
            raise SwitcherError("历史服务商配置格式错误。")
        for name in list(table):
            if name not in expected:
                del table[name]
        table.update(expected)


def route_matches(doc, endpoint=""):
    providers = doc.get("model_providers", {})
    if not isinstance(providers, dict) or "openai" in providers:
        return False
    keys = {k for k in providers if k.casefold() == "openai" or k == "switcher_api"}
    return (
        doc.get("model_provider", "openai") == "openai"
        and doc.get("openai_base_url", "") == endpoint
        and (not endpoint or set(ALIASES) <= keys)
        and all(providers[k] == alias_config(endpoint) for k in keys)
    )


@dataclass
class Route:
    url: str
    token: str = field(repr=False)

    @property
    def auth(self):
        return {"auth_mode": "apikey", "OPENAI_API_KEY": self.token}

    def active(self, home):
        try:
            config = tomllib.loads((home / "config.toml").read_text("utf-8-sig"))
            auth = json.loads((home / "auth.json").read_text("utf-8-sig"))
            return route_matches(config, self.url) and auth == self.auth
        except (OSError, ValueError, AttributeError, TypeError):
            return False


def model_name(value):
    # Only show bounded identifiers. Never copy arbitrary log or request text into diagnostics.
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:+-]{0,127}", value):
        if not value.lower().startswith(("sk-", "cs-local-")):
            return value
    return ""


class Relay(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, home, profile, token, marker, port=0, instance=""):
        from .core import validate_profile

        validate_profile(profile)
        self.home = home
        self.marker = marker
        self.target = urlsplit(profile["base_url"].rstrip("/"))
        self.model = profile["model"]
        self.key = decrypt_key(profile["api_key"])
        self.lock = threading.Lock()
        self.report = {
            "host": self.target.netloc,
            "instance": instance,
            "revision": profile.get("revision"),
            "token_hash": hashlib.sha256(token.encode()).hexdigest(),
            "profile": profile["id"],
            "model": self.model,
            "status": 0,
        }
        super().__init__(("127.0.0.1", port), Forward)
        self.prefix = f"/switcher/{marker.stem}/v1"
        self.route = Route(f"http://127.0.0.1:{self.server_port}{self.prefix}", token)
        self.report["port"] = self.server_port

    def record(self, status, client_model=""):
        with self.lock:
            self.report.update(
                status=status, at=int(time.time()), client_model=model_name(client_model)
            )
            atomic_write(self.marker, json.dumps(self.report))

    def handle_error(self, *_):
        # Never print request headers, bodies or upstream exceptions.
        pass


class Forward(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30
    server: Relay

    def log_message(self, *_):
        pass

    def reject(self, code):
        self.send_response(code)
        self.send_header("Connection", "close")
        self.send_header("Content-Length", "0")
        self.end_headers()
        self.close_connection = True

    def do_GET(self):
        # Codex falls back to HTTP streaming after this upgrade response.
        self.reject(426 if self.headers.get("Upgrade") else 404)

    def do_POST(self):
        relay = self.server
        suffix = self.path.removeprefix(relay.prefix)
        if not self.path.startswith(relay.prefix) or suffix not in (
            "/responses",
            "/responses/compact",
        ):
            return self.reject(404)
        if (
            self.headers.get("Host") != f"127.0.0.1:{relay.server_port}"
            or self.headers.get("Origin")
            or self.headers.get("Transfer-Encoding")
            or len(self.headers.get_all("Authorization", [])) != 1
            or not hmac.compare_digest(
                self.headers.get("Authorization", "").encode(),
                ("Bearer " + relay.route.token).encode(),
            )
        ):
            return self.reject(403)
        length = self.headers.get("Content-Length", "")
        if (
            len(self.headers.get_all("Content-Length", [])) != 1
            or not length.isdecimal()
            or len(length) > 9
            or int(length) > 128 * 1024 * 1024
        ):
            return self.reject(413)
        if self.headers.get("Content-Encoding", "identity") != "identity":
            return self.reject(415)
        try:
            body = self.rfile.read(int(length))
            payload = json.loads(body)
            if not isinstance(payload, dict) or len(body) != int(length):
                raise ValueError()
            requested = payload.get("model")
            if requested != relay.model:
                payload["model"] = relay.model
                body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        except (ValueError, UnicodeError, RecursionError):
            return self.reject(400)

        if not relay.route.active(relay.home):
            relay.record(-1)
            return self.reject(409)
        url = relay.target
        connection = (
            http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        )
        conn = connection(url.hostname, url.port, timeout=300)
        sent = False
        try:
            headers = {
                "Authorization": "Bearer " + relay.key,
                "Content-Type": "application/json",
                "Accept": "text/event-stream" if suffix == "/responses" else "application/json",
            }
            for name in (
                "OpenAI-Beta",
                "User-Agent",
                "session_id",
                "x-codex-turn-state",
                "originator",
            ):
                if name in self.headers:
                    headers[name] = self.headers[name]
            conn.request("POST", url.path + suffix, body, headers)
            with conn.getresponse() as reply:
                status = reply.status
                if suffix == "/responses" or status >= 300:
                    relay.record(status, requested)
                if 300 <= status < 400:
                    return self.reject(502)
                self.send_response(status)
                for name in (
                    "Content-Type",
                    "Content-Encoding",
                    "x-request-id",
                    "x-codex-turn-state",
                    "retry-after",
                ):
                    if reply.getheader(name):
                        self.send_header(name, reply.getheader(name))
                self.send_header("Connection", "close")
                self.close_connection = True
                self.end_headers()
                sent = True
                while chunk := reply.read1(65536):
                    self.wfile.write(chunk)
        except (OSError, http.client.HTTPException, ValueError):
            if not sent:
                relay.record(-2)
                self.reject(502)
        finally:
            conn.close()


def relay_binding(store, profile, route):
    # The receipt contains no reusable credential. Bind even unsaved edits to the launch.
    values = [
        str(store.codex_home()),
        route.url,
        route.token,
        profile["id"],
        profile.get("revision"),
        profile["model"],
        profile["base_url"],
        profile["api_key"],
    ]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def remember_relay(store, profile, route, launched):
    receipt = dict(
        profile=profile["id"],
        binding=relay_binding(store, profile, route),
        launched=launched,
        verified=time.time(),
    )
    atomic_write(store.root / "active-relay.dpapi", encrypt_key(json.dumps(receipt)))


def recovery_session(store, processes):
    from .core import validate_profile

    try:
        home = store.codex_home()
        receipt = json.loads(decrypt_key((store.root / "active-relay.dpapi").read_text("utf-8")))
        profile = next(p.copy() for p in store.profiles if p["id"] == receipt["profile"])
        auth = json.loads((home / "auth.json").read_text("utf-8-sig"))
        url = tomllib.loads((home / "config.toml").read_text("utf-8-sig"))["openai_base_url"]
        route = Route(url, auth["OPENAI_API_KEY"])
        if (
            not LOCAL_URL.fullmatch(url)
            or profile["kind"] != "api"
            or not route.token.startswith(TOKEN_PREFIX)
            or not route.active(home)
            or receipt["binding"] != relay_binding(store, profile, route)
            or not any(
                receipt["launched"] <= p.get("started", 0) <= receipt["verified"] for p in processes
            )
        ):
            raise ValueError()
        validate_profile(profile)
        return profile, route
    except (OSError, ValueError, TypeError, KeyError, AttributeError, StopIteration, SwitcherError):
        raise SwitcherError(
            "无法核对原启动会话、账户或接口。请核对档案后重新启动 Codex。"
        ) from None


def recover_relay(store, desktop, expected_url):
    from .core import desktop_processes

    with exclusive_lock(store.root / "switch.lock", "正在切换账户，请稍后重试。"):
        profile, route = recovery_session(store, desktop_processes(desktop))
        if route.url != expected_url:
            raise SwitcherError("转发会话已改变，请刷新后重试。")
        marker = store.root / "routes" / (LOCAL_URL.fullmatch(route.url)[2] + ".json")
        if marker.exists() and time.time() - marker.stat().st_mtime <= 15:
            raise SwitcherError("本机转发仍在运行，请刷新后重试。")
        # Bind the original port exclusively. Never probe a possible stranger with the token.
        _, child = start_relay(store, profile, desktop=desktop, resume=route)
        try:
            confirmed, active = recovery_session(store, desktop_processes(desktop))
            if active != route or confirmed != profile or child.poll() is not None:
                raise SwitcherError("恢复期间配置发生变化，已停止本机转发。")
        except Exception:
            stop_relay(child, marker)
            raise
        return child


def start_relay(store, profile, *, desktop=None, resume=None):
    match = LOCAL_URL.fullmatch(resume.url) if resume else None
    port = int(match[1]) if match else 0
    marker = store.root / "routes" / ((match[2] if match else secrets.token_hex(16)) + ".json")
    token = resume.token if resume else TOKEN_PREFIX + secrets.token_urlsafe(32)
    instance = secrets.token_hex(16)
    args = [sys.executable]
    if not getattr(sys, "frozen", False):
        args.append(str(Path(__file__).resolve().parents[1] / "app.py"))
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    env["SWITCHER_LAUNCH"] = encrypt_key(
        json.dumps(
            [
                str(store.codex_home()),
                profile,
                token,
                str(marker),
                port,
                instance,
                str(desktop or ""),
            ]
        )
    )
    child = subprocess.Popen(
        args + ["--relay"],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    deadline = time.monotonic() + 15
    try:
        while time.monotonic() < deadline and child.poll() is None:
            if marker.exists():
                try:
                    state = json.loads(marker.read_text("utf-8"))
                except (OSError, ValueError):
                    state = {}
                if isinstance(state, dict) and state.get("instance") == instance:
                    bound = int(state["port"])
                    return (
                        Route(f"http://127.0.0.1:{bound}/switcher/{marker.stem}/v1", token),
                        child,
                    )
            time.sleep(0.08)
        if resume:
            raise SwitcherError("无法恢复原端口，可能已被占用。请核对账户后重启 Codex。")
        raise SwitcherError("本机转发未就绪，已停止切换。")
    except Exception:
        stop_relay(child, marker, instance)
        raise


def stop_relay(child, marker, instance=None):
    """Clean up this launch's process and private marker, preserving the original error."""
    try:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)
        if not instance or json.loads(marker.read_text("utf-8")).get("instance") == instance:
            marker.unlink(missing_ok=True)
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        # After rollback the helper also refuses requests when its local token is revoked.
        pass


def serve():
    from .core import desktop_processes

    home, profile, token, path, port, instance, desktop = json.loads(
        decrypt_key(os.environ.pop("SWITCHER_LAUNCH"))
    )
    marker = Path(path)
    with Relay(Path(home), profile, token, marker, port, instance) as server:
        try:
            server.record(0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            deadline = time.monotonic() + 60
            activated = running = False
            while True:
                time.sleep(2)
                if server.route.active(server.home):
                    activated = True
                    try:
                        processes = desktop_processes(Path(desktop) if desktop else None)
                    except SwitcherError:
                        processes = None
                    if processes:
                        running = True
                    elif processes == [] and running:
                        break
                elif activated:
                    break
                if time.monotonic() > deadline and not running:
                    break
                with server.lock:
                    os.utime(marker, None)
        finally:
            server.shutdown()
            marker.unlink(missing_ok=True)


@dataclass(frozen=True)
class Observation:
    title: str = "等待桌面端启动"
    detail: str = ""
    tone: str = "gray"
    profile: str = ""
    target_model: str = ""
    request_model: str = ""
    client_model: str = ""
    recovery_url: str = ""

    @property
    def mismatch(self):
        return bool(
            self.request_model and self.target_model and self.request_model != self.target_model
        )

    @property
    def rewritten(self):
        return bool(
            self.client_model and self.request_model and self.client_model != self.request_model
        )


def recent_request(home, since):
    return request_diagnostics(home, since)[:2]


def request_diagnostics(home, since):
    """Only inspect bounded structured transport diagnostics. Do not return raw log strings."""
    from contextlib import closing

    try:
        with closing(
            sqlite3.connect((home / "logs_2.sqlite").as_uri() + "?mode=ro", uri=True, timeout=0.2)
        ) as conn:
            rows = conn.execute(
                """select target,feedback_log_body from logs
                      where ts>=? and (ts>? or ts_nanos>=?) and thread_id is not null
                      and target in ('codex_http_client::client','feedback_tags')
                      order by ts desc, ts_nanos desc,id desc limit 60""",
                (int(since), int(since), int((since % 1) * 1_000_000_000)),
            )
            for target, body in rows:
                if not isinstance(body, str) or "/responses" not in body:
                    continue
                field = re.search(
                    r'(?:^|[\s{,])model=(?:"([^"]{1,128})"|([^\s,}]{1,128})(?=[\s,}]|$))', body
                )
                model = model_name(field[1] or field[2]) if field else ""
                if target == "codex_http_client::client":
                    match = re.search(
                        r"https?://([A-Za-z0-9.-]+(?::\d+)?)/[A-Za-z0-9_./-]*responses\b", body
                    )
                    if match:
                        status = re.search(r"\bstatus[= ](\d{3})", body)
                        return match[1].lower(), int(status[1]) if status else 0, model
                elif 'endpoint="/responses"' in body:
                    if 'auth_error_code="invalid_api_key"' in body:
                        return "invalid_api_key", 401, model
                    if 'auth_mode="Chatgpt"' in body and 'auth_error=""' in body:
                        return "ChatGPT", 0, model
                    if 'auth_mode="ApiKey"' in body:
                        return "API Key", 0, model
    except sqlite3.Error:
        pass
    return "", 0, ""


def observe(store, processes):
    from .core import has_chatgpt_login

    if not processes:
        return Observation()
    home = store.codex_home()
    try:
        cfg = home / "config.toml"
        auth_file = home / "auth.json"
        doc = tomllib.loads(cfg.read_text("utf-8-sig"))
        auth = json.loads(auth_file.read_text("utf-8-sig"))
        url = doc.get("openai_base_url", "")
        since = max(
            cfg.stat().st_mtime,
            auth_file.stat().st_mtime,
            min(p.get("started", 0) for p in processes),
        )
        match = LOCAL_URL.fullmatch(url)
        if match:
            marker = store.root / "routes" / (match[2] + ".json")
            if not marker.exists() or time.time() - marker.stat().st_mtime > 15:
                try:
                    original, route = recovery_session(store, processes)
                except SwitcherError:
                    return Observation(
                        "本机转发已停止", "无法核对原会话，请核对账户后重启 Codex", "amber"
                    )
                return Observation(
                    "本机转发已停止",
                    "原接口 " + urlsplit(original["base_url"]).netloc,
                    "amber",
                    recovery_url=route.url,
                )
            state = json.loads(marker.read_text("utf-8"))
            if (
                not route_matches(doc, url)
                or state["port"] != int(match[1])
                or auth.get("auth_mode") != "apikey"
                or auth.get("tokens")
                or hashlib.sha256(auth.get("OPENAI_API_KEY", "").encode()).hexdigest()
                != state["token_hash"]
            ):
                return Observation("接口与认证不匹配", "请重新切换账户", "amber")
            name = state["host"]
            status = state["status"]
            who = state["profile"]
            saved = next((p for p in store.profiles if p["id"] == who), None)
            if not saved or saved.get("revision") != state.get("revision"):
                name += "（修改前的档案）"
                who = ""
            if status == 0 or 200 <= status < 300:
                target, _ = recent_request(home, max(since, state["at"] + 1 if status else since))
                if target and target not in ("API Key", "127.0.0.1:" + match[1]):
                    return Observation("请求异常", f"最近请求 {target}，请核对接口", "amber", who)
            model = model_name(state["model"])
            if status == 0:
                return Observation("转发已就绪", name + " · 等待首个对话请求", "gray", who, model)
            sent = model if status > 0 else ""
            client = model_name(state.get("client_model"))
            stamp = time.strftime("%H:%M:%S", time.localtime(state["at"]))
            if 200 <= status < 300:
                return Observation(
                    "已生效", f"{name} · {stamp} HTTP {status}", "green", who, model, sent, client
                )
            detail = {
                -1: "配置不匹配，已拦截",
                -2: "连接失败",
                401: "401 认证失败",
                403: "403 拒绝访问",
            }.get(status, f"HTTP {status}")
            if 300 <= status < 400:
                detail += " 重定向已拦截"
            return Observation(
                "请求异常", f"{name} · {stamp} {detail}", "amber", who, model, sent, client
            )
        target, code, model = request_diagnostics(home, since)
        configured = model_name(doc.get("model"))
        if has_chatgpt_login(auth) and route_matches(doc) and not doc.get("chatgpt_base_url"):
            if target == "ChatGPT":
                return Observation(
                    "ChatGPT 认证已生效",
                    "最近请求使用官方登录 · 日志未显示完整地址",
                    "green",
                    "chatgpt",
                    configured,
                    model,
                )
            if target == "chatgpt.com" and 200 <= code < 300:
                return Observation(
                    "已生效",
                    "chatgpt.com · HTTP " + str(code),
                    "green",
                    "chatgpt",
                    configured,
                    model,
                )
            if not target:
                return Observation(
                    "已配置 ChatGPT", "等待对话请求验证", "gray", "chatgpt", configured
                )
        detail = f"最近请求 {target}" if target else "请从 Switcher 重新启动 Codex"
        return Observation("接口待核对", detail + (" · HTTP " + str(code) if code else ""), "amber")
    except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError):
        return Observation("尚未确认运行账户", "配置或转发状态暂不可读", "amber")
