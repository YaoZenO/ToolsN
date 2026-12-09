# -*- coding: utf-8 -*-
"""通用 Qt 控件与预渲染 PNG 图标着色缓存（严禁手绘假图标，全部复用 assets/icons 成品）。"""
from yaokit.paths import ICONS_DIR
from yaokit.ui.qt import (
    ALIGN_CENTER, ALIGN_LEFT, ALIGN_VCENTER, COMP_SOURCE_IN, CURSOR_HAND,
    CURSOR_HELP, KEEP_ASPECT, LEFT_BUTTON, SMOOTH_TRANSFORM, QtCore, QtGui,
    QtWidgets, Signal,
)
from yaokit.ui.theme import get_palette, make_font

_PIXMAP_CACHE = {}
_ICON_CACHE = {}
_WORDMARK_CACHE = {}


def tinted_pixmap(name, size, color):
    """加载 assets/icons 下的白字形 PNG 并按主题色着色，返回缓存 QPixmap。"""
    key = (name, int(size), str(color))
    cached = _PIXMAP_CACHE.get(key)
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
        return QtGui.QPixmap()
    pm = QtGui.QPixmap(str(src_path))
    if pm.isNull():
        return QtGui.QPixmap()
    if pm.width() != size or pm.height() != size:
        pm = pm.scaled(size, size, KEEP_ASPECT, SMOOTH_TRANSFORM)
    tinted = QtGui.QPixmap(pm.size())
    tinted.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(tinted)
    painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)
    painter.drawPixmap(0, 0, pm)
    painter.setCompositionMode(COMP_SOURCE_IN)
    painter.fillRect(tinted.rect(), QtGui.QColor(color))
    painter.end()
    _PIXMAP_CACHE[key] = tinted
    return tinted


def tinted_icon(name, size, color):
    """返回着色后的缓存 QIcon。"""
    key = (name, int(size), str(color))
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    pm = tinted_pixmap(name, size, color)
    icon = QtGui.QIcon(pm) if not pm.isNull() else QtGui.QIcon()
    _ICON_CACHE[key] = icon
    return icon


def wordmark_pixmap(mode, target_width=168):
    """读取侧栏手写签名 PNG，裁除不对称透明留白后居中缩放到 target_width（对齐旧版 _wordmark_photo）。"""
    variant = "dark" if mode == "dark" else "light"
    key = (variant, int(target_width))
    cached = _WORDMARK_CACHE.get(key)
    if cached is not None:
        return cached
    path = ICONS_DIR / ("wordmark-%s.png" % variant)
    if not path.is_file():
        return None
    img = QtGui.QImage(str(path)).convertToFormat(QtGui.QImage.Format_ARGB32)
    if img.isNull():
        return None
    w, h = img.width(), img.height()
    min_x, min_y, max_x, max_y = w, h, -1, -1
    for y in range(h):
        for x in range(w):
            if QtGui.qAlpha(img.pixel(x, y)) > 8:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if max_x >= min_x and max_y >= min_y:
        cropped = img.copy(min_x, min_y, max_x - min_x + 1, max_y - min_y + 1)
    else:
        cropped = img
    pad = 6
    inner_w = max(1, int(target_width) - pad * 2)
    scaled_inner = QtGui.QPixmap.fromImage(cropped).scaledToWidth(inner_w, SMOOTH_TRANSFORM)
    canvas = QtGui.QPixmap(inner_w + pad * 2, scaled_inner.height() + pad * 2)
    canvas.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(canvas)
    p.drawPixmap(pad, pad, scaled_inner)
    p.end()
    _WORDMARK_CACHE[key] = canvas
    return canvas


