# -*- coding: utf-8 -*-
"""YaoKit 纸感档案色板、跨平台衬线/无衬线字体解析与统一 QSS 生成器。"""
from yaokit.paths import IS_MACOS, IS_WINDOWS
from yaokit.ui.qt import ANTIALIAS_FONT, QtGui, font_families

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

_QSS_CACHE = {}
_RESOLVED_FONTS = None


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
    """按设计稿像素尺寸构造抗锯齿 QFont。"""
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
        # Source Han Serif SC Heavy 自带浓墨重度，不再叠加合成粗体以免笔画糊连
        if "Heavy" not in fam and "Bold" not in fam:
            f.setBold(True)
    elif bold:
        f.setBold(True)
    return f


def get_palette(mode):
    return PALETTES["dark" if mode == "dark" else "light"]


def build_qss(mode):
    key = "dark" if mode == "dark" else "light"
    cached = _QSS_CACHE.get(key)
    if cached is not None:
        return cached
    body_fam, serif_fam = resolve_fonts()
    c = dict(PALETTES[key])
    c["font_body"] = body_fam
    c["font_serif"] = serif_fam
    c["serif_weight"] = "normal" if "Heavy" in serif_fam else "600"
    qss = """
    QWidget {
        font-family: "%(font_body)s", "Microsoft YaHei UI", "PingFang SC", sans-serif;
        font-size: 12px;
        color: %(text)s;
    }
    QMainWindow, QWidget#RootFrame {
        background-color: %(bg)s;
    }
    QToolTip {
        background-color: %(card)s;
        color: %(muted)s;
        border: 1px solid %(border)s;
        border-radius: 8px;
        padding: 8px 10px;
        font-size: 11px;
    }
    QWidget#Sidebar {
        background-color: %(sidebar)s;
        border-right: 1px solid %(hairline)s;
    }
    QFrame#LocalBadge {
        background-color: %(card)s;
        border: 1px solid %(border)s;
        border-radius: 13px;
    }
    QLabel#LocalBadgeText {
        background: transparent;
        color: %(muted)s;
        font-size: 11px;
    }
    QFrame#PathRow {
        background-color: %(preview)s;
        border: none;
        border-radius: 9px;
    }
    QFrame#PreviewBox {
        background-color: %(preview)s;
        border-top: 1px solid %(hairline)s;
        border-bottom-left-radius: 15px;
        border-bottom-right-radius: 15px;
    }
    QLineEdit#BareInput {
        background: transparent;
        border: none;
        font-size: 13px;
        color: %(text)s;
        selection-background-color: %(accent)s;
        selection-color: %(on_accent)s;
    }
    QLabel#KbdHint {
        background-color: %(preview)s;
        border: 1px solid %(border)s;
        border-radius: 6px;
        color: %(muted)s;
        font-size: 10px;
        padding: 2px 6px;
    }
    QLabel#MetaPill {
        background-color: %(card)s;
        border: 1px solid %(border)s;
        border-radius: 9px;
        color: %(muted)s;
        font-size: 10.5px;
        padding: 0px 7px;
    }
    QLabel#HeroTitle {
        font-family: "%(font_serif)s", "Source Han Serif SC", "Noto Serif SC", serif;
        font-size: 32px;
        font-weight: %(serif_weight)s;
        color: %(text)s;
        background: transparent;
    }
    QLabel#HeroSub {
        font-size: 13px;
        color: %(muted)s;
        background: transparent;
    }
    QLabel#PageTitle {
        font-family: "%(font_serif)s", "Source Han Serif SC", "Noto Serif SC", serif;
        font-size: 28px;
        font-weight: %(serif_weight)s;
        color: %(text)s;
        background: transparent;
    }
    QLabel#PageSub {
        font-size: 12px;
        color: %(muted)s;
        background: transparent;
    }
    QLabel#CardTitle {
        font-size: 13px;
        font-weight: 600;
        color: %(text)s;
        background: transparent;
    }
    QLabel#CardTitleLg {
        font-size: 14px;
        font-weight: 600;
        color: %(text)s;
        background: transparent;
    }
    QLabel#MetricNum {
        font-size: 14px;
        font-weight: 600;
        color: %(text)s;
        background: transparent;
    }
    QLabel#BodyText {
        font-size: 12px;
        color: %(text)s;
        background: transparent;
    }
    QLabel#Muted {
        color: %(muted)s;
        font-size: 12px;
        background: transparent;
    }
    QLabel#SmallMuted {
        color: %(muted)s;
        font-size: 11px;
        background: transparent;
    }
    QLabel#TinyMuted {
        color: %(muted)s;
        font-size: 10.5px;
        background: transparent;
    }
    QLabel#Faint {
        color: %(faint)s;
        font-size: 11px;
        background: transparent;
    }
    QLabel#MonoPath {
        font-family: "Consolas", "SFMono-Regular", "Liberation Mono", monospace;
        font-size: 11px;
        color: %(text)s;
        background: transparent;
    }
    QPushButton#IconBtn28 {
        background: transparent;
        border: none;
        border-radius: 8px;
        min-width: 28px;
        max-width: 28px;
        min-height: 28px;
        max-height: 28px;
    }
    QPushButton#IconBtn28:hover {
        background-color: %(nav_hover)s;
    }
    QPushButton#IconBtn34 {
        background: transparent;
        border: none;
        border-radius: 9px;
        min-width: 34px;
        max-width: 34px;
        min-height: 34px;
        max-height: 34px;
    }
    QPushButton#IconBtn34:hover {
        background-color: %(nav_hover)s;
    }
    QPushButton#ClearInputBtn {
        background: transparent;
        border: none;
        border-radius: 12px;
        min-width: 24px;
        max-width: 24px;
        min-height: 24px;
        max-height: 24px;
    }
    QPushButton#ClearInputBtn:hover {
        background-color: %(nav_hover)s;
    }
    QPushButton#ExampleBtn {
        background: transparent;
        border: none;
        border-radius: 5px;
        color: %(accent)s;
        font-size: 11px;
        padding: 3px 5px;
    }
    QPushButton#ExampleBtn:hover {
        background-color: %(accent_soft)s;
    }
    QPushButton#GhostTinyBtn {
        background: transparent;
        border: none;
        border-radius: 5px;
        color: %(muted)s;
        font-size: 10.5px;
        padding: 4px 6px;
    }
    QPushButton#GhostTinyBtn:hover {
        background-color: %(nav_hover)s;
        color: %(text)s;
    }
    QPushButton#GhostSmBtn {
        background: transparent;
        border: none;
        border-radius: 8px;
        color: %(muted)s;
        font-size: 11px;
        min-height: 30px;
        max-height: 30px;
        padding: 0 10px;
    }
    QPushButton#GhostSmBtn:hover {
        background-color: %(nav_hover)s;
        color: %(text)s;
    }
    QPushButton#GhostRowBtn {
        background: transparent;
        border: none;
        border-radius: 7px;
        color: %(muted)s;
        font-size: 11px;
        min-height: 26px;
        max-height: 26px;
        padding: 0 10px;
    }
    QPushButton#GhostRowBtn:hover {
        background-color: %(nav_hover)s;
        color: %(text)s;
    }
    QPushButton#PrimarySmBtn {
        background-color: %(accent)s;
        color: %(on_accent)s;
        border: none;
        border-radius: 9px;
        min-height: 30px;
        max-height: 30px;
        padding: 0 12px;
        font-size: 11px;
    }
    QPushButton#PrimarySmBtn:hover {
        background-color: %(accent_hover)s;
    }
    QPushButton#PrimarySmBtn:disabled, QPushButton#GhostSmBtn:disabled {
        opacity: 0.5;
    }
    QPushButton#SecondaryBtn {
        background-color: %(btn)s;
        color: %(text)s;
        border: 1px solid %(border)s;
        border-radius: 10px;
        min-height: 34px;
        max-height: 34px;
        padding: 0 14px;
        font-size: 11.5px;
    }
    QPushButton#SecondaryBtn:hover {
        background-color: %(btn_hover)s;
    }
    QPushButton#DangerBtn {
        background-color: %(btn)s;
        color: %(danger)s;
        border: 1px solid %(danger)s;
        border-radius: 10px;
        min-height: 34px;
        max-height: 34px;
        padding: 0 14px;
        font-size: 11.5px;
    }
    QPushButton#DangerBtn:hover {
        background-color: %(danger)s;
        color: %(on_accent)s;
    }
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
    QListView, QListWidget, QTextEdit {
        background-color: transparent;
        border: none;
        outline: 0;
        color: %(text)s;
    }
    QScrollBar:vertical {
        background: transparent;
        width: 6px;
        margin: 2px 0;
    }
    QScrollBar::handle:vertical {
        background: %(scroll)s;
        border-radius: 3px;
        min-height: 28px;
    }
    QScrollBar::handle:vertical:hover {
        background: %(scroll_hover)s;
    }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
        background: none;
        height: 0;
    }
    QScrollBar:horizontal {
        background: none;
        height: 0;
    }
    """ % c
    _QSS_CACHE[key] = qss
    return qss
