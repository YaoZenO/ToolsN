# -*- mode: python ; coding: utf-8 -*-
# 单文件探测版：用来在没有依赖的机器上快速判断"能不能起来"，不打包 lib。
# 路径同样从 SPECPATH 推，避免写死本机路径。

import os

ROOT = os.path.dirname(SPECPATH)

a = Analysis(
    # 与 yaokit.spec 同理：入口用 cli.py，app.py 不解析 argv，
    # 打成 windowed exe 后带参数运行会直接开窗口挂死。
    [os.path.join(ROOT, 'yaokit', 'cli.py')],
    pathex=[ROOT],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=None)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='YaoKitProbe',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[os.path.join(SPECPATH, 'app.ico')],
)
