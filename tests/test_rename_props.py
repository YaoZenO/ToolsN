# -*- coding: utf-8 -*-
"""ToolsN 批量重命名核心引擎确定性属性测试（纯 Python 3.8 标准库，不碰用户真实数据）。

覆盖清单：
  1. 架构红线：rename_platform / rename_journal / rename 零 GUI 导入 & 行数上限
  2. 属性测试（随机种子）：任何规则/冲突组合下永不覆盖原文件（内容多重集严格守恒）
  3. 环互换（2-环/3-环）、多步链、仅大小写改名（经 .toolsn.*.tmp）与跨目录非环
  4. 属性测试（随机种子）：执行后立即撤销严格还原初始文件树与 Store 索引路径
  5. FAT32 2 秒 mtime 容差与撤销前外部修改保护（不覆盖）
  6. 校验与平台约束：Windows 保留名、非法字符策略、尾点/尾空格、260 字符路径、V-01/V-09
  7. 跨平台行为：macOS NFD->NFC 归一化与 st_birthtime、Linux st_mtime 回退
  8. 不可写日志目录硬拦截：零文件被改动
  9. 递归扫描（隐藏开关）与 30 天 / 体积上限日志清理
 10. 5 段管线与正则反向引用
 11. 改名前后临时名前缀兼容：新旧前缀都必须被扫描跳过与清理

用法：
    tools/py38/python.exe tests/test_rename_props.py
    .buildenv/Scripts/python.exe tests/test_rename_props.py
"""
import ast
import atexit
import os
import random
import shutil
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from toolsn.core.rename import (  # noqa: E402
    RenameItem, RenamePlan, RenameRule, build_plan, cleanup_old_logs,
    cleanup_stale_temps, execute_plan, list_batches, parse_template,
    scan_directory, undo_batch,
)
from toolsn.core.rename_journal import is_tmp_name  # noqa: E402
from toolsn.core.rename_platform import (  # noqa: E402
    check_protected_dir, clean_illegal_chars, get_file_date,
    is_case_insensitive_fs, norm_key, normalize_nfc, supports_creation_time,
    validate_filename,
)
from toolsn.core.store import Store  # noqa: E402

_SCRATCH = Path(tempfile.mkdtemp(prefix="toolsn-rename-prop-"))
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


def _snapshot_tree(root):
    """返回 {相对路径: 文件字节内容}，排除临时文件（新旧前缀都算）。"""
    snap = {}
    for cur, _dirs, files in os.walk(str(root)):
        for fn in files:
            assert not is_tmp_name(fn), "发现残留临时文件: %s" % fn
            full = os.path.join(cur, fn)
            rel = os.path.relpath(full, str(root))
            snap[rel] = Path(full).read_bytes()
    return snap


def _content_multiset(root):
    """返回排序后的 [(父目录相对路径, 字节内容), ...]，用于证明永不覆盖。"""
    bag = []
    for cur, _dirs, files in os.walk(str(root)):
        rel_dir = os.path.relpath(cur, str(root))
        for fn in files:
            bag.append((rel_dir, Path(os.path.join(cur, fn)).read_bytes()))
    bag.sort()
    return bag


# 1. 架构红线与行数门禁
def prop_zero_gui_and_line_limits():
    limits = {
        "rename_platform.py": 250,
        "rename_journal.py": 550,
        "rename.py": 550,
    }
    for fname, max_lines in limits.items():
        p = REPO / "toolsn" / "core" / fname
        text = p.read_text(encoding="utf-8")
        lines = len(text.splitlines())
        assert lines <= max_lines, "%s 行数超限: %d > %d" % (fname, lines, max_lines)
        tree = ast.parse(text, filename=str(p))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in FORBIDDEN_GUI
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in FORBIDDEN_GUI


