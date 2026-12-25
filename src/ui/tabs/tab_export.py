"""
Page 6 - Export: Frosted Glass Bento Export Studio with Large Icon Cards,
Full-Pill Action Buttons, and Animated Completion State Badges.
(Part B Removed: Zero references to Optimized Parametric Variant.)
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
)

from src.ui.design_tokens import get_theme_manager
from src.ui.components import FrostedGlassCard, IconBadge, GlassButton, GlassSwitch, CompletionCheckmark, svg_icon


class TabExport(QWidget):
    export_stl_aligned_requested = Signal(bool)
    export_pdf_requested = Signal()
    export_csv_requested = Signal()
    export_json_requested = Signal()

    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._status_badges: dict[str, QLabel] = {}
        self._status_checks: dict[str, CompletionCheckmark] = {}
        self._build_ui()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _p=None):
        self._refresh_icons()

    def _make_card_header(self, icon_name: str, role: str, title: str, key: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(IconBadge(icon_name, accent_role=role, size=42))
        t = QLabel(title)
        t.setObjectName("SectionTitle")
        row.addWidget(t)
        row.addStretch()
        st = QLabel("")
        st.hide()
        self._status_badges[key] = st
        chk = CompletionCheckmark(size=22)
        chk.hide()
        self._status_checks[key] = chk
        row.addWidget(chk)
        row.addWidget(st)
        return row

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(16)
        root.setContentsMargins(0, 4, 0, 4)

        sub = QLabel("Esporta la mesh allineata o i report tecnici completi in background senza bloccare l'interfaccia.")
        sub.setObjectName("MutedText")
        root.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(16)

        # Card 1: Aligned STL
        c1 = FrostedGlassCard(radius=24, elevated=True)
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(24, 24, 24, 24)
        l1.setSpacing(12)
        l1.addLayout(self._make_card_header("cube", "accent", "STL Originale Allineata (+Z, LH)", "STL"))
        d1 = QLabel(
            "Esporta la mesh triangolare centrata sull'asse mozzo con allineamento canonico per stampa 3D, fresatura CNC o verifica CFD."
        )
        d1.setWordWrap(True)
        d1.setObjectName("MutedText")
        l1.addWidget(d1)
        self.chk_close_stl = GlassSwitch("Includi tappo interno mozzo nell'STL (utile per CFD)")
        self.chk_close_stl.setChecked(False)
        l1.addWidget(self.chk_close_stl)
        l1.addStretch()
        self.btn_stl = GlassButton("Esporta STL Allineata…")
        self.btn_stl.setObjectName("PrimaryBtn")
        self.btn_stl.clicked.connect(lambda: self.export_stl_aligned_requested.emit(self.chk_close_stl.isChecked()))
        l1.addWidget(self.btn_stl)
        grid.addWidget(c1, 0, 0)

        # Card 2: PDF Technical Report
        c2 = FrostedGlassCard(radius=24, elevated=True)
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(24, 24, 24, 24)
        l2.setSpacing(12)
        l2.addLayout(self._make_card_header("file_pdf", "indigo", "Report Tecnico PDF Completo (A4)", "Report PDF"))
        d2 = QLabel(
            "Documento A4 pronto da condividere con metrologia 0.7R, tabella CFD A–E (CFD Reale / Stima), "
            "grafici velocità su giro e 0–120 con lift, confronto eliche e diagnosi automatica."
        )
        d2.setWordWrap(True)
        d2.setObjectName("MutedText")
        l2.addWidget(d2)
        l2.addStretch()
        self.btn_pdf = GlassButton("Esporta Report PDF…")
        self.btn_pdf.setObjectName("PrimaryBtn")
        self.btn_pdf.clicked.connect(self.export_pdf_requested.emit)
        l2.addWidget(self.btn_pdf)
        grid.addWidget(c2, 0, 1)

        # Card 3: CSV (Excel)
        c3 = FrostedGlassCard(radius=24, elevated=True)
        l3 = QVBoxLayout(c3)
        l3.setContentsMargins(24, 24, 24, 24)
        l3.setSpacing(12)
        l3.addLayout(self._make_card_header("chart", "success", "Tabella Dati CSV (Excel)", "CSV"))
        d3 = QLabel(
            "Esporta la matrice CFD A–E completa, i parziali di accelerazione 0–120 / 65–120 e i parametri del circuito in formato CSV."
        )
        d3.setWordWrap(True)
        d3.setObjectName("MutedText")
        l3.addWidget(d3)
        l3.addStretch()
        self.btn_csv = GlassButton("Esporta CSV (.csv)…")
        self.btn_csv.clicked.connect(self.export_csv_requested.emit)
        l3.addWidget(self.btn_csv)
        grid.addWidget(c3, 1, 0)

        # Card 4: JSON Archive
        c4 = FrostedGlassCard(radius=24, elevated=True)
        l4 = QVBoxLayout(c4)
        l4.setContentsMargins(24, 24, 24, 24)
        l4.setSpacing(12)
        l4.addLayout(self._make_card_header("compare", "cyan", "Archivio Completo JSON", "JSON"))
        d4 = QLabel(
            "Esporta tutte le curve simulate, le sezioni radiali, i risultati CFD e il confronto multi-elica in JSON strutturato."
        )
        d4.setWordWrap(True)
        d4.setObjectName("MutedText")
        l4.addWidget(d4)
        l4.addStretch()
        self.btn_json = GlassButton("Esporta JSON (.json)…")
        self.btn_json.clicked.connect(self.export_json_requested.emit)
        l4.addWidget(self.btn_json)
        grid.addWidget(c4, 1, 1)

        root.addLayout(grid)
        root.addStretch()
        self._refresh_icons()

    def mark_exported(self, kind: str, filename: str):
        """Show animated drawing checkmark + particle burst & pill badge after export finishes."""
        pal = get_theme_manager().palette
        chk = self._status_checks.get(kind)
        if chk is not None:
            chk.trigger()
        st = self._status_badges.get(kind)
        if st is not None:
            st.setText(filename)
            st.setStyleSheet(
                f"background-color: {pal.success_soft}; color: {pal.success}; "
                f"border: 1px solid {pal.success}; border-radius: 12px; padding: 4px 10px; "
                "font-size: 11px; font-weight: 700;"
            )
            st.show()

    def _refresh_icons(self):
        pal = get_theme_manager().palette
        self.btn_stl.setIcon(svg_icon("export", "#FFFFFF", 15))
        self.btn_pdf.setIcon(svg_icon("download", "#FFFFFF", 15))
        self.btn_csv.setIcon(svg_icon("chart", pal.text_primary, 15))
        self.btn_json.setIcon(svg_icon("compare", pal.text_primary, 15))
