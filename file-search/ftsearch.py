# -*- coding: utf-8 -*-
"""file-search/ftsearch.py — 薄兼容入口（Thin Compatibility Shim）。

历史 5,500+ 行 Tkinter 单文件已全面迁移至 yaokit/（Qt 架构 + 纯核心层）。
本文件仅负责向后兼容旧启动脚本（体检.bat / 体检.sh / 启动检索.sh / 启动检索.vbs）
以及既有测试（dev/test_search.py），严禁再往此文件堆砌业务或 UI 代码。
"""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = BASE_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from yaokit.paths import (  # noqa: E402, F401
    APP_NAME,
    APP_TITLE,
    APP_VERSION,
    DATA_DIR,
    DB_PATH,
    ICONS_DIR,
    IS_MACOS,
    IS_WINDOWS,
    KIND_DIR,
    KIND_FILE,
    SCHEMA_VERSION,
    SETTINGS_PATH,
    _default_data_dir,
    _exe_dir,
    _read_app_version,
    _vendor_root,
    _writable_dir,
    human_size,
    load_settings,
    save_setting,
)
from yaokit.core.extractors import (  # noqa: E402, F401
    CJK_PATTERN,
    DOCX_EXTS,
    HAS_OLE,
    HAS_PDF,
    HAS_XLRD,
    LEGACY_EXTS,
    MAX_FILE_SIZE,
    MAX_PDF_PAGES,
    OLE_ERROR,
    PDF_ERROR,
    PDF_EXTS,
    PPTX_EXTS,
    SKIP_DIRS,
    SUPPORTED_EXTS,
    TEXT_EXTS,
    WORD_PATTERN,
    XLSX_EXTS,
    XLRD_ERROR,
    _VENDOR_LIB,
    _cjk_bigrams,
    build_match_expression,
    extract_text,
    is_searchable_dir,
    olefile,
    tokenize,
    xlrd,
)
from yaokit.core.store import (  # noqa: E402, F401
    Store,
    _dir_summary,
    _like_pattern,
    _plain_snippet,
    open_path,
    reveal_path,
)
from yaokit.core.system_theme import (  # noqa: E402, F401
    SYSTEM_THEME_KEY,
    _broadcast_color_change,
    set_system_theme,
    system_theme_available,
    system_theme_is_dark,
)
from yaokit.cli import (  # noqa: E402, F401
    _collect_doctor_report,
    _fts5_available,
    _module_version,
    _os_version,
    doctor,
    main,
    run_cli,
    run_gui,
    selftest,
)

# 兼容旧版私有函数名
_human_size = human_size
_load_settings = load_settings
_save_setting = save_setting


if __name__ == "__main__":
    sys.exit(main())
