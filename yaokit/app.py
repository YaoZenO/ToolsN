# -*- coding: utf-8 -*-
"""YaoKit Qt 图形界面启动入口。"""
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from yaokit.ui.qt import QtWidgets, enable_high_dpi, exec_app  # noqa: E402
from yaokit.ui.window import MainWindow  # noqa: E402


def main():
    enable_high_dpi()
    app = QtWidgets.QApplication(sys.argv)
    win = MainWindow()
    win.show()
    return exec_app(app)


if __name__ == "__main__":
    sys.exit(main())
