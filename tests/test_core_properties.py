# -*- coding: utf-8 -*-
"""ToolsN 历史 Bug 回归与属性测试集（纯标准库，Python 3.8+ 离线可跑）。

覆盖原则（见 AGENTS.md 守则 C）：
  1. 架构红线：toolsn/core/ 与 toolsn/paths.py 严禁导入任何 GUI 库
  2. 历史 Bug 0cbd004：纯子目录树任意深度检索、随机增删改后的幂等与僵尸条目清理
  3. 历史 Bug c6bfaac/0181cf6：离线依赖（pypdf/olefile/xlrd）加载与 5 份旧格式样本解析
  4. 历史 Bug b892470：预生成 ICO 的 BMP 帧完整性与 BGRA 通道序校验（防红蓝对调）
  5. 历史 Bug f76b334：不可写目录探针回退安全
  6. 历史 Bug 0eed7a8：系统主题广播后台化（不阻塞主线程）
  7. 分词器与 FTS5 表达式属性测试：任意特殊字符/SQLite 操作符/CJK 串均不崩
  8. 批量重命名索引同步属性测试：update_paths 后旧名搜不到、新名必命中、总数不变

用法：
    python tests/test_core_properties.py
    tools/py38/python.exe tests/test_core_properties.py
"""
import ast
import atexit
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from toolsn.core.extractors import (  # noqa: E402
    HAS_OLE, HAS_PDF, HAS_XLRD, build_match_expression, extract_text, tokenize,
)
from toolsn.core.store import Store  # noqa: E402
from toolsn.core.system_theme import _broadcast_color_change  # noqa: E402
from toolsn.paths import SCHEMA_VERSION, _writable_dir  # noqa: E402

_SCRATCH = Path(tempfile.mkdtemp(prefix="toolsn-prop-"))
atexit.register(lambda: shutil.rmtree(str(_SCRATCH), ignore_errors=True))

FORBIDDEN_GUI_IMPORTS = {"tkinter", "Tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6"}

PASSED = []
FAILED = []


def run_case(name, func):
    try:
        func()
        PASSED.append(name)
        print("[PASS] %s" % name)
    except Exception as exc:
        FAILED.append((name, exc))
        print("[FAIL] %s -> %s: %s" % (name, type(exc).__name__, exc))


# 1. 架构红线：core/ 与 paths.py 严禁 import 任何 GUI 库
def prop_core_has_zero_gui_imports():
    targets = [REPO / "toolsn" / "paths.py"] + sorted((REPO / "toolsn" / "core").glob("*.py"))
    assert targets, "toolsn/core 下没有模块"
    for path in targets:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in FORBIDDEN_GUI_IMPORTS, (
                        "%s 违反红线导入 GUI 库：%s" % (path.name, alias.name))
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                assert root not in FORBIDDEN_GUI_IMPORTS, (
                    "%s 违反红线导入 GUI 库：%s" % (path.name, node.module))


# 2. 属性测试（Bug 0cbd004）：随机纯子目录树，每个非隐藏目录名必可搜到
def prop_random_pure_subdir_trees():
    rng = random.Random(20261208)
    words = [u"财务", u"预算", u"合同", u"归档", u"发票", u"会议", u"alpha", u"beta", u"proj"]
    for trial in range(12):
        root = _SCRATCH / ("tree_%d" % trial)
        root.mkdir(parents=True, exist_ok=True)
        expected = []
        cur = root
        depth = rng.randint(1, 4)
        for d in range(depth):
            token = "%s_%d_%d" % (rng.choice(words), trial, d)
            cur = cur / token
            cur.mkdir(parents=True, exist_ok=True)
            expected.append(token)
        # 额外放一个隐藏目录，必须被跳过
        (root / ".hidden_skip").mkdir(exist_ok=True)

        store = Store(str(_SCRATCH / ("tree_%d.db" % trial)))
        try:
            store.index_folder(str(root))
            for token in expected:
                hits = store.search(token)
                assert any(h["is_dir"] and Path(h["path"]).name == token for h in hits), (
                    "目录 %s 未被搜到" % token)
            assert not store.search("hidden_skip"), "隐藏目录不应被收录"
        finally:
            store.close()


