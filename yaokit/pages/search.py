# -*- coding: utf-8 -*-
"""本地全文检索页：1:1 还原「空态 Hero + 双行卡片结果列表 + 贴边预览区」视觉。"""
import html
import threading
from pathlib import Path

from yaokit.core.store import open_path, reveal_path
from yaokit.paths import load_settings, save_setting
from yaokit.ui.qt import (
    ALIGN_CENTER, ALIGN_LEFT, ALIGN_RIGHT, ALIGN_VCENTER, CURSOR_HAND,
    CUSTOM_CTX_MENU, DISPLAY_ROLE, ELIDE_MIDDLE, SINGLE_SELECTION,
    TOOLTIP_ROLE, USER_ROLE, QAction, QtCore, QtGui, QtWidgets, Signal,
)
from yaokit.ui.theme import get_palette
from yaokit.ui.widgets import Card, SegmentedControl, tinted_icon


def _fmt_size(size_bytes):
    if size_bytes < 1024:
        return "%d B" % size_bytes
    if size_bytes < 1024 * 1024:
        return "%.1f KB" % (size_bytes / 1024.0)
    return "%.1f MB" % (size_bytes / (1024.0 * 1024.0))


class ResultListModel(QtCore.QAbstractListModel):
    """虚拟化检索结果列表模型：10,000 条结果渲染 < 1 ms。"""

    def __init__(self, parent=None):
        super(ResultListModel, self).__init__(parent)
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

    def data(self, index, role=DISPLAY_ROLE):
        if not index.isValid():
            return None
        item = self._rows[index.row()]
        if role == USER_ROLE:
            return item
        if role == TOOLTIP_ROLE:
            return item["path"]
        return None


