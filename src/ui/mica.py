"""
Windows 11 Mica / Acrylic DWM Backdrop & Titlebar Integration (with clean Windows 10 fallback).
"""
from __future__ import annotations

import os
import sys
import ctypes


def _is_windows_11() -> bool:
    if os.name != "nt":
        return False
    try:
        return sys.getwindowsversion().build >= 22000
    except Exception:
        return False


def apply_window_backdrop(widget, is_dark: bool = True, transient: bool = False) -> bool:
    """
    Apply native Windows 11 Mica (or Acrylic for transient dialogs/sheets),
    immersive dark/light titlebar, and rounded window corners via DwmSetWindowAttribute.
    Falls back cleanly on Windows 10 and is a safe no-op in offscreen/non-Windows environments.
    """
    if os.name != "nt" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return False
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return False
        dwmapi = ctypes.windll.dwmapi
        DwmSetWindowAttribute = dwmapi.DwmSetWindowAttribute

        # 1. Immersive Dark Mode titlebar (Win10 1903+ & Win11)
        dark_val = ctypes.c_int(1 if is_dark else 0)
        for attr in (20, 19):
            res = DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_uint(attr),
                ctypes.byref(dark_val),
                ctypes.sizeof(dark_val),
            )
            if res == 0:
                break

        if not _is_windows_11():
            return True

        # 2. Windows 11 Rounded Corners (DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2)
        corner_pref = ctypes.c_int(2)
        DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(33),
            ctypes.byref(corner_pref),
            ctypes.sizeof(corner_pref),
        )

        # 3. Windows 11 System Backdrop (DWMWA_SYSTEMBACKDROP_TYPE = 38: 2=Mica, 3=Acrylic, 4=Tabbed)
        backdrop_type = ctypes.c_int(3 if transient else 2)
        DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(38),
            ctypes.byref(backdrop_type),
            ctypes.sizeof(backdrop_type),
        )

        # 4. Sync caption color dynamically with active theme canvas (zero titlebar seam!)
        from src.ui.design_tokens import get_theme_manager, parse_color
        c = parse_color(get_theme_manager().palette.bg_canvas)
        cap_col = ctypes.c_int((c.blue() << 16) | (c.green() << 8) | c.red())
        DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(35),  # DWMWA_CAPTION_COLOR
            ctypes.byref(cap_col),
            ctypes.sizeof(cap_col),
        )
        return True
    except Exception:
        return False
