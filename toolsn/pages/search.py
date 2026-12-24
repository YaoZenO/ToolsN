# -*- coding: utf-8 -*-
"""本地全文检索页：像素级对齐纸感档案视觉（Hero 空态 + 跨栏结果态 + 零 QSS 重解析极速换肤）。"""
import threading
import time
from pathlib import Path

from toolsn.core.store import open_path, reveal_path
from toolsn.paths import human_size, load_settings, save_setting
from toolsn.ui.qt import (
    ALIGN_CENTER, CUSTOM_CTX_MENU, SCROLL_OFF, SINGLE_SELECTION,
    USER_ROLE, QAction, QtCore, QtWidgets, Signal,
)
from toolsn.ui.search_widgets import (
    FolderRowDelegate, PreviewFooter, ResultListModel, ResultRowDelegate,
    SearchInputBox,
)
from toolsn.ui.theme import build_menu_qss
from toolsn.ui.widgets import (
    ActionButton, Card, InfoHint, RecentChip, SegmentedControl, ThemedLabel,
)


class SearchPage(QtWidgets.QWidget):
    """文件检索页（Hero 空态 + 跨栏结果态）。"""

    status_changed = Signal(str)
    busy_changed = Signal(bool)
    index_updated = Signal()
    _index_done = Signal()

    FOLDER_TIP = (
        u"检索只在这几个文件夹里进行。数字是已收录的文档篇数。"
        u"索引只记住文件位置和正文片段，不会复制或移动原文件。"
    )

    def __init__(self, store, parent=None):
        super(SearchPage, self).__init__(parent)
        self.store = store
        self._all_results = []
        self._last_ms = 0
        self._filter = "all"
        self._busy = False
        self._recent = list(load_settings().get("recent") or [])[:5]
        self._mode = "light"
        self._syncing = False
        self._debounce = QtCore.QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(lambda: self.run_search(remember=False))
        # 后台线程只能发信号回主线程：QTimer.singleShot 在没有事件循环的
        # 工作线程里不会触发，索引完成后界面会永远停在「正在建立索引…」。
        self._index_done.connect(self._on_index_done)
        self._build()
        self.refresh_folders()

    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 24)
        root.setSpacing(13)

        self.top_header = QtWidgets.QWidget(self)
        th_lay = QtWidgets.QVBoxLayout(self.top_header)
        th_lay.setContentsMargins(0, 0, 0, 0)
        th_lay.setSpacing(17)

        h_row = QtWidgets.QHBoxLayout()
        h_row.setContentsMargins(0, 0, 0, 0)
        t = ThemedLabel(u"文件检索", "PageTitle", self.top_header)
        t.setFixedHeight(34)
        h_row.addWidget(t)
        h_row.addStretch(1)

        metrics = QtWidgets.QHBoxLayout()
        metrics.setContentsMargins(0, 7, 0, 0)
        metrics.setSpacing(18)
        self.m_docs = self._make_metric(metrics, u"文档")
        self.m_dirs = self._make_metric(metrics, u"文件夹")
        self.m_size = self._make_metric(metrics, u"")
        h_row.addLayout(metrics)
        th_lay.addLayout(h_row)

        self.top_box = SearchInputBox(
            u"搜索文件名、文件夹名或正文", inner_height=48, parent=self.top_header)
        self.top_box.submitted.connect(self.run_search)
        self.top_box.text_changed.connect(self._on_top_changed)
        self.top_box.clear_clicked.connect(self.clear_search)
        th_lay.addWidget(self.top_box)
        self.top_header.setVisible(False)
        root.addWidget(self.top_header)

        body = QtWidgets.QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)

        self.left_card = Card(self)
        self.left_card.setFixedWidth(248)
        l_lay = QtWidgets.QVBoxLayout(self.left_card)
        l_lay.setContentsMargins(16, 16, 16, 19)
        l_lay.setSpacing(0)

        lf_top = QtWidgets.QHBoxLayout()
        lf_top.setSpacing(0)
        lf_title = ThemedLabel(u"索引文件夹", "CardTitle", self.left_card)
        self.folder_count_lbl = ThemedLabel(u"0 个", "SmallMuted", self.left_card)
        self.folder_hint = InfoHint(self.FOLDER_TIP, self.left_card)
        self.btn_add = ActionButton("", kind="icon28", icon_name="plus", icon_size=15, parent=self.left_card)
        self.btn_add.setToolTip(u"选一个文件夹加进索引")
        self.btn_add.clicked.connect(self.choose_folder)

        lf_top.addWidget(lf_title)
        lf_top.addSpacing(8)
        lf_top.addWidget(self.folder_count_lbl)
        lf_top.addSpacing(3)
        lf_top.addWidget(self.folder_hint)
        lf_top.addStretch(1)
        lf_top.addWidget(self.btn_add)
        l_lay.addLayout(lf_top)
        l_lay.addSpacing(12)

        self.folder_list = QtWidgets.QListWidget(self.left_card)
        self.folder_list.setItemDelegate(FolderRowDelegate(self.folder_list))
        self.folder_list.setHorizontalScrollBarPolicy(SCROLL_OFF)
        self.folder_list.setMouseTracking(True)
        self.folder_list.setSpacing(0)
        l_lay.addWidget(self.folder_list, 1)

        self.empty_folder_hint = ThemedLabel(
            u"还没有索引文件夹\n点右上角 + 添加", "Faint", self.left_card)
        self.empty_folder_hint.setAlignment(ALIGN_CENTER)
        l_lay.addWidget(self.empty_folder_hint, 1)

        l_lay.addSpacing(12)
        size_row = QtWidgets.QHBoxLayout()
        s_k = ThemedLabel(u"索引占用", "TinyMuted", self.left_card)
        self.db_size_lbl = ThemedLabel("0 KB", "TinyMuted", self.left_card)
        size_row.addWidget(s_k)
        size_row.addStretch(1)
        size_row.addWidget(self.db_size_lbl)
        l_lay.addLayout(size_row)
        l_lay.addSpacing(10)

        lf_btns = QtWidgets.QHBoxLayout()
        lf_btns.setSpacing(6)
        self.btn_reindex = ActionButton(u"更新索引", kind="secondary", parent=self.left_card)
        self.btn_reindex.clicked.connect(self.reindex_selected)
        self.btn_more = ActionButton("", kind="icon34", icon_name="dots", icon_size=15, parent=self.left_card)
        self.btn_more.setToolTip(u"更多操作")
        self.btn_more.clicked.connect(self._show_folder_menu)
        lf_btns.addWidget(self.btn_reindex, 1)
        lf_btns.addWidget(self.btn_more)
        l_lay.addLayout(lf_btns)
        body.addWidget(self.left_card)

        self.right_stack = QtWidgets.QStackedWidget(self)
        self.right_stack.addWidget(self._build_hero_pane())
        self.right_stack.addWidget(self._build_results_pane())
        body.addWidget(self.right_stack, 1)
        root.addLayout(body, 1)

    def _make_metric(self, parent_layout, unit_text):
        grp = QtWidgets.QHBoxLayout()
        grp.setSpacing(4)
        num = ThemedLabel("0", "MetricNum", self.top_header)
        grp.addWidget(num)
        if unit_text:
            grp.addWidget(ThemedLabel(unit_text, "SmallMuted", self.top_header))
        parent_layout.addLayout(grp)
        return num

    def _build_hero_pane(self):
        pane = QtWidgets.QWidget(self)
        outer = QtWidgets.QVBoxLayout(pane)
        outer.setContentsMargins(0, 0, 0, 10)
        outer.setSpacing(0)
        outer.addStretch(1)

        center_wrap = QtWidgets.QHBoxLayout()
        center_wrap.addStretch(1)
        hero = QtWidgets.QWidget(pane)
        hero.setFixedWidth(526)
        lay = QtWidgets.QVBoxLayout(hero)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        title = ThemedLabel(u"搜索你的本地文件", "HeroTitle", hero)
        title.setFixedHeight(38)
        title.setAlignment(ALIGN_CENTER)
        lay.addWidget(title)
        lay.addSpacing(10)

        sub = ThemedLabel(u"文件名、文件夹名、正文，一次搜完。只在本机，不联网。", "HeroSub", hero)
        sub.setAlignment(ALIGN_CENTER)
        lay.addWidget(sub)
        lay.addSpacing(21)

        self.hero_box = SearchInputBox(u"搜索文件、文件夹或正文", inner_height=50, parent=hero)
        self.hero_box.submitted.connect(self.run_search)
        self.hero_box.text_changed.connect(self._on_hero_changed)
        self.hero_box.clear_clicked.connect(self.clear_search)
        lay.addWidget(self.hero_box)

        self.recent_host = QtWidgets.QWidget(hero)
        rh_lay = QtWidgets.QVBoxLayout(self.recent_host)
        rh_lay.setContentsMargins(0, 13, 0, 0)
        rh_lay.setSpacing(0)
        self.recent_row = QtWidgets.QHBoxLayout()
        self.recent_row.setContentsMargins(0, 0, 0, 0)
        self.recent_row.setSpacing(6)
        rh_lay.addLayout(self.recent_row)
        lay.addWidget(self.recent_host)
        self._render_recent()

        lay.addSpacing(14)
        try_row = QtWidgets.QHBoxLayout()
        try_row.setSpacing(3)
        try_row.addStretch(1)
        try_row.addWidget(ThemedLabel(u"试试", "SmallMuted", hero))
        try_row.addSpacing(2)
        for kw in (u"合同", u"预算", u"报销"):
            btn = ActionButton(kw, kind="example", parent=hero)
            btn.clicked.connect(lambda checked=False, w=kw: self._use_keyword(w))
            try_row.addWidget(btn)
        try_row.addStretch(1)
        lay.addLayout(try_row)

        lay.addSpacing(26)
        self.hero_stats = ThemedLabel("", "SmallMuted", hero)
        self.hero_stats.setAlignment(ALIGN_CENTER)
        lay.addWidget(self.hero_stats)

        center_wrap.addWidget(hero)
        center_wrap.addStretch(1)
        outer.addLayout(center_wrap)
        outer.addStretch(1)
        return pane

    def _build_results_pane(self):
        self.results_card = Card(self)
        c_lay = QtWidgets.QVBoxLayout(self.results_card)
        c_lay.setContentsMargins(1, 16, 1, 4)
        c_lay.setSpacing(0)

        rc_top = QtWidgets.QHBoxLayout()
        rc_top.setContentsMargins(15, 0, 15, 0)
        rc_top.setSpacing(0)
        rc_title = ThemedLabel(u"搜索结果", "CardTitle", self.results_card)
        self.result_count = ThemedLabel("", "SmallMuted", self.results_card)
        self.seg_filter = SegmentedControl(
            (("all", u"全部"), ("file", u"文件"), ("dir", u"文件夹")),
            initial="all", height=28, padx=9, font_px=11.5, parent=self.results_card,
        )
        self.seg_filter.changed.connect(self._on_filter_changed)
        rc_top.addWidget(rc_title)
        rc_top.addSpacing(8)
        rc_top.addWidget(self.result_count)
        rc_top.addStretch(1)
        rc_top.addWidget(self.seg_filter)
        c_lay.addLayout(rc_top)
        c_lay.addSpacing(10)

        list_wrap = QtWidgets.QWidget(self.results_card)
        lw_lay = QtWidgets.QVBoxLayout(list_wrap)
        lw_lay.setContentsMargins(13, 0, 11, 0)
        lw_lay.setSpacing(0)
        self.model = ResultListModel(self)
        self.list_view = QtWidgets.QListView(list_wrap)
        self.list_view.setModel(self.model)
        self.list_view.setItemDelegate(ResultRowDelegate(self.list_view))
        # 万级列表排版优化（实测，见 dev/NOTES.md）：
        #   什么都不设        → 61.6 ms（Qt 为算滚动条范围逐行回调 Python 委托）
        #   setUniformItemSizes → 25.1 ms
        #   再加 setGridSize(0, ROW_H) → 9.0 ms，且抓帧与基线逐像素一致
        # Batched 布局能到 0.6 ms，但抓帧发现它压根不排版、列表是空的，已否决。
        self.list_view.setUniformItemSizes(True)
        self.list_view.setGridSize(QtCore.QSize(0, ResultRowDelegate.ROW_H))
        self.list_view.setHorizontalScrollBarPolicy(SCROLL_OFF)
        self.list_view.setSelectionMode(SINGLE_SELECTION)
        self.list_view.setMouseTracking(True)
        self.list_view.setContextMenuPolicy(CUSTOM_CTX_MENU)
        self.list_view.customContextMenuRequested.connect(self._show_ctx_menu)
        self.list_view.doubleClicked.connect(self._open_selected)
        self.list_view.selectionModel().currentRowChanged.connect(self._on_row_selected)
        lw_lay.addWidget(self.list_view, 1)
        c_lay.addWidget(list_wrap, 1)
        c_lay.addSpacing(4)

        self.preview_box = PreviewFooter(self.results_card)
        self.preview_box.open_clicked.connect(self._open_selected)
        self.preview_box.copy_clicked.connect(self._copy_selected_path)
        c_lay.addWidget(self.preview_box)
        return self.results_card

    @property
    def search_input(self):
        return self.top_box.edit if self.right_stack.currentIndex() == 1 else self.hero_box.edit

    def apply_mode(self, mode):
        self._mode = "dark" if mode == "dark" else "light"
        self.hero_box.apply_mode(self._mode)
        self.top_box.apply_mode(self._mode)
        sel = self._selected_item()
        if sel is not None:
            self._show_preview(sel)

    def focus_search(self):
        ed = self.search_input
        ed.setFocus()
        ed.selectAll()

    def clear_search(self):
        self._debounce.stop()
        self._syncing = True
        self.hero_box.edit.clear()
        self.top_box.edit.clear()
        self._syncing = False
        self._all_results = []
        self.model.set_rows([])
        self.top_header.setVisible(False)
        self.right_stack.setCurrentIndex(0)
        self.preview_box.reset_empty()

    def refresh_folders(self):
        self.folder_list.clear()
        folders = self.store.list_folders()
        self.folder_count_lbl.setText(u"%d 个" % len(folders))
        self.empty_folder_hint.setVisible(len(folders) == 0)
        self.folder_list.setVisible(len(folders) > 0)
        for f in folders:
            name = Path(f["path"]).name or f["path"]
            cnt = f.get("count", f.get("documents", 0))
            item = QtWidgets.QListWidgetItem()
            item.setData(USER_ROLE, {"id": f.get("id"), "name": name,
                                    "path": f["path"], "count": cnt})
            item.setToolTip(f["path"])
            self.folder_list.addItem(item)
        if self.folder_list.count() > 0:
            self.folder_list.setCurrentRow(0)
        st = self.store.stats()
        sz = human_size(st["db_bytes"])
        self.db_size_lbl.setText(sz)
        self.hero_stats.setText(
            u"已索引 %d 篇文档 · %d 个文件夹 · %s" % (st["documents"], st["directories"], sz))
        self.m_docs.setText(str(st["documents"]))
        self.m_dirs.setText(str(st["directories"]))
        self.m_size.setText(sz)

    def _render_recent(self):
        while self.recent_row.count():
            it = self.recent_row.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not self._recent:
            self.recent_host.setVisible(False)
            return
        self.recent_host.setVisible(True)
        self.recent_row.addStretch(1)
        self.recent_row.addWidget(ThemedLabel(u"最近", "TinyMuted", self.recent_host))
        for q in self._recent:
            chip = RecentChip(q, self.recent_host)
            chip.clicked.connect(self._use_keyword)
            chip.deleted.connect(self._delete_recent_one)
            self.recent_row.addWidget(chip)
        clr = ActionButton(u"清空", kind="ghost_tiny", parent=self.recent_host)
        clr.clicked.connect(self._clear_recent)
        self.recent_row.addWidget(clr)
        self.recent_row.addStretch(1)

    def _delete_recent_one(self, word):
        self._recent = [w for w in self._recent if w != word]
        save_setting("recent", self._recent)
        self._render_recent()

    def _clear_recent(self):
        self._recent = []
        save_setting("recent", [])
        self._render_recent()

    def _use_keyword(self, kw):
        self._syncing = True
        self.hero_box.edit.setText(kw)
        self.top_box.edit.setText(kw)
        self._syncing = False
        self.run_search(remember=True)

    def _on_hero_changed(self, text):
        if self._syncing:
            return
        self._syncing = True
        self.top_box.edit.setText(text)
        self._syncing = False

    def _on_top_changed(self, text):
        if self._syncing:
            return
        self._syncing = True
        self.hero_box.edit.setText(text)
        self._syncing = False
        if not text.strip():
            self.clear_search()
        else:
            self._debounce.start()

    def _on_filter_changed(self, key):
        self._filter = key
        self._apply_filter()

    def run_search(self, remember=True):
        self._debounce.stop()
        q = self.search_input.text().strip()
        if not q:
            self.clear_search()
            return
        self._syncing = True
        self.hero_box.edit.setText(q)
        self.top_box.edit.setText(q)
        self._syncing = False
        if remember:
            self._recent = [q] + [x for x in self._recent if x != q][:4]
            save_setting("recent", self._recent)
            self._render_recent()
        t0 = time.perf_counter()
        self._all_results = self.store.search(q, limit=200)
        self._last_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
        self.top_header.setVisible(True)
        self.right_stack.setCurrentIndex(1)
        self._apply_filter()

    def _apply_filter(self):
        rows = self._all_results
        if self._filter == "file":
            rows = [r for r in rows if not r.get("is_dir")]
        elif self._filter == "dir":
            rows = [r for r in rows if r.get("is_dir")]
        self.model.set_rows(rows)
        self.result_count.setText(u"%d 条 · %d 毫秒" % (len(rows), self._last_ms))
        if rows:
            idx = self.model.index(0, 0)
            self.list_view.setCurrentIndex(idx)
            self._show_preview(rows[0])
        else:
            self.preview_box.reset_empty(
                u"无匹配结果", u"换个关键词，或把文件所在文件夹加入左侧索引。")

    def _on_row_selected(self, current, previous):
        if current.isValid():
            item = self.model.row_at(current.row())
            if item:
                self._show_preview(item)

    def _show_preview(self, item):
        self.preview_box.show_item(item, self._mode)

    def _selected_item(self):
        idx = self.list_view.currentIndex()
        return self.model.row_at(idx.row()) if idx.isValid() else None

    def _open_selected(self):
        item = self._selected_item()
        if item:
            open_path(item["path"])

    def _copy_selected_path(self):
        item = self._selected_item()
        if item:
            QtWidgets.QApplication.clipboard().setText(item["path"])

    def _show_ctx_menu(self, pos):
        item = self._selected_item()
        if not item:
            return
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(build_menu_qss())
        a_open = QAction(u"打开文件", menu)
        a_rev = QAction(u"在文件夹中显示", menu)
        a_copy = QAction(u"复制完整路径", menu)
        a_open.triggered.connect(lambda: open_path(item["path"]))
        a_rev.triggered.connect(lambda: reveal_path(item["path"]))
        a_copy.triggered.connect(self._copy_selected_path)
        menu.addAction(a_open)
        menu.addAction(a_rev)
        menu.addSeparator()
        menu.addAction(a_copy)
        gpos = self.list_view.viewport().mapToGlobal(pos)
        menu.exec(gpos) if hasattr(menu, "exec") else menu.exec_(gpos)

    def _show_folder_menu(self):
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(build_menu_qss())
        a_open = QAction(u"打开文件夹", menu)
        a_rev = QAction(u"在资源管理器中显示", menu)
        a_rm = QAction(u"移除索引", menu)
        a_open.triggered.connect(self._open_selected_folder)
        a_rev.triggered.connect(self._reveal_selected_folder)
        a_rm.triggered.connect(self.remove_selected)
        menu.addAction(a_open)
        menu.addAction(a_rev)
        menu.addSeparator()
        menu.addAction(a_rm)
        gpos = self.btn_more.mapToGlobal(QtCore.QPoint(0, self.btn_more.height()))
        menu.exec(gpos) if hasattr(menu, "exec") else menu.exec_(gpos)

    def _selected_folder_data(self):
        item = self.folder_list.currentItem()
        if item is not None:
            data = item.data(USER_ROLE)
            if isinstance(data, dict):
                return data
        return None

    def _selected_folder_path(self):
        data = self._selected_folder_data()
        return data.get("path") if data else None

    def _selected_folder_id(self):
        """移除索引必须按 folders.id 走：按路径匹配会因 LIKE 通配符误伤别的目录。"""
        data = self._selected_folder_data()
        return data.get("id") if data else None

    def _open_selected_folder(self):
        p = self._selected_folder_path()
        if p:
            open_path(p)

    def _reveal_selected_folder(self):
        p = self._selected_folder_path()
        if p:
            reveal_path(p)

    def choose_folder(self):
        if self._busy:
            return
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, u"选择要索引的文件夹")
        if folder:
            self._start_index([folder])

    def reindex_selected(self):
        if self._busy:
            return
        p = self._selected_folder_path()
        targets = [p] if p else [f["path"] for f in self.store.list_folders()]
        if targets:
            self._start_index(targets)

    def remove_selected(self):
        if self._busy:
            return
        folder_id = self._selected_folder_id()
        if folder_id is None:
            return
        self.store.remove_folder(folder_id)
        self.refresh_folders()
        self.index_updated.emit()

    def _set_busy(self, busy):
        self._busy = busy
        for w in (self.btn_add, self.btn_reindex, self.btn_more):
            w.setEnabled(not busy)
        self.busy_changed.emit(busy)

    def _start_index(self, folders):
        self._set_busy(True)
        self.status_changed.emit(u"正在建立索引…")

        def worker():
            try:
                for f in folders:
                    self.store.index_folder(f)
            finally:
                self._index_done.emit()

        threading.Thread(target=worker, daemon=True).start()

    def _on_index_done(self):
        self._set_busy(False)
        self.refresh_folders()
        self.index_updated.emit()
        self.status_changed.emit(u"索引已更新")
        if self.search_input.text().strip():
            self.run_search()
