# -*- coding: utf-8 -*-
"""通用 Qt 控件与图标着色缓存（单文件精简、零 CPU 手绘圆角）。"""
from yaokit.paths import ICONS_DIR
from yaokit.ui.qt import (
    COMP_SOURCE_IN, CURSOR_HAND, KEEP_ASPECT, SMOOTH_TRANSFORM,
    QtCore, QtGui, QtWidgets, Signal,
)

_ICON_CACHE = {}


def tinted_icon(name, size, color):
    """加载 assets/icons 下的白字形 PNG 并按主题色着色，返回缓存 QIcon。"""
    key = (name, int(size), str(color))
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    candidates = [
        ICONS_DIR / ("%s_%d.png" % (name, size)),
        ICONS_DIR / ("%s_96.png" % name),
        ICONS_DIR / ("%s.png" % name),
    ]
    src_path = None
    for p in candidates:
        if p.is_file():
            src_path = p
            break
    if src_path is None:
        return QtGui.QIcon()
    pm = QtGui.QPixmap(str(src_path))
    if pm.isNull():
        return QtGui.QIcon()
    if pm.width() != size or pm.height() != size:
        pm = pm.scaled(size, size, KEEP_ASPECT, SMOOTH_TRANSFORM)
    tinted = QtGui.QPixmap(pm.size())
    tinted.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(tinted)
    painter.drawPixmap(0, 0, pm)
    painter.setCompositionMode(COMP_SOURCE_IN)
    painter.fillRect(tinted.rect(), QtGui.QColor(color))
    painter.end()
    icon = QtGui.QIcon(tinted)
    _ICON_CACHE[key] = icon
    return icon


_WORDMARK_CACHE = {}


def wordmark_pixmap(mode, target_width=156):
    key = (mode, int(target_width))
    cached = _WORDMARK_CACHE.get(key)
    if cached is not None:
        return cached
    variant = "dark" if mode == "dark" else "light"
    path = ICONS_DIR / ("wordmark-%s.png" % variant)
    if not path.is_file():
        return None
    pm = QtGui.QPixmap(str(path))
    if pm.isNull():
        return None
    scaled = pm.scaledToWidth(target_width, SMOOTH_TRANSFORM)
    _WORDMARK_CACHE[key] = scaled
    return scaled


class Card(QtWidgets.QFrame):
    """通用圆角卡片容器，视觉全部由 QSS 控制。"""

    def __init__(self, parent=None, soft=False):
        super(Card, self).__init__(parent)
        self.setObjectName("SoftBox" if soft else "Card")


class SegmentedControl(QtWidgets.QFrame):
    """轻量分段开关（用于浅/深色切换、筛选、系统外观切换）。"""

    changed = Signal(str)

    def __init__(self, options, initial=None, parent=None):
        super(SegmentedControl, self).__init__(parent)
        self.setObjectName("Segmented")
        self._buttons = {}
        self._value = initial or options[0][0]
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        for key, label in options:
            btn = QtWidgets.QPushButton(label, self)
            btn.setObjectName("SegBtn")
            btn.setCursor(CURSOR_HAND)
            btn.clicked.connect(lambda checked=False, k=key: self._pick(k))
            layout.addWidget(btn)
            self._buttons[key] = btn
        self.set_value(self._value, emit=False)

    @property
    def value(self):
        return self._value

    def set_value(self, key, emit=False):
        if key not in self._buttons:
            return
        self._value = key
        for k, btn in self._buttons.items():
            btn.setProperty("active", "true" if k == key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if emit:
            self.changed.emit(key)

    def set_icons(self, icon_map, color_map, size=14):
        for k, icon_name in icon_map.items():
            btn = self._buttons.get(k)
            if btn is not None:
                color = color_map.get(k, "#888888")
                btn.setIcon(tinted_icon(icon_name, size, color))
                btn.setIconSize(QtCore.QSize(size, size))

    def _pick(self, key):
        if key == self._value:
            return
        self.set_value(key, emit=True)