# 2. 随机种子属性测试：任何冲突/规则组合下永不覆盖原文件
def prop_never_overwrites_existing_files():
    rng = random.Random(20261209)
    stems = ["alpha", "Beta", "doc", u"发票", u"合同", "IMG_01", "a", "b", "c"]
    templates = ["{name}", "dup", "{name}_{n:2}", "fixed_{n:1}", "{parent}_{name}"]
    policies = ["skip", "auto_number", "abort"]
    cases = ["keep", "lower", "upper", "title"]

    for trial in range(18):
        root = _SCRATCH / ("no_overwrite_%d" % trial)
        logs = _SCRATCH / ("no_overwrite_logs_%d" % trial)
        sub = root / "sub"
        sub.mkdir(parents=True, exist_ok=True)
        for idx in range(rng.randint(5, 10)):
            folder = sub if rng.random() < 0.35 else root
            fname = "%s_%d.txt" % (rng.choice(stems), idx)
            p = folder / fname
            if not p.exists():
                p.write_bytes(("payload-%d-%d-%s" % (trial, idx, fname)).encode("utf-8"))
        # 故意放一个会被撞名的静态文件
        (root / "dup.txt").write_bytes(b"PROTECTED-STATIC-DUP")

        before_bag = _content_multiset(root)
        files, _ = scan_directory(root, recursive=True)
        rule = RenameRule(
            template=rng.choice(templates),
            case_mode=rng.choice(cases),
            conflict_policy=rng.choice(policies),
            seq_start=rng.randint(0, 2),
            seq_pad=rng.randint(1, 3),
        )
        plan = build_plan(files, rule)
        execute_plan(plan, log_dir=logs)
        after_bag = _content_multiset(root)
        assert before_bag == after_bag, "trial %d 发生文件丢失或覆盖！" % trial


# 3. 环互换（2-环/3-环）、多步链、仅大小写改名、跨目录非环
def prop_cycles_chains_and_case_only():
    root = _SCRATCH / "cycles_case"
    logs = _SCRATCH / "cycles_logs"
    dir_a = root / "dirA"
    dir_b = root / "dirB"
    dir_a.mkdir(parents=True, exist_ok=True)
    dir_b.mkdir(parents=True, exist_ok=True)

    # 2-cycle: A.txt <-> B.txt; 3-cycle: c1 -> c2 -> c3 -> c1; chain: p1 -> p2 -> p3; case-only: abc -> ABC
    init_files = {
        dir_a / "A.txt": b"content-A",
        dir_a / "B.txt": b"content-B",
        dir_a / "c1.txt": b"content-c1",
        dir_a / "c2.txt": b"content-c2",
        dir_a / "c3.txt": b"content-c3",
        dir_a / "p1.txt": b"content-p1",
        dir_a / "p2.txt": b"content-p2",
        dir_a / "abc.txt": b"content-abc",
        dir_a / "x.txt": b"dirA-x",
        dir_b / "y.txt": b"dirB-y",
    }
    for p, data in init_files.items():
        p.write_bytes(data)

    mapping = [
        (dir_a / "A.txt", dir_a / "B.txt"),
        (dir_a / "B.txt", dir_a / "A.txt"),
        (dir_a / "c1.txt", dir_a / "c2.txt"),
        (dir_a / "c2.txt", dir_a / "c3.txt"),
        (dir_a / "c3.txt", dir_a / "c1.txt"),
        (dir_a / "p1.txt", dir_a / "p2.txt"),
        (dir_a / "p2.txt", dir_a / "p3.txt"),
        (dir_a / "abc.txt", dir_a / "ABC.txt"),
        (dir_a / "x.txt", dir_a / "y.txt"),
        (dir_b / "y.txt", dir_b / "x.txt"),
    ]
    items = []
    for src, dst in mapping:
        st = os.stat(str(src))
        items.append(RenameItem(
            str(src), str(dst), str(src.parent), src.name, dst.name,
            src.stem, "txt", "ok", "", "", int(st.st_size), float(st.st_mtime),
            staged=(src.name.lower() == dst.name.lower()),
        ))
    plan = RenamePlan(items=items, rule=RenameRule(), ok_count=len(items), dir_count=2)
    res = execute_plan(plan, log_dir=logs)
    assert res.ok_count == len(mapping) and res.fail_count == 0, "执行失败: %s" % res

    # 验证精确文件名（用 os.listdir 区分大小写）和内容跟随
    dir_a_names = set(os.listdir(str(dir_a)))
    assert "ABC.txt" in dir_a_names and "abc.txt" not in dir_a_names
    assert (dir_a / "B.txt").read_bytes() == b"content-A"
    assert (dir_a / "A.txt").read_bytes() == b"content-B"
    assert (dir_a / "c2.txt").read_bytes() == b"content-c1"
    assert (dir_a / "c3.txt").read_bytes() == b"content-c2"
    assert (dir_a / "c1.txt").read_bytes() == b"content-c3"
    assert (dir_a / "p2.txt").read_bytes() == b"content-p1"
    assert (dir_a / "p3.txt").read_bytes() == b"content-p2"
    assert (dir_a / "ABC.txt").read_bytes() == b"content-abc"
    assert (dir_a / "y.txt").read_bytes() == b"dirA-x"
    assert (dir_b / "x.txt").read_bytes() == b"dirB-y"

    # 立即撤销必须完整还原所有环与大小写
    undo_res = undo_batch(res.batch_id, log_dir=logs)
    assert undo_res.restored_count == len(mapping) and undo_res.fail_count == 0, undo_res
    dir_a_names_after = set(os.listdir(str(dir_a)))
    assert "abc.txt" in dir_a_names_after and "ABC.txt" not in dir_a_names_after
    for p, data in init_files.items():
        assert p.exists() and p.read_bytes() == data, "未还原: %s" % p


