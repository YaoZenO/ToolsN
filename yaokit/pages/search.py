# -*- coding: utf-8 -*-
"""本地全文检索页：Qt 虚拟化表格模型（万级结果 <10ms），后台线程建索引。"""
import html
import threading
from pathlib import Path

from yaokit.core.store import open_path, reveal_path
from yaokit.paths import load_settings, save_setting
from yaokit.ui.qt import (
    CURSOR_HAND, CUSTOM_CTX_MENU, DISPLAY_ROLE, HORIZONTAL, NO_EDIT,
    RESIZE_FIXED, RESIZE_INTERACTIVE, RESIZE_STRETCH, SELECT_ROWS,
    SINGLE_SELECTION, TOOLTIP_ROLE, QAction, QtCore, QtWidgets, Signal,
)
from yaokit.ui.theme import get_palette
from yaokit.ui.widgets import Card, SegmentedControl, tinted_icon


class ResultTableModel(QtCore.QAbstractTableModel):
    """虚拟化检索结果模型：不创建逐行 Widget，10,000 行仍保持 60fps。"""

    HEADERS = (u"类型", u"名称", u"命中片段", u"位置")

    def __init__(self, parent=None):
        super(ResultTableModel, self).__init__(parent)
        self._rows = []

    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def row_at(self, index):
        if 0 <= index < len(self._rows):
            return self._rows[index]
        return None

    def rowCount(self, parent=QtCore.QModelIndex()):
        return len(self._rows)

    def columnCount(self, parent=QtCore.QModelIndex()):
        return 4

    def headerData(self, section, orientation, role=DISPLAY_ROLE):
        if orientation == HORIZONTAL and role == DISPLAY_ROLE:
            return self.HEADERS[section]
        return None

    def data(self, index, role=DISPLAY_ROLE):
        if not index.isValid():
            return None
        item = self._rows[index.row()]
        col = index.column()
        if role == DISPLAY_ROLE:
            if col == 0:
                return u"文件夹" if item.get("is_dir") else (item.get("ext") or "").lstrip(".").upper() or u"文件"
            if col == 1:
                return Path(item["path"]).name
            if col == 2:
                return (item.get("snippet") or "").replace("[[", u"【").replace("]]", u"】")
            if col == 3:
                return str(Path(item["path"]).parent)
        elif role == TOOLTIP_ROLE:
            return item["path"]
        return None


