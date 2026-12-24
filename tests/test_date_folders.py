# -*- coding: utf-8 -*-
"""ToolsN 日期文件夹自动校正确定性属性测试（纯 Python 3.8 标准库，不碰用户真实数据）。

覆盖清单：
  1. 架构红线：date_folders 零 GUI 导入且不超行数上限
  2. 日期段解析：合法日期/后缀保留；非法日期、9 位数字串、非日期开头一律不管理
  3. 属性测试（随机种子）：任意内部文件时间组合下，校正后的名字日期
     恰好等于 max(原名字日期, 内容最新日期)，后缀逐字不变
  4. 端到端：过期文件夹被改名且内容原样；未过期/空文件夹/非日期文件夹零改动
  5. 冲突与占用：目标已存在时跳过不覆盖；改名失败只报告不抛错
  6. 隐藏文件与符号链接不参与日期计算

用法：
    tools/py38/python.exe tests/test_date_folders.py
    .buildenv/Scripts/python.exe tests/test_date_folders.py
"""
import ast
import atexit
import os
import random
import shutil
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from toolsn.core.date_folders import (  # noqa: E402
    apply_corrections, correct_date_folders, desired_name,
    latest_content_mtime, parse_date_prefix, plan_corrections,
)

_SCRATCH = Path(tempfile.mkdtemp(prefix="toolsn-date-folders-"))
atexit.register(lambda: shutil.rmtree(str(_SCRATCH), ignore_errors=True))

FORBIDDEN_GUI = {"tkinter", "Tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6"}
PASSED = []
FAILED = []
_counter = [0]


def run_case(name, fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        FAILED.append(name)
        print("FAIL %s: %r" % (name, exc))
    else:
        PASSED.append(name)
        print("PASS %s" % name)


def fresh_root():
    _counter[0] += 1
    root = _SCRATCH / ("case%03d" % _counter[0])
    root.mkdir(parents=True)
    return root


def make_file(path, mtime):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    os.utime(str(path), (mtime, mtime))
    return path


def ts(year, month, day, hour=12):
    return datetime(year, month, day, hour).timestamp()


def prop_zero_gui_and_line_limits():
    source = (REPO / "toolsn" / "core" / "date_folders.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [(node.module or "").split(".")[0]]
        else:
            continue
        assert not (set(names) & FORBIDDEN_GUI), names
    assert len(source.splitlines()) <= 600


def prop_parse_date_prefix():
    assert parse_date_prefix("20261224") == ("20261224", "")
    assert parse_date_prefix("20261224_项目资料") == ("20261224", "_项目资料")
    assert parse_date_prefix("20261224 照片") == ("20261224", " 照片")
    for bad in ("20261340", "20260230", "202612241", "项目20261224",
                "2026122", "", "abcdefgh"):
        assert parse_date_prefix(bad) is None, bad


def prop_random_content_dates():
    rng = random.Random(20261224)
    base = datetime(2026, 1, 1)
    suffixes = ["", "_资料", " 照片", "-备份"]
    for _ in range(200):
        name_day = base + timedelta(days=rng.randrange(0, 700))
        suffix = rng.choice(suffixes)
        folder_name = name_day.strftime("%Y%m%d") + suffix
        file_days = [base + timedelta(days=rng.randrange(0, 700))
                     for _ in range(rng.randrange(0, 6))]
        latest = None
        if file_days:
            latest = max(d.replace(hour=rng.randrange(0, 24)).timestamp()
                         for d in file_days)
        result = desired_name(folder_name, latest)
        if latest is None:
            assert result is None
            continue
        content_stamp = datetime.fromtimestamp(latest).strftime("%Y%m%d")
        if content_stamp <= name_day.strftime("%Y%m%d"):
            assert result is None, (folder_name, content_stamp, result)
        else:
            assert result == content_stamp + suffix, (folder_name, result)


def prop_end_to_end():
    root = fresh_root()
    stale = root / "20261224_项目资料"
    make_file(stale / "a.txt", ts(2026, 12, 20))
    make_file(stale / "子目录" / "b.txt", ts(2026, 12, 26, 9))
    fresh = root / "20261227"
    make_file(fresh / "c.txt", ts(2026, 12, 26, 23))
    empty = root / "20260101_空的"
    empty.mkdir()
    plain = root / "普通文件夹"
    make_file(plain / "d.txt", ts(2027, 1, 5))

    done, skipped = correct_date_folders([str(root)])
    assert skipped == [], skipped
    assert done == [(str(stale), str(root / "20261226_项目资料"))], done
    assert (root / "20261226_项目资料" / "子目录" / "b.txt").is_file()
    assert fresh.is_dir() and empty.is_dir() and plain.is_dir()
    # 再跑一遍必须零改动（幂等）
    assert correct_date_folders([str(root)]) == ([], [])


def prop_conflict_and_failure_skip():
    root = fresh_root()
    src = root / "20261224"
    make_file(src / "a.txt", ts(2026, 12, 26))
    (root / "20261226").mkdir()
    done, skipped = correct_date_folders([str(root)])
    assert done == [] and len(skipped) == 1, (done, skipped)
    assert src.is_dir() and (src / "a.txt").is_file()

    plans = plan_corrections([str(root / "不存在的根目录")])
    assert plans == []
    done, skipped = apply_corrections(
        [{"src": str(root / "已消失"), "dst": str(root / "20270101"),
          "latest_mtime": ts(2027, 1, 1)}])
    assert done == [] and len(skipped) == 1


def prop_hidden_and_symlink_ignored():
    root = fresh_root()
    folder = root / "20261224"
    make_file(folder / "a.txt", ts(2026, 12, 24))
    make_file(folder / ".hidden.txt", ts(2027, 6, 1))
    outside = make_file(root / "outside.txt", ts(2027, 6, 1))
    try:
        os.symlink(str(outside), str(folder / "link.txt"))
    except (OSError, NotImplementedError):
        pass
    latest = latest_content_mtime(str(folder))
    assert datetime.fromtimestamp(latest).strftime("%Y%m%d") == "20261224"
    assert correct_date_folders([str(root)]) == ([], [])


def main():
    cases = [
        ("zero_gui_and_line_limits", prop_zero_gui_and_line_limits),
        ("parse_date_prefix", prop_parse_date_prefix),
        ("random_content_dates", prop_random_content_dates),
        ("end_to_end", prop_end_to_end),
        ("conflict_and_failure_skip", prop_conflict_and_failure_skip),
        ("hidden_and_symlink_ignored", prop_hidden_and_symlink_ignored),
    ]
    for name, fn in cases:
        run_case(name, fn)
    print("\nSummary: %d passed, %d failed" % (len(PASSED), len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
