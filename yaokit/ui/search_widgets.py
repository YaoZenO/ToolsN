# -*- coding: utf-8 -*-
"""检索类通用 Qt 视图控件：圆角柔光搜索框、虚拟化列表模型、贴边预览栏与双行卡片绘制委托（零 QSS 重解析）。"""
import html
import os
import re
import time
from pathlib import Path

from yaokit.paths import human_size
from yaokit.ui.qt import (
    ALIGN_CENTER, ALIGN_LEFT, ALIGN_RIGHT, ALIGN_TOP, ALIGN_VCENTER,
    DISPLAY_ROLE, ELIDE_RIGHT, TOOLTIP_ROLE, USER_ROLE, QtCore, QtGui,
    QtWidgets, Signal,
)
from yaokit.ui.theme import current_palette, make_font
from yaokit.ui.widgets import ActionButton, PillLabel, ThemedBox, ThemedLabel, tinted_pixmap


def compact_parent(path_str):
    p = Path(path_str).parent
    parts = [x for x in p.parts if x not in ("\\", "/") and not x.endswith(":")]
    if len(parts) >= 2:
        return "%s / %s" % (parts[-2], parts[-1])
    return p.name or str(p)


class FolderRowDelegate(QtWidgets.QStyledItemDelegate):
    """左侧索引文件夹行：28×28 淡蓝文件夹底块 + 名称/路径右省略 + 右侧篇数胶囊。"""

    ROW_H = 47

    def sizeHint(self, option, index):
        return QtCore.QSize(option.rect.width(), self.ROW_H)

    def paint(self, painter, option, index):
        data = index.data(USER_ROLE)
        if not isinstance(data, dict):
            return
        pal = current_palette()
        rect = QtCore.QRect(option.rect.left(), option.rect.top(),
                            option.rect.width(), self.ROW_H - 3)
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)

        selected = bool(option.state & QtWidgets.QStyle.State_Selected)
        hovered = bool(option.state & QtWidgets.QStyle.State_MouseOver)
        if selected or hovered:
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(pal["select"] if selected else pal["nav_hover"]))
            painter.drawRoundedRect(QtCore.QRectF(rect), 10.0, 10.0)
            if selected:
                painter.setBrush(QtGui.QColor(pal["accent"]))
                painter.drawRoundedRect(
                    QtCore.QRectF(rect.left() + 2, rect.top() + 6, 2.0, rect.height() - 12),
                    1.0, 1.0)

        ibox = QtCore.QRectF(rect.left() + 8, rect.top() + 8, 28.0, 28.0)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(pal["folder_soft"]))
        painter.drawRoundedRect(ibox, 8.0, 8.0)
        pm = tinted_pixmap("folder", 15, pal["folder_color"])
        if not pm.isNull():
            painter.drawPixmap(int(ibox.left() + 6), int(ibox.top() + 6), pm)

        cnt_str = str(data.get("count", 0))
        f_cnt = make_font(10.5)
        fm_cnt = QtGui.QFontMetrics(f_cnt)
        pill_w = max(22, fm_cnt.horizontalAdvance(cnt_str) + 12)
        pill = QtCore.QRectF(rect.right() - pill_w - 6, rect.top() + 13, pill_w, 18.0)
        painter.setBrush(QtGui.QColor(pal["preview"]))
        painter.setPen(QtGui.QPen(QtGui.QColor(pal["border"]), 1.0))
        painter.drawRoundedRect(pill, 9.0, 9.0)
        painter.setFont(f_cnt)
        painter.setPen(QtGui.QColor(pal["muted"]))
        painter.drawText(pill.toRect(), ALIGN_CENTER, cnt_str)

        left_x = rect.left() + 46
        avail_w = max(36, int(pill.left()) - left_x - 8)
        f_name = make_font(12, bold=True)
        fm_name = QtGui.QFontMetrics(f_name)
        painter.setFont(f_name)
        painter.setPen(QtGui.QColor(pal["text"]))
        painter.drawText(
            QtCore.QRect(left_x, rect.top() + 6, avail_w, 16),
            ALIGN_LEFT | ALIGN_VCENTER,
            fm_name.elidedText(data.get("name", ""), ELIDE_RIGHT, avail_w),
        )

        f_sub = make_font(10.5)
        fm_sub = QtGui.QFontMetrics(f_sub)
        painter.setFont(f_sub)
        painter.setPen(QtGui.QColor(pal["muted"]))
        painter.drawText(
            QtCore.QRect(left_x, rect.top() + 23, avail_w, 15),
            ALIGN_LEFT | ALIGN_VCENTER,
            fm_sub.elidedText(data.get("path", ""), ELIDE_RIGHT, avail_w),
        )
        painter.restore()


