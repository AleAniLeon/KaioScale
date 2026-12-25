"""
Minimal Frosted Glass Animated Splash Screen (<= 1.2s):
New KaioScale SVG squircle logo scales/fades in gently with smooth progress sweep.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QEasingCurve, QVariantAnimation
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QLinearGradient
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QFrame

from src.core.version import APP_VERSION
from src.ui.design_tokens import get_theme_manager, parse_color
from src.ui.logo import render_logo_pixmap


class _AnimatedEmblem(QWidget):
    """Smooth draw-in emblem with gentle scale + subtle rotation settle (<= 0.9s)."""

    def __init__(self, size: int = 84, parent=None):
        super().__init__(parent)
        self.setFixedSize(size + 16, size + 16)
        self._sz = size
        self._progress = 1.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(get_theme_manager().duration(750))
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.OutBack)
        self._anim.valueChanged.connect(self._on_tick)
        if get_theme_manager().duration(100) > 0:
            self._progress = 0.0
            self._anim.start()

    def _on_tick(self, v):
        self._progress = float(v)
        self.update()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        pm = render_logo_pixmap(self._sz, "dark" if pal.is_dark else "light", palette=pal)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        cx, cy = self.width() * 0.5, self.height() * 0.5
        sc = 0.72 + 0.28 * self._progress
        ang = (1.0 - min(1.0, self._progress)) * -28.0
        p.setOpacity(max(0.0, min(1.0, self._progress * 1.25)))
        p.translate(cx, cy)
        p.rotate(ang)
        p.scale(sc, sc)
        lw = pm.width() / pm.devicePixelRatio()
        lh = pm.height() / pm.devicePixelRatio()
        p.drawPixmap(int(-lw * 0.5), int(-lh * 0.5), pm)
        p.end()


class KaioSplashScreen(QWidget):
    def __init__(self):
        super().__init__(None, Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(380, 250)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)

        card = QFrame()
        card.setObjectName("SheetModal")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(26, 24, 26, 22)
        cl.setSpacing(8)
        cl.setAlignment(Qt.AlignCenter)

        self._logo = _AnimatedEmblem(76)
        cl.addWidget(self._logo, 0, Qt.AlignCenter)

        pal = get_theme_manager().palette
        t = QLabel(
            f"<span style='font-size:24px;font-weight:700;color:{pal.text_primary};'>Kaio</span>"
            f"<span style='font-size:24px;font-weight:600;color:{pal.accent};'>Scale</span>"
        )
        t.setAlignment(Qt.AlignCenter)
        cl.addWidget(t)

        self._sub = QLabel(f"UIM F125 Hydro GP  •  v{APP_VERSION}")
        self._sub.setObjectName("MutedText")
        self._sub.setAlignment(Qt.AlignCenter)
        cl.addWidget(self._sub)

        self._status = QLabel("Avvio motore CAD & telemetria…")
        self._status.setObjectName("MutedText")
        self._status.setAlignment(Qt.AlignCenter)
        cl.addWidget(self._status)

        outer.addWidget(card)

    def set_status(self, msg: str):
        self._status.setText(msg)
