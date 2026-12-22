# -*- coding: utf-8 -*-
"""预渲染 PNG 图标着色缓存与手写签名双态预热（严禁手绘假图标，全部复用 assets/icons 成品）。"""
from toolsn.paths import ICONS_DIR
from toolsn.ui.qt import COMP_SOURCE_IN, KEEP_ASPECT, SMOOTH_TRANSFORM, QtCore, QtGui
from toolsn.ui.theme import get_palette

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
    key = (name, int(size), str(color))
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    pm = tinted_pixmap(name, size, color)
    icon = QtGui.QIcon(pm) if not pm.isNull() else QtGui.QIcon()
    _ICON_CACHE[key] = icon
    return icon


def wordmark_pixmap(mode, target_width=168):
    """读取侧栏手写签名 PNG，快速裁除透明留白后居中缩放到 target_width。

    当前侧栏左上角已改用纯文字 APP_NAME（见 ui/window.py），本函数与
    assets/icons/wordmark-*.png 一并保留：重新设计签名后把 window.py 里
    的文字标签换回 setPixmap(wordmark_pixmap(...)) 即可恢复。
    """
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
    for y in range(0, h, 2):
        for x in range(0, w, 2):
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
        min_x = max(0, min_x - 1)
        min_y = max(0, min_y - 1)
        max_x = min(w - 1, max_x + 1)
        max_y = min(h - 1, max_y + 1)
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


def prewarm_theme_assets():
    """启动后空闲预热浅/深两套高频图标，确保首次点击切换 0 冷启动延迟。

    侧栏字标已改纯文字，不再预热签名 PNG（那两张图当前不参与渲染）。
    """
    for m in ("light", "dark"):
        pal = get_palette(m)
        for name, sz in (("search", 18), ("search", 17), ("display", 17),
                         ("settings", 17), ("settings", 15), ("lock", 12),
                         ("sun", 14), ("moon", 14), ("plus", 15), ("dots", 15),
                         ("folder", 14), ("folder", 15), ("folder", 16),
                         ("info", 14), ("x-glass", 12)):
            tinted_pixmap(name, sz, pal["muted"])
        tinted_pixmap("sun", 14, pal["accent"])
        tinted_pixmap("moon", 14, pal["text"])
        tinted_pixmap("folder", 15, pal["folder_color"])
        tinted_pixmap("info", 14, pal["faint"])
