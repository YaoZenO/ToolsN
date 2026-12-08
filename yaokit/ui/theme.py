# -*- coding: utf-8 -*-
"""YaoKit 浅色/深色色板与统一 QSS 样式表生成器。

换深浅色只需一次 app.setStyleSheet(build_qss(mode))，不销毁任何控件，
自绘无边框标题栏与内容区 100% 同帧变色，耗时 < 20 ms。
"""

PALETTES = {
    "light": {
        "bg": "#F5F3EE",
        "sidebar": "#EFECE6",
        "card": "#FFFFFF",
        "card_soft": "#F7F5F0",
        "field": "#FFFFFF",
        "hover": "#EAE6DE",
        "border": "#E3DED4",
        "hairline": "#E5E0D8",
        "text": "#1C1B19",
        "muted": "#66625B",
        "faint": "#9A948A",
        "accent": "#2563EB",
        "accent_hover": "#1D4ED8",
        "accent_soft": "#E5EEFD",
        "on_accent": "#FFFFFF",
        "danger": "#C83232",
        "danger_soft": "#FDECEC",
        "seg_bg": "#E7E3DB",
        "seg_on": "#FFFFFF",
        "scroll": "#D4CFC5",
        "scroll_hover": "#B7B0A4",
    },
    "dark": {
        "bg": "#171615",
        "sidebar": "#1D1C1A",
        "card": "#232220",
        "card_soft": "#2B2926",
        "field": "#262522",
        "hover": "#2D2B28",
        "border": "#34322E",
        "hairline": "#2D2B28",
        "text": "#F2EFE9",
        "muted": "#A39D94",
        "faint": "#706B63",
        "accent": "#4B83F2",
        "accent_hover": "#6093F7",
        "accent_soft": "#243047",
        "on_accent": "#FFFFFF",
        "danger": "#E05252",
        "danger_soft": "#3A2222",
        "seg_bg": "#2B2926",
        "seg_on": "#3A3834",
        "scroll": "#3E3B36",
        "scroll_hover": "#57534C",
    },
}


def get_palette(mode):
    return PALETTES["dark" if mode == "dark" else "light"]


def build_qss(mode):
    c = get_palette(mode)
    return """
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
        border-bottom: 1px solid %(hairline)s;
    }
    QLabel#TitleText {
        color: %(muted)s;
        font-size: 12px;
        font-weight: 600;
    }
    QPushButton#WinBtn, QPushButton#WinCloseBtn {
        background: transparent;
        border: none;
        border-radius: 6px;
        color: %(muted)s;
        font-size: 13px;
        min-width: 34px;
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
        border-radius: 10px;
        text-align: left;
        padding: 9px 14px;
        color: %(muted)s;
        font-size: 13px;
    }
    QPushButton#NavBtn:hover {
        background-color: %(hover)s;
        color: %(text)s;
    }
    QPushButton#NavBtn[active="true"] {
        background-color: %(accent_soft)s;
        color: %(accent)s;
        font-weight: 600;
    }
    QLabel#LocalBadge {
        background-color: %(card)s;
        border: 1px solid %(border)s;
        border-radius: 12px;
        color: %(muted)s;
        font-size: 11px;
        padding: 4px 10px;
    }
    QFrame#Card {
        background-color: %(card)s;
        border: 1px solid %(border)s;
        border-radius: 14px;
    }
    QFrame#SoftBox {
        background-color: %(card_soft)s;
        border: 1px solid %(border)s;
        border-radius: 10px;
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
    QLineEdit#SearchInput {
        background-color: %(field)s;
        border: 1.5px solid %(border)s;
        border-radius: 12px;
        padding: 8px 14px;
        font-size: 14px;
        color: %(text)s;
        selection-background-color: %(accent)s;
        selection-color: %(on_accent)s;
    }
    QLineEdit#SearchInput:focus {
        border: 1.5px solid %(accent)s;
    }
    QPushButton#PrimaryBtn {
        background-color: %(accent)s;
        color: %(on_accent)s;
        border: none;
        border-radius: 9px;
        padding: 7px 16px;
        font-weight: 600;
    }
    QPushButton#PrimaryBtn:hover {
        background-color: %(accent_hover)s;
    }
    QPushButton#SecondaryBtn {
        background-color: %(card)s;
        color: %(text)s;
        border: 1px solid %(border)s;
        border-radius: 9px;
        padding: 7px 14px;
    }
    QPushButton#SecondaryBtn:hover {
        background-color: %(hover)s;
    }
    QPushButton#DangerBtn {
        background-color: %(card)s;
        color: %(danger)s;
        border: 1px solid %(danger)s;
        border-radius: 9px;
        padding: 7px 14px;
    }
    QPushButton#DangerBtn:hover {
        background-color: %(danger_soft)s;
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
        border-radius: 9px;
        padding: 2px;
    }
    QPushButton#SegBtn {
        background: transparent;
        border: none;
        border-radius: 7px;
        padding: 5px 12px;
        color: %(muted)s;
        font-size: 12px;
    }
    QPushButton#SegBtn[active="true"] {
        background-color: %(seg_on)s;
        color: %(text)s;
        font-weight: 600;
    }
    QTableView, QListWidget, QTextEdit {
        background-color: transparent;
        border: none;
        outline: 0;
        color: %(text)s;
    }
    QTableView::item {
        padding: 6px 8px;
        border-bottom: 1px solid %(hairline)s;
    }
    QTableView::item:selected, QListWidget::item:selected {
        background-color: %(accent_soft)s;
        color: %(text)s;
    }
    QHeaderView::section {
        background-color: %(card)s;
        color: %(faint)s;
        border: none;
        border-bottom: 1px solid %(hairline)s;
        padding: 6px 8px;
        font-size: 12px;
        font-weight: 600;
    }
    QScrollBar:vertical {
        background: transparent;
        width: 8px;
        margin: 2px 0;
    }
    QScrollBar::handle:vertical {
        background: %(scroll)s;
        border-radius: 4px;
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