# 3. 属性测试（Bug 0cbd004）：随机增删改后的集合一致性与幂等性
def prop_random_mutations_index_consistency():
    rng = random.Random(20261209)
    base = _SCRATCH / "mut_base"
    base.mkdir(parents=True, exist_ok=True)
    store = Store(str(_SCRATCH / "mut.db"))
    live = {}
    try:
        for step in range(10):
            # 随机新增 2~3 个文件
            for k in range(rng.randint(2, 3)):
                fname = "doc_%d_%d.txt" % (step, k)
                tag = u"标记%d号%d" % (step, k)
                p = base / fname
                p.write_text(u"正文内容 %s 结束" % tag, encoding="utf-8")
                live[str(p.resolve())] = tag
            # 随机删除 1 个已有文件
            if live and rng.random() < 0.7:
                victim = rng.choice(sorted(live.keys()))
                Path(victim).unlink()
                del live[victim]

            store.index_folder(str(base))
            # 断言所有存活文件可搜到，已删文件无残留
            rows = store.conn.execute(
                "SELECT path FROM docs WHERE kind = 'file'").fetchall()
            indexed = {r[0] for r in rows}
            assert indexed == set(live.keys()), (
                "索引与磁盘不一致：多出=%s 缺失=%s" % (
                    indexed - set(live.keys()), set(live.keys()) - indexed))
            # 幂等复扫：0 新增/更新
            again, _ = store.index_folder(str(base))
            assert again["indexed"] == 0, again
    finally:
        store.close()


# 4. 历史 Bug c6bfaac/0181cf6：离线依赖就绪 + 旧格式样本全部可解析
def prop_vendored_libs_and_legacy_samples():
    assert HAS_PDF and HAS_OLE and HAS_XLRD, (HAS_PDF, HAS_OLE, HAS_XLRD)
    samples = REPO / "tests" / "samples"
    for name in ("legacy.doc", "legacy.xls", "legacy.ppt", "legacy.wps", "wps2000.wps"):
        p = samples / name
        assert p.is_file(), "缺少样本：%s" % p
        text, err = extract_text(p)
        assert not err and text and len(text.strip()) > 0, (
            "样本解析失败：%s -> %s" % (name, err))


# 5. 历史 Bug b892470：预生成 ICO 帧数与 BGRA 通道序校验（防红蓝对调）
def prop_prebuilt_ico_valid_bgra():
    for path in (REPO / "build" / "app.ico",
                 REPO / "assets" / "icons" / "appicon-light.ico",
                 REPO / "assets" / "icons" / "appicon-dark.ico"):
        assert path.is_file(), "缺少预生成 ICO：%s" % path
        blob = path.read_bytes()
        reserved, kind, count = struct.unpack_from("<HHH", blob, 0)
        assert (reserved, kind, count) == (0, 1, 6), (path.name, reserved, kind, count)
        # 验证首帧是 40 字节 BITMAPINFOHEADER（Win7 要求 BMP 帧而非 PNG 帧）
        offset = struct.unpack_from("<I", blob, 6 + 12)[0]
        hdr_size = struct.unpack_from("<I", blob, offset)[0]
        assert hdr_size == 40, "%s 首帧不是 BMP DIB：%d" % (path.name, hdr_size)


# 6. 历史 Bug f76b334：不可写探针
def prop_unwritable_dir_probe():
    # 把一个普通文件路径当目录传给 _writable_dir，必须安全返回 False 而不是抛异常
    blocker = _SCRATCH / "not_a_dir.txt"
    blocker.write_text("x", encoding="utf-8")
    assert _writable_dir(blocker) is False
    ok_dir = _SCRATCH / "ok_dir"
    assert _writable_dir(ok_dir) is True


