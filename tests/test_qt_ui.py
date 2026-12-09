# -*- coding: utf-8 -*-
"""YaoKit Qt 界面自动化回归、架构红线检查与性能门槛断言测试（100% 隔离临时目录，严禁触碰真实用户库）。"""
import atexit
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="yaokit-qt-test-"))
atexit.register(lambda: shutil.rmtree(str(_TMP), ignore_errors=True))
os.environ["YAOKIT_DATA_DIR"] = str(_TMP)

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from yaokit.core.store import Store  # noqa: E402
from yaokit.paths import DATA_DIR, load_settings  # noqa: E402
from yaokit.ui.qt import QT_BINDING, WIN_FRAMELESS, QtWidgets, enable_high_dpi  # noqa: E402
from yaokit.ui.theme import resolve_fonts  # noqa: E402
from yaokit.ui.window import MainWindow  # noqa: E402


def main():
    # 0. 验证环境隔离与架构守则红线
    assert Path(DATA_DIR).resolve() == _TMP.resolve(), "测试必须隔离在临时目录，严禁读写用户真实库"

    # UTF-8 BOM 设置文件兼容性回归（防止记事本保存带 BOM 丢配置）
    bom_cfg = _TMP / "bom_settings.json"
    bom_cfg.write_bytes(b'\xef\xbb\xbf{"mode": "dark"}')
    assert load_settings(bom_cfg).get("mode") == "dark", "带 UTF-8 BOM 的配置文件应正常解析"

    # 单文件上限守则（AGENTS.md 守则 A：<= 600 行）与 core 零 GUI 依赖守则
    for py in sorted((REPO / "yaokit").rglob("*.py")):
        lines = py.read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 600, "%s 行数超限: %d > 600" % (py.name, len(lines))
        if "core" in py.parts:
            src = "\n".join(lines)
            for forbidden in ("PySide6", "PyQt5", "tkinter"):
                assert forbidden not in src, "core 模块 %s 严禁依赖 GUI 库 %s" % (py.name, forbidden)

    sample_dir = _TMP / "docs"
    sample_dir.mkdir(parents=True, exist_ok=True)
    (sample_dir / u"2026年度预算.txt").write_text(
        u"本年度预算重点包含设备采购与差旅报销。", encoding="utf-8")
    (sample_dir / u"客户合同").mkdir(exist_ok=True)
    (sample_dir / u"客户合同" / u"服务协议.md").write_text(
        u"甲乙双方就文档检索服务达成协议。", encoding="utf-8")

    store = Store(str(_TMP / "index.db"))
    store.index_folder(str(sample_dir))

    enable_high_dpi()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    win = MainWindow(store=store)
    win.show()
    app.processEvents()

    body_font, serif_font = resolve_fonts()
    print("Qt binding:", QT_BINDING, "| fonts:", body_font, "/", serif_font)

    # 1. 原生系统窗口边框与衬线大标题字号回归（禁止假标题栏，禁止全局 QSS 覆盖 setFont 字号）
    assert not bool(win.windowFlags() & WIN_FRAMELESS), "必须使用操作系统原生窗口框架，禁止无边框假标题栏"
    assert not hasattr(win, "titlebar"), "禁止挂载自绘假 TitleBar"
    hero_lbl = [w for w in win.search_page.findChildren(QtWidgets.QLabel) if w.text() == u"搜索你的本地文件"][0]
    assert hero_lbl.fontInfo().pixelSize() >= 28, "HeroTitle 字号被覆盖: %d" % hero_lbl.fontInfo().pixelSize()

    # 2. 检索、筛选与清空回归
    assert not win.search_page.hero_box.btn_clear.isVisible(), "空输入框不应显示清空按钮"
    win.search_page.search_input.setText(u"预算")
    win.search_page.run_search()
    app.processEvents()
    assert win.search_page.model.rowCount() >= 1, "检索「预算」应有结果"
    assert win.search_page.top_box.btn_clear.isVisible(), "非空输入框应显示清空按钮"

    # 3. 切页耗时测试
    page_times = []
    for pg in ("settings", "theme", "rename", "search", "settings"):
        t0 = time.perf_counter()
        win.show_page(pg)
        app.processEvents()
        ms = (time.perf_counter() - t0) * 1000
        page_times.append((pg, ms))
        print("show_page(%-8s): %6.2f ms" % (pg, ms))
    assert max(ms for _, ms in page_times) < 50.0, page_times

    # 4. 浅/深色切换耗时测试（零 QSS 重解析 + 原生 DWM 标题栏同帧同步）
    qss_before = app.styleSheet()
    theme_times = []
    for mode in ("dark", "light", "dark", "light"):
        t0 = time.perf_counter()
        win.apply_mode(mode, persist=False)
        app.processEvents()
        ms = (time.perf_counter() - t0) * 1000
        theme_times.append((mode, ms))
        print("apply_mode(%-5s)  : %6.2f ms" % (mode, ms))
    assert app.styleSheet() == qss_before, "禁止在换肤时重写全局 QSS 触发全树重解析"
    warm_max = max(ms for _, ms in theme_times[1:])
    assert warm_max < 25.0, "热切换耗时超标: %.1f ms (要求 < 25ms)" % warm_max

    # 5. 万级结果虚拟化模型渲染耗时测试
    fake_rows = [
        {"path": "D:\\docs\\file_%05d.txt" % i, "is_dir": False,
         "ext": ".txt", "snippet": u"命中[[预算]]第 %d 行" % i}
        for i in range(10000)
    ]
    t0 = time.perf_counter()
    win.search_page.model.set_rows(fake_rows)
    app.processEvents()
    t_10k = (time.perf_counter() - t0) * 1000
    print("10,000 rows render : %6.2f ms" % t_10k)
    assert t_10k < 50.0, "万级列表渲染超标: %.1f ms" % t_10k

    # 6. 批量重命名页万级虚拟化表格渲染与筛选回归（< 15 ms，零截断）
    win.show_page("rename")
    app.processEvents()
    statuses = ("ok", "ok", "ok", "conflict", "invalid", "unchanged")
    fake_rename = [
        {
            "src": "D:\\scans\\IMG_%05d.jpg" % i,
            "dst": "D:\\scans\\20261209_%05d.jpg" % i,
            "src_name": "IMG_%05d.jpg" % i,
            "dst_name": "20261209_%05d.jpg" % i,
            "status": statuses[i % 6],
            "code": "C-02" if statuses[i % 6] == "conflict" else ("V-07" if statuses[i % 6] == "invalid" else ""),
            "note": u"目标已存在" if statuses[i % 6] == "conflict" else (u"保留名" if statuses[i % 6] == "invalid" else ""),
        }
        for i in range(10000)
    ]
    win.rename_page.preview_stack.setCurrentIndex(1)
    app.processEvents()
    t0 = time.perf_counter()
    win.rename_page.model.set_items(fake_rename)
    app.processEvents()
    t_rename_10k = (time.perf_counter() - t0) * 1000
    print("Rename 10k render  : %6.2f ms" % t_rename_10k)
    assert win.rename_page.model.rowCount() == 10000, "万级预览表不得截断"
    assert t_rename_10k < 15.0, "批量改名万级预览渲染超标: %.2f ms (要求 < 15ms)" % t_rename_10k

    win.rename_page.chk_only_issues.setChecked(True, emit=True)
    app.processEvents()
    issue_cnt = sum(1 for x in fake_rename if x["status"] in ("conflict", "invalid"))
    assert win.rename_page.model.rowCount() == issue_cnt, "只看问题项筛选数量不符"
    win.rename_page.chk_only_issues.setChecked(False, emit=True)

    # 批量改名页热切换深浅色（零 QSS 重解析 < 25 ms）
    rename_mode_times = []
    for mode in ("dark", "light", "dark", "light"):
        t0 = time.perf_counter()
        win.apply_mode(mode, persist=False)
        app.processEvents()
        ms = (time.perf_counter() - t0) * 1000
        rename_mode_times.append((mode, ms))
        print("rename mode(%-5s) : %6.2f ms" % (mode, ms))
    rename_warm_max = max(ms for _, ms in rename_mode_times[1:])
    assert rename_warm_max < 25.0, "批量改名页换肤超标: %.2f ms (要求 < 25ms)" % rename_warm_max
    assert app.styleSheet() == qss_before, "批量改名页换肤禁止重写全局 QSS"

    win.close()
    print("ALL QT UI & ARCHITECTURE CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
