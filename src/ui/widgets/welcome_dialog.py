"""
First-Launch Welcome Dialog asking the user to choose between Easy Mode and Pro Mode.
Persists choice in ui_settings.json (skipped automatically in --smoke-test / offscreen).
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
)

from src.ui.design_tokens import get_theme_manager
from src.ui.logo import BrandLogoMark, render_logo_icon
from src.ui.mica import apply_window_backdrop
from src.ui.components import FrostedGlassCard, IconBadge, GlassButton


class WelcomeModeDialog(QDialog):
    """Elegant frosted-glass welcome sheet letting new users pick Easy or Pro on first launch."""

    def __init__(self, parent=None):
        super().__init__(parent)
        tm = get_theme_manager()
        self._chosen_mode = "pro"
        self.setWindowTitle("Benvenuto in KaioScale")
        self.setWindowIcon(render_logo_icon("dark" if tm.palette.is_dark else "light", palette=tm.palette))
        self.setMinimumWidth(620)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(16)

        hdr = QVBoxLayout()
        hdr.setSpacing(6)
        brand = BrandLogoMark(icon_size=44, show_subtitle=True)
        hdr.addWidget(brand, 0, Qt.AlignHCenter)
        title = QLabel("Scegli come iniziare")
        title.setObjectName("PageTitle")
        title.setAlignment(Qt.AlignCenter)
        sub = QLabel(
            "Puoi passare in qualsiasi momento da Easy a Pro con il selettore nella barra in alto."
        )
        sub.setObjectName("MutedText")
        sub.setAlignment(Qt.AlignCenter)
        sub.setWordWrap(True)
        hdr.addWidget(title)
        hdr.addWidget(sub)
        lay.addLayout(hdr)

        cards = QHBoxLayout()
        cards.setSpacing(16)

        # Easy Card
        c_easy = FrostedGlassCard(accent=True, radius=24, elevated=True)
        el = QVBoxLayout(c_easy)
        el.setContentsMargins(20, 20, 20, 20)
        el.setSpacing(10)
        eh = QHBoxLayout()
        eh.addWidget(IconBadge("sparkle", accent_role="accent", size=38))
        et = QLabel("Modalità Easy")
        et.setObjectName("SectionTitle")
        eh.addWidget(et)
        eh.addStretch()
        el.addLayout(eh)
        ed = QLabel(
            "Percorso guidato in 3 passi:\n"
            "1. Scegli l'elica o carica il tuo file STEP/STL\n"
            "2. Seleziona uno scenario gara UIM F125\n"
            "3. Leggi subito tempo giro, Vmax, verdetto e confronto."
        )
        ed.setWordWrap(True)
        ed.setObjectName("MutedText")
        el.addWidget(ed, 1)
        btn_easy = GlassButton("Inizia in Easy")
        btn_easy.setObjectName("PrimaryBtn")
        btn_easy.clicked.connect(lambda: self._pick("easy"))
        el.addWidget(btn_easy)
        cards.addWidget(c_easy, 1)

        # Pro Card
        c_pro = FrostedGlassCard(radius=24, elevated=True)
        pl = QVBoxLayout(c_pro)
        pl.setContentsMargins(20, 20, 20, 20)
        pl.setSpacing(10)
        ph = QHBoxLayout()
        ph.addWidget(IconBadge("sliders", accent_role="indigo", size=38))
        pt = QLabel("Modalità Pro")
        pt.setObjectName("SectionTitle")
        ph.addWidget(pt)
        ph.addStretch()
        pl.addLayout(ph)
        pd = QLabel(
            "Ambiente ingegneristico completo:\n"
            "• Viewer 3D interattivo e metrologia radiale 0.3R–0.9R\n"
            "• Tutti i parametri scafo, lift, onda e matrice CFD A–E\n"
            "• OpenFOAM v2412 live, residui, confronto A/B ed export."
        )
        pd.setWordWrap(True)
        pd.setObjectName("MutedText")
        pl.addWidget(pd, 1)
        btn_pro = GlassButton("Inizia in Pro")
        btn_pro.clicked.connect(lambda: self._pick("pro"))
        pl.addWidget(btn_pro)
        cards.addWidget(c_pro, 1)

        lay.addLayout(cards)
        apply_window_backdrop(self, is_dark=tm.palette.is_dark, transient=True)

    def _pick(self, mode: str):
        self._chosen_mode = mode
        tm = get_theme_manager()
        tm.set_ui_mode(mode)
        tm.mark_welcome_shown()
        self.accept()

    @property
    def chosen_mode(self) -> str:
        return self._chosen_mode
