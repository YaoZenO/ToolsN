# -*- coding: utf-8 -*-
"""清理 ToolsN 的本地构建产物目录。

安全护栏（全部满足才删）：
  1. 目标名字必须在白名单内（只认构建/截图中间产物）；
  2. 解析符号链接后的真实路径必须位于仓库根之下；
  3. 目标不得被 git 跟踪（避免误删入库文件）；
  4. 给了 --expect-version 时，先用目录内的 ToolsN.exe doctor 实测版本，
     测不出或版本不符就拒绝删除；
  5. 默认只预览，加 --yes 才真正删除。

用法：
    python dev/clean_build.py                                  # 预览 _dist
    python dev/clean_build.py _dist _dist_stage                # 预览多个目录
    python dev/clean_build.py _dist --expect-version 0.1.1 --yes

只依赖 Python 3.8 标准库，可离线运行。
"""
import argparse
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 只认这些名字，其余一律拒绝
ALLOWED = (
    "dist",
    "_dist",
    "_dist2",
    "_dist_stage",
    "_shots",
    "_shots_test",
    "_shots_tmp",
    "release",
    os.path.join("build", "pyi"),
)

VERSION_RE = re.compile(r"\d+\.\d+\.\d+")


def _inside_root(path):
    root = os.path.realpath(ROOT)
    real = os.path.realpath(path)
    return real.startswith(root + os.sep)


def _git_tracked(rel):
    """返回 True/False；git 不可用或查询失败时返回 None（未知）。"""
    try:
        proc = subprocess.run(
            ["git", "ls-files", "--", rel],
            cwd=ROOT, capture_output=True, text=True,
            errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if proc.returncode != 0:
        return None
    return bool(proc.stdout.strip())


def _measure(path):
    files = 0
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path):
        for name in filenames:
            files += 1
            try:
                total += os.path.getsize(os.path.join(dirpath, name))
            except OSError:
                pass
    return files, total


def _human(size):
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return "%.1f %s" % (value, unit)
        value /= 1024.0
    return "%.1f GB" % value


def _find_exe(path):
    """在目录内找 ToolsN.exe。PyInstaller 产物在 <dir>/ToolsN/ToolsN.exe。"""
    for rel in (os.path.join("ToolsN", "ToolsN.exe"), "ToolsN.exe"):
        exe = os.path.join(path, rel)
        if os.path.isfile(exe):
            return exe
    return None


def _decode(raw):
    """exe 的输出可能是 UTF-8 也可能是 GBK/cp936，逐个试。"""
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "gbk", "cp936"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _probe_version(path):
    """跑目录里的 ToolsN.exe doctor 取版本号。返回 (版本号或 None, 说明)。"""
    exe = _find_exe(path)
    if exe is None:
        return None, "目录内没有 ToolsN.exe，无法核对版本"
    try:
        proc = subprocess.run([exe, "doctor"], capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return None, "doctor 超过 60 秒未返回（该 exe 可能已损坏）"
    except (OSError, subprocess.SubprocessError) as exc:
        return None, "无法执行 doctor: %s" % exc
    for line in _decode(proc.stdout).splitlines():
        if u"版本" in line:
            found = VERSION_RE.search(line)
            if found:
                return found.group(0), line.strip()
    return None, "doctor 输出里没有版本号"


def _check(rel, expect_version):
    """返回 (目标绝对路径, 可删与否, 说明)。"""
    path = os.path.join(ROOT, rel)

    if rel not in ALLOWED:
        return path, False, "不在白名单内，拒绝删除"

    if not os.path.isdir(path):
        return path, False, "目录不存在，跳过"

    if not _inside_root(path):
        return path, False, "真实路径不在仓库根之下，拒绝删除"

    tracked = _git_tracked(rel)
    if tracked is None:
        return path, False, "无法确认 git 跟踪状态（git 不可用？），拒绝删除"
    if tracked:
        return path, False, "该目录有文件被 git 跟踪，拒绝删除"

    if expect_version:
        version, note = _probe_version(path)
        if version is None:
            return path, False, "版本核对失败：%s" % note
        if version != expect_version:
            return path, False, "版本是 %s，不是期望的 %s，拒绝删除" % (version, expect_version)
        return path, True, "版本已核对为 %s" % version

    return path, True, "通过护栏检查"


def main():
    parser = argparse.ArgumentParser(
        description="清理 ToolsN 本地构建产物（默认只预览）")
    parser.add_argument(
        "targets", nargs="*", default=["_dist"],
        help="要清理的目录名，默认 _dist")
    parser.add_argument(
        "--expect-version", dest="expect_version", default=None,
        help="删除前用 ToolsN.exe doctor 核对版本，不符则拒绝")
    parser.add_argument(
        "--yes", action="store_true",
        help="真正删除；不加则只预览")
    args = parser.parse_args()

    if not args.yes:
        print(u"[预览模式] 不会删除任何东西，加 --yes 才会真删")

    removed = []
    blocked = []

    for rel in args.targets:
        path, ok, note = _check(rel, args.expect_version)
        if not ok:
            print(u"  跳过  %-16s %s" % (rel, note))
            blocked.append(rel)
            continue

        files, size = _measure(path)
        print(u"  可删  %-16s %5d 个文件  %9s  %s"
              % (rel, files, _human(size), note))

        if not args.yes:
            continue

        try:
            shutil.rmtree(path)
        except OSError as exc:
            print(u"  失败  %-16s %s" % (rel, exc))
            blocked.append(rel)
            continue

        if os.path.exists(path):
            print(u"  失败  %-16s 删除后目录仍在" % rel)
            blocked.append(rel)
            continue

        print(u"  已删  %-16s %s 已释放" % (rel, _human(size)))
        removed.append(rel)

    print(u"")
    if not args.yes:
        print(u"预览结束：%d 个可删，%d 个被拒绝" % (len(args.targets) - len(blocked), len(blocked)))
        return 0
    print(u"清理结束：已删 %d 个，被拒绝 %d 个" % (len(removed), len(blocked)))
    return 1 if blocked else 0


if __name__ == "__main__":
    sys.exit(main())
