# -*- coding: utf-8 -*-
"""Windows / macOS 全局深浅色模式读写（零 GUI 依赖）。"""
import subprocess
import sys
import threading

from toolsn.paths import IS_MACOS, IS_WINDOWS

SYSTEM_THEME_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def system_theme_available():
    """这台机器有没有「全局深浅色」这一说。"""
    if IS_MACOS:
        return True
    if not IS_WINDOWS:
        return False
    try:
        if sys.getwindowsversion().major < 10:
            return False
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SYSTEM_THEME_KEY) as key:
            winreg.QueryValueEx(key, "AppsUseLightTheme")
        return True
    except Exception:
        return False


def system_theme_is_dark():
    if IS_MACOS:
        try:
            done = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"],
                                  capture_output=True, text=True, timeout=5)
            return "Dark" in (done.stdout or "")
        except Exception:
            return False
    if not IS_WINDOWS:
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SYSTEM_THEME_KEY) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return int(value) == 0
    except Exception:
        return False


def _broadcast_color_change():
    """后台广播 WM_SETTINGCHANGE("ImmersiveColorSet")，避免阻塞主线程。"""
    def work():
        try:
            import ctypes
            result = ctypes.c_ulong()
            ctypes.windll.user32.SendMessageTimeoutW(
                0xFFFF, 0x001A, 0, u"ImmersiveColorSet",
                0x0002, 2000, ctypes.byref(result))
        except Exception:
            pass

    try:
        threading.Thread(target=work, daemon=True).start()
    except Exception:
        pass


def set_system_theme(dark):
    """切换全局深浅色，成功返回 True。"""
    if IS_MACOS:
        script = ('tell application "System Events" to tell appearance preferences '
                  'to set dark mode to %s' % ("true" if dark else "false"))
        try:
            done = subprocess.run(["osascript", "-e", script],
                                  capture_output=True, timeout=10)
            return done.returncode == 0
        except Exception:
            return False
    if not IS_WINDOWS:
        return False
    value = 0 if dark else 1
    try:
        import winreg
        key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, SYSTEM_THEME_KEY, 0,
                                 winreg.KEY_SET_VALUE)
        try:
            for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
        finally:
            winreg.CloseKey(key)
    except Exception:
        return False
    _broadcast_color_change()
    return True