# 4. 随机种子属性测试：执行后立即撤销严格还原初始文件树 & Store 索引路径
def prop_execute_and_undo_restores_tree_and_store():
    rng = random.Random(20261210)
    for trial in range(8):
        root = _SCRATCH / ("undo_tree_%d" % trial)
        logs = _SCRATCH / ("undo_logs_%d" % trial)
        (root / "sub1").mkdir(parents=True, exist_ok=True)
        for i in range(6):
            folder = (root / "sub1") if i % 2 == 0 else root
            fname = "orig_%d_%d.txt" % (trial, i)
            (folder / fname).write_text(
                u"文档正文 编号%d-%d 唯一标记" % (trial, i), encoding="utf-8")

        store = Store(str(_SCRATCH / ("undo_store_%d.db" % trial)))
        try:
            store.index_folder(str(root))
            init_snap = _snapshot_tree(root)
            init_docs = store.stats()["documents"]
            assert init_docs == 6

            files, _ = scan_directory(root, recursive=True)
            rule = RenameRule(
                template="renamed_%d_{n:2}" % trial,
                case_mode=rng.choice(["keep", "upper", "lower"]),
                seq_start=1,
                seq_pad=2,
            )
            plan = build_plan(files, rule)
            res = execute_plan(plan, log_dir=logs, store=store)
            assert res.ok_count == 6 and res.fail_count == 0 and not res.index_error
            assert store.stats()["documents"] == init_docs
            assert store.search("renamed_%d_" % trial), "改名后 Store 未命中新名"
            assert not [h for h in store.search("orig_%d_0.txt" % trial) if h["kind"] == "name"]

            batches = list_batches(log_dir=logs)
            assert batches and batches[0].batch_id == res.batch_id and not batches[0].undone

            ures = undo_batch(res.batch_id, log_dir=logs, store=store)
            assert ures.restored_count == 6 and ures.fail_count == 0
            assert _snapshot_tree(root) == init_snap, "撤销后文件树与初始不一致"
            assert store.stats()["documents"] == init_docs
            assert store.search("orig_%d_0.txt" % trial), "撤销后 Store 未还原旧名"
            assert not store.search("renamed_%d_" % trial), "撤销后 Store 仍残留新名"
            assert list_batches(log_dir=logs)[0].undone is True
        finally:
            store.close()


