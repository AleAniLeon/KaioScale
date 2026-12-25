"""
Tab 1 - 1. Elica: Apple HIG Propeller Studio, Async STEP/STL Drop,
Animated Metrology Count-Up, Fixed Radial Pitch/Chord Table, Canonical Optimizer,
and GPU OpenGL Shaded 3D Viewport.
"""
from __future__ import annotations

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
    QDoubleSpinBox,
    QSlider,
    QSplitter,
    QScrollArea,
)

from src.ui.design_tokens import get_theme_manager
from src.ui.theme import style_modern_table, make_table_item
from src.ui.components import (
    GlassCard,
    AppleButton,
    AppleSwitch,
    AnimatedKpiTile,
    SkeletonBar,
    svg_icon,
)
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
        get_theme_manager().theme_changed.connect(lambda _p: self._refresh_icons())

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setSpacing(16)
        root.setContentsMargins(0, 4, 0, 4)

        splitter = QSplitter(Qt.Horizontal)
        root.addWidget(splitter)

        # LEFT PANEL inside smooth ScrollArea
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_w = QWidget()
        left = QVBoxLayout(left_w)
        left.setSpacing(16)
        left.setContentsMargins(2, 2, 10, 8)

        # Card 1: Load & Reference Chips
        load_card = GlassCard(accent=False)
        lc = QVBoxLayout(load_card)
        lc.setContentsMargins(20, 18, 20, 18)
        lc.setSpacing(12)

        t_lbl = QLabel("Carica Elica (.stp / .step / .stl)")
        t_lbl.setObjectName("SectionTitle")
        lc.addWidget(t_lbl)

        self.lbl_loaded = QLabel("Nessuna elica caricata — trascina un file sulla vista 3D o usa Sfoglia.")
        self.lbl_loaded.setWordWrap(True)
        self.lbl_loaded.setObjectName("MutedText")
        lc.addWidget(self.lbl_loaded)

        # Skeleton shimmer bar shown during async STEP loading
        self.skeleton_load = SkeletonBar(height=18, radius=9)
        self.skeleton_load.hide()
        lc.addWidget(self.skeleton_load)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.btn_browse = AppleButton("Sfoglia STEP / STL…")
        self.btn_browse.setObjectName("PrimaryBtn")
        self.btn_browse.clicked.connect(self._browse_file)

        self.btn_opt_gen = AppleButton("Genera Variante Ottimizzata")
        self.btn_opt_gen.setToolTip(
            "Genera o aggiorna la variante CLEAVER canonica (<nome>_OPT) tarata su 13.950–14.100 RPM "
            "partendo sempre dalla geometria originale (nessun accumulo su click ripetuti)."
        )
        self.btn_opt_gen.clicked.connect(self.generate_optimized_requested.emit)
        btn_row.addWidget(self.btn_browse)
        btn_row.addWidget(self.btn_opt_gen)
        lc.addLayout(btn_row)

        ex_lbl = QLabel("Eliche di riferimento UIM F125 (CFD Reale validata)")
        ex_lbl.setObjectName("MutedText")
        lc.addWidget(ex_lbl)

        ex_row = QHBoxLayout()
        ex_row.setSpacing(8)
        for label, fname in (
            ("F125_OPT_V2", "F125_OPT_V2.step"),
            ("USA.stp", "USA.stp"),
            ("B-004-2.stp", "B-004-2.stp"),
        ):
            b = AppleButton(label)
            b.clicked.connect(lambda _chk=False, fn=fname: self.load_example_requested.emit(fn))
            ex_row.addWidget(b)
        lc.addLayout(ex_row)
        left.addWidget(load_card)

        # Card 2: Metrology 0.7R Animated KPI Grid
        met_card = GlassCard()
        mc = QVBoxLayout(met_card)
        mc.setContentsMargins(20, 18, 20, 18)
        mc.setSpacing(12)

        m_lbl = QLabel("Geometria & Metrologia Rilevata (0.7R)")
        m_lbl.setObjectName("SectionTitle")
        mc.addWidget(m_lbl)

        self.grid = QGridLayout()
        self.grid.setSpacing(10)
        self._kv_tiles: dict[str, AnimatedKpiTile] = {}
        self._kv_labels = self._kv_tiles  # backward-compatible attribute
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
            ("hub_bore", "Foro Mozzo (CFD)"),
        ]
        for idx, (k, title) in enumerate(fields):
            tile = AnimatedKpiTile(title)
            tile.lbl_value.setStyleSheet("font-size: 15px; font-weight: 700;")
            self._kv_tiles[k] = tile
            self.grid.addWidget(tile, idx // 2, idx % 2)
        mc.addLayout(self.grid)
        left.addWidget(met_card)

        # Card 3: Radial Sections Table (FIXED key mapping: pitch_in / p_front_in / p_aft_in!)
        sec_card = GlassCard()
        sc = QVBoxLayout(sec_card)
        sc.setContentsMargins(20, 16, 20, 16)
        sc.setSpacing(10)

        sec_hdr = QHBoxLayout()
        sec_lbl = QLabel("Distribuzione Radiale Passo & Corda (r/R)")
        sec_lbl.setObjectName("SectionTitle")
        self.btn_toggle_secs = AppleButton("Nascondi")
        self.btn_toggle_secs.setObjectName("GhostBtn")
        self.btn_toggle_secs.setCheckable(True)
        self.btn_toggle_secs.setChecked(True)
        self.btn_toggle_secs.clicked.connect(self._toggle_sections_table)
        sec_hdr.addWidget(sec_lbl)
        sec_hdr.addStretch()
        sec_hdr.addWidget(self.btn_toggle_secs)
        sc.addLayout(sec_hdr)

        self.tbl_sections = QTableWidget(0, 6)
        self.tbl_sections.setHorizontalHeaderLabels(
            ["r/R", "Corda (mm)", "Passo Corda", "Ingresso", "Uscita", "TE (mm)"]
        )
        self.tbl_sections.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        style_modern_table(self.tbl_sections, editable=False, row_height=34)
        self.tbl_sections.setMinimumHeight(210)
        sc.addWidget(self.tbl_sections)
        left.addWidget(sec_card)

        # Bottom Action Row
        act_bar = QHBoxLayout()
        act_bar.setSpacing(10)
        self.btn_go_sim = AppleButton("Simula Subito →")
        self.btn_go_sim.setObjectName("SuccessBtn")
        self.btn_go_sim.clicked.connect(self.run_quick_sim_requested.emit)
        self.btn_add_cmp = AppleButton("Aggiungi al Confronto")
        self.btn_add_cmp.setToolTip("Aggiunge l'elica attiva al confronto A/B affiancato.")
        self.btn_add_cmp.clicked.connect(self.add_to_comparison_requested.emit)
        act_bar.addWidget(self.btn_go_sim, 2)
        act_bar.addWidget(self.btn_add_cmp, 1)
        left.addLayout(act_bar)
        left.addStretch()

        left_scroll.setWidget(left_w)
        splitter.addWidget(left_scroll)

        # RIGHT PANEL: GPU Shaded 3D Viewport + Waterline Controls
        right_card = GlassCard()
        right = QVBoxLayout(right_card)
        right.setContentsMargins(16, 16, 16, 14)
        right.setSpacing(12)

        wl_bar = QHBoxLayout()
        wl_bar.setSpacing(12)
        self.chk_wl = AppleSwitch("Piano d'acqua")
        self.chk_wl.setChecked(True)
        self.chk_wl.toggled.connect(self._update_wl)

        self.sld_wl = QSlider(Qt.Horizontal)
        self.sld_wl.setRange(-30, 60)
        self.sld_wl.setValue(0)
        self.sld_wl.setToolTip("Trascina per spostare la linea acqua (0 mm = 50%, +45 mm = Lift giù).")
        self.sld_wl.valueChanged.connect(self._on_slider_wl)

        self.spn_wl = QDoubleSpinBox()
        self.spn_wl.setRange(-30.0, 60.0)
        self.spn_wl.setValue(0.0)
        self.spn_wl.setSuffix(" mm")
        self.spn_wl.setFixedWidth(104)
        self.spn_wl.valueChanged.connect(self._on_spin_wl)

        self.btn_reset_cam = AppleButton("Centra 3D")
        self.btn_reset_cam.setObjectName("GhostBtn")
        wl_bar.addWidget(self.chk_wl)
        wl_bar.addWidget(self.sld_wl, 1)
        wl_bar.addWidget(self.spn_wl)
        wl_bar.addWidget(self.btn_reset_cam)
        right.addLayout(wl_bar)

        self.viewer_3d = Propeller3DWidget()
        self.viewer_3d.file_dropped.connect(self.load_file_requested.emit)
        self.btn_reset_cam.clicked.connect(self.viewer_3d.reset_view)
        right.addWidget(self.viewer_3d, 1)

        note_3d = QLabel(
            "Allineamento automatico: albero +Z, avanzamento +Z, rotazione LH (ω < 0). "
            "Il foro del mozzo è sempre tappato prima della mesh CFD OpenFOAM."
        )
        note_3d.setWordWrap(True)
        note_3d.setObjectName("MutedText")
        right.addWidget(note_3d)

        splitter.addWidget(right_card)
        splitter.setSizes([500, 740])
        self._refresh_icons()

    def _refresh_icons(self):
        pal = get_theme_manager().palette
        self.btn_browse.setIcon(svg_icon("folder", pal.text_on_accent, 15))
        self.btn_opt_gen.setIcon(svg_icon("sparkle", pal.accent, 15))
        self.btn_go_sim.setIcon(svg_icon("play", "#FFFFFF", 14))
        self.btn_add_cmp.setIcon(svg_icon("plus", pal.text_primary, 14))
        self.btn_reset_cam.setIcon(svg_icon("refresh", pal.text_secondary, 14))

    def set_loading_skeleton(self, loading: bool):
        self.skeleton_load.setVisible(loading)
        self.btn_browse.setEnabled(not loading)
        self.btn_opt_gen.setEnabled(not loading)

    def _toggle_sections_table(self, checked: bool):
        self.tbl_sections.setVisible(checked)
        self.btn_toggle_secs.setText("Nascondi" if checked else "Mostra")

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
        pal = get_theme_manager().palette
        self.set_loading_skeleton(False)
        m = prop_data.get("metrology", {})
        nm = prop_data.get("name", "-")
        cfd_txt = "CFD Reale in Cache" if has_known_cfd else "Nuova Geometria (Stima / Esegui CFD)"
        col = pal.success if has_known_cfd else pal.warning
        self.lbl_loaded.setText(
            f"<b style='color:{pal.text_primary}; font-size:14px;'>{nm}</b> "
            f"<span style='color:{pal.text_muted};'>({prop_data.get('ext', '').upper()} • {m.get('ntri', 0):,} triangoli)</span><br>"
            f"<span style='color:{col}; font-weight:600;'>● {cfd_txt}</span>  "
            f"<span style='color:{pal.text_muted};'>• Hash {prop_data.get('geom_hash', '')[:10]}</span>"
        )

        # Animated count-up for numeric metrology KPIs!
        self._kv_tiles["diam"].set_value_animated(
            float(m.get("D_mm", 0.0)), "{:.2f}", " mm", start_from_zero=True,
            subtext=f"{m.get('D_in', 0):.3f}\"",
        )
        self._kv_tiles["blades"].setText(f"{m.get('n_blades', 3)} pale {m.get('rotation', 'LH')}")
        self._kv_tiles["ear"].set_value_animated(float(m.get("EAR", 0.0)), "{:.3f}", "", start_from_zero=True)
        self._kv_tiles["rake"].set_value_animated(float(m.get("te_rake_deg", 0.0)), "{:.2f}", "°", start_from_zero=True)
        self._kv_tiles["p_entry"].set_value_animated(float(m.get("pitch_entry_07_in", 0.0)), "{:.2f}", '"', start_from_zero=True)
        self._kv_tiles["p_chord"].set_value_animated(
            float(m.get("pitch_chord_07_in", 0.0)), "{:.2f}", '"', start_from_zero=True,
            subtext=f"{m.get('pitch_07_mm', 0):.1f} mm",
        )
        self._kv_tiles["p_exit"].set_value_animated(float(m.get("pitch_exit_07_in", 0.0)), "{:.2f}", '"', start_from_zero=True)
        self._kv_tiles["t_te"].set_value_animated(float(m.get("t_te_07_mm", 0.0)), "{:.2f}", " mm", start_from_zero=True)
        self._kv_tiles["hub_od"].set_value_animated(float(m.get("hub_od_mm", 0.0)), "{:.2f}", " mm", start_from_zero=True)
        bore = float(m.get("hub_bore_mm", 0.0))
        self._kv_tiles["hub_bore"].setText(f"{bore:.1f} mm → Tappato" if bore > 1.0 else "Pieno / Chiuso")

        # FIXED BUG: metrology.py exports 'pitch_in', 'p_front_in', 'p_aft_in'!
        secs = m.get("sections", [])
        self.tbl_sections.setRowCount(len(secs))
        for r, s in enumerate(secs):
            is_07 = abs(float(s.get("r_R", 0.0)) - 0.70) < 0.03
            p_ch = float(s.get("pitch_in", s.get("pitch_chord_in", 0.0)))
            p_in = float(s.get("p_front_in", s.get("pitch_entry_in", 0.0)))
            p_ex = float(s.get("p_aft_in", s.get("pitch_exit_in", 0.0)))
            vals = [
                f"{float(s.get('r_R', 0.0)):.2f}",
                f"{float(s.get('chord_mm', 0.0)):.1f}",
                f'{p_ch:.2f}"',
                f'{p_in:.2f}"',
                f'{p_ex:.2f}"',
                f"{float(s.get('t_te_mm', 0.0)):.2f}",
            ]
            for c, txt in enumerate(vals):
                fg = pal.accent if is_07 else (pal.text_primary if c in (0, 2) else pal.text_secondary)
                bg = (10, 132, 255, 28) if is_07 else None
                it = make_table_item(txt, fg_hex=fg, bg_rgba=bg, bold=is_07 or (c == 0))
                self.tbl_sections.setItem(r, c, it)

        self.viewer_3d.set_mesh(prop_data.get("aligned_tris_mm", prop_data.get("preview_tris_mm")), label=nm)
