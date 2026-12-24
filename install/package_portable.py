# -*- coding: utf-8 -*-
"""把 PyInstaller 产物打成「解压即可运行」的绿色包，并当场验证一遍。

这个脚本存在的理由很直接：以前是手工右键压缩，压完不验；
少一个 lib 目录、少一层 data、或者 exe 单独被拖出去，用户看到的都是
"双击没反应"。现在把「组件齐不齐」「解压出来还能不能跑」变成脚本里的断言。

用法：
    python install/package_portable.py --dist dist/ToolsN --variant win10-11
    python install/package_portable.py --dist dist-win7/ToolsN --variant win7

做的事：
    1. 检查产物里该有的东西（exe、运行库目录、lib 下的 pypdf/olefile/xlrd、data）
    2. 复制到 _dist_stage/，补上 data/、使用说明.txt、诊断.bat
    3. 就地跑 doctor 与 selftest，跑不过直接中止
    4. 清掉试跑产生的索引与报告，压缩
    5. 把 zip 解到临时目录，再跑一次 doctor —— 这一步才是"解压即可运行"的证据
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGE_ROOT = ROOT / "_dist_stage"

REQUIRED_LIBS = ("pypdf", "olefile", "xlrd")

# Win7 垫片里的 DLL 分两个家族，版本号规则完全不同——这是 2026-12-25 实测踩过的坑：
#
#   api-ms-win-core-*.dll  取自 Win7 SP1 的 System32，版本号跟操作系统走，是 6.1.x。
#   UCRT 系列（ucrtbase.dll + api-ms-win-crt-*.dll）
#       是「Windows 10 通用 CRT」向后移植到 Win7 的组件，版本号独立于操作系统，
#       永远是 10.0.x —— KB2999226 是 10.0.10240.16390，KB3118401 是 10.0.10586.9。
#       早先这里一律要求 6.1.*，结果连正版 Win7 UCRT 都会被判不合格。
#
# 所以不能用一个前缀卡所有文件：Win10/Win11 的 UCRT（10.0.14393 / 10.0.19041 /
# 10.0.22621 等）依赖 Win8+ 才有的 API，在 Win7 SP1 上加载即触发 DEP，
# 表现是 BEX 与「故障模块 xxx_unloaded」。
WIN7_OS_PREFIXES = ("6.1.",)

# Win7 上可用的 UCRT 版本：KB2999226（10.0.10240.*）与 KB3118401（10.0.10586.*）
WIN7_UCRT_PREFIXES = ("10.0.10240.", "10.0.10586.")

UCRT_NAMES = frozenset(
    ["ucrtbase.dll"] + ["api-ms-win-crt-%s-l1-1-0.dll" % n for n in (
        "conio", "convert", "environment", "filesystem", "heap", "locale", "math",
        "process", "runtime", "stdio", "string", "time", "utility")])


def expected_prefixes(name):
    """该 DLL 允许的 FileVersion 前缀：UCRT 家族走 10.0.10240/10586，其余走 6.1.*。"""
    return WIN7_UCRT_PREFIXES if name in UCRT_NAMES else WIN7_OS_PREFIXES


def _default_version():
    """版本号唯一源是根目录 VERSION；读不到就直接失败，不猜一个旧版本号。"""
    vf = ROOT / "VERSION"
    try:
        text = vf.read_text(encoding="utf-8").strip()
    except OSError as exc:
        fail("读不到版本号文件 %s：%s" % (vf, exc))
    if not text:
        fail("版本号文件为空：%s" % vf)
    return text

README = u"""ToolsN 便携绿色版 使用说明
========================================

一、怎么运行
  1. 先把压缩包整个解压到一个你有写权限的文件夹，例如 D:\\ToolsN。
     不要在压缩软件里直接双击 exe。
  2. 双击 ToolsN.exe 启动。不需要安装，也不需要装 Python。
  3. 整个文件夹可以搬到 U 盘或别的电脑，拷走就能用。

二、文件夹里都是什么
  ToolsN.exe                        主程序
  _internal\\（或本目录下的 .dll / .pyd）   运行环境：Python、界面库、解析库
  data\\                                  索引库与界面设置，删掉等于清空索引
  doctor.bat                            打不开时双击它，生成「诊断报告.txt」
  README.txt                            本文件

三、打不开怎么办
  1. 先双击 doctor.bat，把它生成的「诊断报告.txt」发给开发者。
  2. 只把 ToolsN.exe 单独拷出去是打不开的：它旁边的运行库要一起带走。
  3. 首次启动如果弹出「需要重建索引」，点「是」即可，之后不用再管。

