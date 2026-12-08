# -*- coding: utf-8 -*-
"""YaoKit 纸感档案色板（1:1 还原旧版 Theme.PALETTES）与统一 QSS 生成器。

换深浅色只需一次 app.setStyleSheet(build_qss(mode))，不销毁任何控件，
自绘无边框标题栏与内容区 100% 同帧变色。
"""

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
        "accent_soft": "#E9EDFB",
        "select": "#E4E9F8",
        "on_accent": "#FFFFFF",
        "btn": "#FFFFFF",
        "btn_hover": "#F7F5EF",
        "danger": "#C5443B",
        "danger_soft": "#FDECEC",
        "danger_btn_bg": "#C5443B",
        "danger_btn_fg": "#FFFFFF",
        "danger_btn_hover": "#B03830",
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
        "accent_soft": "#2A3047",
        "select": "#2B3040",
        "on_accent": "#FFFFFF",
        "btn": "#2B2822",
        "btn_hover": "#35312A",
        "danger": "#FF6B61",
        "danger_soft": "#3A2222",
        "danger_btn_bg": "#2B2822",
        "danger_btn_fg": "#FF6B61",
        "danger_btn_hover": "#3A2222",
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
    },
}

_QSS_CACHE = {}


def get_palette(mode):
    return PALETTES["dark" if mode == "dark" else "light"]


