# -*- coding: utf-8 -*-
"""YaoKit Qt 主窗口：无边框自绘标题栏 + 侧边栏导航 + QStackedWidget 瞬切页面。"""
from yaokit.core.store import Store
from yaokit.pages.appearance import AppearancePage
from yaokit.pages.search import SearchPage
from yaokit.pages.settings import SettingsPage
from yaokit.paths import APP_NAME, ICONS_DIR, load_settings, save_setting
from yaokit.ui.qt import (
    ALIGN_CENTER, CURSOR_HAND, WIN_FRAMELESS, WIN_MAX_BTN, WIN_MIN_BTN,
    WIN_WINDOW, QtCore, QtGui, QtWidgets,
)
from yaokit.ui.theme import build_qss, get_palette
from yaokit.ui.titlebar import TitleBar
from yaokit.ui.widgets import SegmentedControl, tinted_icon, wordmark_pixmap


class MainWindow(QtWidgets.QMainWindow):
    """YaoKit 主窗口外壳。"""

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
        self.setWindowFlags(WIN_WINDOW | WIN_FRAMELESS | WIN_MIN_BTN | WIN_MAX_BTN)
        self.resize(1180, 720)
        self.setMinimumSize(960, 620)
        self._apply_win11_rounded_corners()

        self._nav_buttons = {}
        self._page_indices = {}
        self._build_ui()
        self._bind_shortcuts()
        self.apply_mode(self.mode, persist=False)
        self.show_page("search")

    def _build_ui(self):
        root = QtWidgets.QWidget(self)
        root.setObjectName("RootFrame")
        self.setCentralWidget(root)

        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.titlebar = TitleBar(self)
        outer.addWidget(self.titlebar)

        body = QtWidgets.QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        # 侧边栏（与内容同色，中间仅 1px 细线，底部锁徽章与紧凑明暗开关居中）
        sidebar = QtWidgets.QWidget(root)
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(216)
        sb_lay = QtWidgets.QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(14, 24, 14, 20)
        sb_lay.setSpacing(4)

        self.wordmark = QtWidgets.QLabel(APP_NAME, sidebar)
        self.wordmark.setAlignment(ALIGN_CENTER)
        self.wordmark.setFixedHeight(54)
        sb_lay.addWidget(self.wordmark)
        sb_lay.addSpacing(16)

        for key, label, icon_name in self.NAV_ITEMS:
            btn = QtWidgets.QPushButton(label, sidebar)
            btn.setObjectName("NavBtn")
            btn.setCursor(CURSOR_HAND)
            btn.clicked.connect(lambda checked=False, k=key: self.show_page(k))
            sb_lay.addWidget(btn)
            self._nav_buttons[key] = (btn, icon_name)

        sb_lay.addStretch(1)

        badge_wrap = QtWidgets.QHBoxLayout()
        badge_wrap.addStretch(1)
        badge = QtWidgets.QFrame(sidebar)
        badge.setObjectName("LocalBadge")
        b_lay = QtWidgets.QHBoxLayout(badge)
        b_lay.setContentsMargins(10, 4, 12, 4)
        b_lay.setSpacing(5)
        self.lock_icon = QtWidgets.QLabel(badge)
        b_txt = QtWidgets.QLabel(u"仅本机 · 不联网", badge)
        b_txt.setObjectName("LocalBadgeText")
        b_lay.addWidget(self.lock_icon)
        b_lay.addWidget(b_txt)
        badge_wrap.addWidget(badge)
        badge_wrap.addStretch(1)
        sb_lay.addLayout(badge_wrap)
        sb_lay.addSpacing(8)

        mode_wrap = QtWidgets.QHBoxLayout()
        mode_wrap.addStretch(1)
        self.seg_mode = SegmentedControl(
            (("light", ""), ("dark", "")), self.mode, sidebar)
        self.seg_mode.setFixedWidth(88)
        self.seg_mode.changed.connect(lambda m: self.apply_mode(m, persist=True))
        mode_wrap.addWidget(self.seg_mode)
        mode_wrap.addStretch(1)
        sb_lay.addLayout(mode_wrap)

        body.addWidget(sidebar)

        # 页面栈（QStackedWidget 切页 < 5ms，零闪烁）
        self.stack = QtWidgets.QStackedWidget(root)
        self.search_page = SearchPage(self.store, self.stack)
        self.appearance_page = AppearancePage(self.stack)
        self.settings_page = SettingsPage(self.store, self.stack)

        self.search_page.busy_changed.connect(self.appearance_page.set_busy)
        self.search_page.index_updated.connect(self.settings_page.refresh)
        self.settings_page.index_cleared.connect(self.search_page.refresh_folders)
        self.appearance_page.window_mode_requested.connect(
            lambda m: self.apply_mode(m, persist=True))

        for key, widget in (("search", self.search_page),
                            ("theme", self.appearance_page),
                            ("settings", self.settings_page)):
            idx = self.stack.addWidget(widget)
            self._page_indices[key] = idx

        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)

    def _bind_shortcuts(self):
        def bind(seq, fn):
            sc = QtGui.QShortcut(QtGui.QKeySequence(seq), self)
            sc.activated.connect(fn)

        bind("Ctrl+1", lambda: self.show_page("search"))
        bind("Ctrl+2", lambda: self.show_page("theme"))
        bind("Ctrl+3", lambda: self.show_page("settings"))
        bind("Ctrl+F", lambda: (self.show_page("search"), self.search_page.focus_search()))
        bind("Esc", self.search_page.clear_search)

    def show_page(self, key):
        idx = self._page_indices.get(key)
        if idx is None:
            return
        self.stack.setCurrentIndex(idx)
        for k, (btn, icon_name) in self._nav_buttons.items():
            active = (k == key)
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._refresh_icons()
        if key == "theme":
            self.appearance_page.refresh()
        elif key == "settings":
            self.settings_page.refresh()

    def apply_mode(self, mode, persist=True):
        """原地 QSS 换肤：不销毁任何控件，标题栏与内容区 100% 同帧变色。"""
        self.mode = "dark" if mode == "dark" else "light"
        if persist:
            save_setting("mode", self.mode)
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_qss(self.mode))
        self.seg_mode.set_value(self.mode, emit=False)
        self.titlebar.apply_mode(self.mode)
        win_icons = getattr(self, "_win_icons", None)
        if win_icons is None:
            win_icons = self._win_icons = {}
        wicon = win_icons.get(self.mode)
        if wicon is None:
            ico = ICONS_DIR / ("appicon-%s_64.png" % self.mode)
            if ico.is_file():
                wicon = QtGui.QIcon(str(ico))
                win_icons[self.mode] = wicon
        if wicon is not None:
            self.setWindowIcon(wicon)
        pm = wordmark_pixmap(self.mode, 152)
        if pm is not None:
            self.wordmark.setPixmap(pm)
        self._refresh_icons()
        self.search_page.apply_mode(self.mode)
        self.appearance_page.apply_mode(self.mode)
        self.settings_page.apply_mode(self.mode)

    def _refresh_icons(self):
        pal = get_palette(self.mode)
        cur = self.stack.currentIndex()
        for k, (btn, icon_name) in self._nav_buttons.items():
            active = (self._page_indices.get(k) == cur)
            color = pal["accent"] if active else pal["muted"]
            btn.setIcon(tinted_icon(icon_name, 17, color))
            btn.setIconSize(QtCore.QSize(17, 17))
        self.lock_icon.setPixmap(tinted_icon("lock", 12, pal["muted"]).pixmap(12, 12))
        self.seg_mode.set_icons(
            {"light": "sun", "dark": "moon"},
            {
                "light": pal["accent"] if self.mode == "light" else pal["muted"],
                "dark": pal["text"] if self.mode == "dark" else pal["muted"],
            },
            size=14,
        )

    def _apply_win11_rounded_corners(self):
        """Win11 无边框窗口启用系统原生圆角与投影（DWMWA_WINDOW_CORNER_PREFERENCE=33）。"""
        from yaokit.paths import IS_WINDOWS
        if not IS_WINDOWS:
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            if not hwnd:
                return
            dwmapi = ctypes.windll.dwmapi
            # 33 = DWMWA_WINDOW_CORNER_PREFERENCE, 2 = DWMWCP_ROUND
            pref = ctypes.c_int(2)
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass

    def closeEvent(self, event):
        try:
            self.store.close()
        except Exception:
            pass
        super(MainWindow, self).closeEvent(event)
