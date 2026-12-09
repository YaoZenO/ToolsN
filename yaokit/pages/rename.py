# -*- coding: utf-8 -*-
"""批量重命名工具页：左规则右预览（万级虚拟化 QTableView + 后台线程可取消 + 零 QSS 换肤）。"""
import threading

from yaokit.ui.qt import (
    ALIGN_CENTER, ALIGN_TOP, FRAME_NO_FRAME, NO_EDIT, RESIZE_FIXED,
    RESIZE_STRETCH, SCROLL_OFF, SELECT_ROWS, SINGLE_SELECTION, QtCore,
    QtGui, QtWidgets, Signal,
)
from yaokit.ui.rename_widgets import (
    ChoiceButton, FieldInput, RenameCellDelegate, RenamePreviewModel,
    ThemedHeaderView, ThemedToggle, ThinProgressBar, TokenPill,
)
from yaokit.ui.widgets import ActionButton, Card, InfoHint, ThemedBox, ThemedLabel

try:
    from yaokit.core.rename import (
        RenameRule, build_plan, execute_plan, list_batches,
        scan_directory, undo_batch,
    )
    from yaokit.core.rename_platform import (
        check_protected_dir, supports_creation_time,
    )
    _HAS_CORE = True
except ImportError:
    _HAS_CORE = False


