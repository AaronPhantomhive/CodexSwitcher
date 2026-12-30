import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import tomlkit
from switcher.routing import ALIASES, OFFICIAL, Route
from unittest.mock import Mock
from switcher.core import (
    Installation,
    Store,
    SwitcherError,
    auth_status,
    child_environment,
    decrypt_key,
    encrypt_key,
    import_current,
    launch_desktop,
    make_profile,
    login_parameters,
    test_connection,
    validate_profile,
    exit_desktop,
)


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "switcher")
        self.route = Route("http://127.0.0.1:9/switcher/" + "a" * 32 + "/v1", "cs-local-test")
        relay = patch(
            "switcher.core.start_relay", return_value=(self.route, Mock(poll=lambda: None))
        )
        relay.start()
        self.addCleanup(relay.stop)
        self.api = make_profile("api", '测试 "API"\\配置')
        self.api.update(model='model-"test"', api_key=encrypt_key("sk-unit-test-not-real"))

    def tearDown(self):
        self.temp.cleanup()

    def test_dpapi_roundtrip_and_fail_closed(self):
        secret = "sk-unit-test-密钥"
        encrypted = encrypt_key(secret)
        self.assertNotIn(secret, encrypted)
        self.assertEqual(decrypt_key(encrypted), secret)
        with self.assertRaises(SwitcherError):
            decrypt_key("old-plaintext")
        with self.assertRaises(SwitcherError):
            decrypt_key("dpapi:broken")

    def test_profiles_share_the_original_codex_environment(self):
        other = make_profile()
        self.assertEqual(self.store.home(self.api), self.store.home(other))
        # Windows runners can use a short (8.3) path for the temporary directory.
        self.assertEqual(self.store.home(other), (self.store.root / "codex-home").resolve())

    def test_roundtrip_toml_preserves_unmanaged_settings(self):
        home = self.store.prepare(self.api, route=self.route)
        path = home / "config.toml"
        original = (
            path.read_text(encoding="utf-8")
            + "\n# user settings\n[features]\nexample_feature = true\n"
        )
        path.write_text(original, encoding="utf-8")
        self.api["model"] = "a-new-model"
        self.store.prepare(self.api, route=self.route)
        raw = path.read_text(encoding="utf-8")
        config = tomlkit.parse(raw)
        self.assertTrue(config["features"]["example_feature"])
        self.assertIn("# user settings", raw)
        self.assertEqual(config["model_provider"], "openai")
        self.assertEqual(config["openai_base_url"], self.route.url)
        for alias in ALIASES:
            self.assertEqual(config["model_providers"][alias]["base_url"], self.route.url)
            self.assertNotIn("env_key", config["model_providers"][alias])
        self.assertNotIn("sk-unit-test-not-real", raw)
        self.assertEqual((home / "config.toml.bak").read_text(encoding="utf-8"), original)

    def test_invalid_profile_does_not_write_config(self):
        self.api["model"] = ""
        with self.assertRaises(SwitcherError):
            self.store.prepare(self.api, route=self.route)
        self.assertFalse(self.store.home(self.api).exists())

    def test_switch_applies_both_credentials_and_preserves_shared_history(self):
        home = self.store.codex_home()
        home.mkdir(parents=True)
        original = '# original config\nmodel_provider="old_api"\n[plugins.example]\nenabled=true\n'
        (home / "config.toml").write_text(original, encoding="utf-8")
        history = home / "sessions" / "original.jsonl"
        history.parent.mkdir()
        history.write_bytes(b"original-session\n")
        credentials = b'{"auth_mode":"chatgpt","tokens":{"access_token":"unit-test-only"}}'
        official = make_profile("chatgpt")
        legacy_auth = self.store.legacy_home(official) / "auth.json"
        legacy_auth.parent.mkdir(parents=True)
        legacy_auth.write_bytes(credentials)
        self.store.prepare(self.api, route=self.route)
        api_auth = json.loads((home / "auth.json").read_text(encoding="utf-8"))
        self.assertEqual(api_auth, self.route.auth)
        self.store.prepare(official)
        self.assertEqual(
            (self.store.root / "original-config.toml").read_text(encoding="utf-8"), original
        )
        self.assertEqual(history.read_bytes(), b"original-session\n")
        self.assertEqual(
            json.loads((home / "auth.json").read_text(encoding="utf-8")), json.loads(credentials)
        )
        config = tomlkit.parse((home / "config.toml").read_text(encoding="utf-8"))
        self.assertEqual(config["model_provider"], "openai")
        self.assertTrue(config["plugins"]["example"]["enabled"])

    def test_official_profile_uses_default_model_and_local_auth_store(self):
        profile = make_profile("chatgpt")
        home = self.store.codex_home()
        home.mkdir(parents=True)
        (home / "auth.json").write_text(
            '{"auth_mode":"chatgpt","tokens":{"access_token":"unit-test"}}', encoding="utf-8"
        )
        config_path = home / "config.toml"
        config_path.write_text(
            'model_provider = "switcher_api"\n[model_providers.openai]\n'
            'base_url = "https://proxy.example/v1"\nenv_key = "TEST_KEY"\n',
            encoding="utf-8",
        )
        config = tomlkit.parse(
            (self.store.prepare(profile) / "config.toml").read_text(encoding="utf-8")
        )
        self.assertEqual(config["cli_auth_credentials_store"], "file")
        self.assertEqual(config["model_provider"], "openai")
        self.assertNotIn("model", config)
        self.assertNotIn("openai", config.get("model_providers", {}))
        self.assertEqual(self.store.official_provider_override(), "")

    def test_chatgpt_clears_case_variants_even_when_default_is_already_official(self):
        home = self.store.codex_home()
        home.mkdir()
        path = home / "config.toml"
        auth = home / "auth.json"
        original_auth = b'{"auth_mode":"chatgpt","tokens":{"access_token":"dummy"}}'
        auth.write_bytes(original_auth)
        for aliases in (["OpenAI"], ["OPENAI", "opEnAi", "openai"]):
            with self.subTest(aliases=aliases):
                original = (
                    'model_provider = "openai"\n'
                    + "".join(
                        f'[model_providers.{key}]\nbase_url="https://proxy.example"\n'
                        'requires_openai_auth=true\nexperimental_bearer_token="test-only"\n'
                        for key in aliases
                    )
                    + '[model_providers.other]\nbase_url="https://other.example"\n'
                )
                path.write_text(original, encoding="utf-8")
                warning = self.store.official_provider_override()
                self.assertTrue(warning)
                self.assertNotIn("proxy.example", warning)
                self.store.prepare(make_profile("chatgpt"))
                data = tomlkit.parse(path.read_text(encoding="utf-8"))
                self.assertEqual(data["model_provider"], "openai")
                self.assertIn("other", data["model_providers"])
                for key in (set(aliases) | set(ALIASES)) - {"openai"}:
                    self.assertEqual(data["model_providers"][key], OFFICIAL)
                self.assertNotIn("openai", data["model_providers"])
                self.assertEqual(auth.read_bytes(), original_auth)
                self.assertFalse(self.store.official_provider_override())
                self.assertEqual((home / "config.toml.bak").read_text(encoding="utf-8"), original)

    def test_chatgpt_login_clears_root_endpoint_override(self):
        home = self.store.codex_home()
        home.mkdir()
        path = home / "config.toml"
        path.write_text('openai_base_url="https://proxy.example"\n', encoding="utf-8")
        self.assertTrue(self.store.official_provider_override())
        self.store.prepare(make_profile("chatgpt"), apply_auth=False)
        self.assertNotIn("openai_base_url", tomlkit.parse(path.read_text(encoding="utf-8")))
        self.assertFalse(self.store.official_provider_override())

    def test_launch_aborts_if_official_config_cannot_be_verified(self):
        desktop = self.root / "ChatGPT.exe"
        desktop.touch()
        home = self.store.codex_home()
        home.mkdir()
        (home / "auth.json").write_text('{"tokens":{"access_token":"dummy"}}')
        with patch("switcher.core.exit_desktop"), patch.object(
            self.store, "official_provider_override", return_value="conflict"
        ), patch("switcher.core.subprocess.Popen") as spawn:
            with self.assertRaises(SwitcherError):
                launch_desktop(
                    self.store, make_profile("chatgpt"), Installation(desktop, None, "test", True)
                )
            spawn.assert_not_called()

    def test_store_crud_and_invalid_state_not_overwritten(self):
        self.store.put(self.api)
        reopened = Store(self.store.root)
        self.assertEqual(reopened.selected["id"], self.api["id"])
        reopened.remove(self.api["id"])
        self.assertIsNotNone(Store(self.store.root).selected)
        self.store.path.write_text("invalid JSON", encoding="utf-8")
        with self.assertRaises(SwitcherError):
            Store(self.store.root)
        self.assertEqual(self.store.path.read_text(), "invalid JSON")

    def test_import_only_active_provider_and_does_not_copy_tokens(self):
        source = self.root / "source"
        source.mkdir()
        path = source / "config.toml"
        raw = 'model_provider="active"\nmodel="chosen-model"\n[model_providers.active]\nbase_url="https://example.com/v1"\nexperimental_bearer_token="sk-import-test"\n[model_providers.other]\nexperimental_bearer_token="sk-wrong-provider"\n'
        path.write_text(raw, encoding="utf-8")
        (source / "auth.json").write_text(json.dumps({"tokens": {"access_token": "do-not-copy"}}))
        imported = import_current(path)
        self.assertEqual(decrypt_key(imported["api_key"]), "sk-import-test")
        self.assertEqual(imported["model"], "chosen-model")
        self.assertNotIn("do-not-copy", json.dumps(imported))
        self.assertEqual(path.read_text(encoding="utf-8"), raw)

    def test_child_env_does_not_inherit_wrong_credentials(self):
        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "wrong",
                "CODEX_ACCESS_TOKEN": "wrong",
                "ELECTRON_RUN_AS_NODE": "1",
                "BROWSER_USE_ACCESS_PIPE_PATH": "old",
            },
        ):
            env = child_environment(self.store, self.api)
            self.assertNotIn("sk-unit-test-not-real", env.values())
            self.assertEqual(env["CODEX_HOME"], str(self.store.home(self.api)))
            self.assertNotIn("CODEX_ELECTRON_USER_DATA_PATH", env)
            for name in (
                "OPENAI_API_KEY",
                "CODEX_ACCESS_TOKEN",
                "ELECTRON_RUN_AS_NODE",
                "BROWSER_USE_ACCESS_PIPE_PATH",
            ):
                self.assertNotIn(name, env)
            official = child_environment(self.store, make_profile("chatgpt"))
            self.assertNotIn("CODEX_SWITCHER_API_KEY", official)

    def test_launch_blocked_before_write_when_desktop_running(self):
        desktop = self.root / "ChatGPT.exe"
        desktop.touch()
        install = Installation(desktop, None, "test", True)
        with patch("switcher.core.exit_desktop", side_effect=SwitcherError("退出超时")), patch(
            "switcher.core.subprocess.Popen"
        ) as popen:
            with self.assertRaises(SwitcherError):
                launch_desktop(self.store, self.api, install)
            popen.assert_not_called()
        self.assertFalse(self.store.home(self.api).exists())

    def test_launch_arguments_and_secret_not_on_command_line(self):
        desktop = self.root / "ChatGPT.exe"
        desktop.touch()
        install = Installation(desktop, None, "test", True)
        with patch("switcher.core.desktop_processes", return_value=[]), patch(
            "switcher.core.subprocess.Popen"
        ) as popen:
            popen.return_value.wait.side_effect = subprocess.TimeoutExpired("desktop", 3.5)
            launch_desktop(self.store, self.api, install)
            args, kwargs = popen.call_args
            self.assertEqual(args[0], [str(install.desktop)])
            self.assertNotIn("sk-unit-test-not-real", repr(args))
            self.assertNotIn("sk-unit-test-not-real", kwargs["env"].values())

    def test_exit_waits_for_all_processes_without_forcing(self):
        desktop = self.root / "ChatGPT.exe"
        install = Installation(desktop, None, "test", True)
        with patch(
            "switcher.core.desktop_processes", side_effect=[[{"pid": 123}], [{"pid": 123}], []]
        ), patch("switcher.core.process_image", return_value=desktop), patch(
            "switcher.core.post_close_windows", return_value=0
        ), patch(
            "switcher.core.subprocess.run"
        ) as run, patch(
            "switcher.core.time.sleep"
        ) as sleep:
            exit_desktop(install)
            self.assertEqual(run.call_args[0][0], ["taskkill", "/PID", "123"])
            self.assertNotIn("/F", run.call_args[0][0])
            sleep.assert_not_called()

    def test_exit_timeout_does_not_force_or_restart(self):
        desktop = self.root / "ChatGPT.exe"
        install = Installation(desktop, None, "test", True)
        with patch("switcher.core.desktop_processes", return_value=[{"pid": 123}]), patch(
            "switcher.core.process_image", return_value=desktop
        ), patch("switcher.core.post_close_windows", return_value=0), patch(
            "switcher.core.subprocess.run"
        ) as run:
            with self.assertRaisesRegex(SwitcherError, "关闭了窗口"):
                exit_desktop(install, timeout=0)
            self.assertEqual(run.call_args[0][0], ["taskkill", "/PID", "123"])

    def test_exit_does_not_close_unverified_app(self):
        install = Installation(self.root / "ChatGPT.exe", None, "test", True)
        with patch("switcher.core.desktop_processes", return_value=[{"pid": 123}]), patch(
            "switcher.core.process_image", return_value=self.root / "other" / "ChatGPT.exe"
        ), patch("switcher.core.subprocess.run") as run:
            with self.assertRaises(SwitcherError):
                exit_desktop(install)
            run.assert_not_called()

    def test_force_exit_requires_verified_target_and_marks_force_flag(self):
        desktop = self.root / "ChatGPT.exe"
        install = Installation(desktop, None, "test", True)
        with patch("switcher.core.desktop_processes", side_effect=[[{"pid": 123}], []]), patch(
            "switcher.core.process_image", return_value=desktop
        ), patch("switcher.core.subprocess.run") as run:
            from switcher.core import force_exit_desktop

            force_exit_desktop(install)
            self.assertEqual(run.call_args[0][0], ["taskkill", "/PID", "123", "/F"])
        with patch("switcher.core.desktop_processes", return_value=[{"pid": 456}]), patch(
            "switcher.core.process_image", return_value=self.root / "unrelated.exe"
        ), patch("switcher.core.subprocess.run") as run:
            from switcher.core import force_exit_desktop

            with self.assertRaises(SwitcherError):
                force_exit_desktop(install)
            run.assert_not_called()

    def test_launch_closes_before_modifying_config(self):
        desktop = self.root / "ChatGPT.exe"
        desktop.touch()
        install = Installation(desktop, None, "test", True)
        order = []
        real_prepare = self.store.applied

        def prepare(profile, **kwargs):
            order.append("prepare")
            return real_prepare(profile, **kwargs)

        with patch(
            "switcher.core.exit_desktop", side_effect=lambda _: order.append("exit")
        ), patch.object(self.store, "applied", side_effect=prepare), patch(
            "switcher.core.subprocess.Popen",
            side_effect=lambda *a, **kw: order.append("launch")
            or Mock(wait=Mock(side_effect=subprocess.TimeoutExpired("desktop", 3.5))),
        ):
            launch_desktop(self.store, self.api, install)
        self.assertEqual(order, ["exit", "prepare", "launch"])

    def test_invalid_profile_does_not_close_app(self):
        self.api["model"] = ""
        with patch("switcher.core.exit_desktop") as stop:
            with self.assertRaises(SwitcherError):
                launch_desktop(
                    self.store, self.api, Installation(Path("ChatGPT.exe"), None, "test", True)
                )
            stop.assert_not_called()

    def test_official_login_uses_isolated_home(self):
        profile = make_profile("chatgpt")
        install = Installation(Path("ChatGPT.exe"), Path("codex.exe"), "test", True)
        for device in [False, True]:
            workspace = self.root / str(device)
            workspace.mkdir()
            args, home, env = login_parameters(self.store, profile, install, device, home=workspace)
            self.assertEqual(args, ["codex.exe", "login"] + (["--device-auth"] if device else []))
            self.assertEqual(env["CODEX_HOME"], str(workspace))
            self.assertEqual(home, workspace)
            self.assertNotIn("CODEX_SWITCHER_API_KEY", env)
            self.assertFalse(self.store.codex_home().exists())
            self.assertFalse((home / "auth.json").exists())
            self.assertEqual(
                tomlkit.parse((home / "config.toml").read_text())["cli_auth_credentials_store"],
                "file",
            )

    def test_auth_status_does_not_mistake_api_key_for_chatgpt(self):
        home = self.root / "auth-test"
        home.mkdir()
        self.assertEqual(auth_status(home)[0], "pending")
        (home / "auth.json").write_text(
            json.dumps({"auth_mode": "apikey", "OPENAI_API_KEY": "dummy"})
        )
        self.assertEqual(auth_status(home)[0], "pending")
        (home / "auth.json").write_text(json.dumps({"tokens": {"access_token": "dummy"}}))
        self.assertEqual(auth_status(home), ("ready", "已保存登录凭据"))

    def test_network_probe_auth_errors_and_redirects(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers.get("Authorization")))
                if self.path.startswith("/unauthorized"):
                    self.send_response(401)
                    self.end_headers()
                    return
                if self.path.startswith("/redirect"):
                    self.send_response(302)
                    self.send_header("Location", "/destination")
                    self.end_headers()
                    return
                if self.path.startswith("/missing"):
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"data": [{"id": 'model-"test"'}]}).encode())

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for prefix, expected in (
                ("", "ok"),
                ("/unauthorized", "error"),
                ("/redirect", "error"),
                ("/missing", "partial"),
            ):
                self.api["base_url"] = f"http://127.0.0.1:{server.server_port}{prefix}"
                self.assertEqual(test_connection(self.api)[0], expected)
            self.assertFalse(any(path == "/destination" for path, _ in seen))
            self.assertTrue(all(auth == "Bearer sk-unit-test-not-real" for _, auth in seen))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
