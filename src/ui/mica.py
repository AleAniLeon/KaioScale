"""
Real Desktop Window Composition & DWM Backdrop Controller (Windows 11 22H2+ & Windows 10).

Microsoft Win32 / DWM Backdrop APIs:
  - `DwmExtendFrameIntoClientArea` with `MARGINS(-1, -1, -1, -1)` ("sheet of glass" composited alpha frame)
  - Windows 11 Build 22621+: `DwmSetWindowAttribute` (`DWMWA_SYSTEMBACKDROP_TYPE = 38`,
    `DWMWA_WINDOW_CORNER_PREFERENCE = 33`, `DWMWA_USE_IMMERSIVE_DARK_MODE = 20`)
  - Windows 10 1803+: `SetWindowCompositionAttribute` (`WCA_ACCENT_POLICY = 19` with
    `ACCENT_ENABLE_ACRYLICBLURBEHIND = 4`, dynamic alpha/tint, and automatic suspension
    during interactive window drag/resize to prevent DWM mouse lag)
  - At `desktop_blur == 0`, `effective_transparency == 100`, or OS forced-opaque mode:
    disables DWM blur/acrylic (`DWMSBT_NONE = 1` / `ACCENT_DISABLED = 0`) so pure crystal
    desktop pixels pass through directly without frosted distortion!
"""
from __future__ import annotations

import ctypes
import os
import sys


class MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


class ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint32),
        ("AnimationId", ctypes.c_int),
    ]


class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attrib", ctypes.c_int),
        ("pvData", ctypes.c_void_p),
        ("cbData", ctypes.c_size_t),
    ]


def _win_build() -> int:
    if os.name != "nt":
        return 0
    try:
        return int(sys.getwindowsversion().build)
    except Exception:
        return 0


def _is_windows_11() -> bool:
    return _win_build() >= 22000


def _is_windows_11_22h2() -> bool:
    return _win_build() >= 22621


