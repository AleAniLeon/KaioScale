"""
Minimal Apple-Style Animated Launch Splash Screen (< 3s startup polish).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QTransform
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QFrame

from src.core.version import APP_VERSION
from src.ui.design_tokens import get_theme_manager
from src.ui.components import svg_pixmap, ProgressRing
from src.ui.components.controls import apply_soft_shadow


class _SpinningLogo(QWidget):
    def __init__(self, size: int = 58, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._angle = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        if get_theme_manager().duration(100) > 0:
            self._timer.start()

    def _tick(self):
        self._angle = (self._angle + 3.0) % 360.0
        self.update()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        pm = svg_pixmap("propeller", pal.accent, self.width() - 8)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        cx, cy = self.width() * 0.5, self.height() * 0.5
        p.translate(cx, cy)
        p.rotate(self._angle)
        p.drawPixmap(int(-pm.width() / (2 * pm.devicePixelRatio())), int(-pm.height() / (2 * pm.devicePixelRatio())), pm)
        p.end()


class KaioSplashScreen(QWidget):
    def __init__(self):
        super().__init__(None, Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(360, 230)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)

        card = QFrame()
        card.setObjectName("SheetModal")
        apply_soft_shadow(card, blur=32, y_offset=10, alpha=100)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(24, 22, 24, 20)
        cl.setSpacing(10)
        cl.setAlignment(Qt.AlignCenter)

        self._logo = _SpinningLogo(56)
        cl.addWidget(self._logo, 0, Qt.AlignCenter)

        t = QLabel("KaioScale")
        t.setObjectName("AppTitle")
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
