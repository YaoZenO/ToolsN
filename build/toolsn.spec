# -*- mode: python ; coding: utf-8 -*-
# 路径全部由 SPECPATH 推出来，不在文件里写死绝对路径 —— 否则别人 clone 下来直接构建失败。
# Windows / macOS / Linux 三端共用此 spec，避免命令行参数漂移。

import os
import sys

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.dirname(SPECPATH)                  # 仓库根目录
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
VENDOR = os.path.join(ROOT, 'vendor')          # 离线纯 Python 依赖（pypdf / olefile / xlrd）
ASSETS = os.path.join(ROOT, 'assets')
IS_WIN = sys.platform.startswith('win')
IS_MAC = sys.platform == 'darwin'

# Win7 变体必须关 UPX：UPX 压缩过的 32 位程序在 Win7 SP1 上与 DEP 叠加，
# 是 BEX 类崩溃的常见诱因。构建 Win7 包时传 --win7（或设 TOOLSN_WIN7=1）。
IS_WIN7 = os.environ.get('TOOLSN_WIN7', '') == '1'
UPX_ON = not IS_WIN7

datas = [
    (VENDOR, 'lib'),
    # 只打运行期需要的图标 PNG/ICO，严禁把 assets/svg 源文件塞进发行包
    (os.path.join(ASSETS, 'icons'), os.path.join('assets', 'icons')),
]
version_file = os.path.join(ROOT, 'VERSION')
if os.path.isfile(version_file):
    datas.append((version_file, '.'))

hiddenimports = ['secrets', 'ipaddress'] + collect_submodules('toolsn')

a = Analysis(
    # 入口必须是 cli.py 而不是 app.py：app.py 只做 MainWindow().show()，完全不解析 argv，
    # 打成 windowed exe 后 `ToolsN.exe doctor` 会直接开一个窗口然后挂到超时，
    # 绿色包里的 诊断.bat 与 package_portable.py 的试跑校验全部失效。
    [os.path.join(ROOT, 'toolsn', 'cli.py')],
    # pathex 必须包含 ROOT / VENDOR：
    # 离线依赖 vendor 里的 pypdf 由 sys.path 动态加载，PyInstaller 静态分析不到；
    # 少了它，pypdf 依赖的标准库（secrets / ipaddress）会被裁掉导致 PDF 静默失效。
    # Qt 绑定（PySide6 / PyQt5）由各自官方 hook 收集，源码里是 try/except 双路导入，
    # 构建环境里装了哪一套就收哪一套。
    pathex=[ROOT, VENDOR],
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

# 双重保险：剔除任何误入 datas 的 svg/ 目录、.svg 源文件与 .miora 画布元数据。
# assets/icons 是整个目录拷进去的，落在里面的设计工具元数据（.miora，内容是
# wb-media: / miora-canvas 之类）不该进发行包——它既不是运行期资产，也不在仓库里。
a.datas = [
    item for item in a.datas
    if not str(item[0]).lower().endswith(('.svg', '.miora'))
    and 'svg' not in str(item[0]).replace('\\', '/').lower().split('/')
]

pyz = PYZ(a.pure, a.zipped_data, cipher=None)


def _write_version_resource():
    """按根目录 VERSION 生成 exe 的版本资源文件。

    版本号唯一源是根目录 VERSION（见 AGENTS.md）。以前这里指向一份手写的
    build/version_info.txt，版本号在两处各写一遍，漏改一边就打出版本号对不上的包。
    现在每次构建按 VERSION 现生成，不留第二处硬编码。
    """
    ver_path = os.path.join(ROOT, 'VERSION')
    with open(ver_path, 'r', encoding='utf-8') as fh:
        raw = fh.read().strip()
    if not raw:
        raise SystemExit('VERSION 文件为空：%s' % ver_path)
    nums = [int(x) for x in raw.split('.')]
    while len(nums) < 4:
        nums.append(0)
    quad = tuple(nums[:4])
    out_dir = os.path.join(SPECPATH, 'pyi')
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, 'version_info.generated.txt')
    with open(out_path, 'w', encoding='utf-8') as fh:
        fh.write(
            "VSVersionInfo(\n"
            "  ffi=FixedFileInfo(\n"
            "    filevers=%r,\n"
            "    prodvers=%r,\n"
            "    mask=0x3f,\n"
            "    flags=0x0,\n"
            "    OS=0x40004,\n"
            "    fileType=0x1,\n"
            "    subtype=0x0,\n"
            "    date=(0, 0)\n"
            "  ),\n"
            "  kids=[\n"
            "    StringFileInfo([\n"
            "      StringTable(\n"
            "        u'080404b0',\n"
            "        [StringStruct(u'CompanyName', u''),\n"
            "         StringStruct(u'FileDescription', u'ToolsN - 本地工具箱（检索 / 外观 / 批量改名）'),\n"
            "         StringStruct(u'FileVersion', u'%s'),\n"
            "         StringStruct(u'InternalName', u'ToolsN'),\n"
            "         StringStruct(u'LegalCopyright', u''),\n"
            "         StringStruct(u'OriginalFilename', u'ToolsN.exe'),\n"
            "         StringStruct(u'ProductName', u'ToolsN'),\n"
            "         StringStruct(u'ProductVersion', u'%s')])\n"
            "    ]),\n"
            "    VarFileInfo([VarStruct(u'Translation', [2052, 1200])])\n"
            "  ]\n"
            ")\n" % (quad, quad, raw, raw))
    return out_path


exe_kwargs = {}
if IS_WIN:
    exe_kwargs['version'] = _write_version_resource()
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
    name='ToolsN',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=UPX_ON,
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
    upx=UPX_ON,
    upx_exclude=[],
    name='ToolsN',
)

if IS_MAC:
    app = BUNDLE(
        coll,
        name='ToolsN.app',
        icon=exe_kwargs.get('icon'),
        bundle_identifier='io.toolsn.app',
    )
