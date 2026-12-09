# -*- coding: utf-8 -*-
"""通用 Qt 控件库（全量 QPainter 直绘，换肤零 QSS 重解析）。"""
from yaokit.ui.icons import prewarm_theme_assets, tinted_icon, tinted_pixmap, wordmark_pixmap
from yaokit.ui.qt import (
    ALIGN_CENTER, ALIGN_LEFT, ALIGN_VCENTER, CURSOR_HAND, CURSOR_HELP,
    LEFT_BUTTON, QtCore, QtGui, QtWidgets, Signal,
)
from yaokit.ui.theme import LABEL_SPECS, current_palette, get_mode, make_font


class ThemedLabel(QtWidgets.QLabel):
    """零 QSS 文字标签：构造期绑定字体，绘制期按当前主题 O(1) 懒同步文字颜色。"""

    def __init__(self, text="", spec="BodyText", parent=None):
        super(ThemedLabel, self).__init__(text, parent)
        px, bold, disp, mono, color_key = LABEL_SPECS.get(spec, LABEL_SPECS["BodyText"])
        self._color_key = color_key
        self._applied_mode = None
        self.setFont(make_font(px, bold=bold, display=disp, mono=mono))

    def paintEvent(self, event):
        m = get_mode()
        if self._applied_mode != m:
            self._applied_mode = m
            pal = self.palette()
            pal.setColor(QtGui.QPalette.WindowText, QtGui.QColor(current_palette()[self._color_key]))
            self.setPalette(pal)
        super(ThemedLabel, self).paintEvent(event)


class PillLabel(QtWidgets.QWidget):
    """零 QSS 小胶囊标签（kind='meta' 元信息胶囊 / kind='kbd' 键帽）。"""

    def __init__(self, text="", kind="meta", parent=None):
        super(PillLabel, self).__init__(parent)
        self._text = text
        self._kind = kind
        self._font = make_font(10.0 if kind == "kbd" else 10.5)
        self._padx = 6 if kind == "kbd" else 7
        self.setFixedHeight(20 if kind == "kbd" else 19)
        self._sync_width()

    def setText(self, text):
        self._text = text
        self._sync_width()
        self.update()

    def text(self):
        return self._text

    def _sync_width(self):
        fm = QtGui.QFontMetrics(self._font)
        self.setFixedWidth(max(20, fm.horizontalAdvance(self._text) + self._padx * 2 + 2))

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        box = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        rad = 6.0 if self._kind == "kbd" else 9.0
        fill = pal["preview"] if self._kind == "kbd" else pal["card"]
        p.setBrush(QtGui.QColor(fill))
        p.setPen(QtGui.QPen(QtGui.QColor(pal["border"]), 1.0))
        p.drawRoundedRect(box, rad, rad)
        p.setFont(self._font)
        p.setPen(QtGui.QColor(pal["muted"]))
        p.drawText(self.rect(), ALIGN_CENTER, self._text)
        p.end()


class ThemedBox(QtWidgets.QFrame):
    """零 QSS 容器色块（root / sidebar / badge / path / preview）。"""

    def __init__(self, kind="root", parent=None):
        super(ThemedBox, self).__init__(parent)
        self._kind = kind

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        w, h = self.width(), self.height()
        k = self._kind
        if k == "root":
            p.fillRect(0, 0, w, h, QtGui.QColor(pal["bg"]))
        elif k == "sidebar":
            p.fillRect(0, 0, w, h, QtGui.QColor(pal["sidebar"]))
            p.fillRect(w - 1, 0, 1, h, QtGui.QColor(pal["hairline"]))
        elif k == "badge":
            p.setRenderHint(QtGui.QPainter.Antialiasing, True)
            p.setBrush(QtGui.QColor(pal["card"]))
            p.setPen(QtGui.QPen(QtGui.QColor(pal["border"]), 1.0))
            p.drawRoundedRect(QtCore.QRectF(0.5, 0.5, w - 1.0, h - 1.0), 13.0, 13.0)
        elif k == "path":
            p.setRenderHint(QtGui.QPainter.Antialiasing, True)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(pal["preview"]))
            p.drawRoundedRect(QtCore.QRectF(0.0, 0.0, w, h), 9.0, 9.0)
        elif k == "preview":
            p.setRenderHint(QtGui.QPainter.Antialiasing, True)
            path = QtGui.QPainterPath()
            r = 15.0
            path.moveTo(0, 0)
            path.lineTo(w, 0)
            path.lineTo(w, h - r)
            path.quadTo(w, h, w - r, h)
            path.lineTo(r, h)
            path.quadTo(0, h, 0, h - r)
            path.closeSubpath()
            p.fillPath(path, QtGui.QColor(pal["preview"]))
            p.fillRect(0, 0, w, 1, QtGui.QColor(pal["hairline"]))
        p.end()


