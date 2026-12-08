# 开发期验证工具

| 文件 | 用途 |
| --- | --- |
| `test_search.py` | 索引与检索回归：仅子目录、多层嵌套、文件/文件夹同名关键词、幂等与失效清理、旧库升级等 10 个场景，不启动界面 |
| `verify_ui.py` | 界面回归：明暗切换（含分帧重建）、切换持久化、检索、预览、忙碌态、最小尺寸 |
| `verify_system_theme.py` | 系统深浅色开关的回归（无注册表环境用桩代替） |
| `shot_win.py` | 在 Windows 真机上渲染并截图，连标题栏一起抓（BitBlt / PrintWindow，DPI 感知） |
| `test_corners.py` | 直接调 `_rounded_photo` 出放大图，专门看圆角与直线的衔接和描边是否均匀 |
| `build_icons.py` | 把 `file-search/assets/svg` 的界面图标按白名单栅格化成所需尺寸 PNG（Edge 无头模式） |
| `build_app_icons.py` | 把品牌图标渲染成浅色 / 深色两套各尺寸 PNG、侧栏手写签名，以及 `appicon-light.ico` / `appicon-dark.ico` / `build/app.ico` |

## 跑法

所有回归脚本都通过 `Path(__file__)` 定位仓库，并自带临时索引库（退出时自动清理），**不需要提前建索引，也不会碰真实索引库与设置**。

```bash
# 索引与检索回归（30 秒内跑完）
python dev/test_search.py
.buildenv38/Scripts/python.exe dev/test_search.py   # 确认 Python 3.8 语法与运行兼容

# 界面与系统外观回归（不占桌面）
WT_HIDDEN=1 python dev/verify_ui.py
WT_HIDDEN=1 python dev/verify_system_theme.py
```

`WT_HIDDEN=1` 时窗口被设成 `-alpha 0`：几何照算、`winfo_ismapped()` 断言照过，但桌面上看不到窗口。

## Windows 真机截图

```bash
python dev/shot_win.py _shots_test
```

默认离屏渲染（`--onscreen` 可切回前台抓取），窗口固定 1180×720。Linux / macOS 排版核对通过 GitHub Actions 的 `screenshots.yml` 触发。

## 注意

- 换明暗是分帧重建（`_apply_theme` 把界面拆成多段 `after(1)`），所以回归脚本里的 `settle()` 不能只 `update()` 几次，要循环等到 `win._ready`；断言「切换瞬间」时反过来检查 `not win._ready`。
- 图标是自栅格化的贴图（`_icon_photo` / `_asset_icon`），看起来有色块时先查 `under` / `bg` 底色参数是否与下方实际背景一致。
- 非 Windows 环境下 `system_theme_available()` 会返回 False，`verify_system_theme.py` 通过打桩覆盖这一分支。
