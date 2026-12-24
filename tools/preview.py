"""Render the real Qt interface without capturing the user's desktop."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "windows" if os.name == "nt" else "offscreen")
from pathlib import Path
import struct
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Qt
from PySide6.QtWidgets import QApplication
from switcher.core import Store, Installation, encrypt_key
from switcher.ui import ProfileDialog, Window, app_icon, apply_theme

app = QApplication([])
apply_theme(app)
out = Path(__file__).resolve().parents[1] / "assets"
out.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as temporary:
    store = Store(Path(temporary))
    store.data["codex_home"] = r"C:\Demo\.codex"
    for demo in store.profiles:
        demo["project"] = r"C:\Demo\Workspace"
    profile = store.profiles[1]
    profile.update(
        name="日常开发 API",
        model="your-model",
        base_url="https://api.example.com/v1",
        api_key=encrypt_key("sk-preview-not-a-real-key"),
    )
    store.profiles[0]["model"] = "demo-model"
    with patch("switcher.ui.auth_status", return_value=("pending", "尚未登录")), patch.object(
        store, "can_activate_chatgpt", return_value=False
    ):
        window = Window(store, probe=False)
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.scanned(Installation(Path(r"C:\Demo\ChatGPT.exe"), None, "Demo", False))
        window.polled([{"pid": 1}])
    window.show()
    app.processEvents()
    window.grab().save(str(out / "preview.png"))
    window.navigate(2)
    app.processEvents()
    window.grab().save(str(out / "settings.png"))
    dialog = ProfileDialog(window, profile)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dialog.show()
    app.processEvents()
    dialog.grab().save(str(out / "editor.png"))
    dialog.close()
    window.close()

png = QByteArray()
buffer = QBuffer(png)
buffer.open(QIODevice.OpenModeFlag.WriteOnly)
app_icon().pixmap(256, 256).save(buffer, "PNG")
data = bytes(png)
(out / "app.ico").write_bytes(
    struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(data), 22) + data
)
print("Rendered preview, settings, editor and application icon.")
