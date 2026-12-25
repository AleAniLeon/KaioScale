"""
Frosted Glass Settings & About Dialog:
  - Theme Selector (Chiaro Pastello / Scuro Vetro / Automatico Windows)
  - Accessibility 'Riduci movimento' Toggle
  - Quick OpenFOAM Environment Wizard
  - 'Informazioni su KaioScale' card with the new Brand Logo & version
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QComboBox,
)

from src.core.version import APP_VERSION
from src.ui.design_tokens import get_theme_manager
from src.ui.logo import BrandLogoMark, render_logo_icon
from src.ui.mica import apply_window_backdrop
from src.ui.components import FrostedGlassCard, GlassSwitch, GlassButton


class SettingsDialog(QDialog):
    open_env_wizard_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Impostazioni & Informazioni — KaioScale")
        self.setWindowIcon(render_logo_icon("light"))
        self.setMinimumWidth(480)
        tm = get_theme_manager()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 22, 22, 22)
        lay.setSpacing(14)

        # Brand About Header
        about_card = FrostedGlassCard(radius=24, elevated=True)
        al = QVBoxLayout(about_card)
        al.setContentsMargins(20, 16, 20, 16)
        al.setSpacing(8)
        al.addWidget(BrandLogoMark(icon_size=42, show_subtitle=True))
        info = QLabel(
            f"<b>Versione v{APP_VERSION}</b>  •  Licenza Open Source MIT<br>"
            "<span style='font-size:12px;'>Suite desktop CAD, metrologia radiale 0.7R, OpenFOAM v2412 VOF "
            "(solver esterno GPLv3) e telemetria gara UIM Formula 125 Hydro GP.</span>"
        )
        info.setWordWrap(True)
        info.setObjectName("MutedText")
        al.addWidget(info)
        lay.addWidget(about_card)

        # Appearance & Motion Controls
        card = FrostedGlassCard(radius=24, elevated=True)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(14)

        row_t = QHBoxLayout()
        row_t.addWidget(QLabel("Tema interfaccia"))
        self.cmb_theme = QComboBox()
        self.cmb_theme.addItem("Chiaro Pastello (Vetro)", "light")
        self.cmb_theme.addItem("Scuro Notte (Vetro)", "dark")
        self.cmb_theme.addItem("Automatico (segue Windows)", "auto")
        idx = self.cmb_theme.findData(tm.mode)
        if idx >= 0:
            self.cmb_theme.setCurrentIndex(idx)
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_changed)
        row_t.addWidget(self.cmb_theme)
        cl.addLayout(row_t)

        self.sw_motion = GlassSwitch("Riduci movimento (disattiva animazioni e deriva sfondo)")
        self.sw_motion.setChecked(tm.reduce_motion)
        self.sw_motion.toggled.connect(tm.set_reduce_motion)
        cl.addWidget(self.sw_motion)

        note = QLabel("Le preferenze si applicano dal vivo e vengono salvate automaticamente.")
        note.setWordWrap(True)
        note.setObjectName("MutedText")
        cl.addWidget(note)
        lay.addWidget(card)

        btn_row = QHBoxLayout()
        btn_cfd = GlassButton("Ambiente CFD OpenFOAM…")
        btn_cfd.clicked.connect(self._open_cfd)
        btn_close = GlassButton("Fine")
        btn_close.setObjectName("PrimaryBtn")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_cfd)
        btn_row.addStretch()
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)

        apply_window_backdrop(self, is_dark=tm.palette.is_dark, transient=True)
        tm.theme_changed.connect(lambda p: apply_window_backdrop(self, is_dark=p.is_dark, transient=True))

    def _on_theme_changed(self):
        mode = self.cmb_theme.currentData()
        get_theme_manager().set_mode(mode)

    def _open_cfd(self):
        self.accept()
        self.open_env_wizard_requested.emit()