class Card(QtWidgets.QFrame):
    """16px 圆角卡片容器：自绘 1px 描边与底部 3px 软阴影（不触发子控件离屏栅格化，保持 ClearType 锐利度）。"""

    SHADOW_DROP = 3

    def __init__(self, parent=None, mode="light", radius=16, shadow=True, fill_key="card"):
        super(Card, self).__init__(parent)
        self._mode = mode
        self._radius = radius
        self._shadow = bool(shadow)
        self._fill_key = fill_key
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground, False)

    def apply_mode(self, mode):
        self._mode = "dark" if mode == "dark" else "light"
        self.update()

    def paintEvent(self, event):
        pal = get_palette(self._mode)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        drop = self.SHADOW_DROP if self._shadow else 0
        box = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0 - drop)
        if drop:
            r, g, b = pal["shadow_rgb"]
            p.setPen(QtCore.Qt.NoPen)
            for idx, alpha in enumerate(pal["shadow_alphas"], 1):
                srect = box.translated(0.0, float(idx))
                p.setBrush(QtGui.QColor(r, g, b, alpha))
                p.drawRoundedRect(srect, self._radius, self._radius)
        p.setBrush(QtGui.QColor(pal[self._fill_key]))
        p.setPen(QtGui.QPen(QtGui.QColor(pal["border"]), 1.0))
        p.drawRoundedRect(box, self._radius, self._radius)
        p.end()


class NavButton(QtWidgets.QPushButton):
    """侧栏导航按钮：17px 图标落 x=13，12px 文字落 x=40，高度 38px，圆角 9px。"""

    def __init__(self, label, icon_name, parent=None):
        super(NavButton, self).__init__(label, parent)
        self._icon_name = icon_name
        self._active = False
        self._hovered = False
        self._mode = "light"
        self.setFixedHeight(38)
        self.setCursor(CURSOR_HAND)
        self.setMouseTracking(True)

    def set_active(self, active):
        active = bool(active)
        if self._active != active:
            self._active = active
            self.update()

    def apply_mode(self, mode):
        self._mode = "dark" if mode == "dark" else "light"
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
        pal = get_palette(self._mode)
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
        p.drawText(
            QtCore.QRect(40, 0, max(20, self.width() - 48), self.height()),
            ALIGN_LEFT | ALIGN_VCENTER,
            self.text(),
        )
        p.end()


class InfoHint(QtWidgets.QLabel):
    """标题旁 14px 圆圈 i 说明图标，悬停变深并弹出卡片式说明气泡。"""

    def __init__(self, tip_text, parent=None):
        super(InfoHint, self).__init__(parent)
        self._tip = tip_text
        self._mode = "light"
        self._hovered = False
        self.setFixedSize(18, 18)
        self.setAlignment(ALIGN_CENTER)
        self.setCursor(CURSOR_HELP)
        self.setToolTip(tip_text)
        self._refresh()

    def apply_mode(self, mode):
        self._mode = "dark" if mode == "dark" else "light"
        self._refresh()

    def _refresh(self):
        pal = get_palette(self._mode)
        color = pal["muted"] if self._hovered else pal["faint"]
        self.setPixmap(tinted_pixmap("info", 14, color))

    def enterEvent(self, event):
        self._hovered = True
        self._refresh()
        QtWidgets.QToolTip.showText(
            self.mapToGlobal(QtCore.QPoint(0, self.height() + 4)), self._tip, self)
        super(InfoHint, self).enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._refresh()
        super(InfoHint, self).leaveEvent(event)


class RecentChip(QtWidgets.QWidget):
    """最近搜索小胶囊（高度 28px，圆角 8px，右侧独立 × 删除热区）。"""

    clicked = Signal(str)
    deleted = Signal(str)
    X_ZONE = 18

    def __init__(self, text, mode="light", parent=None):
        super(RecentChip, self).__init__(parent)
        self._text = text
        self._mode = mode
        self._hovered = False
        self._hover_x = False
        self._font = make_font(11)
        fm = QtGui.QFontMetrics(self._font)
        w = 9 * 2 + fm.horizontalAdvance(text) + 13
        self.setFixedSize(w, 28)
        self.setCursor(CURSOR_HAND)
        self.setMouseTracking(True)

    def apply_mode(self, mode):
        self._mode = "dark" if mode == "dark" else "light"
        self.update()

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

    def mouseReleaseEvent(self, event):
        if event.button() == LEFT_BUTTON:
            pos_x = event.position().x() if hasattr(event, "position") else event.x()
            if pos_x >= (self.width() - self.X_ZONE):
                self.deleted.emit(self._text)
            else:
                self.clicked.emit(self._text)
        super(RecentChip, self).mouseReleaseEvent(event)

    def paintEvent(self, event):
        pal = get_palette(self._mode)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        box = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        border_c = pal["accent"] if self._hovered else pal["border"]
        p.setBrush(QtGui.QColor(pal["card"]))
        p.setPen(QtGui.QPen(QtGui.QColor(border_c), 1.0))
        p.drawRoundedRect(box, 8.0, 8.0)

        p.setFont(self._font)
        p.setPen(QtGui.QColor(pal["text"]))
        p.drawText(
            QtCore.QRect(9, 0, self.width() - 9 - self.X_ZONE, self.height()),
            ALIGN_LEFT | ALIGN_VCENTER,
            self._text,
        )
        x_color = pal["danger"] if self._hover_x else pal["faint"]
        p.setFont(make_font(12))
        p.setPen(QtGui.QColor(x_color))
        p.drawText(
            QtCore.QRect(self.width() - self.X_ZONE, -1, self.X_ZONE - 3, self.height()),
            ALIGN_CENTER,
            u"\u00d7",
        )
        p.end()


