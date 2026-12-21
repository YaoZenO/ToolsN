# -*- coding: utf-8 -*-
"""批量重命名的勾选与扩展名筛选（零 GUI 依赖，兼容 Python 3.8.10）。

对应方案 F-02「勾选 / 全选 / 反选 / 按扩展名筛选」：只对勾选项生成执行计划。
本模块只维护「哪些路径参与计划」这一件事，不碰文件系统，也不碰任何 Qt 类型，
因此可以直接被属性测试覆盖。
"""
from typing import Dict, Iterable, List, Optional, Set, Tuple

NO_EXT_LABEL = u"（无扩展名）"


def norm_ext(ext):
    """把扩展名归一成小写、无点、无空白的比较键。"""
    if not ext:
        return ""
    text = str(ext).strip().lower()
    while text.startswith("."):
        text = text[1:]
    return text


def ext_label(ext):
    """扩展名的展示文本；无扩展名返回统一占位标签。"""
    key = norm_ext(ext)
    return (".%s" % key) if key else NO_EXT_LABEL


def _file_ext(sf):
    return norm_ext(getattr(sf, "ext", "") or "")


def collect_extensions(files):
    """统计扩展名分布，返回按数量降序、名称升序排列的 [(键, 数量)]。

    键为 norm_ext 归一化结果（无扩展名为空串），数量为该扩展名的文件数。
    """
    counts = {}  # type: Dict[str, int]
    for sf in files:
        key = _file_ext(sf)
        counts[key] = counts.get(key, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


class Selection(object):
    """按路径记录勾选状态，并叠加一层扩展名白名单筛选。

    语义约定：
    - 扩展名筛选决定「可见集合」，不在白名单里的文件既不显示也不参与计划；
    - 勾选状态只对可见集合生效，被取消勾选的路径即使扩展名放行也不参与计划；
    - 状态以路径为键，因此重新扫描或规则变更后勾选结果不会丢。
    """

    def __init__(self):
        self._excluded = set()  # type: Set[str]
        self._ext_allow = None  # type: Optional[Set[str]]

    # ---------- 状态 ----------
    def reset(self):
        """清空勾选与扩展名筛选（换文件夹时调用）。"""
        self._excluded = set()
        self._ext_allow = None

    def ext_filter(self):
        """当前扩展名白名单；None 表示不限。"""
        return None if self._ext_allow is None else sorted(self._ext_allow)

    def set_ext_filter(self, exts):
        """设置扩展名白名单；传 None 或空序列表示不限。"""
        if not exts:
            self._ext_allow = None
            return
        keys = set(norm_ext(e) for e in exts)
        self._ext_allow = keys or None

    # ---------- 判定 ----------
    def allows_ext(self, ext):
        """该扩展名是否在可见集合内。"""
        if self._ext_allow is None:
            return True
        return norm_ext(ext) in self._ext_allow

    def is_visible(self, sf):
        return self.allows_ext(getattr(sf, "ext", "") or "")

    def is_checked(self, path, ext=""):
        """路径是否参与计划：必须先通过扩展名筛选，且未被取消勾选。"""
        return self.allows_ext(ext) and path not in self._excluded

    # ---------- 变更 ----------
    def set_checked(self, path, checked):
        if checked:
            self._excluded.discard(path)
        else:
            self._excluded.add(path)

    def toggle(self, path, ext=""):
        """在可见集合内翻转单个路径的勾选状态，返回翻转后的值。"""
        if not self.allows_ext(ext):
            return False
        now = path not in self._excluded
        self.set_checked(path, not now)
        return not now

    def set_all(self, files, checked):
        """对当前可见集合整体勾选或取消勾选。"""
        for sf in files:
            if not self.is_visible(sf):
                continue
            self.set_checked(sf.path, checked)

    def invert(self, files):
        """对当前可见集合整体反选。"""
        for sf in files:
            if not self.is_visible(sf):
                continue
            self.set_checked(sf.path, sf.path in self._excluded)

    # ---------- 输出 ----------
    def visible_files(self, files):
        """通过扩展名筛选的文件（不写勾选标记，用于预览全量对照）。"""
        return [sf for sf in files if self.is_visible(sf)]

    def apply(self, files):
        """返回真正参与执行计划的 ScannedFile 列表，并就地写好 checked 标记。"""
        picked = []
        for sf in files:
            sf.checked = self.is_checked(sf.path, getattr(sf, "ext", "") or "")
            if sf.checked:
                picked.append(sf)
        return picked

    def counts(self, files):
        """返回 {total, visible, checked, excluded} 四个计数。"""
        total = len(files)
        visible = 0
        checked = 0
        for sf in files:
            if not self.is_visible(sf):
                continue
            visible += 1
            if sf.path not in self._excluded:
                checked += 1
        return {"total": total, "visible": visible, "checked": checked,
                "excluded": visible - checked}