def build_qss(mode):
    key = "dark" if mode == "dark" else "light"
    cached = _QSS_CACHE.get(key)
    if cached is not None:
        return cached
    c = PALETTES[key]
    qss = """
    QWidget {
        font-family: "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC", sans-serif;
        font-size: 13px;
        color: %(text)s;
    }
    QMainWindow, QWidget#RootFrame {
        background-color: %(bg)s;
    }
    QWidget#TitleBar {
        background-color: %(bg)s;
        border: none;
    }
    QLabel#TitleText {
        color: %(muted)s;
        font-size: 12px;
    }
    QPushButton#WinBtn, QPushButton#WinCloseBtn {
        background: transparent;
        border: none;
        border-radius: 6px;
        color: %(muted)s;
        font-size: 12px;
        min-width: 36px;
        min-height: 28px;
    }
    QPushButton#WinBtn:hover {
        background-color: %(hover)s;
        color: %(text)s;
    }
    QPushButton#WinCloseBtn:hover {
        background-color: %(danger)s;
        color: #FFFFFF;
    }
    QWidget#Sidebar {
        background-color: %(sidebar)s;
        border-right: 1px solid %(hairline)s;
    }
    QPushButton#NavBtn {
        background: transparent;
        border: none;
        border-radius: 9px;
        text-align: left;
        padding: 9px 14px;
        color: %(muted)s;
        font-size: 13px;
    }
    QPushButton#NavBtn:hover {
        background-color: %(nav_hover)s;
        color: %(text)s;
    }
    QPushButton#NavBtn[active="true"] {
        background-color: %(nav_on)s;
        color: %(accent)s;
        font-weight: 600;
    }
    QFrame#LocalBadge {
        background-color: %(card)s;
        border: 1px solid %(border)s;
        border-radius: 13px;
    }
    QLabel#LocalBadgeText {
        color: %(muted)s;
        font-size: 11px;
    }
    QFrame#Card {
        background-color: %(card)s;
        border: 1px solid %(border)s;
        border-radius: 16px;
    }
    QFrame#SoftBox {
        background-color: %(card_soft)s;
        border: 1px solid %(border)s;
        border-radius: 10px;
    }
    QFrame#PreviewBox {
        background-color: %(preview)s;
        border-top: 1px solid %(hairline)s;
        border-bottom-left-radius: 15px;
        border-bottom-right-radius: 15px;
    }
    QFrame#SearchBox {
        background-color: %(field)s;
        border: 1.5px solid %(field_border)s;
        border-radius: 12px;
    }
    QFrame#SearchBox[focused="true"] {
        border: 1.5px solid %(accent)s;
    }
    QLineEdit#BareInput {
        background: transparent;
        border: none;
        font-size: 14px;
        color: %(text)s;
        selection-background-color: %(accent)s;
        selection-color: %(on_accent)s;
    }
    QLabel#KbdHint {
        background-color: %(card_soft)s;
        border: 1px solid %(border)s;
        border-radius: 5px;
        color: %(faint)s;
        font-size: 11px;
        padding: 2px 6px;
    }
    QLabel#MetaPill {
        background-color: %(card)s;
        border: 1px solid %(border)s;
        border-radius: 6px;
        color: %(muted)s;
        font-size: 11px;
        padding: 1px 6px;
    }
    QLabel#HeroTitle {
        font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", "Microsoft YaHei UI", serif;
        font-size: 30px;
        font-weight: 700;
        color: %(text)s;
    }
    QLabel#PageTitle {
        font-size: 22px;
        font-weight: 700;
        color: %(text)s;
    }
    QLabel#PageSub {
        font-size: 13px;
        color: %(muted)s;
    }
    QLabel#SectionTitle {
        font-size: 14px;
        font-weight: 600;
        color: %(text)s;
    }
    QLabel#Muted {
        color: %(muted)s;
        font-size: 12px;
    }
    QLabel#Faint {
        color: %(faint)s;
        font-size: 12px;
    }
    QPushButton#IconBtn {
        background: transparent;
        border: none;
        border-radius: 8px;
        min-width: 28px;
        min-height: 28px;
        color: %(muted)s;
    }
    QPushButton#IconBtn:hover {
        background-color: %(hover)s;
        color: %(text)s;
    }
    QPushButton#LinkBtn {
        background: transparent;
        border: none;
        color: %(accent)s;
        font-size: 12px;
        padding: 2px 4px;
    }
    QPushButton#LinkBtn:hover {
        text-decoration: underline;
    }
    QPushButton#PrimaryBtn {
        background-color: %(accent)s;
        color: %(on_accent)s;
        border: none;
        border-radius: 10px;
        padding: 7px 16px;
        font-weight: 600;
    }
    QPushButton#PrimaryBtn:hover {
        background-color: %(accent_hover)s;
    }
    QPushButton#SecondaryBtn {
        background-color: %(btn)s;
        color: %(text)s;
        border: 1px solid %(border)s;
        border-radius: 10px;
        padding: 7px 14px;
    }
    QPushButton#SecondaryBtn:hover {
        background-color: %(btn_hover)s;
    }
    QPushButton#DangerBtn {
        background-color: %(danger_btn_bg)s;
        color: %(danger_btn_fg)s;
        border: 1px solid %(danger)s;
        border-radius: 10px;
        padding: 7px 14px;
        font-weight: 600;
    }
    QPushButton#DangerBtn:hover {
        background-color: %(danger_btn_hover)s;
    }
    QPushButton#ChipBtn {
        background-color: %(card)s;
        color: %(text)s;
        border: 1px solid %(border)s;
        border-radius: 8px;
        padding: 3px 10px;
        font-size: 12px;
    }
    QPushButton#ChipBtn:hover {
        border-color: %(accent)s;
        color: %(accent)s;
    }
    QFrame#Segmented {
        background-color: %(seg_bg)s;
        border-radius: 10px;
        padding: 2px;
    }
    QPushButton#SegBtn {
        background: transparent;
        border: none;
        border-radius: 8px;
        padding: 5px 11px;
        color: %(muted)s;
        font-size: 12px;
    }
    QPushButton#SegBtn[active="true"] {
        background-color: %(seg_on)s;
        color: %(text)s;
        font-weight: 600;
    }
    QListView, QListWidget, QTextEdit {
        background-color: transparent;
        border: none;
        outline: 0;
        color: %(text)s;
    }
    QScrollBar:vertical {
        background: transparent;
        width: 7px;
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
    """ % c
    _QSS_CACHE[key] = qss
    return qss
