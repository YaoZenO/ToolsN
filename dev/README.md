# 开发期验证工具

| 文件 | 用途 |
| --- | --- |
| `test_search.py` | 索引与检索回归：仅子目录、多层嵌套、文件/文件夹同名关键词、幂等与失效清理、旧库升级等 11 个场景，不启动界面 |
| `shot_qt.py` | 在任意平台上渲染界面并截图（Qt 离屏，`QWidget.grab()`），不需要桌面会话 |
| `build_icons.py` | 把 `assets/svg` 的界面图标按白名单栅格化成所需尺寸 PNG（Edge 无头模式） |
| `build_app_icons.py` | 把品牌资产栅格化：图标浅色 / 深色两套各尺寸 PNG、侧栏签名、横排商标，以及 `appicon-light.ico` / `appicon-dark.ico` / `build/app.ico`。签名 PNG（`wordmark-*.png`）由 `toolsn/ui/icons.py` 的 `wordmark_pixmap()` 加载，显示在侧栏左上角 |
| `design-preview.html` | 视觉方向预览页（浏览器打开，纯设计稿，不参与构建） |

## 品牌资产

| 源文件（`assets/svg/`） | 成品 | 说明 |
| --- | --- | --- |
| `toolsn-icon-{light,dark}.svg` | `assets/icons/appicon-{light,dark}_<size>.png`、`appicon-*.ico`、`build/app.ico` | 图标：纸带折叠的 `TN` 单体——T 的横笔与竖笔分属前后两个折面，N 的斜带与右竖笔是同一张纸的两个折面，斜带下沿与 T 竖笔的斜切严丝合缝 |
| `toolsn-logo-{light,dark}.svg` | `assets/icons/logo-{light,dark}.png`（720 宽） | 横排商标：图标 + `ToolsN` 字标（字标末位 N 着品牌蓝） |
| `toolsn-signature.svg` | `assets/icons/wordmark-{light,dark}.png`（332 宽） | 侧栏手写签名 |

- 品牌蓝分两档（深折面 / 亮折面）：浅色 `#2D56CA` / `#4971E2`，深色 `#5B80EB` / `#8CAAFF`。签名浅色统一到 `#2D56CA`、深色 `#7EA0FF`。UI 强调色（`toolsn/ui/theme.py` 的 `accent` 系列）浅色同步为 `#2D56CA` / `#476CD9` / `#2244A5` / `#EAEEFA` / `#E5EAF7`，深色未动。
- 浅色那套是按饱和度 ×0.85 降出来的（原 `#1F4FD8` / `#3B6BF0`）。降饱和必须整体按比例做：单独调一枚会让折叠两档的明暗对比（实测 1.44）走形。
- 字形来源：签名 = Pacifico，商标字标 = Space Grotesk 700，均为 Google Fonts 的 OFL 字体，由 `fontTools` 导出真实轮廓写入 SVG（不随包分发字体文件）。两份 OFL 许可证文本存放在 `assets/fonts-licenses/`。
- 改 SVG 后重跑 `python dev/build_app_icons.py` 即可重出全部 PNG / ICO；该脚本只依赖标准库 + 本机 Edge 无头模式。

界面与系统外观的回归已经并入 `tests/test_qt_ui.py`（第 9 段外观页、第 10 段忙碌态与最小尺寸），旧的 `verify_ui.py`、`verify_system_theme.py`、`shot_win.py`、`test_corners.py` 已随 Tk 架构一起删除。

## 跑法

所有回归脚本都通过 `Path(__file__)` 定位仓库，并自带临时索引库（退出时自动清理），**不需要提前建索引，也不会碰真实索引库与设置**。

```bash
# 索引与检索回归（30 秒内跑完）
python dev/test_search.py
.buildenv38/Scripts/python.exe dev/test_search.py   # 确认 Python 3.8 语法与运行兼容

# 界面回归与性能门槛（Qt，不占桌面）
python tests/test_qt_ui.py
.buildenv38/Scripts/python.exe tests/test_qt_ui.py  # PyQt5 绑定下再跑一遍
```

`tests/` 下四个文件都是自绘 harness 的独立脚本，直接当脚本运行即可（目录里没有 `__init__.py`，用 `unittest discover` 会报 `Start directory is not importable`）：

| 文件 | 覆盖 |
| --- | --- |
| `test_core_properties.py` | 历史 Bug 回归、架构红线、离线依赖加载、样本解析、ICO 帧 BGRA 校验、分词器属性测试 |
| `test_rename_props.py` | 批量重命名引擎：永不覆盖原文件、环互换、仅大小写改名、撤销严格还原、FAT32 容差、平台约束、新旧临时名前缀兼容 |
| `test_rename_select.py` | 勾选与扩展名筛选：随机操作序列、全选/反选不变量、重扫后状态持久、端到端未勾选零改动 |
| `test_qt_ui.py` | Qt 界面回归、架构红线、性能门槛断言（切页 / 换肤 / 万级渲染） |

## 截图

```bash
python dev/shot_qt.py 输出目录                    # 默认 1180×720
python dev/shot_qt.py 输出目录 --size 1280x800
```

窗口用原生标题栏，标题栏由系统绘制、不在 `grab()` 范围内——**要验标题栏只能上真机肉眼看**。Linux / macOS 排版核对走 GitHub Actions 的 `screenshots.yml`（`QT_QPA_PLATFORM=offscreen`）。

## 注意

- 图标是预渲染 PNG + 运行时 `CompositionMode_SourceIn` 重染（`toolsn/ui/icons.py`），看起来有色块时先查传入的主题色是否与下方实际背景一致。
- 非 Windows 环境下 `system_theme_available()` 会返回 False，`test_qt_ui.py` 通过打桩覆盖这一分支。
- 换肤**禁止**用 `app.setStyleSheet()` 或逐控件 `setPalette`，两者都会触发全树样式重算；原因和实测数字见 [NOTES.md](NOTES.md)。