class SegmentedControl(QtWidgets.QWidget):
    """同心圆角分段开关（外圈 10px / 内滑块 7px，带 90ms 平滑滑动动画）。"""

    changed = Signal(str)

    def __init__(self, options, initial=None, height=28, padx=14, font_px=11.5,
                 icons=None, border=False, parent=None):
        super(SegmentedControl, self).__init__(parent)
        self._options = list(options)
        self._icons = dict(icons or {})
        self._height = int(height)
        self._border = bool(border)
        self._mode = "light"
        self._font = make_font(font_px)
        self._value = initial if initial is not None else self._options[0][0]

        if self._icons:
            self._seg_w = self._height + 2
        else:
            fm = QtGui.QFontMetrics(self._font)
            widest = max(fm.horizontalAdvance(lbl) for _, lbl in self._options)
            self._seg_w = widest + int(padx) * 2
        total_w = self._seg_w * len(self._options) + 4
        self.setFixedSize(total_w, self._height)
        self.setCursor(CURSOR_HAND)

        self._pill_x = float(self._target_x(self._value))
        self._anim = QtCore.QVariantAnimation(self)
        self._anim.setDuration(90)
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
        self._mode = "dark" if mode == "dark" else "light"
        self.update()

    def set_value(self, key, emit=False, animate=False):
        valid = any(k == key for k, _ in self._options)
        if not valid:
            return
        self._value = key
        tx = float(self._target_x(key))
        self._anim.stop()
        if animate and abs(tx - self._pill_x) > 0.5:
            self._anim.setStartValue(self._pill_x)
            self._anim.setEndValue(tx)
            self._anim.start()
        else:
            self._pill_x = tx
            self.update()
        if emit:
            self.changed.emit(key)

    def mouseReleaseEvent(self, event):
        if event.button() == LEFT_BUTTON and self.isEnabled():
            pos_x = event.position().x() if hasattr(event, "position") else event.x()
            idx = max(0, min(len(self._options) - 1, int((pos_x - 2) // max(1, self._seg_w))))
            key = self._options[idx][0]
            if key != self._value:
                self.set_value(key, emit=True, animate=True)
        super(SegmentedControl, self).mouseReleaseEvent(event)

    def paintEvent(self, event):
        pal = get_palette(self._mode)
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)

        outer = QtCore.QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setBrush(QtGui.QColor(pal["seg_bg"]))
        if self._border:
            p.setPen(QtGui.QPen(QtGui.QColor(pal["border"]), 1.0))
        else:
            p.setPen(QtCore.Qt.NoPen)
        p.drawRoundedRect(outer, 10.0, 10.0)

        # 选中滑块
        pill = QtCore.QRectF(self._pill_x, 2.0, self._seg_w - 2.0, self._height - 4.0)
        if self._mode == "light":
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
                if active:
                    fg = pal["accent"] if self._mode == "light" else pal["text"]
                else:
                    fg = pal["muted"]
                pm = tinted_pixmap(icon_name, 14, fg)
                if not pm.isNull():
                    p.drawPixmap(cell.center().x() - 6, cell.center().y() - 6, pm)
            else:
                fg = pal["text"] if active else pal["muted"]
                p.setFont(self._font)
                p.setPen(QtGui.QColor(fg))
                p.drawText(cell, ALIGN_CENTER, label)
        p.end()
