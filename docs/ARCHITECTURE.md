# YaoKit 架构决策记录（ADR）

> 记录 YaoKit 的关键架构选型与「为什么这么选」，避免后续开发者或 Agent 在不了解历史踩坑的情况下误改核心约束。

## ADR-001：为什么必须锁定 Python 3.8.10 语法基线
- **背景**：Windows 7 SP1 32 位是刚需目标平台，而 Python 3.8.10 是官方支持 Windows 7 的最后一个版本。
- **决策**：全库代码严格遵循 Python 3.8 语法，构建与 CI 验证均纳入 Python 3.8 `py_compile`。

## ADR-002：为什么自建中文 bigram 倒排，而不是依赖 FTS5 trigram
- **背景**：SQLite FTS5 的 `trigram` 分词器在 SQLite 3.34 才引入，而 Windows 7 Python 3.8.10 内置的 SQLite 是 3.31。
- **决策**：写入索引时由 Python 侧对 CJK 字符拆出 bigram 并写入标准 FTS5 表，任何 SQLite 3.31+ 均可稳定运行。

## ADR-003：为什么 UI 层从 Tkinter 迁移到 Qt（PyQt5 / PySide6 兼容层）
- **背景**：Tkinter 在 Windows 上是无 GPU 加速、无跨子窗口双缓冲的 GDI 软渲染模型。实现现代圆角卡片/阴影/深浅色切换时，被迫手写 3,500+ 行 CPU 逐像素位图与自绘控件，仍无法消除换主题卡顿（~500 ms）以及系统 DWM 标题栏与内容区变色不同步的问题。
- **决策**：
  - 保留 100% Python 核心业务（`yaokit/core/`）；
  - UI 层统一迁移到 Qt，通过 `yaokit/ui/qt.py` 桥接 **PyQt5 5.15（Win7 32 位 / 银河麒麟 V10）** 与 **PySide6（Win10/11 64 位 / macOS arm64 & x64）**；
  - 采用自绘无边框标题栏，确保标题栏与内容区 100% 同帧换色；
  - 许可证完全兼容（本项目与 PyQt5 均为 GPL-3.0）。

## ADR-004：为什么 `yaokit/core/` 严禁导入 GUI 库
- **决策**：`core/` 必须可独立运行于无头服务器、CLI、自动化属性测试与任意 UI 壳之上，彻底杜绝业务逻辑与界面控件耦合。

## ADR-005：为什么批量重命名撤销日志落盘 JSONL 而不改 SQLite 表结构
- **背景**：`Store._migrate_if_needed` 在表结构版本变化时会清空 `docs`/`fts` 触发全量重建索引。
- **决策**：不动 `SCHEMA_VERSION`；撤销记录独立以追加写 JSONL（`data/rename/<batch_id>.jsonl`）落盘，每项 `begin` 先 `fsync` 再执行 `os.rename`，崩溃可恢复，改名后仅执行 `UPDATE docs SET path, name WHERE path`。

## ADR-006：为什么 `vendor/` 离线内置纯 Python 解析库
- **背景**：内网办公机、Windows 7 与银河麒麟环境经常无外网，不能要求用户 `pip install`。
- **决策**：将纯 Python 包（`pypdf 3.17.4`、`xlrd 2.0.1`、`olefile 0.47`、`typing_extensions 4.12.2`）精简文档与 Py2 遗留后内置入库，并在 PyInstaller spec 中加入 `pathex` 与 `hiddenimports=['secrets', 'ipaddress']` 防止 PDF 静默失效。