class ResultListModel(QtCore.QAbstractListModel):
    """虚拟化检索结果列表模型：万级列表瞬时挂载。"""

    # Qt 在排版时会为每一行回调 rowCount()（万级 = 上万次跨语言调用，约 1 us/行），
    # 所以这里把两处开销压到最低：默认参数用模块级常量（不每次新建 QModelIndex），
    # 行数在 set_rows 里算好缓存（不每次 len()）。
    _INVALID = QtCore.QModelIndex()

    def __init__(self, parent=None):
        super(ResultListModel, self).__init__(parent)
        self._rows = []
        self._count = 0

    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = list(rows)
        self._count = len(self._rows)
        self.endResetModel()

    def row_at(self, index):
        if 0 <= index < self._count:
            return self._rows[index]
        return None

    def rowCount(self, parent=_INVALID):
        return self._count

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
    """54px 双行结果项：左侧选中指示条 + 30×30 类型块 + 主名/父目录 + 暖黄高亮摘要。"""

    ROW_H = 54

    def sizeHint(self, option, index):
        return QtCore.QSize(option.rect.width(), self.ROW_H)

    def paint(self, painter, option, index):
        item = index.data(USER_ROLE)
        if not item:
            return
        pal = current_palette()
        rect = QtCore.QRect(option.rect.left() + 2, option.rect.top(),
                            option.rect.width() - 4, self.ROW_H - 2)
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)

        selected = bool(option.state & QtWidgets.QStyle.State_Selected)
        hovered = bool(option.state & QtWidgets.QStyle.State_MouseOver)
        if selected or hovered:
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(pal["select"] if selected else pal["nav_hover"]))
            painter.drawRoundedRect(QtCore.QRectF(rect), 10.0, 10.0)
            if selected:
                painter.setBrush(QtGui.QColor(pal["accent"]))
                painter.drawRoundedRect(
                    QtCore.QRectF(rect.left(), rect.top() + 6, 2.0, rect.height() - 12),
                    1.0, 1.0)

        path_obj = Path(item["path"])
        is_dir = bool(item.get("is_dir"))
        ext = (item.get("ext") or path_obj.suffix or "").lstrip(".").upper()
        if is_dir:
            bg_c, fg_c = pal["folder_soft"], pal["folder_color"]
        elif ext in ("MD", "MARKDOWN"):
            bg_c, fg_c = pal["md_soft"], pal["md_color"]
        else:
            bg_c, fg_c = pal["txt_soft"], pal["txt_color"]

        badge = QtCore.QRectF(rect.left() + 8, rect.top() + 11, 30.0, 30.0)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(bg_c))
        painter.drawRoundedRect(badge, 8.0, 8.0)
        if is_dir:
            pm = tinted_pixmap("folder", 16, fg_c)
            if not pm.isNull():
                painter.drawPixmap(int(badge.left() + 7), int(badge.top() + 7), pm)
        else:
            painter.setFont(make_font(9.5, bold=True))
            painter.setPen(QtGui.QColor(fg_c))
            painter.drawText(badge.toRect(), ALIGN_CENTER, (ext or "FILE")[:4])

        text_x = int(badge.right()) + 12
        right_x = rect.right() - 10
        avail_w = max(60, right_x - text_x)

        f_where = make_font(10.5)
        fm_where = QtGui.QFontMetrics(f_where)
        where_txt = fm_where.elidedText(compact_parent(item["path"]), ELIDE_RIGHT, 150)
        where_w = fm_where.horizontalAdvance(where_txt)

        f_name = make_font(13, bold=True)
        fm_name = QtGui.QFontMetrics(f_name)
        name_txt = fm_name.elidedText(
            path_obj.name or item["path"], ELIDE_RIGHT, max(40, avail_w - where_w - 14))

        row1 = QtCore.QRect(text_x, rect.top() + 7, avail_w, 18)
        painter.setFont(f_name)
        painter.setPen(QtGui.QColor(pal["text"]))
        painter.drawText(row1, ALIGN_LEFT | ALIGN_VCENTER, name_txt)

        painter.setFont(f_where)
        painter.setPen(QtGui.QColor(pal["muted"]))
        painter.drawText(row1, ALIGN_RIGHT | ALIGN_VCENTER, where_txt)

        f_snip = make_font(11.5)
        fm_snip = QtGui.QFontMetrics(f_snip)
        self._draw_snippet(
            painter, item.get("snippet") or "", f_snip, fm_snip,
            text_x, rect.top() + 28, avail_w, 17, pal)
        painter.restore()

    def _draw_snippet(self, painter, text, font, fm, x, y, max_w, h, pal):
        if not text:
            return
        painter.setFont(font)
        cursor_x = x
        limit_x = x + max_w
        for seg in re.split(r"(\[\[.*?\]\])", text):
            if not seg:
                continue
            is_hl = seg.startswith("[[") and seg.endswith("]]")
            word = " ".join((seg[2:-2] if is_hl else seg).split())
            if not word:
                continue
            rem = limit_x - cursor_x
            if rem <= 6:
                break
            if fm.horizontalAdvance(word) > rem:
                elided = fm.elidedText(word, ELIDE_RIGHT, rem)
                painter.setPen(QtGui.QColor(pal["muted"]))
                painter.drawText(QtCore.QRect(cursor_x, y, rem, h),
                                 ALIGN_LEFT | ALIGN_VCENTER, elided)
                break
            tw = fm.horizontalAdvance(word)
            if is_hl:
                painter.setPen(QtCore.Qt.NoPen)
                painter.setBrush(QtGui.QColor(pal["hl_bg"]))
                painter.drawRoundedRect(QtCore.QRectF(cursor_x - 1, y + 1, tw + 2, h - 2), 2.5, 2.5)
                painter.setPen(QtGui.QColor(pal["hl_fg"]))
            else:
                painter.setPen(QtGui.QColor(pal["muted"]))
            painter.drawText(QtCore.QRect(cursor_x, y, tw + 2, h),
                             ALIGN_LEFT | ALIGN_VCENTER, word)
            cursor_x += tw


