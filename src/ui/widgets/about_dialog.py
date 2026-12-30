"""
Informazioni (About) Dialog for KaioScale.
Shows version, brand mark, credits, logs folder shortcut, GitHub project link,
and non-blocking MIT / OpenFOAM GPLv3 informative legal notice.
"""
from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QTextEdit,
)

from src.core.config import get_assets_dir, get_logs_dir
from src.core.version import APP_RELEASE_NAME, APP_VERSION, OTA_GITHUB_REPO
from src.ui.design_tokens import get_theme_manager
from src.ui.logo import BrandLogoMark, render_logo_icon
from src.ui.mica import apply_window_backdrop
from src.ui.components import FrostedGlassCard, GlassButton, svg_icon


class AboutDialog(QDialog):
    """Clean Liquid Glass 'Informazioni' dialog with all features unlocked offline."""

    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        tm = get_theme_manager()
        pal = tm.palette
        self.setWindowTitle(f"Informazioni su {APP_RELEASE_NAME}")
        self.setWindowIcon(render_logo_icon("dark" if pal.is_dark else "light", palette=pal))
        self.setMinimumSize(560, 470)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(14)

        # Header Card
        hdr_card = FrostedGlassCard(radius=24, elevated=True)
        hl = QVBoxLayout(hdr_card)
        hl.setContentsMargins(20, 18, 20, 18)
        hl.setSpacing(8)
        hl.addWidget(BrandLogoMark(icon_size=44, show_subtitle=True))
        desc = QLabel(
            f"<b>{APP_RELEASE_NAME}</b> (v{APP_VERSION}) — Suite Open Source (MIT) per analisi CAD, "
            "metrologia radiale 0.7R, simulazione CFD OpenFOAM v2412 (esterno GPLv3), "
            "simulazione UIM Formula 125 Hydro GP e modulo autonomo Telemetrie (AiM MyChron 5/5S/6).<br>"
            "<span style='font-size:12px;'>Tutte le funzionalità sono libere e utilizzabili offline senza registrazione.</span>"
        )
        desc.setWordWrap(True)
        desc.setObjectName("MutedText")
        hl.addWidget(desc)
        lay.addWidget(hdr_card)

        # Informative Notice / Credits Card
        notice_card = FrostedGlassCard(radius=24, elevated=True)
        nl = QVBoxLayout(notice_card)
        nl.setContentsMargins(16, 14, 16, 14)
        nl.setSpacing(8)
        n_lbl = QLabel("Crediti, Componenti & Nota Tecnica")
        n_lbl.setObjectName("SectionTitle")
        nl.addWidget(n_lbl)

        notice_box = QTextEdit()
        notice_box.setReadOnly(True)
        notice_path = get_assets_dir() / "NOTICE_IT_EN.txt"
        if notice_path.exists():
            notice_box.setPlainText(notice_path.read_text(encoding="utf-8", errors="replace"))
        else:
            notice_box.setPlainText(
                "KaioScale — Software Open Source (MIT). OpenFOAM v2412 è un solver esterno GPLv3."
            )
        nl.addWidget(notice_box, 1)
        lay.addWidget(notice_card, 1)

        # Action Links Footer
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        btn_logs = GlassButton("Apri Cartella Log")
        btn_logs.setIcon(svg_icon("folder", pal.text_primary, 14))
        btn_logs.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(get_logs_dir()))))

        btn_gh = GlassButton("GitHub Progetto")
        btn_gh.setIcon(svg_icon("info", pal.accent, 14))
        gh_url = f"https://github.com/{OTA_GITHUB_REPO}" if "/" in OTA_GITHUB_REPO else "https://github.com"
        btn_gh.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(gh_url)))

        btn_close = GlassButton("Chiudi")
        btn_close.setObjectName("PrimaryBtn")
        btn_close.clicked.connect(self.accept)

        btn_row.addWidget(btn_logs)
        btn_row.addWidget(btn_gh)
        btn_row.addStretch()
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)

        apply_window_backdrop(self, is_dark=pal.is_dark, transient=True)