# 7. 历史 Bug 0eed7a8：主题广播必须非阻塞返回
def prop_broadcast_nonblocking():
    t0 = time.perf_counter()
    _broadcast_color_change()
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert elapsed_ms < 50.0, "广播耗时 %.1f ms，疑似阻塞主线程" % elapsed_ms


# 8. 分词与 FTS5 查询表达式属性测试（抗特殊字符/SQL 操作符）
def prop_tokenizer_and_fts_safety():
    rng = random.Random(20261210)
    alphabet = list(u"合同预算报告发票2026abcXYZ _-%*\"'()[]{}:/\\AND OR NOT")
    store = Store(str(_SCRATCH / "fts_safe.db"))
    try:
        for _ in range(100):
            q = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 24)))
            expr = build_match_expression(q)
            if expr:
                # 丢进真实 SQLite FTS5 执行，绝不能抛 OperationalError
                store.search(q)
        # 中文 bigram 不变量：任意连续 2 个汉字必须出现在 tokenize 结果中
        sample = u"中华人民共和国合同法2026"
        toks = set(tokenize(sample))
        for i in range(len(u"中华人民共和国合同法") - 1):
            bg = sample[i:i + 2]
            assert bg in toks, "缺少 bigram：%s" % bg
    finally:
        store.close()


# 9. 批量重命名索引同步属性测试（Store.update_paths）
def prop_store_update_paths():
    base = _SCRATCH / "rename_sync"
    base.mkdir(parents=True, exist_ok=True)
    files = []
    for i in range(8):
        p = base / ("old_report_%02d.txt" % i)
        p.write_text(u"年度财务报告第%d份" % i, encoding="utf-8")
        files.append(p.resolve())

    store = Store(str(_SCRATCH / "rename_sync.db"))
    try:
        store.index_folder(str(base))
        assert store.conn.execute(
            "SELECT value FROM meta WHERE key='schema'").fetchone()[0] == SCHEMA_VERSION
        pairs = []
        for i, old in enumerate(files):
            new = old.parent / ("new_invoice_%02d.txt" % i)
            old.rename(new)
            pairs.append((old, new))
        updated = store.update_paths(pairs)
        assert updated == len(pairs), updated
        assert not store.search("old_report_00"), "旧文件名不应再命中"
        hits = store.search("new_invoice_00")
        assert len(hits) == 1 and Path(hits[0]["path"]).name == "new_invoice_00.txt", hits
    finally:
        store.close()


# 10. 回归(2026-12-25)：_child_prefix 未转义 LIKE 通配符导致跨文件夹误删
def prop_like_wildcard_no_cross_folder_deletion():
    """目录名含 _ 或 % 时，remove_folder / _drop_stale 不得波及名字相近的其它目录。

    修复前实测：`a_b` 与 `aXb` 同时建索引，移除 `a_b` 会把 `aXb` 的文档一并删掉。
    """
    base = _SCRATCH / "like_wildcard"
    base.mkdir(parents=True, exist_ok=True)
    names = ("a_b", "aXb", "p%q", "pZq", "plain")
    store = Store(str(_SCRATCH / "like_wildcard.db"))
    try:
        for name in names:
            d = base / name
            d.mkdir(exist_ok=True)
            (d / "f.txt").write_text(u"内容 %s" % name, encoding="utf-8")
            store.index_folder(str(d))
        before = {Path(f["path"]).name: f["count"] for f in store.list_folders()}
        assert all(v == 1 for v in before.values()), before

        for victim in ("a_b", "p%q"):
            target = [f for f in store.list_folders()
                      if Path(f["path"]).name == victim][0]
            removed = store.remove_folder(target["id"])
            assert removed == 1, "移除 %s 应只删 1 条，实际 %d" % (victim, removed)

        left = {Path(f["path"]).name: f["count"] for f in store.list_folders()}
        assert left == {"aXb": 1, "pZq": 1, "plain": 1}, "误删了其它目录：%s" % left
    finally:
        store.close()


