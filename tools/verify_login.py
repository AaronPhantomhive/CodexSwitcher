"""Exercise login fallback and cancellation without real OAuth credentials."""

from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QProcess
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from switcher.core import Installation, Store, auth_status, login_parameters
from switcher.ui import LoginDialog, Window, apply_theme

app = QApplication([])
apply_theme(app)
with tempfile.TemporaryDirectory() as temporary:
    root = Path(temporary)
    store = Store(root / "state")
    profile = store.profiles[0]
    window = Window(store, probe=False)
    window.installation = Installation(Path(sys.executable), Path(sys.executable), "test", True)
    worker = root / "fake_login.py"
    worker.write_text(
        """import sys, time
if "--device-auth" not in sys.argv:
    print("Error logging in: socket access denied (os error 10013)", flush=True)
    raise SystemExit(1)
print("https://auth.openai.com/codex/device", flush=True)
print("ABCD-EFGH", flush=True)
time.sleep(30)
""",
        encoding="utf-8",
    )
    calls = []

    shared = store.codex_home()
    shared.mkdir()
    config = shared / "config.toml"
    auth = shared / "auth.json"
    original = b'model_provider = "switcher_api"\n'
    previous = b'{"auth_mode":"apikey","OPENAI_API_KEY":"cs-local-test"}'
    config.write_bytes(original)
    auth.write_bytes(previous)
    workspaces = []

    def parameters(store, profile, installation, device=False, *, home):
        _, _, env = login_parameters(store, profile, installation, device, home=home)
        workspaces.append(home)
        assert home != shared and env["CODEX_HOME"] == str(home)
        calls.append(device)
        args = [sys.executable, "-u", str(worker)]
        if device:
            args.append("--device-auth")
        return args, home, env

    with patch("switcher.ui.login_parameters", parameters):
        dialog = LoginDialog(window, profile)
        dialog.show()
        dialog.start()
        for _ in range(200):
            QTest.qWait(20)
            if dialog.device_code:
                break
        assert calls == [False, True], calls
        assert dialog.isVisible(), "Dialog disappeared after login error"
        assert dialog.device_code == "ABCD-EFGH"
        assert dialog.open_button.isEnabled()
        assert dialog.copy_button.isVisible()
        assert dialog.login_url == "https://auth.openai.com/codex/device"
        process = dialog.process
        dialog.reject()
        for _ in range(100):
            QTest.qWait(20)
            if process.state() == QProcess.ProcessState.NotRunning:
                break
        assert process.state() == QProcess.ProcessState.NotRunning
        assert auth_status(store.home(profile))[0] == "pending"
        assert not dialog.isVisible()
        assert config.read_bytes() == original and auth.read_bytes() == previous
        assert not any(h.exists() for h in workspaces)

        def missing_program(*args, **kwargs):
            _, home, env = parameters(*args, **kwargs)
            return [str(home / "absent-login.exe")], home, env

        with patch("switcher.ui.login_parameters", missing_program):
            missing = LoginDialog(window, profile)
            missing.show()
            missing.start()
            for _ in range(100):
                QTest.qWait(20)
                if "无法启动" in missing.status.text():
                    break
            assert "无法启动" in missing.status.text()
            assert not any(h.exists() for h in workspaces)
            assert config.read_bytes() == original and auth.read_bytes() == previous
            missing.reject()
        worker.write_text(
            'print("Error logging in: device code request failed with status 403 Forbidden", flush=True)\nraise SystemExit(1)\n',
            encoding="utf-8",
        )
        failed = LoginDialog(window, profile)
        failed.show()
        failed.start(device=True)
        for _ in range(100):
            QTest.qWait(20)
            if "403" in failed.status.text():
                break
        assert failed.isVisible()
        assert "403" in failed.status.text()
        assert "403 Forbidden" in failed.log.toPlainText()
        failed.reject()
        assert config.read_bytes() == original and auth.read_bytes() == previous
        assert not any(h.exists() for h in workspaces)
        worker.write_text(
            "import pathlib\npathlib.Path('auth.json').write_text('"
            + '{"auth_mode":"chatgpt","tokens":{"access_token":"fresh"}}'
            + "')\n",
            encoding="utf-8",
        )
        success = LoginDialog(window, profile)
        success.show()
        success.start()
        for _ in range(100):
            QTest.qWait(20)
            if success.close_button.text() == "完成":
                break
        assert success.close_button.text() == "完成", success.status.text()
        assert auth_status(shared)[0] == "ready" and "fresh" in auth.read_text()
        assert not any(h.exists() for h in workspaces)
        success.reject()
        assert len(workspaces) == len(set(workspaces))
    window.close()
    app.processEvents()
print(
    "Isolated login passed: fallback, cancel, missing executable, 403, successful adoption and workspace cleanup."
)
