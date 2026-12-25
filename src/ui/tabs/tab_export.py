"""
Tab 6 - 6. Export: Apple HIG Export Studio (Aligned STL, Parametric Optimized CAD,
A4 PDF Technical Report, and CSV/JSON Data — all executed asynchronously on worker threads).
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QDoubleSpinBox,
)

from src.ui.design_tokens import get_theme_manager
from src.ui.components import GlassCard, AppleButton, AppleSwitch, svg_icon


class TabExport(QWidget):
    export_stl_aligned_requested = Signal(bool)
    export_optimized_cad_requested = Signal(float)
    export_pdf_requested = Signal()
    export_csv_requested = Signal()
    export_json_requested = Signal()

    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._build_ui()
        get_theme_manager().theme_changed.connect(lambda _p: self._refresh_icons())

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(16)
        root.setContentsMargins(0, 6, 0, 6)

        title = QLabel("Esportazione Modelli 3D (STL / STEP) & Report Ingegneristici")
        title.setObjectName("AppTitle")
        root.addWidget(title)

        sub = QLabel("Tutti gli export girano in background senza bloccare l'interfaccia grafica.")
        sub.setObjectName("MutedText")
        root.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(16)

        # Card 1: Aligned STL
        c1 = GlassCard()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(22, 20, 22, 20)
        l1.setSpacing(10)
        h1 = QLabel("1. STL Originale Allineata (+Z, LH)")
        h1.setObjectName("SectionTitle")
        l1.addWidget(h1)
        desc1 = QLabel(
            "Esporta la mesh triangolare centrata sull'asse mozzo con allineamento standard per stampa 3D, fresatura CNC o verifica CFD."
        )
        desc1.setWordWrap(True)
        desc1.setObjectName("MutedText")
        l1.addWidget(desc1)
        self.chk_close_stl = AppleSwitch("Includi tappo interno mozzo nell'STL (utile per CFD)")
        self.chk_close_stl.setChecked(False)
        l1.addWidget(self.chk_close_stl)
        l1.addStretch()
        self.btn_stl = AppleButton("Esporta STL Originale Allineata…")
        self.btn_stl.setObjectName("PrimaryBtn")
        self.btn_stl.clicked.connect(lambda: self.export_stl_aligned_requested.emit(self.chk_close_stl.isChecked()))
        l1.addWidget(self.btn_stl)
        grid.addWidget(c1, 0, 0)

        # Card 2: Optimized Parametric CAD
        c2 = GlassCard()
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(22, 20, 22, 20)
        l2.setSpacing(10)
        h2 = QLabel("2. Variante Parametrica Ottimizzata (STL + STEP)")
        h2.setObjectName("SectionTitle")
        l2.addWidget(h2)
        desc2 = QLabel(
            "Genera una variante CLEAVER 3-pale basata sulla geometria originale, correggendo passo 0.7R, cup e ingresso per la finestra 13.950–14.100 RPM."
        )
        desc2.setWordWrap(True)
        desc2.setObjectName("MutedText")
        l2.addWidget(desc2)
        row_rpm = QHBoxLayout()
        row_rpm.addWidget(QLabel("RPM motore attuale a Vmax"))
        self.spn_actual_rpm = QDoubleSpinBox()
        self.spn_actual_rpm.setRange(11500.0, 16000.0)
        self.spn_actual_rpm.setValue(14000.0)
        self.spn_actual_rpm.setSingleStep(50.0)
        self.spn_actual_rpm.setSuffix(" rpm")
        row_rpm.addWidget(self.spn_actual_rpm)
        l2.addLayout(row_rpm)
        l2.addStretch()
        self.btn_opt = AppleButton("Genera && Esporta Ottimizzata (.stl + .step)…")
        self.btn_opt.setObjectName("SuccessBtn")
        self.btn_opt.clicked.connect(lambda: self.export_optimized_cad_requested.emit(self.spn_actual_rpm.value()))
        l2.addWidget(self.btn_opt)
        grid.addWidget(c2, 0, 1)

        # Card 3: PDF Technical Report
        c3 = GlassCard()
        l3 = QVBoxLayout(c3)
        l3.setContentsMargins(22, 20, 22, 20)
        l3.setSpacing(10)
        h3 = QLabel("3. Report Tecnico PDF Completo (A4)")
        h3.setObjectName("SectionTitle")
        l3.addWidget(h3)
        desc3 = QLabel(
            "Genera un documento A4 impaginato con metrologia 0.7R, tabella CFD A–E con etichette CFD Reale/Stima, "
            "grafici velocità su giro e 0–120 con lift, confronto eliche e diagnosi automatica."
        )
        desc3.setWordWrap(True)
        desc3.setObjectName("MutedText")
        l3.addWidget(desc3)
        l3.addStretch()
        self.btn_pdf = AppleButton("Esporta Report PDF…")
        self.btn_pdf.setObjectName("PrimaryBtn")
        self.btn_pdf.clicked.connect(self.export_pdf_requested.emit)
        l3.addWidget(self.btn_pdf)
        grid.addWidget(c3, 1, 0)

        # Card 4: CSV & JSON
        c4 = GlassCard()
        l4 = QVBoxLayout(c4)
        l4.setContentsMargins(22, 20, 22, 20)
        l4.setSpacing(10)
        h4 = QLabel("4. Dati Grezzi CSV (Excel) & JSON")
        h4.setObjectName("SectionTitle")
        l4.addWidget(h4)
        desc4 = QLabel(
            "Esporta tutte le tabelle CFD, i parziali di accelerazione 0–120 / 65–120, le curve simulate e le sezioni radiali."
        )
        desc4.setWordWrap(True)
        desc4.setObjectName("MutedText")
        l4.addWidget(desc4)
        l4.addStretch()
        row_d = QHBoxLayout()
        row_d.setSpacing(10)
        self.btn_csv = AppleButton("Esporta CSV (.csv)")
        self.btn_csv.clicked.connect(self.export_csv_requested.emit)
        self.btn_json = AppleButton("Esporta JSON (.json)")
        self.btn_json.clicked.connect(self.export_json_requested.emit)
        row_d.addWidget(self.btn_csv)
        row_d.addWidget(self.btn_json)
        l4.addLayout(row_d)
        grid.addWidget(c4, 1, 1)

        root.addLayout(grid)
        root.addStretch()
        self._refresh_icons()

    def _refresh_icons(self):
        pal = get_theme_manager().palette
        self.btn_stl.setIcon(svg_icon("export", pal.text_on_accent, 15))
        self.btn_opt.setIcon(svg_icon("sparkle", "#FFFFFF", 15))
        self.btn_pdf.setIcon(svg_icon("download", pal.text_on_accent, 15))

    def sync_rpm(self, rpm_eng: float):
        if rpm_eng > 11500:
            self.spn_actual_rpm.setValue(float(rpm_eng))
