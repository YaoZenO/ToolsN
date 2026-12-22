# -*- coding: utf-8 -*-
"""ToolsN 批量重命名「勾选与扩展名筛选」确定性属性测试（纯 Python 3.8 标准库，不碰用户真实数据）。

覆盖清单：
  1. 架构红线：rename_select 零 GUI 导入且不超行数上限
  2. 属性测试（随机种子）：任意勾选/筛选操作序列后，apply() 恰好等于「扩展名放行且未取消勾选」的集合
  3. 全选 / 取消全选 / 反选的不变量：两次反选回到原状，全选后可见集合全部勾选
  4. 勾选状态按路径持久：重新扫描（对象重建）后勾选结果不丢
  5. 端到端：未勾选文件在执行后磁盘上零改动，勾选文件全部改名成功，撤销后严格还原
  6. 扩展名统计与归一化（大小写、带点、空扩展名）

用法：
    tools/py38/python.exe tests/test_rename_select.py
    .buildenv/Scripts/python.exe tests/test_rename_select.py
"""
import ast
import atexit
import random
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from toolsn.core.rename import RenameRule, build_plan, execute_plan, scan_directory, undo_batch  # noqa: E402
from toolsn.core.rename_select import (  # noqa: E402
    NO_EXT_LABEL, Selection, collect_extensions, ext_label, norm_ext,
)

_SCRATCH = Path(tempfile.mkdtemp(prefix="toolsn-rename-select-"))
atexit.register(lambda: shutil.rmtree(str(_SCRATCH), ignore_errors=True))

FORBIDDEN_GUI = {"tkinter", "Tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6"}
PASSED = []
FAILED = []


def run_case(name, fn):
    try:
        fn()
        PASSED.append(name)
        print("[PASS] %s" % name)
    except Exception as exc:
        FAILED.append((name, exc))
        print("[FAIL] %s -> %s: %s" % (name, type(exc).__name__, exc))


def _make_tree(root, names):
    root.mkdir(parents=True, exist_ok=True)
    for name in names:
        (root / name).write_bytes(("payload-%s" % name).encode("utf-8"))
    return root


def _snapshot(root):
    snap = {}
    for cur, _dirs, files in __import__("os").walk(str(root)):
        for fn in files:
            full = __import__("os").path.join(cur, fn)
            snap[str(Path(full).relative_to(root))] = Path(full).read_bytes()
    return snap


# 1. 架构红线与行数门禁
def prop_zero_gui_and_line_limits():
    p = REPO / "toolsn" / "core" / "rename_select.py"
    text = p.read_text(encoding="utf-8")
    lines = len(text.splitlines())
    assert lines <= 250, "rename_select.py 行数超限: %d > 250" % lines
    tree = ast.parse(text, filename=str(p))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in FORBIDDEN_GUI
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in FORBIDDEN_GUI


# 2. 随机操作序列：apply() 与集合语义严格一致
def prop_random_operations_match_set_semantics():
    rng = random.Random(20261222)
    exts = ["jpg", "JPG", "png", "txt", ""]
    names = []
    for i in range(24):
        ext = rng.choice(exts)
        names.append(("f%02d.%s" % (i, ext)) if ext else ("noext%02d" % i))

    root = _make_tree(_SCRATCH / "ops", names)
    files, _ = scan_directory(root)
    assert len(files) == len(names), (len(files), len(names))

    for trial in range(40):
        sel = Selection()
        expected_excluded = set()
        expected_allow = None
        for _step in range(rng.randint(1, 12)):
            op = rng.choice(["toggle", "all", "none", "invert", "ext"])
            if op == "ext":
                allow = None if rng.random() < 0.4 else set(
                    norm_ext(e) for e in rng.sample(exts, rng.randint(1, 3)))
                sel.set_ext_filter(None if allow is None else list(allow))
                expected_allow = allow
            elif op in ("all", "none", "invert"):
                if op == "all":
                    sel.set_all(files, True)
                elif op == "none":
                    sel.set_all(files, False)
                else:
                    sel.invert(files)
                # 批量操作只作用于当前可见集合，筛选之外的路径保持原状
                for sf in files:
                    visible = expected_allow is None or norm_ext(sf.ext) in expected_allow
                    if not visible:
                        continue
                    if op == "all":
                        expected_excluded.discard(sf.path)
                    elif op == "none":
                        expected_excluded.add(sf.path)
                    elif sf.path in expected_excluded:
                        expected_excluded.discard(sf.path)
                    else:
                        expected_excluded.add(sf.path)
            else:
                sf = rng.choice(files)
                visible = expected_allow is None or norm_ext(sf.ext) in expected_allow
                sel.toggle(sf.path, sf.ext)
                if visible:
                    if sf.path in expected_excluded:
                        expected_excluded.discard(sf.path)
                    else:
                        expected_excluded.add(sf.path)

            expected = [
                sf.path for sf in files
                if (expected_allow is None or norm_ext(sf.ext) in expected_allow)
                and sf.path not in expected_excluded
            ]
            got = [sf.path for sf in sel.apply(files)]
            assert got == expected, "trial %d: 勾选集合与集合语义不一致" % trial
            counts = sel.counts(files)
            assert counts["checked"] == len(expected), counts
            assert counts["visible"] == len(sel.visible_files(files)), counts
            assert counts["excluded"] == counts["visible"] - counts["checked"], counts


