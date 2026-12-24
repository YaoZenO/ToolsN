# Win7 (x86) 遗留问题记录

> 记录日期：2026-12-24
> 故障版本：更名前 YaoKit 0.2.0.0（x86）；当前仓库已更名为 ToolsN（2026-12-22，提交 48c5f6e）。
> 本文只记录问题与核查结论，不含业务代码改动。核查对象为更名后的构建脚本与打包配置
> （`build/toolsn.spec`、`build/version_info.txt`、`install/package_portable.py`、
> `install/toolsn.iss`、`.gitignore`）。

## 1. [P0] Win7 SP1 运行/退出崩溃（BEX）

- 弹窗：YaoKit - 本地工具箱（检索 / 外观 / 批量改名）已停止工作
- 事件名称：BEX（32 位 x86）
- 程序版本：0.2.0.0（时间戳 6b296f9e）
- 故障模块：`api-ms-win-core-file-l1-2-0.dll_unloaded`（版本 0.0.0.0，时间戳 4ce7b8ef）
- 目录线索：含 `unicodedata.pyd`、`VCRUNTIME140.dll`（2021/5/3，Python 3.8.10 x86）、`libffi-7.dll`
- 核查重点：PyInstaller/打包产物中 `ucrtbase.dll`、`api-ms-win-crt-*.dll`、
  `api-ms-win-core-*.dll` 是否缺失、混入 Win10+ 版本或存在提前卸载（`_unloaded`）
  触发 DEP 异常的风险。

### 核查结论（2026-12-24，当前 ToolsN 仓库）：仍未修复 / 无法从仓库确认已修复

- `install/package_portable.py` 的 win7 变体预留了把 `build/win7-shims/*.dll`
  拷进发布包根目录的逻辑，缺目录会直接报错中止；但 `build/win7-shims`
  **不在仓库里**：`.gitignore` 有 `build/*` 规则，只白名单放行了两个 spec、
  `app.ico` 与 `version_info.txt`。也就是说兼容 DLL 只存在于打包机本地，
  仓库层面无法核对里面到底是 Win7 版 UCRT/api-set、还是混入了 Win10+ 版本，
  换一台机器打包会直接失败。
- `build/toolsn.spec` 对 exe 与 COLLECT 都开着 `upx=True` 且 `upx_exclude=[]`，
  没有为 Win7 变体关 UPX。UPX 压缩过的 32 位程序在 Win7 上与 DEP 叠加是
  BEX 类崩溃的常见诱因之一，至少应先排除这一项再定位 `_unloaded`。
- spec 里没有对 `ucrtbase.dll` / `api-ms-win-*.dll` 的显式收集或剔除规则，
  产物里带不带、带哪个版本完全取决于打包机环境，仓库里无据可查。
- 使用说明里已写明 Win7 需预装 KB2533623 与 KB2999226，这一点是对的，
  但属于用户侧前提，不能替代打包侧的运行时一致性。

## 2. [P1] 发布包中文文件名在 Win7 下乱码

- 现象：解压后出现「浣跨敤璇存槑.txt」（UTF-8 的「使用说明.txt」被按 GBK 误解），
  以及一个 3 字中文名乱码的 .bat 文件。
- 核查重点：随包说明与脚本文件名是否已改为纯 ASCII，或 ZIP 打包是否显式写入
  UTF-8 标志位（bit 11），以及 .bat 内部编码是否兼容 Win7。

### 核查结论（2026-12-24，当前 ToolsN 仓库）：仍未修复

- `install/package_portable.py` 仍往包里写中文文件名的 `使用说明.txt` 与
  `诊断.bat`，没有改成纯 ASCII 名。
- ZIP 用 Python `zipfile` 写，非 ASCII 文件名时会自动置 UTF-8 标志位
  （bit 11，本地实测 flag_bits=0x800），所以标志位本身没问题；
  但 Win7 自带解压与不少旧版解压工具不认这个标志位，仍按本地代码页
  （GBK）解文件名，乱码照样出现。只靠标志位解决不了 Win7 用户的问题，
  文件名改纯 ASCII 才是根治。
- .bat 内部编码没问题：`诊断.bat` 以 GBK 写出并带 `chcp 936`；
  仓库内 `scripts/体检.bat` 同样是 GBK + `chcp 936`，Win7 cmd 可直接跑。
  乱码只发生在文件名层面，不在内容层面。
- 说明文件内容以 utf-8-sig（带 BOM）写出，Win7 记事本打开不乱码，这一点已处理。

## 3. [P2] 图标与更名一致性

- 崩溃弹窗标题栏小图标与程序主图标不一致，检查 .ico 是否包含完整多尺寸帧
  （16x16/32x32/48x48/256x256）。
- 核查 exe 名、版本信息（FileDescription / ProductName）、窗口标题中
  是否还有 YaoKit 残留。

### 核查结论（2026-12-24，当前 ToolsN 仓库）：基本已修复

- `build/app.ico` 共 6 帧：16/32/48/64/128/256，均为 32bpp，
  尺寸齐全。标题栏小图标与主图标不一致更可能是旧包图标缓存或旧版 ico
  缺帧所致，当前 ico 本身没问题。
- exe 名已是 `ToolsN`（spec `name='ToolsN'`）；`version_info.txt` 的
  FileDescription / ProductName / InternalName / OriginalFilename 均为 ToolsN；
  窗口标题走 `APP_NAME = "ToolsN"`。
- 仓库里残留的 YaoKit 字样都是有意保留的兼容逻辑（旧数据目录迁移、
  `YAOKIT_DATA_DIR` 环境变量、旧临时文件前缀清理）与 README 的更名说明，
  不属于残留问题。
- 注意：已发布的 v0.2.0 发行包仍是旧名 YaoKit.exe，改名只在源码侧生效，
  要等下一次打包发布才落到用户手里。

## 建议修复顺序

1. **P0 先行**：把 `build/win7-shims` 的 DLL 清单与版本来源写进仓库
   （至少一份清单 + 来源说明，DLL 本体是否入库另议），核对确为 Win7 版
   UCRT/api-set；同时 win7 变体先关 UPX，在 Win7 SP1 实机/虚拟机复现
   崩溃并确认 BEX 是否消失，再决定要不要继续深挖 `_unloaded`。
2. **P1 随手**：发布包内文件名改纯 ASCII（如 `README.txt`、`doctor.bat`），
   说明与诊断脚本内部引用同步改名；这是小改动，能直接消掉 Win7 解压乱码。
3. **P2 收尾**：下次发布时确认新包 exe 名、版本信息、图标均为 ToolsN，
   并在发布说明里写明旧包仍为 YaoKit 名，避免用户混淆。
