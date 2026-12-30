"""Rollback, isolated sign-in and interprocess coordination, using disposable data."""

import json
import base64
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from switcher.core import (
    Store,
    desktop_processes,
    verified_desktop_pids,
    Installation,
    apply_login,
    login_parameters,
    launch_desktop,
    make_profile,
    verify_startup,
)
from switcher.routing import Route, start_relay
from switcher.storage import SwitcherError, atomic_bytes, decrypt_key, encrypt_key, exclusive_lock


class SwitchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "state")
        self.home = self.store.codex_home()
        self.home.mkdir()
        self.config = self.home / "config.toml"
        self.auth = self.home / "auth.json"
        self.config.write_bytes(b'# existing\r\nmodel="original"\r\n')
        self.auth.write_bytes(b'{"auth_mode":"chatgpt","tokens":{"access_token":"old-login"}}\r\n')
        self.official = make_profile("chatgpt")
        self.api = make_profile()
        self.api.update(project=str(self.root), model="test", api_key=encrypt_key("test-key"))
        self.route = Route("http://127.0.0.1:9/switcher/" + "d" * 32 + "/v1", "cs-local-mock")
        self.helper = Mock()
        self.helper.poll.return_value = None
        desktop = self.root / "ChatGPT.exe"
        desktop.touch()
        self.install = Installation(desktop, Path(sys.executable), "test", True)
        for name, ret in [("exit_desktop", None), ("start_relay", (self.route, self.helper))]:
            stub = patch("switcher.core." + name, return_value=ret)
            stub.start()
            self.addCleanup(stub.stop)

    def test_process_detection_filters_both_cli_locations_and_unrelated_apps(self):
        package = self.root / "WindowsApps" / "OpenAI.Codex_1__test" / "app"
        paths = {
            1: self.install.desktop,
            2: package / "Codex.exe",
            3: package / "resources" / "codex.exe",
            4: self.root / "Codex" / "bin" / "hash" / "codex.exe",
            5: self.root / "unrelated" / "Codex.exe",
            6: self.root / "unrelated" / "ChatGPT.exe",
            7: package / "ChatGPT.exe",
        }
        listing = "\n".join(f'"{path.name}","{pid}"' for pid, path in paths.items()).encode()
        with patch("switcher.core.subprocess.check_output", return_value=listing), patch(
            "switcher.core.process_image", side_effect=paths.get
        ), patch("switcher.core.process_started", return_value=1):
            self.assertEqual(verified_desktop_pids(self.install), [1, 2, 7])
            paths[1] = None
            with self.assertRaises(SwitcherError):
                desktop_processes(self.install.desktop)

    def test_restore_original_bytes_stops_relay_and_preserves_login(self):
        original = b'\xef\xbb\xbf# before\r\nmodel="original"\r\n'
        self.config.write_bytes(original)
        self.store.prepare(self.api, route=self.route)
        active = self.config.read_bytes()
        receipt = self.store.root / "active-relay.dpapi"
        receipt.write_bytes(b"placeholder")
        with patch("switcher.core.desktop_processes", return_value=[]):
            self.store.restore_original(self.install, self.store.original_config())
        self.assertFalse(receipt.exists())
        self.assertFalse(self.auth.exists())
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(self.store.original_config(), original)
        self.assertEqual((self.home / "config.toml.bak").read_bytes(), active)
        self.assertTrue(self.store.can_activate_chatgpt(self.official))

    def test_restore_missing_config_keeps_official_login_encrypted(self):
        self.config.unlink()
        self.store.prepare(self.official)
        self.assertIsNone(self.store.original_config())
        with patch("switcher.core.desktop_processes", return_value=[]):
            self.store.restore_original(None, None)
        self.assertFalse(self.config.exists())
        self.assertFalse(self.auth.exists())
        self.assertTrue(self.store.can_activate_chatgpt(self.official))

    def test_empty_original_is_preserved_and_restore_rolls_back_on_io_error(self):
        self.config.write_bytes(b"")
        self.store.prepare(self.official)
        self.assertEqual(self.store.original_config(), b"")
        saved = self.snapshot()
        with patch("switcher.core.desktop_processes", return_value=[]), patch(
            "switcher.core.atomic_bytes", side_effect=OSError()
        ), self.assertRaises(SwitcherError):
            self.store.restore_original(None, b"")
        self.assertEqual(self.snapshot(), saved)
        with patch("switcher.core.desktop_processes", return_value=[]):
            self.store.restore_original(None, b"")
        self.assertEqual(self.config.read_bytes(), b"")

    def test_restore_rejects_bad_backup_and_unmanaged_auth(self):
        with self.assertRaises(SwitcherError):
            self.store.original_config()
        backup = self.store.root / "original-config.toml"
        backup.write_bytes(b"[")
        with self.assertRaises(SwitcherError):
            self.store.original_config()
        backup.write_bytes(b"# prior")
        self.auth.write_bytes(b'{"OPENAI_API_KEY":"other"}')
        saved = self.snapshot()
        with patch("switcher.core.desktop_processes", return_value=[]), self.assertRaises(
            SwitcherError
        ):
            self.store.restore_original(None, b"# prior")
        self.assertEqual(self.snapshot(), saved)
        with patch("switcher.core.exit_desktop") as close, self.assertRaises(SwitcherError):
            self.store.restore_original(self.install, b"# changed")
        close.assert_not_called()

    def test_restore_does_not_write_if_desktop_running(self):
        self.store.prepare(self.official)
        before = self.snapshot()
        with patch("switcher.core.desktop_processes", return_value=[{}]), self.assertRaises(
            SwitcherError
        ):
            self.store.restore_original(self.install, self.store.original_config())
        self.assertEqual(self.snapshot(), before)

    def snapshot(self):
        return {
            p: p.read_bytes()
            for p in self.store.root.rglob("*")
            if p.is_file() and p.suffix != ".lock"
        }

    def test_spawn_failure_restores_all_files_byte_for_byte(self):
        (self.home / "config.toml.bak").write_bytes(b"\xff\x00")
        saved = self.snapshot()
        with patch("switcher.core.subprocess.Popen", side_effect=OSError()), self.assertRaises(
            SwitcherError
        ):
            launch_desktop(self.store, self.api, self.install)
        self.assertEqual(saved, self.snapshot())
        self.helper.terminate.assert_called_once()

    def test_real_relay_cleanup_when_desktop_cannot_spawn(self):
        before = self.snapshot()
        process_factory = subprocess.Popen

        def spawn(args, **kwargs):
            if args[0] == str(self.install.desktop):
                raise OSError("simulated desktop failure")
            return process_factory(args, **kwargs)

        with patch("switcher.core.start_relay", start_relay), patch(
            "switcher.core.subprocess.Popen", side_effect=spawn
        ), self.assertRaisesRegex(SwitcherError, "已恢复"):
            launch_desktop(self.store, self.api, self.install)
        self.assertEqual(before, self.snapshot())

    def test_early_failure_removes_new_files(self):
        self.config.unlink()
        self.auth.unlink()
        before = self.snapshot()
        with patch("switcher.core.subprocess.Popen") as child, self.assertRaises(SwitcherError):
            child.return_value.wait.return_value = 9
            launch_desktop(self.store, self.api, self.install)
        self.assertEqual(before, self.snapshot())
        self.helper.terminate.assert_called_once()

    def test_relay_exit_during_startup_rolls_back(self):
        before = self.snapshot()
        self.helper.poll.side_effect = [None, 1, 1]
        with patch("switcher.core.subprocess.Popen") as spawn, self.assertRaises(SwitcherError):
            spawn.return_value.wait.side_effect = subprocess.TimeoutExpired("fake", 3.5)
            launch_desktop(self.store, self.api, self.install)
        self.assertEqual(before, self.snapshot())

    def test_zero_exit_requires_verified_handoff(self):
        child = Mock()
        child.wait.return_value = 0
        with patch("switcher.core.verified_desktop_pids", return_value=[]), self.assertRaises(
            SwitcherError
        ):
            verify_startup(child, self.install, timeout=0)
        with patch("switcher.core.verified_desktop_pids", return_value=[555]):
            verify_startup(child, self.install, timeout=0)

    def test_failed_return_to_official_preserves_backup(self):
        self.store.prepare(self.api, route=self.route)
        before = self.snapshot()
        with patch("switcher.core.subprocess.Popen", side_effect=OSError()), self.assertRaises(
            SwitcherError
        ):
            launch_desktop(self.store, self.official, self.install)
        self.assertEqual(before, self.snapshot())
        self.assertTrue(self.store.can_activate_chatgpt(self.official))

    def test_official_auth_lost_during_startup_restores_api_pair(self):
        self.store.prepare(self.api, route=self.route)
        before = self.snapshot()

        def lose_auth(timeout):
            self.auth.unlink()
            raise subprocess.TimeoutExpired("desktop", timeout)

        with patch("switcher.core.subprocess.Popen") as spawn, self.assertRaises(SwitcherError):
            spawn.return_value.wait.side_effect = lose_auth
            launch_desktop(self.store, self.official, self.install)
        self.assertEqual(before, self.snapshot())

    def test_partial_rollback_keeps_encrypted_recovery(self):
        previous = self.auth.read_bytes()

        def locked(path, value):
            if path == self.auth and value == previous:
                raise PermissionError()
            atomic_bytes(path, value)

        with patch("switcher.storage.atomic_bytes", side_effect=locked), self.assertRaisesRegex(
            SwitcherError, "未能完整回滚"
        ):
            with self.store.applied(self.api, route=self.route):
                raise OSError()
        (backup,) = self.store.root.glob("recovery-*.dpapi")
        encoded = backup.read_text()
        self.assertNotIn("old-login", encoded)
        data = json.loads(decrypt_key(encoded))
        self.assertEqual(base64.b64decode(data[str(self.auth)]), previous)
        self.assertIn(b"original", self.config.read_bytes())

    def test_login_requires_fresh_valid_credentials(self):
        old = self.snapshot()
        home = self.root / "isolated"
        home.mkdir()
        login_parameters(self.store, self.official, self.install, home=home)
        for value in ("null", "{}", "invalid", '{"auth_mode":"apikey","OPENAI_API_KEY":"dummy"}'):
            (home / "auth.json").write_text(value)
            with self.assertRaises(SwitcherError):
                apply_login(self.store, self.official, home)
            self.assertEqual(self.snapshot(), old)

    def test_failed_login_apply_restores_active_api_pair(self):
        self.store.prepare(self.api, route=self.route)
        before = self.snapshot()
        home = self.root / "login"
        home.mkdir()
        (home / "auth.json").write_text('{"tokens":{"access_token":"new-login"}}')
        with patch.object(
            self.store, "official_provider_override", return_value="conflict"
        ), self.assertRaises(SwitcherError):
            apply_login(self.store, self.official, home)
        self.assertEqual(self.snapshot(), before)

    def test_duplicate_transaction_cannot_write(self):
        before = self.snapshot()
        with exclusive_lock(self.store.root / "switch.lock", "busy"):
            with self.assertRaisesRegex(SwitcherError, "其他操作"):
                self.store.prepare(self.api, route=self.route)
        self.assertEqual(before, self.snapshot())
        self.store.prepare(self.api, route=self.route)
        self.assertTrue(self.route.active(self.home))

    def test_instance_lock_across_processes_released_after_crash(self):
        path = self.store.root / "instance.lock"
        script = """import sys, time
from pathlib import Path
from switcher.storage import exclusive_lock
with exclusive_lock(Path(sys.argv[1]),'busy'):
    print('ready',flush=True)
    time.sleep(20)
"""
        with subprocess.Popen(
            [sys.executable, "-B", "-c", script, str(path)],
            cwd=Path(__file__).resolve().parents[1],
            stdout=subprocess.PIPE,
            text=True,
        ) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(), "ready")
                with self.assertRaisesRegex(SwitcherError, "busy"):
                    with exclusive_lock(path, "busy"):
                        self.fail("Second instance acquired the lock")
            finally:
                child.kill()
                child.wait(timeout=5)
        with exclusive_lock(path, "busy"):
            self.assertTrue(path.exists())
