# -*- coding: utf-8 -*-
"""把品牌图标 SVG 栅格化成各尺寸 PNG，供窗口图标按当前明暗切换。

Tk 不认 SVG，Windows 的任务栏与标题栏也只认 HICON，所以这里先用 Edge 无头模式
把 SVG 画成透明底 PNG，运行时按尺寸 1:1 取用，避免缩放把曲线边缘糊掉。

用法：python dev/build_app_icons.py
输出：file-search/assets/icons/appicon-light_<size>.png 与 appicon-dark_<size>.png
"""
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC_DIR = REPO / "file-search" / "assets" / "svg"
OUT_DIR = REPO / "file-search" / "assets" / "icons"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
SIZES = (16, 24, 32, 48, 64, 128, 256)

VARIANTS = {
    "light": "yaokit-icon-light.svg",
    "dark": "yaokit-icon-dark.svg",
}

HTML = """<!DOCTYPE html><html><head><meta charset="utf-8">
<style>
  html, body { margin:0; padding:0; width:100%%; height:100%%; background:transparent; overflow:hidden; }
  svg { display:block; width:%(w)dpx; height:%(h)dpx; }
</style></head><body>%(svg)s</body></html>
"""


def render(svg_text, out, width, height):
    html = HTML % {"w": width, "h": height, "svg": svg_text}
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "icon.html"
        page.write_text(html, encoding="utf-8")
        subprocess.run([
            EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars",
            "--default-background-color=00000000",
            "--force-device-scale-factor=1",
            "--window-size=%d,%d" % (width, height),
            "--screenshot=%s" % out,
            "file:///%s" % page.as_posix(),
        ], check=False, timeout=120,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for variant, filename in VARIANTS.items():
        source = SRC_DIR / filename
        if not source.is_file():
            raise SystemExit("缺少源文件：%s" % source)
        text = source.read_text(encoding="utf-8")
        for size in SIZES:
            out = OUT_DIR / ("appicon-%s_%d.png" % (variant, size))
            render(text, out, size, size)
            print("%-28s %6d B" % (out.name, out.stat().st_size if out.exists() else 0))
    build_signature()
    build_exe_icon()
    print("build/app.ico           %6d B" % (REPO / "build" / "app.ico").stat().st_size)


SIGNATURE_SRC = SRC_DIR / "yaokit-signature.svg"
# 侧栏里签名按 178 宽显示（设计稿的 max-width），2 倍图存 332 宽，
# 由 Tk 按 2:1 缩下去，笔锋才不会糊。
SIGNATURE_W, SIGNATURE_H = 512, 184
SIGNATURE_OUT_W = 332
SIGNATURE_INK = {"light": "#151517", "dark": "#F6F2EA"}


def _write_png(path, width, height, rgba):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff))
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * width * 4:(y + 1) * width * 4])
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) +
                     chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
                     chunk(b"IEND", b""))


def _ink_box(rgba, width, height):
    min_x, min_y, max_x, max_y = width, height, -1, -1
    for y in range(height):
        base = y * width * 4
        for x in range(width):
            if rgba[base + x * 4 + 3] > 8:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    return min_x, min_y, max_x, max_y


def _crop(rgba, width, height, box):
    min_x, min_y, max_x, max_y = box
    cw = max_x - min_x + 1
    ch = max_y - min_y + 1
    out = bytearray(cw * ch * 4)
    for y in range(ch):
        src = ((min_y + y) * width + min_x) * 4
        out[y * cw * 4:(y + 1) * cw * 4] = rgba[src:src + cw * 4]
    return cw, ch, out


