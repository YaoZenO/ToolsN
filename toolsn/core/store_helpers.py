# -*- coding: utf-8 -*-
"""Store 的模块级纯函数：LIKE 模式转义、摘要切片、目录速览与系统打开方式（零 GUI 依赖）。

从 store.py 拆出来是为了守住 AGENTS.md 守则 A 的单文件上限：
store.py 只留 Store 类本身，这里放不依赖数据库状态的独立函数。
store.py 仍然再导出 open_path / reveal_path，页面导入路径不变。
"""
import os
import subprocess
from pathlib import Path

from toolsn.paths import IS_WINDOWS


def escape_like(text):
    """转义 LIKE 模式里的 \\ % _，必须配合 SQL 里的 ESCAPE '\\' 使用。

    不转义的话，目录名里的 _ 与 % 会被当成通配符：移除 `a_b` 这个索引文件夹时，
    `aXb` 下的文档会一起被删掉（已实测复现）。
    """
    return (str(text).replace("\\", "\\\\").replace("%", "\\%")
            .replace("_", "\\_"))


def like_pattern(term):
    """把用户输入包成 LIKE 模式，顺便转义 % 与 _。

    不转义的话，搜「100%」会把 % 当通配符，搜「a_b」会连 aXb 一起命中。
    """
    return "%" + escape_like(term) + "%"


def plain_snippet(body, query, radius=36):
    """按查询词切一段正文摘要，命中处用 [[ ]] 包起来供界面高亮。"""
    lowered = body.lower()
    terms = [term for term in query.lower().split() if term]
    if not terms:
        terms = [query.lower()]
    anchor = -1
    anchor_term = terms[0]
    for term in terms:
        position = lowered.find(term)
        if position >= 0:
            anchor = position
            anchor_term = term
            break
    if anchor < 0:
        return body[:110].replace("\n", " ")

    start = max(0, anchor - radius)
    end = min(len(body), anchor + len(anchor_term) + radius)
    window = body[start:end].replace("\n", " ")
    window_lower = window.lower()
    marks = []
    for term in terms:
        cursor = 0
        while True:
            found = window_lower.find(term, cursor)
            if found < 0:
                break
            marks.append((found, found + len(term)))
            cursor = found + len(term)
    if not marks:
        return window
    marks.sort()
    merged = []
    for begin, finish in marks:
        if merged and begin <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], finish))
        else:
            merged.append((begin, finish))
    pieces = []
    cursor = 0
    for begin, finish in merged:
        pieces.append(window[cursor:begin])
        pieces.append("[[" + window[begin:finish] + "]]")
        cursor = finish
    pieces.append(window[cursor:])
    return "".join(pieces)


def dir_summary(path):
    """预览面板里给文件夹一行"装着什么"，读不到就直说读不到。"""
    try:
        entries = list(os.scandir(str(path)))
    except OSError:
        return u"无法读取（可能已删除或没有权限）"
    folders = files = 0
    for entry in entries:
        try:
            if entry.is_dir():
                folders += 1
            else:
                files += 1
        except OSError:
            continue
    total = folders + files
    if total == 0:
        return u"空文件夹"
    return u"%d 个子文件夹、%d 个文件，共 %d 项" % (folders, files, total)


def open_path(path):
    """用系统默认程序打开文件。Windows 用 startfile，Linux 用 xdg-open。"""
    target = str(path)
    try:
        if IS_WINDOWS:
            os.startfile(target)
        else:
            subprocess.Popen(["xdg-open", target],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def reveal_path(path):
    """在文件管理器里定位文件。

    Windows 用 explorer /select；Linux 没有统一的“选中某个文件”接口，
    退一步打开所在目录——这仍然比直接打开文件更有用。
    """
    target = Path(path)
    try:
        if IS_WINDOWS:
            subprocess.Popen(["explorer", "/select,", str(target)])
        else:
            folder = target.parent if target.parent.exists() else Path.home()
            subprocess.Popen(["xdg-open", str(folder)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False