四、索引放在哪里
  绿色版优先使用本文件夹下的 data\\；如果这个位置不可写（放在 Program Files、
  只读 U 盘、网络盘里），程序会自动改用当前用户的数据目录，并在诊断报告里写明。
{extra}"""

EXTRA_WIN7 = u"""
五、Windows 7 专用说明
  1. 本包是 32 位版本，Windows 7 SP1 32 位 / 64 位都能用；
     Windows 10 / 11 请改用 win10-11 版，两者不能混用。
  2. 系统需要先装两个微软补丁（Windows Update 会自动推送）：
       KB2533623（安全加载 API）—— 缺它会报「DLL load failed 参数不正确」
       KB2999226（通用 C 运行库）—— 缺它会报缺少 api-ms-win-crt-*.dll
  3. 补丁装完需要重启一次。
"""

DOCTOR_BAT = u"""@echo off
rem 打不开的时候运行这个：跑一遍自检，并把报告用记事本打开
chcp 936 >nul
cd /d "%~dp0"
echo 正在检查运行环境，请稍候……
echo.
"%~dp0ToolsN.exe" doctor
echo.
if exist "%~dp0诊断报告.txt" (
    start "" notepad "%~dp0诊断报告.txt"
    goto :eof
)
if exist "%LOCALAPPDATA%\\ToolsN\\诊断报告.txt" (
    start "" notepad "%LOCALAPPDATA%\\ToolsN\\诊断报告.txt"
    goto :eof
)
echo 没有生成报告文件，请把上面的文字截图发给开发者。
pause
"""


def fail(message):
    print("  [失败] " + message)
    raise SystemExit(1)


def _has_qt_runtime(vendor_dir):
    """产物里必须带 Qt 运行库与平台插件（PySide6 走 Qt6，PyQt5 走 Qt5）。"""
    cores = ("Qt6Core.dll", "Qt5Core.dll", "libQt6Core.so*", "libQt5Core.so*",
             "libQt6Core.dylib", "libQt5Core.dylib")
    if not any(list(vendor_dir.rglob(pattern)) for pattern in cores):
        return False
    return any(p.is_dir() and p.name == "platforms" for p in vendor_dir.rglob("platforms"))


def check_dist(dist):
    """产物必须齐全。PyInstaller 6 用 _internal 装运行库，5.x 直接平铺。"""
    dist = Path(dist)
    if not (dist / "ToolsN.exe").is_file():
        fail("找不到 ToolsN.exe：%s" % dist)
    internal = dist / "_internal"
    vendor_dir = internal if internal.is_dir() else dist
    for pattern in ("python3*.dll",):
        if not list(vendor_dir.glob(pattern)):
            fail("缺少 %s（%s）" % (pattern, vendor_dir))
    lib_dir = vendor_dir / "lib"
    if not lib_dir.is_dir():
        fail("缺少 lib 目录（%s）" % lib_dir)
    for name in REQUIRED_LIBS:
        if not (lib_dir / name).is_dir():
            fail("lib 下缺少 %s" % name)
    if not _has_qt_runtime(vendor_dir):
        fail("缺少 Qt 运行库或 platforms 平台插件（界面会起不来）")
    print("  [通过] 产物组件检查：exe、运行库、lib/%s、Qt 运行库与平台插件"
          % "/".join(REQUIRED_LIBS))
    return vendor_dir


def write_text(path, text, encoding):
    with open(str(path), "w", encoding=encoding, newline="\r\n") as handle:
        handle.write(text)


def read_dll_version(path):
    """从 PE 的版本资源里读 FileVersion（纯标准库，不依赖 pywin32）。"""
    try:
        with open(str(path), "rb") as handle:
            data = handle.read()
    except OSError:
        return ""
    pat = "FileVersion".encode("utf-16-le")
    i = data.find(pat)
    if i < 0:
        return ""
    j = i + len(pat)
    while j + 1 < len(data) and data[j:j + 2] in (b"\x00\x00", b"\x01\x00", b"\x02\x00", b"\x03\x00"):
        j += 2
    end = data.find(b"\x00\x00", j)
    if end < 0:
        return ""
    return data[j:end + 1].decode("utf-16-le", "ignore").strip("\x00").strip()


def check_win7_shims(shims):
    """逐个校验 Win7 兼容 DLL 的版本，不合格的直接中止打包。

    2026-12-25 实测：build/win7-shims 的 40 个 DLL 里有 14 个是 Win11 22H2 版
    ucrtbase（10.0.22621.3593），Win7 SP1 根本跑不了——这正是 BEX 崩溃的根因。
    只靠「目录存在就拷进去」拦不住这种错，所以这里按版本逐个验。

    注意两个家族的版本号规则不同（见上方常量说明）：
    api-ms-win-core-* 必须是 6.1.*，UCRT 系列必须是 10.0.10240.* / 10.0.10586.*。
    """
    manifest_path = shims / "MANIFEST.json"
    if not manifest_path.is_file():
        fail("缺少 %s：Win7 兼容 DLL 的版本清单必须入库，否则无法核对来源" % manifest_path)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        fail("清单 %s 不是合法 JSON：%s" % (manifest_path, exc))

    expected = {row["name"]: row for row in manifest.get("dll") or []}
    if not expected:
        fail("清单 %s 里没有任何 DLL 记录" % manifest_path)

    dlls = sorted(shims.glob("*.dll"))
    if not dlls:
        fail("build/win7-shims 下没有 DLL")

    bad, missing, unknown = [], [], []
    for path in dlls:
        name = path.name
        version = read_dll_version(path)
        if name not in expected:
            unknown.append("%s（清单里没有）" % name)
            continue
        prefixes = expected_prefixes(name)
        if not version or not version.startswith(prefixes):
            bad.append("%s 版本 %s（应为 %s）"
                       % (name, version or "（读不到版本资源）",
                          " 或 ".join(p + "*" for p in prefixes)))
    for name in expected:
        if not (shims / name).is_file():
            missing.append(name)

    if unknown:
        fail("发现清单外的 DLL，无法核对来源：\n    " + "\n    ".join(unknown))
    if missing:
        fail("清单要求的 DLL 缺失：\n    " + "\n    ".join(missing))
    if bad:
        fail("以下 DLL 版本不是 Win7 可用的，拒绝入包：\n    %s\n"
             "  api-ms-win-core-* 请取自 Win7 SP1 的 System32（6.1.*）；\n"
             "  UCRT 系列请从 KB2999226（10.0.10240.*）或 KB3118401（10.0.10586.*）"
             "补丁包提取，不要从 Win10/Win11 的 System32 拷贝。"
             % "\n    ".join(bad))

    crt_missing = sorted(UCRT_NAMES - set(expected))
    if crt_missing:
        fail("清单缺少 UCRT 系列 DLL，Win7 上会报缺 api-ms-win-crt-*.dll：\n    "
             + "\n    ".join(crt_missing))

    print("  [通过] Win7 兼容运行库校验：%d 个 DLL 版本全部合格" % len(dlls))
    return dlls


def stage(dist, variant, name):
    stage_dir = STAGE_ROOT / name / "ToolsN"
    if stage_dir.parent.exists():
        shutil.rmtree(str(stage_dir.parent))
    shutil.copytree(str(dist), str(stage_dir),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    # lib 里留着开发机生成的 __pycache__ 只会把包撑大，版本还可能对不上，顺手清掉
    for cache in stage_dir.rglob("__pycache__"):
        shutil.rmtree(str(cache), ignore_errors=True)
    (stage_dir / "data").mkdir(exist_ok=True)

    extra = EXTRA_WIN7 if variant == "win7" else u""
    readme = README.format(extra=extra)
    # 包内文件名一律用纯 ASCII：Win7 自带解压不认 ZIP 的 UTF-8 标志位（bit 11），
    # 仍按本地代码页（GBK）解文件名，中文名会变成「浣跨敤璇存槑.txt」这种乱码。
    # 内容编码不受影响：记事本在 Win7 上不认无 BOM 的 UTF-8，所以说明仍带 BOM 写出。
    write_text(stage_dir / "README.txt", readme, "utf-8-sig")
    write_text(stage_dir / "doctor.bat", DOCTOR_BAT, "gbk")

    if variant == "win7":
        shims = ROOT / "build" / "win7-shims"
        if not shims.is_dir():
            fail("缺少 Win7 兼容 DLL 目录 build/win7-shims")
        for item in check_win7_shims(shims):
            shutil.copy2(str(item), str(stage_dir / item.name))
    return stage_dir


def run_exe(stage_dir, args, timeout=300):
    exe = stage_dir / "ToolsN.exe"
    flags = 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW
    try:
        proc = subprocess.run([str(exe)] + args, cwd=str(stage_dir),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        return None, "", "超时（%d 秒）" % timeout
    out = proc.stdout.decode("utf-8", "replace")
    err = proc.stderr.decode("utf-8", "replace")
    return proc.returncode, out, err


def verify_runs(stage_dir, label):
    code, out, err = run_exe(stage_dir, ["doctor"])
    report = stage_dir / u"诊断报告.txt"
    if report.exists():
        text = report.read_text(encoding="utf-8-sig", errors="replace")
    else:
        text = out
    if u"结论：各项检查通过" not in text:
        print(text[-1500:])
        if err:
            print(err[-800:])
        fail("%s doctor 未通过（退出码 %s）" % (label, code))
    code, out, err = run_exe(stage_dir, ["selftest"])
    if code != 0 or u"界面自检通过" not in out:
        print(out[-800:])
        print(err[-800:])
        fail("%s 界面自检未通过（退出码 %s）" % (label, code))
    print("  [通过] %s 试跑：doctor 全部检查通过，界面自检通过" % label)


def clean_runtime(stage_dir):
    """试跑会生成索引库和诊断报告，打包前擦干净，别把开发机的状态发出去。"""
    data = stage_dir / "data"
    if data.is_dir():
        for item in data.iterdir():
            if item.is_dir():
                shutil.rmtree(str(item), ignore_errors=True)
            else:
                try:
                    item.unlink()
                except OSError:
                    pass
    for pattern in ("诊断报告.txt", "crash-*.log", "settings.json"):
        for item in stage_dir.glob(pattern):
            try:
                item.unlink()
            except OSError:
                pass


def make_zip(top_dir, zip_path):
    """压成一个以 ToolsN/ 为顶层目录的 zip（解压后直接看到 exe 和 _internal）。"""
    top_dir = Path(top_dir)
    base = top_dir.parent
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()
    entries = sorted(top_dir.rglob("*"))

    # 包内路径必须是纯 ASCII：Win7 自带解压不认 ZIP 的 UTF-8 标志位，
    # 非 ASCII 文件名会被按 GBK 解成乱码。这里在压包前就拦住，不等用户反馈。
    non_ascii = sorted(str(item.relative_to(base)) for item in entries
                       if not str(item.relative_to(base)).isascii())
    if non_ascii:
        fail("发布包内出现非 ASCII 路径，Win7 解压会乱码：\n    "
             + "\n    ".join(non_ascii[:20]))

    with zipfile.ZipFile(str(zip_path), "w", zipfile.ZIP_DEFLATED, 6) as zf:
        # 空目录要显式写一条，否则解压后 data/ 不存在，绿色版就退化成写用户目录
        for item in entries:
            if item.is_dir():
                zf.writestr(zipfile.ZipInfo(str(item.relative_to(base)) + "/"), b"")
        for item in entries:
            if item.is_file():
                zf.write(str(item), str(item.relative_to(base)))


def verify_zip(zip_path, label):
    """解压到临时目录再跑一次：确认压缩包本身没丢文件、路径没套错层。"""
    temp = Path(tempfile.mkdtemp(prefix="wt-zip-verify-"))
    try:
        with zipfile.ZipFile(str(zip_path)) as zf:
            zf.extractall(str(temp))
        root = temp / "ToolsN"
        if not (root / "ToolsN.exe").is_file():
            fail("%s 解压后没有 ToolsN.exe（压缩包层级不对）" % label)
        verify_runs(root, label + " 解压后")
    finally:
        shutil.rmtree(str(temp), ignore_errors=True)


def sha256_of(path):
    digest = hashlib.sha256()
    with open(str(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description="打包 ToolsN 绿色版并验证")
    parser.add_argument("--dist", required=True, help="PyInstaller 产物目录")
    parser.add_argument("--variant", required=True,
                        choices=("win10-11", "win7"), help="目标平台")
    parser.add_argument("--version", default=_default_version(), help="版本号")
    parser.add_argument("--outdir", default=str(ROOT / "release"))
    parser.add_argument("--skip-verify", action="store_true",
                        help="跳过试跑（只建议在无法运行 Windows 程序的机器上用）")
    args = parser.parse_args()

    dist = Path(args.dist).resolve()
    if not dist.is_dir():
        fail("产物目录不存在：%s" % dist)
    name = "ToolsN-%s-%s-portable" % (args.version, args.variant)
    outdir = Path(args.outdir)

    print("打包 %s" % name)
    check_dist(dist)
    stage_dir = stage(dist, args.variant, name)
    if not args.skip_verify:
        verify_runs(stage_dir, "暂存目录")
    clean_runtime(stage_dir)

    zip_path = outdir / (name + ".zip")
    make_zip(stage_dir, zip_path)
    print("  [完成] %s（%.1f MB）" % (zip_path.name,
                                     zip_path.stat().st_size / 1024.0 / 1024.0))
    if not args.skip_verify:
        verify_zip(zip_path, "压缩包")
    print("  SHA256 %s" % sha256_of(zip_path))
    print("  生成时间 %s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