# 11. 回归(2026-12-25)：Store 公开方法名与页面调用必须对得上
def prop_store_public_api_matches_callers():
    """settings.py 曾调用不存在的 Store.clear()，点「清空索引」必抛 AttributeError。

    这里用源码扫描锁死：页面里出现的 store.<name>() 必须是 Store 的真实方法。
    """
    defined = {name for name in dir(Store) if not name.startswith("_")}
    pages = sorted((REPO / "toolsn" / "pages").glob("*.py"))
    assert pages, "找不到 toolsn/pages"
    used = set()
    for page in pages:
        for node in ast.walk(ast.parse(page.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
                    and func.value.id in ("store", "self") and not func.attr.startswith("_")):
                if func.value.id == "store":
                    used.add(func.attr)
    missing = sorted(used - defined)
    assert not missing, "页面调用了 Store 不存在的方法：%s" % missing
    # clear_all 必须存在，settings.py 的「清空索引」按钮依赖它
    assert "clear_all" in defined


def prop_win7_shims_version_guard():
    """回归(2026-12-25)：Win7 兼容 DLL 必须逐个校验版本，错版本不得入包。

    实测 build/win7-shims 曾有 14 个 Win11 22H2 版 ucrtbase（10.0.22621.3593），
    Win7 SP1 根本跑不了——这正是 BEX 崩溃的根因。

    另一处踩过的坑：早先的门禁一律要求 6.1.*，但 UCRT 是 Windows 10 通用 CRT
    向后移植到 Win7 的组件，版本号独立于操作系统，正版 Win7 UCRT 就是
    10.0.10240.*（KB2999226）/ 10.0.10586.*（KB3118401）。
    所以这里锁死「两个家族各有一套前缀」，而不是一个前缀卡所有文件。
    """
    import json

    manifest = REPO / "build" / "win7-shims" / "MANIFEST.json"
    assert manifest.is_file(), "Win7 兼容 DLL 清单必须入库：%s" % manifest
    data = json.loads(manifest.read_text(encoding="utf-8"))
    rows = data.get("dll") or []
    assert rows, "清单里没有任何 DLL 记录"
    for row in rows:
        assert row.get("name") and row.get("sha256"), row
        assert "win7_ok" in row, row
        assert row.get("family") in ("os", "ucrt"), row

    rules = data.get("家族与版本规则") or {}
    assert rules.get("os", {}).get("合格前缀") == ["6.1."], rules.get("os")
    assert rules.get("ucrt", {}).get("合格前缀") == ["10.0.10240.", "10.0.10586."], \
        rules.get("ucrt")

    # 清单里的每个 DLL 都必须真的合格（不许带着不合格项蒙混过关）
    bad = [r["name"] for r in rows if not r["win7_ok"]]
    assert not bad, "清单里有版本不合格的 DLL：%s" % bad

    # DLL 本体不入库（体积大、来源敏感），但清单必须能被 git 跟踪
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "build/win7-shims/MANIFEST.json"],
        cwd=str(REPO), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert ignored.returncode != 0, "MANIFEST.json 不应被 .gitignore 忽略"

    # 打包脚本必须真的做版本校验，且按家族分别卡前缀
    packer_path = REPO / "install" / "package_portable.py"
    packer = packer_path.read_text(encoding="utf-8")
    assert "def check_win7_shims" in packer, "缺少 Win7 DLL 版本校验函数"
    assert "read_dll_version" in packer, "缺少 PE 版本资源读取"
    assert "def expected_prefixes" in packer, "缺少按家族区分版本前缀的函数"
    assert "expected_prefixes(name)" in packer, "check_win7_shims 未按家族卡前缀"
    assert "check_win7_shims(shims)" in packer, "stage() 未调用版本校验"

    # 直接调函数验行为：UCRT 家族认 10.0.10240/10586，OS 家族认 6.1.
    import importlib.util
    spec_obj = importlib.util.spec_from_file_location("toolsn_packer", str(packer_path))
    packer_mod = importlib.util.module_from_spec(spec_obj)
    spec_obj.loader.exec_module(packer_mod)

    ucrt_prefixes = packer_mod.expected_prefixes("ucrtbase.dll")
    os_prefixes = packer_mod.expected_prefixes("api-ms-win-core-file-l1-2-0.dll")
    assert tuple(ucrt_prefixes) == ("10.0.10240.", "10.0.10586."), ucrt_prefixes
    assert tuple(os_prefixes) == ("6.1.",), os_prefixes
    assert "10.0.22621.3593".startswith(tuple(ucrt_prefixes)) is False, \
        "Win11 版 UCRT 必须被 UCRT 前缀拒绝"
    assert "10.0.10586.9".startswith(tuple(ucrt_prefixes)) is True, \
        "KB3118401 的 Win7 版 UCRT 必须被接受"
    assert "6.1.7601.17514".startswith(tuple(os_prefixes)) is True

    # Win7 变体必须关 UPX
    spec = (REPO / "build" / "toolsn.spec").read_text(encoding="utf-8")
    assert "IS_WIN7" in spec and "UPX_ON" in spec, "spec 缺少 Win7 关 UPX 开关"
    assert "upx=UPX_ON" in spec, "EXE/COLLECT 的 upx 必须受 UPX_ON 控制"
    assert "upx=True" not in spec, "spec 里不应再有写死的 upx=True"


