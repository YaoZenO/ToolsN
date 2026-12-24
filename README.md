# ToolsN

一个纯本地运行、不联网、免安装依赖的桌面工具箱。左侧导航在几个工具之间切换，新工具加一页即可。

当前内置四个页面：**本地全文检索**、**系统外观**、**设置**、**批量改名**。

这个名字换过三次：`FileSearch` → `yytools` → `YaoKit` → `ToolsN`。源码、安装目录、索引库路径、打包与 CI 配置都已统一为 `ToolsN`；**v0.3.0 起发行的包内可执行文件与压缩包文件名都已是 `ToolsN`**，此前发布的 v0.1.0 / v0.1.1 / v0.2.0 仍是旧名。

改名做了三处向后兼容，老用户升级不会丢东西：

- **数据目录**：旧的 `%LOCALAPPDATA%\YaoKit`（以及更早的 `yytools` / `FileSearch`）在首次启动时自动改名为 `ToolsN`，索引库与设置原样保留。
- **环境变量**：`TOOLSN_DATA_DIR` 优先，仍认旧的 `YAOKIT_DATA_DIR`。
- **临时文件**：批量改名用的两阶段中转临时名前缀改为 `.toolsn.`，扫描与清理同时认旧的 `.yaokit.`，上一版崩溃留下的孤儿文件不会被当成你的资料。

## v0.3.0 变化

- **新增「日期文件夹自动校正」**：登记一个根目录后，每次打开 ToolsN 会检查它下面以 8 位日期开头的文件夹（如 `20261224`、`20261224_项目资料`）。里面有了更新的文件，名字里的日期段会自动跟上，后缀原样保留。命令行 `ToolsN.exe datefolders [--dry-run] [根目录...]` 可单独跑。
- **修复索引误删**：目录名含 `_` 或 `%` 时，移除某个索引文件夹会连带删掉名字相近的其它目录的条目。
- **修复多处功能失效**：「清空索引」按钮抛异常、「移除索引」静默无效、索引完成后界面卡在「正在建立索引…」、跨盘符批量改名卡在「正在重命名…」。
- **Win7 崩溃根因定位**：`build/win7-shims` 里混入了 14 个 Win11 版 UCRT DLL，Win7 SP1 无法加载。打包脚本现在逐个校验 DLL 版本，不合格直接中止。
- **发布包文件名改纯 ASCII**：`README.txt` / `doctor.bat`，Win7 自带解压不再出现乱码文件名。

![本地全文检索](docs/screenshots/search-light.png)

| 浅色 / 深色检索页 | 系统外观页 |
| --- | --- |
| ![检索-深色](docs/screenshots/search-dark.png) | ![系统外观](docs/screenshots/appearance-light.png) |

| 设置页（含日期文件夹） | 批量改名页 |
| --- | --- |
| ![设置](docs/screenshots/settings-light.png) | ![批量改名](docs/screenshots/rename-light.png) |

侧栏左上角是手写签名（Pacifico 字形，末位 `N` 着品牌蓝），随浅色 / 深色换图。签名图由 `dev/build_app_icons.py` 从 `assets/svg/toolsn-signature.svg` 栅格化成 `assets/icons/wordmark-{light,dark}.png`，界面侧由 `toolsn/ui/icons.py` 的 `wordmark_pixmap()` 加载并裁掉透明留白；PNG 缺失时回退成纯文字 `ToolsN`。字体与品牌色的来源见 [dev/README.md](dev/README.md)。

## 目录