class SearchInputBox(QtWidgets.QWidget):
    """自绘 14px 圆角 + 3px 聚焦柔光外圈的搜索框（非空时才显示 × 清空按钮）。"""

    submitted = Signal()
    text_changed = Signal(str)
    clear_clicked = Signal()

    def __init__(self, placeholder, inner_height=48, parent=None):
        super(SearchInputBox, self).__init__(parent)
        self._focused = False
        self.setFixedHeight(int(inner_height) + 6)

        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(17, 3, 15, 3)
        lay.setSpacing(10)

        self.icon_lbl = QtWidgets.QLabel(self)
        self.icon_lbl.setFixedSize(18, 18)

        self.edit = QtWidgets.QLineEdit(self)
        self.edit.setObjectName("BareInput")
        self.edit.setFont(make_font(13))
        self.edit.setPlaceholderText(placeholder)
        self.edit.returnPressed.connect(self.submitted.emit)
        self.edit.textChanged.connect(self._on_text)
        self.edit.installEventFilter(self)

        self.btn_clear = ActionButton("", kind="clear24", icon_name="x-glass", icon_size=12, parent=self)
        self.btn_clear.setVisible(False)
        self.btn_clear.clicked.connect(self.clear_clicked.emit)

        self.kbd = PillLabel("Ctrl F", kind="kbd", parent=self)

        lay.addWidget(self.icon_lbl)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.btn_clear)
        lay.addWidget(self.kbd)

    def _on_text(self, text):
        self.btn_clear.setVisible(bool(text.strip()))
        self.text_changed.emit(text)

    def eventFilter(self, obj, event):
        if obj is self.edit:
            t = event.type()
            if t == QtCore.QEvent.FocusIn:
                self._focused = True
                self.update()
            elif t == QtCore.QEvent.FocusOut:
                self._focused = False
                self.update()
        return super(SearchInputBox, self).eventFilter(obj, event)

    def apply_mode(self, mode):
        pal = current_palette()
        self.icon_lbl.setPixmap(tinted_pixmap("search", 18, pal["muted"]))
        ep = self.edit.palette()
        ep.setColor(QtGui.QPalette.Text, QtGui.QColor(pal["text"]))
        ep.setColor(QtGui.QPalette.Highlight, QtGui.QColor(pal["accent"]))
        ep.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor(pal["on_accent"]))
        role = getattr(QtGui.QPalette, "PlaceholderText", None)
        if role is not None:
            ep.setColor(role, QtGui.QColor(pal["faint"]))
        self.edit.setPalette(ep)
        self.update()

    def paintEvent(self, event):
        pal = current_palette()
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        if self._focused:
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(pal["accent_soft"]))
            p.drawRoundedRect(QtCore.QRectF(0.0, 0.0, self.width(), self.height()), 17.0, 17.0)
        inner = QtCore.QRectF(3.5, 3.5, self.width() - 7.0, self.height() - 7.0)
        border_c = pal["accent"] if self._focused else pal["field_border"]
        p.setBrush(QtGui.QColor(pal["field"]))
        p.setPen(QtGui.QPen(QtGui.QColor(border_c), 1.0))
        p.drawRoundedRect(inner, 14.0, 14.0)
        p.end()


