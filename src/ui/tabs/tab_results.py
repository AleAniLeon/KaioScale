"""
Page 4 - Risultati: Frosted Glass Bento KPIs + Signature Orange->Yellow & Indigo ArcGauges,
Spacious Diagnosis Card, and 60fps Pastel pyqtgraph Charts (Giro, 0-120, GPS Live, CFD A-E).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QTableWidget,
    QHeaderView,
    QTabWidget,
)

from src.ui.design_tokens import get_theme_manager
from src.ui.theme import style_modern_table, make_table_item
from src.ui.components import (
    FrostedGlassCard,
    IconBadge,
    GlassButton,
    AnimatedKpiTile,
    ArcGaugeWidget,
    svg_icon,
)
from src.ui.widgets.charts import DarkChartWidget


class TabResults(QWidget):
    add_to_comparison_requested = Signal()
    compare_with_refs_requested = Signal()
    go_export_requested = Signal()

    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._build_ui()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _p=None):
        self._refresh_icons()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(0, 0, 0, 0)

        # Header Bar
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.lbl_source_badge = QLabel("Nessuna simulazione ancora eseguita")
        self.lbl_source_badge.setObjectName("StatusPill")

        self.btn_add_cmp = GlassButton("Aggiungi al Confronto")
        self.btn_add_cmp.setEnabled(False)
        self.btn_add_cmp.clicked.connect(self.add_to_comparison_requested.emit)

        self.btn_cmp_refs = GlassButton("Confronta con 3 Riferimenti")
        self.btn_cmp_refs.setEnabled(False)
        self.btn_cmp_refs.clicked.connect(self.compare_with_refs_requested.emit)

        self.btn_export = GlassButton("Vai a Export →")
        self.btn_export.setObjectName("PrimaryBtn")
        self.btn_export.clicked.connect(self.go_export_requested.emit)

        hdr.addWidget(self.lbl_source_badge)
        hdr.addStretch()
        hdr.addWidget(self.btn_add_cmp)
        hdr.addWidget(self.btn_cmp_refs)
        hdr.addWidget(self.btn_export)
        root.addLayout(hdr)

        # Bento Hero Row: 4 Frosted KPI Tiles + 2 Signature ArcGauges (η VOF + Regime)
        hero_row = QHBoxLayout()
        hero_row.setSpacing(10)
        self._kpis: dict[str, AnimatedKpiTile] = {}
        specs = [
            ("lap", "Tempo Giro (1171 m)", "bolt", "accent", "Tempo stimato sul giro completo del circuito gara UIM da 1171 m."),
            ("vmax", "Vmax Rettilineo", "gauge", "indigo", "Velocità massima raggiunta a fine rettilineo (km/h)."),
            ("launch_lift", "0–120 km/h (Con Lift)", "play", "success", "Tempo da fermo a 120 km/h sfruttando il pedale lift (-4.5 cm)."),
            ("launch_nolift", "0–120 (Lift Fisso)", "water", "warning", "Tempo da fermo a 120 km/h mantenendo l'elica fissa a mezza immersione."),
        ]
        for k, title, ic, role, tip in specs:
            tile = AnimatedKpiTile(title, icon_name=ic, accent_role=role)
            tile.setToolTip(tip)
            self._kpis[k] = tile
            hero_row.addWidget(tile, 2)

        # Dual ArcGauge Glass Card (concentric radius 24px matching sibling KPI tiles!)
        gauge_card = FrostedGlassCard(radius=24, elevated=True)
        gl = QHBoxLayout(gauge_card)
        gl.setContentsMargins(12, 8, 12, 8)
        gl.setSpacing(8)
        self.gauge_eta = ArcGaugeWidget("η 128", unit="%", min_val=0.0, max_val=50.0, variant="gradient", size=104, stroke=9.0)
        self.gauge_eta.setToolTip("Rendimento propulsivo VOF a 128 km/h: quota di potenza convertita in spinta utile.")
        self.gauge_rpm = ArcGaugeWidget("Regime", unit="k", min_val=11.0, max_val=15.0, variant="indigo", size=104, stroke=9.0)
        self.gauge_rpm.setToolTip("Giri motore raggiunti alla velocità massima (finestra ottimale 125cc 2T: 13.950–14.100 rpm).")
        gl.addWidget(self.gauge_eta)
        gl.addWidget(self.gauge_rpm)
        hero_row.addWidget(gauge_card, 3)
        root.addLayout(hero_row)

        # Spacious Frosted Diagnosis Card
        self.diag_card = FrostedGlassCard(accent=True, radius=24, elevated=True)
        dl = QHBoxLayout(self.diag_card)
        dl.setContentsMargins(16, 12, 16, 12)
        dl.setSpacing(12)
        dl.addWidget(IconBadge("sparkle", accent_role="accent", size=36), 0, Qt.AlignTop)
        dt = QVBoxLayout()
        dt.setSpacing(4)
        self.lbl_diag_head = QLabel("Diagnosi Automatica Ingegneristica")
        self.lbl_diag_head.setObjectName("SectionTitle")
        self.lbl_diag_body = QLabel("—")
        self.lbl_diag_body.setWordWrap(True)
        self.lbl_diag_body.setStyleSheet("line-height: 1.35;")
        dt.addWidget(self.lbl_diag_head)
        dt.addWidget(self.lbl_diag_body)
        dl.addLayout(dt, 1)
        root.addWidget(self.diag_card)

        # Charts & Table inside Frosted Bento Card
        chart_card = FrostedGlassCard(radius=24, elevated=True)
        cl = QVBoxLayout(chart_card)
        cl.setContentsMargins(16, 12, 16, 16)
        self.subtabs = QTabWidget()
        self.subtabs.setObjectName("SubTabs")
        cl.addWidget(self.subtabs, 1)

        self.chart_lap = DarkChartWidget(width=10.5, height=4.2)
        self.subtabs.addTab(self.chart_lap, "Giro, 0–120 km/h && GPS Live")

        self.chart_cfd = DarkChartWidget(width=10.5, height=4.2)
        self.subtabs.addTab(self.chart_cfd, "Grafici CFD Punti A–E")

        tbl_wrap = QWidget()
        twl = QVBoxLayout(tbl_wrap)
        twl.setContentsMargins(4, 4, 4, 4)
        self.tbl_cfd = QTableWidget(0, 12)
        cfd_headers = [
            ("Punto", "Identificativo punto operativo CFD"),
            ("Origine", "CFD Reale OpenFOAM o Stima geometrica"),
            ("V", "Velocità barca (km/h)"),
            ("RPM", "Regime elica (rpm)"),
            ("Deriva", "Angolo di deriva in curva (°)"),
            ("Imm. Y", "Quota linea acqua Y rispetto asse mozzo (mm)"),
            ("J", "Rapporto di avanzamento adimensionale"),
            ("Fz (N)", "Spinta assiale netta (N)"),
            ("Q (Nm)", "Coppia assorbita all'albero elica (Nm)"),
            ("CV", "Potenza assorbita all'albero (CV)"),
            ("η (%)", "Rendimento propulsivo VOF (%)"),
            ("Qpp", "Oscillazione coppia picco-picco (vibrazioni)"),
        ]
        self.tbl_cfd.setHorizontalHeaderLabels([h[0] for h in cfd_headers])
        for ci, (_, tip) in enumerate(cfd_headers):
            it_h = self.tbl_cfd.horizontalHeaderItem(ci)
            if it_h:
                it_h.setToolTip(tip)
        self.tbl_cfd.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl_cfd.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_cfd.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        style_modern_table(self.tbl_cfd, editable=False, row_height=36)
        twl.addWidget(self.tbl_cfd)
        self.subtabs.addTab(tbl_wrap, "Tabella Completa Punti CFD A–E")

        root.addWidget(chart_card, 1)
        self._refresh_icons()

    def _refresh_icons(self):
        pal = get_theme_manager().palette
        self.btn_add_cmp.setIcon(svg_icon("plus", pal.text_primary, 14))
        self.btn_cmp_refs.setIcon(svg_icon("compare", pal.indigo, 14))
        self.btn_export.setIcon(svg_icon("export", "#FFFFFF", 14))

    def replay_gauge_animations(self):
        self.gauge_eta.replay_animation(delay_ms=40)
        self.gauge_rpm.replay_animation(delay_ms=160)

    def display_results(self, prop_data: dict, sim_results: dict):
        pal = get_theme_manager().palette
        src = sim_results.get("data_source", "estimate")
        if src == "cfd_real":
            self.lbl_source_badge.setText(f"● {prop_data.get('name')} — CFD REALE OpenFOAM v2412 (Mozzo Chiuso)")
            self.lbl_source_badge.setStyleSheet(
                f"background-color: {pal.success_soft}; color: {pal.success}; border: 1px solid {pal.success}; "
                "padding: 6px 14px; border-radius: 16px; font-weight: 700;"
            )
        elif src == "mixed":
            self.lbl_source_badge.setText(f"◐ {prop_data.get('name')} — Dati Misti (OpenFOAM + Stima)")
            self.lbl_source_badge.setStyleSheet(
                f"background-color: {pal.indigo_soft}; color: {pal.indigo}; border: 1px solid {pal.indigo}; "
                "padding: 6px 14px; border-radius: 16px; font-weight: 700;"
            )
        else:
            self.lbl_source_badge.setText(f"▲ {prop_data.get('name')} — STIMA GEOMETRICA (Modello Calibrato)")
            self.lbl_source_badge.setStyleSheet(
                f"background-color: {pal.warning_soft}; color: {pal.warning}; border: 1px solid {pal.warning}; "
                "padding: 6px 14px; border-radius: 16px; font-weight: 700;"
            )

        self.btn_add_cmp.setEnabled(True)
        self.btn_cmp_refs.setEnabled(True)

        lap = sim_results.get("lap", {})
        pl = sim_results.get("pull_lift", {})
        pnl = sim_results.get("pull_nolift", {})
        cfd = sim_results.get("cfd_points", {})

        self._kpis["lap"].set_value_animated(
            float(lap.get("lap_time_s", 0.0)), "{:.2f}", " s",
            subtext=f"Boa {lap.get('buoy1_time_s', 0):.2f} / {lap.get('buoy2_time_s', 0):.2f} s",
        )
        rpm_v = float(pl.get("rpm_eng_vmax", 0.0))
        self._kpis["vmax"].set_value_animated(
            float(lap.get("vmax_kmh", 0.0)), "{:.1f}", " km/h",
            subtext=f"@ {rpm_v:.0f} rpm  •  Media {lap.get('avg_speed_kmh', 0):.1f}",
        )
        t_l = pl.get("t_0_120_s")
        s_l = pl.get("s_0_120_m")
        if t_l is not None:
            self._kpis["launch_lift"].set_value_animated(
                float(t_l), "{:.2f}", " s",
                subtext=f"{s_l:.0f} m • 0–100 {pl.get('t_0_100_s') or '—'} s" if s_l else "",
            )
        else:
            self._kpis["launch_lift"].setText("—")

        t_nl = pnl.get("t_0_120_s")
        if t_nl is not None:
            gain = sim_results.get("lift_gain_0_120_s")
            self._kpis["launch_nolift"].set_value_animated(
                float(t_nl), "{:.2f}", " s",
                subtext=f"Lift guadagna {gain:+.2f} s" if gain is not None else "",
            )
        else:
            self._kpis["launch_nolift"].setText("> 35 s")

        # Animate dual ring gauges (η @ 128 km/h & Engine RPM)
        pt_a = cfd.get("A_highJ", {})
        eta_a = max(0.0, float(pt_a.get("eta_pct", 0.0)))
        self.gauge_eta.set_value(eta_a, "{:.1f}", "%", subtext="η @ 128")
        self.gauge_rpm.set_value(rpm_v / 1000.0, "{:.2f}", "k", subtext="RPM Vmax")

        diag = sim_results.get("diagnosis_it" if self.lang == "it" else "diagnosis_en", {})
        status_code = str(diag.get("status_code", "—")).upper()
        status_color_map = {
            "BILANCIATA": pal.success,
            "OTTIMALE": pal.success,
            "SCARICA": pal.warning,
            "CARICA": pal.warning,
            "CRITICA": pal.error,
        }
        b_col = status_color_map.get(status_code, pal.accent)
        self.diag_card.set_accent_border(b_col)
        self.lbl_diag_head.setText(
            f"<span style='color:{b_col}'>[{status_code}]</span> {diag.get('headline', '')}"
        )
        lines = [f"• {b}" for b in diag.get("bullets", [])] + [
            f"<b style='color:{pal.indigo}'>→ {r}</b>" for r in diag.get("recommendations", [])
        ]
        self.lbl_diag_body.setText("<br>".join(lines))

        self.tbl_cfd.setRowCount(len(cfd))
        for r, (pid, pv) in enumerate(cfd.items()):
            is_real = pv.get("source") == "cfd_real"
            tag = "CFD Reale" if is_real else "Stima"
            fz_v = float(pv.get("Fz_N", 0.0))
            eta_v = float(pv.get("eta_pct", 0.0))
            row_vals = [
                pid, tag, f"{pv.get('v_kmh', 0):.0f}", f"{pv.get('rpm_prop', 0):.0f}",
                f"{pv.get('yaw_deg', 0):.0f}°", f"{pv.get('waterline_y', 0) * 1000:.0f} mm",
                f"{pv.get('J', 0):.3f}", f"{fz_v:+.1f}", f"{pv.get('Q_Nm', 0):.2f}",
                f"{pv.get('P_CV', 0):.1f}", f"{eta_v:.1f}%", f"{pv.get('Q_pp_Nm', 0):.1f} Nm",
            ]
            for c, val in enumerate(row_vals):
                fg = None
                bold = False
                align = Qt.AlignCenter | Qt.AlignVCenter
                if c == 0:
                    align = Qt.AlignLeft | Qt.AlignVCenter
                    fg = pal.text_primary
                    bold = True
                elif c == 1:
                    fg = pal.success if is_real else pal.warning
                    bold = True
                elif c == 7:
                    fg = pal.error if fz_v < 0 else (pal.accent if fz_v > 1000 else pal.text_primary)
                    bold = fz_v < 0
                elif c == 10:
                    fg = pal.error if eta_v < 0 else (pal.success if eta_v >= 33.0 else pal.text_primary)
                self.tbl_cfd.setItem(r, c, make_table_item(val, align=align, fg_hex=fg, bold=bold))

        self.chart_cfd.plot_cfd_summary(cfd, self.lang)
        self.chart_lap.plot_lap_and_launch(sim_results, prop_data.get("name", "Elica"), self.lang)