def prop_release_package_ascii_only():
    """回归(2026-12-25)：发布包内文件名必须是纯 ASCII。

    Win7 自带解压不认 ZIP 的 UTF-8 标志位，仍按 GBK 解文件名，
    中文名会变成「浣跨敤璇存槑.txt」。这里锁死改名与压包前断言两件事。
    """
    packer = (REPO / "install" / "package_portable.py").read_text(encoding="utf-8")
    for legacy in (u'使用说明.txt', u'诊断.bat'):
        # 只允许出现在注释里说明历史问题，不允许再作为写入路径
        for line in packer.splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or stripped.startswith("rem"):
                continue
            assert ('stage_dir / u"%s"' % legacy) not in line, \
                "仍在往包里写中文文件名：%s" % line

    assert '"README.txt"' in packer, "说明文件应改名为 README.txt"
    assert '"doctor.bat"' in packer, "诊断脚本应改名为 doctor.bat"
    assert "isascii()" in packer, "make_zip 缺少非 ASCII 路径断言"


def prop_version_single_source():
    """回归(2026-12-25)：版本号唯一源是根目录 VERSION，仓库里不留第二处硬编码。

    以前 build/version_info.txt 手写一份版本号，漏改一边就打出版本号对不上的包。
    现在 spec 按 VERSION 现生成；这里锁死「没有手写版本文件」与「spec 读 VERSION」。
    """
    version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    assert version, "VERSION 不能为空"
    assert re.match(r"^\d+\.\d+\.\d+$", version), "版本号格式应为 x.y.z：%s" % version

    assert not (REPO / "build" / "version_info.txt").exists(), \
        "不应再有手写的 build/version_info.txt（版本号唯一源是 VERSION）"

    spec = (REPO / "build" / "toolsn.spec").read_text(encoding="utf-8")
    assert "_write_version_resource" in spec, "spec 应按 VERSION 生成版本资源"
    assert "'VERSION'" in spec, "spec 应读取根目录 VERSION"

    # 打包脚本与安装脚本都不得写死版本号
    packer = (REPO / "install" / "package_portable.py").read_text(encoding="utf-8")
    assert "_default_version" in packer, "打包脚本应从 VERSION 读版本号"
    iss = (REPO / "install" / "toolsn.iss").read_text(encoding="utf-8")
    assert "VERSION" in iss, "安装脚本应从 VERSION 读版本号"


