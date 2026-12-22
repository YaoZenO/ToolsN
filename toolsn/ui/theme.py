# -*- coding: utf-8 -*-
"""ToolsN 纸感档案色板、字体解析与零 QSS 重解析动态主题状态。

核心性能设计：
  - 严禁在深浅色切换时调用 app.setStyleSheet(...)（Qt 重解析全树 CSS 耗时 40~85 ms，导致标题栏与内容区跨帧脱节）。
  - 所有控件字体在构造期一次性绑定，颜色在 paintEvent 中按全局 _CURRENT_MODE O(1) 读取，整窗同步重绘 <= 5 ms。
"""
from toolsn.paths import IS_MACOS, IS_WINDOWS
from toolsn.ui.qt import ANTIALIAS_FONT, QtGui, font_families

FONT_BODY_WIN = (
    "Microsoft YaHei UI", "Microsoft YaHei", "MiSans",
    "PingFang SC", "Noto Sans SC", "Noto Sans CJK SC", "DejaVu Sans",
)
FONT_BODY_MAC = (
    "PingFang SC", "Hiragino Sans GB", "MiSans",
    "Noto Sans SC", "Source Han Sans SC", "Microsoft YaHei UI",
)
FONT_BODY_LINUX = (
    "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC",
    "WenQuanYi Micro Hei", "WenQuanYi Zen Hei", "DejaVu Sans",
)

FONT_SERIF_WIN = (
    "Source Han Serif SC Heavy", "Source Han Serif SC", "Noto Serif SC",
    "Songti SC", "STSong", u"华文宋体", u"华文中宋", u"宋体", "SimSun",
)
FONT_SERIF_MAC = (
    "Songti SC", "STSong", "Noto Serif SC", "Source Han Serif SC", "PingFang SC",
)
FONT_SERIF_LINUX = (
    "Noto Serif CJK SC", "Noto Serif SC", "Source Han Serif SC",
    "AR PL UMing CN", "DejaVu Serif",
)

PALETTES = {
    "light": {
        "bg": "#F3F1EB",
        "sidebar": "#F3F1EB",
        "card": "#FFFFFF",
        "card_soft": "#FAF8F3",
        "preview": "#FAF8F3",
        "field": "#FFFFFF",
        "field_border": "#DCD6C8",
        "hover": "#EDEAE2",
        "nav_on": "#DFE2EA",
        "nav_hover": "#EDEAE2",
        "border": "#E3DFD5",
        "hairline": "#EBE7DD",
        "text": "#1B1A17",
        "muted": "#67635A",
        "faint": "#938E82",
        "accent": "#1F4FD8",
        "accent_hover": "#3A66E6",
        "accent_press": "#173FB0",
        "accent_soft": "#E9EDFB",
        "select": "#E4E9F8",
        "on_accent": "#FFFFFF",
        "btn": "#FFFFFF",
        "btn_hover": "#F7F5EF",
        "btn_press": "#EFECE3",
        "danger": "#C5443B",
        "danger_soft": "#FDECEC",
        "seg_bg": "#ECE9E1",
        "seg_on": "#FFFFFF",
        "scroll": "#CFC9BA",
        "scroll_hover": "#B3AC9C",
        "hl_bg": "#F5DE9E",
        "hl_fg": "#5A3B00",
        "folder_soft": "#EDF1FF",
        "folder_color": "#3556C9",
        "md_soft": "#E8F4FF",
        "md_color": "#1D6FB8",
        "txt_soft": "#F1EFE9",
        "txt_color": "#6B675E",
        "shadow_rgb": (20, 18, 12),
        "shadow_alphas": (15, 8, 3),
    },
    "dark": {
        "bg": "#171614",
        "sidebar": "#171614",
        "card": "#211F1B",
        "card_soft": "#26231E",
        "preview": "#26231E",
        "field": "#26231E",
        "field_border": "#3E3A32",
        "hover": "#2B2822",
        "nav_on": "#2A3047",
        "nav_hover": "#2B2822",
        "border": "#35322B",
        "hairline": "#302D27",
        "text": "#F4F1EA",
        "muted": "#A8A298",
        "faint": "#7E786E",
        "accent": "#7EA0FF",
        "accent_hover": "#99B5FF",
        "accent_press": "#6A8DF0",
        "accent_soft": "#2A3047",
        "select": "#2B3040",
        "on_accent": "#FFFFFF",
        "btn": "#2B2822",
        "btn_hover": "#35312A",
        "btn_press": "#3F3A31",
        "danger": "#FF6B61",
        "danger_soft": "#3A2222",
        "seg_bg": "#2B2822",
        "seg_on": "#3B362D",
        "scroll": "#4A453B",
        "scroll_hover": "#625B4E",
        "hl_bg": "#6B5200",
        "hl_fg": "#FFE7A3",
        "folder_soft": "#2B3552",
        "folder_color": "#9DB8FF",
        "md_soft": "#1D2A38",
        "md_color": "#8CCBFF",
        "txt_soft": "#2A2822",
        "txt_color": "#B8B2A8",
        "shadow_rgb": (0, 0, 0),
        "shadow_alphas": (68, 36, 14),
    },
}

