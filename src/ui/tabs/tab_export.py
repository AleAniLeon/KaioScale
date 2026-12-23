"""
Tab 6 - Export: Aligned STL, Parametric Optimized STL + STEP, PDF Technical Report, CSV, and JSON.
"""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QFrame,
    QCheckBox,
    QDoubleSpinBox,
)


class TabExport(QWidget):
    export_stl_aligned_requested = Signal(bool)       # close_hub
    export_optimized_cad_requested = Signal(float)    # actual_rpm_eng
    export_pdf_requested = Signal()
    export_csv_requested = Signal()
    export_json_requested = Signal()

    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(14)
        root.setContentsMargins(14, 14, 14, 14)

        title = QLabel("Esportazione Modelli 3D (STL / STEP) & Report Ingegneristici")
        title.setObjectName("SectionTitle")
        root.addWidget(title)

        grid = QGridLayout()
        grid.setSpacing(14)

        # Card 1: Aligned STL Export
        c1 = QFrame()
        c1.setObjectName("CardAccent")
        l1 = QVBoxLayout(c1)
        l1.addWidget(QLabel("<b>1. STL Originale Allineata (+Z avanzamento, LH)</b>"))
        desc1 = QLabel(
            "Esporta la mesh triangolare centrata esattamente sull'asse mozzo con allineamento standard per stampa 3D, fresatura CNC o verifica CFD."
        )
        desc1.setWordWrap(True)
        desc1.setObjectName("MutedText")
        l1.addWidget(desc1)
        self.chk_close_stl = QCheckBox("Includi tappo interno mozzo nell'STL esportato (utile per CFD)")
        self.chk_close_stl.setChecked(False)
        l1.addWidget(self.chk_close_stl)
        btn_stl = QPushButton("Esporta STL Originale Allineata...")
        btn_stl.setObjectName("PrimaryBtn")
        btn_stl.clicked.connect(lambda: self.export_stl_aligned_requested.emit(self.chk_close_stl.isChecked()))
        l1.addStretch()
        l1.addWidget(btn_stl)
        grid.addWidget(c1, 0, 0)

        # Card 2: Optimized Parametric CAD Export
        c2 = QFrame()
        c2.setObjectName("CardAccent")
        l2 = QVBoxLayout(c2)
        l2.addWidget(QLabel("<b>2. Variante Parametrica Ottimizzata (STL + STEP)</b>"))
        desc2 = QLabel(
            "Genera una nuova elica parametrica CLEAVER 3-pale basata sulla metrologia corrente, correggendo automaticamente "
            "passo a 0.7R, cup uscita e ingresso per centrare la finestra 13.950-14.100 RPM."
        )
        desc2.setWordWrap(True)
        desc2.setObjectName("MutedText")
        l2.addWidget(desc2)
        row_rpm = QHBoxLayout()
        row_rpm.addWidget(QLabel("RPM motore attuale a Vmax:"))
        self.spn_actual_rpm = QDoubleSpinBox()
        self.spn_actual_rpm.setRange(11500.0, 16000.0)
        self.spn_actual_rpm.setValue(14000.0)
        self.spn_actual_rpm.setSingleStep(50.0)
        row_rpm.addWidget(self.spn_actual_rpm)
        l2.addLayout(row_rpm)
        btn_opt = QPushButton("Genera & Esporta Variante Ottimizzata (.stl + .step)...")
        btn_opt.setObjectName("SuccessBtn")
        btn_opt.clicked.connect(lambda: self.export_optimized_cad_requested.emit(self.spn_actual_rpm.value()))
        l2.addStretch()
        l2.addWidget(btn_opt)
        grid.addWidget(c2, 0, 1)

        # Card 3: PDF Report
        c3 = QFrame()
        c3.setObjectName("Card")
        l3 = QVBoxLayout(c3)
        l3.addWidget(QLabel("<b>3. Report Tecnico PDF Completo</b>"))
        desc3 = QLabel(
            "Genera un documento A4 impaginato con metrologia 0.7R, tabella CFD A-E con etichette CFD Reale/Stima, "
            "grafici velocità su giro e 0-120 con lift, confronto eliche e diagnosi automatica."
        )
        desc3.setWordWrap(True)
        desc3.setObjectName("MutedText")
        l3.addWidget(desc3)
        btn_pdf = QPushButton("Esporta Report PDF...")
        btn_pdf.setObjectName("PrimaryBtn")
        btn_pdf.clicked.connect(self.export_pdf_requested.emit)
        l3.addStretch()
        l3.addWidget(btn_pdf)
        grid.addWidget(c3, 1, 0)

        # Card 4: CSV & JSON Data
        c4 = QFrame()
        c4.setObjectName("Card")
        l4 = QVBoxLayout(c4)
        l4.addWidget(QLabel("<b>4. Dati Grezzi CSV (Excel) & JSON</b>"))
        desc4 = QLabel(
            "Esporta tutte le tabelle CFD, i parziali di accelerazione 0-120 / 65-120, le curve simulate e le sezioni radiali per elaborazioni esterne."
        )
        desc4.setWordWrap(True)
        desc4.setObjectName("MutedText")
        l4.addWidget(desc4)
        row_d = QHBoxLayout()
        btn_csv = QPushButton("Esporta CSV (.csv)")
        btn_csv.clicked.connect(self.export_csv_requested.emit)
        btn_json = QPushButton("Esporta JSON (.json)")
        btn_json.clicked.connect(self.export_json_requested.emit)
        row_d.addWidget(btn_csv)
        row_d.addWidget(btn_json)
        l4.addStretch()
        l4.addLayout(row_d)
        grid.addWidget(c4, 1, 1)

        root.addLayout(grid)
        root.addStretch()

    def sync_rpm(self, rpm_eng: float):
        if rpm_eng > 11500:
            self.spn_actual_rpm.setValue(float(rpm_eng))
