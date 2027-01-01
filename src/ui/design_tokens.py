"""
KaioScale Liquid Glass Design System Tokens — SINGLE SOURCE OF TRUTH.

Modify ALL colors, themes ("Pietra & Salvia", "Oceano", "Grafite"), ambient mesh blobs,
liquid-glass transparency/blur/effects, radii, shadows, typography scale, 8-pt grid,
and 60 fps animation timings from this single file.
Both Light and Dark variants of every theme, QSS stylesheet, pyqtgraph charts,
OpenGL 3D viewport, SVG brand logo, and custom widgets read strictly from these tokens.
"""
from __future__ import annotations

import json
import os
import sys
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
FONT_FAMILY_FALLBACKS = ("SF Pro Display", ".AppleSystemUIFont", "Plus Jakarta Sans", "Helvetica Neue", "Segoe UI", "Arial")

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

# Frameless window caption & resize geometry tokens
WIN_RESIZE_BORDER_PX = 7
WIN_CAPTION_BTN_W = 34
WIN_CAPTION_BTN_H = 28
STATUS_BAR_HEIGHT = 32

# ---------------------------------------------------------------------------
# Motion & 60 FPS Easing Tokens (ms)
# ---------------------------------------------------------------------------
DUR_MICRO_MS = 155
DUR_VIEW_MS = 340
DUR_STAGGER_MS = 45
DUR_CHART_DRAW_MS = 760
DUR_MORPH_MS = 320
DRIFT_CYCLE_S = 54.0  # Ultra-slow organic liquid aura drift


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


