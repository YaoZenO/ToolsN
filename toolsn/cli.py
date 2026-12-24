# -*- coding: utf-8 -*-
"""ToolsN 命令行入口、环境体检（doctor）与界面自检（selftest）。

红线：兼容 Python 3.8.10；顶层零 GUI 导入；安全兜底 stdout/stderr=None。
"""
import io
import os
import sqlite3
import struct
import sys
import tempfile
import time
import traceback
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from toolsn.core.extractors import (  # noqa: E402
    HAS_OLE, HAS_PDF, HAS_XLRD, OLE_ERROR, PDF_ERROR, XLRD_ERROR,
)
from toolsn.core.store import Store  # noqa: E402
from toolsn.paths import (  # noqa: E402
    APP_NAME, APP_VERSION, DATA_DIR, DB_PATH, IS_WINDOWS, SCHEMA_VERSION,
    _exe_dir, _writable_dir,
)


def _ensure_stdio():
    """无控制台窗口态下 stdout/stderr 可能为 None，先兜底防止 print 崩溃。"""
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _module_version(name):
    try:
        from importlib import metadata
        return metadata.version(name)
    except Exception:
        module = sys.modules.get(name)
        for attr in ("__version__", "VERSION", "version"):
            value = getattr(module, attr, None)
            if isinstance(value, str):
                return value
        return u"未知"


def _fts5_available():
    try:
        probe = sqlite3.connect(":memory:")
        try:
            probe.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
            return True
        finally:
            probe.close()
    except Exception:
        return False


def _os_version():
    if IS_WINDOWS:
        try:
            info = sys.getwindowsversion()
            name = "Windows 11" if info.build >= 22000 else "Windows %d" % info.major
            return u"%s（%d.%d.%d）" % (name, info.major, info.minor, info.build)
        except Exception:
            return "Windows"
    return os.name


def _probe_qt_backend():
    """按需探测 Qt 绑定（严禁在模块顶层导入 GUI 库）。"""
    try:
        from toolsn.ui.qt import QT_BINDING, QtCore
        qt_ver = getattr(QtCore, "__version__", None) or QtCore.qVersion()
        return True, u"%s（Qt %s）" % (QT_BINDING, qt_ver)
    except Exception as exc:
        return False, u"%s: %s" % (type(exc).__name__, exc)


def _collect_doctor_report():
    """逐项诊断运行环境、索引库、离线依赖与 Qt 后端。"""
    report = [u"%s 自检报告" % APP_NAME, u"-" * 40]
    problems = []
    frozen = bool(getattr(sys, "frozen", False))
    bits = 64 if struct.calcsize("P") * 8 == 64 else 32
    report.extend([
        u"版本：%s（索引结构 %s）" % (APP_VERSION, SCHEMA_VERSION),
        u"运行方式：%s" % (u"打包版" if frozen else u"源码运行"),
        u"Python：%s（%d 位）" % (sys.version.split()[0], bits),
        u"系统：%s %s" % (sys.platform, _os_version()),
        u"程序目录：%s" % _exe_dir(),
    ])
    writable = _writable_dir(DATA_DIR)
    report.append(u"数据目录：%s（%s）" % (DATA_DIR, u"可写" if writable else u"不可写"))
    if not writable:
        problems.append(u"数据目录不可写，索引无法保存")

    report.append(u"索引库：%s" % DB_PATH)
    try:
        probe = Store(DB_PATH)
        try:
            data = probe.stats()
            pending = probe.needs_reindex()
        finally:
            probe.close()
        report.append(u"索引内容：%d 篇文档 / %d 个子文件夹 / %d 个索引文件夹"
                      % (data["documents"], data["directories"], data["folders"]))
        if pending:
            report.append(u"索引状态：结构已升级，尚未重建（打开程序后会提示重建）")
    except Exception as exc:
        problems.append(u"索引库无法打开：%s" % exc)
        report.append(u"索引内容：打不开（%s）" % exc)

    fts_ok = _fts5_available()
    report.append(u"SQLite：%s（FTS5 %s）"
                  % (sqlite3.sqlite_version, u"可用" if fts_ok else u"不可用"))
    if not fts_ok:
        problems.append(u"SQLite 缺少 FTS5，只能退回逐字匹配，慢且易漏")

    for label, flag, version, detail in (
        (u"pypdf（PDF）", HAS_PDF, _module_version("pypdf"), PDF_ERROR),
        (u"olefile（doc/xls/ppt）", HAS_OLE, _module_version("olefile"), OLE_ERROR),
        (u"xlrd（xls）", HAS_XLRD, _module_version("xlrd"), XLRD_ERROR),
    ):
        report.append(u"%s：%s %s" % (label, u"已加载" if flag else u"缺失", version))
        if not flag:
            problems.append(u"%s 组件缺失" % label)
            if detail:
                report.append(u"    原因：%s" % detail)

    qt_ok, qt_info = _probe_qt_backend()
    if qt_ok:
        report.append(u"图形界面：%s" % qt_info)
    else:
        problems.append(u"缺少 PySide6/PyQt5，图形界面无法启动")
        report.append(u"图形界面：不可用（%s）" % qt_info)

    report.append(u"-" * 40)
    if problems:
        report.append(u"结论：发现 %d 个问题" % len(problems))
        report.extend(u"  · " + line for line in problems)
    else:
        report.append(u"结论：各项检查通过")
    return report, problems


