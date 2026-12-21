# 开发与设计笔记

> 从根目录 README 迁出的实现细节与踩坑记录。工具用法见 [README.md](README.md)，仓库铁律见 [../AGENTS.md](../AGENTS.md)。

## 平台与语法

- 目标解释器 **Python 3.8.10**：Win7 能装的最后一个大版本，因此代码不能用 3.9+ 语法（海象、`dict |`、`match/case`、内置泛型注解 `list[str]`）。每次提交前过一遍 3.8 `py_compile`。
- Qt 走双绑定兼容层 `yaokit/ui/qt.py`：PySide6（Win10/11、macOS）优先，ImportError 时回退 PyQt5（Win7 32 位、银河麒麟）。**两者在 Qt5/Qt6 里的类位置不一样**，兼容层必须显式桥接，漏一个就只在其中一套绑定上炸：
  - `QAction`：Qt5 在 `QtWidgets`，Qt6 在 `QtGui`。
  - `QShortcut`：同上。这条是实测踩出来的——PyQt5 下 `QtGui.QShortcut` 直接 `AttributeError`，主窗口构造失败。
  - `exec()` / `exec_()`：Qt6 才有 `exec`。
  - `QFontDatabase.families()`：Qt5 是实例方法，Qt6 是静态方法，得 try `TypeError`。
  - 作用域枚举：`Qt.AlignmentFlag.AlignLeft`（Qt6）vs `Qt.AlignLeft`（Qt5），统一走 `_enum()`。
  - 自定义角色：`Qt.ItemDataRole.UserRole + 1` 在 Qt6 会 `TypeError`（枚举不支持相加），得先 `int()` 再加，见 `_role_offset()`。
- 中文检索**不依赖** FTS5 trigram（SQLite 3.34 才有，Win7 自带 3.31 没有），而是写入时自建 bigram 倒排，任何 3.31+ 都能跑。
- `vendor/` 里的依赖是 vendored 的纯 Python 包，直接进版本库，目标机器不用联网装包：pypdf 3.17.4（3.17 是最后支持 Python 3.8 的版本线）、xlrd 2.0.1、olefile 0.47、typing_extensions 4.12.2。
- 老格式解析：`.doc` 走 OLE2 piece table，`.ppt` 读 TextCharsAtom / TextBytesAtom，`.xls` 交给 xlrd，`.wps/.et/.dps` 按 OLE2 内部流名路由。

## 换肤：为什么禁止全局 QSS

- `app.setStyleSheet(...)` 会让 Qt 重解析整棵控件树的 CSS，实测 40–85 ms，而且标题栏和内容区会跨帧脱节——用户看到的是「标题栏先变、内容区后变」的半成品。
- 现在的做法：**静态 QSS 只在启动时设一次**（`build_static_qss()`，只管字体和少量结构），深浅色完全靠 `current_palette()` + 各控件 `paintEvent` 里按全局 `_CURRENT_MODE` O(1) 取色。切模式只 `update()`，整窗同步重绘。
- `apply_mode` 里**不要**逐控件 `setPalette`——它会触发样式重算。实测改名页换肤中位数因此从 16.87 ms 涨到 32.34 ms。计数标签改用 `ThemedLabel`（paintEvent 懒同步）后回落。
- 换肤必须紧邻着提交 DWM 标题栏属性和客户区 `repaint()`，才能同帧上屏，零时间差。
- 落盘用 `QTimer` 单次防抖（`_save_timer`），严禁在点击换肤的那一帧里写磁盘。

## Win11 原生标题栏

- 窗口保留**系统原生标题栏**，不自绘假标题栏。DWM 负责染色：`DWMWA_USE_IMMERSIVE_DARK_MODE`（20，Win11 之前用 19）、`DWMWA_CAPTION_COLOR` 35 / `DWMWA_BORDER_COLOR` 34 / `DWMWA_TEXT_COLOR` 36。
- 标题栏图标用 `PostMessageW(WM_SETICON)` 异步换，不阻塞点击帧。
- `winId()` 拿到的就是顶层 HWND（Qt 的 `QMainWindow` 是真窗口），不需要像 Tk 时代那样先 `GetParent`。ctypes 调 `DwmSetWindowAttribute` 仍要显式声明 `argtypes`，否则句柄会被截成 32 位有符号数，大句柄变负数后每个调用都返回 `E_HANDLE` 而静默失败。
- `showEvent` 里要补一次 `singleShot(60, _sync_native_titlebar)`：窗口没合成之前 DWM 可能「返回成功」却在首帧被重置。
- Win10 及更早不认 35/36 属性，退回系统默认色，其余不受影响。