def _resize_box(rgba, width, height, dst_w, dst_h):
    """面积平均缩小，按 alpha 预乘。只用于缩图，不做放大。"""
    out = bytearray(dst_w * dst_h * 4)
    for y in range(dst_h):
        y0 = int(y * height / dst_h)
        y1 = max(y0 + 1, int((y + 1) * height / dst_h))
        for x in range(dst_w):
            x0 = int(x * width / dst_w)
            x1 = max(x0 + 1, int((x + 1) * width / dst_w))
            sr = sg = sb = sa = count = 0
            for sy in range(y0, y1):
                base = sy * width * 4
                for sx in range(x0, x1):
                    index = base + sx * 4
                    alpha = rgba[index + 3]
                    sa += alpha
                    sr += rgba[index] * alpha
                    sg += rgba[index + 1] * alpha
                    sb += rgba[index + 2] * alpha
                    count += 1
            target = (y * dst_w + x) * 4
            if sa:
                out[target] = sr // sa
                out[target + 1] = sg // sa
                out[target + 2] = sb // sa
            out[target + 3] = sa // count if count else 0
    return out


def build_signature():
    """侧栏左上角的手写签名：浅色用黑墨，深色换成米白墨，红笔保持原样。

    先按 4 倍渲染（512×184），裁掉透明留白后面积平均缩到 332 宽。
    侧栏显示 178 宽时相当于 2:1 降采样，笔画边缘是清楚的。
    """
    import sys
    sys.path.insert(0, str(REPO / "file-search"))
    import ftsearch as app

    text = SIGNATURE_SRC.read_text(encoding="utf-8")
    for variant, ink in SIGNATURE_INK.items():
        svg = text.replace("#151517", ink)
        big = OUT_DIR / ("wordmark-%s-4x.tmp.png" % variant)
        render(svg, big, SIGNATURE_W, SIGNATURE_H)
        width, height, rgba = app._decode_png(big.read_bytes())
        box = _ink_box(rgba, width, height)
        cw, ch, cropped = _crop(rgba, width, height, box)
        out_w = SIGNATURE_OUT_W
        out_h = max(1, int(round(ch * out_w / float(cw))))
        scaled = _resize_box(cropped, cw, ch, out_w, out_h)
        out = OUT_DIR / ("wordmark-%s.png" % variant)
        _write_png(out, out_w, out_h, scaled)
        big.unlink()
        print("%-28s %6d B  %dx%d" % (out.name, out.stat().st_size,
                                      out_w, out_h))


def _dib_bytes(size, rgba):
    """ICO 里的位图帧：BITMAPINFOHEADER + 自下而上的 BGRA + 全零 AND 掩码。

    通道顺序必须是 BGRA：按 RGBA 写时 Windows 读出来红蓝对调。
    """
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0,
                         size * size * 4, 0, 0, 0, 0)
    body = bytearray(size * size * 4)
    for y in range(size):
        src = (size - 1 - y) * size * 4
        dst = y * size * 4
        for x in range(size):
            s = src + x * 4
            d = dst + x * 4
            body[d] = rgba[s + 2]
            body[d + 1] = rgba[s + 1]
            body[d + 2] = rgba[s]
            body[d + 3] = rgba[s + 3]
    mask_row = ((size + 31) // 32) * 4
    return header + bytes(body) + b"\x00" * (mask_row * size)


def _ico_blob(frames):
    """把 (尺寸, DIB 数据) 列表拼成一个 .ico。"""
    head = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = b""
    blob = b""
    for size, data in frames:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32,
                               len(data), offset)
        offset += len(data)
        blob += data
    return head + entries + blob


def build_exe_icon():
    """构建期直接产出浅色/深色两枚 .ico 与 build/app.ico。

    帧写成 BMP 而不是内嵌 PNG——Win7 的 shell 不认 PNG 帧。
    exe / 安装包用浅色那枚，16px 在深色任务栏上也能看清。
    """
    import sys
    sys.path.insert(0, str(REPO / "file-search"))
    import ftsearch as app
    for variant in ("light", "dark"):
        frames = []
        for size in (16, 32, 48, 64, 128, 256):
            png = OUT_DIR / ("appicon-%s_%d.png" % (variant, size))
            width, height, rgba = app._decode_png(png.read_bytes())
            frames.append((size, _dib_bytes(size, rgba)))
        ico_data = _ico_blob(frames)
        (OUT_DIR / ("appicon-%s.ico" % variant)).write_bytes(ico_data)
        if variant == "light":
            (REPO / "build" / "app.ico").write_bytes(ico_data)


if __name__ == "__main__":
    main()
