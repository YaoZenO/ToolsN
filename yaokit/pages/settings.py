# -*- coding: utf-8 -*-
"""设置页：820px 主栏（索引库路径/占用/清理 + 关于 2×2 网格 + 平台落款）。"""
from yaokit.core.store import open_path
from yaokit.paths import APP_NAME, APP_VERSION, ICONS_DIR, IS_MACOS, IS_WINDOWS, human_size
from yaokit.ui.qt import CURSOR_HAND, KEEP_ASPECT, SMOOTH_TRANSFORM, QtGui, QtWidgets, Signal
from yaokit.ui.theme import get_palette
from yaokit.ui.widgets import Card, InfoHint, tinted_pixmap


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
        self._mode = "light"
        self._build()

    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 24)
        root.setSpacing(0)

        t = QtWidgets.QLabel(u"设置", self)
        t.setObjectName("PageTitle")
        t.setFixedHeight(34)
        sub = QtWidgets.QLabel(u"索引库位置、占用与清理", self)
        sub.setObjectName("PageSub")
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

        # ---- 索引库卡片 ----
        self.db_card = Card(col_widget)
        db_lay = QtWidgets.QVBoxLayout(self.db_card)
        db_lay.setContentsMargins(20, 20, 20, 23)
        db_lay.setSpacing(0)

        top_row = QtWidgets.QHBoxLayout()
        top_row.setSpacing(0)
        lbl = QtWidgets.QLabel(u"索引库", self.db_card)
        lbl.setObjectName("CardTitle")
        self.db_hint = InfoHint(self.DB_TIP, self.db_card)
        self.meta_lbl = QtWidgets.QLabel("", self.db_card)
        self.meta_lbl.setObjectName("TinyMuted")
        top_row.addWidget(lbl)
        top_row.addSpacing(4)
        top_row.addWidget(self.db_hint)
        top_row.addStretch(1)
        top_row.addWidget(self.meta_lbl)
        db_lay.addLayout(top_row)
        db_lay.addSpacing(12)

        path_box = QtWidgets.QFrame(self.db_card)
        path_box.setObjectName("PathRow")
        pb_lay = QtWidgets.QHBoxLayout(path_box)
        pb_lay.setContentsMargins(10, 8, 10, 8)
        pb_lay.setSpacing(8)
        self.path_icon = QtWidgets.QLabel(path_box)
        self.path_icon.setFixedSize(14, 14)
        self.path_lbl = QtWidgets.QLabel(str(self.store.db_path), path_box)
        self.path_lbl.setObjectName("MonoPath")
        self.btn_copy = QtWidgets.QPushButton(u"复制路径", path_box)
        self.btn_copy.setObjectName("GhostRowBtn")
        self.btn_copy.setCursor(CURSOR_HAND)
        self.btn_copy.clicked.connect(self._copy_db_path)
        pb_lay.addWidget(self.path_icon)
        pb_lay.addWidget(self.path_lbl, 1)
        pb_lay.addWidget(self.btn_copy)
        db_lay.addWidget(path_box)
        db_lay.addSpacing(10)

        note = QtWidgets.QLabel(
            u"索引只记录文件位置和正文片段，不会复制或移动原文件。", self.db_card)
        note.setObjectName("SmallMuted")
        db_lay.addWidget(note)
        db_lay.addSpacing(14)

        btns = QtWidgets.QHBoxLayout()
        btns.setSpacing(8)
        self.btn_open_dir = QtWidgets.QPushButton(u"打开所在文件夹", self.db_card)
        self.btn_open_dir.setObjectName("SecondaryBtn")
        self.btn_open_dir.setCursor(CURSOR_HAND)
        self.btn_open_dir.clicked.connect(lambda: open_path(self.store.db_path.parent))

        self.btn_clear = QtWidgets.QPushButton(u"清空索引", self.db_card)
        self.btn_clear.setObjectName("DangerBtn")
        self.btn_clear.setCursor(CURSOR_HAND)
        self.btn_clear.clicked.connect(self._clear_index)

        btns.addWidget(self.btn_open_dir)
        btns.addWidget(self.btn_clear)
        btns.addStretch(1)
        db_lay.addLayout(btns)
        col.addWidget(self.db_card)
        col.addSpacing(16)

        # ---- 关于卡片 ----
        self.about_card = Card(col_widget)
        ab_lay = QtWidgets.QVBoxLayout(self.about_card)
        ab_lay.setContentsMargins(20, 20, 20, 23)
        ab_lay.setSpacing(0)

        ab_top = QtWidgets.QHBoxLayout()
        ab_t = QtWidgets.QLabel(u"关于", self.about_card)
        ab_t.setObjectName("CardTitle")
        ab_v = QtWidgets.QLabel("v%s" % APP_VERSION, self.about_card)
        ab_v.setObjectName("TinyMuted")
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
            kl = QtWidgets.QLabel(k, self.about_card)
            kl.setObjectName("TinyMuted")
            vl = QtWidgets.QLabel(v, self.about_card)
            vl.setObjectName("BodyText")
            cell.addWidget(kl)
            cell.addWidget(vl)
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
        foot = QtWidgets.QLabel("%s · %s %s" % (plat, APP_NAME, APP_VERSION), col_widget)
        foot.setObjectName("TinyMuted")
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

    def apply_mode(self, mode):
        self._mode = "dark" if mode == "dark" else "light"
        pal = get_palette(self._mode)
        self.db_card.apply_mode(self._mode)
        self.about_card.apply_mode(self._mode)
        self.db_hint.apply_mode(self._mode)
        self.path_icon.setPixmap(tinted_pixmap("folder", 14, pal["muted"]))
        w11 = ICONS_DIR / "windows11_12.png"
        if IS_WINDOWS and w11.is_file():
            self.plat_icon.setPixmap(
                QtGui.QPixmap(str(w11)).scaled(12, 12, KEEP_ASPECT, SMOOTH_TRANSFORM))
        else:
            self.plat_icon.setVisible(False)

    def _copy_db_path(self):
        QtWidgets.QApplication.clipboard().setText(str(self.store.db_path))

    def _clear_index(self):
        reply = QtWidgets.QMessageBox.question(
            self, u"清空索引",
            u"清空索引库里的全部记录？\n\n文件夹里的原文件不会被删除。")
        if reply == QtWidgets.QMessageBox.Yes:
            self.store.clear()
            self.refresh()
            self.index_cleared.emit()