## 列表：万级数据必须虚拟化

- 检索结果与改名预览都用 `QAbstractTableModel` / `QAbstractListModel` + `QStyledItemDelegate`，不建真实控件。
- `setResizeContentsPrecision(0)` 要设上，否则 Qt 为了算列宽会遍历全表。
- 勾选状态改动用**单次** `dataChanged`（`refresh_checks()`）覆盖整列，不要逐行 emit——逐行 emit 在万级下会明显掉帧。

### QListView 的排版开销是 O(n) 次 Python 回调

这条是实测踩出来的，而且**测试一度在测假数据**：

- `QListView` 为了算滚动条范围，会向委托逐行问 `sizeHint()`，还会为每一行回调 `rowCount()`。委托和模型都是 Python 写的，一万行就是上万次跨语言调用。
- 实测（万级检索结果、页面真实可见）：

  | 配置 | 万级渲染 |
  | --- | --- |
  | 什么都不设 | 61.6 ms |
  | `setUniformItemSizes(True)` | 25.1 ms |
  | 再加 `setGridSize(QSize(0, ROW_H))` | 12.3 ms |
  | 再把 `rowCount` 的默认参数改成模块级常量 + 缓存行数 | 8.8 ms |

  `setGridSize` 这一档抓帧与基线**逐像素一致**。
- `setLayoutMode(Batched)` 能跑到 **0.6 ms**——但抓帧发现它压根不排版，**列表是空的**。这个数字是假的，已否决。UI 改动只看耗时不看画面，就会把这种坑当成优化。
- 优化后 `rowCount` 回调从 20,039 次降到 10,039 次。剩下的成本是 Qt C++ 排版本身，实测稳定在 **0.88 µs/行**（1k→50k 行线性），Python 侧已经榨干；再往下降只能靠延迟排版，而那条路会渲染出空列表。

### 测量必须让页面真实可见

`test_qt_ui.py` 早期把「万级检索渲染」测成 0.3 ms 并断言通过，原因是热切页循环停在 `settings` 页——检索页处于隐藏态，`set_rows` 根本不触发排版。改成显式 `show_page("search")` 之后才测到真实成本。

推论：**任何渲染类断言都必须先确认被测控件真的在屏上**。同理，「测试通过」和「功能正常」之间隔着一个可见性前提。

## 批量重命名：安全模型

- 就地改名，不移动不复制；默认只改主名、扩展名自动保留；**不提供覆盖同名**。
- 每一项先 `fsync` 写 JSONL 日志再 `rename`，日志写不进去就整批拒绝执行——宁可不动，也不能动了之后撤不回来。
- 环互换（2-环 / 3-环）、多步链、仅大小写改名统一走 `.yaokit.<rand>.tmp` 中转（`run_cycle_renames`），靠拓扑排序定顺序。
- 撤销前比对 mtime，FAT32 的 2 秒粒度用 `MTIME_TOLERANCE_SEC = 2.0` 容差；被外部改过的文件**跳过而不是覆盖**。
- 日志保留 30 天 / 200 MB（`LOG_MAX_DAYS` / `LOG_MAX_BYTES`），超限自动清理；残留 `.yaokit.*.tmp` 超过 24 小时（`STALE_TMP_AGE_SEC`）按孤儿清理。
- 勾选与扩展名筛选的纯逻辑单独放 `yaokit/core/rename_select.py`（零 GUI、可属性测试）：扩展名白名单决定「可见集合」，勾选状态按**路径**持久，重新扫描后不丢。
- 预览显示全量可见项，执行时按勾选取子集**重建计划**再确认——保证冲突判定和磁盘实际状态一致，而不是拿预览时的旧计划去改磁盘。

## 索引与检索：文件夹也是条目（索引结构 v3）

- 早期 `docs` 表只存文件，`os.walk` 虽然会下到子目录，但只收 `SUPPORTED_EXTS` 里的文件。结果就是：一个「下面全是子文件夹」的目录，索引里一条记录都没有，搜什么都是空的。
  现在 `docs` 增加 `kind`（file/dir）与 `name`（小写名字）两列，**每个子目录本身也写一行**，没有正文、不写 FTS，只参与名字与路径匹配。根目录不写（它已经由 `folders` 表代表）。
