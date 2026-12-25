"""
KaioScale Easy Mode — Guided 3-Step Liquid Glass Interface:
  Step 1: Scegli l'Elica (3 reference propeller hero cards + "Carica la tua" STEP/STL)
  Step 2: Scegli lo Scenario (strictly mapped to existing UIM F125 DEFAULT_SIM_CONFIG & A-E matrix!)
          Shows "Parametri personalizzati" badge + "Ripristina standard" when Pro was edited;
          NEVER overwrites Pro parameters silently!
  Step 3: Risultati Semplificati (5 essential KPIs with plain-Italian beginner tooltips,
          1-sentence clear verdict, 1 main speed chart, comparison bar vs references,
          and "Mostra dettagli (Pro)" button switching seamlessly to Pro on the same propeller).
"""
from __future__ import annotations

import copy
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QStackedWidget,
    QFileDialog,
)

from src.core.constants import DEFAULT_SIM_CONFIG, STANDARD_CFD_MATRIX
from src.ui.design_tokens import get_theme_manager, RADIUS_CARD
from src.ui.components import (
    FrostedGlassCard,
    GlassInnerContainer,
    IconBadge,
    GlassButton,
    PillSegmentedControl,
    AnimatedKpiTile,
    PillBarChart,
    ProgressRing,
    AutoFadeScrollArea,
    svg_icon,
)
from src.ui.widgets.charts import DarkChartWidget


# Real scenario presets derived STRICTLY from existing DEFAULT_SIM_CONFIG and STANDARD_CFD_MATRIX
EASY_SCENARIOS: list[dict] = [
    {
        "id": "race_standard",
        "title": "Gara standard UIM F125",
        "desc": "Giro completo 1171 m con 2 boe SX, pedale lift (-4.5 cm) e tutti i 5 punti A–E (acqua liscia, 190 kg).",
        "icon": "bolt",
        "role": "accent",
        "point_ids": ["A_highJ", "B_midJ", "C_lowJ", "D_turn", "E_lift45"],
        "config_overrides": {},  # Identical to DEFAULT_SIM_CONFIG!
    },
    {
        "id": "launch_lift",
        "title": "Solo partenza con lift",
        "desc": "Focus sullo spunto da fermo 0–120 km/h con lift giù (-4.5 cm, punto E) e accelerazione iniziale.",
        "icon": "play",
        "role": "success",
        "point_ids": ["A_highJ", "B_midJ", "C_lowJ", "D_turn", "E_lift45"],
        "config_overrides": {"lift_enabled": True, "lift_active": True},
    },
    {
        "id": "straight_fast",
        "title": "Solo rettilineo veloce",
        "desc": "Allungo puro in rettilineo ad assetto fisso 50% (punti A–C: 80, 105 e 128 km/h, senza intervento lift).",
        "icon": "gauge",
        "role": "indigo",
        "point_ids": ["A_highJ", "B_midJ", "C_lowJ"],
        "config_overrides": {"lift_enabled": False, "lift_active": False},
    },
]

EASY_REF_PROPS: list[dict] = [
    {
        "key": "F125_OPT_V2.step",
        "name": "F125_OPT_V2",
        "tag": "Ottimizzata bilanciata",
        "desc": "Massima efficienza sul giro UIM F125 · passo 10.37\" · spunto rapido con lift.",
        "icon": "sparkle",
        "role": "accent",
    },
    {
        "key": "USA.stp",
        "name": "USA",
        "tag": "Riferimento reale gara",
        "desc": "Elica reale collaudata in gara · passo 10.64\" · comportamento regolare su lago.",
        "icon": "propeller",
        "role": "indigo",
    },
    {
        "key": "B-004-2.stp",
        "name": "B-004-2",
        "tag": "Prototipo scarico",
        "desc": "Passo corto 9.48\" · uscita rapida in accelerazione ma tende a murare in allungo.",
        "icon": "cube",
        "role": "warning",
    },
]


