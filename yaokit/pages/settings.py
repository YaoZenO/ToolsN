# -*- coding: utf-8 -*-
"""设置页：索引库路径、占用、打开目录、清空索引与关于信息。"""
from yaokit.core.store import open_path
from yaokit.paths import APP_NAME, APP_VERSION, IS_MACOS, IS_WINDOWS
from yaokit.ui.qt import CURSOR_HAND, QtWidgets, Signal
from yaokit.ui.theme import get_palette
from yaokit.ui.widgets import Card, tinted_icon


def _fmt_size(size_bytes):
    if size_bytes < 1024:
        return "%d B" % size_bytes
    if size_bytes < 1024 * 1024:
        return "%.1f KB" % (size_bytes / 1024.0)
    return "%.1f MB" % (size_bytes / (1024.0 * 1024.0))


class SettingsPage(QtWidgets.QWidget):
    """设置页。"""

    index_cleared = Signal()

    def __init__(self, store, parent=None):
        super(SettingsPage, self).__init__(parent)
        self.store = store
        self._build()

    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(32, 24, 32, 24)
        root.setSpacing(18)

        t = QtWidgets.QLabel(u"设置", self)
        t.setObjectName("PageTitle")
        sub = QtWidgets.QLabel(u"索引库位置、占用与清理", self)
        sub.setObjectName("PageSub")
        root.addWidget(t)
        root.addWidget(sub)

        # 索引库卡片
        db_card = Card(self)
        db_lay = QtWidgets.QVBoxLayout(db_card)
        db_lay.setContentsMargins(22, 18, 22, 18)
        db_lay.setSpacing(12)

        top_row = QtWidgets.QHBoxLayout()
        lbl = QtWidgets.QLabel(u"索引库", db_card)
        lbl.setObjectName("SectionTitle")
        self.meta_lbl = QtWidgets.QLabel("", db_card)
        self.meta_lbl.setObjectName("Muted")
        top_row.addWidget(lbl)
        top_row.addStretch(1)
        top_row.addWidget(self.meta_lbl)
        db_lay.addLayout(top_row)

        path_box = Card(db_card, soft=True)
        pb_lay = QtWidgets.QHBoxLayout(path_box)
        pb_lay.setContentsMargins(12, 8, 12, 8)
        self.path_icon = QtWidgets.QLabel(path_box)
        self.path_lbl = QtWidgets.QLabel(str(self.store.db_path), path_box)
        self.path_lbl.setObjectName("Muted")
        self.btn_copy = QtWidgets.QPushButton(u"复制路径", path_box)
        self.btn_copy.setObjectName("SecondaryBtn")
        self.btn_copy.setCursor(CURSOR_HAND)
        self.btn_copy.clicked.connect(self._copy_db_path)
        pb_lay.addWidget(self.path_icon)
        pb_lay.addWidget(self.path_lbl, 1)
        pb_lay.addWidget(self.btn_copy)
        db_lay.addWidget(path_box)

        note = QtWidgets.QLabel(
            u"索引只记录文件位置和正文片段，不会复制或移动原文件。", db_card)
        note.setObjectName("Muted")
        db_lay.addWidget(note)

        btns = QtWidgets.QHBoxLayout()
        self.btn_open_dir = QtWidgets.QPushButton(u"打开所在文件夹", db_card)
        self.btn_open_dir.setObjectName("SecondaryBtn")
        self.btn_open_dir.setCursor(CURSOR_HAND)
        self.btn_open_dir.clicked.connect(lambda: open_path(self.store.db_path.parent))

        self.btn_clear = QtWidgets.QPushButton(u"清空索引", db_card)
        self.btn_clear.setObjectName("DangerBtn")
        self.btn_clear.setCursor(CURSOR_HAND)
        self.btn_clear.clicked.connect(self._clear_index)

        btns.addWidget(self.btn_open_dir)
        btns.addWidget(self.btn_clear)
        btns.addStretch(1)
        db_lay.addLayout(btns)
        root.addWidget(db_card)

        # 关于卡片
        about = Card(self)
        ab_lay = QtWidgets.QVBoxLayout(about)
        ab_lay.setContentsMargins(22, 18, 22, 18)
        ab_lay.setSpacing(10)

        ab_top = QtWidgets.QHBoxLayout()
        ab_t = QtWidgets.QLabel(u"关于", about)
        ab_t.setObjectName("SectionTitle")
        ab_v = QtWidgets.QLabel("v%s" % APP_VERSION, about)
        ab_v.setObjectName("Faint")
        ab_top.addWidget(ab_t)
        ab_top.addStretch(1)
        ab_top.addWidget(ab_v)
        ab_lay.addLayout(ab_top)

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(48)
        grid.setVerticalSpacing(6)
        items = [
            (0, 0, u"运行方式", u"纯本地，不联网"),
            (0, 1, u"支持格式", u"Word、Excel、PPT、PDF、WPS、纯文本"),
            (1, 0, u"数据位置", u"只保存在这台电脑"),
            (1, 1, u"版本", "%s %s" % (APP_NAME, APP_VERSION)),
        ]
        for r, c, k, v in items:
            cell = QtWidgets.QVBoxLayout()
            kl = QtWidgets.QLabel(k, about)
            kl.setObjectName("Faint")
            vl = QtWidgets.QLabel(v, about)
            cell.addWidget(kl)
            cell.addWidget(vl)
            grid.addLayout(cell, r, c)
        ab_lay.addLayout(grid)
        root.addWidget(about)

        plat = "Windows 10 / 11" if IS_WINDOWS else ("macOS" if IS_MACOS else "Linux")
        foot_row = QtWidgets.QHBoxLayout()
        foot_row.addStretch(1)
        self.plat_icon = QtWidgets.QLabel(self)
        foot = QtWidgets.QLabel("%s · %s %s" % (plat, APP_NAME, APP_VERSION), self)
        foot.setObjectName("Faint")
        foot_row.addWidget(self.plat_icon)
        foot_row.addSpacing(5)
        foot_row.addWidget(foot)
        foot_row.addStretch(1)
        root.addLayout(foot_row)
        root.addStretch(1)
        self.refresh()

    def refresh(self):
        st = self.store.stats()
        self.meta_lbl.setText(u"%d 篇文档 · %s" % (st["documents"], _fmt_size(st["db_bytes"])))
        self.path_lbl.setText(str(self.store.db_path))

    def apply_mode(self, mode):
        pal = get_palette(mode)
        self.path_icon.setPixmap(tinted_icon("folder", 14, pal["muted"]).pixmap(14, 14))
        from yaokit.paths import ICONS_DIR
        from yaokit.ui.qt import KEEP_ASPECT, SMOOTH_TRANSFORM, QtGui
        w11 = ICONS_DIR / "windows11_12.png"
        if IS_WINDOWS and w11.is_file():
            self.plat_icon.setPixmap(
                QtGui.QPixmap(str(w11)).scaled(12, 12, KEEP_ASPECT, SMOOTH_TRANSFORM))

    def _copy_db_path(self):
        QtWidgets.QApplication.clipboard().setText(str(self.store.db_path))

    def _clear_index(self):
        reply = QtWidgets.QMessageBox.question(
            self, u"清空索引",
            u"确定清空全部索引记录吗？（只删索引库，绝不会动原文件）")
        if reply == QtWidgets.QMessageBox.Yes:
            self.store.clear()
            self.refresh()
            self.index_cleared.emit()