# 5. FAT32 2s mtime 容差与撤销前外部修改保护
def prop_fat32_mtime_tolerance_and_modified_skip():
    root = _SCRATCH / "fat32_undo"
    logs = _SCRATCH / "fat32_logs"
    root.mkdir(parents=True, exist_ok=True)
    f_ok = root / "ok.txt"
    f_mod = root / "mod.txt"
    f_ok.write_bytes(b"same-size-1")
    f_mod.write_bytes(b"same-size-2")

    plan = build_plan(scan_directory(root)[0], RenameRule(template="new_{name}"))
    res = execute_plan(plan, log_dir=logs)
    assert res.ok_count == 2

    new_ok = root / "new_ok.txt"
    new_mod = root / "new_mod.txt"
    st_ok = os.stat(str(new_ok))
    # 偏移 1.5s（在 FAT32 2s 容差内）-> 必须允许撤销
    os.utime(str(new_ok), (st_ok.st_atime, st_ok.st_mtime + 1.5))
    # 偏移 5.0s（超出 2s 容差）-> 必须跳过，绝不覆盖
    st_mod = os.stat(str(new_mod))
    os.utime(str(new_mod), (st_mod.st_atime, st_mod.st_mtime + 5.0))

    ures = undo_batch(res.batch_id, log_dir=logs)
    assert ures.restored_count == 1 and ures.modified_count == 1
    assert f_ok.exists() and not new_ok.exists()
    assert new_mod.exists() and not f_mod.exists()


# 6. Windows 保留名、非法字符、尾点/尾空格、260 路径、V-01/V-09 拦截
def prop_validation_and_windows_reserved():
    reserved = ["CON", "PRN", "AUX", "NUL", "COM1", "COM9", "LPT1", "LPT9"]
    for name in reserved:
        for cand in (name, name.lower() + ".txt"):
            issues = validate_filename(cand, r"C:\tmp", platform_name="win32")
            assert any(i[0] == "error" and i[1] == "C-07" for i in issues), "未拦截保留名: %s" % cand

    for bad_end in ("abc.", "abc "):
        issues = validate_filename(bad_end, r"C:\tmp", platform_name="win32")
        assert any(i[0] == "error" and i[1] == "C-07" for i in issues)

    # 非法字符 block / replace / remove
    cleaned_blk, found = clean_illegal_chars("a:b*c?d", "block", "_", "win32")
    assert cleaned_blk == "a:b*c?d" and set(found) == {":", "*", "?"}
    cleaned_rep, _ = clean_illegal_chars("a:b*c?d", "replace", "_", "win32")
    assert cleaned_rep == "a_b_c_d"
    cleaned_rem, _ = clean_illegal_chars("a:b*c?d", "remove", "_", "win32")
    assert cleaned_rem == "abcd"

    # 260 字符路径拦截
    long_name = "a" * 240 + ".txt"
    issues = validate_filename(long_name, r"C:\very\long\parent\directory\path", platform_name="win32")
    assert any(i[0] == "error" and i[1] == "C-06" for i in issues)

    # V-01 未知占位符 & V-09 keep_ext=False 缺 {ext}
    root = _SCRATCH / "val_rules"
    root.mkdir(parents=True, exist_ok=True)
    (root / "sample.txt").write_bytes(b"x")
    files, _ = scan_directory(root)
    p_v01 = build_plan(files, RenameRule(template="{name}_{dat}"))
    assert p_v01.invalid_count == 1 and p_v01.items[0].code == "V-01"
    p_v09 = build_plan(files, RenameRule(template="{name}", keep_ext=False))
    assert p_v09.invalid_count == 1 and p_v09.items[0].code == "V-09"

    # 系统目录保护
    assert check_protected_dir(r"C:\Windows", platform_name="win32")[0] == "block"
    assert check_protected_dir("/", platform_name="linux")[0] == "block"


# 7. macOS NFD->NFC 归一化与 st_birthtime、Linux st_mtime 回退
def prop_cross_platform_nfc_and_dates():
    nfc = unicodedata.normalize("NFC", u"caf\u00e9.txt")
    nfd = unicodedata.normalize("NFD", u"caf\u00e9.txt")
    assert nfc != nfd
    assert normalize_nfc(nfd) == nfc
    assert norm_key(nfd, case_insensitive=True) == norm_key(nfc, case_insensitive=True)

    st_mac = SimpleNamespace(st_ctime=100.0, st_mtime=200.0, st_birthtime=50.0)
    assert get_file_date(st_mac, True, "darwin") == (50.0, False)
    assert get_file_date(st_mac, True, "win32") == (100.0, False)
    assert get_file_date(st_mac, True, "linux") == (200.0, True)
    assert supports_creation_time("linux") is False
    assert supports_creation_time("win32") is True
    assert supports_creation_time("darwin") is True


