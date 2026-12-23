"""
Tab 1 - Propeller Loader (STEP/STL Drag & Drop), Built-in Examples,
Metrology Cards, Collapsible Radial Sections Table, Canonical Optimizer, and 3D Preview.
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QFrame,
    QFileDialog,
    QTableWidget,
    QHeaderView,
    QCheckBox,
    QDoubleSpinBox,
    QSlider,
    QSplitter,
    QScrollArea,
)

from src.ui.theme import style_modern_table, make_table_item
from src.ui.widgets.prop_3d_viewer import Propeller3DWidget


class TabPropeller(QWidget):
    load_file_requested = Signal(str)
    load_example_requested = Signal(str)
    generate_optimized_requested = Signal()
    run_quick_sim_requested = Signal()
    add_to_comparison_requested = Signal()

    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._build_ui()

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(10, 10, 10, 10)

        splitter = QSplitter(Qt.Horizontal)
        root.addWidget(splitter)

        # LEFT PANEL inside smooth ScrollArea so nothing clips on laptop screens
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_w = QWidget()
        left = QVBoxLayout(left_w)
        left.setSpacing(10)
        left.setContentsMargins(0, 0, 8, 4)

        # Card 1: Load & Reference Chips
        load_card = QFrame()
        load_card.setObjectName("CardAccent")
        lc = QVBoxLayout(load_card)
        lc.setSpacing(8)
        t_lbl = QLabel("Carica Elica (.stp / .step / .stl)" if self.lang == "it" else "Load Propeller (.stp / .step / .stl)")
        t_lbl.setObjectName("SectionTitle")
        lc.addWidget(t_lbl)

        self.lbl_loaded = QLabel("Nessuna elica caricata — trascina un file sulla vista 3D o usa Sfoglia.")
        self.lbl_loaded.setWordWrap(True)
        lc.addWidget(self.lbl_loaded)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_browse = QPushButton("📂 Sfoglia STEP / STL...")
        self.btn_browse.setObjectName("PrimaryBtn")
        self.btn_browse.clicked.connect(self._browse_file)
        self.btn_opt_gen = QPushButton("✨ Genera Variante Ottimizzata")
        self.btn_opt_gen.setToolTip(
            "Genera o aggiorna la variante CLEAVER canonica (<nome>_OPT) tarata su 13.950-14.100 RPM "
            "partendo sempre dalla geometria originale (senza accumuli su click multipli)."
        )
        self.btn_opt_gen.clicked.connect(self.generate_optimized_requested.emit)
        btn_row.addWidget(self.btn_browse)
        btn_row.addWidget(self.btn_opt_gen)
        lc.addLayout(btn_row)

        ex_lbl = QLabel("Eliche di Riferimento UIM F125 incluse (CFD Reale validata):")
        ex_lbl.setObjectName("MutedText")
        lc.addWidget(ex_lbl)

        ex_row = QHBoxLayout()
        ex_row.setSpacing(6)
        for label, fname in (
            ("F125_OPT_V2", "F125_OPT_V2.step"),
            ("USA.stp", "USA.stp"),
            ("B-004-2.stp", "B-004-2.stp"),
        ):
            b = QPushButton(label)
            b.clicked.connect(lambda _chk=False, fn=fname: self.load_example_requested.emit(fn))
            ex_row.addWidget(b)
        lc.addLayout(ex_row)
        left.addWidget(load_card)

        # Card 2: Metrology 0.7R KPI Grid
        met_card = QFrame()
        met_card.setObjectName("Card")
        mc = QVBoxLayout(met_card)
        mc.setSpacing(8)
        m_lbl = QLabel("Metrologia Rilevata (Sezione 0.7R)" if self.lang == "it" else "Detected Metrology (0.7R)")
        m_lbl.setObjectName("SectionTitle")
        mc.addWidget(m_lbl)

        self.grid = QGridLayout()
        self.grid.setSpacing(6)
        self._kv_labels = {}
        fields = [
            ("diam", "Diametro D"),
            ("blades", "Pale / Rotazione"),
            ("ear", "EAR (Area Svil.)"),
            ("rake", "Rake Bordo Uscita"),
            ("p_entry", "Passo Ingresso 0.7R"),
            ("p_chord", "Passo Corda 0.7R"),
            ("p_exit", "Passo Uscita / Cup"),
            ("t_te", "Spessore TE (0.7R)"),
            ("hub_od", "Diam. Mozzo Esterno"),
            ("hub_bore", "Foro Mozzo (CFD Tappato)"),
        ]
        for idx, (k, title) in enumerate(fields):
            tile = QFrame()
            tile.setObjectName("KpiTile")
            tl = QVBoxLayout(tile)
            tl.setContentsMargins(9, 6, 9, 6)
            tl.setSpacing(2)
            l1 = QLabel(title)
            l1.setObjectName("KpiLabel")
            l2 = QLabel("-")
            l2.setStyleSheet("font-size: 13px; font-weight: 700; color: #FFFFFF;")
            tl.addWidget(l1)
            tl.addWidget(l2)
            self._kv_labels[k] = l2
            self.grid.addWidget(tile, idx // 2, idx % 2)
        mc.addLayout(self.grid)
        left.addWidget(met_card)

        # Collapsible Radial Sections Card
        sec_hdr = QHBoxLayout()
        sec_lbl = QLabel("Distribuzione Radiale Passo & Corda (r/R)")
        sec_lbl.setObjectName("SectionTitle")
        self.btn_toggle_secs = QPushButton("Nascondi Tabella")
        self.btn_toggle_secs.setCheckable(True)
        self.btn_toggle_secs.setChecked(True)
        self.btn_toggle_secs.clicked.connect(self._toggle_sections_table)
        sec_hdr.addWidget(sec_lbl)
        sec_hdr.addStretch()
        sec_hdr.addWidget(self.btn_toggle_secs)
        left.addLayout(sec_hdr)

        self.tbl_sections = QTableWidget(0, 6)
        self.tbl_sections.setHorizontalHeaderLabels(["r/R", "Corda (mm)", "Passo Corda", "Ingresso", "Uscita", "TE (mm)"])
        self.tbl_sections.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        style_modern_table(self.tbl_sections, editable=False, row_height=30)
        self.tbl_sections.setMinimumHeight(200)
        left.addWidget(self.tbl_sections)

        # Action Footer Bar
        act_bar = QHBoxLayout()
        act_bar.setSpacing(8)
        self.btn_go_sim = QPushButton("▶ Simula & Vai a Risultati →")
        self.btn_go_sim.setObjectName("SuccessBtn")
        self.btn_go_sim.clicked.connect(self.run_quick_sim_requested.emit)
        self.btn_add_cmp = QPushButton("+ Nel Confronto")
        self.btn_add_cmp.setToolTip("Aggiunge subito l'elica attiva alla tabella di confronto affiancato.")
        self.btn_add_cmp.clicked.connect(self.add_to_comparison_requested.emit)
        act_bar.addWidget(self.btn_go_sim, 2)
        act_bar.addWidget(self.btn_add_cmp, 1)
        left.addLayout(act_bar)
        left.addStretch()

        left_scroll.setWidget(left_w)
        splitter.addWidget(left_scroll)

        # RIGHT PANEL: Interactive 3D Viewport + Waterline Slider
        right_frame = QFrame()
        right_frame.setObjectName("Card")
        right = QVBoxLayout(right_frame)
        right.setContentsMargins(10, 10, 10, 10)
        right.setSpacing(8)

        wl_bar = QHBoxLayout()
        wl_bar.setSpacing(10)
        self.chk_wl = QCheckBox("Piano Acqua")
        self.chk_wl.setChecked(True)
        self.chk_wl.toggled.connect(self._update_wl)

        self.sld_wl = QSlider(Qt.Horizontal)
        self.sld_wl.setRange(-30, 60)
        self.sld_wl.setValue(0)
        self.sld_wl.setToolTip("Trascina per visualizzare l'assetto dell'elica con lift (0 mm = 50%, +45 mm = Lift giù).")
        self.sld_wl.valueChanged.connect(self._on_slider_wl)

        self.spn_wl = QDoubleSpinBox()
        self.spn_wl.setRange(-30.0, 60.0)
        self.spn_wl.setValue(0.0)
        self.spn_wl.setSuffix(" mm")
        self.spn_wl.valueChanged.connect(self._on_spin_wl)

        btn_reset_cam = QPushButton("Centra Vista 3D")
        wl_bar.addWidget(self.chk_wl)
        wl_bar.addWidget(self.sld_wl, 1)
        wl_bar.addWidget(self.spn_wl)
        wl_bar.addWidget(btn_reset_cam)
        right.addLayout(wl_bar)

        self.viewer_3d = Propeller3DWidget()
        self.viewer_3d.file_dropped.connect(self.load_file_requested.emit)
        btn_reset_cam.clicked.connect(self.viewer_3d.reset_view)
        right.addWidget(self.viewer_3d, 1)

        note_3d = QLabel(
            "Allineamento automatico: albero +Z, avanzamento +Z, rotazione LH (ω < 0). Trascina qui qualsiasi .stp/.step/.stl — il foro mozzo viene sempre tappato per OpenFOAM."
        )
        note_3d.setWordWrap(True)
        note_3d.setObjectName("MutedText")
        right.addWidget(note_3d)

        splitter.addWidget(right_frame)
        splitter.setSizes([470, 720])

    def _toggle_sections_table(self, checked: bool):
        self.tbl_sections.setVisible(checked)
        self.btn_toggle_secs.setText("Nascondi Tabella" if checked else "Mostra Tabella")

    def _on_slider_wl(self, val: int):
        self.spn_wl.blockSignals(True)
        self.spn_wl.setValue(float(val))
        self.spn_wl.blockSignals(False)
        self._update_wl()

    def _on_spin_wl(self, val: float):
        self.sld_wl.blockSignals(True)
        self.sld_wl.setValue(int(round(val)))
        self.sld_wl.blockSignals(False)
        self._update_wl()

    def _update_wl(self):
        self.viewer_3d.set_waterline(self.spn_wl.value(), self.chk_wl.isChecked())

    def _browse_file(self):
        fp, _ = QFileDialog.getOpenFileName(
            self,
            "Seleziona Elica STEP o STL",
            "",
            "CAD Elica (*.stp *.step *.stl);;Tutti i file (*.*)",
        )
        if fp:
            self.load_file_requested.emit(fp)

    def display_propeller(self, prop_data: dict, has_known_cfd: bool = False):
        m = prop_data.get("metrology", {})
        nm = prop_data.get("name", "-")
        cfd_txt = "CFD Reale in Cache" if has_known_cfd else "Nuova Geometria — Stima / Esegui CFD"
        col = "#34D399" if has_known_cfd else "#FBBF24"
        self.lbl_loaded.setText(
            f"<b>{nm}</b>  ({prop_data.get('ext', '').upper()}, {m.get('ntri', 0):,} triangoli)<br>"
            f"<span style='color:{col}; font-weight:600;'>● {cfd_txt}</span>  "
            f"<span style='color:#64748B;'>| Hash {prop_data.get('geom_hash', '')[:10]}</span>"
        )

        self._kv_labels["diam"].setText(f"{m.get('D_mm', 0):.2f} mm ({m.get('D_in', 0):.3f}\")")
        self._kv_labels["blades"].setText(f"{m.get('n_blades', 3)} pale {m.get('rotation', 'LH')}")
        self._kv_labels["ear"].setText(f"{m.get('EAR', 0):.3f}")
        self._kv_labels["rake"].setText(f"{m.get('te_rake_deg', 0):.2f}°")
        self._kv_labels["p_entry"].setText(f"{m.get('pitch_entry_07_in', 0):.2f}\"")
        self._kv_labels["p_chord"].setText(f"{m.get('pitch_chord_07_in', 0):.2f}\" ({m.get('pitch_07_mm', 0):.1f} mm)")
        self._kv_labels["p_exit"].setText(f"{m.get('pitch_exit_07_in', 0):.2f}\"")
        self._kv_labels["t_te"].setText(f"{m.get('t_te_07_mm', 0):.2f} mm")
        self._kv_labels["hub_od"].setText(f"{m.get('hub_od_mm', 0):.2f} mm")
        bore = float(m.get("hub_bore_mm", 0.0))
        self._kv_labels["hub_bore"].setText(f"{bore:.1f} mm -> Tappato" if bore > 1.0 else "Pieno / Scansione (Chiuso)")

        secs = m.get("sections", [])
        self.tbl_sections.setRowCount(len(secs))
        for r, s in enumerate(secs):
            is_07 = abs(float(s.get("r_R", 0.0)) - 0.70) < 0.03
            vals = [
                f"{s.get('r_R', 0):.2f}",
                f"{s.get('chord_mm', 0):.1f}",
                f"{s.get('pitch_chord_in', 0):.2f}\"",
                f"{s.get('pitch_entry_in', 0):.2f}\"",
                f"{s.get('pitch_exit_in', 0):.2f}\"",
                f"{s.get('t_te_mm', 0):.2f}",
            ]
            for c, txt in enumerate(vals):
                fg = "#22D3EE" if is_07 else ("#F1F5F9" if c in (0, 2) else "#CBD5E1")
                bg = (6, 182, 212, 26) if is_07 else None
                it = make_table_item(txt, fg_hex=fg, bg_rgba=bg, bold=is_07 or (c == 0))
                self.tbl_sections.setItem(r, c, it)

        self.viewer_3d.set_mesh(prop_data.get("preview_tris_mm"), label=nm)
