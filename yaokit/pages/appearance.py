# -*- coding: utf-8 -*-
"""系统外观页：切换 Windows / macOS 全局深浅色，带实时迷你预览。"""
import subprocess
from yaokit.core.system_theme import (
    set_system_theme, system_theme_available, system_theme_is_dark,
)
from yaokit.paths import IS_MACOS, IS_WINDOWS
from yaokit.ui.qt import CURSOR_HAND, QtCore, QtGui, QtWidgets, Signal
from yaokit.ui.theme import get_palette
from yaokit.ui.widgets import Card, SegmentedControl, tinted_icon


class _MiniPreview(QtWidgets.QWidget):
    """系统桌面深浅色实时预览画布（Qt 双缓冲原生态绘制，零闪屏）。"""

    def __init__(self, parent=None):
        super(_MiniPreview, self).__init__(parent)
        self._dark = False
        self.setMinimumSize(300, 185)

    def set_dark(self, dark):
        self._dark = bool(dark)
        self.update()

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        pal = get_palette("dark" if self._dark else "light")

        # 外框窗口
        p.setPen(QtGui.QPen(QtGui.QColor(pal["border"]), 1))
        p.setBrush(QtGui.QColor(pal["bg"]))
        p.drawRoundedRect(1, 1, w - 2, h - 2, 10, 10)

        # 迷你标题栏
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(pal["sidebar"]))
        p.drawRoundedRect(2, 2, w - 4, 24, 9, 9)
        p.drawRect(2, 14, w - 4, 12)
        p.setBrush(QtGui.QColor(pal["accent"]))
        p.drawRoundedRect(12, 9, 10, 10, 2, 2)
        p.setPen(QtGui.QColor(pal["muted"]))
        p.drawText(28, 18, "Windows")

        # 迷你侧栏 + 内容卡
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(pal["sidebar"]))
        p.drawRect(2, 26, 62, h - 28)
        p.setBrush(QtGui.QColor(pal["card"]))
        p.drawRoundedRect(74, 36, w - 86, h - 48, 8, 8)

        # 模拟列表条
        for idx, frac in enumerate((0.88, 0.88, 0.88, 0.65)):
            y = 48 + idx * 24
            color = pal["accent_soft"] if idx == 1 else pal["hover"]
            p.setBrush(QtGui.QColor(color))
            p.drawRoundedRect(84, y, int((w - 106) * frac), 14, 4, 4)
        p.end()


class AppearancePage(QtWidgets.QWidget):
    """系统外观页。"""

    window_mode_requested = Signal(str)

    def __init__(self, parent=None):
        super(AppearancePage, self).__init__(parent)
        self._busy = False
        self._build()

    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(32, 24, 32, 24)
        root.setSpacing(18)

        head = QtWidgets.QHBoxLayout()
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(4)
        t = QtWidgets.QLabel(u"系统外观", self)
        t.setObjectName("PageTitle")
        sub = QtWidgets.QLabel(u"切换 Windows 的全局深浅色，任务栏和其他应用会跟随", self)
        sub.setObjectName("PageSub")
        titles.addWidget(t)
        titles.addWidget(sub)
        head.addLayout(titles, 1)

        self.btn_sys_settings = QtWidgets.QPushButton(u"系统颜色设置", self)
        self.btn_sys_settings.setObjectName("SecondaryBtn")
        self.btn_sys_settings.setCursor(CURSOR_HAND)
        self.btn_sys_settings.clicked.connect(self._open_os_settings)
        head.addWidget(self.btn_sys_settings)
        root.addLayout(head)

        self.card = Card(self)
        card_lay = QtWidgets.QHBoxLayout(self.card)
        card_lay.setContentsMargins(24, 22, 24, 22)
        card_lay.setSpacing(24)

        left = QtWidgets.QVBoxLayout()
        left.setSpacing(10)
        lbl = QtWidgets.QLabel(u"系统深浅色", self.card)
        lbl.setObjectName("SectionTitle")
        self.hint = QtWidgets.QLabel(
            u"只切换系统全局外观。\nYaoKit 窗口自身的明暗可在左下角独立切换。", self.card)
        self.hint.setObjectName("Muted")
        self.seg_system = SegmentedControl(
            (("light", u"浅色"), ("dark", u"深色")), "light", self.card)
        self.seg_system.setFixedWidth(124)
        self.seg_system.changed.connect(self._on_pick)
        self.state_label = QtWidgets.QLabel(u"当前：浅色", self.card)
        self.state_label.setObjectName("Muted")

        left.addWidget(lbl)
        left.addWidget(self.hint)
        left.addSpacing(6)
        left.addWidget(self.seg_system, 0)
        left.addWidget(self.state_label)
        left.addStretch(1)

        self.preview = _MiniPreview(self.card)
        card_lay.addLayout(left, 1)
        card_lay.addWidget(self.preview, 1)
        root.addWidget(self.card)

        self.sys_label = QtWidgets.QLabel(
            u"当前系统：%s" % ("Windows 10 / 11" if IS_WINDOWS else ("macOS" if IS_MACOS else "Linux")),
            self)
        self.sys_label.setObjectName("Faint")
        root.addWidget(self.sys_label)
        root.addStretch(1)
        self.refresh()

    def set_busy(self, busy):
        self._busy = bool(busy)
        self.seg_system.setEnabled(not self._busy)

    def refresh(self):
        avail = system_theme_available()
        self.seg_system.setVisible(avail)
        self.preview.setVisible(avail)
        self.btn_sys_settings.setVisible(IS_WINDOWS or IS_MACOS)
        if not avail:
            self.hint.setText(u"当前系统没有全局深浅色开关（Win7 / Linux 仅支持窗口内明暗切换）。")
            self.state_label.setText("")
            return
        dark = system_theme_is_dark()
        mode = "dark" if dark else "light"
        self.seg_system.set_value(mode, emit=False)
        self.preview.set_dark(dark)
        self.state_label.setText(u"当前：%s" % (u"深色" if dark else u"浅色"))

    def apply_mode(self, mode):
        pal = get_palette(mode)
        self.btn_sys_settings.setIcon(tinted_icon("settings", 16, pal["text"]))
        self.preview.update()

    def _on_pick(self, mode):
        if self._busy:
            return
        dark = (mode == "dark")
        if set_system_theme(dark):
            self.preview.set_dark(dark)
            self.state_label.setText(u"当前：%s" % (u"深色" if dark else u"浅色"))
            self.window_mode_requested.emit(mode)

    def _open_os_settings(self):
        try:
            if IS_WINDOWS:
                subprocess.Popen(["cmd", "/c", "start", "", "ms-settings:colors"])
            elif IS_MACOS:
                subprocess.Popen(["open", "x-apple.systempreferences:com.apple.Appearance-Settings.extension"])
        except Exception:
            pass
