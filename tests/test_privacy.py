"""Regression tests with disposable settings and synthetic credentials."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from switcher.routing import ALIASES, OFFICIAL, Route
from unittest.mock import Mock
from switcher.core import (
    Installation,
    Store,
    SwitcherError,
    auth_status,
    encrypt_key,
    import_current,
    launch_desktop,
    make_profile,
    validate_url,
)
from switcher.storage import atomic_write
from tools.source_archive import check_content, collect


class PrivacyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = Store(self.root / "state")
        self.home = self.store.codex_home()
        self.home.mkdir()
        self.config = self.home / "config.toml"
        self.auth = self.home / "auth.json"
        self.route = Route("http://127.0.0.1:9/switcher/" + "a" * 32 + "/v1", "cs-local-test")
        relay = patch(
            "switcher.core.start_relay", return_value=(self.route, Mock(poll=lambda: None))
        )
        relay.start()
        self.addCleanup(relay.stop)
        self.api = make_profile()
        self.api.update(model="demo", api_key=encrypt_key("synthetic"), project=str(self.root))

    def test_external_import_does_not_consult_credentials(self):
        self.config.write_text(
            'model_provider="demo"\n[model_providers.demo]\nbase_url="https://example.org/v1"\nenv_key="DEMO_VALUE"\n'
        )
        self.auth.write_text(json.dumps({"auth_mode": "apikey", "OPENAI_API_KEY": "adjacent"}))
        with patch.dict(os.environ, {"DEMO_VALUE": "environment"}):
            self.assertFalse(import_current(self.config)["api_key"])
            self.assertFalse(import_current(home=self.home)["api_key"])
        self.config.write_text('model_provider="openai"\n')
        self.assertFalse(import_current(self.config)["api_key"])
        self.assertTrue(import_current(home=self.home)["api_key"])

    def test_broken_settings_survive_open(self):
        for invalid in (None, [], 123):
            data = json.dumps({"profiles": [{"id": invalid}]})
            self.store.path.write_text(data)
            with self.assertRaises(SwitcherError):
                Store(self.store.root)
            self.assertEqual(self.store.path.read_text(), data)

    def test_malformed_auth_does_not_get_overwritten(self):
        self.auth.write_text("broken")
        with self.assertRaises(SwitcherError):
            self.store.prepare(self.api, route=self.route)
        self.assertFalse(self.config.exists())
        self.assertEqual(self.auth.read_text(), "broken")

    def test_incomplete_or_ambiguous_login_is_not_ready(self):
        for data in (
            {"auth_mode": "chatgpt"},
            {"tokens": {"access_token": " "}},
            {"auth_mode": "apikey", "tokens": {"access_token": "dummy"}},
        ):
            self.auth.write_text(json.dumps(data))
            self.assertNotEqual(auth_status(self.home)[0], "ready")
            self.assertFalse(self.store.can_activate_chatgpt(make_profile("chatgpt")))

    def test_failed_auth_replace_restores_config_bytes(self):
        original = b'# keep line endings\r\nmodel = "demo"\r\n'
        self.config.write_bytes(original)
        self.auth.write_text("{}")

        def fail_auth(path, value):
            if path == self.auth:
                raise PermissionError()
            atomic_write(path, value)

        with patch("switcher.core.atomic_write", side_effect=fail_auth):
            with self.assertRaises(SwitcherError):
                self.store.prepare(self.api, route=self.route)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(self.auth.read_text(), "{}")

    def test_launch_does_not_log_child_output(self):
        desktop = self.root / "ChatGPT.exe"
        desktop.touch()
        with patch("switcher.core.exit_desktop"), patch("switcher.core.subprocess.Popen") as spawn:
            spawn.return_value.wait.side_effect = subprocess.TimeoutExpired("desktop", 3.5)
            launch_desktop(self.store, self.api, Installation(desktop, None, "demo", False))
        for stream in ("stdout", "stderr"):
            self.assertEqual(spawn.call_args.kwargs[stream], subprocess.DEVNULL)
        self.assertFalse(list(self.root.rglob("*.log")))

    def test_invalid_port_or_ambiguous_url_is_rejected(self):
        for url in (
            "https://example.org:65536",
            "https://[",
            "https://" + "@example.org",
            "https://example.org/a b",
        ):
            with self.assertRaises(SwitcherError):
                validate_url(url)

    def test_export_ignores_local_data(self):
        (self.root / "settings.json").write_text("private")
        (self.root / "app.py").write_text("print(1)")
        self.assertEqual(collect(self.root, ("app.py",)), {"app.py": b"print(1)"})

    def test_export_errors_do_not_echo_content(self):
        for private in (
            "test" + "@example.org",
            "D:" + "/" + "Users" + "/" + "demo",
            "sk-" + "a" * 40,
        ):
            with self.assertRaises(ValueError) as error:
                check_content("app.py", private.encode())
            self.assertNotIn(private, str(error.exception))