- 匹配顺序：名字完全相等 → 名字前缀 → 名字包含 → 父级路径包含 → 正文命中。名字命中的分数永远高于正文命中，所以「搜文件夹名」不会被一堆正文里偶然出现的词挤下去。正文也命中的文件会把占位片段换成真正的上下文摘要。
- 失效清理：扫完一轮会删掉本文件夹下「这次没再见到」的记录。文件被删、改名、目录被搬走之后，结果里不会留着点开报错的僵尸条目。`should_stop` 触发时跳过清理，避免半截扫描误删。
- 跳过目录的判定收紧了：只跳版本库（`.git`/`.svn`/`.hg`/`.bzr`）、系统回收站、`node_modules`、`__pycache__`、`.venv`/`venv` 这些「重新生成得出来、不是用户资料」的地方，以及所有以点开头的隐藏目录。`dist`/`build`/`env` 不再跳过——它们是普通文件夹名，跳过之后就是「明明在那儿却搜不到」。
- 结构升级不删 `folders` 表：目录列表是用户一个个点出来的，丢了要重新点回来。只清 `docs`/`fts` 并写一个 `needs_reindex` 标记，界面启动后问一次要不要重建。

## 打包：便携版为什么会「双击没反应」

发布出去的 zip 至少要过四道关，任何一道没过，用户看到的都是沉默失败：

1. **运行库没跟着 exe 走**。PyInstaller 6 把 exe 之外的东西放进 `_internal/`，用户只把 `YaoKit.exe` 拖出来就必然启动失败。包里附 `使用说明.txt` 明说这件事。
2. **数据目录不可写**。绿色版把库写在 `data/`，解压到 Program Files、只读 U 盘、网络盘时建不了 `index.db`，旧版直接抛 `sqlite3.OperationalError` 然后静默退出（窗口程序没有控制台）。现在 `_default_data_dir()` 真的要往目录里写一个探针文件，写不进去就按 `data/` → 用户数据目录 → 临时目录逐级回退。
3. **启动异常没人看见**。`main()` 整个包了 try/except，异常写 `crash-<时间>.log` 并弹一个说明窗口，至少让用户知道去哪儿找原因。
4. **PDF 组件在打包版里悄悄失效**。`vendor/` 是以 datas 形式塞进包里的，PyInstaller 静态分析看不到 `import pypdf`，于是 pypdf 依赖的标准库 `secrets` 没被收集，运行时 `ModuleNotFoundError: No module named 'secrets'`，`HAS_PDF` 变 False，PDF 正文一条都搜不到而界面毫无提示。修法是 spec 的 `pathex` 里加上 `vendor`（让分析器能 import 到），再把 `secrets` 写进 `hiddenimports`。`doctor` 会把这类失败的原始异常一并打出来。

所以现在不再手工右键压缩：`install/package_portable.py` 会校验组件（含 Qt 运行库与 `platforms` 插件）、内置使用说明与 `诊断.bat`、就地跑 `doctor` 与 `selftest`、清掉试跑产生的索引，压完再把成品 zip 解到临时目录复跑一遍。`doctor` 的报告会落到 exe 同级或数据目录，窗口程序没有控制台也能留证据。

### spec 入口必须是 cli.py，不是 app.py

这条值得单独记，因为它失败得**非常安静**：`yaokit/app.py` 只做 `MainWindow()` + `show()`，完全不解析 argv。把它当 PyInstaller 入口打成 windowed exe 之后，`YaoKit.exe doctor`、`YaoKit.exe selftest`、`YaoKit.exe stats` 全都变成「开一个 GUI 窗口然后挂到天荒地老」——实测三个子命令各超时 25 秒，stdout/stderr 全空。后果是绿色包里的 `诊断.bat` 废掉、`package_portable.py` 的试跑校验永远卡在 300 秒超时。

入口换成 `yaokit/cli.py`（它才是分发器：`doctor` / `selftest` / `gui` / `index` / `search` / `stats` / `reset`）之后，同样的三个命令分别 2.7 s / 1.6 s / 0.8 s 正常返回。

## 性能测量：口径比数字重要

