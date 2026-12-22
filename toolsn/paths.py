# -*- coding: utf-8 -*-
"""应用路径、版本号、数据目录探测与离线依赖定位（零 GUI 依赖）。"""
import json
import os
import sys
import tempfile
from pathlib import Path

APP_NAME = "ToolsN"
APP_TITLE = u"本地全文检索"
SCHEMA_VERSION = "3"

KIND_FILE = "file"
KIND_DIR = "dir"

IS_WINDOWS = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"

REPO_ROOT = Path(__file__).resolve().parent.parent


def _read_app_version():
    """从仓库根或打包目录的 VERSION 文件读取版本号。

    版本号唯一源是根目录 VERSION（见 AGENTS.md）。读不到时如实报 0.0.0，
    不再兜底某个具体旧版本号——那会让诊断报告谎报版本。
    """
    candidates = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "VERSION")
        candidates.append(Path(sys.executable).resolve().parent / "VERSION")
    candidates.append(REPO_ROOT / "VERSION")
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8").strip()
            if text:
                return text
        except Exception:
            pass
    return "0.0.0"


APP_VERSION = _read_app_version()


def _writable_dir(path):
    """真的往目录里写一个临时文件，比 os.access 可靠。"""
    try:
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        probe = path / (".write-probe-%d" % os.getpid())
        probe.write_bytes(b"ok")
        probe.unlink()
        return True
    except Exception:
        return False


def _default_data_dir():
    """索引库位置：环境变量 TOOLSN_DATA_DIR → 绿色版 data/ → 用户数据目录 → 系统临时目录。

    环境变量同时认旧的 YAOKIT_DATA_DIR（0.2.0 及更早的脚本还在用），
    新名字优先，旧名字只作兜底，避免老脚本静默失效。
    """
    env_override = os.environ.get("TOOLSN_DATA_DIR") or os.environ.get("YAOKIT_DATA_DIR")
    if env_override and _writable_dir(env_override):
        return Path(env_override)
    try:
        exe_dir = Path(sys.executable).resolve().parent
    except Exception:
        exe_dir = REPO_ROOT

    candidates = []
    if getattr(sys, "frozen", False) and (exe_dir / "data").is_dir():
        candidates.append(exe_dir / "data")
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(REPO_ROOT)
    elif IS_MACOS:
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")

    target = Path(base) / APP_NAME
    # 历史名字按「由新到旧」排：改名后老用户的数据目录会被就地改名到 ToolsN，
    # 索引库与设置不丢。目标目录已存在时一律不动，避免覆盖用户当前数据。
    for legacy_name in ("YaoKit", "yytools", "FileSearch"):
        legacy = Path(base) / legacy_name
        if legacy.is_dir() and not target.exists():
            try:
                legacy.rename(target)
            except Exception:
                pass

    candidates.append(target)
    candidates.append(Path(tempfile.gettempdir()) / APP_NAME)

    for candidate in candidates:
        if _writable_dir(candidate):
            return candidate
    return candidates[-1]


def _vendor_root():
    """返回离线纯 Python 依赖目录（优先打包态 _MEIPASS/lib，其次仓库根 vendor/）。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "lib"
    return REPO_ROOT / "vendor"


def _icons_dir():
    """返回运行期图标目录（PNG/ICO）。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "assets" / "icons"
    return REPO_ROOT / "assets" / "icons"


def _exe_dir():
    """诊断报告与崩溃日志的落盘目录：打包态在 exe 同级，源码态在仓库根。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return REPO_ROOT


DATA_DIR = _default_data_dir()
DB_PATH = DATA_DIR / "index.db"
SETTINGS_PATH = DATA_DIR / "settings.json"
ICONS_DIR = _icons_dir()


def human_size(size_bytes):
    """小体积按整数 KB 显示（如 6 KB），MB 保留一位小数（如 113.7 MB）。"""
    try:
        val = float(size_bytes)
    except (TypeError, ValueError):
        val = 0.0
    if val < 1024:
        return "%d B" % int(val)
    if val < 1024 * 1024:
        return "%.0f KB" % (val / 1024.0)
    if val < 1024 * 1024 * 1024:
        return "%.1f MB" % (val / 1048576.0)
    return "%.2f GB" % (val / 1073741824.0)


def load_settings(path=None):
    target = Path(path) if path is not None else SETTINGS_PATH
    try:
        if target.is_file():
            data = json.loads(target.read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


def save_setting(key, value, path=None):
    target = Path(path) if path is not None else SETTINGS_PATH
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        data = load_settings(target)
        data[key] = value
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    except Exception:
        pass
