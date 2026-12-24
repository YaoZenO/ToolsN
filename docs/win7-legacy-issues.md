# Win7 (x86) 遗留问题记录

> 记录日期：2026-12-24；根因定位与修复：2026-12-25
> 故障版本：更名前 YaoKit 0.2.0.0（x86）；当前仓库已更名为 ToolsN（2026-12-22，提交 48c5f6e）。
> 核查对象为更名后的构建脚本与打包配置
> （`build/toolsn.spec`、`build/version_info.txt`、`install/package_portable.py`、
> `install/toolsn.iss`、`.gitignore`）。

## 1. [P0] Win7 SP1 运行/退出崩溃（BEX）

- 弹窗：YaoKit - 本地工具箱（检索 / 外观 / 批量改名）已停止工作
- 事件名称：BEX（32 位 x86）
- 程序版本：0.2.0.0（时间戳 6b296f9e）
- 故障模块：`api-ms-win-core-file-l1-2-0.dll_unloaded`（版本 0.0.0.0，时间戳 4ce7b8ef）
- 目录线索：含 `unicodedata.pyd`、`VCRUNTIME140.dll`（2021/5/3，Python 3.8.10 x86）、`libffi-7.dll`

### 根因（2026-12-25 实测确认）：`build/win7-shims` 混入了 Win11 版 UCRT

原先的结论是「DLL 来源无据可查」。实测后根因是具体的：**40 个 DLL 里有 15 个不是 Win7 SP1 版**。

| 分类 | 数量 | FileVersion | InternalName | 能否在 Win7 SP1 运行 |
| --- | --- | --- | --- | --- |
| Win7 SP1 版 | 25 | `6.1.7601.17514` | `kernel32` | 能 |
| Win11 22H2 版 UCRT | 14 | `10.0.22621.3593` | `ucrtbase.dll` | **不能** |
| 无版本资源 | 1 | 读不到 | 读不到 | 未知 |

14 个 Win11 版 UCRT 即 `ucrtbase.dll` 与全部 `api-ms-win-crt-*-l1-1-0.dll`。
Win10/Win11 的 UCRT 依赖 Win8+ 才有的 API，在 Win7 SP1 上加载即触发 DEP 异常，
表现正是 BEX 与「故障模块 `xxx_unloaded`」。

### 已修复（2026-12-25）

1. **清单入库**：`build/win7-shims/MANIFEST.json` 记录每个 DLL 的名字、大小、SHA256、
   FileVersion 与是否合格。`.gitignore` 放行该清单，DLL 本体仍不入库。
2. **打包时逐个校验版本**：`install/package_portable.py` 的 `check_win7_shims()`
   读 PE 版本资源，`FileVersion` 不以 `6.1.` 开头的直接中止打包。
   实测当前这批 DLL 会被当场拦下并列出全部 15 个不合格项。
   同时校验清单外 DLL、清单缺件、UCRT 系列是否齐全。
3. **Win7 变体关 UPX**：`build/toolsn.spec` 引入 `IS_WIN7`（`TOOLSN_WIN7=1`），
   `EXE` 与 `COLLECT` 的 `upx` 改为受控的 `UPX_ON`，Win7 包不再压缩。

### 仍需实机验证

- [ ] 用 KB2999226 提取的 Win7 版 UCRT 替换掉这 14 个 DLL 后重新打包，
      在 Win7 SP1 实机/虚拟机确认 BEX 消失。
- [ ] 确认 `api-ms-win-core-path-l1-1-0.dll`（无版本资源）的来源；
      该文件不在 Win7 SP1 的 System32 里，需确认是否必要。

## 2. [P1] 发布包中文文件名在 Win7 下乱码

- 现象：解压后出现「浣跨敤璇存槑.txt」（UTF-8 的「使用说明.txt」被按 GBK 误解），
  以及一个 3 字中文名乱码的 .bat 文件。

### 已修复（2026-12-25）

- 包内文件名改为纯 ASCII：`使用说明.txt` → `README.txt`，`诊断.bat` → `doctor.bat`，
  README 正文与 bat 内部引用同步改名。
- `make_zip()` 增加非 ASCII 路径断言：压包前扫一遍，出现非 ASCII 路径直接中止。
  这是机制性防复发，不依赖人工检查。
- 内容编码不变：README 仍以 utf-8-sig（带 BOM）写出，bat 仍为 GBK + `chcp 936`，
  Win7 记事本与 cmd 都能正常读。乱码只发生在文件名层面，不在内容层面。
- `诊断报告.txt` 保持中文名：它是程序运行时在用户机器上生成的，
  不经过 ZIP 解压，不存在乱码问题。

## 3. [P2] 图标与更名一致性

### 核查结论：基本已修复

- `build/app.ico` 共 6 帧：16/32/48/64/128/256，均为 32bpp，尺寸齐全。
- exe 名已是 `ToolsN`；`version_info.txt` 的 FileDescription / ProductName /
  InternalName / OriginalFilename 均为 ToolsN；窗口标题走 `APP_NAME = "ToolsN"`。
- 仓库里残留的 YaoKit 字样都是有意保留的兼容逻辑（旧数据目录迁移、
  `YAOKIT_DATA_DIR` 环境变量、旧临时文件前缀清理），不属于残留问题。
- 注意：已发布的 v0.2.0 发行包仍是旧名 YaoKit.exe，改名只在源码侧生效，
  要等下一次打包发布才落到用户手里。

## 修复顺序与状态

| 级别 | 事项 | 状态 |
| --- | --- | --- |
| P0 | win7-shims 清单入库 + 版本校验 + Win7 关 UPX | 已实现，待实机验证 |
| P1 | 包内文件名改纯 ASCII + 压包前断言 | 已实现 |
| P2 | 下次发布确认 exe 名/版本信息/图标 | 待发布时确认 |
