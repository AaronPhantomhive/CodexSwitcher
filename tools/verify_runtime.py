"""Use the installed app-server with temporary history, a loopback API and synthetic keys."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Queue
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from switcher import __version__
from switcher.core import Store, child_environment, discover_installation, encrypt_key, make_profile
from switcher.routing import ALIASES, observe, start_relay

events = []


class LocalAPI(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_CONNECT(self):
        self.send_error(403)

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        events.append((self.path, self.headers.get("Authorization"), payload.get("model")))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(
            b'data: {"type":"response.created","response":{"id":"resp_1"}}\n\n'
            b'data: {"type":"response.completed","response":{"id":"resp_1","status":"completed","output":[]}}\n\n'
        )


def probe(store, profile, cli, base, threads=None, send=True):
    env = child_environment(store, profile)
    for key in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY"):
        env[key] = base
    env["NO_PROXY"] = "127.0.0.1,localhost"
    proc = subprocess.Popen(
        [str(cli), "app-server"],
        env=env,
        cwd=store.root,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    responses = Queue()

    def reader():
        for line in proc.stdout:
            responses.put(json.loads(line))

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()

    def call(method, params):
        proc.stdin.write(json.dumps(dict(method=method, params=params, id=method)) + "\n")
        proc.stdin.flush()
        while True:
            r = responses.get(timeout=15)
            if r.get("id") == method:
                if "error" in r:
                    raise RuntimeError(f"{method} rejected for {key}: {r['error']['code']}")
                return r["result"]

    key = "startup"
    try:
        call("initialize", {"clientInfo": {"name": "codex-switcher-check", "version": __version__}})
        config = call("config/read", {"includeLayers": False})["config"]
        assert config["model_provider"] == "openai"
        if not send:
            assert not config.get("openai_base_url")
            assert base not in json.dumps(config)
        result = {}
        for key in ("openai", *ALIASES):
            if threads:
                r = call("thread/resume", {"threadId": threads[key]})
            else:
                r = call("thread/start", {"modelProvider": key, "model": "gpt-5.5"})
            assert r["modelProvider"] == key
            tid = r["thread"]["id"]
            result[key] = tid
            if threads:
                assert threads[key] == tid
            if not send:
                continue
            before = len(events)
            call(
                "turn/start", {"threadId": tid, "input": [{"type": "text", "text": "local check"}]}
            )
            while True:
                r = responses.get(timeout=15)
                if r.get("method") == "error":
                    raise RuntimeError(f"Request failed for {key}")
                if r.get("method") == "turn/completed":
                    assert r["params"]["turn"]["status"] == "completed"
                    break
            assert events[before:] == [
                ("/v1/responses", "Bearer " + profile["model"], profile["model"])
            ], key
        return result
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        thread.join(timeout=2)
        proc.stdin.close()
        proc.stdout.close()


installation = discover_installation()
assert installation and installation.cli and installation.isolation_recognized
print("Installed desktop:", installation.version)
with tempfile.TemporaryDirectory() as temporary, ThreadingHTTPServer(
    ("127.0.0.1", 0), LocalAPI
) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    store = Store(Path(temporary))
    threads = None
    for model in ("test-a", "test-b"):
        api = make_profile()
        api.update(base_url=base + "/v1", model=model, api_key=encrypt_key(model))
        route, helper = start_relay(store, api)
        try:
            store.prepare(api, route=route)
            threads = probe(store, api, installation.cli, base, threads)
            assert observe(store, [{}]).tone == "green"
            print(model, "all three providers reached only the expected local model and key")
        finally:
            helper.terminate()
            helper.wait(timeout=10)
    official = make_profile("chatgpt")
    store.prepare(official, apply_auth=False)
    (store.codex_home() / "auth.json").unlink()
    probe(store, official, installation.cli, base, threads, send=False)
    print("Official configuration resumed all three history IDs without sending messages")
    server.shutdown()