# 8. 不可写日志目录硬拦截：零文件被改动
def prop_unwritable_log_dir_blocks_execution():
    root = _SCRATCH / "unwritable_test"
    root.mkdir(parents=True, exist_ok=True)
    f1 = root / "stay.txt"
    f1.write_bytes(b"must-not-move")
    # 用普通文件路径充当 log_dir，跨平台（含 Windows 管理员）必抛 OSError
    blocker = _SCRATCH / "not_a_dir.lock"
    blocker.write_bytes(b"block")

    plan = build_plan(scan_directory(root)[0], RenameRule(template="moved_{name}"))
    assert plan.ok_count == 1
    res = execute_plan(plan, log_dir=blocker)
    assert res.aborted is True and res.ok_count == 0
    assert f1.exists() and not (root / "moved_stay.txt").exists()


# 9. 递归扫描（隐藏开关）与日志清理
def prop_scan_recursive_hidden_and_log_cleanup():
    root = _SCRATCH / "scan_tree"
    (root / "nested").mkdir(parents=True, exist_ok=True)
    (root / "top.txt").write_bytes(b"1")
    (root / ".hidden.txt").write_bytes(b"2")
    (root / "nested" / "deep.txt").write_bytes(b"3")

    flat, _ = scan_directory(root, recursive=False, include_hidden=False)
    assert [f.name for f in flat] == ["top.txt"]
    rec, _ = scan_directory(root, recursive=True, include_hidden=False)
    assert sorted(f.name for f in rec) == ["deep.txt", "top.txt"]
    rec_hid, _ = scan_directory(root, recursive=True, include_hidden=True)
    assert sorted(f.name for f in rec_hid) == [".hidden.txt", "deep.txt", "top.txt"]

    # 日志 30 天与大小清理
    ldir = _SCRATCH / "cleanup_logs"
    ldir.mkdir(parents=True, exist_ok=True)
    old_log = ldir / "20200101-000000-old.jsonl"
    new1 = ldir / "20261209-000001-a.jsonl"
    new2 = ldir / "20261209-000002-b.jsonl"
    old_log.write_bytes(b"x" * 100)
    old_t = time.time() - 40 * 86400
    os.utime(str(old_log), (old_t, old_t))
    new1.write_bytes(b"y" * 600)
    os.utime(str(new1), (time.time() - 10, time.time() - 10))
    new2.write_bytes(b"z" * 600)
    removed = cleanup_old_logs(ldir, max_days=30, max_bytes=800)
    assert removed == 2 and not old_log.exists() and not new1.exists() and new2.exists()


# 10. 5 段管线与正则反向引用
def prop_pipeline_regex_and_tokens():
    root = _SCRATCH / "pipeline_dir"
    root.mkdir(parents=True, exist_ok=True)
    (root / "20261205_invoice.pdf").write_bytes(b"pdf")
    files, _ = scan_directory(root)
    rule = RenameRule(
        template="{parent}_{name}_{n:2}",
        find=r"(\d{4})(\d{2})(\d{2})_([a-z]+)",
        replace=r"\3-\2-\1_\4",
        use_regex=True,
        case_mode="upper",
        keep_ext=True,
    )
    plan = build_plan(files, rule)
    assert plan.ok_count == 1
    assert plan.items[0].dst_name == "PIPELINE_DIR_05-12-2026_INVOICE_01.pdf", plan.items[0].dst_name