class ResultRowDelegate(QtWidgets.QStyledItemDelegate):
    """双行柔和卡片风格结果项（无表头、左彩色徽章、主名+右路径、次行正文片段）。"""

    def __init__(self, get_mode, parent=None):
        super(ResultRowDelegate, self).__init__(parent)
        self._get_mode = get_mode

    def sizeHint(self, option, index):
        return QtCore.QSize(option.rect.width(), 58)

    def paint(self, painter, option, index):
        item = index.data(USER_ROLE)
        if not item:
            return
        pal = get_palette(self._get_mode())
        rect = option.rect.adjusted(6, 2, -6, -2)
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)

        selected = bool(option.state & QtWidgets.QStyle.State_Selected)
        hovered = bool(option.state & QtWidgets.QStyle.State_MouseOver)
        if selected:
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(pal["select"]))
            painter.drawRoundedRect(rect, 10, 10)
        elif hovered:
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(pal["hover"]))
            painter.drawRoundedRect(rect, 10, 10)

        # 左侧圆角类型徽章（文件夹 / MD / TXT）
        is_dir = bool(item.get("is_dir"))
        ext = (item.get("ext") or "").lstrip(".").upper()
        if is_dir:
            bg_c, fg_c, tag = pal["folder_soft"], pal["folder_color"], u"目录"
        elif ext in ("MD", "DOC", "DOCX", "PDF"):
            bg_c, fg_c, tag = pal["md_soft"], pal["md_color"], ext or u"文"
        else:
            bg_c, fg_c, tag = pal["txt_soft"], pal["txt_color"], ext or u"文"

        badge_rect = QtCore.QRect(rect.left() + 10, rect.top() + 11, 32, 32)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(bg_c))
        painter.drawRoundedRect(badge_rect, 8, 8)
        if is_dir:
            pm = tinted_icon("folder", 15, fg_c).pixmap(15, 15)
            painter.drawPixmap(badge_rect.center().x() - 7, badge_rect.center().y() - 7, pm)
        else:
            bf = QtGui.QFont(option.font)
            bf.setPixelSize(10)
            bf.setBold(True)
            painter.setFont(bf)
            painter.setPen(QtGui.QColor(fg_c))
            painter.drawText(badge_rect, ALIGN_CENTER, tag[:4])

        # 第一行：左侧加粗文件名 + 右侧淡灰父路径
        text_left = badge_rect.right() + 12
        text_right = rect.right() - 12
        avail_w = max(60, text_right - text_left)

        parent_txt = Path(item["path"]).parent.name or str(Path(item["path"]).parent)
        f_muted = QtGui.QFont(option.font)
        f_muted.setPixelSize(12)
        fm_muted = QtGui.QFontMetrics(f_muted)
        parent_elided = fm_muted.elidedText(parent_txt, ELIDE_MIDDLE, min(180, avail_w // 3))
        parent_w = fm_muted.horizontalAdvance(parent_elided)

        f_name = QtGui.QFont(option.font)
        f_name.setPixelSize(13)
        f_name.setBold(True)
        fm_name = QtGui.QFontMetrics(f_name)
        name_elided = fm_name.elidedText(
            Path(item["path"]).name, ELIDE_MIDDLE, max(40, avail_w - parent_w - 14))

        row1 = QtCore.QRect(text_left, rect.top() + 8, avail_w, 20)
        painter.setFont(f_name)
        painter.setPen(QtGui.QColor(pal["text"]))
        painter.drawText(row1, ALIGN_LEFT | ALIGN_VCENTER, name_elided)
        painter.setFont(f_muted)
        painter.setPen(QtGui.QColor(pal["faint"]))
        painter.drawText(row1, ALIGN_RIGHT | ALIGN_VCENTER, parent_elided)

        # 第二行：正文命中片段
        snip = (item.get("snippet") or item["path"]).replace("[[", u"【").replace("]]", u"】")
        snip = " ".join(snip.split())
        snip_elided = fm_muted.elidedText(snip, ELIDE_MIDDLE, avail_w)
        row2 = QtCore.QRect(text_left, rect.top() + 30, avail_w, 18)
        painter.setPen(QtGui.QColor(pal["muted"]))
        painter.drawText(row2, ALIGN_LEFT | ALIGN_VCENTER, snip_elided)
        painter.restore()


class _SearchInputBox(QtWidgets.QFrame):
    """带放大镜图标与右侧 Ctrl F 徽章的圆角搜索框。"""

    submitted = Signal()
    text_changed = Signal(str)

    def __init__(self, placeholder, show_kbd=True, parent=None):
        super(_SearchInputBox, self).__init__(parent)
        self.setObjectName("SearchBox")
        self.setFixedHeight(44 if show_kbd else 40)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 10, 0)
        lay.setSpacing(10)

        self.icon_lbl = QtWidgets.QLabel(self)
        self.edit = QtWidgets.QLineEdit(self)
        self.edit.setObjectName("BareInput")
        self.edit.setPlaceholderText(placeholder)
        self.edit.setClearButtonEnabled(True)
        self.edit.returnPressed.connect(self.submitted.emit)
        self.edit.textChanged.connect(self.text_changed.emit)
        self.edit.installEventFilter(self)

        lay.addWidget(self.icon_lbl)
        lay.addWidget(self.edit, 1)
        if show_kbd:
            kbd = QtWidgets.QLabel("Ctrl F", self)
            kbd.setObjectName("KbdHint")
            lay.addWidget(kbd)

    def eventFilter(self, obj, event):
        if obj is self.edit:
            t = event.type()
            if t == QtCore.QEvent.FocusIn:
                self.setProperty("focused", "true")
                self.style().unpolish(self)
                self.style().polish(self)
            elif t == QtCore.QEvent.FocusOut:
                self.setProperty("focused", "false")
                self.style().unpolish(self)
                self.style().polish(self)
        return super(_SearchInputBox, self).eventFilter(obj, event)

    def apply_mode(self, mode):
        pal = get_palette(mode)
        self.icon_lbl.setPixmap(tinted_icon("search", 16, pal["muted"]).pixmap(16, 16))


class SearchPage(QtWidgets.QWidget):
    """文件检索页（空态 Hero + 结果态双态切换）。"""

    status_changed = Signal(str)
    busy_changed = Signal(bool)
    index_updated = Signal()

    def __init__(self, store, parent=None):
        super(SearchPage, self).__init__(parent)
        self.store = store
        self._all_results = []
        self._filter = "all"
        self._busy = False
        self._recent = list(load_settings().get("recent") or [])[:6]
        self._mode = "light"
        self._syncing = False
        self._build()
        self.refresh_folders()

    def _build(self):
        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(28, 16, 28, 20)
        outer.setSpacing(20)

        # ---- 左侧：索引文件夹大白卡 ----
        left_card = Card(self)
        left_card.setFixedWidth(244)
        l_lay = QtWidgets.QVBoxLayout(left_card)
        l_lay.setContentsMargins(16, 16, 16, 16)
        l_lay.setSpacing(10)

        lf_top = QtWidgets.QHBoxLayout()
        lf_title = QtWidgets.QLabel(u"索引文件夹", left_card)
        lf_title.setObjectName("SectionTitle")
        self.folder_count_lbl = QtWidgets.QLabel(u"0 个", left_card)
        self.folder_count_lbl.setObjectName("Faint")
        self.btn_add = QtWidgets.QPushButton(left_card)
        self.btn_add.setObjectName("IconBtn")
        self.btn_add.setCursor(CURSOR_HAND)
        self.btn_add.setToolTip(u"添加文件夹")
        self.btn_add.clicked.connect(self.choose_folder)
        lf_top.addWidget(lf_title)
        lf_top.addSpacing(4)
        lf_top.addWidget(self.folder_count_lbl)
        lf_top.addStretch(1)
        lf_top.addWidget(self.btn_add)
        l_lay.addLayout(lf_top)

        self.folder_list = QtWidgets.QListWidget(left_card)
        self.folder_list.setSpacing(4)
        l_lay.addWidget(self.folder_list, 1)

        self.empty_folder_hint = QtWidgets.QLabel(
            u"还没有索引文件夹\n点右上角 + 添加", left_card)
        self.empty_folder_hint.setObjectName("Faint")
        self.empty_folder_hint.setAlignment(ALIGN_CENTER)
        l_lay.addWidget(self.empty_folder_hint)

        size_row = QtWidgets.QHBoxLayout()
        s_k = QtWidgets.QLabel(u"索引占用", left_card)
        s_k.setObjectName("Faint")
        self.db_size_lbl = QtWidgets.QLabel("0 KB", left_card)
        self.db_size_lbl.setObjectName("Muted")
        size_row.addWidget(s_k)
        size_row.addStretch(1)
        size_row.addWidget(self.db_size_lbl)
        l_lay.addLayout(size_row)

        lf_btns = QtWidgets.QHBoxLayout()
        lf_btns.setSpacing(8)
        self.btn_reindex = QtWidgets.QPushButton(u"更新索引", left_card)
        self.btn_reindex.setObjectName("SecondaryBtn")
        self.btn_reindex.setCursor(CURSOR_HAND)
        self.btn_reindex.clicked.connect(self.reindex_selected)
        self.btn_more = QtWidgets.QPushButton(left_card)
        self.btn_more.setObjectName("IconBtn")
        self.btn_more.setCursor(CURSOR_HAND)
        self.btn_more.setToolTip(u"更多操作")
        self.btn_more.clicked.connect(self._show_folder_menu)
        lf_btns.addWidget(self.btn_reindex, 1)
        lf_btns.addWidget(self.btn_more)
        l_lay.addLayout(lf_btns)
        outer.addWidget(left_card)

        # ---- 右侧：双态堆栈（0 = Hero 空态，1 = 结果态） ----
        self.right_stack = QtWidgets.QStackedWidget(self)
        self.right_stack.addWidget(self._build_hero_pane())
        self.right_stack.addWidget(self._build_results_pane())
        outer.addWidget(self.right_stack, 1)

    def _build_hero_pane(self):
        pane = QtWidgets.QWidget(self)
        lay = QtWidgets.QVBoxLayout(pane)
        lay.setContentsMargins(24, 0, 24, 0)
        lay.setSpacing(14)
        lay.addStretch(3)

        title = QtWidgets.QLabel(u"搜索你的本地文件", pane)
        title.setObjectName("HeroTitle")
        title.setAlignment(ALIGN_CENTER)
        sub = QtWidgets.QLabel(u"文件名、文件夹名、正文，一次搜完。只在本机，不联网。", pane)
        sub.setObjectName("Muted")
        sub.setAlignment(ALIGN_CENTER)
        lay.addWidget(title)
        lay.addWidget(sub)
        lay.addSpacing(8)

        box_row = QtWidgets.QHBoxLayout()
        box_row.addStretch(1)
        self.hero_box = _SearchInputBox(u"搜索文件、文件夹或正文", show_kbd=True, parent=pane)
        self.hero_box.setFixedWidth(520)
        self.hero_box.submitted.connect(self.run_search)
        self.hero_box.text_changed.connect(self._on_hero_changed)
        box_row.addWidget(self.hero_box)
        box_row.addStretch(1)
        lay.addLayout(box_row)

        # 「试试 合同 预算 报销」
        try_row = QtWidgets.QHBoxLayout()
        try_row.setSpacing(10)
        try_row.addStretch(1)
        t_lbl = QtWidgets.QLabel(u"试试", pane)
        t_lbl.setObjectName("Faint")
        try_row.addWidget(t_lbl)
        for kw in (u"合同", u"预算", u"报销"):
            btn = QtWidgets.QPushButton(kw, pane)
            btn.setObjectName("LinkBtn")
            btn.setCursor(CURSOR_HAND)
            btn.clicked.connect(lambda checked=False, w=kw: self._use_keyword(w))
            try_row.addWidget(btn)
        try_row.addStretch(1)
        lay.addLayout(try_row)

        # 最近搜索标签
        self.recent_row = QtWidgets.QHBoxLayout()
        self.recent_row.setSpacing(6)
        lay.addLayout(self.recent_row)
        self._render_recent()

        self.hero_stats = QtWidgets.QLabel("", pane)
        self.hero_stats.setObjectName("Faint")
        self.hero_stats.setAlignment(ALIGN_CENTER)
        lay.addSpacing(4)
        lay.addWidget(self.hero_stats)
        lay.addStretch(4)
        return pane

    def _build_results_pane(self):
        pane = QtWidgets.QWidget(self)
        lay = QtWidgets.QVBoxLayout(pane)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        head = QtWidgets.QHBoxLayout()
        t = QtWidgets.QLabel(u"文件检索", pane)
        t.setObjectName("PageTitle")
        self.summary_lbl = QtWidgets.QLabel("", pane)
        self.summary_lbl.setObjectName("Muted")
        head.addWidget(t)
        head.addStretch(1)
        head.addWidget(self.summary_lbl)
        lay.addLayout(head)

        self.top_box = _SearchInputBox(u"搜索文件名、文件夹名或正文", show_kbd=True, parent=pane)
        self.top_box.submitted.connect(self.run_search)
        self.top_box.text_changed.connect(self._on_top_changed)
        lay.addWidget(self.top_box)

        # 单张结果+预览融合大白卡
        card = Card(pane)
        c_lay = QtWidgets.QVBoxLayout(card)
        c_lay.setContentsMargins(0, 12, 0, 0)
        c_lay.setSpacing(8)

        rc_top = QtWidgets.QHBoxLayout()
        rc_top.setContentsMargins(16, 0, 16, 0)
        rc_title = QtWidgets.QLabel(u"搜索结果", card)
        rc_title.setObjectName("SectionTitle")
        self.result_count = QtWidgets.QLabel("", card)
        self.result_count.setObjectName("Faint")
        self.seg_filter = SegmentedControl(
            (("all", u"全部"), ("file", u"文件"), ("dir", u"文件夹")), "all", card)
        self.seg_filter.changed.connect(self._on_filter_changed)
        rc_top.addWidget(rc_title)
        rc_top.addSpacing(6)
        rc_top.addWidget(self.result_count)
        rc_top.addStretch(1)
        rc_top.addWidget(self.seg_filter)
        c_lay.addLayout(rc_top)

        self.model = ResultListModel(self)
        self.list_view = QtWidgets.QListView(card)
        self.list_view.setModel(self.model)
        self.list_view.setItemDelegate(ResultRowDelegate(lambda: self._mode, self.list_view))
        self.list_view.setSelectionMode(SINGLE_SELECTION)
        self.list_view.setMouseTracking(True)
        self.list_view.setContextMenuPolicy(CUSTOM_CTX_MENU)
        self.list_view.customContextMenuRequested.connect(self._show_ctx_menu)
        self.list_view.doubleClicked.connect(self._open_selected)
        self.list_view.selectionModel().currentRowChanged.connect(self._on_row_selected)
        c_lay.addWidget(self.list_view, 1)

        # 卡片底部贴边预览区
        pv_box = QtWidgets.QFrame(card)
        pv_box.setObjectName("PreviewBox")
        pv_lay = QtWidgets.QVBoxLayout(pv_box)
        pv_lay.setContentsMargins(16, 10, 16, 12)
        pv_lay.setSpacing(6)

        pv_top = QtWidgets.QHBoxLayout()
        self.pv_title = QtWidgets.QLabel(u"预览", pv_box)
        self.pv_title.setObjectName("SectionTitle")
        self.pv_path = QtWidgets.QLabel("", pv_box)
        self.pv_path.setObjectName("Faint")
        self.btn_open = QtWidgets.QPushButton(u"打开文件", pv_box)
        self.btn_open.setObjectName("PrimaryBtn")
        self.btn_open.setCursor(CURSOR_HAND)
        self.btn_open.clicked.connect(self._open_selected)
        self.btn_copy = QtWidgets.QPushButton(u"复制路径", pv_box)
        self.btn_copy.setObjectName("SecondaryBtn")
        self.btn_copy.setCursor(CURSOR_HAND)
        self.btn_copy.clicked.connect(self._copy_selected_path)
        pv_top.addWidget(self.pv_title)
        pv_top.addSpacing(8)
        pv_top.addWidget(self.pv_path, 1)
        pv_top.addWidget(self.btn_open)
        pv_top.addWidget(self.btn_copy)
        pv_lay.addLayout(pv_top)

        self.pv_text = QtWidgets.QTextEdit(pv_box)
        self.pv_text.setReadOnly(True)
        self.pv_text.setFixedHeight(64)
        pv_lay.addWidget(self.pv_text)
        c_lay.addWidget(pv_box)

        lay.addWidget(card, 1)
        return pane

    @property
    def search_input(self):
        return self.top_box.edit if self.right_stack.currentIndex() == 1 else self.hero_box.edit

    def apply_mode(self, mode):
        self._mode = mode
        pal = get_palette(mode)
        self.btn_add.setIcon(tinted_icon("plus", 16, pal["muted"]))
        self.btn_more.setIcon(tinted_icon("dots", 15, pal["muted"]))
        self.hero_box.apply_mode(mode)
        self.top_box.apply_mode(mode)
        self.list_view.viewport().update()

    def focus_search(self):
        ed = self.search_input
        ed.setFocus()
        ed.selectAll()

    def clear_search(self):
        self._syncing = True
        self.hero_box.edit.clear()
        self.top_box.edit.clear()
        self._syncing = False
        self._all_results = []
        self.model.set_rows([])
        self.right_stack.setCurrentIndex(0)
        self.pv_title.setText(u"预览")
        self.pv_path.setText("")
        self.pv_text.clear()

    def refresh_folders(self):
        self.folder_list.clear()
        folders = self.store.list_folders()
        self.folder_count_lbl.setText(u"%d 个" % len(folders))
        self.empty_folder_hint.setVisible(len(folders) == 0)
        self.folder_list.setVisible(len(folders) > 0)
        for f in folders:
            name = Path(f["path"]).name or f["path"]
            cnt = f.get("count", f.get("documents", 0))
            item = QtWidgets.QListWidgetItem(u"  %s    %d" % (name, cnt))
            item.setData(USER_ROLE, f["path"])
            item.setToolTip(f["path"])
            self.folder_list.addItem(item)
        st = self.store.stats()
        sz = _fmt_size(st["db_bytes"])
        self.db_size_lbl.setText(sz)
        self.hero_stats.setText(
            u"已索引 %d 篇文档 · %d 个文件夹 · %s" % (st["documents"], st["directories"], sz))
        self.summary_lbl.setText(
            u"%d 篇文档 · %d 文件夹 · %s" % (st["documents"], st["directories"], sz))

    def _render_recent(self):
        while self.recent_row.count():
            it = self.recent_row.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not self._recent:
            return
        self.recent_row.addStretch(1)
        lbl = QtWidgets.QLabel(u"最近", self)
        lbl.setObjectName("Faint")
        self.recent_row.addWidget(lbl)
        for q in self._recent:
            btn = QtWidgets.QPushButton(q, self)
            btn.setObjectName("ChipBtn")
            btn.setCursor(CURSOR_HAND)
            btn.clicked.connect(lambda checked=False, kw=q: self._use_keyword(kw))
            self.recent_row.addWidget(btn)
        self.recent_row.addStretch(1)

    def _use_keyword(self, kw):
        self._syncing = True
        self.hero_box.edit.setText(kw)
        self.top_box.edit.setText(kw)
        self._syncing = False
        self.run_search()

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

    def _on_filter_changed(self, key):
        self._filter = key
        self._apply_filter()

    def run_search(self):
        q = self.search_input.text().strip()
        if not q:
            self.clear_search()
            return
        self._syncing = True
        self.hero_box.edit.setText(q)
        self.top_box.edit.setText(q)
        self._syncing = False
        if q not in self._recent:
            self._recent = [q] + [x for x in self._recent if x != q][:5]
            save_setting("recent", self._recent)
            self._render_recent()
        self._all_results = self.store.search(q, limit=200)
        self.right_stack.setCurrentIndex(1)
        self._apply_filter()

    def _apply_filter(self):
        rows = self._all_results
        if self._filter == "file":
            rows = [r for r in rows if not r.get("is_dir")]
        elif self._filter == "dir":
            rows = [r for r in rows if r.get("is_dir")]
        self.model.set_rows(rows)
        self.result_count.setText(u"%d 条" % len(rows))
        if rows:
            idx = self.model.index(0, 0)
            self.list_view.setCurrentIndex(idx)
            self._show_preview(rows[0])

    def _on_row_selected(self, current, previous):
        if current.isValid():
            item = self.model.row_at(current.row())
            if item:
                self._show_preview(item)

    def _show_preview(self, item):
        pal = get_palette(self._mode)
        self.pv_title.setText(Path(item["path"]).name)
        self.pv_path.setText(str(Path(item["path"]).parent))
        snip = html.escape(item.get("snippet") or item["path"])
        snip = snip.replace(
            "[[", '<span style="background:%s;color:%s;font-weight:600;">' % (pal["hl_bg"], pal["hl_fg"]))
        snip = snip.replace("]]", "</span>")
        self.pv_text.setHtml('<div style="line-height:1.5;">%s</div>' % snip)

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
        a_add = QAction(u"添加文件夹", menu)
        a_re = QAction(u"更新选中索引", menu)
        a_rm = QAction(u"移除选中文件夹", menu)
        a_add.triggered.connect(self.choose_folder)
        a_re.triggered.connect(self.reindex_selected)
        a_rm.triggered.connect(self.remove_selected)
        menu.addAction(a_add)
        menu.addAction(a_re)
        menu.addSeparator()
        menu.addAction(a_rm)
        gpos = self.btn_more.mapToGlobal(QtCore.QPoint(0, self.btn_more.height()))
        menu.exec(gpos) if hasattr(menu, "exec") else menu.exec_(gpos)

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
        targets = ([item.data(USER_ROLE)] if item is not None
                   else [f["path"] for f in self.store.list_folders()])
        if targets:
            self._start_index(targets)

    def remove_selected(self):
        if self._busy:
            return
        item = self.folder_list.currentItem()
        if item is None:
            return
        self.store.remove_folder(item.data(USER_ROLE))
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
                QtCore.QTimer.singleShot(0, self._on_index_done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_index_done(self):
        self._set_busy(False)
        self.refresh_folders()
        self.index_updated.emit()
        self.status_changed.emit(u"索引已更新")
        if self.search_input.text().strip():
            self.run_search()
