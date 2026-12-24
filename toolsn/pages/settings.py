# -*- coding: utf-8 -*-
"""设置页：820px 主栏（索引库路径/占用/清理 + 关于 2×2 网格 + 平台落款，零 QSS 重解析）。"""
from toolsn.core.store import open_path
from toolsn.paths import (
    APP_NAME, APP_VERSION, ICONS_DIR, IS_MACOS, IS_WINDOWS, human_size,
    load_settings, save_setting,
)
from toolsn.ui.qt import KEEP_ASPECT, SMOOTH_TRANSFORM, QtGui, QtWidgets, Signal
from toolsn.ui.theme import current_palette
from toolsn.ui.widgets import ActionButton, Card, InfoHint, ThemedBox, ThemedLabel, tinted_pixmap


class SettingsPage(QtWidgets.QWidget):
    """设置页。"""

    index_cleared = Signal()

    DB_TIP = (
        u"索引库是本机的一个数据库文件，记录哪些文件夹建过索引、"
        u"每篇文档的位置和正文片段。它不会复制或移动原文件，删掉它只会让检索结果变空。"
    )

    def __init__(self, store, parent=None):
        super(SettingsPage, self).__init__(parent)
        self.store = store
        self._build()

    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 24)
        root.setSpacing(0)

        t = ThemedLabel(u"设置", "PageTitle", self)
        t.setFixedHeight(34)
        sub = ThemedLabel(u"索引库位置、占用与清理", "PageSub", self)
        root.addWidget(t)
        root.addSpacing(7)
        root.addWidget(sub)
        root.addSpacing(20)

        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        col_widget = QtWidgets.QWidget(self)
        col_widget.setMaximumWidth(820)
        col = QtWidgets.QVBoxLayout(col_widget)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        self.db_card = Card(col_widget)
        db_lay = QtWidgets.QVBoxLayout(self.db_card)
        db_lay.setContentsMargins(20, 20, 20, 23)
        db_lay.setSpacing(0)

        top_row = QtWidgets.QHBoxLayout()
        top_row.setSpacing(0)
        lbl = ThemedLabel(u"索引库", "CardTitle", self.db_card)
        self.db_hint = InfoHint(self.DB_TIP, self.db_card)
        self.meta_lbl = ThemedLabel("", "TinyMuted", self.db_card)
        top_row.addWidget(lbl)
        top_row.addSpacing(4)
        top_row.addWidget(self.db_hint)
        top_row.addStretch(1)
        top_row.addWidget(self.meta_lbl)
        db_lay.addLayout(top_row)
        db_lay.addSpacing(12)

        path_box = ThemedBox(kind="path", parent=self.db_card)
        pb_lay = QtWidgets.QHBoxLayout(path_box)
        pb_lay.setContentsMargins(10, 8, 10, 8)
        pb_lay.setSpacing(8)
        self.path_icon = QtWidgets.QLabel(path_box)
        self.path_icon.setFixedSize(14, 14)
        self.path_lbl = ThemedLabel(str(self.store.db_path), "MonoPath", path_box)
        self.btn_copy = ActionButton(u"复制路径", kind="ghost_row", parent=path_box)
        self.btn_copy.clicked.connect(self._copy_db_path)
        pb_lay.addWidget(self.path_icon)
        pb_lay.addWidget(self.path_lbl, 1)
        pb_lay.addWidget(self.btn_copy)
        db_lay.addWidget(path_box)
        db_lay.addSpacing(10)

        note = ThemedLabel(u"索引只记录文件位置和正文片段，不会复制或移动原文件。", "SmallMuted", self.db_card)
        db_lay.addWidget(note)
        db_lay.addSpacing(14)

        btns = QtWidgets.QHBoxLayout()
        btns.setSpacing(8)
        self.btn_open_dir = ActionButton(u"打开所在文件夹", kind="secondary", parent=self.db_card)
        self.btn_open_dir.clicked.connect(lambda: open_path(self.store.db_path.parent))

        self.btn_clear = ActionButton(u"清空索引", kind="danger", parent=self.db_card)
        self.btn_clear.clicked.connect(self._clear_index)

        btns.addWidget(self.btn_open_dir)
        btns.addWidget(self.btn_clear)
        btns.addStretch(1)
        db_lay.addLayout(btns)
        col.addWidget(self.db_card)
        col.addSpacing(16)

        self.date_card = Card(col_widget)
        date_lay = QtWidgets.QVBoxLayout(self.date_card)
        date_lay.setContentsMargins(20, 20, 20, 23)
        date_lay.setSpacing(0)
        date_top = QtWidgets.QHBoxLayout()
        date_top.addWidget(ThemedLabel(u"日期文件夹", "CardTitle", self.date_card))
        date_top.addStretch(1)
        date_lay.addLayout(date_top)
        date_lay.addSpacing(8)
        date_note = ThemedLabel(
            u"登记一个根目录后，每次打开 ToolsN 会检查它下面以日期开头的文件夹"
            u"（如 20261224、20261224_项目资料）：里面有了更新的文件，"
            u"名字里的日期会自动跟上，后面的名字不动。",
            "SmallMuted", self.date_card)
        date_note.setWordWrap(True)
        date_lay.addWidget(date_note)
        date_lay.addSpacing(12)
        self.date_roots_lbl = ThemedLabel("", "MonoPath", self.date_card)
        self.date_roots_lbl.setWordWrap(True)
        date_lay.addWidget(self.date_roots_lbl)
        date_lay.addSpacing(12)
        date_btns = QtWidgets.QHBoxLayout()
        date_btns.setSpacing(8)
        self.btn_add_root = ActionButton(u"添加根目录", kind="secondary", parent=self.date_card)
        self.btn_add_root.clicked.connect(self._add_date_root)
        self.btn_clear_roots = ActionButton(u"清空登记", kind="ghost_row", parent=self.date_card)
        self.btn_clear_roots.clicked.connect(self._clear_date_roots)
        date_btns.addWidget(self.btn_add_root)
        date_btns.addWidget(self.btn_clear_roots)
        date_btns.addStretch(1)
        date_lay.addLayout(date_btns)
        col.addWidget(self.date_card)
        col.addSpacing(16)

        self.about_card = Card(col_widget)
        ab_lay = QtWidgets.QVBoxLayout(self.about_card)
        ab_lay.setContentsMargins(20, 20, 20, 23)
        ab_lay.setSpacing(0)

        ab_top = QtWidgets.QHBoxLayout()
        ab_t = ThemedLabel(u"关于", "CardTitle", self.about_card)
        ab_v = ThemedLabel("v%s" % APP_VERSION, "TinyMuted", self.about_card)
        ab_top.addWidget(ab_t)
        ab_top.addStretch(1)
        ab_top.addWidget(ab_v)
        ab_lay.addLayout(ab_top)
        ab_lay.addSpacing(14)

        grid = QtWidgets.QGridLayout()
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(12)
        items = [
            (0, 0, u"运行方式", u"纯本地，不联网"),
            (0, 1, u"支持格式", u"Word、Excel、PPT、PDF、WPS、纯文本"),
            (1, 0, u"数据位置", u"只保存在这台电脑"),
            (1, 1, u"版本", "%s %s" % (APP_NAME, APP_VERSION)),
        ]
        for r, c, k, v in items:
            cell = QtWidgets.QVBoxLayout()
            cell.setSpacing(2)
            cell.addWidget(ThemedLabel(k, "TinyMuted", self.about_card))
            cell.addWidget(ThemedLabel(v, "BodyText", self.about_card))
            grid.addLayout(cell, r, c)
        ab_lay.addLayout(grid)
        col.addWidget(self.about_card)
        col.addSpacing(18)

        plat = "Windows 10 / 11" if IS_WINDOWS else ("macOS" if IS_MACOS else "Linux")
        foot_row = QtWidgets.QHBoxLayout()
        foot_row.setSpacing(6)
        foot_row.addStretch(1)
        self.plat_icon = QtWidgets.QLabel(col_widget)
        self.plat_icon.setFixedSize(12, 12)
        w11 = ICONS_DIR / "windows11_12.png"
        if IS_WINDOWS and w11.is_file():
            self.plat_icon.setPixmap(
                QtGui.QPixmap(str(w11)).scaled(12, 12, KEEP_ASPECT, SMOOTH_TRANSFORM))
        else:
            self.plat_icon.setVisible(False)
        foot = ThemedLabel("%s · %s %s" % (plat, APP_NAME, APP_VERSION), "TinyMuted", col_widget)
        foot_row.addWidget(self.plat_icon)
        foot_row.addWidget(foot)
        foot_row.addStretch(1)
        col.addLayout(foot_row)

        row.addWidget(col_widget, 1)
        row.addStretch(0)
        root.addLayout(row)
        root.addStretch(1)
        self.refresh()

    def refresh(self):
        st = self.store.stats()
        self.meta_lbl.setText(u"%d 篇文档 · %s" % (st["documents"], human_size(st["db_bytes"])))
        self.path_lbl.setText(str(self.store.db_path))
        roots = load_settings().get("date_folder_roots") or []
        self.date_roots_lbl.setText(
            u"\n".join(roots) if roots else u"尚未登记，自动校正不会运行。")

    def _add_date_root(self):
        chosen = QtWidgets.QFileDialog.getExistingDirectory(
            self, u"选择日期文件夹所在的根目录")
        if not chosen:
            return
        roots = list(load_settings().get("date_folder_roots") or [])
        if chosen not in roots:
            roots.append(chosen)
            save_setting("date_folder_roots", roots)
        self.refresh()

    def _clear_date_roots(self):
        save_setting("date_folder_roots", [])
        self.refresh()

    def apply_mode(self, mode):
        pal = current_palette()
        self.path_icon.setPixmap(tinted_pixmap("folder", 14, pal["muted"]))

    def _copy_db_path(self):
        QtWidgets.QApplication.clipboard().setText(str(self.store.db_path))

    def _clear_index(self):
        reply = QtWidgets.QMessageBox.question(
            self, u"清空索引",
            u"清空索引库里的全部记录？\n\n文件夹里的原文件不会被删除。")
        if reply == QtWidgets.QMessageBox.Yes:
            self.store.clear_all()
            self.refresh()
            self.index_cleared.emit()
