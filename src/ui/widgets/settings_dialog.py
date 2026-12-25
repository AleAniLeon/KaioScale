"""
Apple HIG Settings Sheet: Theme Selector (Auto Windows / Dark / Light),
Accessibility 'Riduci movimento' Toggle, and Quick CFD Environment Access.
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

from src.ui.design_tokens import get_theme_manager
from src.ui.mica import apply_window_backdrop
from src.ui.components import GlassCard, AppleSwitch, AppleButton


class SettingsDialog(QDialog):
    open_env_wizard_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Impostazioni Aspetto & Accessibilità — KaioScale")
        self.setMinimumWidth(460)
        tm = get_theme_manager()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 22, 22, 22)
        lay.setSpacing(16)

        title = QLabel("Impostazioni")
        title.setObjectName("AppTitle")
        lay.addWidget(title)

        card = GlassCard()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(14)

        row_t = QHBoxLayout()
        row_t.addWidget(QLabel("Tema interfaccia"))
        self.cmb_theme = QComboBox()
        self.cmb_theme.addItem("Automatico (segue Windows)", "auto")
        self.cmb_theme.addItem("Scuro (Grafite)", "dark")
        self.cmb_theme.addItem("Chiaro (Luce)", "light")
        idx = self.cmb_theme.findData(tm.mode)
        if idx >= 0:
            self.cmb_theme.setCurrentIndex(idx)
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_changed)
        row_t.addWidget(self.cmb_theme)
        cl.addLayout(row_t)

        self.sw_motion = AppleSwitch("Riduci movimento (disattiva animazioni e transizioni)")
        self.sw_motion.setChecked(tm.reduce_motion)
        self.sw_motion.toggled.connect(tm.set_reduce_motion)
        cl.addWidget(self.sw_motion)

        note = QLabel(
            "Le modifiche a tema e animazioni si applicano immediatamente e vengono salvate automaticamente."
        )
        note.setWordWrap(True)
        note.setObjectName("MutedText")
        cl.addWidget(note)
        lay.addWidget(card)

        btn_row = QHBoxLayout()
        btn_cfd = AppleButton("Ambiente CFD OpenFOAM…")
        btn_cfd.clicked.connect(self._open_cfd)
        btn_close = AppleButton("Fine")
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