- [v0.3.0 变化](#v030-变化)
- [平台支持](#平台支持)
- [获取与运行](#获取与运行)
- [工具列表](#工具列表)
- [快速上手](#快速上手)
- [目录结构](#目录结构)
- [开发](#开发)
- [许可](#许可)

## 平台支持

界面基于 Qt，通过一层兼容垫片同时支持 PySide6 与 PyQt5：源码里是 try/except 双路导入，装了哪套用哪套。

| 平台 | 解释器与 Qt 绑定 | 验证状态 |
| --- | --- | --- |
| Windows 10 / 11 64 位 | Python 3.11 / 3.12 + PySide6 | 本机已验证：PySide6 6.12.1 + Python 3.12.14 跑通全部测试；v0.3.0 绿色包已构建，解压后复跑 `doctor` / `selftest` 通过 |
| Windows 7 SP1 32 位 | Python 3.8.10 + PyQt5 5.15.4 | 本机已验证：PyQt5 5.15.4（Qt 5.15.2）+ Python 3.8.10 跑通全部测试；**Win7 包当前打不出来**——`build/win7-shims` 里有 14 个 Win11 版 UCRT DLL，打包脚本会当场拦下（详见 [docs/win7-legacy-issues.md](docs/win7-legacy-issues.md)）；**未在 Win7 真机运行验证** |
| 银河麒麟 V10 / UOS / Ubuntu 20.04+ | Python 3.8+ + PyQt5 或 PySide6 | `build-linux.yml` 工作流已配置（Ubuntu 20.04 容器构建 + xvfb 冒烟 + doctor 校验）；**该工作流尚未在真实 GitHub runner 上跑通，麒麟实机未验证** |
| macOS 10.14+（Intel & Apple Silicon） | Python 3.8+ + PySide6 | `build-macos.yml` 工作流已配置（构建 .app + 冒烟 + doctor + DMG）；**该工作流尚未在真实 GitHub runner 上跑通，未在实机深度验证** |

> 关于 Win7：v0.3.0 定位到 BEX 崩溃的根因是 `build/win7-shims` 混入了 Win11 22H2 版 UCRT（`ucrtbase.dll` 与全部 `api-ms-win-crt-*.dll`，版本 `10.0.22621.3593`），Win7 SP1 加载不了。40 个 DLL 里只有 25 个是 Win7 SP1 版（`6.1.7601.17514`），另有 1 个读不到版本资源。**换掉那 14 个之前，Win7 包的打包会被脚本主动中止**，这是有意的——宁可打不出包，也不发一个在 Win7 上必崩的包。`Qt5Gui.dll` 依赖 `d3d11.dll` / `dxgi.dll` 这类运行时行为只有真 Win7 能验，目前搁置。

三条硬约束贯穿全仓库（见 [AGENTS.md](AGENTS.md)）：

1. 所有代码必须兼容 **Python 3.8.10** 语法（Win7 能装的最后一个大版本）。
2. `toolsn/core/` 是纯业务层，**严禁导入任何 GUI 库**。
3. 界面改动必须实机抓帧验收，性能宣称必须附实测数字。

检索范围：文件名、文件夹名、文件正文三处同时匹配。选中目录后递归遍历所有层级子目录，子文件夹本身也会进索引——只放了子文件夹、没有可读文档的目录，同样能按文件夹名搜到。

已知限制：扫描件 PDF 暂不支持 OCR，只提取文字层。

## 获取与运行

**方式一：下载发行版**

到 [Releases](https://github.com/YaoZenO/ToolsN/releases/latest) 下载。发行版已内置运行环境，不需要另装 Python。

v0.3.0 及之后的包内可执行文件是 `ToolsN.exe`，压缩包名也是 `ToolsN-<版本>-<平台>-portable.zip`。v0.2.0 及更早的包内可执行文件仍叫 `YaoKit.exe` / `WindowsTools.exe`，压缩包文件名也带旧名——功能上与当前源码一致，只是名字没跟上。

**方式二：从源码运行**

```
git clone https://github.com/YaoZenO/ToolsN.git
```

需要 Python 3.8 及以上，另装一套 Qt 绑定：

| 系统 | 命令 |
| --- | --- |
| Windows 10 / 11 | `pip install PySide6` |
| Windows 7 SP1 32 位 | `pip install "PyQt5==5.15.4"` |
| 麒麟 / UOS / Ubuntu | `sudo apt install python3-pyqt5` |

三个解析依赖（pypdf / olefile / xlrd）已放在 `vendor/`，不用 `pip install`。详细步骤见 [docs/安装步骤-Windows.txt](docs/安装步骤-Windows.txt) 与 [docs/安装步骤-麒麟.txt](docs/安装步骤-麒麟.txt)。

## 工具列表

| 页面 | 用途 | 快捷键 | 实现 |
| --- | --- | --- | --- |
| 文件检索 | 按文件名、文件夹名、正文检索（Word / Excel / PPT / PDF / WPS / 纯文本），递归所有子目录 | `Ctrl+1` | `toolsn/pages/search.py` |
| 系统外观 | 切换 Windows / macOS 全局深浅色，带实时迷你预览 | `Ctrl+2` | `toolsn/pages/appearance.py` |
| 设置 | 索引库位置、占用、打开所在文件夹、清空索引；登记日期文件夹根目录 | `Ctrl+3` | `toolsn/pages/settings.py` |
| 批量改名 | 预览后批量重命名，每批落盘可撤销 | `Ctrl+4` | `toolsn/pages/rename.py` |

`Ctrl+F` 回到检索框，`F5` 更新索引，`Esc` 清空搜索。

## 快速上手

### 检索

Windows 双击 `scripts\启动检索.vbs`，Linux 双击 `scripts/启动检索.sh`。

导航栏左下角的太阳 / 月亮只切换**本窗口**的明暗，并且会被记住；它不会去动系统设置。

1. 在文件检索页左栏点「添加文件夹」，选一个目录，程序会立刻建索引（含所有层级子目录）。
2. 以后点「更新索引」，只处理新增和改动过的文件，并清掉已删除的条目。
3. 搜索框输入关键词，回车出结果。文件夹结果双击直接进入该文件夹，文件结果双击打开文件；选中后可预览片段。

命令行用法：

```
python scripts/ftsearch.py index D:\资料 E:\文档
python scripts/ftsearch.py search 论坛
python scripts/ftsearch.py stats
python scripts/ftsearch.py doctor         环境自检，打不开时先跑这个
python scripts/ftsearch.py selftest       界面自检，不显示窗口
```

不带参数直接运行等于打开图形界面。

索引库位置：便携版在同目录 `data\`，源码运行在 Windows `%LOCALAPPDATA%\ToolsN\index.db`、Linux `~/.local/share/ToolsN/index.db`。从旧版本升级时，旧名字的数据目录会被自动改名到 `ToolsN`，不需要手动搬。

遇到问题可运行环境自检：`scripts\体检.bat`（Linux 用 `体检.sh`），或 `python scripts/ftsearch.py doctor`。

### 系统深浅色

「系统外观」页改**系统的**全局外观（任务栏、开始菜单和已适配的应用会立刻跟着变），本窗口也会一起变色。

只想改本窗口、不动系统：导航栏左下角的太阳 / 月亮，选择会被记住。

不开界面也能切：双击 `scripts\theme-switcher\切换深浅色.vbs`。想要热键，右键 `创建桌面快捷方式.ps1` → 使用 PowerShell 运行，会生成桌面快捷方式并绑定 `Ctrl+Alt+T`。

```
powershell -File scripts\theme-switcher\ThemeSwitch.ps1 -Mode light|dark|status
```

原理：改写 `HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize` 下的 `AppsUseLightTheme` / `SystemUsesLightTheme`，再广播 `WM_SETTINGCHANGE("ImmersiveColorSet")`。Win7 与麒麟没有系统级深色开关，该页只显示一句说明，不出现切换控件。

### 批量改名

流程固定：选文件夹 → 改规则 → 看预览 → 开始重命名 → 随时可撤销。

1. 点「选择文件夹」，程序递归扫描（「递归子目录」默认开，「含隐藏文件」默认关）。
2. 左侧规则按固定顺序执行，界面上从上到下就是这个顺序：命名模板 → 查找与替换 → 序号 → 大小写 → 冲突处理。
3. 右侧预览逐行对照原名与新名，第一列是勾选框；预览上方有全选 / 反选 / 清空，右边的扩展名胶囊可以只保留某几类文件，「只看问题项」只留冲突、非法与跳过。
4. 「开始重命名」只处理勾选中的行；超过 100 项或存在冲突、非法项时先弹确认框，执行中可以取消。
5. 撤销有两个入口：「撤销上一批」与「历史批次」。撤销按日志逐项还原，被外部改过的文件会跳过而不是覆盖。

安全底线：就地改名，不移动不复制；默认只改主名、扩展名自动保留；不提供覆盖同名；每一项先落盘日志再改名，日志写不进去就拒绝执行。

本期不做：文件夹改名、EXIF 拍摄时间、规则预设、导出失败清单、规则链自由排序。完整方案见 [docs/批量重命名-需求与实现方案-20261205.md](docs/批量重命名-需求与实现方案-20261205.md)。

### 日期文件夹自动校正

靠日期命名的文件夹（`20261224`、`20261224_项目资料`）在往里加了新文件或改过旧文件之后，名字里的日期就过期了。这个功能让文件夹自己跟上：**每次打开 ToolsN 时校正一次，不常驻后台。**

1. 在「设置」页的「日期文件夹」卡片里点「添加根目录」，登记一个根目录。只扫根目录的直接下层，嵌套的日期文件夹需要单独登记内层根目录。
2. 之后每次启动，程序检查这些根目录下名字以 8 位真实日期开头的文件夹，按内部文件（递归含子目录）的最新修改时间校正日期段。

规则：

- 只改日期段，后缀原样保留；非日期开头、非法日期（`20261340` 这类）一律不碰。
- 只按天比较，同一天内反复修改不触发改名。
- 只在内容日期**晚于**名字日期时才改，不回退——预先建好的未来日期文件夹不受影响。
- 空文件夹跳过；隐藏文件与符号链接不参与计算。
- 目标名已存在、或文件夹里有文件被占用改不动时，跳过并留待下次启动再试，**绝不覆盖**。
- 改名后自动同步检索索引里的路径。

命令行单独跑：

```
ToolsN.exe datefolders                      用设置页登记的根目录
ToolsN.exe datefolders --dry-run            只列出会改哪些，不实际改名
ToolsN.exe datefolders D:\资料 E:\文档       临时指定根目录
```

## 目录结构

```
ToolsN/
├─ toolsn/                   主程序包
│  ├─ app.py                 Qt 图形界面入口
│  ├─ cli.py                 命令行入口（index / search / stats / reset / doctor / selftest / datefolders）
│  ├─ paths.py               路径、版本号、数据目录探测、离线依赖定位
│  ├─ core/                  纯核心业务（零 GUI 依赖）
│  │  ├─ extractors.py       正文提取（doc/xls/ppt/wps/pdf/docx/xlsx/pptx/纯文本）
│  │  ├─ store.py            SQLite 索引库与检索
│  │  ├─ store_helpers.py    Store 的模块级纯函数（LIKE 转义、摘要切片、系统打开方式）
│  │  ├─ date_folders.py     日期文件夹自动校正
│  │  ├─ system_theme.py     系统全局深浅色
│  │  ├─ rename.py           批量重命名规则、扫描、计划、执行
│  │  ├─ rename_journal.py   JSONL 撤销日志与批次还原
│  │  ├─ rename_platform.py  跨平台文件操作与约束
│  │  └─ rename_select.py    勾选与扩展名筛选（纯逻辑，可属性测试）
│  ├─ ui/                    公共 UI 框架层（Qt 兼容垫片、主题、控件、原生标题栏同步）
│  │  └─ icons.py            预渲染图标着色缓存与侧栏签名加载
│  └─ pages/                 各工具独立页面（一个工具一个文件）
├─ vendor/                   纯 Python 离线依赖（pypdf / olefile / xlrd / typing_extensions）
├─ assets/                   运行期图标资产（icons/ 成品、svg/ 源文件）
├─ scripts/                  启动器、体检脚本、ftsearch 兼容入口、theme-switcher
├─ tests/                    自动化测试与 samples/ 示例文件
├─ dev/                      开发工具脚本（图标生成、离屏抓图、性能基准）
├─ docs/                     全部文档
├─ build/ & install/         PyInstaller spec、Win7 DLL 版本清单、Inno Setup 与绿色包校验脚本
└─ .github/workflows/        CI：Linux / macOS 构建、UI 回归、截图
```

构建产物（`dist/`、`dist-win7/`、`_dist/`、`release/`）与本地构建工具（`tools/`）不入库。

## 开发

**跑测试**（全部自绘 harness，直接当脚本运行，不依赖 pytest）：

```
python tests/test_core_properties.py      # 历史 Bug 回归与核心属性测试
python tests/test_rename_props.py         # 批量重命名引擎属性测试
python tests/test_rename_select.py        # 勾选与扩展名筛选属性测试
python tests/test_date_folders.py         # 日期文件夹自动校正属性测试
python tests/test_qt_ui.py                # Qt 界面回归、架构红线、性能门槛
python dev/test_search.py                 # 索引与检索场景回归
```

每个文件都可以换解释器跑，用 `.buildenv38/Scripts/python.exe`（3.8 + PyQt5）与 `.buildenv/Scripts/python.exe`（3.12 + PySide6）各跑一遍就是双绑定验证。

**性能门槛**（`tests/test_qt_ui.py` 内断言，本机实测；渲染类断言一律要求被测页面真实可见，单次采样一律取中位数）：

| 指标 | 门槛 | 本机实测（2026-12-25） |
| --- | --- | --- |
| 热切页（20 次中位数） | ≤ 15 ms | 6.4–7.8 ms |
| 浅/深色切换（含标题栏同步，6 次中位数） | ≤ 25 ms | 11.6–15.7 ms |
| 万级检索结果渲染（5 次中位数） | ≤ 15 ms | 8.1–12.5 ms |
| 万级改名预览渲染（5 次中位数） | ≤ 15 ms | 8.6–13.7 ms |
| 批量改名页换肤（6 次中位数） | ≤ 25 ms | 17.7–23.7 ms |

这些门槛是卡着本机调的，**机器有负载时会被判超标**：本轮 7 次采样里 6 次通过，失败那两次是改名页换肤 34.8 ms（门槛 25）与万级预览渲染 20.0 ms（门槛 20）。跑性能断言前先等构建和打包结束，否则会拿到假红。

换肤不重写 `app.styleSheet()`——Qt 重解析全树 CSS 要 40–85 ms，会让标题栏和内容区跨帧脱节。颜色在 `paintEvent` 里按全局模式 O(1) 读取。

万级列表另有两条硬要求：视图要声明等高（`setUniformItemSizes` + `setGridSize`），否则 Qt 为算滚动条范围会逐行回调 Python 委托，实测 61.6 ms；断言前必须确认页面在屏上，否则隐藏态下测到的是假数字。详见 [dev/NOTES.md](dev/NOTES.md)。

**打 Windows 发行版**：

```
.buildenv/Scripts/python.exe -m PyInstaller --noconfirm --distpath dist --workpath build/pyi build/toolsn.spec
.buildenv/Scripts/python.exe install/package_portable.py --dist dist/ToolsN --variant win10-11
```

Win7 包（需要先装好 Inno Setup 6，`tools/innosetup/ISCC.exe` 当前不在仓库里，要自行下载放到该路径）：

```
TOOLSN_WIN7=1 .buildenv38/Scripts/python.exe -m PyInstaller --noconfirm --distpath dist-win7 --workpath build/pyi38 build/toolsn.spec
.buildenv38/Scripts/python.exe install/package_portable.py --dist dist-win7/ToolsN --variant win7
tools/innosetup/ISCC.exe /DVariant=win7 install/toolsn.iss
```

`.buildenv38` 是 Python 3.8.10 + PyQt5 5.15.4 + PyInstaller 5.13.2；`.buildenv` 是 Python 3.12.14 + PySide6 6.12.1 + PyInstaller 6.22.3。两者都跑一遍测试就是双绑定验证。

spec 的入口是 `toolsn/cli.py` 而不是 `toolsn/app.py`：`app.py` 只做 `MainWindow().show()`、不解析 argv，打成 windowed exe 后 `ToolsN.exe doctor` 会直接开一个窗口挂到超时，绿色包里的 `doctor.bat` 与打包自检全部失效。

exe 的版本资源由 spec 按根目录 `VERSION` 现生成（写到 `build/pyi/version_info.generated.txt`），不存在第二处版本号硬编码。

打 Win7 包时加环境变量 `TOOLSN_WIN7=1`，spec 会关掉 UPX（UPX 压缩过的 32 位程序在 Win7 SP1 上与 DEP 叠加是 BEX 类崩溃的常见诱因）。

`package_portable.py` 会校验组件（含 Qt 运行库与 `platforms` 插件）、内置使用说明与诊断脚本、跑一遍 `doctor` 与 `selftest`，再把成品 zip 解到临时目录复跑一次；任何一步不过就中止，不会留下半成品包。Win7 变体额外逐个校验 `build/win7-shims` 里每个 DLL 的 PE 版本资源，`FileVersion` 不是 `6.1.*`（Win7 SP1）的直接拒绝入包；包内出现非 ASCII 路径同样中止。

版本号统一由根目录 `VERSION` 文件管理。

更多内容：

- [AGENTS.md](AGENTS.md)：仓库协作铁律（平台约束、目录职责、五项工程守则）
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)：架构说明
- [dev/README.md](dev/README.md)：开发工具的用法
- [dev/NOTES.md](dev/NOTES.md)：设计笔记与踩坑记录

## 许可

本项目以 [GPL-3.0](LICENSE) 发布。

`vendor/` 内置了以下纯 Python 包，均为与 GPL-3.0 兼容的宽松许可证，各自遵循其原许可（许可文件在各自目录内，分发时请保留）：

| 包 | 版本 | 许可证 | 说明 |
| --- | --- | --- | --- |
| pypdf | 3.17.4 | BSD-3-Clause | 3.17 是最后支持 Python 3.8 的版本线 |
| xlrd | 2.0.1 | BSD | 读取 `.xls` |
| olefile | 0.47 | BSD | 解析 OLE2 |
| typing_extensions | 4.12.2 | PSF | pypdf 的依赖 |
