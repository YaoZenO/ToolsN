# -*- coding: utf-8 -*-
"""自绘无边框标题栏：与内容区共享 QSS，深浅色切换 100% 同帧变色。"""
from yaokit.paths import APP_NAME, ICONS_DIR
from yaokit.ui.qt import (
    CURSOR_HAND, KEEP_ASPECT, LEFT_BUTTON, SMOOTH_TRANSFORM,
    QtGui, QtWidgets, event_global_pos,
)


class TitleBar(QtWidgets.QWidget):
    """顶部 38px 无边框标题栏，支持拖动、双击最大化/还原、最小化/最大化/关闭。"""

    def __init__(self, window):
        super(TitleBar, self).__init__(window)
        self._window = window
        self._drag_offset = None
        self.setObjectName("TitleBar")
        self.setFixedHeight(38)

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 8, 0)
        layout.setSpacing(8)

        self.icon_label = QtWidgets.QLabel(self)
        self.icon_label.setFixedSize(18, 18)
        layout.addWidget(self.icon_label)

        self.title_label = QtWidgets.QLabel(APP_NAME, self)
        self.title_label.setObjectName("TitleText")
        layout.addWidget(self.title_label)
        layout.addStretch(1)

        self.btn_min = QtWidgets.QPushButton(u"—", self)
        self.btn_min.setObjectName("WinBtn")
        self.btn_min.setCursor(CURSOR_HAND)
        self.btn_min.setToolTip(u"最小化")
        self.btn_min.clicked.connect(window.showMinimized)

        self.btn_max = QtWidgets.QPushButton(u"□", self)
        self.btn_max.setObjectName("WinBtn")
        self.btn_max.setCursor(CURSOR_HAND)
        self.btn_max.setToolTip(u"最大化 / 还原")
        self.btn_max.clicked.connect(self._toggle_max)

        self.btn_close = QtWidgets.QPushButton(u"✕", self)
        self.btn_close.setObjectName("WinCloseBtn")
        self.btn_close.setCursor(CURSOR_HAND)
        self.btn_close.setToolTip(u"关闭")
        self.btn_close.clicked.connect(window.close)

        layout.addWidget(self.btn_min)
        layout.addWidget(self.btn_max)
        layout.addWidget(self.btn_close)
        self.apply_mode("light")

    def apply_mode(self, mode):
        variant = "dark" if mode == "dark" else "light"
        cache = getattr(self, "_icon_cache", None)
        if cache is None:
            cache = self._icon_cache = {}
        pm = cache.get(variant)
        if pm is None:
            png = ICONS_DIR / ("appicon-%s_32.png" % variant)
            if png.is_file():
                pm = QtGui.QPixmap(str(png)).scaled(
                    18, 18, KEEP_ASPECT, SMOOTH_TRANSFORM)
                cache[variant] = pm
        if pm is not None:
            self.icon_label.setPixmap(pm)

    def _toggle_max(self):
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()

    def mousePressEvent(self, event):
        if event.button() == LEFT_BUTTON:
            self._drag_offset = (
                event_global_pos(event) - self._window.frameGeometry().topLeft())
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and not self._window.isMaximized():
            self._window.move(event_global_pos(event) - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == LEFT_BUTTON:
            self._toggle_max()
            event.accept()