def doctor():
    report, problems = _collect_doctor_report()
    text = "\n".join(report)
    print(text)
    for target in (_exe_dir() / u"诊断报告.txt", DATA_DIR / u"诊断报告.txt"):
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8-sig")
            print(u"报告已写入：%s" % target)
        except Exception:
            continue
    return 1 if problems else 0


def selftest():
    """Qt 界面自检（不显示窗口，验证主窗口构建与释放不抛异常）。"""
    try:
        from toolsn.ui.qt import QtWidgets, enable_high_dpi
        from toolsn.ui.window import MainWindow
        enable_high_dpi()
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["toolsn-selftest"])
        win = MainWindow()
        try:
            app.processEvents()
        finally:
            for fn in (win.close, getattr(getattr(win, "store", None), "close", None)):
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
            app.processEvents()
        print(u"界面自检通过：窗口构建未抛异常")
        return 0
    except Exception as exc:
        print(u"界面自检失败：%s: %s" % (type(exc).__name__, exc))
        return 1


def run_gui():
    try:
        from toolsn.app import main as run_qt_main
    except Exception as exc:
        print(u"缺少 PySide6/PyQt5，无法打开图形界面：%s" % exc)
        print(u"麒麟 / UOS / Ubuntu 请先安装：sudo apt install python3-pyqt5")
        print(u"或者改用命令行：python -m toolsn.cli search 关键词")
        return 1
    return run_qt_main()


def _write_crash_log(detail):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for base in (_exe_dir(), DATA_DIR, Path(tempfile.gettempdir())):
        try:
            Path(base).mkdir(parents=True, exist_ok=True)
            path = Path(base) / ("crash-%s.log" % stamp)
            path.write_text(detail, encoding="utf-8-sig")
            return path
        except Exception:
            continue
    return None


def _report_fatal(detail, log_path):
    lines = [line for line in detail.strip().splitlines() if line.strip()]
    head = lines[-1][:300] if lines else u"未知错误"
    message = u"程序没能启动：\n\n%s\n\n详细信息：%s" % (
        head, str(log_path) if log_path else u"（日志写入失败）")
    try:
        sys.stderr.write(message + "\n")
    except Exception:
        pass


def run_cli(argv):
    command = argv[1] if len(argv) > 1 else "gui"
    direct = {"doctor": doctor, "selftest": selftest, "gui": run_gui}
    if command in direct:
        return direct[command]()

    if command == "datefolders":
        from toolsn.core.date_folders import correct_date_folders, plan_corrections
        from toolsn.paths import load_settings
        args = [a for a in argv[2:] if a != "--dry-run"]
        roots = args or list(load_settings().get("date_folder_roots") or [])
        if not roots:
            print(u"没有登记日期文件夹根目录（设置页添加，或把路径写在命令后面）")
            return 1
        if "--dry-run" in argv[2:]:
            for plan in plan_corrections(roots):
                print(u"将改名：%s -> %s" % (plan["src"], plan["dst"]))
            return 0
        done, skipped = correct_date_folders(roots)
        store = Store()
        try:
            for src, dst in done:
                store.update_path_prefix(src, dst)
                print(u"已改名：%s -> %s" % (src, dst))
        finally:
            store.close()
        for src, reason in skipped:
            print(u"跳过：%s（%s）" % (src, reason))
        if not done and not skipped:
            print(u"日期文件夹都已是最新，无需改名")
        return 0

    store = Store()
    try:
        if command == "index":
            docs_dir = Path.home() / "Documents"
            default_folder = docs_dir if docs_dir.is_dir() else Path.home()
            for folder in (argv[2:] or [str(default_folder)]):
                stats, errors = store.index_folder(
                    folder, progress=lambda msg: print(msg, flush=True))
                print(u"【%s】扫描 %d 篇文档、%d 个子文件夹，新增 %d，未变 %d，"
                      u"失效移除 %d，跳过 %d，失败 %d"
                      % (folder, stats["scanned"], stats["dirs"], stats["indexed"],
                         stats["unchanged"], stats["removed"], stats["skipped"],
                         stats["failed"]))
                for line in errors[:3]:
                    print("  " + line)
            return 0
        if command == "search":
            query = " ".join(argv[2:])
            if not query:
                print(u"请提供关键词")
                return 1
            for item in store.search(query):
                label = u"[文件夹] " if item.get("is_dir") else ""
                print(label + item["path"])
                if item.get("snippet"):
                    print("    " + item["snippet"][:160])
            return 0
        if command == "reset":
            store.clear_all()
            print(u"索引已清空，索引库文件保留在：%s" % store.db_path)
            return 0
        if command == "stats":
            data = store.stats()
            print(u"文档数 %d，子文件夹 %d，索引文件夹 %d，索引体积 %.1f MB"
                  % (data["documents"], data["directories"], data["folders"],
                     data["db_bytes"] / 1024.0 / 1024.0))
            for folder in store.list_folders():
                print(u"  %s  (%d 篇文档 / %d 个子文件夹)"
                      % (folder["path"], folder["count"], folder["dirs"]))
            return 0
    finally:
        store.close()
    return run_gui()


def main(argv=None):
    _ensure_stdio()
    args = sys.argv if argv is None else list(argv)
    try:
        return run_cli(args)
    except SystemExit:
        raise
    except BaseException:
        detail = traceback.format_exc()
        log_path = _write_crash_log(detail)
        _report_fatal(detail, log_path)
        return 1


if __name__ == "__main__":
    sys.exit(main())
