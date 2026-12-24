# -*- coding: utf-8 -*-
"""日期文件夹自动校正：名字里的日期跟随内部文件最新修改时间。

约定：只管理名字以 8 位日期开头的文件夹，如 ``20261224`` 或
``20261224_项目资料``。日期段表示「里面的内容都是这天之前的」；
之后有新文件放入或旧文件被修改，内容最新修改时间越过名字里的日期，
下次打开 ToolsN 时把日期段更新为内容最新修改的那一天，后缀原样保留。

红线：零 GUI 依赖、兼容 Python 3.8.10、不跟随符号链接、只按天比较
（同一天内反复修改不触发改名）、目标名已存在或改名失败时跳过并报告，
绝不覆盖、绝不硬改。
"""
import os
import re
from datetime import datetime

from toolsn.core.rename_platform import is_hidden_entry

# 8 位日期打头，后面要么结束、要么跟非数字分隔（避免把 9 位以上数字串误认成日期）
_DATE_PREFIX = re.compile(r"^(\d{8})(?=$|[^0-9])")


def parse_date_prefix(name):
    """解析文件夹名开头的日期段。返回 (日期字符串, 后缀) 或 None。

    日期必须是真实存在的日期（20261340、20260230 这类直接判无效，不管理）。
    """
    match = _DATE_PREFIX.match(name or "")
    if not match:
        return None
    stamp = match.group(1)
    try:
        datetime.strptime(stamp, "%Y%m%d")
    except ValueError:
        return None
    return stamp, name[match.end(1):]


def latest_content_mtime(folder, include_hidden=False):
    """递归扫文件夹内部文件，返回最新修改时间（epoch 秒）；无文件返回 None。

    不跟随符号链接（链接本身也不计入，避免指向外部文件的链接把日期带偏）；
    默认跳过隐藏文件与隐藏目录。单个条目读不到就跳过，不中断整次扫描。

    隐藏判定复用 rename_platform.is_hidden_entry：只看点开头会漏掉 Windows 的
    属性隐藏位（实测：把文件设成 FILE_ATTRIBUTE_HIDDEN 后仍被算进最新时间）。
    """
    latest = None
    stack = [str(folder)]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            if not include_hidden and is_hidden_entry(entry.name, entry.path):
                continue
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    mtime = entry.stat(follow_symlinks=False).st_mtime
                    if latest is None or mtime > latest:
                        latest = mtime
            except OSError:
                continue
    return latest


def desired_name(folder_name, latest_mtime):
    """按内容最新修改时间算应有的文件夹名；无需改名或不合约定返回 None。

    只在内容日期「晚于」名字日期时才改：内容比名字旧说明名字是用户
    有意留的（例如预先建好的未来日期文件夹），不回退。
    """
    parsed = parse_date_prefix(folder_name)
    if parsed is None or latest_mtime is None:
        return None
    stamp, suffix = parsed
    content_stamp = datetime.fromtimestamp(latest_mtime).strftime("%Y%m%d")
    if content_stamp <= stamp:
        return None
    return content_stamp + suffix


def plan_corrections(roots, include_hidden=False):
    """扫描登记的根目录（一层），返回待校正列表。

    每项为 dict：src（现路径）、dst（目标路径）、latest_mtime。
    根目录本身不改名，只看它直接下层的日期文件夹；嵌套的日期文件夹
    不单独管理（外层改名后内层路径随之变化，留给用户登记内层根目录）。
    """
    plans = []
    seen = set()
    for root in roots or []:
        root = str(root)
        if root in seen:
            continue
        seen.add(root)
        try:
            entries = list(os.scandir(root))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            if parse_date_prefix(entry.name) is None:
                continue
            latest = latest_content_mtime(entry.path, include_hidden=include_hidden)
            new_name = desired_name(entry.name, latest)
            if new_name is None:
                continue
            plans.append({
                "src": entry.path,
                "dst": os.path.join(root, new_name),
                "latest_mtime": latest,
            })
    return plans


def apply_corrections(plans):
    """执行校正，返回 (已改名 [(src, dst)], 跳过 [(src, 原因)])。

    目标已存在、源已消失、被占用改不动（Windows 下文件被打开）都只跳过
    并报告，下次启动再试；不做两阶段中转——日期只增不减，
    同一根目录下不会出现 A→B、B→A 的环。
    """
    done = []
    skipped = []
    for plan in plans or []:
        src, dst = plan["src"], plan["dst"]
        if os.path.lexists(dst):
            skipped.append((src, u"目标文件夹已存在：%s" % os.path.basename(dst)))
            continue
        try:
            os.rename(src, dst)
        except OSError as exc:
            skipped.append((src, u"改名失败（可能有文件被占用）：%s" % exc))
            continue
        done.append((src, dst))
    return done, skipped


def correct_date_folders(roots, include_hidden=False):
    """打开软件时的一键校正：扫描 + 执行，返回 (done, skipped)。"""
    return apply_corrections(plan_corrections(roots, include_hidden=include_hidden))
