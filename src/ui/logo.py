"""
KaioScale Minimal Brand Logo System:
  - Same refined geometric 3-blade abstract hydro-propeller emblem inside a squircle
  - Dynamically recolored to match the active ThemePalette ("Pietra & Salvia" default,
    "Oceano", or "Grafite"), with Light, Dark, and Monochrome SVG variants
  - Wordmark widget: bold 'Kaio' + contrasting semibold 'Scale'
  - Multi-resolution Windows .ico (16/24/32/48/64/128/256 px) & PNG asset generator
"""
from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap, QIcon
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget, QHBoxLayout, QLabel

from src.ui.design_tokens import get_theme_manager, ThemePalette, STONE_SAGE_LIGHT, STONE_SAGE_DARK


def get_logo_svg(variant: str = "light", palette: ThemePalette | None = None) -> str:
    """
    Return clean standalone SVG markup for the KaioScale 3-blade squircle mark.
    Uses the active palette's refined sea-glass / ocean / graphite gradient (zero orange!).
    """
    pal = palette or (STONE_SAGE_DARK if variant == "dark" else STONE_SAGE_LIGHT)
    if variant == "mono":
        bg_def = ""
        bg_fill = "#232625"
        fg_col = "#FFFFFF"
        hub_ring = "rgba(255,255,255,0.26)"
    elif variant == "dark":
        bg_def = (
            '<linearGradient id="ksBg" x1="0%" y1="0%" x2="100%" y2="100%">'
            f'<stop offset="0%" stop-color="#1E252B"/>'
            f'<stop offset="56%" stop-color="{pal.accent_start}"/>'
            f'<stop offset="100%" stop-color="{pal.accent_end}"/>'
            '</linearGradient>'
        )
        bg_fill = "url(#ksBg)"
        fg_col = "#F4F7F6"
        hub_ring = "rgba(255,255,255,0.22)"
    else:
        bg_def = (
            '<linearGradient id="ksBg" x1="0%" y1="0%" x2="100%" y2="100%">'
            f'<stop offset="0%" stop-color="{pal.accent_start}"/>'
            f'<stop offset="55%" stop-color="{pal.accent}"/>'
            f'<stop offset="100%" stop-color="{pal.accent_end}"/>'
            '</linearGradient>'
        )
        bg_fill = "url(#ksBg)"
        fg_col = "#FFFFFF"
        hub_ring = "rgba(255,255,255,0.28)"

    # Identical sleek 3-blade swept hydro-cleaver curves
    blade_path = (
        "M 50.0 41.2 "
        "C 47.0 30.5, 51.8 18.2, 65.5 16.5 "
        "C 71.0 15.9, 73.5 18.8, 70.6 24.4 "
        "C 66.2 32.8, 59.4 39.2, 54.6 44.2 Z"
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="256" height="256">
  <defs>
    {bg_def}
    <linearGradient id="ksGloss" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.30"/>
      <stop offset="50%" stop-color="#FFFFFF" stop-opacity="0.03"/>
      <stop offset="100%" stop-color="#000000" stop-opacity="0.08"/>
    </linearGradient>
  </defs>
  <rect x="4" y="4" width="92" height="92" rx="26" ry="26" fill="{bg_fill}"/>
  <rect x="4" y="4" width="92" height="92" rx="26" ry="26" fill="url(#ksGloss)"/>
  <rect x="5" y="5" width="90" height="90" rx="25" ry="25" fill="none" stroke="rgba(255,255,255,0.40)" stroke-width="1.5"/>

  <circle cx="50" cy="50" r="34" fill="none" stroke="{hub_ring}" stroke-width="1.6"/>

  <g fill="{fg_col}">
    <path d="{blade_path}"/>
    <path d="{blade_path}" transform="rotate(120 50 50)"/>
    <path d="{blade_path}" transform="rotate(240 50 50)"/>
  </g>
  <circle cx="50" cy="50" r="7.8" fill="{fg_col}"/>
  <circle cx="50" cy="50" r="3.4" fill="{bg_fill}"/>
</svg>"""


def render_logo_pixmap(size: int = 40, variant: str = "light", palette: ThemePalette | None = None) -> QPixmap:
    svg_bytes = QByteArray(get_logo_svg(variant, palette=palette).encode("utf-8"))
    renderer = QSvgRenderer(svg_bytes)
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    renderer.render(p, QRectF(0.0, 0.0, float(size), float(size)))
    p.end()
    return pm


def render_logo_icon(variant: str = "light", palette: ThemePalette | None = None) -> QIcon:
    ic = QIcon()
    for sz in (16, 24, 32, 48, 64, 128):
        ic.addPixmap(render_logo_pixmap(sz, variant, palette=palette))
    return ic


def generate_brand_assets(assets_dir: Path) -> dict[str, Path]:
    """
    Export light/dark/mono SVGs, 256px PNG, and multi-resolution Windows icon.ico
    (16, 24, 32, 48, 64, 128, 256 px) directly from the Stone & Sage vector logo.
    """
    from PIL import Image

    assets_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    for var, pal in (("light", STONE_SAGE_LIGHT), ("dark", STONE_SAGE_DARK), ("mono", STONE_SAGE_LIGHT)):
        sp = assets_dir / f"logo_{var}.svg"
        sp.write_text(get_logo_svg(var, palette=pal), encoding="utf-8")
        out[f"svg_{var}"] = sp

    svg_bytes = QByteArray(get_logo_svg("light", palette=STONE_SAGE_LIGHT).encode("utf-8"))
    renderer = QSvgRenderer(svg_bytes)
    img256 = QImage(256, 256, QImage.Format_ARGB32_Premultiplied)
    img256.fill(Qt.transparent)
    p = QPainter(img256)
    p.setRenderHint(QPainter.Antialiasing, True)
    renderer.render(p, QRectF(0.0, 0.0, 256.0, 256.0))
    p.end()

    png_256 = assets_dir / "logo_256.png"
    img256.save(str(png_256))
    out["png_256"] = png_256

    pil_256 = Image.open(png_256).convert("RGBA")
    ico_path = assets_dir / "icon.ico"
    pil_256.save(
        str(ico_path),
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    out["ico"] = ico_path
    return out


class BrandLogoMark(QWidget):
    """Squircle emblem + refined 'KaioScale' wordmark synced live to active color theme."""

    def __init__(self, icon_size: int = 38, show_subtitle: bool = False, parent=None):
        super().__init__(parent)
        self._icon_size = icon_size
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self._lbl_icon = QLabel()
        self._lbl_icon.setFixedSize(icon_size, icon_size)
        lay.addWidget(self._lbl_icon)

        self._lbl_word = QLabel()
        lay.addWidget(self._lbl_word)

        self._show_subtitle = show_subtitle
        self.refresh_theme()
        get_theme_manager().theme_changed.connect(self._on_theme)

    def _on_theme(self, _p):
        self.refresh_theme()

    def refresh_theme(self):
        pal = get_theme_manager().palette
        var = "dark" if pal.is_dark else "light"
        self._lbl_icon.setPixmap(render_logo_pixmap(self._icon_size, var, palette=pal))
        sub_html = f"<br><span style='font-size:11px;font-weight:500;color:{pal.text_muted};'>UIM F125 Hydro GP</span>" if self._show_subtitle else ""
        self._lbl_word.setText(
            f"<span style='font-size:19px;font-weight:700;color:{pal.text_primary};letter-spacing:-0.4px;'>Kaio</span>"
            f"<span style='font-size:19px;font-weight:600;color:{pal.accent};letter-spacing:-0.3px;'>Scale</span>"
            f"{sub_html}"
        )
