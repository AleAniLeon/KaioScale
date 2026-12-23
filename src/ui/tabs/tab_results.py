"""
Tab 4 - Results: KPI Hero Tiles, Automatic Diagnosis, and Clean Sub-Tabs for
Large Readable Charts & Complete CFD Matrix Table.
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFrame,
    QTableWidget,
    QHeaderView,
    QTabWidget,
)

from src.ui.theme import style_modern_table, make_table_item
from src.ui.widgets.charts import DarkChartWidget


class TabResults(QWidget):
    add_to_comparison_requested = Signal()
    compare_with_refs_requested = Signal()
    go_export_requested = Signal()

    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(10)
        root.setContentsMargins(10, 10, 10, 10)

        # Header bar: Source badge + 1-click Comparison & Export actions
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.lbl_source_badge = QLabel("Nessuna simulazione ancora eseguita")
        self.lbl_source_badge.setStyleSheet(
            "background-color: #13253B; color: #94A3B8; padding: 6px 14px; border-radius: 8px; font-weight: 700;"
        )
        self.btn_add_cmp = QPushButton("+ Aggiungi al Confronto")
        self.btn_add_cmp.setEnabled(False)
        self.btn_add_cmp.clicked.connect(self.add_to_comparison_requested.emit)

        self.btn_cmp_refs = QPushButton("⚡ Confronta con 3 Riferimenti")
        self.btn_cmp_refs.setEnabled(False)
        self.btn_cmp_refs.setToolTip("Mantiene questa elica e la confronta subito con F125_OPT_V2, USA.stp e B-004-2.")
        self.btn_cmp_refs.clicked.connect(self.compare_with_refs_requested.emit)

        self.btn_export = QPushButton("Vai a Export →")
        self.btn_export.setObjectName("PrimaryBtn")
        self.btn_export.clicked.connect(self.go_export_requested.emit)

        hdr.addWidget(self.lbl_source_badge)
        hdr.addStretch()
        hdr.addWidget(self.btn_add_cmp)
        hdr.addWidget(self.btn_cmp_refs)
        hdr.addWidget(self.btn_export)
        root.addLayout(hdr)

        # 6 KPI Tiles
        kpi_grid = QHBoxLayout()
        kpi_grid.setSpacing(8)
        self._kpis = {}
        specs = [
            ("lap", "Tempo Giro (1171.2 m)"),
            ("buoys", "Tempo Boa 1 / Boa 2"),
            ("vmax", "Vmax & Regime Motore"),
            ("launch_lift", "0-120 km/h (Con Lift)"),
            ("launch_nolift", "0-120 km/h (Lift Fisso)"),
            ("splits", "0-100 / 65-120 (Lift)"),
        ]
        for k, title in specs:
            tile = QFrame()
            tile.setObjectName("KpiTile")
            tl = QVBoxLayout(tile)
            tl.setContentsMargins(12, 8, 12, 8)
            tl.setSpacing(3)
            lt = QLabel(title)
            lt.setObjectName("KpiLabel")
            lv = QLabel("-")
            lv.setObjectName("KpiValue")
            tl.addWidget(lt)
            tl.addWidget(lv)
            self._kpis[k] = lv
            kpi_grid.addWidget(tile)
        root.addLayout(kpi_grid)

        # Diagnosis Card
        self.diag_card = QFrame()
        self.diag_card.setObjectName("CardAccent")
        dl = QVBoxLayout(self.diag_card)
        dl.setContentsMargins(14, 10, 14, 10)
        dl.setSpacing(4)
        self.lbl_diag_head = QLabel("Diagnosi Automatica Ingegneristica")
        self.lbl_diag_head.setObjectName("SectionTitle")
        self.lbl_diag_body = QLabel("-")
        self.lbl_diag_body.setWordWrap(True)
        dl.addWidget(self.lbl_diag_head)
        dl.addWidget(self.lbl_diag_body)
        root.addWidget(self.diag_card)

        # Clean Pill Sub-Tabs so charts have full readable space instead of being squished
        self.subtabs = QTabWidget()
        self.subtabs.setObjectName("SubTabs")
        root.addWidget(self.subtabs, 1)

        # Subtab 1: Telemetry Lap & 0-120 Launch Charts
        self.chart_lap = DarkChartWidget(width=10.5, height=4.4)
        self.subtabs.addTab(self.chart_lap, "📈 Grafici Giro & 0-120 km/h")

        # Subtab 2: CFD Curves & Bar Chart
        self.chart_cfd = DarkChartWidget(width=10.5, height=4.4)
        self.subtabs.addTab(self.chart_cfd, "⚡ Grafici CFD Punti A-E")

        # Subtab 3: Full CFD Matrix Table
        tbl_wrap = QWidget()
        twl = QVBoxLayout(tbl_wrap)
        twl.setContentsMargins(4, 4, 4, 4)
        self.tbl_cfd = QTableWidget(0, 12)
        self.tbl_cfd.setHorizontalHeaderLabels([
            "Punto", "Origine", "V (km/h)", "RPM Elica", "Deriva", "Imm. Y", "J",
            "Spinta Fz (N)", "Coppia Q (Nm)", "Potenza (CV)", "eta VOF (%)", "Vibrazioni Qpp"
        ])
        self.tbl_cfd.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl_cfd.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        style_modern_table(self.tbl_cfd, editable=False, row_height=36)
        twl.addWidget(self.tbl_cfd)
        self.subtabs.addTab(tbl_wrap, "📋 Tabella Completa Punti CFD A-E")

    def display_results(self, prop_data: dict, sim_results: dict):
        src = sim_results.get("data_source", "estimate")
        if src == "cfd_real":
            self.lbl_source_badge.setText(f"● {prop_data.get('name')} — CFD REALE OpenFOAM v2412 (Mozzo Chiuso)")
            self.lbl_source_badge.setStyleSheet("background-color: rgba(16,185,129,0.2); color: #34D399; border: 1px solid #10B981; padding: 6px 14px; border-radius: 8px; font-weight: 700;")
        elif src == "mixed":
            self.lbl_source_badge.setText(f"◐ {prop_data.get('name')} — Dati Misti (OpenFOAM Reale + Stima Geometrica)")
            self.lbl_source_badge.setStyleSheet("background-color: rgba(6,182,212,0.2); color: #22D3EE; border: 1px solid #06B6D4; padding: 6px 14px; border-radius: 8px; font-weight: 700;")
        else:
            self.lbl_source_badge.setText(f"▲ {prop_data.get('name')} — STIMA GEOMETRICA (Modello Surrogato Calibrato)")
            self.lbl_source_badge.setStyleSheet("background-color: rgba(245,158,11,0.2); color: #FBBF24; border: 1px solid #D97706; padding: 6px 14px; border-radius: 8px; font-weight: 700;")

        self.btn_add_cmp.setEnabled(True)
        self.btn_cmp_refs.setEnabled(True)

        lap = sim_results.get("lap", {})
        pl = sim_results.get("pull_lift", {})
        pnl = sim_results.get("pull_nolift", {})

        self._kpis["lap"].setText(f"{lap.get('lap_time_s', 0):.2f} s")
        self._kpis["buoys"].setText(f"{lap.get('buoy1_time_s', 0):.2f} / {lap.get('buoy2_time_s', 0):.2f} s")
        self._kpis["vmax"].setText(f"{lap.get('vmax_kmh', 0):.1f} km/h @ {pl.get('rpm_eng_vmax', 0):.0f}")
        t_l = pl.get("t_0_120_s")
        s_l = pl.get("s_0_120_m")
        self._kpis["launch_lift"].setText(f"{t_l:.2f} s ({s_l:.0f} m)" if t_l else "-")
        t_nl = pnl.get("t_0_120_s")
        self._kpis["launch_nolift"].setText(f"{t_nl:.2f} s" if t_nl else "> 35 s")
        self._kpis["splits"].setText(f"{pl.get('t_0_100_s') or '-'}s / {pl.get('t_65_120_s') or '-'}s")

        diag = sim_results.get("diagnosis_it" if self.lang == "it" else "diagnosis_en", {})
        b_col = diag.get("badge_color", "#38BDF8")
        self.diag_card.setStyleSheet(f"QFrame#CardAccent {{ border-color: {b_col}; }}")
        self.lbl_diag_head.setText(
            f"<span style='color:{b_col}'>[{diag.get('status_code', '-')}]</span> {diag.get('headline', '')}"
        )
        lines = [f"• {b}" for b in diag.get("bullets", [])] + [f"<b style='color:#22D3EE'>→ {r}</b>" for r in diag.get("recommendations", [])]
        self.lbl_diag_body.setText("<br>".join(lines))

        cfd = sim_results.get("cfd_points", {})
        self.tbl_cfd.setRowCount(len(cfd))
        for r, (pid, pv) in enumerate(cfd.items()):
            is_real = pv.get("source") == "cfd_real"
            tag = "CFD Reale" if is_real else "Stima"
            fz_v = float(pv.get("Fz_N", 0.0))
            eta_v = float(pv.get("eta_pct", 0.0))
            row_vals = [
                pid,
                tag,
                f"{pv.get('v_kmh', 0):.0f}",
                f"{pv.get('rpm_prop', 0):.0f}",
                f"{pv.get('yaw_deg', 0):.0f}°",
                f"{pv.get('waterline_y', 0)*1000:.0f} mm",
                f"{pv.get('J', 0):.3f}",
                f"{fz_v:+.1f}",
                f"{pv.get('Q_Nm', 0):.2f}",
                f"{pv.get('P_CV', 0):.1f}",
                f"{eta_v:.1f}%",
                f"{pv.get('Q_pp_Nm', 0):.1f} Nm",
            ]
            for c, val in enumerate(row_vals):
                fg = None
                bold = False
                align = Qt.AlignCenter | Qt.AlignVCenter
                if c == 0:
                    align = Qt.AlignLeft | Qt.AlignVCenter
                    fg = "#F8FAFC"
                    bold = True
                elif c == 1:
                    fg = "#34D399" if is_real else "#FBBF24"
                    bold = True
                elif c == 7:
                    fg = "#F87171" if fz_v < 0 else ("#38BDF8" if fz_v > 1000 else "#E2E8F0")
                    bold = fz_v < 0
                elif c == 10:
                    fg = "#F87171" if eta_v < 0 else ("#34D399" if eta_v >= 33.0 else "#E2E8F0")
                self.tbl_cfd.setItem(r, c, make_table_item(val, align=align, fg_hex=fg, bold=bold))

        self.chart_cfd.plot_cfd_summary(cfd, self.lang)
        self.chart_lap.plot_lap_and_launch(sim_results, prop_data.get("name", "Elica"), self.lang)
