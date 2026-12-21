"""Exercise login fallback and cancellation without real OAuth credentials."""

from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QProcess
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from switcher.core import Installation, Store, auth_status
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

    def parameters(store, profile, installation, device=False):
        calls.append(device)
        args = [sys.executable, "-u", str(worker)]
        if device:
            args.append("--device-auth")
        return args, root, dict(__import__("os").environ)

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
    window.close()
    app.processEvents()
print(
    "Login errors stayed visible; port error triggered device fallback; URL/code displayed; cancellation stopped child; 403 explained."
)
