"""
KaioScale Apple HIG Design System Tokens — Single Source of Truth.

Adjust all colors, radii, typography scale, 8-pt spacing grid, and animation
timings from this single file. Both Dark and Light themes, QSS stylesheet,
pyqtgraph charts, and OpenGL 3D viewport read strictly from these tokens.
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
# Typography Scale (SF Pro / Inter Variable style, 8-pt rhythm, tabular digits)
# ---------------------------------------------------------------------------
FONT_FAMILY_PRIMARY = "Inter"
FONT_FAMILY_FALLBACKS = ("Segoe UI Variable", "Segoe UI", "Arial")

TYPE_LARGE_TITLE = 34
TYPE_TITLE = 22
TYPE_HEADLINE = 17
TYPE_BODY = 15
TYPE_SUBBODY = 13
TYPE_CAPTION = 12

# ---------------------------------------------------------------------------
# 8-pt Spatial Grid & Radii (Apple HIG squircle-inspired hierarchy)
# ---------------------------------------------------------------------------
SPACE_1 = 8
SPACE_2 = 16
SPACE_3 = 24
SPACE_4 = 32

RADIUS_CONTROL = 12
RADIUS_CARD = 20
RADIUS_MODAL = 28

# ---------------------------------------------------------------------------
# Motion & 60 FPS Easing Tokens (ms)
# ---------------------------------------------------------------------------
DUR_MICRO_MS = 150
DUR_VIEW_MS = 320
DUR_STAGGER_MS = 40
DUR_CHART_DRAW_MS = 780
DUR_MORPH_MS = 320


@dataclass(frozen=True)
class ThemePalette:
    name: Literal["dark", "light"]
    is_dark: bool

    # Surfaces
    bg_window: str
    bg_window_glass: str
    bg_surface: str
    bg_card: str
    bg_card_hover: str
    bg_control: str
    bg_control_hover: str
    bg_control_disabled: str
    bg_table_alt: str
    bg_table_header: str
    bg_sidebar: str
    bg_toast: str

    # Borders & Hairlines (minimal, space-driven hierarchy)
    border_subtle: str
    border_card: str
    border_control: str
    border_focus: str

    # Text (WCAG AA compliant)
    text_primary: str
    text_secondary: str
    text_muted: str
    text_disabled: str
    text_on_accent: str

    # Brand & Semantic Accents (used sparingly)
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    cyan: str
    success: str
    success_soft: str
    warning: str
    warning_soft: str
    error: str
    error_soft: str

    # Charts & 3D Viewport
    chart_bg: str
    chart_grid: str
    chart_axis: str
    chart_series: tuple[str, ...]
    viewport_bg_top: str
    viewport_bg_bottom: str


DARK_TOKENS = ThemePalette(
    name="dark",
    is_dark=True,
    bg_window="#0B0B0F",
    bg_window_glass="rgba(11, 11, 15, 238)",
    bg_surface="#121217",
    bg_card="#16161C",
    bg_card_hover="#1C1C24",
    bg_control="#1E1E26",
    bg_control_hover="#272731",
    bg_control_disabled="#131318",
    bg_table_alt="#1A1A22",
    bg_table_header="#14141A",
    bg_sidebar="rgba(20, 20, 26, 224)",
    bg_toast="rgba(28, 28, 36, 245)",
    border_subtle="rgba(255, 255, 255, 0.06)",
    border_card="rgba(255, 255, 255, 0.09)",
    border_control="rgba(255, 255, 255, 0.13)",
    border_focus="#0A84FF",
    text_primary="#F5F5F7",
    text_secondary="#B8B8C2",
    text_muted="#868690",
    text_disabled="#55555F",
    text_on_accent="#FFFFFF",
    accent="#0A84FF",
    accent_hover="#2E96FF",
    accent_pressed="#006CE0",
    accent_soft="rgba(10, 132, 255, 0.16)",
    cyan="#32D7EE",
    success="#30D158",
    success_soft="rgba(48, 209, 88, 0.16)",
    warning="#FF9F0A",
    warning_soft="rgba(255, 159, 10, 0.16)",
    error="#FF453A",
    error_soft="rgba(255, 69, 58, 0.16)",
    chart_bg="#121217",
    chart_grid="#262630",
    chart_axis="#8E8E98",
    chart_series=("#0A84FF", "#30D158", "#FF9F0A", "#BF5AF2", "#FF453A", "#32D7EE"),
    viewport_bg_top="#0E1017",
    viewport_bg_bottom="#090A0E",
)

LIGHT_TOKENS = ThemePalette(
    name="light",
    is_dark=False,
    bg_window="#F5F5F7",
    bg_window_glass="rgba(245, 245, 247, 242)",
    bg_surface="#FFFFFF",
    bg_card="#FFFFFF",
    bg_card_hover="#F9F9FB",
    bg_control="#ECEEF2",
    bg_control_hover="#E2E5EC",
    bg_control_disabled="#F2F2F5",
    bg_table_alt="#F7F8FA",
    bg_table_header="#F1F2F6",
    bg_sidebar="rgba(255, 255, 255, 232)",
    bg_toast="rgba(255, 255, 255, 248)",
    border_subtle="rgba(0, 0, 0, 0.06)",
    border_card="rgba(0, 0, 0, 0.09)",
    border_control="rgba(0, 0, 0, 0.14)",
    border_focus="#007AFF",
    text_primary="#1D1D1F",
    text_secondary="#4A4A4F",
    text_muted="#6E6E73",
    text_disabled="#AEAEB2",
    text_on_accent="#FFFFFF",
    accent="#007AFF",
    accent_hover="#0066D6",
    accent_pressed="#0055B3",
    accent_soft="rgba(0, 122, 255, 0.12)",
    cyan="#0891B2",
    success="#1D9A36",
    success_soft="rgba(29, 154, 54, 0.12)",
    warning="#C47400",
    warning_soft="rgba(196, 116, 0, 0.13)",
    error="#D70015",
    error_soft="rgba(215, 0, 21, 0.12)",
    chart_bg="#FFFFFF",
    chart_grid="#E5E5EA",
    chart_axis="#6E6E73",
    chart_series=("#007AFF", "#1D9A36", "#D97706", "#8944AB", "#D70015", "#0891B2"),
    viewport_bg_top="#ECEFF4",
    viewport_bg_bottom="#DDE3EC",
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

    # Guard against module-import-time calls before QApplication is constructed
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
    """Create crisp SF-like font with tabular numerals (tnum) enabled."""
    fam = load_app_fonts()
    f = QFont(fam, size_pt)
    f.setWeight(weight)
    try:
        f.setFeature(QFont.Tag(b"tnum"), 1)
    except Exception:
        pass
    return f


def detect_windows_theme() -> Literal["dark", "light"]:
    """Read Windows 10/11 AppsUseLightTheme preference cleanly (defaults to 'dark')."""
    if os.name != "nt":
        return "dark"
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if int(val) == 1 else "dark"
    except Exception:
        return "dark"


def _settings_path() -> Path:
    return get_data_root() / "ui_settings.json"


class ThemeManager(QObject):
    """Central reactive manager for theme mode (auto/dark/light) and Reduce Motion accessibility."""

    theme_changed = Signal(object)   # ThemePalette
    motion_changed = Signal(bool)    # reduce_motion

    def __init__(self):
        super().__init__()
        self._mode: Literal["auto", "dark", "light"] = "dark"
        self._reduce_motion: bool = False
        self._load_settings()

    def _load_settings(self):
        p = _settings_path()
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                m = str(data.get("theme_mode", "auto")).lower()
                if m in ("auto", "dark", "light"):
                    self._mode = m  # type: ignore[assignment]
                self._reduce_motion = bool(data.get("reduce_motion", False))
                return
            except Exception:
                pass
        # Default to auto (follows Windows dark/light preference cleanly!)
        self._mode = "auto"
        self._reduce_motion = False

    def _save_settings(self):
        try:
            _settings_path().write_text(
                json.dumps(
                    {"theme_mode": self._mode, "reduce_motion": self._reduce_motion},
                    indent=2,
                ),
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
        return LIGHT_TOKENS if resolved == "light" else DARK_TOKENS

    def set_mode(self, mode: Literal["auto", "dark", "light"]) -> ThemePalette:
        if mode not in ("auto", "dark", "light"):
            mode = "auto"
        self._mode = mode
        self._save_settings()
        pal = self.palette
        self.theme_changed.emit(pal)
        return pal

    def set_reduce_motion(self, enabled: bool) -> None:
        self._reduce_motion = bool(enabled)
        self._save_settings()
        self.motion_changed.emit(self._reduce_motion)

    def duration(self, base_ms: int) -> int:
        """Return 0 ms when Reduce Motion is enabled or running in headless tests."""
        if self._reduce_motion or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return 0
        return int(base_ms)


_MANAGER_SINGLETON: ThemeManager | None = None


def get_theme_manager() -> ThemeManager:
    global _MANAGER_SINGLETON
    if _MANAGER_SINGLETON is None:
        _MANAGER_SINGLETON = ThemeManager()
    return _MANAGER_SINGLETON