# 11. 改名前后临时名前缀兼容：新旧前缀都必须被跳过与清理
def prop_tmp_prefix_legacy_compat():
    assert is_tmp_name(".toolsn.abc123.tmp")
    assert is_tmp_name(".yaokit.abc123.tmp"), "旧前缀必须继续被识别"
    # 用户自己的文件不能被误判：只认「前缀 + .tmp 结尾」这一种形状
    assert not is_tmp_name("report.tmp")
    assert not is_tmp_name(".toolsn.abc123.txt")
    assert not is_tmp_name(".yaokit-notes.tmp")
    assert not is_tmp_name("toolsn.abc.tmp")

    root = _SCRATCH / "tmp_prefix_dir"
    root.mkdir(parents=True, exist_ok=True)
    (root / "keep.txt").write_bytes(b"user-file")
    (root / ".toolsn.deadbeef.tmp").write_bytes(b"new-orphan")
    (root / ".yaokit.deadbeef.tmp").write_bytes(b"legacy-orphan")

    files, _ = scan_directory(root, recursive=True, include_hidden=True)
    names = sorted(f.name for f in files)
    assert names == ["keep.txt"], "新旧临时文件都必须被扫描跳过，实际: %s" % names

    # 超过 24 小时的孤儿（两种前缀）都要被清掉，用户文件不动
    stale = time.time() - 2 * 86400
    for orphan in (".toolsn.deadbeef.tmp", ".yaokit.deadbeef.tmp"):
        os.utime(str(root / orphan), (stale, stale))
    cleanup_stale_temps([str(root)])
    assert sorted(os.listdir(str(root))) == ["keep.txt"]


def prop_cross_drive_commonpath_does_not_leak():
    """跨盘符时 os.path.commonpath 抛 ValueError（不是 OSError），不得冒进后台线程。

    修复前：execute_plan 在打开日志之后才调 commonpath，ValueError 逃出 except OSError，
    日志句柄泄漏且页面收不到 _exec_done 信号，界面永远停在「正在重命名…」。
    """
    root = _SCRATCH / "cross_drive"
    root.mkdir(parents=True, exist_ok=True)
    src = root / "report.txt"
    src.write_text(u"跨盘符回归", encoding="utf-8")

    files, _ = scan_directory(str(root), recursive=False, include_hidden=False)
    rule = RenameRule(template="{name}_v2")
    plan = build_plan(files, rule)
    assert plan.ok_count == 1, plan.summary()

    real_commonpath = os.path.commonpath

    def fake_commonpath(paths):
        raise ValueError("Paths don't have the same drive")

    os.path.commonpath = fake_commonpath
    try:
        res = execute_plan(plan, log_dir=str(_SCRATCH / "cross_drive_log"))
    finally:
        os.path.commonpath = real_commonpath

    assert not res.aborted, "跨盘符不应导致整批中止：%s" % res.error
    assert res.ok_count == 1, "跨盘符应正常改名，实际 ok=%d fail=%d" % (res.ok_count, res.fail_count)
    assert (root / "report_v2.txt").is_file(), "目标文件应已生成"
    assert not src.exists(), "源文件应已改名"


def main():
    cases = [
        ("zero_gui_and_line_limits", prop_zero_gui_and_line_limits),
        ("never_overwrites_existing_files", prop_never_overwrites_existing_files),
        ("cycles_chains_and_case_only", prop_cycles_chains_and_case_only),
        ("execute_and_undo_restores_tree_and_store", prop_execute_and_undo_restores_tree_and_store),
        ("fat32_mtime_tolerance_and_modified_skip", prop_fat32_mtime_tolerance_and_modified_skip),
        ("validation_and_windows_reserved", prop_validation_and_windows_reserved),
        ("cross_platform_nfc_and_dates", prop_cross_platform_nfc_and_dates),
        ("unwritable_log_dir_blocks_execution", prop_unwritable_log_dir_blocks_execution),
        ("scan_recursive_hidden_and_log_cleanup", prop_scan_recursive_hidden_and_log_cleanup),
        ("pipeline_regex_and_tokens", prop_pipeline_regex_and_tokens),
        ("tmp_prefix_legacy_compat", prop_tmp_prefix_legacy_compat),
        ("cross_drive_commonpath_does_not_leak", prop_cross_drive_commonpath_does_not_leak),
    ]
    for name, fn in cases:
        run_case(name, fn)
    print("\nSummary: %d passed, %d failed" % (len(PASSED), len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
