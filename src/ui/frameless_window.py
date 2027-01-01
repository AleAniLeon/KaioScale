"""
Frameless Translucent Win32/DWM Window Support, Windows 11 Snap Layouts Hit-Testing,
Custom Frosted Window Control Buttons, and Low-Frequency Real Desktop Luminance Sampler.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import sys
import numpy as np

from PySide6.QtCore import Qt, QPoint, QPointF, QRectF, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from src.ui.design_tokens import (
    WIN_CAPTION_BTN_H,
    WIN_CAPTION_BTN_W,
    WIN_RESIZE_BORDER_PX,
    get_theme_manager,
    hairline_width,
    parse_color,
)
from src.ui.mica import (
    apply_window_backdrop,
    set_macos_fullscreen_presentation,
    set_window_exclude_from_capture,
)


# Win32 Constants (Microsoft Win32 / DWM docs)
WM_NCHITTEST = 0x0084
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_ENTERSIZEMOVE = 0x0231
WM_EXITSIZEMOVE = 0x0232
WM_DWMCOMPOSITIONCHANGED = 0x031E

HTCLIENT = 1
HTCAPTION = 2
HTMAXBUTTON = 9
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17

GWL_STYLE = -16
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_THICKFRAME = 0x00040000
WS_SYSMENU = 0x00080000


class _CaptionControlBtn(QPushButton):
    """Crisp vector-painted Minimize / Maximize-Restore / Close glass pill button."""

    def __init__(self, role: str, parent=None):
        super().__init__("", parent)
        self._role = role  # "min" | "max" | "close"
        self._nc_hovered = False
        self.setFixedSize(WIN_CAPTION_BTN_W, WIN_CAPTION_BTN_H)
        self.setFlat(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        tips = {
            "min": "Riduci a icona",
            "max": (
                "Schermo intero / Esci da schermo intero (⌃⌘F)"
                if sys.platform == "darwin"
                else "Ingrandisci / Ripristina (Snap Layouts Windows 11)"
            ),
            "close": "Chiudi KaioScale",
        }
        self.setToolTip(tips.get(role, ""))

    def set_nc_hovered(self, hov: bool):
        if self._nc_hovered != hov:
            self._nc_hovered = hov
            self.update()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        hov = self.underMouse() or self._nc_hovered
        dpr = float(self.devicePixelRatioF())

        if hov:
            if self._role == "close":
                p.setPen(Qt.NoPen)
                p.setBrush(parse_color(pal.error))
            else:
                p.setPen(QPen(parse_color(pal.border_card), hairline_width(dpr)))
                p.setBrush(parse_color(pal.bg_control_hover))
            p.drawRoundedRect(r, 10.0, 10.0)

        fg = QColor("#FFFFFF") if (hov and self._role == "close") else parse_color(pal.text_primary)
        pen = QPen(fg, 1.45, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)

        cx, cy = self.width() * 0.5, self.height() * 0.5
        if self._role == "min":
            p.drawLine(QRectF(cx - 5.0, cy, 10.0, 0.0).topLeft(), QRectF(cx - 5.0, cy, 10.0, 0.0).topRight())
        elif self._role == "max":
            win = self.window()
            is_max = bool(win and (win.isMaximized() or win.isFullScreen()))
            if is_max:
                p.drawRoundedRect(QRectF(cx - 4.5, cy - 2.5, 7.0, 7.0), 1.4, 1.4)
                p.drawLine(QPoint(int(cx - 2), int(cy - 4)), QPoint(int(cx + 4), int(cy - 4)))
                p.drawLine(QPoint(int(cx + 4), int(cy - 4)), QPoint(int(cx + 4), int(cy + 2)))
            else:
                p.drawRoundedRect(QRectF(cx - 4.5, cy - 4.5, 9.0, 9.0), 1.8, 1.8)
        elif self._role == "close":
            p.drawLine(QRectF(cx - 4.2, cy - 4.2, 8.4, 8.4).topLeft(), QRectF(cx - 4.2, cy - 4.2, 8.4, 8.4).bottomRight())
            p.drawLine(QRectF(cx - 4.2, cy - 4.2, 8.4, 8.4).topRight(), QRectF(cx - 4.2, cy - 4.2, 8.4, 8.4).bottomLeft())
        p.end()


def toggle_window_fullscreen_or_maximize(window) -> None:
    """
    Toggle true Full Screen (auto-hiding Dock & Menu Bar) on macOS,
    and native Maximize / Restore on Windows & Linux.
    """
    if sys.platform == "darwin":
        if window.isFullScreen() or window.isMaximized():
            set_macos_fullscreen_presentation(window, False)
            window.showNormal()
            saved = getattr(window, "_pre_fullscreen_geometry", None)
            if saved is not None:
                window.setGeometry(saved)
        else:
            try:
                window._pre_fullscreen_geometry = window.geometry()
            except Exception:
                pass
            window.showFullScreen()
            scr = window.screen()
            if scr is not None:
                window.setGeometry(scr.geometry())
            set_macos_fullscreen_presentation(window, True)
        apply_window_backdrop(window, is_dark=get_theme_manager().palette.is_dark, transient=False)
        return

    if window.isMaximized():
        window.showNormal()
    else:
        window.showMaximized()


def build_window_caption_buttons(window) -> tuple[QWidget, QPushButton, QPushButton, QPushButton]:
    """Create the compact glass caption-button cluster (`—`, `□`, `✕`) integrated in the top bar."""
    box = QWidget(window)
    box.setAttribute(Qt.WA_TranslucentBackground, True)
    lay = QHBoxLayout(box)
    lay.setContentsMargins(4, 0, 0, 0)
    lay.setSpacing(4)

    btn_min = _CaptionControlBtn("min", box)
    btn_max = _CaptionControlBtn("max", box)
    btn_close = _CaptionControlBtn("close", box)

    btn_min.clicked.connect(window.showMinimized)
    btn_max.clicked.connect(lambda: toggle_window_fullscreen_or_maximize(window))
    btn_close.clicked.connect(window.close)

    lay.addWidget(btn_min)
    lay.addWidget(btn_max)
    lay.addWidget(btn_close)
    return box, btn_min, btn_max, btn_close


_GDI_SIGS_CACHE: dict | None = None


def _ensure_gdi_signatures() -> dict:
    """Declare explicit 64-bit-safe `argtypes` and `restype` for all Win32 User32/GDI32 FFI calls."""
    global _GDI_SIGS_CACHE
    if _GDI_SIGS_CACHE is not None:
        return _GDI_SIGS_CACHE
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    user32.GetDC.argtypes = [ctypes.c_void_p]
    user32.GetDC.restype = ctypes.c_void_p
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.ScreenToClient.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.POINT)]
    user32.ScreenToClient.restype = wt.BOOL

    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.SelectObject.restype = ctypes.c_void_p
    gdi32.SetStretchBltMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
    gdi32.SetStretchBltMode.restype = ctypes.c_int
    gdi32.StretchBlt.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wt.DWORD,
    ]
    gdi32.StretchBlt.restype = wt.BOOL
    gdi32.GetDIBits.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT,
        ctypes.c_void_p, ctypes.c_void_p, wt.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.DeleteObject.restype = wt.BOOL
    gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    gdi32.DeleteDC.restype = wt.BOOL

    _GDI_SIGS_CACHE = {
        "user32": user32,
        "gdi32": gdi32,
        "GetDC": user32.GetDC,
        "CreateCompatibleDC": gdi32.CreateCompatibleDC,
        "CreateCompatibleBitmap": gdi32.CreateCompatibleBitmap,
        "SelectObject": gdi32.SelectObject,
    }
    return _GDI_SIGS_CACHE


def _compute_exterior_halo_rect(
    x: int,
    y: int,
    w: int,
    h: int,
    screen_w: int = 1920,
    screen_h: int = 1080,
) -> tuple[int, int, int, int]:
    """
    Pick an exterior desktop strip strictly OUTSIDE `(x, y, w, h)` (top, left, right, or bottom)
    so periodic luminance sampling NEVER reads KaioScale's own translucent window interior!
    """
    band = 36
    if y >= band + 4:
        return (max(0, x), max(0, y - band - 4), min(320, max(32, w // 2)), band)
    if x >= band + 4:
        return (max(0, x - band - 4), max(0, y), band, min(320, max(32, h // 2)))
    if (x + w + band + 4) <= screen_w:
        return (x + w + 4, max(0, y), band, min(320, max(32, h // 2)))
    if (y + h + band + 4) <= screen_h:
        return (max(0, x), y + h + 4, min(320, max(32, w // 2)), band)
    return (max(0, x - 20), max(0, y - 20), 16, 16)


def sample_desktop_luminance_behind_rect(
    hwnd: int,
    x: int,
    y: int,
    w: int,
    h: int,
    *,
    exclude_self_briefly: bool = False,
) -> float | None:
    """
    Sample a tiny 24x14 downscaled grid of desktop pixels to estimate background luminance (`0..1`).
    - All Win32/GDI32 handles are typed as 64-bit `c_void_p` and cleaned up inside `try/finally`.
    - When `exclude_self_briefly=False`: samples an exterior desktop strip strictly outside `(x, y, w, h)`.
    - When `exclude_self_briefly=True`: sets `WDA_EXCLUDEFROMCAPTURE`, captures behind `(x, y, w, h)`, and restores `WDA_NONE`.
    """
    if os.name != "nt" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return None
    if w <= 16 or h <= 16:
        return None

    sigs = _ensure_gdi_signatures()
    user32 = sigs["user32"]
    gdi32 = sigs["gdi32"]
    hdc_screen = user32.GetDC(None)
    if not hdc_screen:
        return None

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wt.DWORD),
            ("biWidth", wt.LONG),
            ("biHeight", wt.LONG),
            ("biPlanes", wt.WORD),
            ("biBitCount", wt.WORD),
            ("biCompression", wt.DWORD),
            ("biSizeImage", wt.DWORD),
            ("biXPelsPerMeter", wt.LONG),
            ("biYPelsPerMeter", wt.LONG),
            ("biClrUsed", wt.DWORD),
            ("biClrImportant", wt.DWORD),
        ]

    gw, gh = 24, 14
    hdc_mem = None
    hbmp = None
    old_obj = None
    toggled = False
    try:
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        if not hdc_mem:
            return None
        hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, gw, gh)
        if not hbmp:
            return None
        old_obj = gdi32.SelectObject(hdc_mem, hbmp)

        if exclude_self_briefly and hwnd:
            toggled = set_window_exclude_from_capture(hwnd, True)

        gdi32.SetStretchBltMode(hdc_mem, 3)
        if toggled:
            sx, sy, sw, sh = x, y, w, h
        else:
            scr_w = max(640, int(user32.GetSystemMetrics(78) or 1920))
            scr_h = max(480, int(user32.GetSystemMetrics(79) or 1080))
            if x <= 4 and y <= 4 and w >= scr_w - 16 and h >= scr_h - 64:
                return None
            sx, sy, sw, sh = _compute_exterior_halo_rect(x, y, w, h, screen_w=scr_w, screen_h=scr_h)
        SRCCOPY = 0x00CC0020
        if not gdi32.StretchBlt(hdc_mem, 0, 0, gw, gh, hdc_screen, sx, sy, sw, sh, SRCCOPY):
            return None

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = gw
        bmi.biHeight = -gh
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0
        bmi.biSizeImage = gw * gh * 4

        buf = (ctypes.c_ubyte * (gw * gh * 4))()
        lines = gdi32.GetDIBits(hdc_mem, hbmp, 0, gh, buf, ctypes.byref(bmi), 0)
        if not lines:
            return None

        arr = np.frombuffer(buf, dtype=np.uint8).reshape((gh, gw, 4))
        b = arr[:, :, 0].astype(np.float32) / 255.0
        g = arr[:, :, 1].astype(np.float32) / 255.0
        r = arr[:, :, 2].astype(np.float32) / 255.0
        rl = np.where(r <= 0.04045, r / 12.92, ((r + 0.055) / 1.055) ** 2.4)
        gl = np.where(g <= 0.04045, g / 12.92, ((g + 0.055) / 1.055) ** 2.4)
        bl = np.where(b <= 0.04045, b / 12.92, ((b + 0.055) / 1.055) ** 2.4)
        return float(np.mean(0.2126 * rl + 0.7152 * gl + 0.0722 * bl))
    except Exception:
        return None
    finally:
        if toggled and hwnd:
            set_window_exclude_from_capture(hwnd, False)
        if hdc_mem and old_obj:
            gdi32.SelectObject(hdc_mem, old_obj)
        if hbmp:
            gdi32.DeleteObject(hbmp)
        if hdc_mem:
            gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)


class FramelessGlassWindowMixin:
    """
    Mixin equipping `QMainWindow` with:
      - Frameless `WA_TranslucentBackground` glass chrome
      - Win32 taskbar/Alt-Tab/minimize/maximize style restoration
      - 8-edge & 4-corner native `WM_NCHITTEST` resize
      - Windows 11 Snap Layouts via `HTMAXBUTTON` on `self.btn_win_max`
      - Win10 Acrylic suspension during `WM_ENTERSIZEMOVE`..`WM_EXITSIZEMOVE`
      - Low-frequency desktop luminance sampling for adaptive high-transparency readability
    """

    def _init_frameless_glass_window(self):
        self.setWindowFlags(
            Qt.Window
            | Qt.FramelessWindowHint
            | Qt.WindowSystemMenuHint
            | Qt.WindowMinMaxButtonsHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._win32_styles_applied = False
        self._in_sizemove = False
        self._lum_probe_busy = False
        self._header_drag_widget: QWidget | None = None

        self._desktop_lum_timer = QTimer(self)
        self._desktop_lum_timer.setInterval(2500)
        self._desktop_lum_timer.timeout.connect(self._poll_desktop_luminance)
        self.setMouseTracking(True)

    def _edge_at_pos(self, pt: QPoint) -> Qt.Edges:
        edges = Qt.Edges()
        if self.isMaximized() or self.isFullScreen():
            return edges
        b = WIN_RESIZE_BORDER_PX
        w, h = self.width(), self.height()
        if pt.x() < b:
            edges |= Qt.LeftEdge
        elif pt.x() >= w - b:
            edges |= Qt.RightEdge
        if pt.y() < b:
            edges |= Qt.TopEdge
        elif pt.y() >= h - b:
            edges |= Qt.BottomEdge
        return edges

    def mousePressEvent(self, event):
        if os.name != "nt" and event.button() == Qt.LeftButton:
            edges = self._edge_at_pos(event.position().toPoint())
            if edges:
                wh = self.windowHandle()
                if wh is not None and wh.startSystemResize(edges):
                    event.accept()
                    return
        super().mousePressEvent(event)  # type: ignore[misc]

    def mouseMoveEvent(self, event):
        if os.name != "nt" and not event.buttons():
            edges = self._edge_at_pos(event.position().toPoint())
            if edges in (Qt.TopEdge | Qt.LeftEdge, Qt.BottomEdge | Qt.RightEdge):
                self.setCursor(Qt.SizeFDiagCursor)
            elif edges in (Qt.TopEdge | Qt.RightEdge, Qt.BottomEdge | Qt.LeftEdge):
                self.setCursor(Qt.SizeBDiagCursor)
            elif edges in (Qt.LeftEdge, Qt.RightEdge):
                self.setCursor(Qt.SizeHorCursor)
            elif edges in (Qt.TopEdge, Qt.BottomEdge):
                self.setCursor(Qt.SizeVerCursor)
            else:
                self.unsetCursor()
        super().mouseMoveEvent(event)  # type: ignore[misc]

    def _bind_header_drag_bar(self, header_widget: QWidget):
        """Enable native OS window dragging & double-click maximize on empty areas of `header_widget`."""
        self._header_drag_widget = header_widget
        header_widget.installEventFilter(self)

    def _ensure_win32_frame_styles(self):
        if self._win32_styles_applied or os.name != "nt" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        try:
            hwnd = int(self.winId())
            if not hwnd:
                return
            user32 = ctypes.windll.user32
            get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
            set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
            get_long.restype = ctypes.c_ssize_t
            set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
            set_long.restype = ctypes.c_ssize_t

            style = get_long(ctypes.c_void_p(hwnd), GWL_STYLE)
            # Keep frameless popup appearance while enabling Aero Snap, taskbar minimize/restore, and resize!
            new_style = style | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU | WS_THICKFRAME
            if new_style != style:
                set_long(ctypes.c_void_p(hwnd), GWL_STYLE, new_style)
            self._win32_styles_applied = True
        except Exception:
            pass

    def _poll_desktop_luminance(self):
        if self._lum_probe_busy or not self.isVisible() or self.isMinimized():
            return
        tm = get_theme_manager()
        if tm.effective_transparency < 45:
            return
        geo = self.frameGeometry()
        dpr = max(1.0, float(self.devicePixelRatioF()))
        hwnd = int(self.winId()) if self.winId() else 0
        rx, ry, rw, rh = int(geo.x() * dpr), int(geo.y() * dpr), int(geo.width() * dpr), int(geo.height() * dpr)
        self._lum_probe_busy = True

        import threading

        def _bg_sample():
            try:
                lum = sample_desktop_luminance_behind_rect(hwnd, rx, ry, rw, rh, exclude_self_briefly=False)
                if lum is not None:
                    QTimer.singleShot(0, self, lambda val=lum: get_theme_manager().set_sampled_desktop_luminance(val))
            finally:
                self._lum_probe_busy = False

        threading.Thread(target=_bg_sample, name="KaioScaleDesktopLumProbe", daemon=True).start()

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent

        if obj is self._header_drag_widget:
            et = event.type()
            if et == QEvent.MouseButtonDblClick and event.button() == Qt.LeftButton:
                child = obj.childAt(event.position().toPoint())
                if not isinstance(child, QPushButton):
                    toggle_window_fullscreen_or_maximize(self)
                    return True
            elif et == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                child = obj.childAt(event.position().toPoint())
                if child is None or (not isinstance(child, QPushButton) and not child.inherits("QAbstractButton")):
                    wh = self.windowHandle()
                    if wh is not None:
                        wh.startSystemMove()
                        return True
        return super().eventFilter(obj, event)  # type: ignore[misc]

    def nativeEvent(self, eventType, message):
        if os.name == "nt" and eventType == b"windows_generic_MSG" and message:
            try:
                msg = wt.MSG.from_address(int(message))
                m = msg.message

                if m == WM_ENTERSIZEMOVE:
                    self._in_sizemove = True
                    apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, in_sizemove=True)
                elif m == WM_EXITSIZEMOVE:
                    self._in_sizemove = False
                    apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, in_sizemove=False)
                    self._poll_desktop_luminance()
                elif m == WM_DWMCOMPOSITIONCHANGED:
                    apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, in_sizemove=False)
                elif m == 0x02A2:  # WM_NCMOUSELEAVE
                    btn_max = getattr(self, "btn_win_max", None)
                    if isinstance(btn_max, _CaptionControlBtn) and btn_max._nc_hovered:
                        btn_max.set_nc_hovered(False)
                elif m == WM_NCHITTEST:
                    lp = int(msg.lParam)
                    gx_phys = ctypes.c_short(lp & 0xFFFF).value
                    gy_phys = ctypes.c_short((lp >> 16) & 0xFFFF).value
                    dpr = max(1.0, float(self.devicePixelRatioF()))
                    sigs = _ensure_gdi_signatures()
                    pt = wt.POINT(gx_phys, gy_phys)
                    if msg.hWnd and sigs["user32"].ScreenToClient(ctypes.c_void_p(int(msg.hWnd)), ctypes.byref(pt)):
                        lp_win = QPoint(int(round(pt.x / dpr)), int(round(pt.y / dpr)))
                    else:
                        lp_win = self.mapFromGlobal(QPoint(int(round(gx_phys / dpr)), int(round(gy_phys / dpr))))
                    w, h = self.width(), self.height()
                    b = WIN_RESIZE_BORDER_PX

                    # 1. 8-edge / 4-corner resize zones when not maximized
                    if not self.isMaximized() and not self.isFullScreen():
                        left = 0 <= lp_win.x() < b
                        right = (w - b) <= lp_win.x() <= w
                        top = 0 <= lp_win.y() < b
                        bottom = (h - b) <= lp_win.y() <= h
                        if top and left:
                            return True, HTTOPLEFT
                        if top and right:
                            return True, HTTOPRIGHT
                        if bottom and left:
                            return True, HTBOTTOMLEFT
                        if bottom and right:
                            return True, HTBOTTOMRIGHT
                        if left:
                            return True, HTLEFT
                        if right:
                            return True, HTRIGHT
                        if top:
                            return True, HTTOP
                        if bottom:
                            return True, HTBOTTOM

                    # 2. Windows 11 Snap Layouts flyout on custom Maximize button!
                    btn_max = getattr(self, "btn_win_max", None)
                    if isinstance(btn_max, _CaptionControlBtn) and btn_max.isVisible():
                        tl = btn_max.mapTo(self, QPoint(0, 0))
                        if QRectF(tl.x(), tl.y(), btn_max.width(), btn_max.height()).contains(QPointF(lp_win)):
                            btn_max.set_nc_hovered(True)
                            return True, HTMAXBUTTON
                        elif btn_max._nc_hovered:
                            btn_max.set_nc_hovered(False)

                elif m == WM_NCLBUTTONDOWN and int(msg.wParam) == HTMAXBUTTON:
                    return True, 0
                elif m == WM_NCLBUTTONUP and int(msg.wParam) == HTMAXBUTTON:
                    QTimer.singleShot(0, self, lambda: self.showNormal() if self.isMaximized() else self.showMaximized())
                    return True, 0
            except Exception:
                pass
        return super().nativeEvent(eventType, message)  # type: ignore[misc]
