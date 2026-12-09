# -*- coding: utf-8 -*-
"""YaoKit Qt 主窗口：原生系统标题栏（Win11 DWM 同色沉浸）+ 侧边栏导航 + QStackedWidget 瞬切页面。"""
from yaokit.core.store import Store
from yaokit.pages.appearance import AppearancePage
from yaokit.pages.search import SearchPage
from yaokit.pages.settings import SettingsPage
from yaokit.paths import APP_NAME, ICONS_DIR, IS_WINDOWS, load_settings, save_setting
from yaokit.ui.qt import ALIGN_CENTER, QtCore, QtGui, QtWidgets
from yaokit.ui.theme import build_qss, get_palette
from yaokit.ui.widgets import (
    NavButton, SegmentedControl, tinted_pixmap, wordmark_pixmap,
)


def _colorref(hex_color):
    text = (hex_color or "").lstrip("#")
    if len(text) != 6:
        return None
    r = int(text[0:2], 16)
    g = int(text[2:4], 16)
    b = int(text[4:6], 16)
    return (b << 16) | (g << 8) | r


class MainWindow(QtWidgets.QMainWindow):
    """YaoKit 主窗口外壳（100% 保留系统原生标题栏、圆角、阴影与最大化最小化关闭控件）。"""

    NAV_ITEMS = (
        ("search", u"文件检索", "search"),
        ("theme", u"系统外观", "display"),
        ("settings", u"设置", "settings"),
    )

    def __init__(self, store=None):
        super(MainWindow, self).__init__()
        self.store = store if store is not None else Store()
        self.mode = load_settings().get("mode") or "light"
        if self.mode not in ("light", "dark"):
            self.mode = "light"

        self.setWindowTitle(APP_NAME)
        self.resize(1180, 720)
        self.setMinimumSize(1020, 660)

        self._nav_buttons = {}
        self._page_indices = {}
        self._win32_icons = {}
        self._qt_icons = {}
        self._build_ui()
        self._bind_shortcuts()
        self.apply_mode(self.mode, persist=False)
        self.show_page("search")

    def _build_ui(self):
        root = QtWidgets.QWidget(self)
        root.setObjectName("RootFrame")
        self.setCentralWidget(root)

        body = QtWidgets.QHBoxLayout(root)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        # 侧栏（216px 宽，与内容同底色，右侧 1px hairline 分区）
        sidebar = QtWidgets.QWidget(root)
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(216)
        sb_lay = QtWidgets.QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(12, 36, 12, 18)
        sb_lay.setSpacing(0)

        self.wordmark = QtWidgets.QLabel(APP_NAME, sidebar)
        self.wordmark.setAlignment(ALIGN_CENTER)
        sb_lay.addWidget(self.wordmark, 0, ALIGN_CENTER)
        sb_lay.addSpacing(26)

        nav_lay = QtWidgets.QVBoxLayout()
        nav_lay.setContentsMargins(0, 0, 0, 0)
        nav_lay.setSpacing(2)
        for key, label, icon_name in self.NAV_ITEMS:
            btn = NavButton(label, icon_name, sidebar)
            btn.clicked.connect(lambda checked=False, k=key: self.show_page(k))
            nav_lay.addWidget(btn)
            self._nav_buttons[key] = btn
        sb_lay.addLayout(nav_lay)

        sb_lay.addStretch(1)

        # 底部：居中「仅本机 · 不联网」胶囊 + 居中 72×32 明暗开关
        badge = QtWidgets.QFrame(sidebar)
        badge.setObjectName("LocalBadge")
        badge.setFixedHeight(26)
        b_lay = QtWidgets.QHBoxLayout(badge)
        b_lay.setContentsMargins(10, 0, 10, 0)
        b_lay.setSpacing(6)
        self.lock_icon = QtWidgets.QLabel(badge)
        self.lock_icon.setFixedSize(12, 12)
        b_txt = QtWidgets.QLabel(u"仅本机 · 不联网", badge)
        b_txt.setObjectName("LocalBadgeText")
        b_lay.addWidget(self.lock_icon)
        b_lay.addWidget(b_txt)
        sb_lay.addWidget(badge, 0, ALIGN_CENTER)
        sb_lay.addSpacing(8)

        self.seg_mode = SegmentedControl(
            (("light", ""), ("dark", "")),
            initial=self.mode,
            height=32,
            icons={"light": "sun", "dark": "moon"},
            border=True,
            parent=sidebar,
        )
        self.seg_mode.changed.connect(lambda m: self.apply_mode(m, persist=True))
        sb_lay.addWidget(self.seg_mode, 0, ALIGN_CENTER)

        body.addWidget(sidebar)

        # 页面栈（统一留白 26px 32px 24px 由各页或统一容器承担）
        self.stack = QtWidgets.QStackedWidget(root)
        self.search_page = SearchPage(self.store, self.stack)
        self.appearance_page = AppearancePage(self.stack)
        self.settings_page = SettingsPage(self.store, self.stack)

        self.search_page.busy_changed.connect(self.appearance_page.set_busy)
        self.search_page.index_updated.connect(self.settings_page.refresh)
        self.settings_page.index_cleared.connect(self.search_page.refresh_folders)

        for key, widget in (("search", self.search_page),
                            ("theme", self.appearance_page),
                            ("settings", self.settings_page)):
            idx = self.stack.addWidget(widget)
            self._page_indices[key] = idx

        body.addWidget(self.stack, 1)

    def _bind_shortcuts(self):
        def bind(seq, fn):
            sc = QtGui.QShortcut(QtGui.QKeySequence(seq), self)
            sc.activated.connect(fn)

        bind("Ctrl+1", lambda: self.show_page("search"))
        bind("Ctrl+2", lambda: self.show_page("theme"))
        bind("Ctrl+3", lambda: self.show_page("settings"))
        bind("Ctrl+F", lambda: (self.show_page("search"), self.search_page.focus_search()))
        bind("F5", self.search_page.reindex_selected)
        bind("Esc", self.search_page.clear_search)

    def show_page(self, key):
        idx = self._page_indices.get(key)
        if idx is None:
            return
        self.stack.setCurrentIndex(idx)
        for k, btn in self._nav_buttons.items():
            btn.set_active(k == key)
        if key == "theme":
            self.appearance_page.refresh()
        elif key == "settings":
            self.settings_page.refresh()

    def apply_mode(self, mode, persist=True):
        """原地 QSS 换肤 + 原生 DWM 标题栏同步染色，零销毁控件、零闪烁。"""
        self.mode = "dark" if mode == "dark" else "light"
        if persist:
            save_setting("mode", self.mode)

        self.setUpdatesEnabled(False)
        try:
            self._sync_native_titlebar()
            app = QtWidgets.QApplication.instance()
            if app is not None:
                app.setStyleSheet(build_qss(self.mode))
            self.seg_mode.apply_mode(self.mode)
            self.seg_mode.set_value(self.mode, emit=False, animate=False)
            for btn in self._nav_buttons.values():
                btn.apply_mode(self.mode)
            pal = get_palette(self.mode)
            self.lock_icon.setPixmap(tinted_pixmap("lock", 12, pal["muted"]))
            pm = wordmark_pixmap(self.mode, 168)
            if pm is not None:
                self.wordmark.setPixmap(pm)
            self.search_page.apply_mode(self.mode)
            self.appearance_page.apply_mode(self.mode)
            self.settings_page.apply_mode(self.mode)
        finally:
            self.setUpdatesEnabled(True)
        self.update()

    def showEvent(self, event):
        super(MainWindow, self).showEvent(event)
        self._sync_native_titlebar()
        QtCore.QTimer.singleShot(60, self._sync_native_titlebar)

    def _sync_native_titlebar(self):
        """同步原生标题栏图标（.ico）及 Win10/11 DWM 沉浸标题栏颜色。"""
        variant = "dark" if self.mode == "dark" else "light"
        qicon = self._qt_icons.get(variant)
        ico_path = ICONS_DIR / ("appicon-%s.ico" % variant)
        png_path = ICONS_DIR / ("appicon-%s_64.png" % variant)
        if qicon is None:
            src = ico_path if ico_path.is_file() else png_path
            if src.is_file():
                qicon = QtGui.QIcon(str(src))
                self._qt_icons[variant] = qicon
        if qicon is not None:
            self.setWindowIcon(qicon)

        if not IS_WINDOWS:
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            if not hwnd:
                return
            pal = get_palette(self.mode)
            dark_flag = ctypes.c_int(1 if self.mode == "dark" else 0)
            dwmapi = ctypes.windll.dwmapi
            dwmapi.DwmSetWindowAttribute.argtypes = [
                ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint,
            ]
            h_ptr = ctypes.c_void_p(hwnd)
            for attr in (20, 19):
                if dwmapi.DwmSetWindowAttribute(
                        h_ptr, attr, ctypes.byref(dark_flag), ctypes.sizeof(dark_flag)) == 0:
                    break
            cap = _colorref(pal["bg"])
            txt = _colorref(pal["text"])
            if cap is not None:
                c_val = ctypes.c_int(cap)
                dwmapi.DwmSetWindowAttribute(h_ptr, 35, ctypes.byref(c_val), ctypes.sizeof(c_val))
                dwmapi.DwmSetWindowAttribute(h_ptr, 34, ctypes.byref(c_val), ctypes.sizeof(c_val))
            if txt is not None:
                t_val = ctypes.c_int(txt)
                dwmapi.DwmSetWindowAttribute(h_ptr, 36, ctypes.byref(t_val), ctypes.sizeof(t_val))

            if ico_path.is_file():
                user32 = ctypes.windll.user32
                user32.LoadImageW.restype = ctypes.c_void_p
                hicon = self._win32_icons.get(variant)
                if not hicon:
                    hicon = user32.LoadImageW(None, str(ico_path), 1, 0, 0, 0x0010 | 0x0040)
                    if hicon:
                        self._win32_icons[variant] = hicon
                if hicon:
                    user32.SendMessageW(h_ptr, 0x0080, 1, ctypes.c_void_p(hicon))
                    user32.SendMessageW(h_ptr, 0x0080, 0, ctypes.c_void_p(hicon))
        except Exception:
            pass

    def closeEvent(self, event):
        try:
            self.store.close()
        except Exception:
            pass
        super(MainWindow, self).closeEvent(event)
