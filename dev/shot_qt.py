# -*- coding: utf-8 -*-
"""在任意平台上渲染 YaoKit 界面并截图（Qt 离屏渲染，不依赖桌面会话）。

    python dev/shot_qt.py 输出目录 [--size 1180x720] [--search 预算]

与旧版 dev/shot_win.py 的差别：Qt 架构下不再需要 BitBlt 抓屏，
`QWidget.grab()` 就能拿到含自绘控件的完整画面；窗口用原生标题栏，
标题栏本身由系统绘制、不在 grab 范围内，需要看标题栏时请人工看真机。
Linux / macOS 排版核对可直接在 CI 里跑（QT_QPA_PLATFORM=offscreen）。
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

_TMP = Path(tempfile.mkdtemp(prefix="yaokit-shot-"))
os.environ.setdefault("YAOKIT_DATA_DIR", str(_TMP))

from yaokit.core.store import Store  # noqa: E402
from yaokit.ui.qt import QT_BINDING, QtWidgets, enable_high_dpi  # noqa: E402
from yaokit.ui.window import MainWindow  # noqa: E402

PAGES = ("search", "theme", "settings", "rename")


def _seed_samples(store):
    """建一份临时索引，保证检索页有内容可截。"""
    docs = _TMP / "samples"
    (docs / u"客户资料" / u"2026预算").mkdir(parents=True, exist_ok=True)
    (docs / u"2026年度规划.md").write_text(u"本年度重点是索引覆盖率。\n", encoding="utf-8")
    (docs / u"客户资料" / u"2026预算" / u"报价单.txt").write_text(
        u"设备采购与差旅费合计，预算见附件。\n", encoding="utf-8")
    (docs / u"客户资料" / u"2026预算" / u"往来邮件.md").write_text(
        u"关于预算调整的往来邮件。\n", encoding="utf-8")
    store.index_folder(str(docs))
    return docs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out_dir")
    parser.add_argument("--size", default="1180x720")
    parser.add_argument("--search", default=u"预算")
    parser.add_argument("--pages", default=",".join(PAGES))
    args = parser.parse_args()

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    width, height = (int(v) for v in args.size.lower().split("x", 1))

    enable_high_dpi()
    app = QtWidgets.QApplication(sys.argv)
    store = Store(str(_TMP / "index.db"))
    _seed_samples(store)

    win = MainWindow(store=store)
    win.resize(width, height)
    win.show()
    app.processEvents()

    if args.search:
        win.search_page.search_input.setText(args.search)
        win.search_page.run_search()
        app.processEvents()

    for mode in ("light", "dark"):
        win.apply_mode(mode, persist=False)
        app.processEvents()
        for page in [p.strip() for p in args.pages.split(",") if p.strip()]:
            win.show_page(page)
            app.processEvents()
            path = out / ("%s-%s.png" % (page, mode))
            win.grab().save(str(path))
            print("saved", path.name)

    win.close()
    print("binding:", QT_BINDING, "| out:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
