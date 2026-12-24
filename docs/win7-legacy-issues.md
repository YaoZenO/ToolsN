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
| 无版本资源 | 1 | 读不到 | 读不到 | 未知（后确认无用，已移除） |

14 个 Win11 版 UCRT 即 `ucrtbase.dll` 与全部 `api-ms-win-crt-*-l1-1-0.dll`。
Win10/Win11 的 UCRT 依赖 Win8+ 才有的 API，在 Win7 SP1 上加载即触发 DEP 异常，
表现正是 BEX 与「故障模块 `xxx_unloaded`」。

### 已修复（2026-12-25）

1. **换掉 Win11 版 UCRT**：从微软官方补丁包 KB3118401
   （`Windows6.1-KB3118401-x86.msu`，Update Catalog updateId
   `a4158c36-6ba1-4166-897a-b45095ae550f`）提取 Win7 版 UCRT 替换。
   14 个 DLL 全部通过 Authenticode 校验（签名者 `Microsoft Windows`，状态 `Valid`）。
2. **清单入库**：`build/win7-shims/MANIFEST.json` 记录每个 DLL 的名字、所属家族、
   大小、SHA256、FileVersion 与是否合格。`.gitignore` 放行该清单，DLL 本体仍不入库。
3. **打包时按家族逐个校验版本**：`install/package_portable.py` 的
   `check_win7_shims()` 读 PE 版本资源，不合格的直接中止打包。
4. **Win7 变体关 UPX**：`build/toolsn.spec` 引入 `IS_WIN7`（`TOOLSN_WIN7=1`），
   `EXE` 与 `COLLECT` 的 `upx` 改为受控的 `UPX_ON`。实测产物无 `UPX!` 标记。
5. **移除无用垫片**：`api-ms-win-core-path-l1-1-0.dll`（读不到版本资源）。
   扫描 `dist-win7` 全部 57 个 PE 与 shims 内部，均无任何文件导入它，确认无用。

#### 门禁踩过的坑：两个家族的版本号规则不同

早先的门禁一律要求 `6.1.*`，**这是错的**。UCRT 是「Windows 10 通用 CRT」向后移植到
Win7 的组件，版本号独立于操作系统，永远是 `10.0.x`：

| 家族 | 匹配 | 合格前缀 | 来源 |
| --- | --- | --- | --- |
| `os` | `api-ms-win-core-*.dll` | `6.1.` | Win7 SP1 的 System32（实测 `6.1.7601.17514`） |
| `ucrt` | `ucrtbase.dll`、`api-ms-win-crt-*.dll` | `10.0.10240.`、`10.0.10586.` | KB2999226 / KB3118401 补丁包 |

按 `6.1.*` 一刀切的话，连正版 Win7 UCRT 都会被判不合格。门禁已改为
`expected_prefixes(name)` 按家族返回各自的前缀。

### Win7 包已产出（2026-12-25）

`release/ToolsN-0.3.0-win7-portable.zip`，40.5 MB
SHA256 `44ea292150b4d1f7855c0d30a6dbfec87fbdd636ad07b37f4e8a619d3e0ae114`

- exe 为 x86（32 位），无 `UPX!` 标记，版本资源 `0.3.0`
- 包内 39 个垫片：14 个 UCRT 全为 `10.0.10586.9`，25 个 OS 家族全为 `6.1.7601.17514`
- 328 个条目，非 ASCII 路径 0，`.miora` / `.svg` 0
- 暂存目录与解压后各跑一遍 `doctor` + `selftest`，均通过

### 仍需实机验证

- [ ] **在 Win7 SP1 真机或虚拟机上运行**，确认 BEX 崩溃消失。
      以上全部是静态核对与打包期校验，没有在 Win7 上实际跑过。
- [ ] `Qt5Gui.dll` 依赖 `d3d11.dll` / `dxgi.dll`，Win7 上 Qt5 会回退软件渲染或
      ANGLE/D3D9，这条只有真 Win7 能验。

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
