# -*- coding: utf-8 -*-
"""跨平台文件名约束、大小写敏感探测与时间属性封装（零 GUI 依赖，兼容 Python 3.8.10）。"""
import os
import sys
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

IS_WINDOWS = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"
IS_LINUX = not IS_WINDOWS and not IS_MACOS

WIN_ILLEGAL_CHARS = frozenset('<>:"/\\|?*')
MAC_ILLEGAL_CHARS = frozenset("/:\x00")
LINUX_ILLEGAL_CHARS = frozenset("/\x00")
WIN_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {"COM%d" % i for i in range(1, 10)}
    | {"LPT%d" % i for i in range(1, 10)}
)

MAX_SEGMENT_LEN = 255
MAX_PATH_WIN = 260
MAX_PATH_MAC = 1024
MAX_PATH_LINUX = 4096

_FILE_ATTRIBUTE_HIDDEN = 0x2
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400
_CASE_PROBE_CACHE = {}  # type: Dict[str, bool]


def _resolve_platform(platform_name=None):
    p = (platform_name or sys.platform).lower()
    if p.startswith("win"):
        return "win32"
    if p == "darwin" or p.startswith("mac"):
        return "darwin"
    return "linux"


def normalize_nfc(text):
    """将 Unicode 字符串归一化为 NFC，消除 macOS HFS+/APFS NFD 假重名。"""
    return unicodedata.normalize("NFC", text)


def is_case_insensitive_fs(directory):
    """探测目录所在文件系统是否大小写不敏感（结果按目录缓存）。"""
    key = str(directory)
    if key in _CASE_PROBE_CACHE:
        return _CASE_PROBE_CACHE[key]
    pid = os.getpid()
    probe_lo = os.path.join(key, ".yaokit-case-probe-%d-a" % pid)
    probe_hi = os.path.join(key, ".yaokit-case-probe-%d-A" % pid)
    result = IS_WINDOWS or IS_MACOS
    created = False
    try:
        if not os.path.lexists(probe_lo) and not os.path.lexists(probe_hi):
            fd = os.open(probe_lo, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            created = True
            result = os.path.lexists(probe_hi)
    except OSError:
        result = IS_WINDOWS or IS_MACOS
    finally:
        if created:
            try:
                os.unlink(probe_lo)
            except OSError:
                pass
    _CASE_PROBE_CACHE[key] = result
    return result


def norm_key(path, case_insensitive=None):
    """生成冲突判重归一化键：NFC 归一化 + 不敏感文件系统转小写。"""
    s = normalize_nfc(str(path))
    if case_insensitive is None:
        case_insensitive = IS_WINDOWS or IS_MACOS
    return s.casefold() if case_insensitive else s


def supports_creation_time(platform_name=None):
    """Windows 与 macOS 支持创建时间；Linux Python 3.8 无 birthtime。"""
    return _resolve_platform(platform_name) in ("win32", "darwin")


def get_file_date(stat_result, use_ctime=True, platform_name=None):
    """返回 (时间戳, 是否回退修改时间)：Win 用 st_ctime，macOS 用 st_birthtime，Linux 回退 st_mtime。"""
    mtime = float(getattr(stat_result, "st_mtime", 0.0))
    if not use_ctime:
        return (mtime, False)
    plat = _resolve_platform(platform_name)
    if plat == "win32":
        return (float(getattr(stat_result, "st_ctime", mtime)), False)
    if plat == "darwin":
        bt = getattr(stat_result, "st_birthtime", None)
        return (float(bt), False) if bt is not None else (mtime, True)
    return (mtime, True)


def is_reparse_or_symlink(path, entry=None):
    """判断路径是否为符号链接或 Windows 重解析点（junction 等）。"""
    try:
        if (entry is not None and entry.is_symlink()) or os.path.islink(path):
            return True
    except OSError:
        pass
    if IS_WINDOWS:
        try:
            attrs = getattr(os.lstat(path), "st_file_attributes", 0)
            return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)
        except OSError:
            pass
    return False


def is_hidden_entry(name, full_path=None, stat_result=None):
    """判断文件/目录是否为隐藏项。"""
    if name.startswith("."):
        return True
    if IS_WINDOWS:
        st = stat_result
        if st is None and full_path:
            try:
                st = os.lstat(full_path)
            except OSError:
                st = None
        if st is not None and (getattr(st, "st_file_attributes", 0) & _FILE_ATTRIBUTE_HIDDEN):
            return True
    return False


