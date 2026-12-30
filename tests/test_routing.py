"""Exercise the same relay used by the desktop with disposable credentials only."""

import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import os
import time
from unittest.mock import patch
import sqlite3
import tempfile
import threading
import unittest

from switcher.core import (
    Store,
    SwitcherError,
    validate_profile,
    make_profile,
    encrypt_key,
    import_current,
)
from switcher.routing import (
    Relay,
    observe,
    recent_request,
    remember_relay,
    recover_relay,
    start_relay,
    stop_relay,
    LOCAL_URL,
)


class RoutingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name))
        self.home = self.store.codex_home()
        self.home.mkdir()
        self.events = []
        self.status = 200
        owner = self

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                owner.events.append(
                    (
                        self.path,
                        self.headers["Authorization"],
                        json.loads(body),
                        self.headers.get("Cookie"),
                    )
                )
                self.send_response(owner.status)
                self.send_header("Location", "/never")
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b"data: [DONE]\n\n")

        self.upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        self.run_server(self.upstream)
        self.api = make_profile()
        self.api.update(
            model="desired",
            base_url=f"http://127.0.0.1:{self.upstream.server_port}/v1",
            api_key=encrypt_key("disposable"),
        )
        self.store.put(self.api)
        self.marker = self.store.root / "routes" / ("a" * 32 + ".json")
        self.relay = Relay(self.home, self.api, "cs-local-example", self.marker)
        self.run_server(self.relay)
        self.relay.record(0)
        self.route = self.relay.route
        self.auth = self.home / "auth.json"
        self.config = self.home / "config.toml"
        self.login = {"auth_mode": "chatgpt", "tokens": {"access_token": "fake-login"}}
        self.auth.write_text(json.dumps(self.login))
        self.store.prepare(self.api, route=self.route)

    def run_server(self, server):
        threading.Thread(target=server.serve_forever, args=(0.025,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def send(self, path="/responses", token=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.relay.server_port, timeout=3)
        try:
            conn.request(
                "POST",
                self.relay.prefix + path,
                b'{"model":"previous","stream":true}',
                {"Authorization": "Bearer " + (token or self.route.token), "Cookie": "local-only"},
            )
            with conn.getresponse() as response:
                return response.status, response.read()
        finally:
            conn.close()

    def test_forwards_pinned_model_and_key_only_to_selected_endpoint(self):
        self.assertEqual(observe(self.store, [{}]).title, "转发已就绪")
        self.assertEqual(self.send(), (200, b"data: [DONE]\n\n"))
        self.assertEqual(
            self.events,
            [("/v1/responses", "Bearer disposable", {"model": "desired", "stream": True}, None)],
        )
        self.assertEqual(observe(self.store, [{}]).title, "已生效")
        self.assertEqual(self.send("/responses/compact")[0], 200)
        for path in (self.marker, self.auth, self.config):
            self.assertNotIn("disposable", path.read_text())
        self.assertNotIn(self.route.token, self.marker.read_text())
        with self.assertRaises(SwitcherError):
            import_current(home=self.home)

    def test_rewritten_model_visible_only_after_request(self):
        pending = observe(self.store, [{}])
        self.assertEqual(pending.target_model, "desired")
        self.assertFalse(pending.request_model)
        self.send()
        result = observe(self.store, [{}])
        self.assertEqual((result.client_model, result.request_model), ("previous", "desired"))
        self.assertTrue(result.rewritten)
        self.assertFalse(result.mismatch)

    def test_official_model_uses_same_log_record_and_never_falls_back_to_config(self):
        official = make_profile("chatgpt")
        official["model"] = "target"
        self.store.prepare(official)
        conn = sqlite3.connect(self.home / "logs_2.sqlite")
        self.addCleanup(conn.close)
        conn.execute(
            "create table logs(id integer primary key,ts,ts_nanos,target,thread_id,feedback_log_body)"
        )
        for index, (line, expected) in enumerate(
            [
                ('model=actual endpoint="/responses" auth_mode="Chatgpt" auth_error=""', "actual"),
                (
                    'model="target" endpoint="/responses" auth_mode="Chatgpt" auth_error=""',
                    "target",
                ),
                ('endpoint="/responses" auth_mode="Chatgpt" auth_error=""', ""),
                (
                    'model="private text" endpoint="/responses" auth_mode="Chatgpt" auth_error=""',
                    "",
                ),
            ]
        ):
            conn.execute(
                "insert into logs values(null,?,0,'feedback_tags','demo',?)",
                (int(time.time()) + 1 + index, line),
            )
            conn.commit()
            result = observe(self.store, [{}])
            self.assertEqual(result.target_model, "target")
            self.assertEqual(result.request_model, expected)
            self.assertEqual(result.mismatch, expected == "actual")

    def test_recover_after_child_termination_uses_same_route_and_original_profile(self):
        route, child = start_relay(self.store, self.api)
        try:
            self.store.prepare(self.api, route=route)
            processes = [{"started": time.time()}]
            remember_relay(self.store, self.api, route, time.time() - 1)
        finally:
            child.terminate()
            child.wait(timeout=10)
        marker = self.store.root / "routes" / (LOCAL_URL.fullmatch(route.url)[2] + ".json")
        os.utime(marker, (1, 1))
        self.store.select(self.store.profiles[0]["id"])
        self.assertEqual(observe(self.store, processes).recovery_url, route.url)
        self.assertFalse(observe(self.store, [{"started": time.time() + 10}]).recovery_url)
        before = self.config.read_bytes(), self.auth.read_bytes()
        with patch("switcher.core.desktop_processes", return_value=processes):
            restored = recover_relay(self.store, None, route.url)
        self.addCleanup(stop_relay, restored, marker)
        self.assertEqual((self.config.read_bytes(), self.auth.read_bytes()), before)
        self.assertEqual(self.events, [])
        self.assertEqual(observe(self.store, processes).title, "转发已就绪")
        conn = http.client.HTTPConnection(
            "127.0.0.1", int(LOCAL_URL.fullmatch(route.url)[1]), timeout=3
        )
        self.addCleanup(conn.close)
        conn.request(
            "POST",
            "/switcher/" + marker.stem + "/v1/responses",
            b'{"model":"old"}',
            {"Authorization": "Bearer " + route.token},
        )
        with conn.getresponse() as reply:
            self.assertEqual(reply.status, 200)
            reply.read()
        self.assertEqual(self.events[0][2]["model"], "desired")

    def test_recover_rejects_port_conflict_and_changed_profile(self):
        processes = [{"started": time.time()}]
        remember_relay(self.store, self.api, self.route, time.time() - 1)
        os.utime(self.marker, (1, 1))
        before = self.marker.read_bytes()
        with patch(
            "switcher.core.desktop_processes", return_value=processes
        ), self.assertRaisesRegex(SwitcherError, "原端口"):
            recover_relay(self.store, None, self.route.url)
        self.assertEqual(self.marker.read_bytes(), before)
        self.assertFalse(self.events)
        self.marker.unlink()
        self.assertTrue(observe(self.store, processes).recovery_url)
        self.store.put(dict(self.api, model="other"))
        self.assertFalse(observe(self.store, processes).recovery_url)
        with patch("switcher.core.desktop_processes", return_value=processes), patch(
            "switcher.routing.start_relay"
        ) as spawn, self.assertRaises(SwitcherError):
            recover_relay(self.store, None, self.route.url)
        spawn.assert_not_called()

    def test_refuses_foreign_auth_and_path(self):
        self.assertEqual(self.send(token="wrong")[0], 403)
        self.assertEqual(self.send("/../other")[0], 404)
        self.assertEqual(self.events, [])

    def test_configuration_drift_blocks_key_before_forwarding(self):
        original = self.config.read_text()
        for modified in (
            original.replace(self.route.url, "https://wrong.invalid", 1),
            original.replace("requires_openai_auth = true", "requires_openai_auth = false"),
        ):
            self.config.write_text(modified)
            self.assertEqual(self.send()[0], 409)
            self.assertEqual(observe(self.store, [{}]).tone, "amber")
        self.config.write_text(original)
        self.auth.write_text(json.dumps(self.login))
        self.assertEqual(self.send()[0], 409)
        self.assertFalse(self.events)

    def test_redirect_blocked_and_http_errors_visible(self):
        for status in (301, 307, 401, 403, 429, 500):
            self.status = status
            self.assertEqual(self.send()[0], 502 if status < 400 else status)
            state = observe(self.store, [{}])
            self.assertEqual(state.tone, "amber")
            self.assertIn(str(status), state.detail)
        self.assertEqual(len(self.events), 6)

    def test_official_login_restored_and_previous_relay_revoked(self):
        saved = self.store.root / "official.dpapi"
        self.assertNotIn("fake-login", saved.read_text())
        self.store.prepare(make_profile("chatgpt"))
        self.assertEqual(json.loads(self.auth.read_text()), self.login)
        self.assertFalse(saved.exists())
        self.assertFalse(self.store.official_provider_override())
        self.assertEqual(self.send()[0], 409)
        self.assertFalse(self.events)

    def test_saved_endpoint_binding_checked_before_launch(self):
        self.api["base_url"] = "https://other.invalid/v1"
        with self.assertRaises(SwitcherError):
            validate_profile(self.api)

    def test_selection_does_not_relabel_recent_traffic(self):
        self.send()
        self.store.select(self.store.profiles[0]["id"])
        self.assertEqual(observe(self.store, [{}]).profile, self.api["id"])
        self.store.put(dict(self.api, model="edited"))
        self.assertFalse(observe(self.store, [{}]).profile)

    def test_changed_local_token_invalidates_green_state(self):
        self.send()
        self.auth.write_text(
            json.dumps({"auth_mode": "apikey", "OPENAI_API_KEY": "cs-local-different"})
        )
        self.assertEqual(observe(self.store, [{}]).tone, "amber")
        self.assertEqual(self.send()[0], 409)
        self.assertEqual(len(self.events), 1)

    def test_dead_relay_not_shown_as_active(self):
        self.send()
        self.marker.unlink()
        self.assertEqual(observe(self.store, [{}]).tone, "amber")
        self.assertFalse(observe(self.store, []).profile)

    def test_only_recent_response_logs_count(self):
        conn = sqlite3.connect(self.home / "logs_2.sqlite")
        with conn:
            conn.execute(
                "create table logs(id integer primary key,ts,ts_nanos,target,thread_id,feedback_log_body)"
            )
            for ts, target, body in [
                (
                    100,
                    "codex_http_client::client",
                    "status=401 url: https://api.openai.com/v1/responses",
                ),
                (
                    101,
                    "codex_http_client::client",
                    "status=200 url: https://other.invalid/v1/models",
                ),
                (102, "other", "https://other.invalid/v1/responses"),
            ]:
                conn.execute("insert into logs values(null,?,0,?,'demo',?)", (ts, target, body))
        conn.close()
        self.assertEqual(recent_request(self.home, 100), ("api.openai.com", 401))
        self.assertEqual(recent_request(self.home, 100.5), ("", 0))
        self.assertEqual(recent_request(self.home, 101), ("", 0))
