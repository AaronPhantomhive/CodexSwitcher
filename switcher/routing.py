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
import sqlite3
import subprocess
import sys
import threading
import time
import tomllib
from urllib.parse import urlsplit

from .storage import SwitcherError, atomic_write, decrypt_key, encrypt_key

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


class Relay(ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self, home, profile, token, marker):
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
            "revision": profile.get("revision"),
            "token_hash": hashlib.sha256(token.encode()).hexdigest(),
            "profile": profile["id"],
            "model": self.model,
            "status": 0,
        }
        super().__init__(("127.0.0.1", 0), Forward)
        self.prefix = f"/switcher/{marker.stem}/v1"
        self.route = Route(f"http://127.0.0.1:{self.server_port}{self.prefix}", token)
        self.report["port"] = self.server_port

    def record(self, status):
        with self.lock:
            self.report.update(status=status, at=int(time.time()))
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
            if payload.get("model") != relay.model:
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
                    relay.record(status)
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


def start_relay(store, profile):
    marker = store.root / "routes" / (secrets.token_hex(16) + ".json")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    args = [sys.executable]
    if not getattr(sys, "frozen", False):
        args.append(str(Path(__file__).resolve().parents[1] / "app.py"))
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    env["SWITCHER_LAUNCH"] = encrypt_key(
        json.dumps([str(store.codex_home()), profile, token, str(marker)])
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
                port = int(json.loads(marker.read_text("utf-8"))["port"])
                return Route(f"http://127.0.0.1:{port}/switcher/{marker.stem}/v1", token), child
            time.sleep(0.08)
        raise SwitcherError("本机转发未就绪，已停止切换。")
    except Exception:
        if child.poll() is None:
            child.terminate()
        raise


def serve():
    from .core import desktop_processes

    home, profile, token, path = json.loads(decrypt_key(os.environ.pop("SWITCHER_LAUNCH")))
    marker = Path(path)
    with Relay(Path(home), profile, token, marker) as server:
        try:
            server.record(0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            deadline = time.monotonic() + 60
            activated = running = False
            while True:
                time.sleep(2)
                if server.route.active(server.home):
                    activated = True
                    if desktop_processes():
                        running = True
                    elif running:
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


def recent_request(home, since):
    """Only inspect bounded structured transport diagnostics. Do not return raw log strings."""
    from contextlib import closing

    try:
        with closing(
            sqlite3.connect((home / "logs_2.sqlite").as_uri() + "?mode=ro", uri=True, timeout=0.2)
        ) as conn:
            rows = conn.execute(
                """select target,feedback_log_body from logs
                      where ts>=? and thread_id is not null
                      and target in ('codex_http_client::client','feedback_tags')
                      order by ts desc, ts_nanos desc,id desc limit 60""",
                (int(since),),
            )
            for target, body in rows:
                if not body or "/responses" not in body:
                    continue
                if target == "codex_http_client::client":
                    match = re.search(
                        r"https?://([A-Za-z0-9.-]+(?::\d+)?)/[A-Za-z0-9_./-]*responses\b", body
                    )
                    if match:
                        status = re.search(r"\bstatus[= ](\d{3})", body)
                        return match[1].lower(), int(status[1]) if status else 0
                elif 'endpoint="/responses"' in body:
                    if 'auth_error_code="invalid_api_key"' in body:
                        return "invalid_api_key", 401
                    if 'auth_mode="Chatgpt"' in body and 'auth_error=""' in body:
                        return "ChatGPT", 0
                    if 'auth_mode="ApiKey"' in body:
                        return "API Key", 0
    except sqlite3.Error:
        pass
    return "", 0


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
                return Observation("本机转发已停止", "请从 Switcher 重新启动 Codex", "amber")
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
            if saved and saved.get("revision") != state.get("revision"):
                name += "（修改前的档案）"
                who = ""
            if status == 0 or 200 <= status < 300:
                target, _ = recent_request(home, max(since, state["at"] + 1 if status else since))
                if target and target not in ("API Key", "127.0.0.1:" + match[1]):
                    return Observation("请求异常", f"最近请求 {target}，请核对接口", "amber", who)
            if status == 0:
                return Observation("转发已就绪", name + " · 等待首个对话请求", "gray", who)
            stamp = time.strftime("%H:%M:%S", time.localtime(state["at"]))
            if 200 <= status < 300:
                return Observation(
                    "已生效", f"{name} · {state['model']} · {stamp} HTTP {status}", "green", who
                )
            detail = {
                -1: "配置不匹配，已拦截",
                -2: "连接失败",
                401: "401 认证失败",
                403: "403 拒绝访问",
            }.get(status, f"HTTP {status}")
            if 300 <= status < 400:
                detail += " 重定向已拦截"
            return Observation("请求异常", f"{name} · {stamp} {detail}", "amber", who)
        target, code = recent_request(home, since)
        if has_chatgpt_login(auth) and route_matches(doc) and not doc.get("chatgpt_base_url"):
            if target == "ChatGPT":
                return Observation(
                    "ChatGPT 认证已生效",
                    "最近请求使用官方登录 · 日志未显示完整地址",
                    "green",
                    "chatgpt",
                )
            if target == "chatgpt.com" and 200 <= code < 300:
                return Observation("已生效", "chatgpt.com · HTTP " + str(code), "green", "chatgpt")
            if not target:
                return Observation("已配置 ChatGPT", "等待对话请求验证", "gray", "chatgpt")
        detail = f"最近请求 {target}" if target else "请从 Switcher 重新启动 Codex"
        return Observation("接口待核对", detail + (" · HTTP " + str(code) if code else ""), "amber")
    except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError):
        return Observation("尚未确认运行账户", "配置或转发状态暂不可读", "amber")