class Card(QtWidgets.QFrame):
    """16px 圆角卡片容器：自绘 1px 描边与底部 3px 软阴影。"""

    SHADOW_DROP = 3

    def __init__(self, parent=None, radius=16, shadow=True, fill_key="card"):
        super(Card, self).__init__(parent)
        self._radius = radius
        self._shadow = bool(shadow)
        self._fill_key = fill_key

    def apply_mode(self, mode):
        self.update()

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        drop = self.SHADOW_DROP if self._shadow else 0
        box = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0 - drop)
        if drop:
            r, g, b = pal["shadow_rgb"]
            p.setPen(QtCore.Qt.NoPen)
            for idx, alpha in enumerate(pal["shadow_alphas"], 1):
                p.setBrush(QtGui.QColor(r, g, b, alpha))
                p.drawRoundedRect(box.translated(0.0, float(idx)), self._radius, self._radius)
        p.setBrush(QtGui.QColor(pal[self._fill_key]))
        p.setPen(QtGui.QPen(QtGui.QColor(pal["border"]), 1.0))
        p.drawRoundedRect(box, self._radius, self._radius)
        p.end()


class ActionButton(QtWidgets.QPushButton):
    """零 QSS 通用圆角按钮（支持 secondary / danger / primary_sm / ghost_sm / ghost_row / ghost_tiny / example / icon）。"""

    SPECS = {
        "secondary": (34, 10.0, 11.5, 14),
        "danger": (34, 10.0, 11.5, 14),
        "primary_sm": (30, 9.0, 11.0, 12),
        "ghost_sm": (30, 8.0, 11.0, 10),
        "ghost_row": (26, 7.0, 11.0, 10),
        "ghost_tiny": (24, 5.0, 10.5, 6),
        "example": (22, 5.0, 11.0, 5),
        "icon28": (28, 8.0, 11.0, 0),
        "icon34": (34, 9.0, 11.0, 0),
        "clear24": (24, 12.0, 11.0, 0),
    }

    def __init__(self, text="", kind="secondary", icon_name=None, icon_size=15, parent=None):
        super(ActionButton, self).__init__(text, parent)
        self._kind = kind
        self._icon_name = icon_name
        self._icon_size = int(icon_size)
        self._hovered = False
        h, rad, fpx, padx = self.SPECS[kind]
        self._radius = rad
        self._padx = padx
        self._font = make_font(fpx)
        self.setFont(self._font)
        self.setCursor(CURSOR_HAND)
        self.setMouseTracking(True)
        if kind in ("icon28", "icon34", "clear24"):
            self.setFixedSize(h, h)
        else:
            self.setFixedHeight(h)

    def sizeHint(self):
        if self._kind in ("icon28", "icon34", "clear24"):
            return QtCore.QSize(self.width(), self.height())
        fm = QtGui.QFontMetrics(self._font)
        tw = fm.horizontalAdvance(self.text()) if self.text() else 0
        iw = (self._icon_size + 7) if (self._icon_name and self.text()) else self._icon_size if self._icon_name else 0
        return QtCore.QSize(tw + iw + self._padx * 2, self.height())

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super(ActionButton, self).enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super(ActionButton, self).leaveEvent(event)

    def paintEvent(self, event):
        pal = current_palette()
        k = self._kind
        hov = self._hovered and self.isEnabled()
        fill, border, fg = None, None, pal["text"]

        if k == "secondary":
            fill = pal["btn_hover"] if hov else pal["btn"]
            border = pal["border"]
            fg = pal["text"]
        elif k == "danger":
            fill = pal["danger"] if hov else pal["btn"]
            border = pal["danger"]
            fg = pal["on_accent"] if hov else pal["danger"]
        elif k == "primary_sm":
            fill = pal["accent_hover"] if hov else pal["accent"]
            fg = pal["on_accent"]
        elif k in ("ghost_sm", "ghost_row", "ghost_tiny"):
            fill = pal["nav_hover"] if hov else None
            fg = pal["text"] if hov else pal["muted"]
        elif k == "example":
            fill = pal["accent_soft"] if hov else None
            fg = pal["accent"]
        else:
            fill = pal["nav_hover"] if hov else None
            fg = pal["text"] if hov else pal["muted"]

        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        if not self.isEnabled():
            p.setOpacity(0.5)
        box = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        if fill or border:
            p.setBrush(QtGui.QColor(fill) if fill else QtCore.Qt.NoBrush)
            p.setPen(QtGui.QPen(QtGui.QColor(border), 1.0) if border else QtCore.Qt.NoPen)
            p.drawRoundedRect(box, self._radius, self._radius)

        txt = self.text()
        if self._icon_name and txt:
            fm = QtGui.QFontMetrics(self._font)
            tw = fm.horizontalAdvance(txt)
            total = self._icon_size + 7 + tw
            sx = (self.width() - total) // 2
            pm = tinted_pixmap(self._icon_name, self._icon_size, fg)
            if not pm.isNull():
                p.drawPixmap(sx, (self.height() - self._icon_size) // 2, pm)
            p.setFont(self._font)
            p.setPen(QtGui.QColor(fg))
            p.drawText(QtCore.QRect(sx + self._icon_size + 7, 0, tw + 4, self.height()),
                       ALIGN_LEFT | ALIGN_VCENTER, txt)
        elif self._icon_name:
            pm = tinted_pixmap(self._icon_name, self._icon_size, fg)
            if not pm.isNull():
                p.drawPixmap((self.width() - self._icon_size) // 2,
                             (self.height() - self._icon_size) // 2, pm)
        elif txt:
            p.setFont(self._font)
            p.setPen(QtGui.QColor(fg))
            p.drawText(self.rect(), ALIGN_CENTER, txt)
        p.end()


class NavButton(QtWidgets.QPushButton):
    """侧栏导航按钮：17px 图标落 x=13，12px 文字落 x=40，高度 38px，圆角 9px。"""

    def __init__(self, label, icon_name, parent=None):
        super(NavButton, self).__init__(label, parent)
        self._icon_name = icon_name
        self._active = False
        self._hovered = False
        self.setFixedHeight(38)
        self.setCursor(CURSOR_HAND)
        self.setMouseTracking(True)

    def set_active(self, active):
        active = bool(active)
        if self._active != active:
            self._active = active
            self.update()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super(NavButton, self).enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super(NavButton, self).leaveEvent(event)

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        rect = QtCore.QRectF(0, 0, self.width(), self.height())
        if self._active:
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(pal["nav_on"]))
            p.drawRoundedRect(rect, 9.0, 9.0)
            fg = pal["accent"]
        elif self._hovered:
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(pal["nav_hover"]))
            p.drawRoundedRect(rect, 9.0, 9.0)
            fg = pal["text"]
        else:
            fg = pal["muted"]

        pm = tinted_pixmap(self._icon_name, 17, fg)
        if not pm.isNull():
            p.drawPixmap(13, (self.height() - 17) // 2, pm)

        p.setFont(make_font(12, bold=self._active))
        p.setPen(QtGui.QColor(fg))
        p.drawText(QtCore.QRect(40, 0, max(20, self.width() - 48), self.height()),
                   ALIGN_LEFT | ALIGN_VCENTER, self.text())
        p.end()


class InfoHint(QtWidgets.QWidget):
    """标题旁 14px 圆圈 i 说明图标，直绘着色，悬停即刻弹出说明。"""

    def __init__(self, tip_text, parent=None):
        super(InfoHint, self).__init__(parent)
        self._tip = tip_text
        self._hovered = False
        self.setFixedSize(18, 18)
        self.setCursor(CURSOR_HELP)
        self.setToolTip(tip_text)

    def apply_mode(self, mode):
        self.update()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        QtWidgets.QToolTip.showText(
            self.mapToGlobal(QtCore.QPoint(0, self.height() + 4)), self._tip, self)
        super(InfoHint, self).enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super(InfoHint, self).leaveEvent(event)

    def paintEvent(self, event):
        pal = current_palette()
        color = pal["muted"] if self._hovered else pal["faint"]
        pm = tinted_pixmap("info", 14, color)
        if not pm.isNull():
            p = QtGui.QPainter(self)
            p.drawPixmap(2, 2, pm)
            p.end()


class RecentChip(QtWidgets.QWidget):
    """最近搜索小胶囊（高度 28px，圆角 8px，右侧独立 × 删除热区）。"""

    clicked = Signal(str)
    deleted = Signal(str)
    X_ZONE = 18

    def __init__(self, text, parent=None):
        super(RecentChip, self).__init__(parent)
        self._text = text
        self._hovered = False
        self._hover_x = False
        self._font = make_font(11)
        fm = QtGui.QFontMetrics(self._font)
        self.setFixedSize(9 * 2 + fm.horizontalAdvance(text) + 13, 28)
        self.setCursor(CURSOR_HAND)
        self.setMouseTracking(True)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super(RecentChip, self).enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._hover_x = False
        self.update()
        super(RecentChip, self).leaveEvent(event)

    def mouseMoveEvent(self, event):
        pos_x = event.position().x() if hasattr(event, "position") else event.x()
        hx = pos_x >= (self.width() - self.X_ZONE)
        if hx != self._hover_x:
            self._hover_x = hx
            self.update()
        super(RecentChip, self).mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == LEFT_BUTTON:
            pos_x = event.position().x() if hasattr(event, "position") else event.x()
            if pos_x >= (self.width() - self.X_ZONE):
                self.deleted.emit(self._text)
            else:
                self.clicked.emit(self._text)
            event.accept()
            return
        super(RecentChip, self).mousePressEvent(event)

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        box = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setBrush(QtGui.QColor(pal["card"]))
        p.setPen(QtGui.QPen(QtGui.QColor(pal["accent"] if self._hovered else pal["border"]), 1.0))
        p.drawRoundedRect(box, 8.0, 8.0)

        p.setFont(self._font)
        p.setPen(QtGui.QColor(pal["text"]))
        p.drawText(QtCore.QRect(9, 0, self.width() - 9 - self.X_ZONE, self.height()),
                   ALIGN_LEFT | ALIGN_VCENTER, self._text)
        p.setFont(make_font(12))
        p.setPen(QtGui.QColor(pal["danger"] if self._hover_x else pal["faint"]))
        p.drawText(QtCore.QRect(self.width() - self.X_ZONE, -1, self.X_ZONE - 3, self.height()),
                   ALIGN_CENTER, u"\u00d7")
        p.end()


class SegmentedControl(QtWidgets.QWidget):
    """同心圆角分段开关（鼠标按下即刻响应，消除抬起延迟）。"""

    changed = Signal(str)

    def __init__(self, options, initial=None, height=28, padx=14, font_px=11.5,
                 icons=None, border=False, instant=False, parent=None):
        super(SegmentedControl, self).__init__(parent)
        self._options = list(options)
        self._icons = dict(icons or {})
        self._height = int(height)
        self._border = bool(border)
        self._instant = bool(instant)
        self._font = make_font(font_px)
        self._value = initial if initial is not None else self._options[0][0]

        if self._icons:
            self._seg_w = self._height + 2
        else:
            fm = QtGui.QFontMetrics(self._font)
            widest = max(fm.horizontalAdvance(lbl) for _, lbl in self._options)
            self._seg_w = widest + int(padx) * 2
        self.setFixedSize(self._seg_w * len(self._options) + 4, self._height)
        self.setCursor(CURSOR_HAND)

        self._pill_x = float(self._target_x(self._value))
        self._anim = QtCore.QVariantAnimation(self)
        self._anim.setDuration(75)
        self._anim.valueChanged.connect(self._on_anim)

    @property
    def value(self):
        return self._value

    def _index_of(self, key):
        for i, (k, _) in enumerate(self._options):
            if k == key:
                return i
        return 0

    def _target_x(self, key):
        return 3 + self._index_of(key) * self._seg_w

    def _on_anim(self, val):
        self._pill_x = float(val)
        self.update()

    def apply_mode(self, mode):
        self.update()

    def set_value(self, key, emit=False, animate=False):
        if not any(k == key for k, _ in self._options):
            return
        self._value = key
        tx = float(self._target_x(key))
        self._anim.stop()
        if animate and not self._instant and abs(tx - self._pill_x) > 0.5:
            self._anim.setStartValue(self._pill_x)
            self._anim.setEndValue(tx)
            self._anim.start()
        else:
            self._pill_x = tx
            self.update()
        if emit:
            self.changed.emit(key)

    def mousePressEvent(self, event):
        if event.button() == LEFT_BUTTON and self.isEnabled():
            pos_x = event.position().x() if hasattr(event, "position") else event.x()
            idx = max(0, min(len(self._options) - 1, int((pos_x - 2) // max(1, self._seg_w))))
            key = self._options[idx][0]
            if key != self._value:
                self.set_value(key, emit=True, animate=not self._instant)
            event.accept()
            return
        super(SegmentedControl, self).mousePressEvent(event)

    def paintEvent(self, event):
        mode = get_mode()
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)

        outer = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setBrush(QtGui.QColor(pal["seg_bg"]))
        p.setPen(QtGui.QPen(QtGui.QColor(pal["border"]), 1.0) if self._border else QtCore.Qt.NoPen)
        p.drawRoundedRect(outer, 10.0, 10.0)

        pill = QtCore.QRectF(self._pill_x, 2.0, self._seg_w - 2.0, self._height - 4.0)
        if mode == "light":
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(0, 0, 0, 16))
            p.drawRoundedRect(pill.translated(0.0, 1.0), 7.0, 7.0)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(pal["seg_on"]))
        p.drawRoundedRect(pill, 7.0, 7.0)

        for idx, (key, label) in enumerate(self._options):
            cell = QtCore.QRect(2 + idx * self._seg_w, 0, self._seg_w, self._height)
            active = (key == self._value)
            icon_name = self._icons.get(key)
            if icon_name:
                fg = (pal["accent"] if mode == "light" else pal["text"]) if active else pal["muted"]
                pm = tinted_pixmap(icon_name, 14, fg)
                if not pm.isNull():
                    p.drawPixmap(cell.center().x() - 6, cell.center().y() - 6, pm)
            else:
                p.setFont(self._font)
                p.setPen(QtGui.QColor(pal["text"] if active else pal["muted"]))
                p.drawText(cell, ALIGN_CENTER, label)
        p.end()