def relative_luminance(col: QColor | str) -> float:
    """WCAG 2.1 relative luminance (0.0 pure black .. 1.0 pure white)."""
    c = parse_color(col) if isinstance(col, str) else col

    def _lin(ch: float) -> float:
        return ch / 12.92 if ch <= 0.03928 else ((ch + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(c.redF()) + 0.7152 * _lin(c.greenF()) + 0.0722 * _lin(c.blueF())


def contrast_ratio(fg: QColor | str, bg: QColor | str) -> float:
    """WCAG 2.1 contrast ratio between two colors (1.0 .. 21.0; AA normal >= 4.5)."""
    l1 = relative_luminance(fg)
    l2 = relative_luminance(bg)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def blend_over(fg: QColor | str, bg: QColor | str) -> QColor:
    """Alpha-composite `fg` over opaque `bg` to compute the effective perceived surface color."""
    c_fg = parse_color(fg) if isinstance(fg, str) else fg
    c_bg = parse_color(bg) if isinstance(bg, str) else bg
    a = c_fg.alphaF()
    r = int(round(c_fg.red() * a + c_bg.red() * (1.0 - a)))
    g = int(round(c_fg.green() * a + c_bg.green() * (1.0 - a)))
    b = int(round(c_fg.blue() * a + c_bg.blue() * (1.0 - a)))
    return QColor(r, g, b, 255)


@dataclass(frozen=True)
class ThemePalette:
    name: Literal["light", "dark"]
    theme_id: str
    theme_label: str
    is_dark: bool

    # Background canvas & 5 blurred organic aura blobs (hex)
    bg_canvas: str
    blob_1: str
    blob_2: str
    blob_3: str
    blob_4: str
    blob_5: str

    # Frosted / Liquid Glass Surfaces (CSS rgba strings, parsed cleanly by parse_color)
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

    # Typography (strictly WCAG AA compliant on Light, Dark & translucent glass)
    text_primary: str
    text_secondary: str
    text_muted: str
    text_disabled: str
    text_on_accent: str

    # Refined Primary Accent + Harmonized Secondary & Desaturated Semantic States
    accent: str
    accent_start: str
    accent_end: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    indigo: str        # Harmonized slate/secondary accent slot (used for switches & secondary highlights)
    indigo_end: str
    indigo_soft: str
    cyan: str          # Subtle water-tint accent for hydro/3D waterline & data glyphs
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


# ===========================================================================
# THEME 1 (DEFAULT): "Pietra & Salvia" — Warm Stone Neutrals + Sea-Glass Sage
# ===========================================================================
STONE_SAGE_LIGHT = ThemePalette(
    name="light",
    theme_id="stone_sage",
    theme_label="Pietra & Salvia",
    is_dark=False,
    bg_canvas="#E4E2DC",
    blob_1="#D3DFD9",  # pale sea-glass eucalyptus mist
    blob_2="#E9E4D8",  # warm honed limestone ivory
    blob_3="#C5DBD5",  # serene sage-water tint
    blob_4="#DDD9CF",  # soft river-pebble stone
    blob_5="#F4F3EE",  # warm muted ivory halo
    bg_window="#E4E2DC",
    bg_window_glass="rgba(244, 243, 238, 214)",
    bg_shell_fill="rgba(252, 251, 248, 66)",
    bg_shell_border="rgba(255, 255, 255, 195)",
    bg_surface="rgba(252, 251, 248, 138)",
    bg_card="rgba(251, 250, 246, 174)",
    glass_fill_top="rgba(253, 252, 249, 202)",
    glass_fill_bottom="rgba(244, 242, 236, 152)",
    glass_border="rgba(255, 255, 255, 198)",
    glass_inner_light="rgba(255, 255, 255, 240)",
    glass_shadow_outer="rgba(48, 54, 52, 22)",
    glass_shadow_inner="rgba(34, 40, 38, 15)",
    bg_card_hover="rgba(254, 253, 250, 218)",
    bg_control="rgba(252, 251, 248, 162)",
    bg_control_hover="rgba(255, 255, 253, 226)",
    bg_control_disabled="rgba(232, 230, 224, 132)",
    bg_table_alt="rgba(255, 255, 252, 92)",
    bg_table_header="rgba(245, 243, 237, 130)",
    bg_sidebar="rgba(250, 249, 245, 135)",
    bg_pill_active="#FFFFFF",
    bg_toast="rgba(252, 251, 248, 242)",
    border_subtle="rgba(76, 82, 78, 0.13)",
    border_card="rgba(255, 255, 255, 0.78)",
    border_control="rgba(76, 82, 78, 0.22)",
    border_focus="#2D7869",
    text_primary="#232625",     # soft deep anthracite (never harsh pure black; >13:1 contrast)
    text_secondary="#4B514F",   # warm graphite-stone (>7.1:1 WCAG AAA)
    text_muted="#5C6360",       # balanced muted stone (>5.3:1 WCAG AA on glass!)
    text_disabled="#989E9B",
    text_on_accent="#FFFFFF",
    accent="#2D7869",           # refined sea-glass sage/teal (5.1:1 vs white!)
    accent_start="#2A7263",
    accent_end="#479584",
    accent_hover="#338574",
    accent_pressed="#215B4F",
    accent_soft="rgba(45, 120, 105, 0.14)",
    indigo="#4B6773",           # calm mineral slate-blue secondary
    indigo_end="#668491",
    indigo_soft="rgba(75, 103, 115, 0.14)",
    cyan="#4B8F9A",             # quiet coastal sea-glass water accent
    success="#357F5E",          # desaturated botanical green
    success_soft="rgba(53, 127, 94, 0.14)",
    warning="#AD7433",          # desaturated warm ochre/amber
    warning_soft="rgba(173, 116, 51, 0.15)",
    error="#B84F4E",            # desaturated muted coral-red
    error_soft="rgba(184, 79, 78, 0.14)",
    gauge_track="#D2D5CE",      # soft warm stone ring track
    bar_inactive="#C6CCC6",     # calm sage-stone pill bar
    chart_bg="rgba(255, 255, 255, 0)",
    chart_grid="#D4D6CE",
    chart_axis="#555C59",
    chart_series=("#2D7869", "#4B6773", "#8E7B64", "#B85D57", "#538E7C", "#667A8E", "#9B6D9A", "#B88438"),
    viewport_bg_top="rgba(244, 243, 238, 170)",
    viewport_bg_bottom="rgba(232, 234, 229, 200)",
)

STONE_SAGE_DARK = ThemePalette(
    name="dark",
    theme_id="stone_sage",
    theme_label="Pietra & Salvia",
    is_dark=True,
    bg_canvas="#13161A",        # deep graphite with refined blue-gray sheen
    blob_1="#1D3330",           # deep sea-glass pine
    blob_2="#1C2632",           # cool blue-gray graphite reflection
    blob_3="#223836",           # muted teal shadow
    blob_4="#242930",           # smoky stone charcoal
    blob_5="#1A2026",           # soft graphite halo
    bg_window="#13161A",
    bg_window_glass="rgba(20, 24, 29, 224)",
    bg_shell_fill="rgba(255, 255, 255, 13)",
    bg_shell_border="rgba(220, 232, 236, 38)",
    bg_surface="rgba(27, 32, 38, 178)",
    bg_card="rgba(32, 38, 45, 172)",
    glass_fill_top="rgba(42, 49, 58, 182)",
    glass_fill_bottom="rgba(26, 31, 37, 156)",
    glass_border="rgba(224, 236, 238, 42)",
    glass_inner_light="rgba(236, 246, 246, 64)",
    glass_shadow_outer="rgba(0, 0, 0, 74)",
    glass_shadow_inner="rgba(0, 0, 0, 48)",
    bg_card_hover="rgba(50, 58, 68, 198)",
    bg_control="rgba(40, 47, 56, 178)",
    bg_control_hover="rgba(54, 63, 75, 212)",
    bg_control_disabled="rgba(24, 28, 34, 134)",
    bg_table_alt="rgba(255, 255, 255, 9)",
    bg_table_header="rgba(255, 255, 255, 14)",
    bg_sidebar="rgba(30, 36, 43, 170)",
    bg_pill_active="#EEF2F1",
    bg_toast="rgba(31, 37, 44, 244)",
    border_subtle="rgba(225, 236, 238, 0.08)",
    border_card="rgba(225, 236, 238, 0.14)",
    border_control="rgba(225, 236, 238, 0.17)",
    border_focus="#5CB8A5",
    text_primary="#EFF2F0",     # soft warm ivory-white (>13:1 on dark glass)
    text_secondary="#BCC5C3",   # cool stone silver (>8.3:1)
    text_muted="#8F9B99",       # WCAG AA (>5.1:1 on dark glass!)
    text_disabled="#5B6466",
    text_on_accent="#FFFFFF",
    accent="#5CB8A5",           # luminous sea-glass sage for strokes/text
    accent_start="#2D7A6B",     # WCAG AA >= 4.9:1 with pure white button text!
    accent_end="#429685",
    accent_hover="#368A79",
    accent_pressed="#236356",
    accent_soft="rgba(92, 184, 165, 0.18)",
    indigo="#587A8A",           # blue-slate graphite secondary
    indigo_end="#7498A8",
    indigo_soft="rgba(88, 122, 138, 0.22)",
    cyan="#62AEBA",             # calm water reflection
    success="#53B084",          # desaturated sage green
    success_soft="rgba(83, 176, 132, 0.18)",
    warning="#D19A56",          # desaturated warm amber
    warning_soft="rgba(209, 154, 86, 0.18)",
    error="#D46F6D",            # desaturated muted coral
    error_soft="rgba(212, 111, 109, 0.18)",
    gauge_track="#313942",
    bar_inactive="#3A434E",
    chart_bg="rgba(20, 24, 29, 0)",
    chart_grid="#2D353E",
    chart_axis="#9AA6A8",
    chart_series=("#5CB8A5", "#7DA3B8", "#BFA88A", "#D47B74", "#74C4AE", "#8EA3BD", "#C291C4", "#D9A452"),
    viewport_bg_top="#1B2128",
    viewport_bg_bottom="#14181E",
)


# ===========================================================================
# THEME 2: "Oceano" — Blu Ardesia + Azzurro Polvere
# ===========================================================================
OCEAN_LIGHT = ThemePalette(
    name="light",
    theme_id="ocean",
    theme_label="Oceano",
    is_dark=False,
    bg_canvas="#E1E6EE",
    blob_1="#C9DAEA",  # powder sky blue
    blob_2="#DCE3ED",  # pale fjord mist
    blob_3="#C2D5E6",  # soft glacier slate
    blob_4="#D4DCE8",  # cool coastal stone
    blob_5="#F2F5F9",  # crisp airy frost halo
    bg_window="#E1E6EE",
    bg_window_glass="rgba(241, 245, 250, 214)",
    bg_shell_fill="rgba(250, 252, 255, 68)",
    bg_shell_border="rgba(255, 255, 255, 200)",
    bg_surface="rgba(250, 252, 255, 140)",
    bg_card="rgba(249, 251, 255, 176)",
    glass_fill_top="rgba(252, 253, 255, 204)",
    glass_fill_bottom="rgba(240, 244, 250, 154)",
    glass_border="rgba(255, 255, 255, 200)",
    glass_inner_light="rgba(255, 255, 255, 242)",
    glass_shadow_outer="rgba(42, 58, 82, 22)",
    glass_shadow_inner="rgba(30, 44, 66, 15)",
    bg_card_hover="rgba(254, 255, 255, 220)",
    bg_control="rgba(250, 252, 255, 165)",
    bg_control_hover="rgba(255, 255, 255, 228)",
    bg_control_disabled="rgba(226, 232, 240, 134)",
    bg_table_alt="rgba(255, 255, 255, 92)",
    bg_table_header="rgba(241, 245, 251, 132)",
    bg_sidebar="rgba(248, 250, 254, 136)",
    bg_pill_active="#FFFFFF",
    bg_toast="rgba(251, 253, 255, 244)",
    border_subtle="rgba(64, 82, 108, 0.13)",
    border_card="rgba(255, 255, 255, 0.80)",
    border_control="rgba(64, 82, 108, 0.22)",
    border_focus="#346890",
    text_primary="#1E2630",
    text_secondary="#475464",
    text_muted="#5A6778",
    text_disabled="#95A0AE",
    text_on_accent="#FFFFFF",
    accent="#346890",           # refined slate-ocean blue (5.9:1 vs white!)
    accent_start="#2F6188",
    accent_end="#5389B3",
    accent_hover="#3A739E",
    accent_pressed="#254E6E",
    accent_soft="rgba(52, 104, 144, 0.14)",
    indigo="#517494",           # powder-slate secondary
    indigo_end="#7498B8",
    indigo_soft="rgba(81, 116, 148, 0.15)",
    cyan="#4B92B3",
    success="#378064",
    success_soft="rgba(55, 128, 100, 0.14)",
    warning="#B07938",
    warning_soft="rgba(176, 121, 56, 0.15)",
    error="#B85256",
    error_soft="rgba(184, 82, 86, 0.14)",
    gauge_track="#CFD8E2",
    bar_inactive="#C3CFDC",
    chart_bg="rgba(255, 255, 255, 0)",
    chart_grid="#CFD8E4",
    chart_axis="#526072",
    chart_series=("#346890", "#6186A8", "#478A86", "#B86266", "#7689B0", "#8A7D68", "#9E6C9C", "#B8843E"),
    viewport_bg_top="rgba(241, 245, 251, 172)",
    viewport_bg_bottom="rgba(227, 234, 244, 202)",
)

OCEAN_DARK = ThemePalette(
    name="dark",
    theme_id="ocean",
    theme_label="Oceano",
    is_dark=True,
    bg_canvas="#0F151D",
    blob_1="#1A2E44",
    blob_2="#1F344A",
    blob_3="#172A3E",
    blob_4="#222E40",
    blob_5="#172230",
    bg_window="#0F151D",
    bg_window_glass="rgba(17, 24, 34, 224)",
    bg_shell_fill="rgba(230, 242, 255, 13)",
    bg_shell_border="rgba(210, 230, 250, 38)",
    bg_surface="rgba(24, 33, 46, 178)",
    bg_card="rgba(29, 40, 55, 174)",
    glass_fill_top="rgba(38, 52, 71, 184)",
    glass_fill_bottom="rgba(23, 32, 45, 158)",
    glass_border="rgba(210, 230, 250, 44)",
    glass_inner_light="rgba(226, 242, 255, 66)",
    glass_shadow_outer="rgba(0, 0, 0, 76)",
    glass_shadow_inner="rgba(0, 0, 0, 50)",
    bg_card_hover="rgba(46, 62, 84, 200)",
    bg_control="rgba(36, 49, 67, 180)",
    bg_control_hover="rgba(49, 66, 90, 214)",
    bg_control_disabled="rgba(20, 28, 39, 134)",
    bg_table_alt="rgba(255, 255, 255, 9)",
    bg_table_header="rgba(255, 255, 255, 14)",
    bg_sidebar="rgba(26, 36, 50, 172)",
    bg_pill_active="#ECF3FA",
    bg_toast="rgba(26, 36, 50, 244)",
    border_subtle="rgba(210, 230, 250, 0.08)",
    border_card="rgba(210, 230, 250, 0.14)",
    border_control="rgba(210, 230, 250, 0.18)",
    border_focus="#76B0DB",
    text_primary="#EDF3F9",
    text_secondary="#B8C8D8",
    text_muted="#8A9EB3",
    text_disabled="#546578",
    text_on_accent="#FFFFFF",
    accent="#72ACDA",           # luminous powder-blue for strokes/labels
    accent_start="#316791",     # WCAG AA >= 5.7:1 with white text
    accent_end="#4B86B3",
    accent_hover="#3A75A3",
    accent_pressed="#265173",
    accent_soft="rgba(114, 172, 218, 0.19)",
    indigo="#5F86A8",
    indigo_end="#80A7C9",
    indigo_soft="rgba(95, 134, 168, 0.22)",
    cyan="#6BB8D6",
    success="#57B58C",
    success_soft="rgba(87, 181, 140, 0.18)",
    warning="#D49E5A",
    warning_soft="rgba(212, 158, 90, 0.18)",
    error="#D67377",
    error_soft="rgba(214, 115, 119, 0.18)",
    gauge_track="#2A384A",
    bar_inactive="#334459",
    chart_bg="rgba(17, 24, 34, 0)",
    chart_grid="#293749",
    chart_axis="#93A8BE",
    chart_series=("#72ACDA", "#5CB8A5", "#94A3C8", "#D67C7E", "#84C5DF", "#BFA98B", "#C694C8", "#DCA758"),
    viewport_bg_top="#172230",
    viewport_bg_bottom="#111924",
)


# ===========================================================================
# THEME 3: "Grafite" — Monocromatico Architettonico + Accento Argento-Ghiaccio
# ===========================================================================
GRAPHITE_LIGHT = ThemePalette(
    name="light",
    theme_id="graphite",
    theme_label="Grafite",
    is_dark=False,
    bg_canvas="#E3E5E8",
    blob_1="#D3D7DC",
    blob_2="#E1E3E6",
    blob_3="#CCD2DA",  # cool ice-silver frost
    blob_4="#D9DCE0",
    blob_5="#F4F5F7",
    bg_window="#E3E5E8",
    bg_window_glass="rgba(243, 244, 246, 214)",
    bg_shell_fill="rgba(255, 255, 255, 68)",
    bg_shell_border="rgba(255, 255, 255, 202)",
    bg_surface="rgba(252, 253, 254, 140)",
    bg_card="rgba(251, 252, 253, 176)",
    glass_fill_top="rgba(254, 254, 255, 206)",
    glass_fill_bottom="rgba(242, 244, 247, 156)",
    glass_border="rgba(255, 255, 255, 204)",
    glass_inner_light="rgba(255, 255, 255, 244)",
    glass_shadow_outer="rgba(38, 42, 48, 22)",
    glass_shadow_inner="rgba(26, 30, 36, 15)",
    bg_card_hover="rgba(255, 255, 255, 222)",
    bg_control="rgba(251, 252, 253, 166)",
    bg_control_hover="rgba(255, 255, 255, 228)",
    bg_control_disabled="rgba(229, 231, 235, 134)",
    bg_table_alt="rgba(255, 255, 255, 92)",
    bg_table_header="rgba(242, 244, 246, 132)",
    bg_sidebar="rgba(249, 250, 251, 136)",
    bg_pill_active="#FFFFFF",
    bg_toast="rgba(252, 253, 254, 244)",
    border_subtle="rgba(68, 74, 84, 0.13)",
    border_card="rgba(255, 255, 255, 0.80)",
    border_control="rgba(68, 74, 84, 0.22)",
    border_focus="#434C59",
    text_primary="#202328",
    text_secondary="#4B505A",
    text_muted="#5E646F",
    text_disabled="#969CA6",
    text_on_accent="#FFFFFF",
    accent="#434C59",           # deep architectural graphite-silver (8.4:1 vs white!)
    accent_start="#39414D",
    accent_end="#626D7D",
    accent_hover="#485261",
    accent_pressed="#2D333D",
    accent_soft="rgba(67, 76, 89, 0.13)",
    indigo="#5F6B7A",           # frosted ice-slate secondary
    indigo_end="#8492A3",
    indigo_soft="rgba(95, 107, 122, 0.14)",
    cyan="#6E8296",
    success="#3C7E62",
    success_soft="rgba(60, 126, 98, 0.14)",
    warning="#AA7638",
    warning_soft="rgba(170, 118, 56, 0.15)",
    error="#B55252",
    error_soft="rgba(181, 82, 82, 0.14)",
    gauge_track="#D2D5DA",
    bar_inactive="#C5C9D0",
    chart_bg="rgba(255, 255, 255, 0)",
    chart_grid="#D3D6DC",
    chart_axis="#555B66",
    chart_series=("#434C59", "#788596", "#4D7C72", "#AE5F5E", "#8D96A3", "#646B75", "#8B6C94", "#A87E40"),
    viewport_bg_top="rgba(243, 244, 247, 172)",
    viewport_bg_bottom="rgba(231, 234, 239, 202)",
)

GRAPHITE_DARK = ThemePalette(
    name="dark",
    theme_id="graphite",
    theme_label="Grafite",
    is_dark=True,
    bg_canvas="#111317",
    blob_1="#232830",
    blob_2="#282E38",
    blob_3="#1F252E",
    blob_4="#24272D",
    blob_5="#1B1F25",
    bg_window="#111317",
    bg_window_glass="rgba(19, 21, 26, 226)",
    bg_shell_fill="rgba(235, 240, 248, 12)",
    bg_shell_border="rgba(220, 228, 240, 38)",
    bg_surface="rgba(27, 30, 36, 180)",
    bg_card="rgba(33, 37, 44, 174)",
    glass_fill_top="rgba(45, 50, 59, 184)",
    glass_fill_bottom="rgba(27, 30, 36, 158)",
    glass_border="rgba(222, 230, 242, 44)",
    glass_inner_light="rgba(238, 244, 252, 66)",
    glass_shadow_outer="rgba(0, 0, 0, 78)",
    glass_shadow_inner="rgba(0, 0, 0, 52)",
    bg_card_hover="rgba(53, 59, 69, 202)",
    bg_control="rgba(42, 46, 55, 180)",
    bg_control_hover="rgba(57, 63, 74, 216)",
    bg_control_disabled="rgba(23, 25, 30, 134)",
    bg_table_alt="rgba(255, 255, 255, 9)",
    bg_table_header="rgba(255, 255, 255, 14)",
    bg_sidebar="rgba(30, 33, 40, 172)",
    bg_pill_active="#EFF2F6",
    bg_toast="rgba(30, 34, 40, 244)",
    border_subtle="rgba(222, 230, 242, 0.08)",
    border_card="rgba(222, 230, 242, 0.14)",
    border_control="rgba(222, 230, 242, 0.18)",
    border_focus="#B5C2D4",
    text_primary="#F1F3F6",
    text_secondary="#BEC4CE",
    text_muted="#9199A6",
    text_disabled="#5C626D",
    text_on_accent="#FFFFFF",
    accent="#B8C5D6",           # luminous ice-silver highlight for strokes/text
    accent_start="#4D5868",     # WCAG AA >= 6.8:1 with pure white button text!
    accent_end="#6C7A8E",
    accent_hover="#5A677A",
    accent_pressed="#3D4654",
    accent_soft="rgba(184, 197, 214, 0.18)",
    indigo="#7A889C",
    indigo_end="#9CA9BC",
    indigo_soft="rgba(122, 136, 156, 0.22)",
    cyan="#9AB0C6",
    success="#5CB38A",
    success_soft="rgba(92, 179, 138, 0.18)",
    warning="#CFA062",
    warning_soft="rgba(207, 160, 98, 0.18)",
    error="#D47676",
    error_soft="rgba(212, 118, 118, 0.18)",
    gauge_track="#313640",
    bar_inactive="#3B414D",
    chart_bg="rgba(19, 21, 26, 0)",
    chart_grid="#2E333C",
    chart_axis="#9CA4B2",
    chart_series=("#B8C5D6", "#7E93AC", "#68B099", "#D47E7E", "#99A3B0", "#BFA98B", "#C294C8", "#D6A558"),
    viewport_bg_top="#1B1F25",
    viewport_bg_bottom="#13161B",
)

# Registry of the 3 selectable color themes + backward-compatible aliases
COLOR_THEMES: dict[str, tuple[ThemePalette, ThemePalette]] = {
    "stone_sage": (STONE_SAGE_LIGHT, STONE_SAGE_DARK),
    "ocean": (OCEAN_LIGHT, OCEAN_DARK),
    "graphite": (GRAPHITE_LIGHT, GRAPHITE_DARK),
}

COLOR_THEME_META: list[tuple[str, str, str]] = [
    ("stone_sage", "Pietra & Salvia", "Neutri caldi pietra e accento verde-acqua salvia"),
    ("ocean", "Oceano", "Blu ardesia e riflessi azzurro polvere"),
    ("graphite", "Grafite", "Monocromatico architettonico con argento-ghiaccio"),
]

LIGHT_TOKENS = STONE_SAGE_LIGHT
DARK_TOKENS = STONE_SAGE_DARK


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


_OS_POLL_CACHE: dict[str, tuple[float, object]] = {}


def _read_macos_default(domain: str, key: str) -> str | None:
    """Zero-subprocess macOS preference reader via stdlib `plistlib` (<0.05 ms, zero UI stutter)."""
    if sys.platform != "darwin":
        return None
    try:
        import plistlib

        prefs_dir = Path.home() / "Library" / "Preferences"
        plist_name = ".GlobalPreferences.plist" if domain == "-g" else f"{domain}.plist"
        p = prefs_dir / plist_name
        if not p.is_file():
            return None
        data = plistlib.loads(p.read_bytes())
        if key not in data:
            return None
        val = data[key]
        if isinstance(val, bool):
            return "1" if val else "0"
        return str(val).strip()
    except Exception:
        return None


def detect_windows_theme() -> Literal["dark", "light"]:
    """Query OS Light/Dark polarity (macOS AppleInterfaceStyle / Windows registry) with 2.0 s TTL cache."""
    import time as _t
    now = _t.monotonic()
    hit = _OS_POLL_CACHE.get("theme")
    if hit is not None and (now - hit[0]) < 10.0:
        return hit[1]  # type: ignore[return-value]
    res: Literal["dark", "light"] = "light"
    if sys.platform == "darwin":
        val = _read_macos_default("-g", "AppleInterfaceStyle")
        res = "dark" if (val and val.lower() == "dark") else "light"
    elif os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                res = "light" if int(val) == 1 else "dark"
        except Exception:
            res = "light"
    _OS_POLL_CACHE["theme"] = (now, res)
    return res


def detect_windows_transparency_enabled() -> bool:
    """Query OS transparency preference (macOS Reduce Transparency / Windows EnableTransparency)."""
    import time as _t
    now = _t.monotonic()
    hit = _OS_POLL_CACHE.get("trans")
    if hit is not None and (now - hit[0]) < 10.0:
        return bool(hit[1])
    res = True
    if sys.platform == "darwin":
        val = _read_macos_default("com.apple.universalaccess", "reduceTransparency")
        res = (val != "1")
    elif os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "EnableTransparency")
                res = int(val) != 0
        except Exception:
            res = True
    _OS_POLL_CACHE["trans"] = (now, res)
    return res


def detect_windows_high_contrast() -> bool:
    """Query OS High Contrast preference (macOS Increase Contrast / Windows SPI_GETHIGHCONTRAST)."""
    import time as _t
    now = _t.monotonic()
    hit = _OS_POLL_CACHE.get("hc")
    if hit is not None and (now - hit[0]) < 10.0:
        return bool(hit[1])
    res = False
    if sys.platform == "darwin":
        val = _read_macos_default("com.apple.universalaccess", "increaseContrast")
        res = (val == "1")
    elif os.name == "nt":
        try:
            import ctypes

            class HIGHCONTRASTW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", ctypes.c_uint),
                    ("dwFlags", ctypes.c_uint),
                    ("lpszDefaultScheme", ctypes.c_wchar_p),
                ]

            user32 = ctypes.windll.user32
            user32.SystemParametersInfoW.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
            user32.SystemParametersInfoW.restype = ctypes.c_int

            hc = HIGHCONTRASTW()
            hc.cbSize = ctypes.sizeof(HIGHCONTRASTW)
            ok = user32.SystemParametersInfoW(0x0042, hc.cbSize, ctypes.byref(hc), 0)
            if ok:
                res = bool(hc.dwFlags & 0x00000001)
        except Exception:
            res = False
    _OS_POLL_CACHE["hc"] = (now, res)
    return res