class _SelectableCard(FrostedGlassCard):
    """Clickable Liquid Glass selection card for Easy Mode propellers and scenarios."""

    clicked = Signal(str)

    def __init__(self, item_id: str, title: str, subtitle: str, desc: str, icon: str, role: str = "accent", parent=None):
        super().__init__(radius=RADIUS_CARD, elevated=True, parent=parent)
        self.item_id = item_id
        self._selected = False
        self.setCursor(Qt.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        hdr.addWidget(IconBadge(icon, accent_role=role, size=36))
        t_col = QVBoxLayout()
        t_col.setSpacing(2)
        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("SectionTitle")
        self.lbl_sub = QLabel(subtitle)
        self.lbl_sub.setObjectName("MutedText")
        t_col.addWidget(self.lbl_title)
        t_col.addWidget(self.lbl_sub)
        hdr.addLayout(t_col, 1)
        self.lbl_check = QLabel("")
        self.lbl_check.setStyleSheet("font-size: 13px; font-weight: 700;")
        hdr.addWidget(self.lbl_check)
        lay.addLayout(hdr)

        self.lbl_desc = QLabel(desc)
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setObjectName("MutedText")
        lay.addWidget(self.lbl_desc, 1)

    def set_selected(self, selected: bool):
        self._selected = bool(selected)
        pal = get_theme_manager().palette
        if self._selected:
            self.set_accent_border(pal.accent)
            self.lbl_check.setText("✓ Selezionata")
            self.lbl_check.setStyleSheet(f"color: {pal.accent}; font-size: 12px; font-weight: 700;")
        else:
            self.set_accent_border(None)
            self.lbl_check.setText("")
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.item_id)
            event.accept()


