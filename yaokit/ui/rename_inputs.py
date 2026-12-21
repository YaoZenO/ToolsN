# -*- coding: utf-8 -*-
"""批量重命名输入类控件：文本框、开关、占位符胶囊、下拉按钮与进度条（零 QSS，兼容 Python 3.8.10）。"""
from yaokit.ui.qt import (
    ALIGN_CENTER, ALIGN_LEFT, ALIGN_VCENTER, CURSOR_HAND, LEFT_BUTTON, QAction,
    QtCore, QtGui, QtWidgets, Signal,
)
from yaokit.ui.theme import build_menu_qss, current_palette, make_font


class FieldInput(QtWidgets.QWidget):
    """零 QSS 紧凑圆角文本输入框（支持聚焦高亮边框与快速插入占位符）。"""

    text_changed = Signal(str)
    submitted = Signal()

    def __init__(self, placeholder="", height=30, mono=False, parent=None):
        super(FieldInput, self).__init__(parent)
        self._focused = False
        self.setFixedHeight(int(height))

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(9, 2, 9, 2)
        lay.setSpacing(4)

        self.edit = QtWidgets.QLineEdit(self)
        self.edit.setObjectName("BareInput")
        self.edit.setFont(make_font(11.5, mono=mono))
        self.edit.setPlaceholderText(placeholder)
        self.edit.textChanged.connect(self.text_changed.emit)
        self.edit.returnPressed.connect(self.submitted.emit)
        self.edit.installEventFilter(self)
        lay.addWidget(self.edit, 1)
        self.apply_mode("light")

    def text(self):
        return self.edit.text()

    def setText(self, val):
        self.edit.setText(val)

    def insert_token(self, token):
        self.edit.insert(token)
        self.edit.setFocus()

    def eventFilter(self, obj, event):
        if obj is self.edit:
            t = event.type()
            if t == QtCore.QEvent.FocusIn:
                self._focused = True
                self.update()
            elif t == QtCore.QEvent.FocusOut:
                self._focused = False
                self.update()
        return super(FieldInput, self).eventFilter(obj, event)

    def apply_mode(self, mode):
        pal = current_palette()
        ep = self.edit.palette()
        ep.setColor(QtGui.QPalette.Text, QtGui.QColor(pal["text"]))
        ep.setColor(QtGui.QPalette.Highlight, QtGui.QColor(pal["accent"]))
        ep.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor(pal["on_accent"]))
        role = getattr(QtGui.QPalette, "PlaceholderText", None)
        if role is not None:
            ep.setColor(role, QtGui.QColor(pal["faint"]))
        self.edit.setPalette(ep)

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        box = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        border_c = pal["accent"] if self._focused else pal["field_border"]
        p.setBrush(QtGui.QColor(pal["field"]))
        p.setPen(QtGui.QPen(QtGui.QColor(border_c), 1.0))
        p.drawRoundedRect(box, 8.0, 8.0)
        p.end()


class ThemedToggle(QtWidgets.QWidget):
    """零 QSS 复选开关控件（暗色/亮色瞬时重绘，无原生白框违和感）。"""

    toggled = Signal(bool)

    def __init__(self, text, checked=False, parent=None):
        super(ThemedToggle, self).__init__(parent)
        self._text = text
        self._checked = bool(checked)
        self._hovered = False
        self._font = make_font(11.5)
        self.setCursor(CURSOR_HAND)
        self.setMouseTracking(True)
        self.setFixedHeight(24)
        fm = QtGui.QFontMetrics(self._font)
        self.setMinimumWidth(22 + fm.horizontalAdvance(text) + 4)

    def isChecked(self):
        return self._checked

    def setChecked(self, checked, emit=False):
        val = bool(checked)
        if self._checked != val:
            self._checked = val
            self.update()
            if emit:
                self.toggled.emit(val)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super(ThemedToggle, self).enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super(ThemedToggle, self).leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == LEFT_BUTTON and self.isEnabled():
            self.setChecked(not self._checked, emit=True)
            event.accept()
            return
        super(ThemedToggle, self).mousePressEvent(event)

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.5)
        y0 = (self.height() - 15) / 2.0
        box = QtCore.QRectF(0.5, y0, 15.0, 15.0)
        if self._checked:
            p.setBrush(QtGui.QColor(pal["accent"]))
            p.setPen(QtCore.Qt.NoPen)
            p.drawRoundedRect(box, 4.0, 4.0)
            pen = QtGui.QPen(QtGui.QColor(pal["on_accent"]), 1.7)
            pen.setCapStyle(QtCore.Qt.RoundCap)
            pen.setJoinStyle(QtCore.Qt.RoundJoin)
            p.setPen(pen)
            p.drawLine(QtCore.QPointF(4.0, y0 + 7.8), QtCore.QPointF(6.7, y0 + 10.6))
            p.drawLine(QtCore.QPointF(6.7, y0 + 10.6), QtCore.QPointF(12.0, y0 + 4.8))
        else:
            p.setBrush(QtGui.QColor(pal["field"]))
            bc = pal["accent"] if self._hovered else pal["field_border"]
            p.setPen(QtGui.QPen(QtGui.QColor(bc), 1.0))
            p.drawRoundedRect(box, 4.0, 4.0)

        p.setFont(self._font)
        p.setPen(QtGui.QColor(pal["text"]))
        p.drawText(QtCore.QRect(22, 0, self.width() - 22, self.height()),
                   ALIGN_LEFT | ALIGN_VCENTER, self._text)
        p.end()


