# -*- coding: utf-8 -*-
"""批量重命名预览表：零 QSS 表头、万级虚拟化模型与行绘制委托（兼容 Python 3.8.10）。"""
import os

from yaokit.ui.qt import (
    ALIGN_CENTER, ALIGN_LEFT, ALIGN_VCENTER, CHECK_ROLE, DISPLAY_ROLE,
    ELIDE_RIGHT, HORIZONTAL, TOOLTIP_ROLE, USER_ROLE,
    QtCore, QtGui, QtWidgets,
)
from yaokit.ui.theme import current_palette, make_font


def item_attr(item, key, default=""):
    """兼容 dict 与 dataclass 属性读取。"""
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def item_basename(path_str):
    if not path_str:
        return ""
    return os.path.basename(path_str) or str(path_str)


def item_parent_name(path_str):
    if not path_str:
        return ""
    parent = os.path.dirname(path_str)
    return os.path.basename(parent) or parent


class ThemedHeaderView(QtWidgets.QHeaderView):
    """零 QSS 表格表头：随 current_palette() 瞬切深浅色。"""

    def __init__(self, parent=None):
        super(ThemedHeaderView, self).__init__(HORIZONTAL, parent)
        self.setFixedHeight(30)
        self.setDefaultAlignment(ALIGN_LEFT | ALIGN_VCENTER)
        self.setHighlightSections(False)
        self._font = make_font(11, bold=True)

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), QtGui.QColor(pal["card_soft"]))
        p.fillRect(0, self.height() - 1, self.width(), 1, QtGui.QColor(pal["hairline"]))
        p.end()
        super(ThemedHeaderView, self).paintEvent(event)

    def paintSection(self, painter, rect, logical_index):
        pal = current_palette()
        painter.save()
        painter.fillRect(rect, QtGui.QColor(pal["card_soft"]))
        painter.fillRect(rect.left(), rect.bottom(), rect.width(), 1, QtGui.QColor(pal["hairline"]))
        model = self.model()
        text = ""
        if model is not None:
            val = model.headerData(logical_index, HORIZONTAL, DISPLAY_ROLE)
            if val is not None:
                text = str(val)
        painter.setFont(self._font)
        painter.setPen(QtGui.QColor(pal["muted"]))
        painter.drawText(rect.adjusted(10, 0, -6, 0), ALIGN_LEFT | ALIGN_VCENTER, text)
        painter.restore()


class RenamePreviewModel(QtCore.QAbstractTableModel):
    """万级虚拟化重命名预览模型（O(1) 挂载，零截断，支持只看问题项筛选与首列勾选）。"""

    HEADERS = (u"状态", u"原文件名", u"新文件名", u"目录 / 说明")

    def __init__(self, parent=None):
        super(RenamePreviewModel, self).__init__(parent)
        self._all_items = []
        self._rows = []
        self._only_issues = False
        self._selection = None

    def set_selection(self, selection):
        """挂上勾选状态对象（yaokit.core.rename_select.Selection），用于首列勾选框。"""
        self._selection = selection

    def is_checked(self, row):
        item = self.row_at(row)
        if item is None or self._selection is None:
            return True
        return bool(self._selection.is_checked(
            item_attr(item, "src", ""), item_attr(item, "ext", "")))

    def refresh_checks(self):
        """勾选状态变化后整列重绘（单次 dataChanged，不重建模型）。"""
        if not self._rows:
            return
        top = self.index(0, 0)
        bottom = self.index(len(self._rows) - 1, self.columnCount() - 1)
        self.dataChanged.emit(top, bottom, [CHECK_ROLE])

    def set_items(self, items):
        self.beginResetModel()
        self._all_items = list(items) if items is not None else []
        self._rebuild_rows()
        self.endResetModel()

    def set_only_issues(self, only_issues):
        flag = bool(only_issues)
        if self._only_issues == flag:
            return
        self.beginResetModel()
        self._only_issues = flag
        self._rebuild_rows()
        self.endResetModel()

    def _rebuild_rows(self):
        if self._only_issues:
            self._rows = [
                it for it in self._all_items
                if item_attr(it, "status") in ("conflict", "invalid", "skipped")
            ]
        else:
            self._rows = self._all_items

    def total_count(self):
        return len(self._all_items)

    def row_at(self, row):
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else 4

    def headerData(self, section, orientation, role=DISPLAY_ROLE):
        if orientation == HORIZONTAL and role == DISPLAY_ROLE and 0 <= section < 4:
            return self.HEADERS[section]
        return None

    def data(self, index, role=DISPLAY_ROLE):
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._rows):
            return None
        item = self._rows[row]
        if role == USER_ROLE:
            return item
        if role == CHECK_ROLE:
            return self.is_checked(row)
        if role == TOOLTIP_ROLE:
            src = item_attr(item, "src")
            dst = item_attr(item, "dst")
            note = item_attr(item, "note")
            code = item_attr(item, "code")
            parts = [u"原: %s" % src]
            if dst and dst != src:
                parts.append(u"新: %s" % dst)
            if code or note:
                parts.append(u"说明: %s %s" % (code, note))
            return "\n".join(parts)
        return None