class EasyModeView(QWidget):
    """3-Step Guided Easy Workspace wrapping the exact same physics engine as Pro Mode."""

    select_example_requested = Signal(str)
    load_custom_file_requested = Signal(str)
    run_easy_simulation_requested = Signal(str)  # scenario_id
    reset_pro_defaults_requested = Signal()
    show_details_pro_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._selected_prop_key = "F125_OPT_V2.step"
        self._selected_scenario_id = "race_standard"
        self._prop_cards: dict[str, _SelectableCard] = {}
        self._scen_cards: dict[str, _SelectableCard] = {}
        self._build_ui()
        get_theme_manager().theme_changed.connect(self._on_theme)

    def _on_theme(self, _p):
        self._sync_selection_borders()
        self._refresh_icons()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 6, 18, 12)
        root.setSpacing(12)

        # Top Liquid 3-Step Guided Stepper
        step_row = QHBoxLayout()
        step_row.addStretch()
        self.stepper = PillSegmentedControl(
            [
                ("1. Scegli Elica", "propeller"),
                ("2. Scenario", "sliders"),
                ("3. Risultati", "chart"),
            ],
            pill_style="gradient",
            height=42,
        )
        self.stepper.currentChanged.connect(self._on_step_changed)
        step_row.addWidget(self.stepper)
        step_row.addStretch()
        root.addLayout(step_row)

        # Main 36px Concentric Liquid Glass Bay
        bay = GlassInnerContainer()
        bl = QVBoxLayout(bay)
        bl.setContentsMargins(16, 16, 16, 16)
        self.stack = QStackedWidget()
        bl.addWidget(self.stack, 1)
        root.addWidget(bay, 1)

        self._build_step1_prop()
        self._build_step2_scenario()
        self._build_step3_results()

        self._sync_selection_borders()
        self._refresh_icons()

    def _build_step1_prop(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(14)

        head = QLabel("Passo 1 — Scegli l'elica da analizzare")
        head.setObjectName("PageTitle")
        sub = QLabel(
            "Seleziona una delle 3 eliche UIM Formula 125 già calibrate oppure carica il tuo file CAD (.stp / .step / .stl)."
        )
        sub.setObjectName("MutedText")
        lay.addWidget(head)
        lay.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(14)
        for idx, info in enumerate(EASY_REF_PROPS):
            card = _SelectableCard(
                info["key"], info["name"], info["tag"], info["desc"], info["icon"], info["role"]
            )
            card.clicked.connect(self._on_prop_card_clicked)
            self._prop_cards[info["key"]] = card
            grid.addWidget(card, idx // 2, idx % 2)

        # 4th Card: Custom file upload
        custom_card = _SelectableCard(
            "__custom__",
            "Carica la tua elica",
            "File STEP (.stp/.step) o STL",
            "Analisi automatica della geometria 3D, allineamento asse +Z e stima immediata delle prestazioni.",
            "folder",
            "cyan",
        )
        custom_card.clicked.connect(self._on_custom_card_clicked)
        self._prop_cards["__custom__"] = custom_card
        grid.addWidget(custom_card, 1, 1)
        lay.addLayout(grid, 1)

        footer = QHBoxLayout()
        self.lbl_step1_active = QLabel("Elica selezionata: F125_OPT_V2")
        self.lbl_step1_active.setObjectName("StatusPill")
        self.btn_to_step2 = GlassButton("Avanti: Scegli Scenario →")
        self.btn_to_step2.setObjectName("PrimaryBtn")
        self.btn_to_step2.setFixedHeight(42)
        self.btn_to_step2.clicked.connect(lambda: self.set_step(1))
        footer.addWidget(self.lbl_step1_active)
        footer.addStretch()
        footer.addWidget(self.btn_to_step2)
        lay.addLayout(footer)
        self.stack.addWidget(page)

    def _build_step2_scenario(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(14)

        top = QHBoxLayout()
        t_col = QVBoxLayout()
        head = QLabel("Passo 2 — Scegli lo scenario di prova")
        head.setObjectName("PageTitle")
        sub = QLabel(
            "Ogni scenario usa i preset reali UIM Formula 125 (190 kg, 125cc 2T ~60 CV, rapporto 1.5556:1)."
        )
        sub.setObjectName("MutedText")
        t_col.addWidget(head)
        t_col.addWidget(sub)
        top.addLayout(t_col, 1)

        # Badge shown ONLY when Pro parameters differ from standard defaults
        self.custom_banner = FrostedGlassCard(radius=18, elevated=False)
        cbl = QHBoxLayout(self.custom_banner)
        cbl.setContentsMargins(12, 6, 12, 6)
        cbl.setSpacing(8)
        self.lbl_custom_pro = QLabel("● Parametri personalizzati in Pro")
        self.lbl_custom_pro.setStyleSheet("font-weight: 700; font-size: 12px;")
        self.btn_restore_std = GlassButton("Ripristina standard")
        self.btn_restore_std.setObjectName("GhostBtn")
        self.btn_restore_std.setFixedHeight(30)
        self.btn_restore_std.clicked.connect(self.reset_pro_defaults_requested.emit)
        cbl.addWidget(self.lbl_custom_pro)
        cbl.addWidget(self.btn_restore_std)
        self.custom_banner.hide()
        top.addWidget(self.custom_banner, 0, Qt.AlignVCenter)
        lay.addLayout(top)

        sc_row = QHBoxLayout()
        sc_row.setSpacing(14)
        for sc in EASY_SCENARIOS:
            card = _SelectableCard(
                sc["id"], sc["title"], "Preset UIM F125", sc["desc"], sc["icon"], sc["role"]
            )
            card.clicked.connect(self._on_scenario_clicked)
            self._scen_cards[sc["id"]] = card
            sc_row.addWidget(card, 1)
        lay.addLayout(sc_row, 1)

        # Big prominent Simula button footer
        footer = QHBoxLayout()
        btn_back = GlassButton("← Indietro")
        btn_back.setObjectName("GhostBtn")
        btn_back.clicked.connect(lambda: self.set_step(0))

        self.btn_run_easy = GlassButton("Simula")
        self.btn_run_easy.setObjectName("PrimaryBtn")
        self.btn_run_easy.setFixedSize(230, 48)
        self.btn_run_easy.clicked.connect(self._on_run_clicked)

        footer.addWidget(btn_back)
        footer.addStretch()
        footer.addWidget(self.btn_run_easy)
        lay.addLayout(footer)
        self.stack.addWidget(page)

    def _build_step3_results(self):
        scroll = AutoFadeScrollArea()
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(12)
        lay.setContentsMargins(2, 2, 6, 4)

        # Header + Action to jump straight into Pro details on the same propeller
        hdr = QHBoxLayout()
        self.lbl_res_title = QLabel("Risultati — F125_OPT_V2")
        self.lbl_res_title.setObjectName("PageTitle")
        self.btn_new_test = GlassButton("Cambia Elica")
        self.btn_new_test.clicked.connect(lambda: self.set_step(0))
        self.btn_show_pro = GlassButton("Mostra dettagli (Pro) →")
        self.btn_show_pro.setObjectName("PrimaryBtn")
        self.btn_show_pro.clicked.connect(self.show_details_pro_requested.emit)
        hdr.addWidget(self.lbl_res_title)
        hdr.addStretch()
        hdr.addWidget(self.btn_new_test)
        hdr.addWidget(self.btn_show_pro)
        lay.addLayout(hdr)

        # 5 Essential KPI Cards with plain-Italian 1-line tooltips
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self._kpis: dict[str, AnimatedKpiTile] = {}
        kpi_specs = [
            ("lap", "Tempo Giro", "bolt", "accent", "Tempo sul giro UIM da 1171 m: più basso è, più veloce è la barca."),
            ("vmax", "Vmax", "gauge", "indigo", "Velocità massima raggiunta a fine rettilineo (km/h)."),
            ("launch", "0–120 km/h", "play", "success", "Tempo di accelerazione da 0 a 120 km/h con il pedale lift."),
            ("fz", "Spinta Fz (128)", "water", "cyan", "Spinta utile generata dall'elica a 128 km/h in Newton."),
            ("eta", "Rendimento η", "sparkle", "accent", "Percentuale di potenza del motore convertita in spinta sull'acqua."),
        ]
        for k, title, ic, role, tip in kpi_specs:
            t = AnimatedKpiTile(title, icon_name=ic, accent_role=role)
            t.setToolTip(tip)
            self._kpis[k] = t
            kpi_row.addWidget(t, 1)
        lay.addLayout(kpi_row)

        # One-sentence Clear Verdict Card
        self.verdict_card = FrostedGlassCard(accent=True, radius=24, elevated=True)
        vl = QHBoxLayout(self.verdict_card)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(12)
        vl.addWidget(IconBadge("sparkle", accent_role="accent", size=34))
        self.lbl_verdict = QLabel("Esegui una simulazione per ottenere il verdetto sintetico.")
        self.lbl_verdict.setObjectName("SectionTitle")
        self.lbl_verdict.setWordWrap(True)
        vl.addWidget(self.lbl_verdict, 1)
        lay.addWidget(self.verdict_card)

        # Bottom Split: 1 Main Speed Chart  |  Comparison vs Reference Propellers
        bot = QHBoxLayout()
        bot.setSpacing(12)

        chart_card = FrostedGlassCard(radius=24, elevated=True)
        cl = QVBoxLayout(chart_card)
        cl.setContentsMargins(14, 12, 14, 12)
        self.main_chart = DarkChartWidget(width=7.0, height=3.8)
        cl.addWidget(self.main_chart, 1)
        bot.addWidget(chart_card, 7)

        cmp_card = FrostedGlassCard(radius=24, elevated=True)
        cml = QVBoxLayout(cmp_card)
        cml.setContentsMargins(16, 14, 16, 14)
        cml.setSpacing(8)
        ch = QHBoxLayout()
        ch.addWidget(IconBadge("compare", accent_role="indigo", size=30))
        ct = QLabel("Confronto Vmax (km/h)")
        ct.setObjectName("SectionTitle")
        ch.addWidget(ct)
        ch.addStretch()
        cml.addLayout(ch)
        self.easy_bars = PillBarChart(unit="")
        self.easy_bars.setMinimumHeight(140)
        cml.addWidget(self.easy_bars, 1)
        self.lbl_cmp_summary = QLabel("")
        self.lbl_cmp_summary.setObjectName("MutedText")
        self.lbl_cmp_summary.setWordWrap(True)
        cml.addWidget(self.lbl_cmp_summary)
        bot.addWidget(cmp_card, 4)

        lay.addLayout(bot, 1)
        scroll.setWidget(page)
        self.stack.addWidget(scroll)

    def _refresh_icons(self):
        self.btn_run_easy.setIcon(svg_icon("play", "#FFFFFF", 16))
        self.btn_show_pro.setIcon(svg_icon("sliders", "#FFFFFF", 14))

    def _sync_selection_borders(self):
        for k, card in self._prop_cards.items():
            card.set_selected(k == self._selected_prop_key)
        for sid, card in self._scen_cards.items():
            card.set_selected(sid == self._selected_scenario_id)

    def set_step(self, idx: int):
        idx = max(0, min(2, int(idx)))
        self.stepper.set_current_index(idx, animate=True, emit_signal=False)
        self.stack.setCurrentIndex(idx)

    def _on_step_changed(self, idx: int):
        self.stack.setCurrentIndex(idx)

    def _on_prop_card_clicked(self, key: str):
        self._selected_prop_key = key
        self._sync_selection_borders()
        self.select_example_requested.emit(key)

    def _on_custom_card_clicked(self, _key: str):
        fp, _ = QFileDialog.getOpenFileName(
            self, "Seleziona la tua elica", "", "CAD Elica (*.stp *.step *.stl);;Tutti i file (*.*)"
        )
        if fp:
            self._selected_prop_key = "__custom__"
            self._sync_selection_borders()
            self.load_custom_file_requested.emit(fp)

    def _on_scenario_clicked(self, sid: str):
        self._selected_scenario_id = sid
        self._sync_selection_borders()

    def _on_run_clicked(self):
        self.run_easy_simulation_requested.emit(self._selected_scenario_id)
        self.set_step(2)

    def selected_scenario(self) -> dict:
        for sc in EASY_SCENARIOS:
            if sc["id"] == self._selected_scenario_id:
                return sc
        return EASY_SCENARIOS[0]

    def set_pro_customized(self, is_custom: bool):
        pal = get_theme_manager().palette
        self.custom_banner.setVisible(is_custom)
        if is_custom:
            self.lbl_custom_pro.setStyleSheet(f"color: {pal.warning}; font-weight: 700; font-size: 12px;")

    def sync_propeller(self, prop_data: dict):
        nm = str(prop_data.get("name", "Elica"))
        matched = False
        for info in EASY_REF_PROPS:
            if nm.lower() == info["name"].lower():
                self._selected_prop_key = info["key"]
                matched = True
                break
        if not matched:
            self._selected_prop_key = "__custom__"
            self._prop_cards["__custom__"].lbl_sub.setText(f"Caricata: {nm}")
        self.lbl_step1_active.setText(
            f"● {nm}  •  D {prop_data['metrology']['D_mm']:.1f} mm  •  Passo {prop_data['metrology']['pitch_chord_07_in']:.2f}\""
        )
        self._sync_selection_borders()

    def display_results(self, prop_data: dict, sim_results: dict, comparison_items: list[dict] | None = None):
        pal = get_theme_manager().palette
        nm = str(prop_data.get("name", "Elica"))
        scen = self.selected_scenario()
        self.lbl_res_title.setText(f"Risultati — {nm}  ({scen['title']})")

        lap = sim_results.get("lap", {})
        pl = sim_results.get("pull_lift", {})
        pnl = sim_results.get("pull_nolift", {})
        cfd = sim_results.get("cfd_points", {})
        pt_a = cfd.get("A_highJ", {})

        self._kpis["lap"].set_value_animated(float(lap.get("lap_time_s", 0.0)), "{:.2f}", " s")
        self._kpis["vmax"].set_value_animated(float(lap.get("vmax_kmh", 0.0)), "{:.1f}", " km/h")
        use_pull = pl if scen["id"] != "straight_fast" else pnl
        t120 = use_pull.get("t_0_120_s")
        if t120 is not None:
            self._kpis["launch"].set_value_animated(float(t120), "{:.2f}", " s")
        else:
            self._kpis["launch"].setText("> 35 s")
        self._kpis["fz"].set_value_animated(float(pt_a.get("Fz_N", 0.0)), "{:+.1f}", " N")
        self._kpis["eta"].set_value_animated(float(pt_a.get("eta_pct", 0.0)), "{:.1f}", "%")

        diag = sim_results.get("diagnosis_it", {})
        st_code = str(diag.get("status_code", "INFO")).upper()
        st_col = {"BILANCIATA": pal.success, "OTTIMALE": pal.success, "SCARICA": pal.warning, "CARICA": pal.warning}.get(st_code, pal.accent)
        self.verdict_card.set_accent_border(st_col)
        self.lbl_verdict.setText(f"<span style='color:{st_col}'>[{st_code}]</span> {diag.get('headline', 'Simulazione completata.')}")

        # Single spacious primary speed chart
        self.main_chart.plot_single_lap_curve(sim_results, nm, "it")

        # Side comparison vs reference propellers
        items = list(comparison_items or [])
        if not any(it.get("name") == nm for it in items):
            items.insert(0, {"name": nm, "prop_data": prop_data, "sim": sim_results})
        labels = [str(it.get("name", "?")).replace("F125_", "")[:8] for it in items[:4]]
        vmaxs = [float(it.get("sim", {}).get("lap", {}).get("vmax_kmh") or 0.0) for it in items[:4]]
        laps = [float(it.get("sim", {}).get("lap", {}).get("lap_time_s") or 999.0) for it in items[:4]]
        hi = vmaxs.index(max(vmaxs)) if vmaxs else 0
        self.easy_bars.set_data(labels, vmaxs, highlight_idx=hi)
        lines = [
            f"• <b>{it.get('name')}</b>: giro {lp:.2f} s · Vmax {vm:.1f} km/h"
            for it, lp, vm in zip(items[:4], laps, vmaxs)
        ]
        self.lbl_cmp_summary.setText("<br>".join(lines))
