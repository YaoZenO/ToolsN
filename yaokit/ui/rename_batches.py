# -*- coding: utf-8 -*-
"""批量重命名历史批次列表对话框（方案 F-14「历史批次撤销」，零全局 QSS，兼容 Python 3.8.10）。"""
import time

from yaokit.ui.qt import QtCore, QtGui, QtWidgets, exec_dialog
from yaokit.ui.theme import current_palette, make_font
from yaokit.ui.widgets import ActionButton


def format_batch_line(batch):
    """把 BatchSummary 渲染成一行可读文本。"""
    started = getattr(batch, "started", 0.0) or 0.0
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(started)) if started else u"未知时间"
    parts = [when, u"%d 项成功" % getattr(batch, "ok_count", 0)]
    fail = getattr(batch, "fail_count", 0)
    if fail:
        parts.append(u"%d 项失败" % fail)
    unknown = getattr(batch, "unknown_count", 0)
    if unknown:
        parts.append(u"%d 项结果未知" % unknown)
    cwd = getattr(batch, "cwd", "")
    if cwd:
        parts.append(cwd)
    if getattr(batch, "undone", False):
        parts.append(u"已撤销")
    elif getattr(batch, "incomplete", False):
        parts.append(u"未完成")
    else:
        parts.append(u"可撤销")
    return u"  ·  ".join(parts)


class BatchHistoryDialog(QtWidgets.QDialog):
    """列出 data/rename/*.jsonl 的历史批次，选中一条即可交给页面执行撤销。"""

    def __init__(self, batches, parent=None):
        super(BatchHistoryDialog, self).__init__(parent)
        self.setWindowTitle(u"历史批次")
        self.setMinimumSize(560, 320)
        self._batches = list(batches or [])
        self._font = make_font(11.5)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        head = QtWidgets.QLabel(u"共 %d 个批次，撤销会按日志逐项还原文件名" % len(self._batches), self)
        head.setFont(make_font(11.5))
        lay.addWidget(head)

        self.list = QtWidgets.QListWidget(self)
        self.list.setFont(self._font)
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        for batch in self._batches:
            item = QtWidgets.QListWidgetItem(format_batch_line(batch), self.list)
            item.setData(QtCore.Qt.UserRole, getattr(batch, "batch_id", ""))
            if getattr(batch, "undone", False) or getattr(batch, "ok_count", 0) <= 0:
                item.setFlags(QtCore.Qt.NoItemFlags)
        lay.addWidget(self.list, 1)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(8)
        bar.addStretch(1)
        self.btn_cancel = ActionButton(u"关闭", kind="secondary", parent=self)
        self.btn_undo = ActionButton(u"撤销所选批次", kind="danger", parent=self)
        self.btn_undo.setEnabled(False)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_undo.clicked.connect(self.accept)
        bar.addWidget(self.btn_cancel)
        bar.addWidget(self.btn_undo)
        lay.addLayout(bar)

        self.list.currentRowChanged.connect(self._on_row_changed)
        if self.list.count():
            self.list.setCurrentRow(0)
        self.apply_mode()

    def _on_row_changed(self, row):
        item = self.list.item(row) if row >= 0 else None
        self.btn_undo.setEnabled(bool(item) and bool(item.flags() & QtCore.Qt.ItemIsEnabled))

    def selected_batch_id(self):
        item = self.list.currentItem()
        if not item or not (item.flags() & QtCore.Qt.ItemIsEnabled):
            return ""
        return str(item.data(QtCore.Qt.UserRole) or "")

    def apply_mode(self):
        """按当前主题色板刷新列表与文字颜色（不写全局 QSS）。"""
        pal = current_palette()
        for widget in (self, self.list):
            qpal = widget.palette()
            qpal.setColor(QtGui.QPalette.Window, QtGui.QColor(pal["card"]))
            qpal.setColor(QtGui.QPalette.Base, QtGui.QColor(pal["field"]))
            qpal.setColor(QtGui.QPalette.Text, QtGui.QColor(pal["text"]))
            qpal.setColor(QtGui.QPalette.WindowText, QtGui.QColor(pal["text"]))
            qpal.setColor(QtGui.QPalette.Highlight, QtGui.QColor(pal["select"]))
            qpal.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor(pal["text"]))
            widget.setPalette(qpal)


def pick_batch_for_undo(batches, parent=None):
    """弹出历史批次对话框，返回选中的 batch_id（取消或无可撤销项时返回空串）。"""
    usable = [b for b in (batches or []) if not getattr(b, "undone", False)
              and getattr(b, "ok_count", 0) > 0]
    if not usable:
        return ""
    dlg = BatchHistoryDialog(batches, parent=parent)
    if exec_dialog(dlg) != QtWidgets.QDialog.Accepted:
        return ""
    return dlg.selected_batch_id()
