# -*- coding: utf-8 -*-
"""ToolsN Qt 主窗口：原生系统标题栏（Win11 DWM 同帧同步）+ 零 QSS 重解析极速换肤（<= 5ms）。"""
import threading

from toolsn.core.date_folders import correct_date_folders
from toolsn.core.store import Store
from toolsn.pages.appearance import AppearancePage
from toolsn.pages.rename import RenamePage
from toolsn.pages.search import SearchPage
from toolsn.pages.settings import SettingsPage
from toolsn.paths import APP_NAME, ICONS_DIR, IS_WINDOWS, load_settings, save_setting
from toolsn.ui.qt import ALIGN_CENTER, QShortcut, QtCore, QtGui, QtWidgets, Signal
from toolsn.ui.theme import build_static_qss, current_palette, make_font, set_mode
from toolsn.ui.widgets import (
    NavButton, SegmentedControl, ThemedBox, ThemedLabel,
    prewarm_theme_assets, tinted_pixmap, wordmark_pixmap,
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
    """ToolsN 主窗口外壳（原生系统标题栏 + 零 CSS 重解析 < 5ms 瞬切深浅色）。"""

    NAV_ITEMS = (
        ("search", u"文件检索", "search"),
        ("theme", u"系统外观", "display"),
        ("settings", u"设置", "settings"),
        ("rename", u"批量改名", "folder"),
    )

    # 日期文件夹校正结果从后台线程回到主线程（工作线程没有 Qt 事件循环，
    # 不能在那边直接碰 store 或控件）
    _date_folders_done = Signal(object)

    def __init__(self, store=None):
        super(MainWindow, self).__init__()
        self.store = store if store is not None else Store()
        self.mode = load_settings().get("mode") or "light"
        if self.mode not in ("light", "dark"):
            self.mode = "light"
        set_mode(self.mode)

        app = QtWidgets.QApplication.instance()
        if app is not None and not getattr(app, "_toolsn_static_qss", False):
            app.setFont(make_font(12))
            app.setStyleSheet(build_static_qss())
            app._toolsn_static_qss = True

        self.setWindowTitle(APP_NAME)
        self.resize(1180, 720)
        self.setMinimumSize(1020, 660)

        self._nav_buttons = {}
        self._page_indices = {}
        self._win32_icons = {}
        self._qt_icons = {}

        # 异步防抖落盘，严禁磁盘写操作阻塞点击换肤帧
        self._save_timer = QtCore.QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(lambda: save_setting("mode", self.mode))

        self._build_ui()
        self._bind_shortcuts()
        self._prewarm_icons()
        self.apply_mode(self.mode, persist=False)
        self.show_page("search")
        QtCore.QTimer.singleShot(0, prewarm_theme_assets)
        # 打开软件时校正日期文件夹：窗口先出来，校正在后台线程跑。
        # 实测 6000 个文件 / 20 个日期文件夹时全量扫描要 1.6 s，
        # 放主线程会违反守则 B「主线程阻塞不得超过 50 ms」。
        self._date_folders_done.connect(self._on_date_folders_done)
        QtCore.QTimer.singleShot(300, self._correct_date_folders)

    def _correct_date_folders(self):
        roots = load_settings().get("date_folder_roots") or []
        if not roots:
            return

        def worker():
            try:
                done, _skipped = correct_date_folders(roots)
            except Exception:
                done = []
            self._date_folders_done.emit(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_date_folders_done(self, done):
        """主线程里同步索引路径：update_path_prefix 内部已持锁，可安全写。"""
        for src, dst in done or []:
            try:
                self.store.update_path_prefix(src, dst)
            except Exception:
                continue
        if done:
            self.search_page.refresh_folders()
            self.settings_page.refresh()

    def _build_ui(self):
        root = ThemedBox(kind="root", parent=self)
        self.setCentralWidget(root)

        body = QtWidgets.QHBoxLayout(root)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        sidebar = ThemedBox(kind="sidebar", parent=root)
        sidebar.setFixedWidth(216)
        sb_lay = QtWidgets.QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(12, 36, 12, 18)
        sb_lay.setSpacing(0)

        # 侧栏字标：Pacifico 签名图（assets/icons/wordmark-{light,dark}.png，
        # 由 dev/build_app_icons.py 从 assets/svg/toolsn-signature.svg 生成）。
        # 换肤时按 mode 换图，PNG 缺失时回退到纯文字 APP_NAME。
        self.wordmark = QtWidgets.QLabel(sidebar)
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

        badge = ThemedBox(kind="badge", parent=sidebar)
        badge.setFixedHeight(26)
        b_lay = QtWidgets.QHBoxLayout(badge)
        b_lay.setContentsMargins(10, 0, 10, 0)
        b_lay.setSpacing(6)
        self.lock_icon = QtWidgets.QLabel(badge)
        self.lock_icon.setFixedSize(12, 12)
        b_txt = ThemedLabel(u"仅本机 · 不联网", "LocalBadgeText", badge)
        b_lay.addWidget(self.lock_icon)
        b_lay.addWidget(b_txt)
        sb_lay.addWidget(badge, 0, ALIGN_CENTER)
        sb_lay.addSpacing(8)

        # instant=True：鼠标按下瞬间 1 帧瞬切，不拖泥带水
        self.seg_mode = SegmentedControl(
            (("light", ""), ("dark", "")),
            initial=self.mode,
            height=32,
            icons={"light": "sun", "dark": "moon"},
            border=True,
            instant=True,
            parent=sidebar,
        )
        self.seg_mode.changed.connect(lambda m: self.apply_mode(m, persist=True))
        sb_lay.addWidget(self.seg_mode, 0, ALIGN_CENTER)

        body.addWidget(sidebar)

        self.stack = QtWidgets.QStackedWidget(root)
        self.search_page = SearchPage(self.store, self.stack)
        self.appearance_page = AppearancePage(self.stack)
        self.settings_page = SettingsPage(self.store, self.stack)
        self.rename_page = RenamePage(self.store, self.stack)

        self.search_page.busy_changed.connect(self.appearance_page.set_busy)
        self.search_page.index_updated.connect(self.settings_page.refresh)
        self.settings_page.index_cleared.connect(self.search_page.refresh_folders)
        self.rename_page.index_updated.connect(self.search_page.refresh_folders)
        self.rename_page.index_updated.connect(self.settings_page.refresh)
        # 系统外观页切换成功后，本窗口跟着一起变（联动）；左下角开关仍可单独改本窗口
        self.appearance_page.system_mode_changed.connect(self.apply_mode)

        for key, widget in (("search", self.search_page),
                            ("theme", self.appearance_page),
                            ("settings", self.settings_page),
                            ("rename", self.rename_page)):
            idx = self.stack.addWidget(widget)
            self._page_indices[key] = idx

        body.addWidget(self.stack, 1)

    def _prewarm_icons(self):
        for variant in ("light", "dark"):
            ico_path = ICONS_DIR / ("appicon-%s.ico" % variant)
            png_path = ICONS_DIR / ("appicon-%s_64.png" % variant)
            src = ico_path if ico_path.is_file() else png_path
            if src.is_file():
                self._qt_icons[variant] = QtGui.QIcon(str(src))
            if IS_WINDOWS and ico_path.is_file():
                try:
                    import ctypes
                    user32 = ctypes.windll.user32
                    user32.LoadImageW.restype = ctypes.c_void_p
                    hicon = user32.LoadImageW(None, str(ico_path), 1, 0, 0, 0x0010 | 0x0040)
                    if hicon:
                        self._win32_icons[variant] = hicon
                except Exception:
                    pass

    def _bind_shortcuts(self):
        def bind(seq, fn):
            sc = QShortcut(QtGui.QKeySequence(seq), self)
            sc.activated.connect(fn)

        bind("Ctrl+1", lambda: self.show_page("search"))
        bind("Ctrl+2", lambda: self.show_page("theme"))
        bind("Ctrl+3", lambda: self.show_page("settings"))
        bind("Ctrl+4", lambda: self.show_page("rename"))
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
        elif key == "rename":
            self.rename_page.refresh_batches()

    def apply_mode(self, mode, persist=True):
        """零 QSS 重解析极速换肤：DWM 原生标题栏与客户区在同一垂直同步帧（<= 5ms）原子同步变色。"""
        self.mode = set_mode(mode)
        if persist:
            self._save_timer.start(80)

        pal = current_palette()
        tp = QtWidgets.QToolTip.palette()
        tp.setColor(QtGui.QPalette.ToolTipBase, QtGui.QColor(pal["card"]))
        tp.setColor(QtGui.QPalette.ToolTipText, QtGui.QColor(pal["muted"]))
        QtWidgets.QToolTip.setPalette(tp)

        self.seg_mode.set_value(self.mode, emit=False, animate=False)
        self.lock_icon.setPixmap(tinted_pixmap("lock", 12, pal["muted"]))
        pm = wordmark_pixmap(self.mode, 120)
        if pm is not None:
            self.wordmark.setPixmap(pm)
        else:
            self.wordmark.setText(APP_NAME)
        self.search_page.apply_mode(self.mode)
        self.appearance_page.apply_mode(self.mode)
        self.settings_page.apply_mode(self.mode)
        self.rename_page.apply_mode(self.mode)

        # 紧邻提交 DWM 标题栏属性与客户区同步重绘，零时间差同帧上屏
        self._sync_native_titlebar()
        cw = self.centralWidget()
        if cw is not None and self.isVisible():
            cw.repaint()

    def showEvent(self, event):
        super(MainWindow, self).showEvent(event)
        self._sync_native_titlebar()
        QtCore.QTimer.singleShot(60, self._sync_native_titlebar)

    def _sync_native_titlebar(self):
        """同步原生标题栏图标（PostMessageW 异步无阻塞）及 Win10/11 DWM 沉浸标题栏颜色。"""
        variant = "dark" if self.mode == "dark" else "light"
        qicon = self._qt_icons.get(variant)
        if qicon is not None:
            self.setWindowIcon(qicon)

        if not IS_WINDOWS:
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            if not hwnd:
                return
            pal = current_palette()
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

            hicon = self._win32_icons.get(variant)
            if hicon:
                user32 = ctypes.windll.user32
                user32.PostMessageW(h_ptr, 0x0080, 1, ctypes.c_void_p(hicon))
                user32.PostMessageW(h_ptr, 0x0080, 0, ctypes.c_void_p(hicon))
        except Exception:
            pass

    def closeEvent(self, event):
        if self.rename_page.is_busy():
            ans = QtWidgets.QMessageBox.question(
                self, u"正在重命名",
                u"批量重命名仍在执行中，确定要强制关闭窗口吗？",
            )
            if ans != QtWidgets.QMessageBox.Yes:
                event.ignore()
                return
        if self._save_timer.isActive():
            self._save_timer.stop()
            save_setting("mode", self.mode)
        try:
            self.store.close()
        except Exception:
            pass
        super(MainWindow, self).closeEvent(event)