def extend_dwm_frame_into_client_area(hwnd: int) -> bool:
    """Enable DWM glass alpha composition across the entire frameless client area (`MARGINS = {-1}`)."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmExtendFrameIntoClientArea.argtypes = [ctypes.c_void_p, ctypes.POINTER(MARGINS)]
        dwmapi.DwmExtendFrameIntoClientArea.restype = ctypes.c_long
        margins = MARGINS(-1, -1, -1, -1)
        return dwmapi.DwmExtendFrameIntoClientArea(ctypes.c_void_p(hwnd), ctypes.byref(margins)) == 0
    except Exception:
        return False


def _apply_win_accent(hwnd: int, state: int, abgr_color: int) -> bool:
    """
    Apply Win10/Win11 `SetWindowCompositionAttribute` (`WCA_ACCENT_POLICY = 19`):
      - state=0: ACCENT_DISABLED (pure sharp desktop behind alpha=0 pixels)
      - state=3: ACCENT_ENABLE_BLURBEHIND (light DWM blur)
      - state=4: ACCENT_ENABLE_ACRYLICBLURBEHIND (rich Acrylic blur with dynamic ABGR tint/alpha)
    Works reliably on frameless `WA_TranslucentBackground` windows on BOTH Windows 10 and Windows 11!
    """
    if os.name != "nt" or not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        fn = getattr(user32, "SetWindowCompositionAttribute", None)
        if fn is None:
            return False
        fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(WINDOWCOMPOSITIONATTRIBDATA)]
        fn.restype = ctypes.c_int

        policy = ACCENT_POLICY()
        policy.AccentState = int(state)
        policy.AccentFlags = 2 if state in (3, 4) else 0
        policy.GradientColor = ctypes.c_uint32(abgr_color if state in (3, 4) else 0).value
        policy.AnimationId = 0

        data = WINDOWCOMPOSITIONATTRIBDATA()
        data.Attrib = 19  # WCA_ACCENT_POLICY
        data.pvData = ctypes.cast(ctypes.byref(policy), ctypes.c_void_p)
        data.cbData = ctypes.sizeof(policy)
        return bool(fn(ctypes.c_void_p(hwnd), ctypes.byref(data)))
    except Exception:
        return False


def _apply_win10_acrylic(hwnd: int, enable: bool, abgr_color: int) -> bool:
    """Backward-compatible wrapper for enabling/disabling Acrylic blur behind `hwnd`."""
    return _apply_win_accent(hwnd, 4 if enable else 0, abgr_color)


def set_window_exclude_from_capture(hwnd: int, exclude: bool) -> bool:
    """Set `WDA_EXCLUDEFROMCAPTURE (0x11)` or `WDA_NONE (0x0)` via `SetWindowDisplayAffinity`."""
    if os.name != "nt" or not hwnd or _win_build() < 19041:
        return False
    try:
        user32 = ctypes.windll.user32
        user32.SetWindowDisplayAffinity.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        user32.SetWindowDisplayAffinity.restype = ctypes.c_int
        flag = 0x00000011 if exclude else 0x00000000
        return bool(user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), flag))
    except Exception:
        return False


_DWM_LAST_STATE: dict[int, tuple] = {}
_DWM_FRAME_EXTENDED: set[int] = set()


def apply_window_backdrop(
    widget,
    is_dark: bool = True,
    transient: bool = False,
    *,
    in_sizemove: bool = False,
) -> bool:
    """
    Synchronize Win11/Win10 DWM glass composition, rounded corners, dark-mode frame,
    and dynamic blur/acrylic state with `ThemeManager` (`effective_transparency`, `desktop_blur`, `glass_tint`).
    Safe no-op in offscreen or non-Windows environments.
    """
    if os.name != "nt" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return False
    try:
        from PySide6.QtCore import Qt

        if hasattr(widget, "isVisible") and not widget.isVisible():
            return False
        hwnd = int(widget.winId())
        if not hwnd:
            return False

        from src.ui.design_tokens import get_theme_manager, parse_color

        tm = get_theme_manager()
        pal = tm.palette
        eff_trans = tm.effective_transparency
        d_blur = tm.desktop_blur
        tint_pct = tm.glass_tint
        forced_opaque = tm.is_forced_opaque
        is_translucent = bool(widget.testAttribute(Qt.WA_TranslucentBackground))

        dwmapi = ctypes.windll.dwmapi
        DwmSetWindowAttribute = dwmapi.DwmSetWindowAttribute
        DwmSetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        DwmSetWindowAttribute.restype = ctypes.c_long

        # Standard framed (non-translucent) dialogs only need dark titlebar + Win11 rounded corners!
        # Never call DwmExtendFrameIntoClientArea(-1) or WCA_ACCENT_POLICY on opaque framed dialogs.
        if not is_translucent:
            s_key = ("opaque", bool(is_dark))
            if _DWM_LAST_STATE.get(hwnd) == s_key:
                return True
            dark_val = ctypes.c_int(1 if is_dark else 0)
            for attr in (20, 19):
                if DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(dark_val), ctypes.sizeof(dark_val)) == 0:
                    break
            if _is_windows_11():
                corner_pref = ctypes.c_int(2)
                DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33, ctypes.byref(corner_pref), ctypes.sizeof(corner_pref))
            _DWM_LAST_STATE[hwnd] = s_key
            return True

        # Pure crystal transparency (100%) or Desktop Blur = 0% or OS forced-opaque -> disable system blur backdrop!
        want_blur = (not forced_opaque) and (d_blur > 0) and (eff_trans < 100) and (not in_sizemove)

        # Compute dynamic ABGR tint color driven directly by `desktop_blur`, `effective_transparency`, and `glass_tint`
        # Note: alpha >= 1 is required for Acrylic on Win10/11 (alpha=0 can render solid black on older builds).
        c = parse_color(pal.bg_canvas)
        blur_f = d_blur / 100.0
        trans_f = eff_trans / 100.0
        tint_f = tint_pct / 100.0
        acrylic_alpha = max(
            1,
            min(
                215,
                int(round((1.0 - trans_f * 0.88) * (12.0 + 148.0 * blur_f * (0.28 + 0.72 * tint_f)))),
            ),
        )
        abgr = ((acrylic_alpha & 0xFF) << 24) | ((c.blue() & 0xFF) << 16) | ((c.green() & 0xFF) << 8) | (c.red() & 0xFF)
        accent_state = (4 if (d_blur >= 18 or transient) else 3) if want_blur else 0

        state_key = ("glass", bool(is_dark), bool(want_blur), int(accent_state), int(abgr if want_blur else 0))
        if _DWM_LAST_STATE.get(hwnd) == state_key:
            return True

        # 1. Extend DWM glass sheet ONCE per HWND (re-calling during live slider drags can desync Qt6 backing store!)
        if hwnd not in _DWM_FRAME_EXTENDED:
            extend_dwm_frame_into_client_area(hwnd)
            _DWM_FRAME_EXTENDED.add(hwnd)
            if _is_windows_11():
                corner_pref = ctypes.c_int(2)
                DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33, ctypes.byref(corner_pref), ctypes.sizeof(corner_pref))
            if _is_windows_11_22h2():
                none_val = ctypes.c_int(1)  # DWMSBT_NONE so WCA_ACCENT_POLICY owns blur cleanly
                DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 38, ctypes.byref(none_val), ctypes.sizeof(none_val))

        # 2. Immersive dark/light non-client shadow & system menu polarity
        dark_val = ctypes.c_int(1 if is_dark else 0)
        for attr in (20, 19):
            if DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(dark_val), ctypes.sizeof(dark_val)) == 0:
                break

        # 3. Apply live blur / disable blur via WCA_ACCENT_POLICY (with Win11 fallback if unavailable)
        if not want_blur:
            _apply_win_accent(hwnd, 0, 0)
        elif not _apply_win_accent(hwnd, accent_state, abgr) and _is_windows_11_22h2():
            btype = 3 if (transient or eff_trans >= 18 or d_blur >= 35) else 2
            backdrop_val = ctypes.c_int(btype)
            DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 38, ctypes.byref(backdrop_val), ctypes.sizeof(backdrop_val))

        _DWM_LAST_STATE[hwnd] = state_key
        return True
    except Exception:
        return False