def illegal_chars_for_platform(platform_name=None):
    plat = _resolve_platform(platform_name)
    if plat == "win32":
        return set(WIN_ILLEGAL_CHARS) | {chr(i) for i in range(32)}
    return set(MAC_ILLEGAL_CHARS if plat == "darwin" else LINUX_ILLEGAL_CHARS)


def clean_illegal_chars(text, policy="block", replacement="_", platform_name=None):
    """按策略处理非法字符，返回 (处理后文本, 检出的非法字符去重列表)。"""
    illegal = illegal_chars_for_platform(platform_name)
    found, seen = [], set()
    for ch in text:
        if ch in illegal and ch not in seen:
            seen.add(ch)
            found.append(ch)
    if not found or policy == "block":
        return (text, found)
    if policy == "remove":
        return ("".join(ch for ch in text if ch not in illegal), found)
    rep = replacement if replacement not in illegal else "_"
    return ("".join(rep if ch in illegal else ch for ch in text), found)


def validate_filename(filename, parent_dir, platform_name=None):
    """校验单个目标文件名，返回 [(level, c_code, v_code, message), ...]。"""
    plat = _resolve_platform(platform_name)
    issues = []  # type: List[Tuple[str, str, str, str]]
    if not filename or not filename.strip():
        return [("error", "C-05", "V-02", u"结果文件名为空")]
    if "/" in filename or "\\" in filename:
        return [("error", "C-05", "V-03", u"文件名不能包含路径分隔符")]
    if filename.startswith("."):
        issues.append(("warn", "", "V-04", u"将成为隐藏文件"))

    illegal = illegal_chars_for_platform(plat)
    bad = [ch for ch in filename if ch in illegal]
    if bad:
        issues.append(("error", "C-05", "V-05", u"包含非法字符：%s" % "".join(sorted(set(bad)))))

    if plat == "win32":
        if filename.endswith(".") or filename.endswith(" "):
            issues.append(("error", "C-07", "V-07", u"Windows 不允许文件名以空格或点结尾"))
        head = filename.split(".", 1)[0].rstrip(" ").upper()
        if head in WIN_RESERVED_NAMES:
            issues.append(("error", "C-07", "V-07", u"Windows 保留文件名：%s" % head))

    seg_len = len(filename) if plat == "win32" else len(filename.encode("utf-8"))
    if seg_len > MAX_SEGMENT_LEN:
        issues.append(("error", "C-06", "V-06", u"文件名过长（%d > %d）" % (seg_len, MAX_SEGMENT_LEN)))

    full_path = os.path.join(str(parent_dir), filename)
    max_path = MAX_PATH_WIN if plat == "win32" else (MAX_PATH_MAC if plat == "darwin" else MAX_PATH_LINUX)
    path_len = len(full_path) if plat == "win32" else len(full_path.encode("utf-8"))
    if path_len > max_path:
        issues.append(("error", "C-06", "V-06", u"目标路径过长（%d > %d），请缩短模板" % (path_len, max_path)))
    return issues


def check_protected_dir(folder_path, platform_name=None):
    """系统目录保护：返回 ('ok', '') | ('warn', reason) | ('block', reason)。"""
    plat = _resolve_platform(platform_name)
    raw = str(folder_path)
    if plat == "win32":
        resolved = str(Path(raw).resolve()) if IS_WINDOWS else raw
        low = resolved.rstrip("\\/").lower()
        if len(low) == 2 and low[1] == ":":
            return ("block", u"禁止直接对磁盘根目录执行批量重命名")
        sys_root = os.environ.get("SYSTEMROOT", r"C:\Windows").rstrip("\\/").lower()
        if low == sys_root or low.startswith(sys_root + "\\"):
            return ("block", u"禁止对 Windows 系统目录执行批量重命名")
        for env_key in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
            pf = os.environ.get(env_key, "").rstrip("\\/").lower()
            if pf and (low == pf or low.startswith(pf + "\\")):
                return ("warn", u"所选目录位于程序安装目录，请谨慎操作")
        if low == str(Path.home().resolve()).rstrip("\\/").lower():
            return ("warn", u"所选为用户主目录根，请确认是否继续")
        return ("ok", "")

    resolved = raw.replace("\\", "/") if IS_WINDOWS else str(Path(raw).resolve())
    if resolved in ("/", "/System") or resolved.startswith("/System/"):
        return ("block", u"禁止对系统根目录执行批量重命名")
    if resolved in ("/usr", "/etc") or resolved.startswith(("/usr/", "/etc/")):
        return ("warn", u"所选为系统配置目录，请谨慎操作")
    if not IS_WINDOWS and resolved == str(Path.home().resolve()):
        return ("warn", u"所选为用户主目录根，请确认是否继续")
    return ("ok", "")
