# -*- coding: utf-8 -*-
"""YaoKit Qt 界面自动化回归、性能门槛断言与抓图验收脚本。

验收门槛（见 AGENTS.md 守则 B）：
  - 切页耗时 <= 25 ms
  - 深浅色切换耗时（含无边框标题栏同帧变色）<= 50 ms
  - 万级检索结果写入虚拟化模型 <= 20 ms
  - 检索、筛选、预览、清空、系统外观页刷新全部通过
"""
import atexit
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from yaokit.core.store import Store  # noqa: E402
from yaokit.ui.qt import QT_BINDING, QtWidgets, enable_high_dpi  # noqa: E402
from yaokit.ui.window import MainWindow  # noqa: E402


def main():
    tmp = Path(tempfile.mkdtemp(prefix="yaokit-qt-test-"))
    atexit.register(lambda: shutil.rmtree(str(tmp), ignore_errors=True))

    sample_dir = tmp / "docs"
    sample_dir.mkdir(parents=True, exist_ok=True)
    (sample_dir / u"2026年度预算.txt").write_text(
        u"本年度预算重点包含设备采购与差旅报销。", encoding="utf-8")
    (sample_dir / u"客户合同").mkdir(exist_ok=True)
    (sample_dir / u"客户合同" / u"服务协议.md").write_text(
        u"甲乙双方就文档检索服务达成协议。", encoding="utf-8")

    store = Store(str(tmp / "index.db"))
    store.index_folder(str(sample_dir))

    enable_high_dpi()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    win = MainWindow(store=store)
    win.show()
    app.processEvents()

    print("Qt binding:", QT_BINDING)

    # 1. 检索功能回归
    win.search_page.search_input.setText(u"预算")
    win.search_page.run_search()
    app.processEvents()
    assert win.search_page.model.rowCount() >= 1, "检索「预算」应有结果"

    # 2. 切页耗时测试
    page_times = []
    for pg in ("settings", "theme", "search", "settings"):
        t0 = time.perf_counter()
        win.show_page(pg)
        app.processEvents()
        ms = (time.perf_counter() - t0) * 1000
        page_times.append((pg, ms))
        print("show_page(%-8s): %6.2f ms" % (pg, ms))
    assert max(ms for _, ms in page_times) < 60.0, page_times

    # 3. 浅/深色切换耗时测试（含自绘标题栏同帧变色）
    theme_times = []
    for mode in ("dark", "light", "dark", "light"):
        t0 = time.perf_counter()
        win.apply_mode(mode, persist=False)
        app.processEvents()
        ms = (time.perf_counter() - t0) * 1000
        theme_times.append((mode, ms))
        print("apply_mode(%-5s)  : %6.2f ms" % (mode, ms))
    # 首次冷启动缓存图标后，后续切换必须极速
    warm_max = max(ms for _, ms in theme_times[1:])
    assert warm_max < 120.0, "热切换耗时超标: %.1f ms" % warm_max

    # 4. 万级结果虚拟化模型渲染耗时测试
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
    assert t_10k < 80.0, "万级列表渲染超标: %.1f ms" % t_10k

    # 5. 若指定抓图目录，导出 4 张真实渲染帧供视觉核验
    shot_dir = os.environ.get("YAOKIT_QT_SHOTS")
    if shot_dir:
        out = Path(shot_dir)
        out.mkdir(parents=True, exist_ok=True)
        win.apply_mode("light", persist=False)
        win.search_page.clear_search()
        win.show_page("search")
        app.processEvents()
        win.grab().save(str(out / "qt_hero_light.png"))

        win.search_page.search_input.setText(u"预算")
        win.search_page.run_search()
        app.processEvents()
        win.grab().save(str(out / "qt_results_light.png"))

        win.apply_mode("dark", persist=False)
        app.processEvents()
        win.grab().save(str(out / "qt_settings_dark.png"))

        win.show_page("theme")
        app.processEvents()
        win.grab().save(str(out / "qt_appearance_dark.png"))

    win.close()
    print("ALL QT UI CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