class RenamePage(QtWidgets.QWidget):
    """批量重命名独立工具页。"""

    busy_changed = Signal(bool)
    index_updated = Signal()
    _scan_progress = Signal(int, int)
    _scan_done = Signal(object, object, str)
    _exec_progress = Signal(int, int)
    _exec_done = Signal(object)
    _undo_done = Signal(object)

    RULE_TIP = (
        u"固定执行顺序：模板 → 查找替换 → 大小写 → 非法字符清理 → 冲突校验。"
        u"默认保留原扩展名，只改主名；不提供覆盖同名，所有改名均可撤销。"
    )

    CASE_OPTIONS = (
        ("keep", u"原样"), ("lower", u"全小写"), ("upper", u"全大写"),
        ("capitalize", u"首字母大写"), ("title", u"词首大写"),
    )
    CONFLICT_OPTIONS = (("skip", u"跳过冲突"), ("auto_number", u"自动编号"), ("abort", u"整批中止"))
    ILLEGAL_OPTIONS = (("block", u"阻止"), ("replace", u"替换为 _"), ("remove", u"删除"))

    def __init__(self, store, parent=None):
        super(RenamePage, self).__init__(parent)
        self.store = store
        self._folder = ""
        self._scanned_files = []
        self._plan = None
        self._busy = False
        self._cancel_event = threading.Event()
        self._inputs = []
        self._last_batch = None

        self._debounce = QtCore.QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._recompute_plan)

        self._scan_progress.connect(self._on_scan_progress)
        self._scan_done.connect(self._on_scan_done)
        self._exec_progress.connect(self._on_exec_progress)
        self._exec_done.connect(self._on_exec_done)
        self._undo_done.connect(self._on_undo_done)

        self._build()
        self.refresh_batches()

    def is_busy(self):
        return self._busy

    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 24)
        root.setSpacing(0)

        head = QtWidgets.QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(6)
        t = ThemedLabel(u"批量重命名", "PageTitle", self)
        t.setFixedHeight(34)
        sub = ThemedLabel(u"先预览再改名，默认保留扩展名，每批落盘可撤销", "PageSub", self)
        titles.addWidget(t)
        titles.addWidget(sub)
        head.addLayout(titles, 1)

        self.btn_undo = ActionButton(u"撤销上一批", kind="secondary", parent=self)
        self.btn_undo.setEnabled(False)
        self.btn_undo.clicked.connect(self._run_undo)
        head.addWidget(self.btn_undo, 0, ALIGN_TOP)
        root.addLayout(head)
        root.addSpacing(18)

        body = QtWidgets.QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)
        body.addWidget(self._build_rule_card())
        body.addWidget(self._build_preview_card(), 1)
        root.addLayout(body, 1)

    def _build_rule_card(self):
        self.rule_card = Card(self)
        self.rule_card.setFixedWidth(308)
        lay = QtWidgets.QVBoxLayout(self.rule_card)
        lay.setContentsMargins(16, 16, 16, 18)
        lay.setSpacing(0)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(4)
        top.addWidget(ThemedLabel(u"改名规则", "CardTitle", self.rule_card))
        top.addWidget(InfoHint(self.RULE_TIP, self.rule_card))
        top.addStretch(1)
        self.btn_pick = ActionButton(
            u"选择文件夹", kind="secondary", icon_name="folder", icon_size=14, parent=self.rule_card)
        self.btn_pick.clicked.connect(self.choose_folder)
        top.addWidget(self.btn_pick)
        lay.addLayout(top)
        lay.addSpacing(10)

        path_box = ThemedBox(kind="path", parent=self.rule_card)
        pb = QtWidgets.QHBoxLayout(path_box)
        pb.setContentsMargins(10, 6, 10, 6)
        self.folder_lbl = ThemedLabel(u"尚未选择文件夹", "TinyMuted", path_box)
        pb.addWidget(self.folder_lbl, 1)
        lay.addWidget(path_box)
        lay.addSpacing(8)

        tog_row = QtWidgets.QHBoxLayout()
        tog_row.setSpacing(14)
        self.chk_recursive = ThemedToggle(u"递归子目录", checked=True, parent=self.rule_card)
        self.chk_hidden = ThemedToggle(u"含隐藏文件", checked=False, parent=self.rule_card)
        self.chk_recursive.toggled.connect(self._rescan_if_loaded)
        self.chk_hidden.toggled.connect(self._rescan_if_loaded)
        tog_row.addWidget(self.chk_recursive)
        tog_row.addWidget(self.chk_hidden)
        tog_row.addStretch(1)
        lay.addLayout(tog_row)
        lay.addSpacing(12)

        lay.addWidget(ThemedLabel(u"① 命名模板", "SmallMuted", self.rule_card))
        lay.addSpacing(5)
        self.inp_template = self._make_input(u"{name}", mono=True)
        self.inp_template.setText("{name}")
        lay.addWidget(self.inp_template)
        lay.addSpacing(6)

        pills = QtWidgets.QHBoxLayout()
        pills.setSpacing(5)
        for tok, tip in (
            ("{name}", u"原文件名（不含扩展名）"),
            ("{n:3}", u"3位补零序号"),
            ("{date:%Y%m%d}", u"文件日期"),
            ("{parent}", u"上级目录名"),
        ):
            pill = TokenPill(tok, tip=tip, parent=self.rule_card)
            pill.clicked.connect(lambda checked=False, tk=tok: self.inp_template.insert_token(tk))
            pills.addWidget(pill)
        pills.addStretch(1)
        lay.addLayout(pills)
        lay.addSpacing(12)

        lay.addWidget(ThemedLabel(u"② 查找与替换", "SmallMuted", self.rule_card))
        lay.addSpacing(5)
        fr_row = QtWidgets.QHBoxLayout()
        fr_row.setSpacing(6)
        self.inp_find = self._make_input(u"查找内容")
        self.inp_replace = self._make_input(u"替换为")
        fr_row.addWidget(self.inp_find, 1)
        fr_row.addWidget(self.inp_replace, 1)
        lay.addLayout(fr_row)
        lay.addSpacing(6)

        opt_row = QtWidgets.QHBoxLayout()
        opt_row.setSpacing(14)
        self.chk_regex = ThemedToggle(u"正则", checked=False, parent=self.rule_card)
        self.chk_case_sens = ThemedToggle(u"区分大小写", checked=False, parent=self.rule_card)
        self.chk_regex.toggled.connect(self._schedule_plan)
        self.chk_case_sens.toggled.connect(self._schedule_plan)
        opt_row.addWidget(self.chk_regex)
        opt_row.addWidget(self.chk_case_sens)
        opt_row.addStretch(1)
        lay.addLayout(opt_row)
        lay.addSpacing(12)

        lay.addWidget(ThemedLabel(u"③ 序号（起始 / 步长 / 位数）", "SmallMuted", self.rule_card))
        lay.addSpacing(5)
        seq_row = QtWidgets.QHBoxLayout()
        seq_row.setSpacing(6)
        self.inp_start = self._make_num_input("1", 0, 999999)
        self.inp_step = self._make_num_input("1", 1, 9999)
        self.inp_pad = self._make_num_input("3", 1, 8)
        seq_row.addWidget(self.inp_start, 1)
        seq_row.addWidget(self.inp_step, 1)
        seq_row.addWidget(self.inp_pad, 1)
        lay.addLayout(seq_row)
        lay.addSpacing(12)

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)
        grid.addWidget(ThemedLabel(u"④ 大小写", "SmallMuted", self.rule_card), 0, 0)
        grid.addWidget(ThemedLabel(u"⑤ 冲突处理", "SmallMuted", self.rule_card), 0, 1)
        self.sel_case = ChoiceButton(self.CASE_OPTIONS, initial="keep", parent=self.rule_card)
        self.sel_conflict = ChoiceButton(self.CONFLICT_OPTIONS, initial="skip", parent=self.rule_card)
        self.sel_case.changed.connect(self._schedule_plan)
        self.sel_conflict.changed.connect(self._schedule_plan)
        grid.addWidget(self.sel_case, 1, 0)
        grid.addWidget(self.sel_conflict, 1, 1)
        lay.addLayout(grid)
        lay.addSpacing(10)

        ill_row = QtWidgets.QHBoxLayout()
        ill_row.setSpacing(8)
        ill_row.addWidget(ThemedLabel(u"非法字符", "SmallMuted", self.rule_card))
        self.sel_illegal = ChoiceButton(self.ILLEGAL_OPTIONS, initial="block", parent=self.rule_card)
        self.sel_illegal.changed.connect(self._schedule_plan)
        ill_row.addWidget(self.sel_illegal, 1)
        lay.addLayout(ill_row)

        lay.addStretch(1)
        return self.rule_card

    def _build_preview_card(self):
        self.preview_card = Card(self)
        lay = QtWidgets.QVBoxLayout(self.preview_card)
        lay.setContentsMargins(1, 16, 1, 4)
        lay.setSpacing(0)

        top = QtWidgets.QHBoxLayout()
        top.setContentsMargins(15, 0, 15, 0)
        top.setSpacing(8)
        top.addWidget(ThemedLabel(u"改名预览", "CardTitle", self.preview_card))
        self.preview_meta = ThemedLabel(u"0 项", "SmallMuted", self.preview_card)
        top.addWidget(self.preview_meta)
        top.addStretch(1)
        self.chk_only_issues = ThemedToggle(u"只看问题项", checked=False, parent=self.preview_card)
        self.chk_only_issues.toggled.connect(self._on_filter_toggled)
        top.addWidget(self.chk_only_issues)
        lay.addLayout(top)
        lay.addSpacing(10)

        self.model = RenamePreviewModel(self)
        self.table_view = QtWidgets.QTableView(self.preview_card)
        self.table_view.setModel(self.model)
        self.table_view.setItemDelegate(RenameCellDelegate(self.table_view))
        self.table_view.setHorizontalHeader(ThemedHeaderView(self.table_view))
        self.table_view.setFrameShape(FRAME_NO_FRAME)
        self.table_view.setShowGrid(False)
        self.table_view.setSelectionBehavior(SELECT_ROWS)
        self.table_view.setSelectionMode(SINGLE_SELECTION)
        self.table_view.setEditTriggers(NO_EDIT)
        self.table_view.setMouseTracking(True)
        self.table_view.setHorizontalScrollBarPolicy(SCROLL_OFF)

        vh = self.table_view.verticalHeader()
        vh.setVisible(False)
        vh.setSectionResizeMode(RESIZE_FIXED)
        vh.setDefaultSectionSize(RenameCellDelegate.ROW_H)
        if hasattr(vh, "setResizeContentsPrecision"):
            vh.setResizeContentsPrecision(0)

        hh = self.table_view.horizontalHeader()
        hh.setStretchLastSection(True)
        if hasattr(hh, "setResizeContentsPrecision"):
            hh.setResizeContentsPrecision(0)
        hh.setSectionResizeMode(0, RESIZE_FIXED)
        hh.setSectionResizeMode(1, RESIZE_STRETCH)
        hh.setSectionResizeMode(2, RESIZE_STRETCH)
        hh.setSectionResizeMode(3, RESIZE_STRETCH)
        self.table_view.setColumnWidth(0, 72)

        self.empty_hint = ThemedLabel(
            u"选择一个文件夹，子目录会一起扫描\n左侧改规则，右侧即时对照原名与新名",
            "Faint", self.preview_card,
        )
        self.empty_hint.setAlignment(ALIGN_CENTER)

        self.preview_stack = QtWidgets.QStackedWidget(self.preview_card)
        self.preview_stack.addWidget(self.empty_hint)
        self.preview_stack.addWidget(self.table_view)
        lay.addWidget(self.preview_stack, 1)

        footer = ThemedBox(kind="preview", parent=self.preview_card)
        f_lay = QtWidgets.QVBoxLayout(footer)
        f_lay.setContentsMargins(16, 10, 16, 12)
        f_lay.setSpacing(8)

        self.progress_bar = ThinProgressBar(footer)
        self.progress_bar.setVisible(False)
        f_lay.addWidget(self.progress_bar)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(8)
        self.summary_lbl = ThemedLabel(u"就绪", "SmallMuted", footer)
        bar.addWidget(self.summary_lbl, 1)

        self.btn_cancel = ActionButton(u"取消", kind="danger", parent=footer)
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self._cancel_task)
        bar.addWidget(self.btn_cancel)

        self.btn_execute = ActionButton(u"开始重命名", kind="primary_sm", parent=footer)
        self.btn_execute.setEnabled(False)
        self.btn_execute.clicked.connect(self._run_execute)
        bar.addWidget(self.btn_execute)
        f_lay.addLayout(bar)
        lay.addWidget(footer)
        return self.preview_card

    def _make_input(self, placeholder, mono=False):
        w = FieldInput(placeholder=placeholder, height=30, mono=mono, parent=self.rule_card)
        w.text_changed.connect(self._schedule_plan)
        self._inputs.append(w)
        return w

    def _make_num_input(self, default_val, lo, hi):
        w = FieldInput(placeholder=default_val, height=30, mono=True, parent=self.rule_card)
        w.edit.setValidator(QtGui.QIntValidator(lo, hi, w.edit))
        w.setText(default_val)
        w.text_changed.connect(self._schedule_plan)
        self._inputs.append(w)
        return w

    def apply_mode(self, mode):
        for w in self._inputs:
            w.apply_mode(mode)

    def _schedule_plan(self, *_args):
        if self._scanned_files:
            self._debounce.start()

    def _on_filter_toggled(self, checked):
        self.model.set_only_issues(checked)

    def _build_rule(self):
        if not _HAS_CORE:
            return None

        def _int_val(field, default):
            try:
                return int(field.text().strip())
            except Exception:
                return default

        return RenameRule(
            template=self.inp_template.text() or "{name}",
            keep_ext=True,
            find=self.inp_find.text(),
            replace=self.inp_replace.text(),
            use_regex=self.chk_regex.isChecked(),
            case_sensitive=self.chk_case_sens.isChecked(),
            case_mode=self.sel_case.value,
            illegal_policy=self.sel_illegal.value,
            conflict_policy=self.sel_conflict.value,
            seq_start=_int_val(self.inp_start, 1),
            seq_step=max(1, _int_val(self.inp_step, 1)),
            seq_pad=max(1, _int_val(self.inp_pad, 3)),
            date_source="ctime" if supports_creation_time() else "mtime",
        )

    def choose_folder(self):
        if self._busy:
            return
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, u"选择要批量重命名的文件夹")
        if not folder:
            return
        if _HAS_CORE:
            level, reason = check_protected_dir(folder)
            if level == "block":
                QtWidgets.QMessageBox.warning(self, u"禁止操作", reason or u"系统核心目录不允许批量重命名。")
                return
            if level == "warn":
                ans = QtWidgets.QMessageBox.question(
                    self, u"确认目录",
                    u"%s\n\n确定要扫描该目录吗？" % (reason or folder),
                )
                if ans != QtWidgets.QMessageBox.Yes:
                    return
        self._folder = folder
        self.folder_lbl.setText(folder)
        self.folder_lbl.setToolTip(folder)
        self._start_scan()

    def _rescan_if_loaded(self, *_args):
        if self._folder and not self._busy:
            self._start_scan()

    def _set_busy(self, busy, status_text=None):
        self._busy = bool(busy)
        for w in (self.btn_pick, self.btn_execute, self.btn_undo,
                  self.chk_recursive, self.chk_hidden):
            w.setEnabled(not self._busy)
        self.btn_cancel.setVisible(self._busy)
        self.progress_bar.setVisible(self._busy)
        if not self._busy:
            self.progress_bar.set_progress(0, 1)
            self._sync_action_buttons()
        if status_text:
            self.summary_lbl.setText(status_text)
        self.busy_changed.emit(self._busy)

    def _sync_action_buttons(self):
        ok_cnt = self._plan.ok_count if self._plan is not None else 0
        self.btn_execute.setEnabled((not self._busy) and _HAS_CORE and ok_cnt > 0)
        self.btn_undo.setEnabled((not self._busy) and _HAS_CORE and self._last_batch is not None)

    def _cancel_task(self):
        self._cancel_event.set()
        self.summary_lbl.setText(u"正在取消…")

    def _start_scan(self):
        if not _HAS_CORE or not self._folder:
            return
        self._cancel_event.clear()
        self._set_busy(True, u"正在扫描目录…")
        root_dir = self._folder
        recursive = self.chk_recursive.isChecked()
        hidden = self.chk_hidden.isChecked()

        def worker():
            try:
                files, stats = scan_directory(
                    root_dir, recursive=recursive, include_hidden=hidden,
                    on_progress=lambda d, f: self._scan_progress.emit(d, f),
                    cancel_event=self._cancel_event,
                )
                self._scan_done.emit(files, stats, "")
            except Exception as exc:
                self._scan_done.emit([], {}, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_scan_progress(self, dirs_cnt, files_cnt):
        self.summary_lbl.setText(u"已扫描 %d 个目录 · %d 个文件…" % (dirs_cnt, files_cnt))

    def _on_scan_done(self, files, stats, err):
        self._set_busy(False)
        if err:
            self._scanned_files = []
            self._plan = None
            self.model.set_items([])
            self.preview_stack.setCurrentIndex(0)
            self.empty_hint.setText(u"无法读取该文件夹：%s" % err)
            self.summary_lbl.setText(u"扫描失败")
            return
        self._scanned_files = list(files)
        self._recompute_plan()

    def _recompute_plan(self):
        if not _HAS_CORE or not self._scanned_files:
            self._plan = None
            self.model.set_items([])
            self.preview_meta.setText(u"0 项")
            self.preview_stack.setCurrentIndex(0)
            self._sync_action_buttons()
            return
        rule = self._build_rule()
        plan = build_plan(self._scanned_files, rule)
        self._plan = plan
        self.model.set_items(plan.items)
        self.preview_stack.setCurrentIndex(1 if plan.items else 0)
        s = plan.summary()
        self.preview_meta.setText(u"%d 项 · %d 目录" % (s["total"], s["dirs"]))
        if plan.template_error:
            self.summary_lbl.setText(u"规则错误：%s" % plan.template_error)
        else:
            parts = [u"可改 %d" % s["ok"], u"冲突 %d" % s["conflict"],
                     u"非法 %d" % s["invalid"], u"未变 %d" % s["unchanged"]]
            if plan.date_fallback_notice:
                parts.append(plan.date_fallback_notice)
            self.summary_lbl.setText(u" · ".join(parts))
        self._sync_action_buttons()

    def _run_execute(self):
        if self._busy or not _HAS_CORE or self._plan is None or self._plan.ok_count <= 0:
            return
        s = self._plan.summary()
        if s["ok"] > 100 or s["conflict"] > 0 or s["invalid"] > 0:
            msg = u"即将重命名 %d 个文件（冲突 %d · 非法 %d 将跳过）。\n确认继续执行？" % (
                s["ok"], s["conflict"], s["invalid"])
            if QtWidgets.QMessageBox.question(self, u"确认批量重命名", msg) != QtWidgets.QMessageBox.Yes:
                return
        self._cancel_event.clear()
        self._set_busy(True, u"正在重命名…")
        plan = self._plan

        def worker():
            res = execute_plan(
                plan, store=self.store,
                on_progress=lambda cur, tot: self._exec_progress.emit(cur, tot),
                cancel_event=self._cancel_event,
            )
            self._exec_done.emit(res)

        threading.Thread(target=worker, daemon=True).start()

    def _on_exec_progress(self, done_cnt, total_cnt):
        self.progress_bar.set_progress(done_cnt, total_cnt)
        self.summary_lbl.setText(u"正在重命名 %d / %d…" % (done_cnt, total_cnt))

    def _on_exec_done(self, res):
        self._set_busy(False)
        self.refresh_batches()
        if res.error:
            QtWidgets.QMessageBox.warning(self, u"重命名未完成", res.error)
            self.summary_lbl.setText(res.error)
        else:
            tag = u"已取消：" if res.cancelled else u"完成："
            self.summary_lbl.setText(
                u"%s成功 %d 项，失败 %d 项" % (tag, res.ok_count, res.fail_count))
        if res.ok_count > 0:
            self.index_updated.emit()
            if self._folder:
                self._start_scan()

    def refresh_batches(self):
        self._last_batch = None
        if _HAS_CORE:
            try:
                for b in list_batches(limit=20):
                    if (not b.undone) and b.ok_count > 0:
                        self._last_batch = b
                        break
            except Exception:
                self._last_batch = None
        if self._last_batch is not None:
            self.btn_undo.setToolTip(
                u"撤销批次 %s（%d 个文件）" % (self._last_batch.batch_id, self._last_batch.ok_count))
        else:
            self.btn_undo.setToolTip(u"暂无可撤销的批次")
        self._sync_action_buttons()

    def _run_undo(self):
        if self._busy or not _HAS_CORE or self._last_batch is None:
            return
        bid = self._last_batch.batch_id
        ans = QtWidgets.QMessageBox.question(
            self, u"撤销上一批",
            u"确定撤销批次 %s（共 %d 项）？" % (bid, self._last_batch.ok_count),
        )
        if ans != QtWidgets.QMessageBox.Yes:
            return
        self._cancel_event.clear()
        self._set_busy(True, u"正在撤销上一批…")

        def worker():
            res = undo_batch(
                bid, store=self.store,
                on_progress=lambda cur, tot: self._exec_progress.emit(cur, tot),
                cancel_event=self._cancel_event,
            )
            self._undo_done.emit(res)

        threading.Thread(target=worker, daemon=True).start()

    def _on_undo_done(self, res):
        self._set_busy(False)
        self.refresh_batches()
        if res.error:
            QtWidgets.QMessageBox.warning(self, u"撤销失败", res.error)
            self.summary_lbl.setText(res.error)
        else:
            skipped = res.missing_count + res.modified_count + res.conflict_count
            self.summary_lbl.setText(
                u"撤销完成：恢复 %d 项，跳过 %d 项，失败 %d 项" % (res.restored_count, skipped, res.fail_count))
        if res.restored_count > 0:
            self.index_updated.emit()
            if self._folder:
                self._start_scan()
