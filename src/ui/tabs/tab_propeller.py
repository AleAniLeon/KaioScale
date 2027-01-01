"""
Page 1 - Elica: Frosted Glass Bento Layout with Large 3D Hero Viewer on the Left
and Load Card + Animated Geometry Mini-Cards + Fixed Radial Sections Table on the Right.
(Part B Removed: Zero references to 'Genera Variante Ottimizzata'.)
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QFileDialog,
    QTableWidget,
    QHeaderView,
    QDoubleSpinBox,
    QSplitter,
)

from src.ui.design_tokens import get_theme_manager, RADIUS_CARD, concentric_radius
from src.ui.theme import style_modern_table, make_table_item
from src.ui.components import (
    FrostedGlassCard,
    IconBadge,
    GlassButton,
    GlassSwitch,
    GlassSlider,
    AnimatedKpiTile,
    SkeletonBar,
    AutoFadeScrollArea,
    svg_icon,
)
from src.ui.widgets.prop_3d_viewer import Propeller3DWidget


class TabPropeller(QWidget):
    load_file_requested = Signal(str)
    load_example_requested = Signal(str)
    run_quick_sim_requested = Signal()
    add_to_comparison_requested = Signal()

    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._last_prop_data: dict | None = None
        self._last_has_cfd: bool = False
        self._build_ui()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _pal):
        self._refresh_icons()
        if self._last_prop_data is not None:
            self._update_loaded_header(self._last_prop_data, self._last_has_cfd)

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setSpacing(14)
        root.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter(Qt.Horizontal)
        root.addWidget(splitter)

        # =====================================================================
        # LEFT (HERO): Large Frosted Glass 3D Viewport Card
        # (Zero QGraphicsEffect on FrostedGlassCard -> 100% OpenGL-safe!)
        # =====================================================================
        hero_card = FrostedGlassCard(radius=RADIUS_CARD, elevated=True)
        hl = QVBoxLayout(hero_card)
        hl.setContentsMargins(16, 16, 16, 16)
        hl.setSpacing(8)

        hero_hdr = QHBoxLayout()
        hero_hdr.setSpacing(10)
        hero_hdr.addWidget(IconBadge("cube", accent_role="indigo", size=34))
        ht = QLabel("Modello 3D Interattivo")
        ht.setObjectName("SectionTitle")
        hero_hdr.addWidget(ht)
        hero_hdr.addStretch()

        self.chk_wl = GlassSwitch("Piano d'acqua")
        self.chk_wl.setChecked(True)
        self.chk_wl.toggled.connect(self._update_wl)
        hero_hdr.addWidget(self.chk_wl)

        self.sld_wl = GlassSlider(Qt.Horizontal, unit=" mm")
        self.sld_wl.setRange(-30, 60)
        self.sld_wl.setValue(0)
        self.sld_wl.setFixedWidth(105)
        self.sld_wl.setToolTip("Altezza linea acqua: 0 mm = 50% rettilineo, +45 mm = Lift giù.")
        self.sld_wl.valueChanged.connect(self._on_slider_wl)
        hero_hdr.addWidget(self.sld_wl)

        self.spn_wl = QDoubleSpinBox()
        self.spn_wl.setRange(-30.0, 60.0)
        self.spn_wl.setValue(0.0)
        self.spn_wl.setSuffix(" mm")
        self.spn_wl.setFixedWidth(84)
        self.spn_wl.valueChanged.connect(self._on_spin_wl)
        hero_hdr.addWidget(self.spn_wl)

        self.btn_reset_cam = GlassButton("Centra")
        self.btn_reset_cam.setObjectName("GhostBtn")
        hero_hdr.addWidget(self.btn_reset_cam)
        hl.addLayout(hero_hdr)

        self.viewer_3d = Propeller3DWidget()
        self.viewer_3d.file_dropped.connect(self.load_file_requested.emit)
        self.btn_reset_cam.clicked.connect(self.viewer_3d.reset_view)
        hl.addWidget(self.viewer_3d, 1)

        note_3d = QLabel(
            "Allineamento automatico (+Z avanti, LH ω < 0)  •  Mozzo sempre tappato in CFD (close_hub_bore=True)"
        )
        note_3d.setObjectName("MutedText")
        hl.addWidget(note_3d)
        splitter.addWidget(hero_card)

        # =====================================================================
        # RIGHT: Frosted Load Card + Animated Geometry Bento Mini-Cards + Radial Table
        # =====================================================================
        self.right_scroll = AutoFadeScrollArea()
        self.right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_w = QWidget()
        right = QVBoxLayout(right_w)
        right.setSpacing(8)
        right.setContentsMargins(2, 0, 12, 8)

        # Card 1: Load & Quick Actions
        load_card = FrostedGlassCard(radius=RADIUS_CARD, elevated=True)
        lc = QVBoxLayout(load_card)
        lc.setContentsMargins(14, 10, 14, 10)
        lc.setSpacing(6)

        l_hdr = QHBoxLayout()
        l_hdr.setSpacing(10)
        l_hdr.addWidget(IconBadge("propeller", accent_role="accent", size=30))
        t_lbl = QLabel("Elica Attiva & Caricamento")
        t_lbl.setObjectName("SectionTitle")
        l_hdr.addWidget(t_lbl)
        l_hdr.addStretch()
        lc.addLayout(l_hdr)

        self.lbl_loaded = QLabel("Trascina un file .stp / .step / .stl nel viewer 3D o usa Sfoglia.")
        self.lbl_loaded.setWordWrap(True)
        self.lbl_loaded.setObjectName("MutedText")
        lc.addWidget(self.lbl_loaded)

        self.skeleton_load = SkeletonBar(height=14, radius=7)
        self.skeleton_load.hide()
        lc.addWidget(self.skeleton_load)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_browse = GlassButton("Sfoglia File")
        self.btn_browse.setObjectName("PrimaryBtn")
        self.btn_browse.clicked.connect(self._browse_file)

        self.btn_go_sim = GlassButton("Simula")
        self.btn_go_sim.setObjectName("IndigoBtn")
        self.btn_go_sim.clicked.connect(self.run_quick_sim_requested.emit)

        self.btn_add_cmp = GlassButton("Confronta")
        self.btn_add_cmp.clicked.connect(self.add_to_comparison_requested.emit)

        btn_row.addWidget(self.btn_browse, 3)
        btn_row.addWidget(self.btn_go_sim, 2)
        btn_row.addWidget(self.btn_add_cmp, 2)
        lc.addLayout(btn_row)

        ex_row = QHBoxLayout()
        ex_row.setSpacing(6)
        for label, fname in (
            ("F125_OPT_V2", "F125_OPT_V2.step"),
            ("USA", "USA.stp"),
            ("B-004-2", "B-004-2.stp"),
        ):
            b = GlassButton(label)
            b.setStyleSheet("padding: 5px 10px; font-size: 12px;")
            b.clicked.connect(lambda _chk=False, fn=fname: self.load_example_requested.emit(fn))
            ex_row.addWidget(b, 1)
        lc.addLayout(ex_row)
        right.addWidget(load_card)

        # Card 2: Geometry Mini-Cards Bento Grid (concentric inner radius = 24 - 8 = 16)
        geo_wrap = FrostedGlassCard(radius=RADIUS_CARD, elevated=True)
        gl = QVBoxLayout(geo_wrap)
        gl.setContentsMargins(14, 10, 14, 10)
        gl.setSpacing(6)

        g_hdr = QHBoxLayout()
        g_hdr.setSpacing(10)
        g_hdr.addWidget(IconBadge("ruler", accent_role="cyan", size=30))
        gt = QLabel("Geometria & Metrologia (0.7R)")
        gt.setObjectName("SectionTitle")
        g_hdr.addWidget(gt)
        g_hdr.addStretch()
        gl.addLayout(g_hdr)

        kv_grid = QGridLayout()
        kv_grid.setSpacing(6)
        self._kv_tiles: dict[str, AnimatedKpiTile] = {}
        kv_defs = [
            ("diam", "Diametro D", "ruler", "accent", 0, 0, "Diametro esterno complessivo dell'elica in millimetri."),
            ("ear", "EAR Area", "water", "cyan", 0, 1, "Expanded Area Ratio: rapporto tra area delle pale e area del disco spazzato."),
            ("p_chord", "Passo 0.7R", "propeller", "accent", 1, 0, "Passo geometrico misurato al 70% del raggio: avanzamento teorico per giro in pollici."),
            ("p_exit", "Passo Cup", "bolt", "indigo", 1, 1, "Passo effettivo sul bordo d'uscita (cup): determina il carico e la spinta in allungo."),
            ("p_entry", "Ingresso 0.7R", "sliders", "indigo", 2, 0, "Passo sul bordo d'attacco al 70% del raggio: influisce su penetrazione e accelerazione."),
            ("rake", "Rake Uscita", "gauge", "indigo", 2, 1, "Inclinazione longitudinale delle pale: aiuta a sollevare la prua della barca."),
            ("t_te", "Spessore TE", "cube", "cyan", 3, 0, "Spessore del bordo d'uscita (Trailing Edge): incide su resistenza e robustezza."),
            ("hub_bore", "Mozzo CFD", "shield", "success", 3, 1, "Foro interno del mozzo (sempre tappato automaticamente per la simulazione CFD)."),
        ]
        inner_r = int(concentric_radius(RADIUS_CARD, 8))
        for k, label, ic, role, rr, cc, tip in kv_defs:
            tile = AnimatedKpiTile(
                label,
                icon_name=ic,
                accent_role=role,
                radius=inner_r,
                reserve_subtext_row=True,
            )
            tile.setToolTip(tip)
            tile.layout().setContentsMargins(10, 6, 10, 6)
            tile.layout().setSpacing(1)
            tile.lbl_value.setStyleSheet("font-size: 15px; font-weight: 700;")
            self._kv_tiles[k] = tile
            kv_grid.addWidget(tile, rr, cc)
        gl.addLayout(kv_grid)
        right.addWidget(geo_wrap)

        # Card 3: Expandable Radial Pitch & Chord Table
        self.sec_card = FrostedGlassCard(radius=RADIUS_CARD, elevated=True)
        sl = QVBoxLayout(self.sec_card)
        sl.setContentsMargins(14, 8, 14, 10)
        sl.setSpacing(6)

        shdr = QHBoxLayout()
        s_title = QLabel("Distribuzione Radiale (0.30R – 0.90R)")
        s_title.setObjectName("SectionTitle")
        self.btn_toggle_secs = GlassButton("Mostra")
        self.btn_toggle_secs.setObjectName("GhostBtn")
        self.btn_toggle_secs.setCheckable(True)
        self.btn_toggle_secs.setChecked(False)
        self.btn_toggle_secs.toggled.connect(self._toggle_sections_table)
        shdr.addWidget(s_title)
        shdr.addStretch()
        shdr.addWidget(self.btn_toggle_secs)
        sl.addLayout(shdr)

        self.tbl_sections = QTableWidget(0, 6)
        sec_headers = [
            ("r/R", "Frazione radiale rispetto al raggio massimo"),
            ("Corda", "Lunghezza corda locale della pala (mm)"),
            ("P. Corda", "Passo geometrico della linea di corda (pollici)"),
            ("Ingresso", "Passo locale sul bordo d'attacco (pollici)"),
            ("Uscita", "Passo locale / cup sul bordo d'uscita (pollici)"),
            ("TE (mm)", "Spessore del bordo d'uscita (mm)"),
        ]
        self.tbl_sections.setHorizontalHeaderLabels([h[0] for h in sec_headers])
        for ci, (_, tip) in enumerate(sec_headers):
            it_h = self.tbl_sections.horizontalHeaderItem(ci)
            if it_h:
                it_h.setToolTip(tip)
        self.tbl_sections.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        style_modern_table(self.tbl_sections, editable=False, row_height=34)
        self.tbl_sections.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tbl_sections.setMinimumHeight(276)
        self.tbl_sections.setVisible(False)
        sl.addWidget(self.tbl_sections)
        right.addWidget(self.sec_card)
        right.addStretch(1)

        self.right_scroll.setWidget(right_w)
        splitter.addWidget(self.right_scroll)
        splitter.setSizes([640, 580])
        self._refresh_icons()

    def _refresh_icons(self):
        pal = get_theme_manager().palette
        self.btn_browse.setIcon(svg_icon("folder", "#FFFFFF", 15))
        self.btn_go_sim.setIcon(svg_icon("play", "#FFFFFF", 14))
        self.btn_add_cmp.setIcon(svg_icon("plus", pal.text_primary, 14))
        self.btn_reset_cam.setIcon(svg_icon("refresh", pal.text_secondary, 14))

    def set_loading_skeleton(self, loading: bool):
        self.skeleton_load.setVisible(loading)
        self.btn_browse.setEnabled(not loading)

    def _toggle_sections_table(self, checked: bool):
        if checked:
            nrows = max(7, self.tbl_sections.rowCount())
            self.tbl_sections.setFixedHeight(38 + nrows * 34 + 8)
        self.tbl_sections.setVisible(checked)
        self.btn_toggle_secs.setText("Nascondi" if checked else "Mostra")
        if checked:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(
                10,
                lambda: self.right_scroll.verticalScrollBar().setValue(
                    self.right_scroll.verticalScrollBar().maximum()
                ),
            )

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
            self.window(),
            "Seleziona Elica STEP o STL",
            "",
            "CAD Elica (*.stp *.step *.stl);;Tutti i file (*.*)",
        )
        if fp:
            self.load_file_requested.emit(fp)

    def _update_loaded_header(self, prop_data: dict, has_known_cfd: bool):
        import html as _html
        pal = get_theme_manager().palette
        m = prop_data.get("metrology", {})
        nm = _html.escape(str(prop_data.get("name", "-")), quote=True)
        ext = _html.escape(str(prop_data.get("ext", "")).upper(), quote=True)
        rot = _html.escape(str(m.get("rotation", "LH")), quote=True)
        is_ref_profile = bool(prop_data.get("is_builtin_reference"))
        if is_ref_profile and has_known_cfd:
            cfd_txt = "Profilo Riferimento • CFD Reale in Cache"
        elif has_known_cfd:
            cfd_txt = "CFD Reale in Cache"
        else:
            cfd_txt = "Nuova Geometria (Stima / Esegui CFD)"
        col = pal.success if has_known_cfd else pal.indigo
        self.lbl_loaded.setText(
            f"<b style='color:{pal.text_primary}; font-size:14px;'>{nm}</b> "
            f"<span style='color:{pal.text_muted};'>({ext} • {m.get('ntri', 0):,} tri • {m.get('n_blades', 3)}p {rot})</span><br>"
            f"<span style='color:{col}; font-weight:700;'>● {cfd_txt}</span>"
        )

    def display_propeller(self, prop_data: dict, has_known_cfd: bool = False):
        pal = get_theme_manager().palette
        self._last_prop_data = prop_data
        self._last_has_cfd = has_known_cfd
        self.set_loading_skeleton(False)
        m = prop_data.get("metrology", {})
        nm = prop_data.get("name", "-")
        self._update_loaded_header(prop_data, has_known_cfd)

        self._kv_tiles["diam"].set_value_animated(
            float(m.get("D_mm", 0.0)), "{:.2f}", " mm", start_from_zero=True,
            subtext=f"{m.get('D_in', 0):.3f}\"",
        )
        self._kv_tiles["ear"].set_value_animated(float(m.get("EAR", 0.0)), "{:.3f}", "", start_from_zero=True)
        self._kv_tiles["p_chord"].set_value_animated(
            float(m.get("pitch_chord_07_in", 0.0)), "{:.2f}", '"', start_from_zero=True,
            subtext=f"{m.get('pitch_07_mm', 0):.1f} mm",
        )
        self._kv_tiles["p_exit"].set_value_animated(float(m.get("pitch_exit_07_in", 0.0)), "{:.2f}", '"', start_from_zero=True)
        self._kv_tiles["p_entry"].set_value_animated(float(m.get("pitch_entry_07_in", 0.0)), "{:.2f}", '"', start_from_zero=True)
        self._kv_tiles["rake"].set_value_animated(float(m.get("te_rake_deg", 0.0)), "{:.2f}", "°", start_from_zero=True)
        self._kv_tiles["t_te"].set_value_animated(float(m.get("t_te_07_mm", 0.0)), "{:.2f}", " mm", start_from_zero=True)
        bore = float(m.get("hub_bore_mm", 0.0))
        od = float(m.get("hub_od_mm", 0.0))
        self._kv_tiles["hub_bore"].setText(f"{bore:.1f} mm → Tappato" if bore > 1.0 else "Mozzo Chiuso")
        self._kv_tiles["hub_bore"].set_subtext(f"Ø Est. {od:.1f} mm")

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
            from src.ui.design_tokens import parse_color as _pc
            _ac = _pc(pal.accent)
            for c, txt in enumerate(vals):
                fg = pal.accent if is_07 else (pal.text_primary if c in (0, 2) else pal.text_secondary)
                bg = (_ac.red(), _ac.green(), _ac.blue(), 26) if is_07 else None
                self.tbl_sections.setItem(r, c, make_table_item(txt, fg_hex=fg, bg_rgba=bg, bold=is_07 or (c == 0)))

        self.viewer_3d.set_mesh(prop_data.get("aligned_tris_mm", prop_data.get("preview_tris_mm")), label=nm)