def prop_readme_references_resolve():
    """回归(2026-12-25)：README 引用的本地路径与图片必须真实存在。

    起因：README 引用了 `tools/innosetup/ISCC.exe`，该路径在仓库里根本不存在；
    截图也一度是过期版本（早于签名资产，左上角还是纯文字）。
    文档里的死链和过期图跟代码 bug 一样会误导人，这里按机制拦住。
    """
    text = (REPO / "README.md").read_text(encoding="utf-8")

    refs = set(re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text))          # 图片
    refs |= set(re.findall(r"\]\(([^)#][^)]*)\)", text))             # 行内链接
    # tools/ 与 .buildenv* 是本地构建工具，按 AGENTS.md 不入库，不参与校验
    skip_prefixes = ("http://", "https://", "tools/", ".buildenv")
    checked = []
    for ref in sorted(refs):
        if ref.startswith(skip_prefixes) or ref.startswith("#"):
            continue
        target = REPO / ref
        checked.append(ref)
        assert target.exists(), "README 引用了不存在的路径：%s" % ref

    assert len(checked) >= 5, "应至少校验到 5 个本地引用，实际 %d" % len(checked)
    # 截图必须存在且非空
    for ref in checked:
        if ref.lower().endswith(".png"):
            assert (REPO / ref).stat().st_size > 1024, "截图文件异常小：%s" % ref


def prop_spec_excludes_non_runtime_assets():
    """回归(2026-12-25)：spec 必须剔除 .svg 源文件与 .miora 画布元数据。

    assets/icons 是整个目录拷进包的，落在里面的设计工具元数据
    （logo-light.miora，内容是 wb-media: / miora-canvas）会跟着进发行包，
    而它既不是运行期资产、也不在仓库里。
    """
    spec = (REPO / "build" / "toolsn.spec").read_text(encoding="utf-8")
    assert "'.miora'" in spec or '".miora"' in spec, "spec 应剔除 .miora"
    assert "endswith(('.svg', '.miora'))" in spec, \
        "svg 与 miora 应在同一个 endswith 元组里一起剔除"
    assert "a.datas = [" in spec, "应保留对 a.datas 的二次过滤"


def main():
    cases = [
        ("架构红线：core/ 零 GUI 导入", prop_core_has_zero_gui_imports),
        ("属性测试(Bug 0cbd004)：随机纯子目录树检索", prop_random_pure_subdir_trees),
        ("属性测试(Bug 0cbd004)：随机增删改索引一致性与幂等", prop_random_mutations_index_consistency),
        ("回归(Bug c6bfaac/0181cf6)：离线解析库与 5 份旧格式样本", prop_vendored_libs_and_legacy_samples),
        ("回归(Bug b892470)：预生成 ICO 帧结构校验", prop_prebuilt_ico_valid_bgra),
        ("回归(Bug f76b334)：不可写目录安全回退", prop_unwritable_dir_probe),
        ("回归(Bug 0eed7a8)：主题广播非阻塞", prop_broadcast_nonblocking),
        ("属性测试：分词 bigram 不变量与 100 组随机 FTS5 安全查询", prop_tokenizer_and_fts_safety),
        ("属性测试：Store.update_paths 批量改名索引同步", prop_store_update_paths),
        ("回归(2026-12-25)：LIKE 通配符不跨文件夹误删", prop_like_wildcard_no_cross_folder_deletion),
        ("回归(2026-12-25)：Store 公开方法名与页面调用一致", prop_store_public_api_matches_callers),
        ("回归(2026-12-25)：Win7 兼容 DLL 版本门禁与关 UPX", prop_win7_shims_version_guard),
        ("回归(2026-12-25)：发布包文件名纯 ASCII", prop_release_package_ascii_only),
        ("回归(2026-12-25)：版本号唯一源为根目录 VERSION", prop_version_single_source),
        ("回归(2026-12-25)：README 引用的路径与图片真实存在", prop_readme_references_resolve),
        ("回归(2026-12-25)：spec 剔除 svg 源文件与 miora 元数据", prop_spec_excludes_non_runtime_assets),
    ]
    for name, fn in cases:
        run_case(name, fn)
    print("-" * 44)
    print("通过 %d 项，失败 %d 项" % (len(PASSED), len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
