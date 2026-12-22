# -*- coding: utf-8 -*-
"""批量重命名工具页：左规则右预览（万级虚拟化 QTableView + 勾选筛选 + 后台线程可取消 + 零 QSS 换肤）。"""
import threading

from toolsn.ui.qt import (
    ALIGN_CENTER, ALIGN_TOP, FRAME_NO_FRAME, NO_EDIT, RESIZE_FIXED,
    RESIZE_STRETCH, SCROLL_OFF, SELECT_ROWS, SINGLE_SELECTION, QtCore,
    QtWidgets, Signal,
)
from toolsn.ui.rename_batches import pick_batch_for_undo
from toolsn.ui.rename_rule_card import RuleCard
from toolsn.ui.rename_select_bar import SelectionBar
from toolsn.ui.rename_inputs import ThemedToggle, ThinProgressBar
from toolsn.ui.rename_widgets import (
    RenameCellDelegate, RenamePreviewModel, ThemedHeaderView,
)
from toolsn.ui.widgets import ActionButton, Card, ThemedBox, ThemedLabel

try:
    from toolsn.core.rename import (
        build_plan, execute_plan, list_batches, scan_directory, undo_batch,
    )
    from toolsn.core.rename_platform import check_protected_dir
    from toolsn.core.rename_select import Selection, collect_extensions, ext_label
    _HAS_CORE = True
