from __future__ import annotations

import copy
import ctypes
import os
from pathlib import Path
import re
import sys
import tempfile

from PySide6.QtCore import (
    QByteArray,
    QObject,
    QProcess,
    QProcessEnvironment,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QPainter,
    QPalette,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .storage import exclusive_lock
from .routing import Observation, observe, recover_relay, recovery_session
from .core import (
    DEFAULT_ROOT,
    apply_login,
    DesktopExitTimeout,
    Installation,
    Store,
    SwitcherError,
    auth_status,
    decrypt_key,
    desktop_processes,
    discover_installation,
    encrypt_key,
    force_exit_desktop,
    import_current,
    is_desktop_image,
    launch_desktop,
    make_profile,
    exit_desktop as request_desktop_exit,
    login_parameters,
    test_connection,
    time_label,
    validate_profile,
)


STYLE = """
* { font-family: 'Microsoft YaHei UI', 'Segoe UI'; font-size: 13px; }
QMainWindow, QDialog { background: #ffffff; color: #282d3b; }
QWidget { color: #282d3b; }
QLabel { background: transparent; border: none; }
QToolTip { background: #ffffff; color: #454d5d; border: 1px solid #e2e5ed; padding: 6px; }
QFrame#Sidebar { background: #fafbfc; border-right: 1px solid #ebedf2; }
QLabel#Brand { font-size: 16px; font-weight: 700; letter-spacing: 0.3px; }
QLabel#Eyebrow { color: #7e8294; font-size: 10px; font-weight: 600; letter-spacing: 2px; }
QLabel#PageTitle { font-size: 27px; font-weight: 700; }
QLabel#Muted { color: #6c7483; }
QLabel#Small { color: #6e7685; font-size: 11px; }
QLabel#SectionTitle { font-size: 16px; font-weight: 600; }
QLabel#HeroTitle { font-size: 25px; font-weight: 700; }
QLabel#StatValue { font-size: 14px; font-weight: 600; }
QFrame#Card { background: #ffffff; border: 1px solid #e4e7ee; border-radius: 14px; }
QFrame#Card[selected='true'] { background: #fbfaff; border: 1px solid #b9a9e5; }
QFrame#Hero { background: #ffffff; border: 1px solid #e3deee; border-radius: 18px; }
QFrame#ImportCard { background: #fcfcfd; border: 1px dashed #dfe3eb; border-radius: 14px; }
QFrame#Divider { background: #eeedf3; min-height: 1px; max-height: 1px; border: none; }
QFrame#SidebarStatus { background: #ffffff; border: 1px solid #e7eaf0; border-radius: 12px; }
QPushButton { background: #ffffff; color: #4b5363; border: 1px solid #dde2ea; border-radius: 8px; padding: 10px 16px; font-weight: 500; }
QPushButton:hover { background: #f5f6fa; border-color: #c7ceda; }
QPushButton:pressed { background: #edf0f6; }
QPushButton:focus { border: 1px solid #aa95df; }
QPushButton:disabled { color: #969dac; background: #f6f7fa; border-color: #e8ebf0; }
QPushButton#Primary { background: #efebfa; border-color: #e3dbf5; color: #66509c; font-weight: 700; }
QPushButton#Primary:hover { background: #e6dff7; border-color: #d6caee; }
QPushButton#Primary:pressed { background: #dcd2f1; }
QPushButton#Launch { background: #7c65b8; border-color: #7c65b8; color: #ffffff; font-weight: 700; padding: 12px 20px; }
QPushButton#Launch:hover { background: #6c55a8; border-color: #6c55a8; }
QPushButton#Launch:pressed { background: #5e4897; }
QPushButton#Ghost { background: transparent; border: 1px solid #e0e4ec; }
QPushButton#AccountAction { background: transparent; color: #7258a8; border: none; padding: 6px 8px; }
QPushButton#AccountAction:hover { background: #f4f1fb; }
QPushButton#ProfileAction { background: #f8f6fd; color: #7055a2; border: 1px solid #e8e1f5; padding: 7px 12px; }
QPushButton#ProfileAction:hover { background: #f0ebfb; border-color: #d6caee; }
QPushButton#ProfileAction:disabled { color: #969dac; background: #f6f7fa; border-color: #e8ebf0; }
QPushButton#Quiet { background: transparent; border: none; color: #707989; padding: 8px; }
QPushButton#Quiet:hover { background: #f2f4f8; color: #4c5365; }
QPushButton#Nav { background: transparent; color: #697284; border: none; text-align: left; padding: 13px 16px; border-radius: 9px; }
QPushButton#Nav:hover { background: #f1f3f7; color: #343b4c; }
QPushButton#Nav:checked { background: #efebf8; color: #7258a8; }
QPushButton#Filter { background: transparent; color: #747d8c; border: none; padding: 7px 12px; border-radius: 7px; }
QPushButton#Filter:checked { background: #f0edf8; color: #7258a8; }
QPushButton#Selected { background: #f1edf9; color: #7961ad; border: 1px solid #e5ddf3; }
QPushButton#Type { padding: 12px; color: #70798b; background: #ffffff; border: 1px solid #e0e4ec; }
QPushButton#Type:checked { background: #f7f4fe; border-color: #b6a1de; color: #7258a8; }
QLineEdit, QComboBox { background: #ffffff; color: #353c4c; border: 1px solid #dde2ea; border-radius: 8px; padding: 10px 12px; selection-background-color: #e5ddf5; selection-color: #4b396d; }
QLineEdit:focus, QComboBox:focus { border-color: #aa95d8; }
QLineEdit:read-only { background: #fafbfc; color: #6f7888; }
QComboBox::drop-down { border: none; width: 28px; }
QComboBox QAbstractItemView { background: #ffffff; selection-background-color: #f0ebfa; selection-color: #66509c; color: #454d5f; border: 1px solid #e1e5ed; padding: 5px; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 7px; margin: 2px 0; }
QScrollBar::handle:vertical { background: #d8dde6; border-radius: 3px; min-height: 35px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QMenu { background: #ffffff; border: 1px solid #e0e4ec; border-radius: 8px; padding: 6px; }
QMenu::item { padding: 9px 22px; border-radius: 5px; }
QMenu::item:selected { background: #f1edf9; }
QMessageBox { background: #ffffff; }
QPlainTextEdit { background: #fafbfc; color: #4b5363; border: 1px solid #e0e4ec; border-radius: 9px; padding: 10px; font-family: 'Consolas', 'Microsoft YaHei UI'; font-size: 12px; }
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    palette = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, "#ffffff"),
        (QPalette.ColorRole.WindowText, "#282d3b"),
        (QPalette.ColorRole.Base, "#ffffff"),
        (QPalette.ColorRole.AlternateBase, "#f8f9fc"),
        (QPalette.ColorRole.Text, "#353c4c"),
        (QPalette.ColorRole.Button, "#ffffff"),
        (QPalette.ColorRole.ButtonText, "#4b5363"),
        (QPalette.ColorRole.ToolTipBase, "#ffffff"),
        (QPalette.ColorRole.ToolTipText, "#454d5d"),
        (QPalette.ColorRole.Highlight, "#e5ddf5"),
        (QPalette.ColorRole.HighlightedText, "#4b396d"),
        (QPalette.ColorRole.PlaceholderText, "#8b93a1"),
        (QPalette.ColorRole.Link, "#7961ad"),
    ):
        palette.setColor(role, QColor(color))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#969dac"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor("#969dac"))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)


PATHS = {
    "code": '<path d="m8 6-5 6 5 6m8-12 5 6-5 6M14 4l-4 16"/>',
    "grid": '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
    "users": '<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2m1-15a3 3 0 0 1 0 6m2 3a5 5 0 0 1 3 5v1"/>',
    "sliders": '<path d="M4 6h5m5 0h6M4 12h10m5 0h1M4 18h2m5 0h9"/><circle cx="11.5" cy="6" r="2.5"/><circle cx="16.5" cy="12" r="2.5"/><circle cx="8.5" cy="18" r="2.5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "arrow": '<path d="M5 12h14m-6-6 6 6-6 6"/>',
    "download": '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
    "key": '<circle cx="8" cy="8" r="5"/><path d="m12 12 9 9m-3-3 3-3m-6 0 3-3"/>',
    "spark": '<path d="m12 2 2.8 7.2L22 12l-7.2 2.8L12 22l-2.8-7.2L2 12l7.2-2.8Z"/>',
    "folder": '<path d="M3 7V5h6l2 3h10v12H3Z"/>',
    "more": '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
    "check": '<path d="m5 12 4 4L19 6"/>',
    "shield": '<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6Z"/><path d="m8 12 3 3 5-6"/>',
    "refresh": '<path d="M20 7v5h-5M4 17v-5h5"/><path d="M5 8a8 8 0 0 1 14-3l1 3M4 16l1 3a8 8 0 0 0 14-3"/>',
    "external": '<path d="M14 3h7v7m0-7L10 14M10 3H3v18h18v-7"/>',
    "eye": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
    "logout": '<path d="M9 4H4v16h5m4-13 5 5-5 5m-5-5h13"/>',
}


def icon(name: str, color: str = "#7c8595", size: int = 20) -> QIcon:
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{PATHS.get(name, PATHS["code"])}</svg>'
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


def app_icon() -> QIcon:
    pix = QPixmap(256, 256)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#efebfa"))
    painter.drawRoundedRect(0, 0, 256, 256, 58, 58)
    painter.drawPixmap(40, 40, 176, 176, icon("code", "#7961ad", 176).pixmap(352, 352))
    painter.end()
    return QIcon(pix)


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    item = QLabel(text)
    if name:
        item.setObjectName(name)
    item.setWordWrap(wrap)
    item.setTextFormat(Qt.TextFormat.PlainText)
    return item


def button(
    text: str, action, name: str = "", symbol: str = "", color: str = "#7c8595"
) -> QPushButton:
    item = QPushButton(text)
    if name:
        item.setObjectName(name)
    if symbol:
        item.setIcon(icon(symbol, color))
        item.setIconSize(QSize(18, 18))
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    if action:
        item.clicked.connect(action)
    return item


def badge(text: str, tone: str = "purple") -> QLabel:
    colors = {
        "purple": ("#f1edf9", "#7961ad"),
        "green": ("#edf7f0", "#2c7b53"),
        "gray": ("#f2f4f7", "#626b7c"),
        "amber": ("#fff6e5", "#926f2a"),
    }
    bg, fg = colors[tone]
    item = label(text)
    item.setStyleSheet(
        f"QLabel {{ background: {bg}; color: {fg}; font-size: 11px; padding: 4px 9px; border-radius: 6px; }}"
    )
    item.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return item


def frame(name: str = "Card") -> QFrame:
    item = QFrame()
    item.setObjectName(name)
    return item


def page_layout(widget: QWidget) -> QVBoxLayout:
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(34, 28, 34, 28)
    layout.setSpacing(22)
    return layout


def scroll(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(widget)
    return area


class TaskSignals(QObject):
    done = Signal(object)
    failed = Signal(str, object)


class Task(QRunnable):
    def __init__(self, function):
        super().__init__()
        self.function = function
        self.signals = TaskSignals()

    @Slot()
    def run(self):
        try:
            self.signals.done.emit(self.function())
        except SwitcherError as exc:
            self.signals.failed.emit(str(exc), exc)
        except OSError:
            self.signals.failed.emit("文件或程序无法访问，请检查目录权限和安装路径。", None)
        except Exception:
            self.signals.failed.emit("操作未完成，请检查设置后重试。", None)


class ProfileDialog(QDialog):
    def __init__(self, window: "Window", profile: dict, new: bool = False, source: str = ""):
        super().__init__(window)
        self.window = window
        self.profile = copy.deepcopy(profile)
        self.new = new
        heading = "添加账户" if new else "编辑账户"
        hint = "在 API Key 接口和 ChatGPT 官方登录之间自由选择。"
        if source:
            heading = "确认导入配置"
            hint = f"已从{source}预填可用字段。核对后保存为新档案，原配置保持不变。"
        self.setWindowTitle(heading)
        self.resize(610, 740)
        self.setMinimumSize(540, 580)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(28, 26, 28, 16)
        layout.setSpacing(15)
        layout.addWidget(label(heading, "SectionTitle"))
        layout.addWidget(label(hint, "Muted", True))
        type_row = QHBoxLayout()
        self.types = QButtonGroup(self)
        for index, (text, kind, symbol) in enumerate(
            (("API Key 接口", "api", "key"), ("ChatGPT 官方", "chatgpt", "spark"))
        ):
            item = button(text, None, "Type", symbol)
            item.setCheckable(True)
            item.setChecked(profile["kind"] == kind)
            self.types.addButton(item, index)
            item.setEnabled(new or profile["kind"] == kind)
            type_row.addWidget(item)
        layout.addLayout(type_row)
        self.name = self.field(layout, "账户名称", profile.get("name", ""), "例如：我的日常 API")
        self.name.setMaxLength(64)
        self.api_panel = QWidget()
        api_layout = QVBoxLayout(self.api_panel)
        api_layout.setContentsMargins(0, 0, 0, 0)
        api_layout.setSpacing(13)
        self.base_url = self.field(
            api_layout, "API 地址", profile.get("base_url", ""), "https://api.example.com/v1"
        )
        try:
            saved_key = decrypt_key(profile.get("api_key", ""))
        except SwitcherError:
            saved_key = ""
        self.original_key = saved_key
        self.tested = None
        self.key = self.field(api_layout, "API Key", saved_key, "加密保存，真实密钥仅用于所填接口")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        reveal = QAction(icon("eye"), "显示 / 隐藏密钥", self)
        reveal.setCheckable(True)
        reveal.toggled.connect(
            lambda checked: self.key.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        self.key.addAction(reveal, QLineEdit.ActionPosition.TrailingPosition)
        layout.addWidget(self.api_panel)
        self.official_hint = label(
            "点击主页面的「登录 ChatGPT」，通过官方浏览器流程授权。官方身份保存在原来的 Codex 环境，所有档案共用当前登录身份。",
            "Muted",
            True,
        )
        layout.addWidget(self.official_hint)
        two = QHBoxLayout()
        a, b = QVBoxLayout(), QVBoxLayout()
        self.model = self.field(
            a, "模型名称", profile.get("model", ""), "ChatGPT 可留空，使用官方默认模型"
        )
        b.addWidget(label("推理强度", "Muted"))
        self.effort = QComboBox()
        for title, value in (
            ("极低 · minimal", "minimal"),
            ("低 · low", "low"),
            ("中 · medium", "medium"),
            ("高 · high", "high"),
            ("最高 · xhigh", "xhigh"),
        ):
            self.effort.addItem(title, value)
        self.effort.setCurrentIndex(max(0, self.effort.findData(profile.get("effort", "high"))))
        b.addWidget(self.effort)
        two.addLayout(a, 3)
        two.addLayout(b, 2)
        layout.addLayout(two)
        layout.addWidget(label("启动工作目录", "Muted"))
        row = QHBoxLayout()
        self.project = QLineEdit(profile.get("project", str(Path.home())))
        row.addWidget(self.project, 1)
        row.addWidget(button("选择", self.browse_project, "Ghost", "folder"))
        layout.addLayout(row)
        layout.addWidget(
            label("这是程序启动时的工作目录，桌面端项目仍可在官方界面中选择。", "Small", True)
        )
        self.feedback = label("", "Muted", True)
        layout.addWidget(self.feedback)
        layout.addStretch()
        outer.addWidget(scroll(content), 1)
        actions = QHBoxLayout()
        actions.setContentsMargins(28, 14, 28, 22)
        self.test_button = button("测试接口", self.test, "Ghost", "refresh")
        actions.addWidget(self.test_button)
        actions.addStretch()
        actions.addWidget(button("取消", self.reject, "Ghost"))
        self.save_button = button("保存账户", self.save, "Primary", "check", "#66509c")
        actions.addWidget(self.save_button)
        outer.addLayout(actions)
        self.types.idClicked.connect(self.update_type)
        self.update_type()

    def field(self, layout, title: str, value: str, placeholder: str) -> QLineEdit:
        group = QVBoxLayout()
        group.setSpacing(7)
        group.addWidget(label(title, "Muted"))
        entry = QLineEdit(value)
        entry.setPlaceholderText(placeholder)
        entry.setMaxLength(8192 if title == "API Key" else 1000)
        group.addWidget(entry)
        layout.addLayout(group)
        return entry

    def update_type(self, *_):
        api = self.types.checkedId() == 0
        self.api_panel.setVisible(api)
        self.official_hint.setVisible(not api)
        self.test_button.setVisible(api)
        self.model.setPlaceholderText(
            "例如：服务商提供的模型 ID" if api else "留空使用官方默认模型"
        )

    def browse_project(self):
        path = QFileDialog.getExistingDirectory(self, "选择启动工作目录", self.project.text())
        if path:
            self.project.setText(path)

    def values(self, require_key: bool = False) -> dict:
        profile = copy.deepcopy(self.profile)
        profile.update(
            {
                "name": self.name.text().strip(),
                "kind": "api" if self.types.checkedId() == 0 else "chatgpt",
                "base_url": self.base_url.text().strip(),
                "model": self.model.text().strip(),
                "effort": self.effort.currentData(),
                "project": self.project.text().strip() or str(Path.home()),
            }
        )
        if (
            profile["kind"] == "api"
            and self.original_key
            and self.key.text().strip() == self.original_key
            and profile["base_url"].rstrip("/") != self.profile.get("base_url", "").rstrip("/")
            and not self.key.isModified()
        ):
            raise SwitcherError("API 地址已更改，请重新输入对应的密钥，或清空密钥后保存。")
        if self.key.text().strip() != self.original_key or self.key.isModified():
            profile.pop("key_endpoint", None)
        profile["api_key"] = (
            encrypt_key(self.key.text().strip()) if profile["kind"] == "api" else ""
        )
        fingerprint = (profile.get("base_url"), profile.get("model"), self.key.text().strip())
        if self.tested and self.tested[0] == fingerprint:
            profile["last_test"], profile["last_test_at"] = self.tested[1:]
        elif fingerprint != (
            self.profile.get("base_url"),
            self.profile.get("model"),
            self.original_key,
        ):
            profile["last_test"] = ""
            profile["last_test_at"] = ""
        validate_profile(profile, require_key=require_key)
        return profile

    def save(self):
        try:
            self.profile = self.values()
            self.window.store.put(self.profile)
            self.accept()
        except (SwitcherError, OSError) as exc:
            self.feedback.setText(
                str(exc) if isinstance(exc, SwitcherError) else "保存失败，请检查数据目录权限。"
            )

    def test(self):
        try:
            profile = self.values(require_key=True)
        except SwitcherError as exc:
            self.feedback.setText(str(exc))
            return
        self.test_button.setEnabled(False)
        self.feedback.setText("正在读取 /models，通常需要几秒钟…")

        def completed(result):
            if not self.isVisible():
                return
            code, text = result
            self.feedback.setText(text)
            self.test_button.setEnabled(True)
            self.tested = (
                (profile.get("base_url"), profile.get("model"), decrypt_key(profile["api_key"])),
                code,
                time_label(),
            )

        def failed(text, _error=None):
            if self.isVisible():
                self.feedback.setText(text)
                self.test_button.setEnabled(True)

        self.window.work(lambda: test_connection(profile), completed, failed)


class LoginDialog(QDialog):
    """Keep official login output visible and recover from blocked loopback ports."""

    completed = Signal()

    def __init__(self, window: "Window", profile: dict):
        super().__init__(window)
        self.window = window
        self.profile = copy.deepcopy(profile)
        self.process = None
        self.device = False
        self.output = ""
        self.login_url = ""
        self.device_code = ""
        self.canceled = False
        self.setWindowTitle("登录 ChatGPT · " + profile["name"])
        self.resize(690, 570)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 24)
        layout.setSpacing(16)
        layout.addWidget(label("登录你的 ChatGPT 账户", "SectionTitle"))
        self.status = label("正在启动官方登录流程…", "Muted", True)
        layout.addWidget(self.status)
        self.code_label = label("", "HeroTitle")
        self.code_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.code_label.hide()
        layout.addWidget(self.code_label)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(600)
        layout.addWidget(self.log, 1)
        layout.addWidget(
            label(
                "在官方页面完成授权。此窗口会保留错误详情；关闭窗口会取消本次等待。", "Small", True
            )
        )
        row = QHBoxLayout()
        self.open_button = button("打开授权页面", self.open_url, "Ghost", "external")
        self.open_button.setEnabled(False)
        row.addWidget(self.open_button)
        self.copy_button = button("复制设备码", self.copy_code, "Ghost")
        self.copy_button.hide()
        row.addWidget(self.copy_button)
        row.addStretch()
        self.device_button = button("使用设备码登录", lambda: self.restart(True), "Ghost")
        row.addWidget(self.device_button)
        self.close_button = button("取消", self.reject, "Ghost")
        row.addWidget(self.close_button)
        layout.addLayout(row)

    def start(self, device=False):
        self.device = device
        self.output = ""
        self.login_url = ""
        self.device_code = ""
        self.canceled = False
        self.open_button.setEnabled(False)
        self.code_label.hide()
        self.copy_button.hide()
        self.close_button.setText("取消")
        process = QProcess(self)
        self.process = process
        try:
            process.workspace = tempfile.TemporaryDirectory(
                prefix="login-", dir=self.window.store.root
            )
            args, home, env = login_parameters(
                self.window.store,
                self.profile,
                self.window.installation,
                device,
                home=Path(process.workspace.name),
            )
        except (SwitcherError, OSError) as exc:
            self.cleanup_login(process)
            self.status.setText(
                str(exc) if isinstance(exc, SwitcherError) else "无法访问账户目录，请检查权限。"
            )
            self.close_button.setText("关闭")
            return
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        environment = QProcessEnvironment()
        for key, value in env.items():
            environment.insert(key, value)
        process.setProcessEnvironment(environment)
        process.setWorkingDirectory(str(home))
        process.readyReadStandardOutput.connect(lambda: self.read_output(process))
        process.finished.connect(lambda code, state: self.finished_login(process, code, state))
        process.errorOccurred.connect(lambda error: self.process_error(process, error))
        self.status.setText(
            "正在请求设备码，无需占用本地回调端口…"
            if device
            else "正在打开官方浏览器授权；若没有打开，可用下方按钮重试。"
        )
        self.device_button.setEnabled(False)
        process.start(args[0], args[1:])

    def read_output(self, process):
        if process is not self.process:
            return
        raw = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
        text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw)
        self.output = (self.output + text)[-60000:]
        self.log.setPlainText(self.output)
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
        for match in re.findall(r"https://[^\s<>\x1b]+", self.output):
            candidate = match.rstrip(').,;"')
            if candidate.startswith(("https://auth.openai.com/", "https://chatgpt.com/")):
                self.login_url = candidate
                self.open_button.setEnabled(True)
                break
        if self.device:
            codes = re.findall(r"\b[A-Z0-9]{4,5}-[A-Z0-9]{4,5}\b", self.output)
            if codes:
                self.device_code = codes[-1]
                self.code_label.setText(self.device_code)
                self.code_label.show()
                self.copy_button.show()
                self.status.setText(
                    "打开官方授权页面并输入此设备码，然后在这里等待登录完成。若页面提示未启用设备码，请在 ChatGPT 安全设置中开启。"
                )
        if not self.device and self.login_url:
            self.device_button.setEnabled(True)

    def cleanup_login(self, process):
        workspace = getattr(process, "workspace", None)
        if workspace:
            try:
                workspace.cleanup()
                process.workspace = None
            except OSError:
                self.window.message("临时登录目录清理失败，请检查数据目录中的 login- 文件夹。")

    def finished_login(self, process, code, state):
        try:
            if process is not self.process or self.canceled:
                return
            self.read_output(process)
            self.device_button.setEnabled(True)
            succeeded = code == 0 and state == QProcess.ExitStatus.NormalExit
            if succeeded:
                apply_login(self.window.store, self.profile, Path(process.workspace.name))
        except (OSError, SwitcherError) as exc:
            self.status.setText(
                str(exc) if isinstance(exc, SwitcherError) else "无法保存登录，请检查目录权限。"
            )
            self.close_button.setText("关闭")
            return
        finally:
            self.cleanup_login(process)
        if succeeded:
            self.status.setText("登录成功。官方凭据已保存到原来的 Codex 环境。")
            self.close_button.setText("完成")
            self.device_button.setEnabled(False)
            self.completed.emit()
        elif not self.device and any(
            term in self.output.lower()
            for term in (
                "10013",
                "10048",
                "address already in use",
                "permission denied",
                "access permissions",
                "failed to bind",
            )
        ):
            self.log.appendPlainText("\n本地回调端口不可用，正在自动切换设备码登录…")
            self.status.setText("本地回调端口被系统限制，正在改用设备码登录。")
            QTimer.singleShot(300, lambda: self.restart(True) if self.process is process else None)
        else:
            hint = (
                "设备码登录未完成。请检查上方官方提示，可重试或检查网络与 ChatGPT 安全设置。"
                if self.device
                else "登录未完成，请查看上方错误详情，或改用设备码登录。"
            )
            if self.device and ("403" in self.output or "forbidden" in self.output.lower()):
                hint = "官方设备码接口返回 403，尚未取得设备码。请检查当前网络或代理是否能访问 OpenAI 登录服务，并确认账户允许设备码登录。"
            self.status.setText(hint + f"（退出码 {code}）")
            self.close_button.setText("关闭")
        self.window.refresh_pages()

    def process_error(self, process, error):
        if process is not self.process or self.canceled:
            return
        if error == QProcess.ProcessError.FailedToStart:
            self.cleanup_login(process)
            self.status.setText("无法启动官方登录程序，请检查桌面端安装路径。")
            self.log.appendPlainText(process.errorString())
            self.close_button.setText("关闭")
            self.device_button.setEnabled(True)

    def restart(self, device=True):
        if not self.isVisible() or self.canceled:
            return
        old = self.process
        if old and old.state() != QProcess.ProcessState.NotRunning:
            self.process = None
            self.device_button.setEnabled(False)
            old.finished.connect(
                lambda *_: self.start(device) if self.isVisible() and not self.canceled else None
            )
            old.kill()
        else:
            self.start(device)

    def open_url(self):
        if self.login_url:
            QDesktopServices.openUrl(QUrl(self.login_url))

    def copy_code(self):
        if self.device_code:
            QApplication.clipboard().setText(self.device_code)
            self.status.setText("设备码已复制。请在官方页面输入后，回到这里等待授权完成。")

    def reject(self):
        self.canceled = True
        process = self.process
        if process and process.state() != QProcess.ProcessState.NotRunning:
            process.kill()
            process.waitForFinished(3000)
        if process and process.state() == QProcess.ProcessState.NotRunning:
            self.cleanup_login(process)
        super().reject()


class LicenseDialog(QDialog):
    """Only display the license resources distributed with this application."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("第三方软件与许可证")
        self.resize(760, 580)
        base = Path(__file__).resolve().parents[1]
        if getattr(sys, "frozen", False):
            base = Path(sys._MEIPASS)
            runtime = base / "licenses" / "Python-runtime.txt"
        else:
            runtime = Path(sys.base_prefix) / "LICENSE.txt"
        self.files = {
            "THIRD_PARTY_NOTICES.md": base / "THIRD_PARTY_NOTICES.md",
            "LICENSE": base / "LICENSE",
            "licenses/LGPL-3.0-only.txt": base / "licenses" / "LGPL-3.0-only.txt",
            "licenses/GPL-3.0-only.txt": base / "licenses" / "GPL-3.0-only.txt",
            "licenses/tomlkit.txt": base / "licenses" / "tomlkit.txt",
            "licenses/pyinstaller.txt": base / "licenses" / "pyinstaller.txt",
            "licenses/Python-3.12.10.txt": base / "licenses" / "Python-3.12.10.txt",
            "Python 运行时 " + sys.version.split()[0]: runtime,
        }
        layout = QVBoxLayout(self)
        self.choice = QComboBox()
        self.choice.addItems(list(self.files))
        self.viewer = QTextBrowser()
        self.viewer.setOpenLinks(False)
        self.viewer.anchorClicked.connect(self.follow_link)
        self.choice.currentTextChanged.connect(self.show_document)
        layout.addWidget(self.choice)
        layout.addWidget(self.viewer, 1)
        layout.addWidget(button("关闭", self.accept, "Ghost"), 0, Qt.AlignmentFlag.AlignRight)
        self.show_document(self.choice.currentText())

    def show_document(self, name):
        try:
            content = self.files[name].read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            self.viewer.setPlainText("无法读取许可文件，请检查程序资源或查阅对应版本的源码。")
            return
        if name.endswith(".md"):
            self.viewer.setMarkdown(content)
        else:
            self.viewer.setPlainText(content)
        self.viewer.verticalScrollBar().setValue(0)

    def follow_link(self, url):
        if url.toString() in self.files:
            self.choice.setCurrentText(url.toString())
        elif url.scheme() == "https":
            QDesktopServices.openUrl(url)


class Window(QMainWindow):
    def __init__(self, store: Store | None = None, probe: bool = True):
        super().__init__()
        self.store = store or Store()
        self.installation: Installation | None = None
        self.processes: list[dict] = []
        self.route = Observation()
        self.process_unknown = False
        self.jobs = set()
        self.login_dialogs = {}
        self.launch_busy = False
        self.quit_busy = False
        self.probe_busy = False
        self.maintenance = ""
        self.page_index = 0
        self.filter_kind = "all"
        self.setWindowTitle("Codex Switcher")
        self.setWindowIcon(app_icon())
        self.resize(1240, 840)
        self.setMinimumSize(1020, 700)
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.sidebar = self.build_sidebar()
        root.addWidget(self.sidebar)
        right = QVBoxLayout()
        right.setSpacing(0)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        footer = QHBoxLayout()
        footer.setContentsMargins(34, 12, 34, 16)
        self.toast = label("档案中的 API Key 使用 Windows 系统加密保护", "Small")
        footer.addWidget(self.toast, 1)
        right.addLayout(footer)
        root.addLayout(right, 1)
        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(
            lambda: self.toast.setText("档案中的 API Key 使用 Windows 系统加密保护")
        )
        self.refresh_pages()
        self.timer = QTimer(self)
        self.timer.setInterval(6000)
        self.timer.timeout.connect(self.poll)
        if probe:
            self.scan()
            self.poll()
            self.timer.start()

    def build_sidebar(self) -> QWidget:
        sidebar = frame("Sidebar")
        sidebar.setFixedWidth(224)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(18, 27, 18, 22)
        layout.setSpacing(8)
        logo = QHBoxLayout()
        mark = label("")
        mark.setPixmap(app_icon().pixmap(36, 36))
        logo.addWidget(mark)
        logo.addWidget(label("Codex Switcher", "Brand"))
        layout.addLayout(logo)
        subtitle = label("轻松切换，专注创造。", "Small")
        subtitle.setContentsMargins(43, 1, 0, 0)
        layout.addWidget(subtitle)
        layout.addSpacing(39)
        layout.addWidget(label("  WORKSPACE", "Eyebrow"))
        layout.addSpacing(6)
        self.nav = QButtonGroup(self)
        for index, (title, symbol) in enumerate(
            (("工作台", "grid"), ("账户档案", "users"), ("应用设置", "sliders"))
        ):
            item = button(title, None, "Nav", symbol, "#8b87a0")
            item.setCheckable(True)
            item.setChecked(index == 0)
            self.nav.addButton(item, index)
            layout.addWidget(item)
        self.nav.idClicked.connect(self.navigate)
        layout.addStretch()
        card = frame("SidebarStatus")
        status_layout = QVBoxLayout(card)
        status_layout.setContentsMargins(14, 15, 14, 15)
        status_layout.setSpacing(8)
        status_layout.addWidget(label("Codex 桌面端", "Small"))
        self.status_label = label("●  正在检测…")
        self.status_label.setStyleSheet("color: #748094; font-size: 12px;")
        status_layout.addWidget(self.status_label)
        self.version_label = label("寻找本机 Codex 安装", "Small", True)
        status_layout.addWidget(self.version_label)
        layout.addWidget(card)
        layout.addSpacing(2)
        switcher_card = frame("SidebarStatus")
        details = QVBoxLayout(switcher_card)
        details.setContentsMargins(14, 13, 14, 13)
        details.setSpacing(9)
        version = QHBoxLayout()
        version.addWidget(label("Codex Switcher", "Small"), 1)
        version.addWidget(badge(f"v{__version__}", "purple"))
        details.addLayout(version)
        local = QHBoxLayout()
        local.setSpacing(5)
        lock = label("")
        lock.setPixmap(icon("shield", "#858b9a", 14).pixmap(14, 14))
        local.addWidget(lock)
        local.addWidget(label("账户配置保存在本机", "Small"))
        local.addStretch()
        details.addLayout(local)
        layout.addWidget(switcher_card)
        return sidebar

    def navigate(self, index: int):
        self.page_index = index
        self.stack.setCurrentIndex(index)
        self.nav.button(index).setChecked(True)

    def work(self, function, done, failed=None):
        task = Task(function)
        self.jobs.add(task)

        def on_done(value):
            try:
                done(value)
            finally:
                self.jobs.discard(task)

        def on_failed(text, error):
            try:
                if failed:
                    failed(text, error)
                else:
                    self.error(text)
            finally:
                self.jobs.discard(task)

        task.signals.done.connect(on_done)
        task.signals.failed.connect(on_failed)
        QThreadPool.globalInstance().start(task)

    def message(self, text: str):
        self.toast.setText(text)
        self.toast_timer.start(7000)

    def error(self, text: str):
        QMessageBox.information(self, "Codex Switcher", text)

    def scan(self):
        self.work(
            lambda: discover_installation(self.store.data.get("desktop_path", "")), self.scanned
        )

    def scanned(self, installation):
        self.installation = installation
        self.version_label.setText(
            "版本 " + installation.version if installation else "未找到安装，请在设置中选择"
        )
        self.refresh_pages()

    @property
    def busy(self):
        return bool(self.launch_busy or self.quit_busy or self.maintenance)

    def poll(self):
        if self.probe_busy or self.busy:
            return
        self.probe_busy = True

        def inspect():
            processes = desktop_processes(self.installation.desktop if self.installation else None)
            return processes, observe(self.store, processes)

        self.work(inspect, lambda result: self.polled(*result), self.poll_failed)

    def polled(self, processes, observation=None):
        self.probe_busy = False
        self.process_unknown = False
        observation = observation or Observation("等待请求验证" if processes else "等待桌面端启动")
        changed = bool(processes) != bool(self.processes) or self.route != observation
        self.route = observation
        self.processes = processes
        self.status_label.setText("●  桌面端运行中" if processes else "●  桌面端已退出")
        self.status_label.setStyleSheet(
            "color: #3c8662; font-size: 12px;" if processes else "color: #748094; font-size: 12px;"
        )
        if changed:
            self.refresh_pages()

    def poll_failed(self, text, _error=None):
        self.probe_busy = False
        self.process_unknown = True
        self.status_label.setText("●  进程状态未知")
        self.route = Observation("运行状态未知", "", "amber")
        self.refresh_pages()
        self.message(text)

    def refresh_pages(self):
        while self.stack.count():
            old = self.stack.widget(0)
            self.stack.removeWidget(old)
            old.deleteLater()
        self.stack.addWidget(self.build_accounts(overview=True))
        self.stack.addWidget(self.build_accounts(overview=False))
        self.stack.addWidget(self.build_settings())
        self.stack.setCurrentIndex(self.page_index)

    def build_accounts(self, overview: bool) -> QWidget:
        content = QWidget()
        layout = page_layout(content)
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(8)
        titles.addWidget(
            label("YOUR PERSONAL CONTROL ROOM" if overview else "ACCOUNT LIBRARY", "Eyebrow")
        )
        titles.addWidget(
            label("你的 Codex，随时就绪。" if overview else "管理你的账户档案", "PageTitle")
        )
        titles.addWidget(
            label(
                (
                    "为每一次工作，选择合适的账户。"
                    if overview
                    else "一个地方，管理官方登录与自定义 API。"
                ),
                "Muted",
            )
        )
        head.addLayout(titles, 1)
        actions = QVBoxLayout()
        row = QHBoxLayout()
        row.addWidget(button("从文件导入", self.import_profile, "Ghost", "download"))
        row.addWidget(button("添加账户", self.add_profile, "Primary", "plus", "#66509c"))
        actions.addLayout(row)
        actions.addStretch()
        head.addLayout(actions)
        layout.addLayout(head)
        if overview:
            layout.addWidget(self.build_hero())
        section = QHBoxLayout()
        section.addWidget(label("账户工作台" if overview else "全部账户", "SectionTitle"))
        section.addWidget(badge(f"{len(self.store.profiles):02d}", "gray"))
        section.addStretch()
        filters = QButtonGroup(content)
        for kind, text in (("all", "全部"), ("chatgpt", "ChatGPT"), ("api", "API Key")):
            item = button(text, lambda checked=False, k=kind: self.set_filter(k), "Filter")
            item.setCheckable(True)
            item.setChecked(self.filter_kind == kind)
            filters.addButton(item)
            section.addWidget(item)
        layout.addLayout(section)
        profiles = [p for p in self.store.profiles if self.filter_kind in ("all", p["kind"])]
        for p in profiles:
            layout.addWidget(self.build_card(p))
        if not profiles:
            empty = frame()
            el = QVBoxLayout(empty)
            el.setContentsMargins(30, 36, 30, 36)
            el.addWidget(label("还没有这个类型的账户", "SectionTitle"))
            el.addWidget(label("添加一个账户，或从现有 config.toml 导入配置。", "Muted"))
            layout.addWidget(empty)
        if overview:
            welcome = frame("ImportCard")
            row = QHBoxLayout(welcome)
            row.setContentsMargins(20, 18, 20, 18)
            symbol = label("")
            symbol.setPixmap(icon("download", "#8c89ab", 24).pixmap(24, 24))
            row.addWidget(symbol)
            text = QVBoxLayout()
            text.setSpacing(6)
            text.addWidget(label("沿用本机 Codex 配置"))
            text.addWidget(
                label(
                    "自动填写当前服务地址、模型等信息。确认保存后新增档案，不修改原配置。",
                    "Small",
                    True,
                )
            )
            row.addLayout(text, 1)
            row.addWidget(
                button(
                    "读取当前配置", self.import_current_profile, "AccountAction", "arrow", "#7961ad"
                )
            )
            layout.addWidget(welcome)
        layout.addStretch()
        return scroll(content)

    def build_hero(self) -> QWidget:
        hero = frame("Hero")
        layout = QVBoxLayout(hero)
        layout.setContentsMargins(26, 24, 26, 23)
        layout.setSpacing(20)
        p = self.store.selected
        if p is None:
            layout.addWidget(label("先添加你的第一个账户", "HeroTitle"))
            layout.addWidget(label("从官方登录开始，或连接自己的 API 服务。", "Muted"))
            return hero
        busy = self.busy
        left = QVBoxLayout()
        left.setSpacing(10)
        route = self.route
        same = route.profile == p["id"] or route.profile == p["kind"] == "chatgpt"
        if busy:
            route = Observation(
                self.maintenance or ("正在切换" if self.launch_busy else "正在退出")
            )
        tags = QHBoxLayout()
        tags.setSpacing(8)
        tags.addWidget(badge("已选择" if same else "已选择 · 下次启动使用"))
        current = route.title
        if not busy and route.profile and not same:
            current = "当前 API · " + current if route.profile != "chatgpt" else "当前 · " + current
        tags.addWidget(badge(current, route.tone))
        detail = label(route.detail, "Small", True)
        detail.setToolTip(route.detail)
        tags.addWidget(detail, 1)
        if route.recovery_url:
            tags.addWidget(button("恢复转发", self.recover, "Ghost", "refresh"))
        left.addLayout(tags)
        title = QHBoxLayout()
        title.setSpacing(12)
        mark = label("")
        mark.setPixmap(
            icon("spark" if p["kind"] == "chatgpt" else "key", "#8b77bd", 28).pixmap(28, 28)
        )
        title.addWidget(mark)
        name = label(p["name"], "HeroTitle", True)
        name.setToolTip(p["name"])
        title.addWidget(name, 1)
        if p["kind"] == "chatgpt":
            account_action = button(
                "查看登录进度" if p["id"] in self.login_dialogs else "登录 ChatGPT",
                self.login,
                "ProfileAction",
                "external",
                "#7961ad",
            )
        else:
            account_action = button(
                "编辑配置", lambda: self.edit_profile(p), "ProfileAction", "sliders", "#7961ad"
            )
        account_action.setEnabled(not busy)
        title.addWidget(account_action, 0, Qt.AlignmentFlag.AlignVCenter)
        left.addLayout(title)
        sub = (
            "使用你的 ChatGPT 账户与套餐"
            if p["kind"] == "chatgpt"
            else p.get("base_url", "尚未填写接口地址")
        )
        left.addWidget(label(sub, "Muted", True))
        if not busy and (route.profile or route.target_model or route.request_model):
            actual = route.request_model or "尚未观测到"
            line = f"最近请求模型  {actual}"
            if route.target_model and (not same or route.target_model != p.get("model")):
                line += f"    ·    运行配置  {route.target_model}"
            pending_model = same and route.target_model and route.target_model != p.get("model")
            if pending_model:
                line += "    ·    档案模型更改尚未应用"
            if route.rewritten:
                line += f"    ·    桌面端请求 {route.client_model}，转发时已改为运行配置中的模型"
            elif route.mismatch:
                line += "    ·    与运行配置不一致，请检查当前会话的模型选择"
            info = label(line, "Small", True)
            info.setToolTip(
                "共享环境中最近可识别的请求，可能来自其他会话。无法确认服务商内部运行的模型。"
            )
            if route.mismatch or route.rewritten or pending_model:
                info.setStyleSheet("color: #b45309;")
            left.addWidget(info)
        layout.addLayout(left)
        layout.addWidget(frame("Divider"))

        bottom = QHBoxLayout()
        bottom.setSpacing(20)
        facts = QHBoxLayout()
        facts.setSpacing(12)
        status, auth_text = self.profile_status(p)
        for caption, value, weight in (
            ("所选目标模型", p.get("model") or "官方默认", 4),
            ("档案状态", auth_text, 5),
            ("推理强度", p.get("effort", "high").upper(), 3),
        ):
            col = QVBoxLayout()
            col.setSpacing(6)
            col.addWidget(label(caption, "Small"))
            detail = label(value, "StatValue", True)
            if caption == "档案状态" and status == "error":
                detail.setStyleSheet("color: #b45309;")
            col.addWidget(detail)
            col.addStretch()
            facts.addLayout(col, weight)
        bottom.addLayout(facts, 1)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        text = "启动 Codex" if not self.processes else "重启并切换账户"
        self.launch_button = button(
            "正在退出并启动…" if self.launch_busy else text,
            self.launch,
            "Launch",
            "arrow",
            "#ffffff",
        )
        self.launch_button.setEnabled(not busy)
        self.launch_button.setMinimumHeight(44)
        if self.processes:
            quit_button = button(
                "正在退出…" if self.quit_busy else "仅退出 Codex",
                self.quit_desktop,
                "Ghost",
                "logout",
            )
            quit_button.setToolTip("请求 Codex 正常退出，不会重新启动")
            quit_button.setEnabled(not busy)
            quit_button.setMinimumHeight(44)
            actions.addWidget(quit_button)
        actions.addWidget(self.launch_button)
        bottom.addLayout(actions)
        bottom.setAlignment(actions, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(bottom)
        return hero

    def profile_status(self, p: dict) -> tuple[str, str]:
        if p["kind"] == "chatgpt":
            status = auth_status(self.store.home(p))
            warning = self.store.official_provider_override()
            if warning and status[0] == "ready":
                return "error", warning
            if status[0] != "ready" and self.store.can_activate_chatgpt(p):
                return "ready", "官方登录已保存，启动时应用"
            return status
        if not p.get("api_key"):
            return "pending", "待填写密钥"
        if self.route.profile == p["id"] and not self.busy:
            if self.route.tone == "green":
                return "ready", "对话接口已响应"
            if self.route.tone == "amber":
                return "error", "对话请求异常"
        if p.get("last_test") == "ok":
            return "ready", "仅模型列表已验证"
        if p.get("last_test") == "error":
            return "error", "接口测试失败"
        return "ready", "密钥已保存"

    def build_card(self, p: dict) -> QWidget:
        selected = self.store.data.get("selected") == p["id"]
        card = frame()
        card.setProperty("selected", selected)
        row = QHBoxLayout(card)
        row.setContentsMargins(20, 18, 18, 18)
        row.setSpacing(16)
        mark = label("")
        mark.setFixedSize(46, 46)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet(
            "background: #f1edfb; border-radius: 12px;"
            if p["kind"] == "chatgpt"
            else "background: #eaf5ef; border-radius: 12px;"
        )
        mark.setPixmap(
            icon(
                "spark" if p["kind"] == "chatgpt" else "key",
                "#8c78c1" if p["kind"] == "chatgpt" else "#458568",
                23,
            ).pixmap(23, 23)
        )
        row.addWidget(mark)
        info = QVBoxLayout()
        info.setSpacing(9)
        title = QHBoxLayout()
        name = label(p["name"])
        name.setStyleSheet("font-size: 14px; font-weight: 600;")
        name.ensurePolished()
        name.setMinimumWidth(min(name.sizeHint().width() + 4, 340))
        name.setWordWrap(True)
        name.setToolTip(p["name"])
        title.addWidget(name)
        title.addWidget(badge("ChatGPT" if p["kind"] == "chatgpt" else "API Key", "gray"))
        title.addStretch()
        info.addLayout(title)
        code, text = self.profile_status(p)
        model = p.get("model") or ("官方默认模型" if p["kind"] == "chatgpt" else "待填写模型")
        active = self.route.profile == p["id"] or (
            self.route.profile == "chatgpt" and p["kind"] == "chatgpt"
        )
        if self.route.tone == "green" and active and not self.busy:
            text = "当前使用   ·   " + (
                "ChatGPT 登录" if p["kind"] == "chatgpt" else "对话接口已响应"
            )
        sub = f"{model}   ·   {text}"
        info.addWidget(label(sub, "Small", True))
        row.addLayout(info, 1)
        select = button(
            "已选择" if selected else "选择账户",
            lambda: self.select(p["id"]),
            "Selected" if selected else "Ghost",
            "check" if selected else "",
        )
        select.setEnabled(not selected)
        row.addWidget(select)
        more = button("", lambda: self.menu(p, more), "Quiet", "more")
        more.setFixedWidth(34)
        more.setToolTip("编辑、打开目录或移除账户")
        more.setAccessibleName("管理 " + p["name"])
        row.addWidget(more)
        return card

    def set_filter(self, kind):
        self.filter_kind = kind
        self.refresh_pages()

    def select(self, profile_id):
        try:
            self.store.select(profile_id)
            self.refresh_pages()
            self.message("已选择账户。下次从这里启动 Codex 时生效。")
        except (SwitcherError, OSError):
            self.error("账户选择未保存，请检查本地数据目录。")

    def add_profile(self):
        self.edit_profile(make_profile(), new=True)

    def edit_profile(self, profile, new=False, source=""):
        if self.busy:
            self.message("请等待当前操作完成。")
            return
        dialog = ProfileDialog(self, profile, new, source)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh_pages()
            self.message("账户已保存，原有 Codex 全局配置未修改。")

    def import_current_profile(self):
        self.do_import(None)

    def import_profile(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 Codex 配置文件",
            str(Path.home() / ".codex" / "config.toml"),
            "TOML 配置 (*.toml)",
        )
        if path:
            self.do_import(Path(path))

    def do_import(self, path):
        try:
            profile = import_current(path, home=self.store.codex_home())
            source = "当前 Codex 配置" if path is None else "所选 TOML 文件"
            self.edit_profile(profile, new=True, source=source)
        except SwitcherError as exc:
            self.error(str(exc))

    def menu(self, profile, anchor):
        menu = QMenu(self)
        menu.addAction(icon("sliders"), "编辑账户", lambda: self.edit_profile(profile))
        menu.addAction(icon("folder"), "打开账户目录", lambda: self.open_profile_dir(profile))
        menu.addSeparator()
        menu.addAction("从列表移除", lambda: self.remove_profile(profile))
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomRight()))

    def open_profile_dir(self, profile):
        try:
            path = self.store.profile_dir(profile)
            path.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        except OSError:
            self.error("无法打开账户目录。")

    def remove_profile(self, profile):
        if self.busy:
            self.message("请等待当前操作完成。")
            return
        box = QMessageBox(self)
        box.setWindowTitle("移除账户")
        box.setText("从列表移除「" + profile["name"] + "」？")
        box.setInformativeText("本地会话和登录文件会保留在账户目录中。")
        remove = box.addButton("移除", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() == remove:
            try:
                self.store.remove(profile["id"])
                self.refresh_pages()
                self.message("账户已从列表移除，本地文件已保留。")
            except OSError:
                self.error("移除失败，请检查数据目录权限。")

    def confirm_api(self, profile, recovering=False):
        box = QMessageBox(self)
        box.setWindowTitle("恢复原账户转发" if recovering else "确认 API 服务与数据共享")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setIcon(QMessageBox.Icon.Warning)
        source = ""
        if not recovering:
            if self.route.profile == "chatgpt":
                source = "当前配置  ChatGPT 官方登录\n"
            elif self.route.profile:
                try:
                    current, _ = recovery_session(self.store, self.processes)
                    source = f"当前接口  {current['base_url']}\n"
                except SwitcherError:
                    source = "当前接口无法核对\n"
        box.setText(f"{source}目标账户  {profile['name']}\n目标地址  {profile['base_url']}")
        action = (
            "仅恢复原转发，不会切换账户、重启桌面端或重发消息。"
            if recovering
            else "确认后将通过本机转发使用此服务，已有官方登录会加密暂存。"
        )
        box.setInformativeText(
            action + "\n\n继续旧对话时，历史上下文、代码、文件内容和工具输出可能发送给此服务商。"
            "请确认你信任这个地址，并有权共享这些数据。是否继续？"
        )
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def run_maintenance(self, title, task, success):
        self.maintenance = title
        self.message(title + "…")
        self.refresh_pages()

        def finish():
            self.maintenance = ""
            self.route = Observation("正在核对状态")
            self.refresh_pages()
            self.poll()

        def done(_):
            finish()
            self.message(success)

        def failed(text, _):
            finish()
            self.error(text)

        self.work(task, done, failed)

    def recover(self):
        if self.busy or self.login_dialogs or not self.route.recovery_url:
            self.message("请先完成当前操作。")
            return
        try:
            profile, route = recovery_session(self.store, self.processes)
        except SwitcherError as error:
            self.error(str(error))
            return
        if route.url != self.route.recovery_url or not self.confirm_api(profile, recovering=True):
            return
        desktop = self.installation.desktop if self.installation else None
        self.run_maintenance(
            "正在恢复转发",
            lambda: recover_relay(self.store, desktop, route.url),
            "原账户转发已恢复。请检查上次请求状态，程序不会自动重发。",
        )

    def restore_config(self):
        if self.busy or self.login_dialogs:
            self.message("请先完成当前操作并关闭登录窗口。")
            return
        try:
            original = self.store.original_config()
        except SwitcherError as error:
            self.error(str(error))
            return
        action = (
            "首次接管时没有配置文件，将移除当前 config.toml。"
            if original is None
            else "将用首次接管前的备份覆盖 config.toml，包括之后手动修改的设置。"
        )
        choice = QMessageBox.question(
            self,
            "恢复原始 Codex 配置",
            "请先结束任务。将请求桌面端正常退出，恢复后不会自动启动。\n\n"
            + action
            + "当前配置会备份到 config.toml.bak，请先自行保留需要的旧备份。\n\n"
            "不恢复历史登录。将移除本机转发凭据或加密暂存当前官方登录，之后可能需要重新认证。"
            "账户档案和对话记录会保留。确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice == QMessageBox.StandardButton.Yes:
            installation = self.installation
            self.run_maintenance(
                "正在恢复原始配置",
                lambda: self.store.restore_original(installation, original),
                "原始配置已恢复。请核对接口和认证后直接打开 Codex，从 Switcher 启动会再次应用档案。",
            )

    def launch(self):
        p = copy.deepcopy(self.store.selected)
        if self.login_dialogs:
            self.message("请先完成登录并关闭登录窗口。")
            return
        if not p or self.busy:
            return
        if not self.installation:
            self.navigate(2)
            self.error("未找到 Codex 桌面端，请在应用设置中选择可执行文件。")
            return
        if p["kind"] == "api":
            try:
                validate_profile(p)
            except SwitcherError as error:
                self.error(str(error))
                return
            if not self.confirm_api(p):
                self.message("已取消切换，桌面端和配置保持原样。")
                return
        self.launch_busy = True
        self.message("正在请求桌面端退出，退出完成后将自动切换账户并启动…")
        self.refresh_pages()

        def done(_process):
            self.launch_busy = False
            self.route = Observation("等待对话请求验证")
            self.message("桌面端已启动。发送消息后，工作台会显示最近的对话请求状态。")
            self.refresh_pages()
            self.poll()

        def failed(text, error=None):
            self.launch_busy = False
            self.refresh_pages()
            if isinstance(error, DesktopExitTimeout):
                choice = QMessageBox.question(
                    self,
                    "Codex 仍在后台运行",
                    "Codex 只关闭了窗口，进程仍留在托盘中。\n\n强制结束 Codex 进程可能中断正在运行的任务。确定强制退出并切换账户吗？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if choice == QMessageBox.StandardButton.Yes:
                    self.launch_busy = True
                    self.refresh_pages()
                    self.message("已确认强制退出，正在关闭 Codex…")
                    self.work(
                        lambda: self.force_launch(p),
                        done,
                        lambda message, _: self.launch_failed(message),
                    )
                else:
                    self.message("已取消切换，Codex 和配置均保持原样。")
                return
            self.error(text)

        self.work(lambda: launch_desktop(self.store, p, self.installation), done, failed)

    def force_launch(self, profile):
        force_exit_desktop(self.installation)
        return launch_desktop(self.store, profile, self.installation)

    def launch_failed(self, text):
        self.launch_busy = False
        self.refresh_pages()
        self.error(text)

    def quit_desktop(self):
        if not self.installation or not self.processes or self.busy:
            return
        self.quit_busy = True
        self.refresh_pages()
        self.message("正在请求 Codex 正常退出…")

        def done(_):
            self.quit_busy = False
            self.processes = []
            self.route = Observation()
            self.status_label.setText("●  桌面端已退出")
            self.status_label.setStyleSheet("color: #748094; font-size: 12px;")
            self.refresh_pages()
            self.message("Codex 已退出，没有重新启动。")

        def reset_quit(text, _error=None):
            self.quit_busy = False
            self.refresh_pages()
            self.error(text)

        def failed(text, error=None):
            if isinstance(error, DesktopExitTimeout):
                choice = QMessageBox.question(
                    self,
                    "Codex 仍在后台运行",
                    "Codex 只关闭了窗口，进程仍留在托盘中。\n\n强制结束 Codex 进程可能中断正在运行的任务。确定强制退出吗？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if choice == QMessageBox.StandardButton.Yes:
                    self.work(
                        lambda: force_exit_desktop(self.installation),
                        done,
                        reset_quit,
                    )
                else:
                    self.quit_busy = False
                    self.refresh_pages()
                    self.message("已取消退出，Codex 仍在运行。")
                return
            reset_quit(text)

        self.work(lambda: request_desktop_exit(self.installation), done, failed)

    def login(self):
        if self.busy:
            self.message("正在切换账户，请稍后登录。")
            return
        if self.processes and self.route.profile and self.route.profile != "chatgpt":
            self.message("请先点击「仅退出 Codex」，再登录 ChatGPT，以免中断当前 API 对话。")
            return
        if self.login_dialogs:
            existing = next(iter(self.login_dialogs.values()))
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return
        profile = copy.deepcopy(self.store.selected)
        if not profile:
            return
        if not self.installation:
            self.error("请先在应用设置中指定 Codex 桌面端。")
            return
        dialog = LoginDialog(self, profile)
        self.login_dialogs[profile["id"]] = dialog
        dialog.completed.connect(
            lambda: self.message("ChatGPT 登录成功，已保存到原来的 Codex 环境。")
        )

        def closed(_):
            self.login_dialogs.pop(profile["id"], None)
            self.refresh_pages()

        dialog.finished.connect(closed)
        dialog.show()
        dialog.start()
        self.refresh_pages()

    def closeEvent(self, event):
        if self.busy:
            self.message("操作进行中，结束后即可关闭。")
            event.ignore()
            return
        for dialog in list(self.login_dialogs.values()):
            dialog.reject()
        super().closeEvent(event)

    def build_settings(self) -> QWidget:
        content = QWidget()
        layout = page_layout(content)
        layout.addWidget(label("MAKE IT YOURS", "Eyebrow"))
        layout.addWidget(label("应用设置", "PageTitle"))
        layout.addWidget(label("连接本机应用，管理你的本地账户环境。", "Muted"))
        card = frame()
        body = QVBoxLayout(card)
        body.setContentsMargins(24, 23, 24, 23)
        body.setSpacing(14)
        body.addWidget(label("Codex 桌面端", "SectionTitle"))
        body.addWidget(
            label(
                "支持自动发现 Microsoft Store 安装，也可选择桌面端 ChatGPT.exe 或 Codex.exe。请勿选择命令行程序。",
                "Muted",
                True,
            )
        )
        row = QHBoxLayout()
        path = QLineEdit(
            str(self.installation.desktop)
            if self.installation
            else self.store.data.get("desktop_path", "")
        )
        path.setReadOnly(True)
        path.setPlaceholderText("尚未发现安装位置")
        path.setToolTip(path.text())
        row.addWidget(path, 1)
        row.addWidget(button("选择应用", self.choose_executable, "Ghost", "folder"))
        body.addLayout(row)
        result = "已找到 Codex 桌面端" if self.installation else "尚未找到 Codex 桌面端"
        body.addWidget(badge(result, "green" if self.installation else "amber"))
        auto = QHBoxLayout()
        auto.addWidget(button("重新自动检测", self.auto_detect, "Ghost", "refresh"))
        auto.addStretch()
        body.addLayout(auto)
        layout.addWidget(card)
        data_card = frame()
        body = QVBoxLayout(data_card)
        body.setContentsMargins(24, 23, 24, 23)
        body.setSpacing(13)
        body.addWidget(label("数据与隐私", "SectionTitle"))
        body.addWidget(
            label(
                "API 密钥和临时保留的官方登录由 Windows DPAPI 加密。API 模式通过本机转发，桌面端只接收临时凭据。请勿分享认证文件或备份。",
                "Muted",
                True,
            )
        )
        entry = QLineEdit(str(self.store.codex_home()))
        entry.setReadOnly(True)
        entry.setToolTip("所有账户共用的原始 Codex 工作环境")
        body.addWidget(entry)
        body.addWidget(
            label(
                "这是原来的 Codex 工作环境。所有账户共用其中的配置、桌面数据、插件和历史记录；切换只更新当前 Provider 或认证方式。",
                "Small",
                True,
            )
        )
        row = QHBoxLayout()
        row.addWidget(
            button(
                "打开数据目录",
                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.root))),
                "Ghost",
                "folder",
            )
        )
        restore = button("恢复原始 Codex 配置", self.restore_config, "Ghost", "refresh")
        restore.setEnabled(not self.busy)
        row.addWidget(restore)
        row.addStretch()
        body.addLayout(row)
        layout.addWidget(data_card)
        policy = frame()
        body = QVBoxLayout(policy)
        body.setContentsMargins(24, 23, 24, 23)
        body.setSpacing(11)
        body.addWidget(label("账户切换方式", "SectionTitle"))
        body.addWidget(
            label("选择账户 → 点击「重启并切换账户」→ 自动退出并重新启动。", "Muted", True)
        )
        body.addWidget(
            label(
                "所有账户共用原来的工作环境和历史记录。切换前请结束正在执行的任务；工具请求正常退出，若 20 秒内未退出则停止切换并显示提示。",
                "Small",
                True,
            )
        )
        layout.addWidget(policy)
        licenses = QHBoxLayout()
        licenses.addWidget(
            label("本程序使用 Qt、PySide6 和 Shiboken6（LGPL v3）。", "Small", True), 1
        )
        licenses.addWidget(
            button("第三方软件与许可证", lambda: LicenseDialog(self).exec(), "Ghost")
        )
        layout.addLayout(licenses)
        layout.addStretch()
        return scroll(content)

    def choose_executable(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 Codex 桌面端应用", "", "桌面端程序 (*.exe)"
        )
        if path:
            if not is_desktop_image(Path(path)):
                self.error("请选择 Codex 桌面端目录中的 ChatGPT.exe 或 Codex.exe。")
                return
            self.store.data["desktop_path"] = path
            try:
                self.store.save()
                self.scan()
            except OSError:
                self.error("应用路径保存失败。")

    def auto_detect(self):
        self.store.data["desktop_path"] = ""
        try:
            self.store.save()
            self.scan()
        except OSError:
            self.error("设置保存失败。")


def run() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Codex Switcher")
    app.setOrganizationName("CodexSwitcher")
    apply_theme(app)
    try:
        with exclusive_lock(
            DEFAULT_ROOT / "instance.lock", "Codex Switcher 已在运行，请使用已打开的窗口。"
        ):
            return run_window(app)
    except SwitcherError as exc:
        QMessageBox.information(None, "Codex Switcher", str(exc))
        return 1
    except OSError:
        QMessageBox.critical(None, "Codex Switcher", "无法锁定数据目录，请检查文件权限。")
        return 1


def run_window(app):
    try:
        window = Window()
    except SwitcherError as exc:
        QMessageBox.critical(None, "配置读取失败", str(exc))
        return 1
    window.show()
    available = window.screen().availableGeometry()
    window.resize(
        min(window.width(), available.width() - 32), min(window.height(), available.height() - 48)
    )
    window.move(available.center() - window.rect().center())
    if sys.platform == "win32":
        try:
            dark = ctypes.c_int(0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(int(window.winId())), 20, ctypes.byref(dark), ctypes.sizeof(dark)
            )
        except (OSError, AttributeError):
            pass
    return app.exec()