class PreviewFooter(ThemedBox):
    """结果卡片底部贴边预览栏（零 QSS 直绘）。"""

    open_clicked = Signal()
    copy_clicked = Signal()

    def __init__(self, parent=None):
        super(PreviewFooter, self).__init__(kind="preview", parent=parent)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 13, 16, 14)
        lay.setSpacing(8)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(0)
        self.title_lbl = ThemedLabel(u"预览", "CardTitle", self)
        self.path_lbl = ThemedLabel("", "TinyMuted", self)
        self.btn_open = ActionButton(u"打开文件", kind="primary_sm", parent=self)
        self.btn_open.clicked.connect(self.open_clicked.emit)
        self.btn_copy = ActionButton(u"复制路径", kind="ghost_sm", parent=self)
        self.btn_copy.clicked.connect(self.copy_clicked.emit)
        top.addWidget(self.title_lbl)
        top.addSpacing(8)
        top.addWidget(self.path_lbl, 1)
        top.addWidget(self.btn_open)
        top.addSpacing(6)
        top.addWidget(self.btn_copy)
        lay.addLayout(top)

        meta_row = QtWidgets.QHBoxLayout()
        meta_row.setSpacing(6)
        self.ext_pill = PillLabel("", kind="meta", parent=self)
        self.size_pill = PillLabel("", kind="meta", parent=self)
        self.date_pill = PillLabel("", kind="meta", parent=self)
        for w in (self.ext_pill, self.size_pill, self.date_pill):
            w.setVisible(False)
            meta_row.addWidget(w)
        meta_row.addStretch(1)
        lay.addLayout(meta_row)

        self.snip_lbl = ThemedLabel("", "BodyText", self)
        self.snip_lbl.setWordWrap(True)
        self.snip_lbl.setAlignment(ALIGN_LEFT | ALIGN_TOP)
        self.snip_lbl.setFixedHeight(34)
        lay.addWidget(self.snip_lbl)

    def reset_empty(self, title=u"预览", hint=""):
        self.title_lbl.setText(title)
        self.path_lbl.setText("")
        for w in (self.ext_pill, self.size_pill, self.date_pill):
            w.setVisible(False)
        self.snip_lbl.setText(hint)

    def show_item(self, item, mode=None):
        pal = current_palette()
        p = Path(item["path"])
        self.title_lbl.setText(p.name or item["path"])
        self.path_lbl.setText(compact_parent(item["path"]))
        self.btn_open.setText(u"打开文件夹" if item.get("is_dir") else u"打开文件")

        ext = u"文件夹" if item.get("is_dir") else ((item.get("ext") or p.suffix or "").lstrip(".").upper() or u"文件")
        self.ext_pill.setText(ext)
        self.ext_pill.setVisible(True)
        size_val = item.get("size")
        mtime_val = item.get("mtime")
        if size_val is None or mtime_val is None:
            try:
                st = os.stat(item["path"])
                size_val = st.st_size
                mtime_val = st.st_mtime
            except Exception:
                pass
        if size_val is not None and not item.get("is_dir"):
            self.size_pill.setText(human_size(size_val))
            self.size_pill.setVisible(True)
        else:
            self.size_pill.setVisible(False)
        if mtime_val is not None:
            self.date_pill.setText(time.strftime("%Y-%m-%d", time.localtime(mtime_val)))
            self.date_pill.setVisible(True)
        else:
            self.date_pill.setVisible(False)

        raw = "       ".join((item.get("snippet") or item["path"]).splitlines()).strip()
        esc = html.escape(raw).replace("  ", "&nbsp;&nbsp;")
        esc = esc.replace(
            "[[", '<span style="background-color:%s;color:%s;padding:0 2px;">' % (pal["hl_bg"], pal["hl_fg"]))
        esc = esc.replace("]]", "</span>")
        self.snip_lbl.setText('<div style="line-height:1.45;">%s</div>' % esc)