except ImportError:  # pragma: no cover - 仅在 core 缺失时触发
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

    def __init__(self, store, parent=None):
        super(RenamePage, self).__init__(parent)
        self.store = store
        self._folder = ""
        self._scanned_files = []
        self._plan = None
        self._ok_items = []
        self._busy = False
        self._cancel_event = threading.Event()
        self._last_batch = None
        self.selection = Selection() if _HAS_CORE else None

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

    # ---------- 构建 ----------
    def _build(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 24)
        root.setSpacing(0)

        head = QtWidgets.QHBoxLayout()
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(6)
        t = ThemedLabel(u"批量重命名", "PageTitle", self)
        t.setFixedHeight(34)
        sub = ThemedLabel(u"先预览再改名，默认保留扩展名，每批落盘可撤销", "PageSub", self)
        titles.addWidget(t)
        titles.addWidget(sub)
        head.addLayout(titles, 1)

        self.btn_history = ActionButton(u"历史批次", kind="secondary", parent=self)
        self.btn_history.clicked.connect(self._open_history)
        head.addWidget(self.btn_history, 0, ALIGN_TOP)

        self.btn_undo = ActionButton(u"撤销上一批", kind="secondary", parent=self)
        self.btn_undo.setEnabled(False)
        self.btn_undo.clicked.connect(lambda: self._run_undo())
        head.addWidget(self.btn_undo, 0, ALIGN_TOP)
        root.addLayout(head)
        root.addSpacing(18)

        body = QtWidgets.QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)
        self.rule = RuleCard(self)
        self.rule.pick_requested.connect(self.choose_folder)
        self.rule.rule_changed.connect(self._schedule_plan)
        self.rule.scan_option_changed.connect(self._rescan_if_loaded)
        body.addWidget(self.rule)
        body.addWidget(self._build_preview_card(), 1)
        root.addLayout(body, 1)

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
        lay.addSpacing(6)

        self.select_bar = SelectionBar(self.preview_card)
        self.select_bar.set_side_padding(15)
        self.select_bar.select_all.connect(self._on_select_all)
        self.select_bar.invert.connect(self._on_invert)
        self.select_bar.clear_all.connect(self._on_clear_all)
        self.select_bar.ext_filter_changed.connect(self._on_ext_filter)
        lay.addWidget(self.select_bar)
        lay.addSpacing(8)

        self.model = RenamePreviewModel(self)
        if self.selection is not None:
            self.model.set_selection(self.selection)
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
        self.table_view.clicked.connect(self._on_table_clicked)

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
        self.table_view.setColumnWidth(0, 108)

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

    # ---------- 外观与计划 ----------
    def apply_mode(self, mode):
        self.rule.apply_mode(mode)
        self.select_bar.apply_mode(mode)

    def _schedule_plan(self, *_args):
        if self._scanned_files:
            self._debounce.start()

    def _on_filter_toggled(self, checked):
        self.model.set_only_issues(checked)

    def _recompute_plan(self):
        if not _HAS_CORE or not self._scanned_files:
            self._plan = None
            self._ok_items = []
            self.model.set_items([])
            self.preview_meta.setText(u"0 项")
            self.preview_stack.setCurrentIndex(0)
            self._refresh_selection_ui()
            return

        # 预览要展示筛选内的全部文件（含未勾选），因此先把可见项的 checked 复位，
        # 真正执行时再按勾选取子集重建计划，保证冲突判定与磁盘状态一致。
        visible = self.selection.visible_files(self._scanned_files)
        for sf in visible:
            sf.checked = True
        rule = self.rule.build_rule()
        plan = build_plan(visible, rule) if visible else None
        self._plan = plan
        self._ok_items = [it for it in plan.items if it.status == "ok"] if plan else []
        self.model.set_items(plan.items if plan else [])
        self.preview_stack.setCurrentIndex(1 if plan and plan.items else 0)

        if plan is None or not plan.items:
            self.preview_meta.setText(u"0 项")
            self.summary_lbl.setText(u"当前筛选条件下没有文件")
        else:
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
        self._refresh_selection_ui()

    def _checked_ok_count(self):
        if not self._ok_items or self.selection is None:
            return 0
        return sum(1 for it in self._ok_items
                   if self.selection.is_checked(it.src, it.ext))

    def _refresh_selection_ui(self):
        if self.selection is not None:
            self.select_bar.set_counts(self.selection.counts(self._scanned_files))
        self.model.refresh_checks()
        self._sync_action_buttons()

    # ---------- 勾选与筛选 ----------
    def _on_table_clicked(self, index):
        if index.column() != 0 or self.selection is None:
            return
        item = self.model.row_at(index.row())
        if item is None:
            return
        src = getattr(item, "src", "") or (item.get("src", "") if isinstance(item, dict) else "")
        ext = getattr(item, "ext", "") or (item.get("ext", "") if isinstance(item, dict) else "")
        self.selection.toggle(src, ext)
        self._refresh_selection_ui()

    def _on_select_all(self):
        if self.selection is None or self._busy:
            return
        self.selection.set_all(self._scanned_files, True)
        self._refresh_selection_ui()

    def _on_invert(self):
        if self.selection is None or self._busy:
            return
        self.selection.invert(self._scanned_files)
        self._refresh_selection_ui()

    def _on_clear_all(self):
        if self.selection is None or self._busy:
            return
        self.selection.set_all(self._scanned_files, False)
        self._refresh_selection_ui()

    def _on_ext_filter(self, keys):
        if self.selection is None:
            return
        self.selection.set_ext_filter(keys)
        self._schedule_plan()

    # ---------- 目录与扫描 ----------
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
        self.rule.set_folder(folder)
        self._start_scan()

    def _rescan_if_loaded(self, *_args):
        if self._folder and not self._busy:
            self._start_scan()

    def _set_busy(self, busy, status_text=None):
        self._busy = bool(busy)
        self.rule.set_enabled(not self._busy)
        self.select_bar.set_enabled(not self._busy)
        for w in (self.btn_execute, self.btn_undo, self.btn_history):
            w.setEnabled(not self._busy and _HAS_CORE)
        self.btn_cancel.setVisible(self._busy)
        self.progress_bar.setVisible(self._busy)
        if not self._busy:
            self.progress_bar.set_progress(0, 1)
            self._sync_action_buttons()
        if status_text:
            self.summary_lbl.setText(status_text)
        self.busy_changed.emit(self._busy)

    def _sync_action_buttons(self):
        ok_cnt = self._checked_ok_count()
        self.btn_execute.setEnabled((not self._busy) and _HAS_CORE and ok_cnt > 0)
        self.btn_undo.setEnabled((not self._busy) and _HAS_CORE and self._last_batch is not None)
        self.btn_history.setEnabled((not self._busy) and _HAS_CORE)

    def _cancel_task(self):
        self._cancel_event.set()
        self.summary_lbl.setText(u"正在取消…")

    def _start_scan(self):
        if not _HAS_CORE or not self._folder:
            return
        self._cancel_event.clear()
        self._set_busy(True, u"正在扫描目录…")
        root_dir = self._folder
        opts = self.rule.scan_options()

        def worker():
            try:
                files, stats = scan_directory(
                    root_dir, recursive=opts["recursive"], include_hidden=opts["include_hidden"],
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
            self._ok_items = []
            self.model.set_items([])
            self.preview_stack.setCurrentIndex(0)
            self.empty_hint.setText(u"无法读取该文件夹：%s" % err)
            self.summary_lbl.setText(u"扫描失败")
            return
        self._scanned_files = list(files)
        if self.selection is not None:
            self.selection.reset()
            self.select_bar.set_extensions(
                collect_extensions(self._scanned_files), ext_label)
        self._recompute_plan()

    # ---------- 执行 ----------
    def _run_execute(self):
        if self._busy or not _HAS_CORE or self.selection is None:
            return
        picked = self.selection.apply(self._scanned_files)
        if not picked:
            return
        rule = self.rule.build_rule()
        plan = build_plan(picked, rule)
        if plan.ok_count <= 0:
            self.summary_lbl.setText(u"勾选项中没有可改名的文件")
            return
        s = plan.summary()
        if s["ok"] > 100 or s["conflict"] > 0 or s["invalid"] > 0:
            msg = u"即将重命名 %d 个文件（冲突 %d · 非法 %d 将跳过）。\n确认继续执行？" % (
                s["ok"], s["conflict"], s["invalid"])
            if QtWidgets.QMessageBox.question(self, u"确认批量重命名", msg) != QtWidgets.QMessageBox.Yes:
                return
        self._cancel_event.clear()
        self._set_busy(True, u"正在重命名…")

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

    # ---------- 撤销 ----------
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

    def _open_history(self):
        if self._busy or not _HAS_CORE:
            return
        try:
            batches = list_batches(limit=50)
        except Exception:
            batches = []
        if not batches:
            QtWidgets.QMessageBox.information(self, u"历史批次", u"还没有任何重命名批次。")
            return
        batch_id = pick_batch_for_undo(batches, parent=self)
        if batch_id:
            self._run_undo(batch_id)

    def _run_undo(self, batch_id=None):
        if self._busy or not _HAS_CORE:
            return
        if batch_id:
            target, count = batch_id, None
        elif self._last_batch is not None:
            target, count = self._last_batch.batch_id, self._last_batch.ok_count
        else:
            return
        tip = u"%d 项" % count if count is not None else u"该批次"
        ans = QtWidgets.QMessageBox.question(
            self, u"撤销批次", u"确定撤销批次 %s（共 %s）？" % (target, tip),
        )
        if ans != QtWidgets.QMessageBox.Yes:
            return
        self._cancel_event.clear()
        self._set_busy(True, u"正在撤销批次…")

        def worker():
            res = undo_batch(
                target, store=self.store,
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
