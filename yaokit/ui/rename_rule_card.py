# -*- coding: utf-8 -*-
"""批量重命名左侧「改名规则」卡片（零 QSS，控件与页面解耦，兼容 Python 3.8.10）。"""
from yaokit.ui.qt import ALIGN_TOP, QtGui, QtWidgets, Signal
from yaokit.ui.rename_inputs import ChoiceButton, FieldInput, ThemedToggle, TokenPill
from yaokit.ui.widgets import ActionButton, Card, InfoHint, ThemedBox, ThemedLabel

try:
    from yaokit.core.rename import RenameRule
    from yaokit.core.rename_platform import supports_creation_time
    _HAS_CORE = True
except ImportError:  # pragma: no cover - 仅在 core 缺失时触发
    _HAS_CORE = False


class RuleCard(Card):
    """文件夹选择 + 固定 5 段管线规则输入。

    只负责收集输入与发信号，不做任何扫描、计划或执行；页面据此保持薄壳。
    """

    pick_requested = Signal()
    rule_changed = Signal()
    scan_option_changed = Signal()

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

    TOKENS = (
        ("{name}", u"原文件名（不含扩展名）"),
        ("{n:3}", u"3位补零序号"),
        ("{date:%Y%m%d}", u"文件日期"),
        ("{parent}", u"上级目录名"),
    )

    def __init__(self, parent=None):
        super(RuleCard, self).__init__(parent)
        self.setFixedWidth(308)
        self._inputs = []
        self._build()

    # ---------- 构建 ----------
    def _build(self):
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 18)
        lay.setSpacing(0)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(4)
        top.addWidget(ThemedLabel(u"改名规则", "CardTitle", self))
        top.addWidget(InfoHint(self.RULE_TIP, self))
        top.addStretch(1)
        self.btn_pick = ActionButton(
            u"选择文件夹", kind="secondary", icon_name="folder", icon_size=14, parent=self)
        self.btn_pick.clicked.connect(self.pick_requested.emit)
        top.addWidget(self.btn_pick)
        lay.addLayout(top)
        lay.addSpacing(10)

        path_box = ThemedBox(kind="path", parent=self)
        pb = QtWidgets.QHBoxLayout(path_box)
        pb.setContentsMargins(10, 6, 10, 6)
        self.folder_lbl = ThemedLabel(u"尚未选择文件夹", "TinyMuted", path_box)
        pb.addWidget(self.folder_lbl, 1)
        lay.addWidget(path_box)
        lay.addSpacing(8)

        tog_row = QtWidgets.QHBoxLayout()
        tog_row.setSpacing(14)
        self.chk_recursive = ThemedToggle(u"递归子目录", checked=True, parent=self)
        self.chk_hidden = ThemedToggle(u"含隐藏文件", checked=False, parent=self)
        self.chk_recursive.toggled.connect(lambda _v: self.scan_option_changed.emit())
        self.chk_hidden.toggled.connect(lambda _v: self.scan_option_changed.emit())
        tog_row.addWidget(self.chk_recursive)
        tog_row.addWidget(self.chk_hidden)
        tog_row.addStretch(1)
        lay.addLayout(tog_row)
        lay.addSpacing(12)

        lay.addWidget(ThemedLabel(u"① 命名模板", "SmallMuted", self))
        lay.addSpacing(5)
        self.inp_template = self._make_input(u"{name}", mono=True)
        self.inp_template.setText("{name}")
        lay.addWidget(self.inp_template)
        lay.addSpacing(6)

        pills = QtWidgets.QHBoxLayout()
        pills.setSpacing(5)
        for tok, tip in self.TOKENS:
            pill = TokenPill(tok, tip=tip, parent=self)
            pill.clicked.connect(lambda checked=False, tk=tok: self.inp_template.insert_token(tk))
            pills.addWidget(pill)
        pills.addStretch(1)
        lay.addLayout(pills)
        lay.addSpacing(12)

        lay.addWidget(ThemedLabel(u"② 查找与替换", "SmallMuted", self))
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
        self.chk_regex = ThemedToggle(u"正则", checked=False, parent=self)
        self.chk_case_sens = ThemedToggle(u"区分大小写", checked=False, parent=self)
        self.chk_regex.toggled.connect(lambda _v: self.rule_changed.emit())
        self.chk_case_sens.toggled.connect(lambda _v: self.rule_changed.emit())
        opt_row.addWidget(self.chk_regex)
        opt_row.addWidget(self.chk_case_sens)
        opt_row.addStretch(1)
        lay.addLayout(opt_row)
        lay.addSpacing(12)

        lay.addWidget(ThemedLabel(u"③ 序号（起始 / 步长 / 位数）", "SmallMuted", self))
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
        grid.addWidget(ThemedLabel(u"④ 大小写", "SmallMuted", self), 0, 0)
        grid.addWidget(ThemedLabel(u"⑤ 冲突处理", "SmallMuted", self), 0, 1)
        self.sel_case = ChoiceButton(self.CASE_OPTIONS, initial="keep", parent=self)
        self.sel_conflict = ChoiceButton(self.CONFLICT_OPTIONS, initial="skip", parent=self)
        self.sel_case.changed.connect(lambda _v: self.rule_changed.emit())
        self.sel_conflict.changed.connect(lambda _v: self.rule_changed.emit())
        grid.addWidget(self.sel_case, 1, 0)
        grid.addWidget(self.sel_conflict, 1, 1)
        lay.addLayout(grid)
        lay.addSpacing(10)

        ill_row = QtWidgets.QHBoxLayout()
        ill_row.setSpacing(8)
        ill_row.addWidget(ThemedLabel(u"非法字符", "SmallMuted", self))
        self.sel_illegal = ChoiceButton(self.ILLEGAL_OPTIONS, initial="block", parent=self)
        self.sel_illegal.changed.connect(lambda _v: self.rule_changed.emit())
        ill_row.addWidget(self.sel_illegal, 1)
        lay.addLayout(ill_row)

        lay.addStretch(1)

    def _make_input(self, placeholder, mono=False):
        w = FieldInput(placeholder=placeholder, height=30, mono=mono, parent=self)
        w.text_changed.connect(lambda _t: self.rule_changed.emit())
        self._inputs.append(w)
        return w

    def _make_num_input(self, default_val, lo, hi):
        w = FieldInput(placeholder=default_val, height=30, mono=True, parent=self)
        w.edit.setValidator(QtGui.QIntValidator(lo, hi, w.edit))
        w.setText(default_val)
        w.text_changed.connect(lambda _t: self.rule_changed.emit())
        self._inputs.append(w)
        return w

    # ---------- 对外接口 ----------
    def apply_mode(self, mode):
        for w in self._inputs:
            w.apply_mode(mode)

    def set_folder(self, path):
        self.folder_lbl.setText(path or u"尚未选择文件夹")
        self.folder_lbl.setToolTip(path or "")

    def set_enabled(self, enabled):
        for w in (self.btn_pick, self.chk_recursive, self.chk_hidden):
            w.setEnabled(enabled)

    def scan_options(self):
        return {"recursive": self.chk_recursive.isChecked(),
                "include_hidden": self.chk_hidden.isChecked()}

    def build_rule(self):
        """把当前输入收敛成 RenameRule；core 缺失时返回 None。"""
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