- **冷启动和热切换必须分开测**。早期 `test_qt_ui.py` 把冷启动首帧算进门槛，同一份代码首跑 27.62 ms 失败、重跑 11.96 ms 通过——这不是回归，是没预热。改成：切页分冷（< 200 ms 回归上限）/ 热（< 15 ms 守则门槛）两档；万级渲染前先用 64 条预热。
- **单次采样一律不可信，全部取中位数**。同一段代码连续跑出 9→44 ms 的递增、复测两次又稳定在 8–15 ms；万级改名预览出现过 31.94 ms 的孤立异常值，紧接着三次复测 8.79 / 11.16 / 8.99 ms。现在切页跑 20 次、万级渲染与换肤各跑 5–6 次取中位数，并额外卡一条长尾上限防止真回归被中位数掩盖。
- **被测控件必须真实可见**（见上文 QListView 一节）。
- PyQt5 下冷切页实测 37–102 ms，尝试过隐藏态预热、关闭重绘、离屏 `render()`，**全都无效**；只有真实上屏预热有效，但有闪屏风险。决定不 hack 预热，如实记录在测试注释里。

## CI：作业一直「排队」其实是 runner 标签退役了

- 现象：tag 推上去之后，`build-macos` 的作业状态长时间停在 queued，界面只写「排队中」，没有任何报错；大约 24 小时后变成 cancelled。作业详情里 `runner_name` 是空的——说明从来没有机器接过这一单，不是构建慢。
- 原因：`macos-13` 镜像已于 2025-12-04 退役（GitHub 官方 changelog），`macos-14` 也用不上；用已退役标签的作业不会立刻失败，而是一直等到 24 小时超时被自动取消，看起来就像「卡在队列里排了一天」。
- 处理：矩阵改成 `macos-latest`（arm64）与 `macos-15-intel`（x64），并用 `workflow_dispatch` 在 main 上试跑确认两个作业都能拿到 runner。
- 另一个坑：下载 Actions artifacts 时接口会 302 到 Azure Blob 的签名地址，跟随时若把 `Authorization` 头一起带过去会得到 401。需要一个重定向处理器把该头摘掉。
- Linux 侧 Qt 绑定的版本锁踩过一次实打实的坑：原先锁 `PySide6==6.4.3`，理由是「Python 3.8 对应 Qt 6.4 线」——**这个假设是错的**。在 v0.2.0 tag 上真实报错 `No matching distribution found for PySide6==6.4.3`。查 PyPI 才发现 6.3~6.5 线**全部跳过了 cp38**，cp38 的 manylinux wheel 只有 6.0~6.2.4 与 6.6.0~6.6.3.1。现在锁 `6.2.4`（`manylinux1_x86_64`，glibc 2.5+，任何 pip 都认；`requires_python >=3.6,<3.11`）。没选 6.6.x 是因为它要求 `manylinux_2_28`（PEP 600），容器自带的 pip 20.0.2 不认这个标签，会判成「无可用版本」——所以步骤里先 `pip3 install --upgrade pip`。**教训：锁第三方版本前先查 PyPI 的 wheel 清单，别按「版本线」推。**

## 图标：SVG 交给浏览器栅格化，运行时按主题重染

- `dev/build_icons.py` 用 Edge 无头模式把 `assets/svg/*.svg` 渲染成白色字形 PNG（透明底），存进 `assets/icons/`。比手写路径解析靠谱得多。
- 运行时 `tinted_pixmap()` 加载白字形 PNG，按目标尺寸缩放，再用 `CompositionMode_SourceIn` 用主题色整体重染——所以同一个 PNG 能在浅色、深色、悬停、选中四种状态下都用，不必为每个颜色预渲染一张图。
- 别名表把界面里的图标名映射到资源名；资源缺失时返回空 `QPixmap`，控件照常绘制不崩，换图标不需要改控件代码。
- **ICO 帧的像素顺序必须是 BGRA**：写成 RGBA，Windows 读出来红蓝对调，蓝底变橙底。这一条是拿 LoadImage + DrawIconEx 把两种写法各画一遍、采样像素确认的，别按猜的改。`tests/test_core_properties.py` 里有对应的属性测试。
- 打包时 `assets/svg/` 严禁进发行包：spec 里有一道过滤，把任何 `.svg` 和路径含 `svg` 段的条目从 `a.datas` 里剔掉。

## 目录职责

`yaokit/core/` 零 GUI 依赖、`yaokit/ui/` 只放框架层、`yaokit/pages/` 一个工具一个文件——这条在 `tests/` 里有架构红线测试用 `ast` 扫导入来守，不靠人自觉。单文件原则上不超过 500–600 行，`rename_widgets.py` 逼近红线时拆出了 `rename_inputs.py`。
