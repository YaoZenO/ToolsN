# -*- coding: utf-8 -*-
"""PySide6 / PyQt5 统一兼容层（见 ADR-003 与隐含前提 #2）。

优先加载 PySide6（Win10/11、macOS），不可用时自动回退 PyQt5（Win7 32 位、银河麒麟）。
"""
try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Signal, Slot, Qt
    from PySide6.QtGui import QAction, QShortcut
    QT_BINDING = "PySide6"
    QT_MAJOR = 6
except ImportError as _pyside_err:
    # 关键：原来这里直接吞掉 PySide6 的失败原因再回退 PyQt5，
    # 两条路都不通时只报 "No module named 'PyQt5'"——把真正的元凶（PySide6
    # 为什么挂：没打进包 / 缺系统库 / 版本不兼容）彻底藏住。
    # CI 上就是靠这条假消息排查了好几轮。现在两条错误都保留。
    try:
        from PyQt5 import QtCore, QtGui, QtWidgets
        from PyQt5.QtCore import pyqtSignal as Signal, pyqtSlot as Slot, Qt
        from PyQt5.QtWidgets import QAction, QShortcut
        QT_BINDING = "PyQt5"
        QT_MAJOR = 5
    except ImportError as _pyqt_err:
        raise ImportError(
            u"PySide6 与 PyQt5 都不可用。\n"
            u"  PySide6 失败原因：%r\n"
            u"  PyQt5   失败原因：%r\n"
            u"两者都缺时无法判断是「没打进包」还是「缺系统运行库」，"
            u"所以这里把两条原因都保留下来。"
            % (_pyside_err, _pyqt_err))


def _enum(namespace, qt6_group, name):
    group = getattr(namespace, qt6_group, None)
    if group is not None and hasattr(group, name):
        return getattr(group, name)
    return getattr(namespace, name)


# 常用对齐与窗口枚举
ALIGN_LEFT = _enum(Qt, "AlignmentFlag", "AlignLeft")
ALIGN_RIGHT = _enum(Qt, "AlignmentFlag", "AlignRight")
ALIGN_CENTER = _enum(Qt, "AlignmentFlag", "AlignCenter")
ALIGN_VCENTER = _enum(Qt, "AlignmentFlag", "AlignVCenter")
ALIGN_HCENTER = _enum(Qt, "AlignmentFlag", "AlignHCenter")
ALIGN_TOP = _enum(Qt, "AlignmentFlag", "AlignTop")

WIN_FRAMELESS = _enum(Qt, "WindowType", "FramelessWindowHint")
WIN_WINDOW = _enum(Qt, "WindowType", "Window")
WIN_MIN_BTN = _enum(Qt, "WindowType", "WindowMinimizeButtonHint")
WIN_MAX_BTN = _enum(Qt, "WindowType", "WindowMaximizeButtonHint")

CURSOR_HAND = _enum(Qt, "CursorShape", "PointingHandCursor")
CURSOR_HELP = _enum(Qt, "CursorShape", "WhatsThisCursor")
SMOOTH_TRANSFORM = _enum(Qt, "TransformationMode", "SmoothTransformation")
KEEP_ASPECT = _enum(Qt, "AspectRatioMode", "KeepAspectRatio")
LEFT_BUTTON = _enum(Qt, "MouseButton", "LeftButton")
KEY_RETURN = _enum(Qt, "Key", "Key_Return")
KEY_ENTER = _enum(Qt, "Key", "Key_Enter")
KEY_ESCAPE = _enum(Qt, "Key", "Key_Escape")

# 绘图、字体与列表枚举
COMP_SOURCE_IN = _enum(QtGui.QPainter, "CompositionMode", "CompositionMode_SourceIn")
ANTIALIAS_FONT = _enum(QtGui.QFont, "StyleStrategy", "PreferAntialias")
FRAME_NO_FRAME = _enum(QtWidgets.QFrame, "Shape", "NoFrame")
SELECT_ROWS = _enum(QtWidgets.QAbstractItemView, "SelectionBehavior", "SelectRows")
SINGLE_SELECTION = _enum(QtWidgets.QAbstractItemView, "SelectionMode", "SingleSelection")
NO_EDIT = _enum(QtWidgets.QAbstractItemView, "EditTrigger", "NoEditTriggers")
RESIZE_STRETCH = _enum(QtWidgets.QHeaderView, "ResizeMode", "Stretch")
RESIZE_FIXED = _enum(QtWidgets.QHeaderView, "ResizeMode", "Fixed")
RESIZE_INTERACTIVE = _enum(QtWidgets.QHeaderView, "ResizeMode", "Interactive")
DISPLAY_ROLE = _enum(Qt, "ItemDataRole", "DisplayRole")
USER_ROLE = _enum(Qt, "ItemDataRole", "UserRole")
TOOLTIP_ROLE = _enum(Qt, "ItemDataRole", "ToolTipRole")
FOREGROUND_ROLE = _enum(Qt, "ItemDataRole", "ForegroundRole")


def _role_offset(base, offset):
    """Qt6 的角色枚举不支持直接相加，统一转成整数再偏移。"""
    try:
        return int(base) + offset
    except TypeError:
        return base + offset


CHECK_ROLE = _role_offset(USER_ROLE, 1)
HORIZONTAL = _enum(Qt, "Orientation", "Horizontal")
CUSTOM_CTX_MENU = _enum(Qt, "ContextMenuPolicy", "CustomContextMenu")
ELIDE_MIDDLE = _enum(Qt, "TextElideMode", "ElideMiddle")
ELIDE_RIGHT = _enum(Qt, "TextElideMode", "ElideRight")
SCROLL_OFF = _enum(Qt, "ScrollBarPolicy", "ScrollBarAlwaysOff")


def font_families():
    """跨 Qt5 / Qt6 获取当前系统已安装字体族集合。"""
    try:
        return set(QtGui.QFontDatabase.families())
    except TypeError:
        return set(QtGui.QFontDatabase().families())


def enable_high_dpi():
    """Qt5 需在构造 QApplication 前启用 High DPI；Qt6 默认已开启。"""
    if QT_MAJOR == 5:
        attr1 = getattr(Qt, "AA_EnableHighDpiScaling", None)
        attr2 = getattr(Qt, "AA_UseHighDpiPixmaps", None)
        if attr1 is not None:
            QtWidgets.QApplication.setAttribute(attr1, True)
        if attr2 is not None:
            QtWidgets.QApplication.setAttribute(attr2, True)


def exec_app(app):
    return app.exec() if hasattr(app, "exec") else app.exec_()


def exec_dialog(dlg):
    return dlg.exec() if hasattr(dlg, "exec") else dlg.exec_()


def event_global_pos(event):
    if hasattr(event, "globalPosition"):
        return event.globalPosition().toPoint()
    return event.globalPos()
