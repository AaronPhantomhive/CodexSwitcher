"""Check generated profiles against the locally installed Codex app-server."""

from pathlib import Path
import json
from queue import Queue
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from switcher.core import Store, child_environment, discover_installation, encrypt_key, make_profile


def probe(store, profile, cli):
    store.prepare(profile, apply_auth=False)
    proc = subprocess.Popen(
        [str(cli), "app-server"],
        env=child_environment(store, profile),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    responses = Queue()

    def reader():
        for line in proc.stdout:
            try:
                responses.put(json.loads(line))
            except ValueError:
                pass

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()

    def request(method, params, request_id):
        proc.stdin.write(json.dumps({"id": request_id, "method": method, "params": params}) + "\n")
        proc.stdin.flush()
        for _ in range(30):
            item = responses.get(timeout=15)
            if item.get("id") == request_id:
                if "error" in item:
                    raise RuntimeError(
                        "App-server rejected " + method + ": " + str(item["error"].get("code"))
                    )
                return item["result"]
        raise RuntimeError("No app-server response")

    try:
        request(
            "initialize", {"clientInfo": {"name": "codex-switcher-check", "version": "0.1.0"}}, 1
        )
        account = request("account/read", {"refreshToken": False}, 2)
        expected = profile["kind"] == "chatgpt"
        assert account.get("requiresOpenaiAuth") is expected, "Unexpected auth routing"
        print(
            profile["kind"]
            + ": config parsed; requiresOpenaiAuth="
            + str(account.get("requiresOpenaiAuth"))
        )
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        proc.stdin.close()
        proc.stdout.close()
        proc.stderr.close()
        thread.join(timeout=2)


installation = discover_installation()
assert installation and installation.cli and installation.isolation_recognized
print("Installed desktop:", installation.version, "isolated environment entry points recognized")
with tempfile.TemporaryDirectory() as temporary:
    store = Store(Path(temporary))
    api = make_profile("api")
    api.update(
        base_url="http://127.0.0.1:9",
        model="test-model",
        api_key=encrypt_key("sk-runtime-check-not-real"),
    )
    probe(store, api, installation.cli)
    probe(store, make_profile("chatgpt"), installation.cli)
