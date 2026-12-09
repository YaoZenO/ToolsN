# -*- mode: python ; coding: utf-8 -*-
# 路径全部由 SPECPATH 推出来，不在文件里写死绝对路径 —— 否则别人 clone 下来直接构建失败。
# Windows / macOS / Linux 三端共用此 spec，避免命令行参数漂移。

import os
import sys

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.dirname(SPECPATH)                  # 仓库根目录
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
SRC = os.path.join(ROOT, 'file-search')
LIB = os.path.join(SRC, 'lib')
IS_WIN = sys.platform.startswith('win')
IS_MAC = sys.platform == 'darwin'

datas = [
    (LIB, 'lib'),
    # 只打运行期需要的图标 PNG/ICO，严禁把 assets/svg 源文件塞进发行包
    (os.path.join(SRC, 'assets', 'icons'), os.path.join('assets', 'icons')),
]
version_file = os.path.join(ROOT, 'VERSION')
if os.path.isfile(version_file):
    datas.append((version_file, '.'))

hiddenimports = ['secrets', 'ipaddress'] + collect_submodules('yaokit')

a = Analysis(
    [os.path.join(ROOT, 'yaokit', 'app.py')],
    # pathex 必须包含 ROOT / SRC / LIB：
    # 离线依赖 lib 里的 pypdf 由 sys.path 动态加载，PyInstaller 静态分析不到；
    # 少了它，pypdf 依赖的标准库（secrets / ipaddress）会被裁掉导致 PDF 静默失效。
    pathex=[ROOT, SRC, LIB],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', '_tkinter', 'Tkinter', 'tcl', 'tk'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)

# 双重保险：剔除任何误入 datas 的 svg/ 目录或 .svg 源文件
a.datas = [
    item for item in a.datas
    if not str(item[0]).lower().endswith('.svg')
    and 'svg' not in str(item[0]).replace('\\', '/').lower().split('/')
]

pyz = PYZ(a.pure, a.zipped_data, cipher=None)

exe_kwargs = {}
if IS_WIN:
    exe_kwargs['version'] = os.path.join(SPECPATH, 'version_info.txt')
    exe_kwargs['icon'] = [os.path.join(SPECPATH, 'app.ico')]
elif IS_MAC:
    icns = os.path.join(SPECPATH, 'app.icns')
    if os.path.isfile(icns):
        exe_kwargs['icon'] = icns

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='YaoKit',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    **exe_kwargs,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='YaoKit',
)

if IS_MAC:
    app = BUNDLE(
        coll,
        name='YaoKit.app',
        icon=exe_kwargs.get('icon'),
        bundle_identifier='io.yaokit.app',
    )