def _ui_prefs_path() -> Path:
    return get_data_root() / "ui_settings.json"


class ThemeManager(QObject):
    """
    Singleton managing:
      - Light / Dark / Auto Windows polarity
      - 3 curated color themes ("stone_sage" default, "ocean", "graphite")
      - Liquid Glass sliders (transparency 0..100, blur 0..100, fx_intensity 0..100, quality)
      - UI Mode ("easy" | "pro") & first-launch welcome flag
      - Reduce Motion accessibility
    """

    theme_changed = Signal(object)   # ThemePalette
    motion_changed = Signal(bool)    # reduce_motion
    glass_changed = Signal()         # transparency / blur / fx / quality updated

    DEFAULT_TRANSPARENCY = 36
    DEFAULT_BLUR = 62
    DEFAULT_DESKTOP_BLUR = 62
    DEFAULT_GLASS_TINT = 58
    DEFAULT_FX_INTENSITY = 72
    DEFAULT_QUALITY = "auto"

    def __init__(self):
        super().__init__()
        self._mode: Literal["auto", "dark", "light"] = "light"
        self._color_theme: str = "stone_sage"
        self._reduce_motion: bool = False
        self._transparency: int = self.DEFAULT_TRANSPARENCY
        self._blur_amount: int = self.DEFAULT_DESKTOP_BLUR
        self._glass_tint: int = self.DEFAULT_GLASS_TINT
        self._fx_intensity: int = self.DEFAULT_FX_INTENSITY
        self._quality: str = self.DEFAULT_QUALITY
        self._auto_quality_tier: str = "high"
        self._ui_mode: Literal["easy", "pro"] = "pro"
        self._welcome_shown: bool = False
        self._os_trans_override: bool | None = None
        self._os_hc_override: bool | None = None
        self._sampled_desktop_lum: float | None = None
        self._telemetry_layout: dict = {}
        self._load_prefs()

    def _load_prefs(self):
        p = _ui_prefs_path()
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if data.get("theme_mode") in ("auto", "dark", "light"):
                    self._mode = data["theme_mode"]
                if data.get("color_theme") in COLOR_THEMES:
                    self._color_theme = data["color_theme"]
                self._reduce_motion = bool(data.get("reduce_motion", False))
                self._transparency = max(0, min(100, int(data.get("transparency", self.DEFAULT_TRANSPARENCY))))
                db = data.get("desktop_blur", data.get("blur_amount", self.DEFAULT_DESKTOP_BLUR))
                self._blur_amount = max(0, min(100, int(db)))
                self._glass_tint = max(0, min(100, int(data.get("glass_tint", self.DEFAULT_GLASS_TINT))))
                self._fx_intensity = max(0, min(100, int(data.get("fx_intensity", self.DEFAULT_FX_INTENSITY))))
                if data.get("quality") in ("auto", "high", "medium", "low"):
                    self._quality = data["quality"]
                if data.get("ui_mode") in ("easy", "pro"):
                    self._ui_mode = data["ui_mode"]
                self._welcome_shown = bool(data.get("welcome_shown", False))
                tl = data.get("telemetry_layout")
                if isinstance(tl, dict):
                    self._telemetry_layout = dict(tl)
            except Exception:
                pass

    def _save_prefs(self):
        try:
            payload = {
                "theme_mode": self._mode,
                "color_theme": self._color_theme,
                "reduce_motion": self._reduce_motion,
                "transparency": self._transparency,
                "blur_amount": self._blur_amount,
                "desktop_blur": self._blur_amount,
                "glass_tint": self._glass_tint,
                "fx_intensity": self._fx_intensity,
                "quality": self._quality,
                "ui_mode": self._ui_mode,
                "welcome_shown": self._welcome_shown,
            }
            if self._telemetry_layout:
                payload["telemetry_layout"] = self._telemetry_layout
            _ui_prefs_path().write_text(
                json.dumps(payload, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    @property
    def telemetry_layout(self) -> dict:
        return dict(self._telemetry_layout)

    def set_telemetry_layout(self, layout: dict):
        if isinstance(layout, dict):
            self._telemetry_layout = dict(layout)
            self._save_prefs()

    @property
    def mode(self) -> Literal["auto", "dark", "light"]:
        return self._mode

    @property
    def color_theme(self) -> str:
        return self._color_theme

    @property
    def reduce_motion(self) -> bool:
        return self._reduce_motion

    @property
    def transparency(self) -> int:
        return self._transparency

    @property
    def is_forced_opaque(self) -> bool:
        trans_on = (
            self._os_trans_override
            if self._os_trans_override is not None
            else detect_windows_transparency_enabled()
        )
        hc_on = (
            self._os_hc_override
            if self._os_hc_override is not None
            else detect_windows_high_contrast()
        )
        return (not trans_on) or hc_on

    @property
    def effective_transparency(self) -> int:
        if self.is_forced_opaque:
            return 0
        return self._transparency

    @property
    def blur_amount(self) -> int:
        return self._blur_amount

    @property
    def desktop_blur(self) -> int:
        return self._blur_amount

    @property
    def glass_tint(self) -> int:
        return self._glass_tint

    @property
    def sampled_desktop_luminance(self) -> float:
        if self._sampled_desktop_lum is not None:
            return self._sampled_desktop_lum
        return 0.14 if self.palette.is_dark else 0.84

    @property
    def fx_intensity(self) -> int:
        return self._fx_intensity

    @property
    def quality(self) -> str:
        return self._quality

    @property
    def effective_quality(self) -> str:
        if self._quality in ("high", "medium", "low"):
            return self._quality
        return self._auto_quality_tier

    @property
    def ui_mode(self) -> Literal["easy", "pro"]:
        return self._ui_mode

    @property
    def welcome_shown(self) -> bool:
        return self._welcome_shown

    @property
    def palette(self) -> ThemePalette:
        resolved = detect_windows_theme() if self._mode == "auto" else self._mode
        light_p, dark_p = COLOR_THEMES.get(self._color_theme, (STONE_SAGE_LIGHT, STONE_SAGE_DARK))
        return dark_p if resolved == "dark" else light_p

    def set_mode(self, mode: Literal["auto", "dark", "light"]):
        if mode not in ("auto", "dark", "light"):
            return
        self._mode = mode
        self._save_prefs()
        self.theme_changed.emit(self.palette)

    def set_color_theme(self, theme_id: str):
        if theme_id not in COLOR_THEMES:
            return
        if theme_id == self._color_theme:
            return
        self._color_theme = theme_id
        self._save_prefs()
        self.theme_changed.emit(self.palette)

    def set_reduce_motion(self, enabled: bool):
        self._reduce_motion = bool(enabled)
        self._save_prefs()
        self.motion_changed.emit(self._reduce_motion)

    def set_transparency(self, pct: int, persist: bool = True):
        val = max(0, min(100, int(pct)))
        if val == self._transparency:
            return
        self._transparency = val
        if persist:
            self._save_prefs()
        self.glass_changed.emit()

    def set_blur_amount(self, pct: int, persist: bool = True):
        val = max(0, min(100, int(pct)))
        if val == self._blur_amount:
            return
        self._blur_amount = val
        if persist:
            self._save_prefs()
        self.glass_changed.emit()

    def set_desktop_blur(self, pct: int, persist: bool = True):
        self.set_blur_amount(pct, persist=persist)

    def set_glass_tint(self, pct: int, persist: bool = True):
        val = max(0, min(100, int(pct)))
        if val == self._glass_tint:
            return
        self._glass_tint = val
        if persist:
            self._save_prefs()
        self.glass_changed.emit()

    def set_os_accessibility_override(self, transparency_enabled: bool | None, high_contrast: bool | None):
        self._os_trans_override = transparency_enabled
        self._os_hc_override = high_contrast
        self.glass_changed.emit()

    def set_sampled_desktop_luminance(self, lum: float | None):
        if lum is None:
            if self._sampled_desktop_lum is not None:
                self._sampled_desktop_lum = None
                self.glass_changed.emit()
            return
        clamped = max(0.0, min(1.0, float(lum)))
        if self._sampled_desktop_lum is None or abs(clamped - self._sampled_desktop_lum) >= 0.05:
            self._sampled_desktop_lum = clamped
            self.glass_changed.emit()

    def compute_adaptive_scrim(self, desktop_lum: float | None = None) -> QColor:
        """
        Compute subtle readability scrim behind card content based on `effective_transparency`
        and real sampled desktop luminance (`0..1`).
        At 100% transparency with neutral desktop, scrim stays minimal (`alpha <= 18`);
        when a dark theme sits over a bright white desktop (or light theme over black desktop),
        automatically adds a protective micro-tint so text maintains WCAG AA >= 4.5:1.
        """
        pal = self.palette
        trans_f = self.effective_transparency / 100.0
        if trans_f <= 0.45:
            return QColor(0, 0, 0, 0)
        dlum = self.sampled_desktop_luminance if desktop_lum is None else float(desktop_lum)
        k = (trans_f - 0.45) / 0.55
        if pal.is_dark:
            hostility = max(0.0, dlum - 0.25) / 0.75
            if hostility <= 0.02:
                return QColor(14, 18, 23, 0)
            alpha = int(round((14.0 + 196.0 * hostility) * k))
            return QColor(14, 18, 23, max(0, min(210, alpha)))
        else:
            hostility = max(0.0, 0.75 - dlum) / 0.75
            if hostility <= 0.02:
                return QColor(248, 247, 243, 0)
            alpha = int(round((14.0 + 198.0 * hostility) * k))
            return QColor(248, 247, 243, max(0, min(212, alpha)))

    def resolve_adaptive_text_pair(self, desktop_col: str | QColor | None = None) -> tuple[QColor, QColor]:
        """
        Return `(effective_text_fg, effective_composited_bg)` for WCAG verification and dynamic QSS.
        Automatically flips/boosts foreground contrast if extreme desktop luminance + 100% transparency requires it.
        """
        pal = self.palette
        trans_f = self.effective_transparency / 100.0
        tint_f = self._glass_tint / 100.0
        if desktop_col is None:
            lv = int(round(255.0 * (self.sampled_desktop_luminance ** (1.0 / 2.2))))
            d_bg = QColor(lv, lv, lv, 255)
        else:
            d_bg = parse_color(desktop_col) if isinstance(desktop_col, str) else QColor(desktop_col)
            d_bg.setAlpha(255)

        dlum = relative_luminance(d_bg)
        fill = parse_color(pal.glass_fill_top)
        if trans_f <= 0.36:
            fk = (0.36 - trans_f) / 0.36
            fill_a = int(round(fill.alpha() + (246 - fill.alpha()) * fk))
        else:
            fk = (trans_f - 0.36) / 0.64
            fill_a = int(round(fill.alpha() * ((1.0 - fk) ** 1.45) * (0.25 + 0.75 * tint_f)))
        fill.setAlpha(max(0, min(250, fill_a)))

        eff_bg = blend_over(fill, d_bg)
        scrim = self.compute_adaptive_scrim(dlum)
        if scrim.alpha() > 0:
            eff_bg = blend_over(scrim, eff_bg)

        fg = parse_color(pal.text_primary)
        if contrast_ratio(fg, eff_bg) < 4.6:
            dark_cand = QColor("#171A19")
            light_cand = QColor("#F5F7F6")
            fg = dark_cand if contrast_ratio(dark_cand, eff_bg) >= contrast_ratio(light_cand, eff_bg) else light_cand
        return fg, eff_bg

    def set_fx_intensity(self, pct: int, persist: bool = True):
        val = max(0, min(100, int(pct)))
        if val == self._fx_intensity:
            return
        self._fx_intensity = val
        if persist:
            self._save_prefs()
        self.glass_changed.emit()

    def set_quality(self, quality: str, persist: bool = True):
        if quality not in ("auto", "high", "medium", "low"):
            return
        self._quality = quality
        if quality == "auto":
            self._auto_quality_tier = "high"
        if persist:
            self._save_prefs()
        self.glass_changed.emit()

    def set_auto_quality_tier(self, tier: str):
        if tier in ("high", "medium", "low") and tier != self._auto_quality_tier:
            self._auto_quality_tier = tier
            if self._quality == "auto":
                self.glass_changed.emit()

    def reset_glass_defaults(self):
        self._transparency = self.DEFAULT_TRANSPARENCY
        self._blur_amount = self.DEFAULT_DESKTOP_BLUR
        self._glass_tint = self.DEFAULT_GLASS_TINT
        self._fx_intensity = self.DEFAULT_FX_INTENSITY
        self._quality = self.DEFAULT_QUALITY
        self._auto_quality_tier = "high"
        self._save_prefs()
        self.glass_changed.emit()

    def set_ui_mode(self, mode: Literal["easy", "pro"]):
        if mode not in ("easy", "pro"):
            return
        self._ui_mode = mode
        self._save_prefs()

    def mark_welcome_shown(self):
        if not self._welcome_shown:
            self._welcome_shown = True
            self._save_prefs()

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