# 3. 全选 / 反选不变量
def prop_bulk_operations_invariants():
    root = _make_tree(_SCRATCH / "bulk", ["a.jpg", "b.JPG", "c.png", "d.txt", "noext"])
    files, _ = scan_directory(root)
    sel = Selection()

    sel.set_all(files, True)
    assert sel.counts(files)["checked"] == len(files)
    sel.set_ext_filter(["jpg"])
    assert sel.counts(files)["visible"] == 2, sel.counts(files)
    assert sel.counts(files)["checked"] == 2
    # 扩展名筛选之外的路径不受全选/反选影响
    before = sel.counts(files)
    sel.set_all(files, True)
    assert sel.counts(files) == before

    sel.set_ext_filter(None)
    base = {sf.path: sel.is_checked(sf.path, sf.ext) for sf in files}
    sel.invert(files)
    flipped = {sf.path: sel.is_checked(sf.path, sf.ext) for sf in files}
    assert all(flipped[p] != base[p] for p in base), "反选必须逐项取反"
    sel.invert(files)
    assert {sf.path: sel.is_checked(sf.path, sf.ext) for sf in files} == base, "两次反选回到原状"

    sel.set_all(files, False)
    assert sel.counts(files)["checked"] == 0
    assert sel.apply(files) == []
    sel.set_all(files, True)
    assert sel.counts(files)["checked"] == len(files)


# 4. 勾选状态按路径持久（重新扫描后不丢）
def prop_state_survives_rescan():
    root = _make_tree(_SCRATCH / "rescan", ["keep.jpg", "drop.jpg", "other.png"])
    files, _ = scan_directory(root)
    sel = Selection()
    target = [sf for sf in files if sf.name == "drop.jpg"][0]
    sel.set_checked(target.path, False)

    rescanned, _ = scan_directory(root)
    assert all(sf.path != target.path or not sel.is_checked(sf.path, sf.ext) for sf in rescanned)
    picked = [sf.name for sf in sel.apply(rescanned)]
    assert picked == ["keep.jpg", "other.png"], picked

    sel.reset()
    assert [sf.name for sf in sel.apply(rescanned)] == ["drop.jpg", "keep.jpg", "other.png"]


# 5. 端到端：未勾选文件零改动，勾选文件全部改名，撤销严格还原
def prop_unchecked_files_untouched_end_to_end():
    root = _make_tree(_SCRATCH / "e2e", ["keep.jpg", "drop.jpg", "skipme.png", "note.txt"])
    logs = _SCRATCH / "e2e_logs"
    files, _ = scan_directory(root)
    before = _snapshot(root)

    sel = Selection()
    sel.set_ext_filter(["jpg", "png"])
    for sf in files:
        if sf.name in ("drop.jpg", "skipme.png"):
            sel.set_checked(sf.path, False)

    rule = RenameRule(template="{parent}_{name}_{n:2}", keep_ext=True)
    plan = build_plan(sel.apply(files), rule)
    assert plan.ok_count == 1, plan.summary()
    assert {Path(it.src).name for it in plan.items} == {"keep.jpg"}

    res = execute_plan(plan, log_dir=logs)
    assert res.ok_count == 1 and res.fail_count == 0, (res.ok_count, res.fail_count)

    after = _snapshot(root)
    assert after["drop.jpg"] == before["drop.jpg"], "未勾选文件被改动"
    assert after["skipme.png"] == before["skipme.png"], "筛选外文件被改动"
    assert after["note.txt"] == before["note.txt"], "筛选外文件被改动"
    assert "e2e_keep_01.jpg" in after, after

    undo = undo_batch(res.batch_id, log_dir=logs)
    assert undo.restored_count == 1, undo
    assert _snapshot(root) == before, "撤销后文件树未严格还原"


# 6. 扩展名归一化与统计
def prop_extension_normalization():
    assert norm_ext(".JPG") == "jpg"
    assert norm_ext("jpg") == "jpg"
    assert norm_ext("  .Png ") == "png"
    assert norm_ext("") == ""
    assert norm_ext(None) == ""
    assert ext_label("JPG") == ".jpg"
    assert ext_label("") == NO_EXT_LABEL

    root = _make_tree(_SCRATCH / "exts", ["a.jpg", "b.JPG", "c.png", "noext"])
    files, _ = scan_directory(root)
    stats = collect_extensions(files)
    assert stats[0] == ("jpg", 2), stats
    assert dict(stats) == {"jpg": 2, "png": 1, "": 1}, stats
    # 数量降序、同数量按名称升序
    keys = [k for k, _ in stats]
    assert keys.index("jpg") < keys.index("png"), stats


def main():
    cases = [
        ("zero_gui_and_line_limits", prop_zero_gui_and_line_limits),
        ("random_operations_match_set_semantics", prop_random_operations_match_set_semantics),
        ("bulk_operations_invariants", prop_bulk_operations_invariants),
        ("state_survives_rescan", prop_state_survives_rescan),
        ("unchecked_files_untouched_end_to_end", prop_unchecked_files_untouched_end_to_end),
        ("extension_normalization", prop_extension_normalization),
    ]
    for name, fn in cases:
        run_case(name, fn)
    print("\nSummary: %d passed, %d failed" % (len(PASSED), len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
