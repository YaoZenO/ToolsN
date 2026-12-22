#!/bin/sh
# ============================================================
#  ToolsN —— Linux 图形界面启动器（Qt 架构）
#  适用于：银河麒麟 V10、中标麒麟(NeoKylin)、UOS、Ubuntu、Debian
#  作用与 Windows 版里的「启动检索.vbs」完全相同
# ============================================================

DIR=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$DIR/.." && pwd)
cd "$REPO" || exit 1

PY=""
for candidate in "$REPO/.buildenv/bin/python3" "$REPO/.buildenv38/bin/python3" "$REPO/.venv/bin/python3" "$DIR/.venv/bin/python3" python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
        if "$candidate" -c "import toolsn.ui.qt" >/dev/null 2>&1; then
            PY="$candidate"
            break
        fi
    fi
done

if [ -z "$PY" ]; then
    echo "没有找到带 PySide6 或 PyQt5 的 python3，请先安装："
    echo "  银河麒麟 V10 / UOS / Ubuntu / Debian："
    echo "      sudo apt install python3-pyqt5"
    echo "  中标麒麟 / NeoKylin（RPM 系）："
    echo "      sudo yum install python3-qt5"
    echo
    echo "装完再运行本脚本。详见 docs/安装步骤-麒麟.txt。"
    exit 1
fi

if [ -z "$1" ] && [ -z "$DISPLAY" ] && [ -z "$WAYLAND_DISPLAY" ]; then
    echo "当前没有图形会话，界面打不开。命令行仍然可用："
    echo "  $PY \"$DIR/ftsearch.py\" index ~/资料"
    echo "  $PY \"$DIR/ftsearch.py\" search 关键词"
    exit 1
fi

if [ -z "$1" ]; then
    exec "$PY" "$REPO/toolsn/app.py"
fi

exec "$PY" "$DIR/ftsearch.py" "$@"
