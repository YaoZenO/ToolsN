# -*- coding: utf-8 -*-
"""把 assets/svg 下的图标栅格化成 PNG（白色字形 + 透明底），供运行期着色贴图。

Qt 侧不直接吃 SVG：运行时按主题色用 CompositionMode_SourceIn 重染，
所以这里只需要「白色字形 + 透明底」的母图。这里用 Edge 的无头模式渲染：
同一个 SVG 交给 Chromium 画，再截图成 PNG。相比自己解析 path 手画一遍，省事且不失真。

用法：python dev/build_icons.py
"""
import os
import subprocess
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SVG_DIR = REPO / "assets" / "svg"
OUT_DIR = REPO / "assets" / "icons"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
# 白名单：只栅格化界面单色/小图标，排除品牌标（toolsn-*.svg 由 build_app_icons.py 负责）。
# 每个图标只出实际用到的精确尺寸 + 96px 母图（兜底降采样），避免膨胀出上百张无用 PNG。
UI_ICONS = {
    "display":   ("display.svg",            (17, 96)),
    "dots":      ("dots.svg",               (15, 96)),
    "folder":    ("folder.svg",             (14, 15, 16, 96)),
    "info":      ("info-glass-outline.svg", (14, 96)),
    "lock":      ("lock.svg",               (12, 96)),
    "moon":      ("moon-duotone.svg",       (14, 96)),
    "plus":      ("plus.svg",               (16, 96)),
    "search":    ("search-duotone.svg",     (17, 18, 96)),
    "settings":  ("settings-duotone.svg",   (16, 17, 96)),
    "sun":       ("sun-duotone.svg",        (14, 96)),
    "windows11": ("windows11.svg",          (12, 96)),
    "x-glass":   ("x-glass.svg",            (12, 96)),
}

HTML = """<!DOCTYPE html><html><head><meta charset="utf-8">
<style>
  html, body { margin:0; padding:0; background:transparent; }
  svg { display:block; width:%(size)dpx; height:%(size)dpx; color:#ffffff;
        fill:currentColor; stroke:currentColor; }
</style></head><body>%(svg)s</body></html>
"""


def render(name, svg_text, size):
    html = HTML % {"size": size, "svg": svg_text}
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "icon.html"
        page.write_text(html, encoding="utf-8")
        out = OUT_DIR / ("%s_%d.png" % (name, size))
        cmd = [
            EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars",
            "--default-background-color=00000000",
            "--window-size=%d,%d" % (size, size),
            "--screenshot=%s" % out,
            "file:///%s" % page.as_posix(),
        ]
        subprocess.run(cmd, check=False, timeout=90,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, (filename, sizes) in sorted(UI_ICONS.items()):
        svg = SVG_DIR / filename
        if not svg.is_file():
            raise SystemExit("缺少源文件：%s" % svg)
        text = svg.read_text(encoding="utf-8")
        for size in sizes:
            out = render(name, text, size)
            print("%-18s %3dpx %6d B" % (out.name, size,
                                         out.stat().st_size if out.exists() else 0))


if __name__ == "__main__":
    main()
