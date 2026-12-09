# -*- coding: utf-8 -*-
"""系统外观页：切换 Windows / macOS 全局深浅色，带 380×250 实时桌面缩略图（独立于窗口自身明暗）。"""
import os
import subprocess
from yaokit.core.system_theme import (
    set_system_theme, system_theme_available, system_theme_is_dark,
)
from yaokit.paths import IS_MACOS, IS_WINDOWS
from yaokit.ui.qt import ALIGN_LEFT, ALIGN_TOP, ALIGN_VCENTER, CURSOR_HAND, QtCore, QtGui, QtWidgets
from yaokit.ui.theme import get_palette, make_font
from yaokit.ui.widgets import Card, SegmentedControl, tinted_icon


class _MiniPreview(QtWidgets.QWidget):
    """380×250 迷你桌面窗口预览（反映系统全局深浅色，外边框随当前卡片主题）。"""

    def __init__(self, parent=None):
        super(_MiniPreview, self).__init__(parent)
        self._dark = False
        self._win_mode = "light"
        self.setFixedSize(380, 250)

    def set_dark(self, dark):
        self._dark = bool(dark)
        self.update()

    def set_window_mode(self, mode):
        self._win_mode = "dark" if mode == "dark" else "light"
        self.update()

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        win_pal = get_palette(self._win_mode)

        if self._dark:
            bg, card, line, sel, txt = "#171614", "#211F1B", "#35322B", "#333C54", "#F4F1EA"
        else:
            bg, card, line, sel, txt = "#F3F1EB", "#FFFFFF", "#E3DFD5", "#E7EBF7", "#1B1A17"

        clip = QtGui.QPainterPath()
        clip.addRoundedRect(QtCore.QRectF(0.5, 0.5, w - 1.0, h - 1.0), 12.0, 12.0)
        p.save()
        p.setClipPath(clip)

        # 底色与 26px 迷你标题栏
        p.fillRect(0, 0, w, h, QtGui.QColor(bg))
        p.fillRect(0, 26, w, 1, QtGui.QColor(line))
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(win_pal["accent"]))
        p.drawRoundedRect(QtCore.QRectF(10.0, 8.0, 10.0, 10.0), 2.0, 2.0)
        p.setFont(make_font(8))
        p.setPen(QtGui.QColor(txt))
        p.drawText(QtCore.QRect(27, 0, 80, 26), ALIGN_LEFT | ALIGN_VCENTER, "Windows")

        # 64px 左侧栏 + 4 根导航条
        p.fillRect(64, 27, 1, h - 27, QtGui.QColor(line))
        for idx in range(4):
            top = 38 + idx * 12
            bw = 46 if idx < 3 else 33
            p.fillRect(8, top, bw, 6, QtGui.QColor(sel if idx == 0 else line))

        # 右侧内容卡 + 搜索框 + 3 行结果条
        p.fillRect(65, 27, w - 65, h - 27, QtGui.QColor(card))
        p.setPen(QtGui.QPen(QtGui.QColor(line), 1.0))
        p.setBrush(QtGui.QColor(bg))
        p.drawRect(75, 37, w - 93, 16)
        p.setPen(QtCore.Qt.NoPen)
        for idx in range(3):
            top = 61 + idx * 27
            rw = (w - 93) - (54 if idx == 2 else 0)
            p.fillRect(75, top, rw, 22, QtGui.QColor(sel if idx == 0 else bg))

        p.restore()
        # 12px 圆角外描边
        p.setBrush(QtCore.Qt.NoBrush)
        p.setPen(QtGui.QPen(QtGui.QColor(win_pal["border"]), 1.0))
        p.drawRoundedRect(QtCore.QRectF(0.5, 0.5, w - 1.0, h - 1.0), 12.0, 12.0)
        p.end()