class RenameCellDelegate(QtWidgets.QStyledItemDelegate):
    """34px 虚拟化表格行绘制委托：勾选框 + 状态色标胶囊 + 零 QSS 深浅色瞬切。"""

    ROW_H = 34

    def __init__(self, parent=None):
        super(RenameCellDelegate, self).__init__(parent)
        self._f_badge = make_font(10.5, bold=True)
        self._f_text = make_font(11.5)
        self._f_bold = make_font(11.5, bold=True)
        self._f_sub = make_font(10.5)
        self._fm_text = QtGui.QFontMetrics(self._f_text)
        self._fm_bold = QtGui.QFontMetrics(self._f_bold)
        self._fm_sub = QtGui.QFontMetrics(self._f_sub)

    def sizeHint(self, option, index):
        return QtCore.QSize(option.rect.width(), self.ROW_H)

    def paint(self, painter, option, index):
        item = index.data(USER_ROLE)
        if item is None:
            return
        pal = current_palette()
        rect = option.rect
        painter.save()

        checked = index.data(CHECK_ROLE)
        checked = True if checked is None else bool(checked)

        selected = bool(option.state & QtWidgets.QStyle.State_Selected)
        hovered = bool(option.state & QtWidgets.QStyle.State_MouseOver)
        if selected:
            painter.fillRect(rect, QtGui.QColor(pal["select"]))
        elif hovered:
            painter.fillRect(rect, QtGui.QColor(pal["nav_hover"]))
        painter.fillRect(rect.left(), rect.bottom(), rect.width(), 1, QtGui.QColor(pal["hairline"]))
        if not checked:
            painter.setOpacity(0.42)

        status = item_attr(item, "status", "unchanged")
        code = item_attr(item, "code", "")
        note = item_attr(item, "note", "") or item_attr(item, "warning", "")
        src = item_attr(item, "src", "")
        dst = item_attr(item, "dst", "")
        src_name = item_attr(item, "src_name", "") or item_basename(src)
        dst_name = item_attr(item, "dst_name", "") or item_basename(dst)
        col = index.column()

        if col == 0:
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
            self._draw_checkbox(painter, rect, checked, pal)
            if status == "ok":
                bg_c, fg_c = pal["accent_soft"], pal["accent"]
                label = u"大小写" if code == "C-03" else u"可改"
            elif status == "conflict":
                bg_c, fg_c = pal["hl_bg"], pal["hl_fg"]
                label = u"冲突"
            elif status == "invalid":
                bg_c, fg_c = pal["danger_soft"], pal["danger"]
                label = u"非法"
            elif status == "skipped":
                bg_c, fg_c = pal["txt_soft"], pal["muted"]
                label = u"跳过"
            else:
                bg_c, fg_c = pal["txt_soft"], pal["faint"]
                label = u"未变"
            pill = QtCore.QRectF(rect.left() + 32, rect.top() + 7, 50.0, 20.0)
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(bg_c))
            painter.drawRoundedRect(pill, 6.0, 6.0)
            painter.setFont(self._f_badge)
            painter.setPen(QtGui.QColor(fg_c))
            painter.drawText(pill.toRect(), ALIGN_CENTER, label)
        elif col == 1:
            fg_c = pal["faint"] if status == "unchanged" else pal["text"]
            self._draw_elided(painter, rect, src_name, self._f_text, self._fm_text, fg_c)
        elif col == 2:
            new_name = dst_name if dst_name else u"—"
            if status == "ok":
                font, fm, fg_c = self._f_bold, self._fm_bold, pal["text"]
            elif status == "conflict":
                font, fm, fg_c = self._f_text, self._fm_text, pal["hl_fg"]
            elif status == "invalid":
                font, fm, fg_c = self._f_text, self._fm_text, pal["danger"]
            else:
                font, fm, fg_c = self._f_text, self._fm_text, pal["faint"]
            self._draw_elided(painter, rect, new_name, font, fm, fg_c)
        else:
            if note and code:
                info = u"%s (%s)" % (note, code)
            elif note:
                info = note
            elif code:
                info = code
            else:
                parent_val = item_attr(item, "parent", "")
                info = os.path.basename(parent_val) if parent_val else item_parent_name(src)
            if status == "invalid":
                fg_c = pal["danger"]
            elif status == "conflict":
                fg_c = pal["hl_fg"]
            else:
                fg_c = pal["muted"]
            self._draw_elided(painter, rect, info, self._f_sub, self._fm_sub, fg_c)

        painter.restore()

    def _draw_checkbox(self, painter, rect, checked, pal):
        """首列勾选框：与 ThemedToggle 同一套圆角与对勾画法。"""
        box = QtCore.QRectF(rect.left() + 10, rect.top() + (rect.height() - 15) / 2.0, 15.0, 15.0)
        if checked:
            painter.setBrush(QtGui.QColor(pal["accent"]))
            painter.setPen(QtCore.Qt.NoPen)
            painter.drawRoundedRect(box, 4.0, 4.0)
            pen = QtGui.QPen(QtGui.QColor(pal["on_accent"]), 1.7)
            pen.setCapStyle(QtCore.Qt.RoundCap)
            pen.setJoinStyle(QtCore.Qt.RoundJoin)
            painter.setPen(pen)
            top = box.top()
            left = box.left()
            painter.drawLine(QtCore.QPointF(left + 3.5, top + 7.8), QtCore.QPointF(left + 6.2, top + 10.6))
            painter.drawLine(QtCore.QPointF(left + 6.2, top + 10.6), QtCore.QPointF(left + 11.5, top + 4.8))
        else:
            painter.setBrush(QtGui.QColor(pal["field"]))
            painter.setPen(QtGui.QPen(QtGui.QColor(pal["field_border"]), 1.0))
            painter.drawRoundedRect(box, 4.0, 4.0)

    def _draw_elided(self, painter, rect, text, font, fm, color):
        avail = max(16, rect.width() - 16)
        painter.setFont(font)
        painter.setPen(QtGui.QColor(color))
        painter.drawText(
            rect.adjusted(10, 0, -6, 0),
            ALIGN_LEFT | ALIGN_VCENTER,
            fm.elidedText(str(text), ELIDE_RIGHT, avail),
        )
