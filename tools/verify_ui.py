"""Exercise real Qt forms and callbacks using disposable account data."""

from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QThread
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFrame, QLabel, QPushButton, QMessageBox
from switcher import __version__
from switcher.core import Installation, Store, SwitcherError, decrypt_key, make_profile
from switcher.routing import Observation
from switcher.ui import ProfileDialog, Window, apply_theme, LicenseDialog

app = QApplication([])
apply_theme(app)
with tempfile.TemporaryDirectory() as temporary:
    store = Store(Path(temporary))
    window = Window(store, probe=False)
    window.show()
    app.processEvents()
    window.scanned(Installation(Path("ChatGPT.exe"), None, "demo", False))
    window.polled([{"pid": 1}])
    cards = window.sidebar.findChildren(QFrame, "SidebarStatus")
    assert len(cards) == 2
    assert f"v{__version__}" in [item.text() for item in cards[1].findChildren(QLabel)]

    def visible_buttons():
        return {
            item.text(): item for item in window.stack.currentWidget().findChildren(QPushButton)
        }

    official_profile, api_profile = store.profiles
    api_profile["name"] = "API Key 账户（example.com）（Codex-GPT）"
    with patch.object(window, "login") as login, patch.object(window, "edit_profile") as edit:
        for profile, action in ((api_profile, "编辑配置"), (official_profile, "登录 ChatGPT")):
            window.select(profile["id"])
            for width, height in ((1020, 700), (1240, 840)):
                window.resize(width, height)
                app.processEvents()
                page = window.stack.currentWidget()
                hero = page.findChild(QFrame, "Hero")
                title = hero.findChild(QLabel, "HeroTitle")
                divider = hero.findChild(QFrame, "Divider")
                buttons = visible_buttons()
                account = buttons[action]
                quit_button, launch = buttons["仅退出 Codex"], buttons["重启并切换账户"]
                assert title.geometry().right() < account.x()
                assert (
                    title.geometry().top()
                    <= account.geometry().center().y()
                    <= title.geometry().bottom()
                )
                assert account.geometry().bottom() < divider.y() < quit_button.y()
                assert quit_button.geometry().right() < launch.geometry().left()
                assert quit_button.y() == launch.y() and quit_button.height() == launch.height()
                assert page.horizontalScrollBar().maximum() == 0
            account.click()
        edit.assert_called_once_with(api_profile)
        login.assert_called_once()
    window.polled(
        [{"pid": 1}],
        Observation("已生效", "example.com · demo · HTTP 200", "green", api_profile["id"]),
    )
    app.processEvents()
    labels = [w.text() for w in window.stack.currentWidget().findChildren(QLabel)]
    assert "当前 API · 已生效" in labels and any("当前使用" in t for t in labels)
    assert "已选择 · 下次启动使用" in labels
    assert window.profile_status(dict(api_profile, api_key="demo", last_test="ok")) == (
        "ready",
        "对话接口已响应",
    )
    window.polled([{"pid": 1}], Observation("请求异常", "401 认证失败", "amber"))
    app.processEvents()
    labels = [w.text() for w in window.stack.currentWidget().findChildren(QLabel)]
    assert "请求异常" in labels and not any("当前使用" in t for t in labels)
    window.refresh_pages()
    app.processEvents()
    quit_button = visible_buttons()["仅退出 Codex"]
    with patch.object(window, "work") as work:
        quit_button.click()
        assert not window.launch_button.isEnabled()
        assert not visible_buttons()["登录 ChatGPT"].isEnabled()
        window.launch()
        work.assert_called_once()
        work.call_args.args[1](None)
        assert "仅退出 Codex" not in visible_buttons()
        assert window.launch_button.text() == "启动 Codex"
        assert visible_buttons()["登录 ChatGPT"].isEnabled()
    store.codex_home().mkdir(exist_ok=True)
    config_path = store.codex_home() / "config.toml"
    config_path.write_text(
        'model_provider="openai"\n[model_providers.OpenAI]\nbase_url="https://proxy.example"\n',
        encoding="utf-8",
    )
    with patch("switcher.ui.auth_status", return_value=("ready", "已保存登录凭据")):
        assert window.profile_status(official_profile) == ("error", "存在自定义 OpenAI 接口")
        store.prepare(official_profile, apply_auth=False)
        assert window.profile_status(official_profile) == ("ready", "已保存登录凭据")
    (store.codex_home() / "config.toml").write_text('model="demo-model"\n', encoding="utf-8")
    with patch.object(window, "edit_profile") as edit:
        visible_buttons()["读取当前配置"].click()
        assert edit.call_args.args[0]["model"] == "demo-model"
        assert edit.call_args.kwargs["source"] == "当前 Codex 配置"
        visible_buttons()["添加账户"].click()
        assert not edit.call_args.args[0]["model"]
        assert not edit.call_args.kwargs.get("source")
    assert len(store.profiles) == 2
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
    # Check API-to-API privacy prompt even when no official login is active.
    window.polled([{"pid": 1}], Observation("已生效", "old.example", "green", api_profile["id"]))
    before = config_path.read_bytes()
    dialogs = []

    def decline(box):
        dialogs.append((box.text(), box.informativeText(), box.standardButton(box.defaultButton())))
        return QMessageBox.StandardButton.No

    with patch.object(QMessageBox, "exec", decline), patch.object(window, "work") as work:
        window.launch()
        work.assert_not_called()
    assert not window.busy and config_path.read_bytes() == before
    prompt, warning, default = dialogs[0]
    assert store.selected["base_url"] in prompt and "sk-ui-test-not-real" not in prompt
    assert (
        "历史上下文" in warning and "代码" in warning and default == QMessageBox.StandardButton.No
    )
    window.polled(
        [{"pid": 1}],
        Observation("本机转发已停止", "原接口 example.org", "amber", recovery_url="test"),
    )
    assert "恢复转发" in visible_buttons()
    window.select(official_profile["id"])
    window.polled([{"pid": 1}], Observation("已生效", "", "green", "chatgpt", "target", "sent"))
    app.processEvents()
    labels = [w.text() for w in window.stack.currentWidget().findChildren(QLabel)]
    assert any("sent" in t and "target" in t and "不一致" in t for t in labels)
    window.polled(
        [{"pid": 1}],
        Observation("已生效", "", "green", api_profile["id"], "desired", "desired", "original"),
    )
    labels = [w.text() for w in window.stack.currentWidget().findChildren(QLabel)]
    assert any("original" in t and "desired" in t and "转发时" in t for t in labels)
    window.refresh_pages()
    window.navigate(1)
    assert window.stack.currentIndex() == 1
    window.set_filter("chatgpt")
    window.navigate(2)
    assert window.stack.currentIndex() == 2
    with patch.object(
        QMessageBox, "question", return_value=QMessageBox.StandardButton.No
    ), patch.object(window, "work") as work:
        visible_buttons()["恢复原始 Codex 配置"].click()
        work.assert_not_called()
        assert config_path.read_bytes() == before
    notices = LicenseDialog(window)
    assert "Qt" in notices.viewer.toPlainText()
    for name in notices.files:
        notices.choice.setCurrentText(name)
        assert len(notices.viewer.toPlainText()) > 600, name
    notices.close()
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
