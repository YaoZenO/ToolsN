# -*- coding: utf-8 -*-
"""批量重命名预览区顶部的勾选与扩展名筛选条（零 QSS，兼容 Python 3.8.10）。"""
from toolsn.ui.qt import (
    ALIGN_CENTER, ALIGN_LEFT, ALIGN_VCENTER, CURSOR_HAND, QtCore, QtGui, QtWidgets, Signal,
)
from toolsn.ui.theme import current_palette, make_font
from toolsn.ui.widgets import ActionButton, ThemedLabel

MAX_CHIPS = 8


class FilterChip(QtWidgets.QPushButton):
    """可切换的扩展名筛选胶囊（激活态用强调色，零 QSS 自绘）。"""

    toggled_chip = Signal(str, bool)

    def __init__(self, key, text, active=True, parent=None):
        super(FilterChip, self).__init__(parent)
        self._key = key
        self._active = bool(active)
        self._hovered = False
        self._font = make_font(10.5)
        self.setFont(self._font)
        self.setCursor(CURSOR_HAND)
        self.setMouseTracking(True)
        self.setText(text)
        fm = QtGui.QFontMetrics(self._font)
        self.setFixedSize(fm.horizontalAdvance(text) + 18, 22)
        self.clicked.connect(self._on_click)

    @property
    def key(self):
        return self._key

    def is_active(self):
        return self._active

    def set_active(self, active):
        self._active = bool(active)
        self.update()

    def _on_click(self):
        self._active = not self._active
        self.update()
        self.toggled_chip.emit(self._key, self._active)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super(FilterChip, self).enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super(FilterChip, self).leaveEvent(event)

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        box = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        if self._active:
            fill, border, fg = pal["accent_soft"], pal["accent"], pal["accent"]
        elif self._hovered:
            fill, border, fg = pal["btn_hover"], pal["border"], pal["text"]
        else:
            fill, border, fg = pal["preview"], pal["border"], pal["faint"]
        p.setBrush(QtGui.QColor(fill))
        p.setPen(QtGui.QPen(QtGui.QColor(border), 1.0))
        p.drawRoundedRect(box, 6.0, 6.0)
        p.setFont(self._font)
        p.setPen(QtGui.QColor(fg))
        p.drawText(self.rect(), ALIGN_CENTER, self.text())
        p.end()


class SelectionBar(QtWidgets.QWidget):
    """勾选操作与扩展名筛选条：只发意图信号，状态由页面的 Selection 持有。"""

    select_all = Signal()
    invert = Signal()
    clear_all = Signal()
    ext_filter_changed = Signal(object)

    def __init__(self, parent=None):
        super(SelectionBar, self).__init__(parent)
        self._chips = []
        self._font = make_font(10.5)
        self.setFixedHeight(26)

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self.btn_all = ActionButton(u"全选", kind="ghost_tiny", parent=self)
        self.btn_invert = ActionButton(u"反选", kind="ghost_tiny", parent=self)
        self.btn_clear = ActionButton(u"清空", kind="ghost_tiny", parent=self)
        self.btn_all.clicked.connect(self.select_all.emit)
        self.btn_invert.clicked.connect(self.invert.emit)
        self.btn_clear.clicked.connect(self.clear_all.emit)
        lay.addWidget(self.btn_all)
        lay.addWidget(self.btn_invert)
        lay.addWidget(self.btn_clear)

        self.count_lbl = ThemedLabel(u"", "SmallMuted", self)
        lay.addSpacing(4)
        lay.addWidget(self.count_lbl)
        lay.addSpacing(6)

        self.chip_host = QtWidgets.QWidget(self)
        self.chip_lay = QtWidgets.QHBoxLayout(self.chip_host)
        self.chip_lay.setContentsMargins(0, 0, 0, 0)
        self.chip_lay.setSpacing(5)
        lay.addWidget(self.chip_host, 1)
        lay.addStretch(1)

    # ---------- 扩展名胶囊 ----------
    def set_extensions(self, stats, labels):
        """按 [(键, 数量)] 重建胶囊；labels 把键映射成展示文本。"""
        for chip in self._chips:
            chip.setParent(None)
            chip.deleteLater()
        self._chips = []

        shown = stats[:MAX_CHIPS]
        for key, count in shown:
            text = u"%s %d" % (labels(key), count)
            chip = FilterChip(key, text, active=True, parent=self.chip_host)
            chip.toggled_chip.connect(self._on_chip_toggled)
            self.chip_lay.addWidget(chip)
            self._chips.append(chip)
        if len(stats) > MAX_CHIPS:
            more = ThemedLabel(u"另有 %d 类" % (len(stats) - MAX_CHIPS), "Faint", self.chip_host)
            self.chip_lay.addWidget(more)
            self._chips.append(more)

    def active_keys(self):
        return [c.key for c in self._chips if isinstance(c, FilterChip) and c.is_active()]

    def set_active_keys(self, keys):
        wanted = set(keys or [])
        for chip in self._chips:
            if isinstance(chip, FilterChip):
                chip.set_active(chip.key in wanted)

    def _on_chip_toggled(self, _key, _active):
        keys = self.active_keys()
        self.ext_filter_changed.emit(None if not keys else list(keys))

    # ---------- 计数与可用态 ----------
    def set_side_padding(self, px):
        """左右留白，与预览卡片标题对齐。"""
        self.layout().setContentsMargins(int(px), 0, int(px), 0)

    def set_counts(self, counts):
        if not counts or counts.get("total", 0) <= 0:
            self.count_lbl.setText(u"")
            return
        self.count_lbl.setText(u"已选 %d / 可见 %d（共 %d）" % (
            counts.get("checked", 0), counts.get("visible", 0), counts.get("total", 0)))

    def set_enabled(self, enabled):
        for w in (self.btn_all, self.btn_invert, self.btn_clear):
            w.setEnabled(enabled)

    def apply_mode(self, mode):
        """换肤只触发重绘：胶囊自绘读 current_palette()，文字标签在 paintEvent 里懒同步。"""
        for chip in self._chips:
            chip.update()
