"""
KaioScale v3 Frosted Glassmorphism Design System Tokens — SINGLE SOURCE OF TRUTH.

Modify ALL colors, pastel mesh blobs, glass opacity, radii, shadows, typography
scale, 8-pt spacing grid, and 60 fps animation timings from this single file.
Both Light Glass (default pastel smart-home aesthetic) and Dark Glass themes,
QSS stylesheet, pyqtgraph charts, OpenGL 3D viewport, and custom widgets read
strictly from these tokens.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase

from src.core.config import get_assets_dir, get_data_root


# ---------------------------------------------------------------------------
# Typography Scale (Inter Variable / Plus Jakarta Sans, tabular numerals)
# ---------------------------------------------------------------------------
FONT_FAMILY_PRIMARY = "Inter"
FONT_FAMILY_FALLBACKS = ("Plus Jakarta Sans", "Segoe UI Variable", "Segoe UI", "Arial")

TYPE_HERO = 34
TYPE_LARGE_TITLE = 28
TYPE_TITLE = 21
TYPE_HEADLINE = 16
TYPE_BODY = 14
TYPE_SUBBODY = 13
TYPE_CAPTION = 12
TYPE_MICRO = 11

# ---------------------------------------------------------------------------
# 8-pt Spatial Grid & Concentric Glass Radii
# ---------------------------------------------------------------------------
SPACE_1 = 8
SPACE_2 = 16
SPACE_3 = 24
SPACE_4 = 32

RADIUS_CONTROL = 12
RADIUS_INNER_TILE = 16
RADIUS_CARD = 24
RADIUS_CONTAINER = 36
RADIUS_MODAL = 28
RADIUS_PILL = 999


def concentric_radius(outer_radius: float, padding: float, min_radius: float = 8.0) -> float:
    """Exact Apple-style concentric corner rule: r_inner = max(min_radius, r_outer - padding)."""
    return max(float(min_radius), float(outer_radius) - float(padding))


def hairline_width(dpr: float = 1.0) -> float:
    """True 1 physical device pixel stroke width (eliminates jaggies at 125% / 150% DPI)."""
    return 1.0 / max(1.0, float(dpr))


def snap_device_px(coord: float, dpr: float = 1.0) -> float:
    """Snap a logical coordinate onto the center of a physical pixel for crisp 1px lines."""
    d = max(1.0, float(dpr))
    return (int(coord * d) + 0.5) / d


def snap_hairline_rect(rect, dpr: float = 1.0):
    """Return a QRectF whose 4 edges land squarely on physical pixel centers."""
    from PySide6.QtCore import QRectF
    d = max(1.0, float(dpr))
    left = (int(round(rect.left() * d)) + 0.5) / d
    top = (int(round(rect.top() * d)) + 0.5) / d
    right = (int(round(rect.right() * d)) - 0.5) / d
    bottom = (int(round(rect.bottom() * d)) - 0.5) / d
    if right <= left:
        right = left + 1.0 / d
    if bottom <= top:
        bottom = top + 1.0 / d
    return QRectF(left, top, right - left, bottom - top)


def optical_baseline_y(rect, fm, text: str) -> float:
    """
    Compute the exact Y baseline so the visual ink bounding box (tightBoundingRect)
    of `text` sits dead-center vertically inside `rect` (<= 0.5 px error across all DPIs).
    """
    tbr = fm.tightBoundingRect(text or "Ag")
    if tbr.height() <= 0.0:
        return rect.center().y() + (fm.ascent() - fm.descent()) * 0.5
    return rect.center().y() - (tbr.top() + tbr.bottom()) * 0.5

# ---------------------------------------------------------------------------
# Motion & 60 FPS Easing Tokens (ms)
# ---------------------------------------------------------------------------
DUR_MICRO_MS = 155
DUR_VIEW_MS = 340
DUR_STAGGER_MS = 45
DUR_CHART_DRAW_MS = 760
DUR_MORPH_MS = 320
DRIFT_CYCLE_S = 50.0  # Ultra-slow organic pastel aura drift


@dataclass(frozen=True)
class ThemePalette:
    name: Literal["light", "dark"]
    is_dark: bool

    # Background canvas & 5 blurred organic aura blobs (hex)
    bg_canvas: str
    blob_1: str  # upper-left warm peach / midnight plum
    blob_2: str  # upper-right lavender / deep indigo
    blob_3: str  # lower-right mint / deep teal
    blob_4: str  # lower-left soft lilac / twilight rose
    blob_5: str  # center soft halo

    # Frosted Glass Surfaces (CSS rgba strings, parsed cleanly by parse_color)
    bg_window: str
    bg_window_glass: str
    bg_shell_fill: str
    bg_shell_border: str
    bg_surface: str
    bg_card: str
    glass_fill_top: str
    glass_fill_bottom: str
    glass_border: str
    glass_inner_light: str
    glass_shadow_outer: str
    glass_shadow_inner: str
    bg_card_hover: str
    bg_control: str
    bg_control_hover: str
    bg_control_disabled: str
    bg_table_alt: str
    bg_table_header: str
    bg_sidebar: str
    bg_pill_active: str
    bg_toast: str

    # Borders & Hairlines
    border_subtle: str
    border_card: str
    border_control: str
    border_focus: str

    # Typography (WCAG AA compliant on frosted glass)
    text_primary: str
    text_secondary: str
    text_muted: str
    text_disabled: str
    text_on_accent: str

    # Signature Accents: Warm Orange -> Yellow Gradient + Indigo Secondary (zero neon cyan!)
    accent: str
    accent_start: str
    accent_end: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    indigo: str
    indigo_end: str
    indigo_soft: str
    cyan: str  # Soft sky-mint water accent (replaces harsh neon cyan)
    success: str
    success_soft: str
    warning: str
    warning_soft: str
    error: str
    error_soft: str

    # Charts, Gauges & 3D Viewport
    gauge_track: str
    bar_inactive: str
    chart_bg: str
    chart_grid: str
    chart_axis: str
    chart_series: tuple[str, ...]
    viewport_bg_top: str
    viewport_bg_bottom: str


LIGHT_TOKENS = ThemePalette(
    name="light",
    is_dark=False,
    bg_canvas="#E6E7F1",
    blob_1="#F7D5BE",  # warm soft peach
    blob_2="#C9C8EE",  # pastel periwinkle lavender
    blob_3="#BFE5E0",  # airy misty mint
    blob_4="#E2D0EC",  # soft lilac blush
    blob_5="#FAF7F3",  # warm pearl center highlight
    bg_window="#E6E7F1",
    bg_window_glass="rgba(242, 243, 249, 210)",
    bg_shell_fill="rgba(255, 255, 255, 62)",
    bg_shell_border="rgba(255, 255, 255, 195)",
    bg_surface="rgba(255, 255, 255, 130)",
    bg_card="rgba(255, 255, 255, 168)",
    glass_fill_top="rgba(255, 255, 255, 196)",
    glass_fill_bottom="rgba(255, 255, 255, 146)",
    glass_border="rgba(255, 255, 255, 185)",
    glass_inner_light="rgba(255, 255, 255, 238)",
    glass_shadow_outer="rgba(82, 90, 128, 22)",
    glass_shadow_inner="rgba(54, 62, 96, 16)",
    bg_card_hover="rgba(255, 255, 255, 212)",
    bg_control="rgba(255, 255, 255, 150)",
    bg_control_hover="rgba(255, 255, 255, 220)",
    bg_control_disabled="rgba(235, 237, 245, 120)",
    bg_table_alt="rgba(255, 255, 255, 92)",
    bg_table_header="rgba(255, 255, 255, 110)",
    bg_sidebar="rgba(255, 255, 255, 120)",
    bg_pill_active="#FFFFFF",
    bg_toast="rgba(255, 255, 255, 238)",
    border_subtle="rgba(110, 118, 150, 0.14)",
    border_card="rgba(255, 255, 255, 0.72)",
    border_control="rgba(110, 118, 150, 0.22)",
    border_focus="#5B54E8",
    text_primary="#1E1F28",     # warm deep anthracite (WCAG AAA on frosted white)
    text_secondary="#4E5164",   # warm slate gray
    text_muted="#7A7E92",       # soft warm gray
    text_disabled="#A7ABB9",
    text_on_accent="#FFFFFF",
    accent="#F48F22",
    accent_start="#F37F1C",     # signature orange -> yellow gradient
    accent_end="#F7CA3B",
    accent_hover="#F69E33",
    accent_pressed="#DF7314",
    accent_soft="rgba(244, 143, 34, 0.15)",
    indigo="#5B54E8",           # signature switch & secondary highlight
    indigo_end="#7B75FA",
    indigo_soft="rgba(91, 84, 232, 0.14)",
    cyan="#4AA8CE",             # soft sky-water tint (no harsh neon)
    success="#26A269",
    success_soft="rgba(38, 162, 105, 0.15)",
    warning="#E68A1E",
    warning_soft="rgba(230, 138, 30, 0.16)",
    error="#DE4855",
    error_soft="rgba(222, 72, 85, 0.15)",
    gauge_track="#CFD6D4",      # soft pale sage-gray arc track from reference
    bar_inactive="#C5CFCB",     # soft rounded vertical pill bars from reference
    chart_bg="rgba(255, 255, 255, 0)",
    chart_grid="#D8DCE8",
    chart_axis="#666B80",
    chart_series=("#F48F22", "#5B54E8", "#3CA69B", "#DE6074", "#8A6AE8", "#4D94E0"),
    viewport_bg_top="rgba(244, 246, 252, 165)",
    viewport_bg_bottom="rgba(232, 237, 248, 195)",
)

DARK_TOKENS = ThemePalette(
    name="dark",
    is_dark=True,
    bg_canvas="#0E101C",
    blob_1="#422B6E",  # midnight plum
    blob_2="#1B3469",  # deep indigo navy
    blob_3="#174959",  # midnight teal
    blob_4="#4C294B",  # twilight mauve
    blob_5="#222742",  # subtle midnight mist
    bg_window="#0E101C",
    bg_window_glass="rgba(16, 19, 32, 224)",
    bg_shell_fill="rgba(255, 255, 255, 14)",
    bg_shell_border="rgba(255, 255, 255, 36)",
    bg_surface="rgba(24, 27, 42, 175)",
    bg_card="rgba(30, 34, 52, 168)",
    glass_fill_top="rgba(42, 46, 70, 178)",
    glass_fill_bottom="rgba(26, 29, 46, 152)",
    glass_border="rgba(255, 255, 255, 42)",
    glass_inner_light="rgba(255, 255, 255, 68)",
    glass_shadow_outer="rgba(0, 0, 0, 72)",
    glass_shadow_inner="rgba(0, 0, 0, 48)",
    bg_card_hover="rgba(48, 53, 80, 196)",
    bg_control="rgba(40, 44, 66, 175)",
    bg_control_hover="rgba(54, 60, 88, 210)",
    bg_control_disabled="rgba(22, 24, 38, 130)",
    bg_table_alt="rgba(255, 255, 255, 10)",
    bg_table_header="rgba(255, 255, 255, 16)",
    bg_sidebar="rgba(28, 32, 50, 165)",
    bg_pill_active="#FFFFFF",
    bg_toast="rgba(30, 34, 54, 244)",
    border_subtle="rgba(255, 255, 255, 0.08)",
    border_card="rgba(255, 255, 255, 0.14)",
    border_control="rgba(255, 255, 255, 0.16)",
    border_focus="#7B75FA",
    text_primary="#F4F5FA",
    text_secondary="#B8BDD2",
    text_muted="#888EA8",
    text_disabled="#585D74",
    text_on_accent="#FFFFFF",
    accent="#F5962B",
    accent_start="#F48520",
    accent_end="#F9D148",
    accent_hover="#F8A843",
    accent_pressed="#DF7616",
    accent_soft="rgba(245, 150, 43, 0.20)",
    indigo="#7670F8",
    indigo_end="#9590FF",
    indigo_soft="rgba(118, 112, 248, 0.20)",
    cyan="#58B9E0",
    success="#34C77B",
    success_soft="rgba(52, 199, 123, 0.18)",
    warning="#F5A623",
    warning_soft="rgba(245, 166, 35, 0.18)",
    error="#F25C68",
    error_soft="rgba(242, 92, 104, 0.18)",
    gauge_track="#353A54",
    bar_inactive="#3B415E",
    chart_bg="rgba(22, 25, 40, 0)",
    chart_grid="#2F3550",
    chart_axis="#9CA2BC",
    chart_series=("#F6982E", "#7C76FA", "#45C4B6", "#F06E82", "#A484FA", "#5BA6F0"),
    viewport_bg_top="#191D30",
    viewport_bg_bottom="#121524",
)


def parse_color(spec: str) -> QColor:
    """Parse hex '#RRGGBB' or CSS 'rgba(r, g, b, a)' (a in 0..1 or 0..255) into QColor."""
    s = str(spec).strip()
    if s.startswith("rgba(") and s.endswith(")"):
        parts = [p.strip() for p in s[5:-1].split(",")]
        if len(parts) == 4:
            r, g, b = int(float(parts[0])), int(float(parts[1])), int(float(parts[2]))
            a_f = float(parts[3])
            a = int(round(a_f * 255.0)) if a_f <= 1.0 else int(round(a_f))
            return QColor(r, g, b, max(0, min(255, a)))
    return QColor(s)


_LOADED_FONT_FAMILY: str | None = None


def load_app_fonts() -> str:
    """Load bundled Inter variable font into Qt once and return resolved primary family."""
    global _LOADED_FONT_FAMILY
    if _LOADED_FONT_FAMILY:
        return _LOADED_FONT_FAMILY

    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.instance() is None:
        return FONT_FAMILY_PRIMARY

    font_path = get_assets_dir() / "fonts" / "Inter-Variable.ttf"
    if font_path.exists():
        try:
            fid = QFontDatabase.addApplicationFont(str(font_path))
            if fid >= 0:
                fams = QFontDatabase.applicationFontFamilies(fid)
                if fams:
                    _LOADED_FONT_FAMILY = fams[0]
                    return _LOADED_FONT_FAMILY
        except Exception:
            pass

    avail = set(QFontDatabase.families())
    for cand in (FONT_FAMILY_PRIMARY, *FONT_FAMILY_FALLBACKS):
        if cand in avail:
            _LOADED_FONT_FAMILY = cand
            return cand
    _LOADED_FONT_FAMILY = "Segoe UI"
    return _LOADED_FONT_FAMILY


def make_tabular_font(size_pt: int = TYPE_BODY, weight: QFont.Weight = QFont.Normal) -> QFont:
    """Create crisp Inter font with tabular numerals (tnum) enabled."""
    fam = load_app_fonts()
    f = QFont(fam, size_pt)
    f.setWeight(weight)
    try:
        f.setFeature(QFont.Tag(b"tnum"), 1)
    except Exception:
        pass
    return f


def detect_windows_theme() -> Literal["dark", "light"]:
    """Query Windows registry AppsUseLightTheme; defaults gracefully to 'light' (signature Glass theme)."""
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if int(val) == 1 else "dark"
    except Exception:
        return "light"


def _ui_prefs_path() -> Path:
    return get_data_root() / "ui_settings.json"


class ThemeManager(QObject):
    """Singleton managing active Light/Dark Glass theme, Windows Auto sync, and Reduce Motion."""

    theme_changed = Signal(object)   # ThemePalette
    motion_changed = Signal(bool)    # reduce_motion

    def __init__(self):
        super().__init__()
        self._mode: Literal["auto", "dark", "light"] = "light"
        self._reduce_motion: bool = False
        self._load_prefs()

    def _load_prefs(self):
        p = _ui_prefs_path()
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if data.get("theme_mode") in ("auto", "dark", "light"):
                    self._mode = data["theme_mode"]
                self._reduce_motion = bool(data.get("reduce_motion", False))
            except Exception:
                pass

    def _save_prefs(self):
        try:
            _ui_prefs_path().write_text(
                json.dumps({"theme_mode": self._mode, "reduce_motion": self._reduce_motion}, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    @property
    def mode(self) -> Literal["auto", "dark", "light"]:
        return self._mode

    @property
    def reduce_motion(self) -> bool:
        return self._reduce_motion

    @property
    def palette(self) -> ThemePalette:
        resolved = detect_windows_theme() if self._mode == "auto" else self._mode
        return DARK_TOKENS if resolved == "dark" else LIGHT_TOKENS

    def set_mode(self, mode: Literal["auto", "dark", "light"]):
        if mode not in ("auto", "dark", "light"):
            return
        self._mode = mode
        self._save_prefs()
        self.theme_changed.emit(self.palette)

    def set_reduce_motion(self, enabled: bool):
        self._reduce_motion = bool(enabled)
        self._save_prefs()
        self.motion_changed.emit(self._reduce_motion)

    def duration(self, ms: int) -> int:
        if self._reduce_motion or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return 0
        return max(0, int(ms))


_THEME_MANAGER: ThemeManager | None = None


def get_theme_manager() -> ThemeManager:
    global _THEME_MANAGER
    if _THEME_MANAGER is None:
        _THEME_MANAGER = ThemeManager()
    return _THEME_MANAGER