# 文字角色规格表: (px, bold, display_serif, mono, color_key)
LABEL_SPECS = {
    "HeroTitle": (32, False, True, False, "text"),
    "HeroSub": (13, False, False, False, "muted"),
    "PageTitle": (28, False, True, False, "text"),
    "Wordmark": (26, False, True, False, "text"),
    "PageSub": (12, False, False, False, "muted"),
    "CardTitle": (13, True, False, False, "text"),
    "CardTitleLg": (14, True, False, False, "text"),
    "MetricNum": (14, True, False, False, "text"),
    "BodyText": (12, False, False, False, "text"),
    "Muted": (12, False, False, False, "muted"),
    "SmallMuted": (11, False, False, False, "muted"),
    "TinyMuted": (10.5, False, False, False, "muted"),
    "LocalBadgeText": (11, False, False, False, "muted"),
    "Faint": (11, False, False, False, "faint"),
    "MonoPath": (11, False, False, True, "text"),
}

_CURRENT_MODE = "light"
_RESOLVED_FONTS = None
_FONT_CACHE = {}
_MENU_QSS_CACHE = {}


def get_mode():
    return _CURRENT_MODE


def set_mode(mode):
    global _CURRENT_MODE
    _CURRENT_MODE = "dark" if mode == "dark" else "light"
    return _CURRENT_MODE


def get_palette(mode=None):
    m = _CURRENT_MODE if mode is None else mode
    return PALETTES["dark" if m == "dark" else "light"]


def current_palette():
    return PALETTES[_CURRENT_MODE]


def resolve_fonts():
    """返回 (body_family, display_serif_family)，创建 QApplication 后缓存。"""
    global _RESOLVED_FONTS
    if _RESOLVED_FONTS is not None:
        return _RESOLVED_FONTS
    avail = font_families()
    if IS_MACOS:
        body_cands, serif_cands = FONT_BODY_MAC, FONT_SERIF_MAC
    elif IS_WINDOWS:
        body_cands, serif_cands = FONT_BODY_WIN, FONT_SERIF_WIN
    else:
        body_cands, serif_cands = FONT_BODY_LINUX, FONT_SERIF_LINUX

    body = body_cands[0]
    for name in body_cands:
        if name in avail:
            body = name
            break

    serif = body
    for name in serif_cands:
        if name in avail:
            serif = name
            break

    if avail:
        _RESOLVED_FONTS = (body, serif)
    return (body, serif)


def make_font(px, bold=False, display=False, mono=False):
    """按设计稿像素尺寸构造抗锯齿 QFont（全局缓存复用）。"""
    key = (round(float(px), 2), bool(bold), bool(display), bool(mono))
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    body, serif = resolve_fonts()
    if mono:
        fam = "Consolas" if IS_WINDOWS else "Menlo"
    elif display:
        fam = serif
    else:
        fam = body
    f = QtGui.QFont(fam)
    f.setPixelSize(max(1, int(round(px))))
    f.setStyleStrategy(ANTIALIAS_FONT)
    if display:
        if "Heavy" not in fam and "Bold" not in fam:
            f.setBold(True)
    elif bold:
        f.setBold(True)
    if _RESOLVED_FONTS is not None:
        _FONT_CACHE[key] = f
    return f


def build_static_qss():
    """仅在启动时设置一次的极简静态样式表（严禁写 QWidget { font... } 以免覆盖控件级 setFont）。"""
    return """
    QLineEdit#BareInput {
        background: transparent;
        border: none;
    }
    QListView, QListWidget, QTableView {
        background: transparent;
        border: none;
        outline: 0;
    }
    QScrollBar:vertical {
        background: transparent;
        width: 6px;
        margin: 2px 0;
    }
    QScrollBar::handle:vertical {
        background: rgba(140, 134, 122, 110);
        border-radius: 3px;
        min-height: 28px;
    }
    QScrollBar::handle:vertical:hover {
        background: rgba(140, 134, 122, 175);
    }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical,
    QScrollBar:horizontal {
        background: none;
        height: 0;
    }
    """


def build_menu_qss(mode=None):
    """仅用于弹出菜单实例的局部 QSS（打开菜单时按需挂载，0.1 ms）。"""
    key = "dark" if (mode or _CURRENT_MODE) == "dark" else "light"
    cached = _MENU_QSS_CACHE.get(key)
    if cached is not None:
        return cached
    c = PALETTES[key]
    qss = """
    QMenu {
        background-color: %(card)s;
        border: 1px solid %(border)s;
        border-radius: 10px;
        padding: 4px;
    }
    QMenu::item {
        padding: 6px 18px;
        border-radius: 6px;
        font-size: 12px;
        color: %(text)s;
    }
    QMenu::item:selected {
        background-color: %(nav_hover)s;
    }
    QMenu::separator {
        height: 1px;
        background: %(hairline)s;
        margin: 4px 6px;
    }
    """ % c
    _MENU_QSS_CACHE[key] = qss
    return qss
