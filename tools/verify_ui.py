"""Exercise real Qt forms and callbacks using disposable account data."""

from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QThread
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog
from switcher.core import Store, SwitcherError, decrypt_key, make_profile
from switcher.ui import ProfileDialog, Window, apply_theme

app = QApplication([])
apply_theme(app)
with tempfile.TemporaryDirectory() as temporary:
    store = Store(Path(temporary))
    window = Window(store, probe=False)
    window.show()
    app.processEvents()
    dialog = ProfileDialog(window, make_profile(), new=True)
    dialog.show()
    dialog.name.setText("UI test account")
    dialog.model.setText("test-model")
    dialog.key.setText("sk-ui-test-not-real")
    QTest.mouseClick(
        dialog.save_button, __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.MouseButton.LeftButton
    )
    app.processEvents()
    assert dialog.result() == QDialog.DialogCode.Accepted
    reopened = Store(store.root)
    assert reopened.selected["name"] == "UI test account"
    assert decrypt_key(reopened.selected["api_key"]) == "sk-ui-test-not-real"
    assert "sk-ui-test-not-real" not in store.path.read_text(encoding="utf-8")
    edited = ProfileDialog(window, reopened.selected)
    edited.base_url.setText("https://example.org/v1")
    try:
        edited.values(require_key=True)
    except SwitcherError:
        pass
    else:
        raise AssertionError("Changed endpoint silently reused stored credentials")
    edited.close()
    window.refresh_pages()
    window.navigate(1)
    assert window.stack.currentIndex() == 1
    window.set_filter("chatgpt")
    window.navigate(2)
    assert window.stack.currentIndex() == 2
    official = ProfileDialog(window, make_profile("chatgpt"), new=True)
    official.show()
    app.processEvents()
    assert not official.api_panel.isVisible()
    assert official.official_hint.isVisible()
    official.close()
    results = []

    def completed(value):
        assert QThread.currentThread() == app.thread(), "UI callback ran on a worker thread"
        results.append(value)

    window.work(lambda: 42, completed)
    for _ in range(100):
        QTest.qWait(20)
        if results:
            break
    assert results == [42]
    assert not window.jobs
    window.close()
    app.processEvents()
print(
    "UI form save, encrypted persistence, navigation, filters, account types and main-thread callbacks passed."
)