class AppearancePage(QtWidgets.QWidget):
    """系统外观页（820px 主栏垂直居中）。"""

    def __init__(self, parent=None):
        super(AppearancePage, self).__init__(parent)
        self._busy = False
        self._mode = "light"
        self._build()

    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 24)
        root.setSpacing(0)

        # 页头
        head = QtWidgets.QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(7)
        t = QtWidgets.QLabel(u"系统外观", self)
        t.setObjectName("PageTitle")
        t.setFixedHeight(34)
        sub = QtWidgets.QLabel(u"切换 Windows 的全局深浅色，任务栏和其他应用会跟随", self)
        sub.setObjectName("PageSub")
        titles.addWidget(t)
        titles.addWidget(sub)
        head.addLayout(titles, 1)

        self.btn_sys_settings = QtWidgets.QPushButton(u"系统颜色设置", self)
        self.btn_sys_settings.setObjectName("SecondaryBtn")
        self.btn_sys_settings.setCursor(CURSOR_HAND)
        self.btn_sys_settings.clicked.connect(self._open_os_settings)
        head.addWidget(self.btn_sys_settings, 0, ALIGN_TOP)
        root.addLayout(head)
        root.addSpacing(20)

        # 820px 主栏（左对齐标题，垂直居中于剩余空间）
        root.addStretch(1)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        col_widget = QtWidgets.QWidget(self)
        col_widget.setMaximumWidth(820)
        col = QtWidgets.QVBoxLayout(col_widget)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)

        self.card = Card(col_widget)
        card_lay = QtWidgets.QHBoxLayout(self.card)
        card_lay.setContentsMargins(22, 22, 22, 25)
        card_lay.setSpacing(28)

        left = QtWidgets.QVBoxLayout()
        left.setSpacing(0)
        left.addStretch(1)
        lbl = QtWidgets.QLabel(u"系统深浅色", self.card)
        lbl.setObjectName("CardTitleLg")
        self.hint = QtWidgets.QLabel(
            u"只切换 Windows 的全局外观。\nYaoKit 窗口的明暗在左下角切换。", self.card)
        self.hint.setObjectName("Muted")
        self.seg_system = SegmentedControl(
            (("light", u"浅色"), ("dark", u"深色")),
            initial="light", height=32, padx=14, font_px=11.5, parent=self.card,
        )
        self.seg_system.changed.connect(self._on_pick)
        self.state_label = QtWidgets.QLabel(u"当前：浅色", self.card)
        self.state_label.setObjectName("SmallMuted")

        left.addWidget(lbl)
        left.addSpacing(7)
        left.addWidget(self.hint)
        left.addSpacing(18)
        left.addWidget(self.seg_system, 0, ALIGN_LEFT)
        left.addSpacing(10)
        left.addWidget(self.state_label)
        left.addStretch(1)

        self.preview = _MiniPreview(self.card)
        card_lay.addLayout(left, 1)
        card_lay.addWidget(self.preview, 0)
        col.addWidget(self.card)

        plat_name = "Windows 10 / 11" if IS_WINDOWS else ("macOS" if IS_MACOS else "Linux")
        self.sys_label = QtWidgets.QLabel(u"当前系统：%s" % plat_name, col_widget)
        self.sys_label.setObjectName("SmallMuted")
        col.addWidget(self.sys_label)

        row.addWidget(col_widget, 1)
        row.addStretch(0)
        root.addLayout(row)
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
            self.hint.setText(u"这台机器的外观由系统自己决定，没有全局深浅色开关。")
            self.state_label.setText("")
            return
        dark = system_theme_is_dark()
        mode = "dark" if dark else "light"
        self.seg_system.set_value(mode, emit=False, animate=False)
        self.preview.set_dark(dark)
        self.state_label.setText(u"当前：%s" % (u"深色" if dark else u"浅色"))

    def apply_mode(self, mode):
        self._mode = "dark" if mode == "dark" else "light"
        pal = get_palette(self._mode)
        self.card.apply_mode(self._mode)
        self.seg_system.apply_mode(self._mode)
        self.preview.set_window_mode(self._mode)
        self.btn_sys_settings.setIcon(tinted_icon("settings", 15, pal["text"]))
        self.btn_sys_settings.setIconSize(QtCore.QSize(15, 15))

    def _on_pick(self, mode):
        if self._busy:
            return
        dark = (mode == "dark")
        if set_system_theme(dark):
            self.preview.set_dark(dark)
            self.state_label.setText(u"当前：%s" % (u"深色" if dark else u"浅色"))
        else:
            self.refresh()

    def _open_os_settings(self):
        try:
            if IS_WINDOWS:
                os.startfile("ms-settings:colors")
            elif IS_MACOS:
                subprocess.Popen(
                    ["open", "x-apple.systempreferences:com.apple.Appearance-Settings.extension"])
        except Exception:
            pass
