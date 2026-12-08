# YaoKit V2 统一演进与重构方案

> 本文档综合审阅了 [IMPROVEMENT_PLAN.md](file:///d:/02_Projects/D0202_Personal/YaoKit/docs/brand/IMPROVEMENT_PLAN.md) 与 [批量重命名-需求与实现方案-20261205.md](file:///d:/02_Projects/D0202_Personal/YaoKit/docs/批量重命名-需求与实现方案-20261205.md)，**取其精华、去其糟粕**，并结合多端刚需（Win7 32 位 / 银河麒麟 / Win10-11 / macOS）与四项硬工程原则，形成 YaoKit 下一阶段的唯一实施蓝图。

---

## 一、先澄清概念：`yaokit/core/` 是什么？

一句话概括：**`yaokit/core/` = 纯业务大脑，完全不碰任何图形界面（严禁 `import tkinter` / `PyQt5` / `PySide6`）。**

里面只放 4 类纯逻辑模块：
- `extractors.py`：读取 `.pdf` / `.docx` / `.xlsx` / `.pptx` / `.doc` / `.xls` / `.ppt` / `.wps` / 纯文本；
- `store.py`：SQLite 建库、中文 bigram 倒排索引、关键词检索与增量更新；
- `system_theme.py`：读写 Windows 注册表 / macOS `AppleInterfaceStyle`；
- `rename.py` + `rename_platform.py`：批量重命名的模板解析、冲突预检、拓扑/环排序、JSONL 撤销日志与执行引擎。

**核心价值**：以后不管界面是从 Tkinter 换成 Qt，还是将来再换任何框架，或者只跑命令行 / 自动化测试，**`core/` 一行代码都不用改**。

---

## 二、既有两份方案的「取精华、去糟粕」

| 来源文档 | 保留的精华 | 剔除的糟粕 / 过时假设 |
| --- | --- | --- |
| [IMPROVEMENT_PLAN.md](file:///d:/02_Projects/D0202_Personal/YaoKit/docs/brand/IMPROVEMENT_PLAN.md) | 1. 四平台验证矩阵（Win7 SP1 32 位 / Win10-11 / Linux 麒麟 / macOS 双架构）<br>2. 严格发布门槛（Win7 必附当次真机/虚拟机验收，禁止拿历史测试替代）<br>3. 首次使用引导与「纯本地、不删原文件」信任文案<br>4. 键盘操作与高 DPI 自适应要求 | 1. 阶段 0 品牌改名（已完成）<br>2. 基于 Tkinter `Canvas` 修补小结果集留白与旧版外观缩略图的局部假设（迁 Qt 后由原生布局与 QSS 一步解决） |
| [批量重命名-需求与实现方案-20261205.md](file:///d:/02_Projects/D0202_Personal/YaoKit/docs/批量重命名-需求与实现方案-20261205.md) | 1. 安全底线：就地改名、默认保留扩展名、不提供覆盖、`begin` 先 `fsync` 再 `rename`、30 天/200 MB JSONL 撤销日志、FAT32 2 秒 mtime 容差<br>2. 完整规则与边界：固定 6 段管线、`V-01..V-09` 校验码、`C-01..C-09` 冲突码、拓扑排序 + 环/仅大小写中转 `.yaokit.<rand>.tmp`<br>3. `Store.update_paths` 同批更新索引，不动 `SCHEMA_VERSION`<br>4. 平台差异独立封装（Win 保留名/260 路径、macOS NFD→NFC 与 `st_birthtime`、Linux 回退 `st_mtime`） | 1. 往 6,000+ 行 `file-search/ftsearch.py` 继续塞 `_build_rename_page` 的寄生架构<br>2. 复用 Tk `RoundPanel`/`ttk.Treeview`/`ThinProgress` 并在 2,000 行强行截断预览的妥协（迁 Qt 后改用 `QTableView` + 虚拟化 `QAbstractTableModel`，万级预览 60fps 无需截断） |

---

## 三、多端统一架构与仓库目录规范

### 3.1 架构选型：Python Core + Qt（`PyQt5` / `PySide6` 兼容层）

- **一套源码通吃四端**：业务层与 UI 层 100% 共用同一份 Python 代码，仅在底层 Qt 绑定按平台打包分流：
  - **Win7 SP1 32 位 / 银河麒麟 V10 / UOS**：Python 3.8.10 + **PyQt5 5.15**（GPL-3.0 与本项目完全兼容；麒麟 UKUI 本身基于 Qt5）
  - **Win10/11 64 位 / macOS（arm64 & x64）**：Python 3.11/3.12 + **PySide6**
- **彻底根治卡顿与标题栏不同步**：
  - 使用 Qt 原生双缓冲合成 + QSS 样式表换肤，换深浅色与切页不再销毁重建控件树；
  - 采用**自绘无边框标题栏**（窗口最顶部一行即 Qt 组件），深浅色切换时标题栏与内容区 **100% 同一帧同步变色**。

### 3.2 重构后的目标目录结构

```text
YaoKit/
├─ AGENTS.md                  # 面向所有人类与 AI Agent 的仓库铁律（见第四章）
├─ VERSION                    # 唯一版本号源
├─ README.md                  # 项目总览
├─ yaokit/                    # 主源码包（取代 6,750 行单文件）
│  ├─ __init__.py
│  ├─ paths.py                # 数据目录、打包态探测、旧目录迁移
│  ├─ cli.py                  # CLI / doctor / selftest 入口
│  ├─ core/                   # 【红线：严禁 import 任何 GUI 库】
│  │  ├─ extractors.py        # 文档解析（PDF/OOXML/OLE2/WPS/文本）
│  │  ├─ store.py             # SQLite + bigram 倒排索引与检索
│  │  ├─ system_theme.py      # Windows / macOS 系统深浅色切换
│  │  ├─ rename.py            # 批量重命名核心引擎与 JSONL 撤销日志
│  │  └─ rename_platform.py   # 跨平台文件名约束与时间属性
│  ├─ ui/                     # Qt 公共层
│  │  ├─ qt.py                # PyQt5 / PySide6 统一兼容垫片
│  │  ├─ theme.py             # 浅色/深色色板与 QSS 生成器
│  │  ├─ titlebar.py          # 自绘无边框标题栏（与内容同帧换色）
│  │  ├─ widgets.py           # 侧边栏、卡片、分段开关等通用控件
│  │  └─ window.py            # 主窗口外壳与页面路由
│  └─ pages/                  # 【一个工具一个文件】
│     ├─ search.py            # 文件检索页
│     ├─ appearance.py        # 系统外观页
│     ├─ settings.py          # 设置页
│     └─ rename.py            # 批量改名页
├─ assets/                    # 运行期资源（icons/ 成品，svg/ 源文件；打包排除 svg/）
├─ vendor/                    # 纯 Python 离线依赖（pypdf/olefile/xlrd，只留源码+LICENSE）
├─ scripts/                   # 独立启动器（.vbs/.sh）与原 theme-switcher 独立脚本
├─ tests/                     # 全部自动化测试与属性测试（核心测试 + 历史 Bug 回归 + UI 测试）
├─ dev/                       # 纯开发工具（图标栅格化、真机截图）
├─ build/                     # PyInstaller spec、app.ico、version_info.txt
├─ install/                   # 合并后的 Inno Setup 脚本 + 绿色包打包校验脚本
└─ docs/                      # 所有文档统一收口（用户说明、ADR、演进方案、截图）
```

---

## 四、协作铁律（将写入根目录 `AGENTS.md`）

以下四项核心要求与工程规范将作为**强制协作守则**写入 `AGENTS.md`，所有后续 Agent 必须遵守：

### 守则 1：性能极致化原则（目标 100× 拆解与物理边界）
- **UI 交互层（真正冲刺 50–100×）**：
  - 换深浅色：从当前 Tk 的 ~500–800 ms → Qt QSS 原地换肤 **≤ 15 ms**（约 **50×**）；
  - 切页：从旧版 395 ms → Qt `QStackedWidget` **≤ 5 ms**（约 **80×**）；
  - 万级列表渲染（检索结果 / 批量重命名预览）：从 Tk 逐行绘制数秒 → Qt `QTableView` 虚拟化模型 **≤ 10 ms**（**100×+**）。
- **核心引擎层（按物理上限压榨）**：
  - 检索查询：连接复用 + 预编译语句 + SQLite WAL/内存缓存优化，高频查询压至 **≤ 5 ms**；
  - 批量建索引：跳过未变文件 + 批量事务提交 + 可选多进程解析大文档，实测提速 **3–8×**。
- **硬要求**：任何性能优化必须附带优化前后 `benchmark` 实测数据，禁止凭体感宣称提速。

### 守则 2：代码减半原则（删掉 ≥ 50% 代码且零功能退化）
- **精确代码账本**：
  - 现状：[file-search/ftsearch.py](file:///d:/02_Projects/D0202_Personal/YaoKit/file-search/ftsearch.py) 共 **~6,750 行**（其中 ~1,300 行为业务核心，~3,500+ 行为被迫给 Tk 手写的超椭圆圆角、阴影、PNG/GDI 贴图、自绘按钮/滚动条/Tooltip/分段开关/分帧重建轮子，~1,950 行为页面组装）。
  - 迁 Qt 后目标：`yaokit/core/`（~1,300 行）+ `yaokit/ui/` & `yaokit/pages/`（~1,500–1,800 行，不含新增批量重命名）≈ **2,800–3,100 行**，**净删 ≥ 52% 代码**。
- **单文件红线**：每个 `.py` 文件不超过 **500–600 行**；新增工具必须在 `core/` 和 `pages/` 独立建文件。
- **零破坏底线**：每删一块旧代码，必须先有对应自动化测试覆盖原有功能。

### 守则 3：历史 Bug 全部转为自动化属性测试（永不复发）
从 Git 历史提取所有修过的真实 Bug，全部固化为 `tests/` 下的自动化测试与基于随机种子生成器的**属性测试（Property-Based Tests）**（零外部依赖，Python 3.8 标准库即可运行）：

| 历史 Commit / 场景 | 真实 Bug | 对应的自动化 / 属性测试 |
| --- | --- | --- |
| `0cbd004` | 目录下全是子文件夹时搜不到任何结果 | 属性测试：任意随机深度/分支的纯目录树，任取子目录名必命中且 `kind == "dir"` |
| `0cbd004` | 删除/改名文件后索引残留僵尸条目 | 属性测试：随机增删改文件后重复 `index_folder`，索引集合严格等于磁盘有效集合 |
| `c6bfaac` / `0181cf6` | 打包漏收 `secrets` / `ipaddress` 导致 PDF 静默失效 | 打包自检断言：`doctor` 报告必须含 `pypdf：已加载` 且 `结论：各项检查通过` |
| `f76b334` | 绿色版数据目录不可写时静默崩溃 / windowed 下 `stdout=None` 崩溃 | 单测：只读目录回退探测 + `sys.stdout=None` 下执行 `cli.main()` 不抛异常 |
| `096e9ca` / `02eb3ad` | 最近搜索重复堆叠、清除按钮状态不同步 | 属性测试：任意随机搜索词序列提交后，最近搜索无重复、顺序最新在前、不超上限 |
| `0eed7a8` | 系统主题广播阻塞主线程长达 2 秒 | 性能断言：触发系统主题切换 UI 调用必须在 `< 50 ms` 内返回 |
| `b892470` / `234b4e8` | ICO 像素通道序写成 RGBA 导致红蓝对调 | 单测：解析生成的 `app.ico` DIB 帧，采样验证 BGRA 通道序与预期色值一致 |
| `87785be` / `241d109` | 深色模式下图标不可见 / 平台图标发黑 | UI 断言：浅色/深色模式下各图标与背景色对比度达标 |
| `5328857` / 本轮卡顿 | 切页重影、换主题闪屏/标题栏不同步 | UI 抓帧 + 耗时断言：切页 `< 30 ms`、换主题 `< 60 ms`，标题栏与内容区底色一致 |
| 批量重命名设计 | 大小写改名误判、环互换覆盖、NFD 重名、FAT32 2s 容差、崩溃半完成 | 属性测试：随机生成含环/大小写/中文/冲突的计划，断言**永不覆盖原文件**、**执行后立即撤销严格还原初始文件树** |

### 守则 4：隐含前提审计原则（严格证明或给出反例）
任何设计方案与重大改动，**必须显式列出所有隐含前提，逐条给出证明或反例**，禁止把未经验证的假设当事实。本方案核心隐含前提审计如下：

| # | 隐含前提 | 判定 | 严格证明 / 反例 | 架构对策 |
| --- | --- | --- | --- | --- |
| 1 | 「所有模块都能提速 100 倍」 | **不成立（反例）** | **反例**：解析 20 MB 扫描 PDF 受 `zlib` 解压与磁盘顺序读带宽物理上限限制（约 100–300 MB/s），单核不可能无损提速 100×；冷盘 SQLite 查询受磁盘寻道下限约束。 | 分层定指标：UI 渲染/换肤/万级列表冲 **50–100×**；核心索引/解析靠并发、缓存与增量跳过冲 **3–20×**。 |
| 2 | 「30 行垫片能让 PyQt5 和 PySide6 100% 透明兼容」 | **不成立（反例）** | **反例**：Qt6 移除了 `Qt.AA_EnableHighDpiScaling`；将 `QAction` 从 `QtWidgets` 移至 `QtGui`；强制作用域枚举（`Qt.AlignmentFlag.AlignLeft` vs `Qt.AlignLeft`）；`exec()` 替代 `exec_()`。 | `yaokit/ui/qt.py` 显式桥接上述 4 类差异，并在 CI 里分别跑 PyQt5（Python 3.8）与 PySide6（Python 3.12）双套回归。 |
| 3 | 「Win7 SP1 32 位可以随便装最新版 PyQt5」 | **不成立（反例）** | **反例**：PyQt5 ≥ 5.15.8 部分发行包针对较新 MSVC 运行库构建，在 Win7 32 位存在 DLL 入口缺失风险。 | Win7 32 位构建环境锁定实测通过的 `PyQt5==5.15.4` + Python 3.8.10 win32，且每次发版必过 Win7 虚拟机真机安装验收。 |
| 4 | 「删掉一半代码不会弄坏现有功能」 | **成立（可证明）** | **证明**：现存 6,750 行中 >3,500 行是 Tk 缺失原生能力被迫手写的图形/控件底层（与业务正交）；迁移后用 Qt 原生控件 + QSS 替代，配合全量历史 Bug 属性测试可机械验证功能等价。 | 拆分与迁移分两步走，每一步以 `tests/` 100% 全绿作为合并门禁。 |
| 5 | 「用 `os.path.exists` 就能判断重命名目标是否已存在」 | **不成立（反例）** | **反例**：Windows NTFS / macOS APFS 默认大小写不敏感，`abc.txt → ABC.txt` 时 `os.path.exists("ABC.txt")` 返回 `True`，会把合法的大小写改名误判成目标已存在。 | 父目录单次 `os.listdir` 建原始串集合做精确比对，结合 `normcase(nfc(path))` 区分 C-02 与 C-03。 |
| 6 | 「三平台 `os.stat().st_ctime` 都是文件创建时间」 | **不成立（反例）** | **反例**：Linux 下 `st_ctime` 是 inode 元数据变更时间（`chmod`/`chown` 都会改它），Python 3.8 无 `st_birthtime`。 | 平台层分流：Windows 用 `st_ctime`，macOS 用 `st_birthtime`，Linux 自动回退 `st_mtime` 并在界面显式提示。 |
| 7 | 「批量重命名用多线程并发 `os.rename` 会更快」 | **不成立（反例）** | **反例**：同目录 `A→B` 与 `B→C` 并发执行会产生竞态导致 `FileExistsError` 甚至破坏环中转顺序。 | 同一目录严格按拓扑序单线程执行；仅只读的文档正文解析阶段允许并发。 |
| 8 | 「批量重命名可以在 SQLite `docs` 表加列存撤销记录」 | **不成立（反例）** | **反例**：修改表结构会触发 `_migrate_if_needed` 清库，迫使所有老用户全量重建索引。 | 不动 `SCHEMA_VERSION` 与表结构；撤销记录独立追加写入 `data/rename/*.jsonl`。 |

### 守则 5：其他通用 Agent 守则（一并写入 `AGENTS.md`）
- **Python 3.8 语法红线**：禁用 3.9+ 语法，改完必须用 Python 3.8 跑 `py_compile`。
- **目录与 Git 卫生红线**：严禁提交个人 Agent 目录（`.workbuddy/` 等）、构建产物、未在白名单登记的批量图标。
- **视觉与回归门禁**：改 UI 必须实测抓帧 + 跑完自动化回归后才能交付。

---

## 五、四阶段推进路线（按你确认的顺序）

```mermaid
flowchart LR
    S0["Stage 0<br/>里程碑存档 + 开新分支"] --> S1["Stage 1<br/>立 AGENTS.md + 目录重构<br/>+ 拆出 yaokit/core/ + 属性测试"]
    S1 --> S2["Stage 2<br/>UI 层迁至 Qt (PyQt5/PySide6)<br/>代码减半 + 标题栏同帧瞬切"]
    S2 --> S3["Stage 3<br/>在干净 Qt 架构上落地<br/>批量重命名工具页"]
```

### Stage 0：Tkinter 历史里程碑存档（明确标注非可用版）
- 将当前工作区改动整理为一个独立的存档提交（Commit message 明确写明：`chore(milestone): Tkinter 收官存档（非可用发布版，存在深浅色切换卡顿，仅作重构前基线对照）`）。
- 从该节点切出全新重构分支 `refactor/v2-qt`，后续所有重构在分支上分步推进，主分支保持可追溯。

### Stage 1：立规矩 + 重整目录 + 拆出 `yaokit/core/` + 历史 Bug 属性测试
- 落地根目录 `AGENTS.md`（写入上述全部 5 条铁律）与 `docs/ARCHITECTURE.md`（ADR）。
- 重整仓库目录结构（`yaokit/`、`assets/`、`vendor/`、`scripts/`、`tests/`、`docs/`），保留 `file-search/ftsearch.py` 薄入口保证旧脚本不断。
- 把 `extractors.py`、`store.py`、`system_theme.py`、`paths.py`、`cli.py` 从 6,750 行单文件中彻底拆出，确保 `core/` 零 GUI 依赖。
- 建立 `tests/` 自动化属性测试集，把表格里全部历史 Bug 覆盖绿灯，并补齐核心检索/索引的 benchmark 基线脚本。

### Stage 2：UI 层迁移至 Qt（PyQt5 / PySide6 兼容层）
- 实现 `yaokit/ui/qt.py` 兼容垫片 + `titlebar.py` 自绘无边框标题栏 + `theme.py` QSS 换肤。
- 依次迁出 `window.py`、`pages/search.py`、`pages/appearance.py`、`pages/settings.py`，彻底移除 Tkinter 旧 UI 代码。
- **硬验收门槛**：
  1. 代码量较 6,750 行削减 **≥ 50%**；
  2. 换深浅色实测 **≤ 50 ms**、切页 **≤ 15 ms**、标题栏与内容同帧变色；
  3. 逐帧抓图肉眼验收浅/深色、切页、最小化恢复零闪烁；
  4. PyQt5（Win7 32 位环境 + 麒麟）与 PySide6（Win10/11 + macOS）双绑定回归通过。

### Stage 3：落地「批量重命名」工具页
- 先写 `yaokit/core/rename_platform.py` + `yaokit/core/rename.py` 与 `tests/test_rename_props.py`（属性测试验证永不覆盖 + 执行后撤销严格还原）。
- 再写 `yaokit/pages/rename.py`（Qt `QTableView` 虚拟化模型，万级预览无截断、60fps）。
- 补齐四平台打包验证与文档更新。

---

## 六、待你拍板确认（确认后立即从 Stage 0 开工）

1. **方案文档落盘位置**：确认没问题后，我将把本方案正式保存为仓库内的 `docs/YaoKit-V2-重构与演进方案.md`（并归档旧的两份零散方案），同时创建根目录 `AGENTS.md`。
2. **Stage 0 存档提交**：是否现在就按 Stage 0 把当前工作区打包成带「非可用发布版」标注的里程碑提交，然后切到 `refactor/v2-qt` 分支开始执行 **Stage 1**？
3. **本机 Qt 开发环境**：你的 `.buildenv`（Python 3.12）里我可以安装 `PySide6`，`tools/py38`（Python 3.8）里可以安装 `PyQt5==5.15.4` 来同时验证双绑定兼容——你是否同意在进入 Stage 2 时由我配置这两个本地虚拟环境？