class TokenPill(QtWidgets.QPushButton):
    """可点击占位符快捷胶囊（如 {name} / {n:3} / {date:%Y%m%d}）。"""

    def __init__(self, text, tip="", parent=None):
        super(TokenPill, self).__init__(text, parent)
        self._hovered = False
        self._font = make_font(10.5, mono=True)
        self.setFont(self._font)
        self.setCursor(CURSOR_HAND)
        self.setMouseTracking(True)
        if tip:
            self.setToolTip(tip)
        fm = QtGui.QFontMetrics(self._font)
        self.setFixedSize(fm.horizontalAdvance(text) + 14, 22)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super(TokenPill, self).enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super(TokenPill, self).leaveEvent(event)

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        box = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        fill = pal["accent_soft"] if self._hovered else pal["preview"]
        border = pal["accent"] if self._hovered else pal["border"]
        fg = pal["accent"] if self._hovered else pal["muted"]
        p.setBrush(QtGui.QColor(fill))
        p.setPen(QtGui.QPen(QtGui.QColor(border), 1.0))
        p.drawRoundedRect(box, 6.0, 6.0)
        p.setFont(self._font)
        p.setPen(QtGui.QColor(fg))
        p.drawText(self.rect(), ALIGN_CENTER, self.text())
        p.end()


class ChoiceButton(QtWidgets.QPushButton):
    """零 QSS 主题化下拉选择按钮（点击时按需挂载 0.1ms QMenu 局部 QSS）。"""

    changed = Signal(str)

    def __init__(self, options, initial=None, height=30, parent=None):
        super(ChoiceButton, self).__init__(parent)
        self._options = list(options)
        self._value = initial if initial is not None else self._options[0][0]
        self._hovered = False
        self._font = make_font(11.5)
        self.setFont(self._font)
        self.setFixedHeight(int(height))
        self.setCursor(CURSOR_HAND)
        self.setMouseTracking(True)
        self.clicked.connect(self._open_menu)

    @property
    def value(self):
        return self._value

    def label_for(self, key):
        for k, lbl in self._options:
            if k == key:
                return lbl
        return self._options[0][1] if self._options else ""

    def set_value(self, key, emit=False):
        if any(k == key for k, _ in self._options):
            self._value = key
            self.update()
            if emit:
                self.changed.emit(key)

    def _open_menu(self):
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(build_menu_qss())
        for k, lbl in self._options:
            act = QAction(lbl, menu)
            act.triggered.connect(lambda checked=False, val=k: self.set_value(val, emit=True))
            menu.addAction(act)
        pos = self.mapToGlobal(QtCore.QPoint(0, self.height() + 2))
        menu.exec(pos) if hasattr(menu, "exec") else menu.exec_(pos)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super(ChoiceButton, self).enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super(ChoiceButton, self).leaveEvent(event)

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.5)
        box = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        fill = pal["btn_hover"] if self._hovered else pal["field"]
        p.setBrush(QtGui.QColor(fill))
        p.setPen(QtGui.QPen(QtGui.QColor(pal["field_border"]), 1.0))
        p.drawRoundedRect(box, 8.0, 8.0)

        p.setFont(self._font)
        p.setPen(QtGui.QColor(pal["text"]))
        p.drawText(QtCore.QRect(10, 0, self.width() - 28, self.height()),
                   ALIGN_LEFT | ALIGN_VCENTER, self.label_for(self._value))

        cx = self.width() - 14.0
        cy = self.height() / 2.0
        pen = QtGui.QPen(QtGui.QColor(pal["muted"]), 1.3)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        p.setPen(pen)
        p.drawLine(QtCore.QPointF(cx - 3.5, cy - 1.5), QtCore.QPointF(cx, cy + 2.0))
        p.drawLine(QtCore.QPointF(cx, cy + 2.0), QtCore.QPointF(cx + 3.5, cy - 1.5))
        p.end()


class ThinProgressBar(QtWidgets.QWidget):
    """4px 细进度条（零 QSS 自绘）。"""

    def __init__(self, parent=None):
        super(ThinProgressBar, self).__init__(parent)
        self._ratio = 0.0
        self.setFixedHeight(4)

    def set_progress(self, current, total):
        if total and total > 0:
            self._ratio = max(0.0, min(1.0, float(current) / float(total)))
        else:
            self._ratio = 0.0
        self.update()

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(pal["hairline"]))
        p.drawRoundedRect(QtCore.QRectF(0, 0, self.width(), self.height()), 2.0, 2.0)
        if self._ratio > 0.0:
            fw = max(4.0, self.width() * self._ratio)
            p.setBrush(QtGui.QColor(pal["accent"]))
            p.drawRoundedRect(QtCore.QRectF(0, 0, fw, self.height()), 2.0, 2.0)
        p.end()
