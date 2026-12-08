#!/bin/sh
# ============================================================
#  YaoKit —— Linux 环境体检（薄封装，直接调用 ftsearch.py doctor / selftest）
# ============================================================

DIR=$(cd "$(dirname "$0")" && pwd)
cd "$DIR" || exit 1

echo "=========================================="
echo "   YaoKit  环境体检（Linux）"
echo "=========================================="
echo "程序目录：$DIR"
echo "系统：$(uname -srm)"
if [ -f /etc/os-release ]; then
    echo "发行版：$(. /etc/os-release; echo "$PRETTY_NAME")"
fi
echo

PY=""
for candidate in "$DIR/.venv/bin/python3" "$DIR/.venv/bin/python" python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
        PY="$candidate"
        break
    fi
done

if [ -z "$PY" ]; then
    echo "[X] 没有找到 python3"
    echo "    银河麒麟/UOS/Ubuntu：sudo apt install python3 python3-tk"
    echo "    中标麒麟（RPM 系）：  sudo yum install python3 python3-tkinter"
    exit 1
fi

echo "[OK] Python：$PY"
echo
"$PY" "$DIR/ftsearch.py" doctor
DOC_RC=$?

if [ -z "$DISPLAY" ] && [ -z "$WAYLAND_DISPLAY" ]; then
    echo
    echo "[!] 当前没有图形会话（DISPLAY 为空），已跳过界面自检。"
    echo "    命令行功能仍可直接使用：$PY \"$DIR/ftsearch.py\" stats"
    exit "$DOC_RC"
fi

echo
echo "------------------------------------------"
echo "正在运行界面自检（不会弹出窗口）……"
echo "------------------------------------------"
"$PY" "$DIR/ftsearch.py" selftest
if [ $? -ne 0 ]; then
    echo "[X] 界面自检未通过，请把上面的报错信息发给开发者"
    exit 1
fi

echo
echo "一切正常。启动方式："
echo "    sh \"$DIR/启动检索.sh\""
