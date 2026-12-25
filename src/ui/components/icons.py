"""
Uniform-Stroke SF-Symbols-Style Vector SVG Icons for KaioScale.
Tinted dynamically to the active Apple HIG ThemePalette with pixmap caching.
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_SVG_PATHS: dict[str, str] = {
    "propeller": (
        '<circle cx="12" cy="12" r="2.2"/>'
        '<path d="M12 9.8C11.4 5.8 14.3 3 16.5 4.2c1.8 1 .8 4.4-2.8 6.4"/>'
        '<path d="M10.1 13.1C6.5 14.9 4.5 12.2 5.7 9.9c1-1.8 4.4-1 6.3 2.1"/>'
        '<path d="M13.9 13.1c2.7 2.8 1.5 6.4-1.1 6.4-2 0-3-3.1-1.5-6.2"/>'
    ),
    "sliders": (
        '<line x1="4" y1="6" x2="20" y2="6"/>'
        '<circle cx="9" cy="6" r="2" fill="none"/>'
        '<line x1="4" y1="12" x2="20" y2="12"/>'
        '<circle cx="15" cy="12" r="2" fill="none"/>'
        '<line x1="4" y1="18" x2="20" y2="18"/>'
        '<circle cx="10" cy="18" r="2" fill="none"/>'
    ),
    "play": '<polygon points="7,4.5 19.5,12 7,19.5" stroke-linejoin="round"/>',
    "pause": '<rect x="6" y="5" width="4" height="14" rx="1.2"/><rect x="14" y="5" width="4" height="14" rx="1.2"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2.5"/>',
    "chart": (
        '<path d="M4 19V5"/>'
        '<path d="M4 19h16"/>'
        '<path d="M7 15l4-5 3.5 3L19 7"/>'
    ),
    "compare": (
        '<rect x="3.5" y="4.5" width="7" height="15" rx="2"/>'
        '<rect x="13.5" y="4.5" width="7" height="15" rx="2"/>'
    ),
    "export": (
        '<path d="M12 15V4"/>'
        '<path d="M7.5 8.5L12 4l4.5 4.5"/>'
        '<path d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>'
    ),
    "folder": '<path d="M3.5 7.5A2 2 0 0 1 5.5 5.5h4l2 2h7a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    "sparkle": (
        '<path d="M12 3l1.9 5.6L19.5 10.5l-5.6 1.9L12 18l-1.9-5.6L4.5 10.5l5.6-1.9z"/>'
    ),
    "cpu": (
        '<rect x="6" y="6" width="12" height="12" rx="2.5"/>'
        '<rect x="9.5" y="9.5" width="5" height="5" rx="1"/>'
        '<path d="M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3"/>'
    ),
    "settings": (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M12 3.5v2M12 18.5v2M4.9 6.5l1.5 1.2M17.6 16.3l1.5 1.2M3.5 12h2M18.5 12h2M4.9 17.5l1.5-1.2M17.6 7.7l1.5-1.2"/>'
    ),
    "sun": (
        '<circle cx="12" cy="12" r="4"/>'
        '<path d="M12 2.5v2.2M12 19.3v2.2M4.9 4.9l1.6 1.6M17.5 17.5l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.9 19.1l1.6-1.6M17.5 6.5l1.6-1.6"/>'
    ),
    "moon": '<path d="M19.5 14.2A7.5 7.5 0 0 1 9.8 4.5a7.5 7.5 0 1 0 9.7 9.7z"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "warning": '<path d="M12 4L3.5 19h17z"/><line x1="12" y1="10" x2="12" y2="14"/><circle cx="12" cy="16.8" r="0.6" fill="currentColor"/>',
    "download": '<path d="M12 4v11"/><path d="M7.5 11.5L12 16l4.5-4.5"/><path d="M4 19h16"/>',
    "refresh": '<path d="M19 12a7 7 0 1 1-2.1-5"/><path d="M19 4v4h-4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": '<path d="M4.5 7h15M9 7V5a1.5 1.5 0 0 1 1.5-1.5h3A1.5 1.5 0 0 1 15 5v2M7 7l1 12.5a1.5 1.5 0 0 0 1.5 1.5h5a1.5 1.5 0 0 0 1.5-1.5L17 7"/>',
}

_PIXMAP_CACHE: dict[tuple[str, str, int], QPixmap] = {}


def svg_pixmap(name: str, color_hex: str = "#F5F5F7", size: int = 18) -> QPixmap:
    key = (name, color_hex, size)
    if key in _PIXMAP_CACHE:
        return _PIXMAP_CACHE[key]
    body = _SVG_PATHS.get(name, _SVG_PATHS["sparkle"])
    svg_str = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color_hex}" stroke-width="1.8" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg_str.encode("utf-8")))
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    renderer.render(p, QRectF(0.0, 0.0, float(size), float(size)))
    p.end()
    _PIXMAP_CACHE[key] = pm
    return pm


def svg_icon(name: str, color_hex: str = "#F5F5F7", size: int = 18) -> QIcon:
    return QIcon(svg_pixmap(name, color_hex, size))