class SearchPage(QtWidgets.QWidget):
    """文件检索页。"""

    status_changed = Signal(str)
    busy_changed = Signal(bool)
    index_updated = Signal()

    def __init__(self, store, parent=None):
        super(SearchPage, self).__init__(parent)
        self.store = store
        self._all_results = []
        self._filter = "all"
        self._busy = False
        self._recent = list(load_settings().get("recent") or [])[:8]
        self._mode = "light"
        self._build()
        self.refresh_folders()

    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(14)

        # 页头
        head = QtWidgets.QHBoxLayout()
        t = QtWidgets.QLabel(u"文件检索", self)
        t.setObjectName("PageTitle")
        self.summary_lbl = QtWidgets.QLabel("", self)
        self.summary_lbl.setObjectName("Muted")
        head.addWidget(t)
        head.addStretch(1)
        head.addWidget(self.summary_lbl)
        root.addLayout(head)

        # 搜索栏 + 筛选
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(10)
        self.search_input = QtWidgets.QLineEdit(self)
        self.search_input.setObjectName("SearchInput")
        self.search_input.setPlaceholderText(u"搜索文件名、文件夹名或正文（Enter 检索，Ctrl+F 聚焦）")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.returnPressed.connect(self.run_search)
        self.search_input.textChanged.connect(self._on_text_changed)

        self.seg_filter = SegmentedControl(
            (("all", u"全部"), ("file", u"文件"), ("dir", u"文件夹")), "all", self)
        self.seg_filter.changed.connect(self._on_filter_changed)

        bar.addWidget(self.search_input, 1)
        bar.addWidget(self.seg_filter)
        root.addLayout(bar)

        # 最近搜索标签栏
        self.recent_bar = QtWidgets.QHBoxLayout()
        self.recent_bar.setSpacing(6)
        root.addLayout(self.recent_bar)
        self._render_recent()

        # 主工作区：左文件夹卡 + 右结果与预览
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(14)

        # 左侧文件夹卡
        left_card = Card(self)
        left_card.setFixedWidth(250)
        l_lay = QtWidgets.QVBoxLayout(left_card)
        l_lay.setContentsMargins(14, 14, 14, 14)
        l_lay.setSpacing(10)

        lf_top = QtWidgets.QHBoxLayout()
        lf_title = QtWidgets.QLabel(u"索引文件夹", left_card)
        lf_title.setObjectName("SectionTitle")
        self.btn_add = QtWidgets.QPushButton(u"+ 添加", left_card)
        self.btn_add.setObjectName("SecondaryBtn")
        self.btn_add.setCursor(CURSOR_HAND)
        self.btn_add.clicked.connect(self.choose_folder)
        lf_top.addWidget(lf_title)
        lf_top.addStretch(1)
        lf_top.addWidget(self.btn_add)
        l_lay.addLayout(lf_top)

        self.folder_list = QtWidgets.QListWidget(left_card)
        l_lay.addWidget(self.folder_list, 1)

        lf_btns = QtWidgets.QHBoxLayout()
        self.btn_reindex = QtWidgets.QPushButton(u"更新索引", left_card)
        self.btn_reindex.setObjectName("SecondaryBtn")
        self.btn_reindex.setCursor(CURSOR_HAND)
        self.btn_reindex.clicked.connect(self.reindex_selected)
        self.btn_remove = QtWidgets.QPushButton(u"移除", left_card)
        self.btn_remove.setObjectName("DangerBtn")
        self.btn_remove.setCursor(CURSOR_HAND)
        self.btn_remove.clicked.connect(self.remove_selected)
        lf_btns.addWidget(self.btn_reindex, 1)
        lf_btns.addWidget(self.btn_remove)
        l_lay.addLayout(lf_btns)
        body.addWidget(left_card)

        # 右侧结果卡 + 预览卡
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(12)

        res_card = Card(self)
        rc_lay = QtWidgets.QVBoxLayout(res_card)
        rc_lay.setContentsMargins(12, 10, 12, 10)
        self.result_count = QtWidgets.QLabel(u"输入关键词开始搜索", res_card)
        self.result_count.setObjectName("Muted")
        rc_lay.addWidget(self.result_count)

        self.model = ResultTableModel(self)
        self.table = QtWidgets.QTableView(res_card)
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(SELECT_ROWS)
        self.table.setSelectionMode(SINGLE_SELECTION)
        self.table.setEditTriggers(NO_EDIT)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setContextMenuPolicy(CUSTOM_CTX_MENU)
        self.table.customContextMenuRequested.connect(self._show_ctx_menu)
        self.table.doubleClicked.connect(self._open_selected)
        self.table.selectionModel().currentRowChanged.connect(self._on_row_selected)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, RESIZE_FIXED)
        hdr.resizeSection(0, 64)
        hdr.setSectionResizeMode(1, RESIZE_INTERACTIVE)
        hdr.resizeSection(1, 210)
        hdr.setSectionResizeMode(2, RESIZE_STRETCH)
        hdr.setSectionResizeMode(3, RESIZE_INTERACTIVE)
        hdr.resizeSection(3, 180)
        rc_lay.addWidget(self.table, 1)
        right.addWidget(res_card, 3)

        # 预览卡
        pv_card = Card(self)
        pv_lay = QtWidgets.QVBoxLayout(pv_card)
        pv_lay.setContentsMargins(14, 10, 14, 10)
        pv_lay.setSpacing(6)
        pv_top = QtWidgets.QHBoxLayout()
        self.pv_title = QtWidgets.QLabel(u"预览", pv_card)
        self.pv_title.setObjectName("SectionTitle")
        self.btn_open = QtWidgets.QPushButton(u"打开文件", pv_card)
        self.btn_open.setObjectName("PrimaryBtn")
        self.btn_open.setCursor(CURSOR_HAND)
        self.btn_open.clicked.connect(self._open_selected)
        self.btn_copy = QtWidgets.QPushButton(u"复制路径", pv_card)
        self.btn_copy.setObjectName("SecondaryBtn")
        self.btn_copy.setCursor(CURSOR_HAND)
        self.btn_copy.clicked.connect(self._copy_selected_path)
        pv_top.addWidget(self.pv_title, 1)
        pv_top.addWidget(self.btn_open)
        pv_top.addWidget(self.btn_copy)
        pv_lay.addLayout(pv_top)

        self.pv_text = QtWidgets.QTextEdit(pv_card)
        self.pv_text.setReadOnly(True)
        self.pv_text.setFixedHeight(88)
        pv_lay.addWidget(self.pv_text)
        right.addWidget(pv_card, 1)

        body.addLayout(right, 1)
        root.addLayout(body, 1)

    def apply_mode(self, mode):
        self._mode = mode

    def focus_search(self):
        self.search_input.setFocus()
        self.search_input.selectAll()

    def clear_search(self):
        self.search_input.clear()
        self._all_results = []
        self.model.set_rows([])
        self.result_count.setText(u"输入关键词开始搜索")
        self.pv_title.setText(u"预览")
        self.pv_text.clear()

    def refresh_folders(self):
        self.folder_list.clear()
        folders = self.store.list_folders()
        for f in folders:
            name = Path(f["path"]).name or f["path"]
            cnt = f.get("count", f.get("documents", 0))
            item = QtWidgets.QListWidgetItem(u"%s  (%d)" % (name, cnt))
            item.setData(QtCore.Qt.UserRole, f["path"])
            item.setToolTip(f["path"])
            self.folder_list.addItem(item)
        st = self.store.stats()
        mb = st["db_bytes"] / (1024.0 * 1024.0)
        self.summary_lbl.setText(
            u"%d 篇文档 · %d 文件夹 · %.1f MB" % (st["documents"], st["directories"], mb))

    def _render_recent(self):
        while self.recent_bar.count():
            it = self.recent_bar.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not self._recent:
            return
        lbl = QtWidgets.QLabel(u"最近：", self)
        lbl.setObjectName("Faint")
        self.recent_bar.addWidget(lbl)
        for q in self._recent:
            btn = QtWidgets.QPushButton(q, self)
            btn.setObjectName("ChipBtn")
            btn.setCursor(CURSOR_HAND)
            btn.clicked.connect(lambda checked=False, kw=q: self._use_recent(kw))
            self.recent_bar.addWidget(btn)
        self.recent_bar.addStretch(1)

    def _use_recent(self, kw):
        self.search_input.setText(kw)
        self.run_search()

    def _on_text_changed(self, text):
        if not text.strip():
            self._all_results = []
            self.model.set_rows([])
            self.result_count.setText(u"输入关键词开始搜索")

    def _on_filter_changed(self, key):
        self._filter = key
        self._apply_filter()

    def run_search(self):
        q = self.search_input.text().strip()
        if not q:
            self.clear_search()
            return
        if q not in self._recent:
            self._recent = [q] + [x for x in self._recent if x != q][:7]
            save_setting("recent", self._recent)
            self._render_recent()
        self._all_results = self.store.search(q, limit=200)
        self._apply_filter()

    def _apply_filter(self):
        rows = self._all_results
        if self._filter == "file":
            rows = [r for r in rows if not r.get("is_dir")]
        elif self._filter == "dir":
            rows = [r for r in rows if r.get("is_dir")]
        self.model.set_rows(rows)
        self.result_count.setText(u"共 %d 条匹配结果" % len(rows))
        if rows:
            self.table.selectRow(0)
            self._show_preview(rows[0])

    def _on_row_selected(self, current, previous):
        if current.isValid():
            item = self.model.row_at(current.row())
            if item:
                self._show_preview(item)

    def _show_preview(self, item):
        pal = get_palette(self._mode)
        self.pv_title.setText(Path(item["path"]).name)
        snip = html.escape(item.get("snippet") or item["path"])
        snip = snip.replace("[[", '<span style="color:%s;font-weight:700;">' % pal["accent"])
        snip = snip.replace("]]", "</span>")
        self.pv_text.setHtml(
            '<div style="color:%s;font-size:12px;margin-bottom:4px;">%s</div><div>%s</div>'
            % (pal["muted"], html.escape(item["path"]), snip))

    def _selected_item(self):
        idx = self.table.currentIndex()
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
        menu.exec(self.table.viewport().mapToGlobal(pos)) if hasattr(menu, "exec") else menu.exec_(self.table.viewport().mapToGlobal(pos))

    def choose_folder(self):
        if self._busy:
            return
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, u"选择要索引的文件夹")
        if folder:
            self._start_index([folder])

    def reindex_selected(self):
        if self._busy:
            return
        item = self.folder_list.currentItem()
        if item is not None:
            targets = [item.data(QtCore.Qt.UserRole)]
        else:
            targets = [f["path"] for f in self.store.list_folders()]
        if targets:
            self._start_index(targets)

    def remove_selected(self):
        if self._busy:
            return
        item = self.folder_list.currentItem()
        if item is None:
            return
        path = item.data(QtCore.Qt.UserRole)
        self.store.remove_folder(path)
        self.refresh_folders()
        self.index_updated.emit()

    def _set_busy(self, busy):
        self._busy = busy
        for w in (self.btn_add, self.btn_reindex, self.btn_remove):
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
                QtCore.QTimer.singleShot(0, self._on_index_done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_index_done(self):
        self._set_busy(False)
        self.refresh_folders()
        self.index_updated.emit()
        self.status_changed.emit(u"索引已更新")
        if self.search_input.text().strip():
            self.run_search()
