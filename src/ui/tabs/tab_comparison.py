"""
Tab 5 - Multi-Propeller Side-by-Side Comparison Matrix & Overlaid Charts.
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
    QSplitter,
)

from src.ui.theme import style_modern_table, make_table_item
from src.ui.widgets.charts import DarkChartWidget


class TabComparison(QWidget):
    load_all_3_refs_requested = Signal()
    add_current_prop_requested = Signal()
    remove_selected_requested = Signal(int)
    clear_comparison_requested = Signal()

    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(10)
        root.setContentsMargins(10, 10, 10, 10)

        hdr = QFrame()
        hdr.setObjectName("Card")
        hl = QHBoxLayout(hdr)
        hl.setSpacing(8)
        lbl = QLabel("Confronto Affiancato A/B tra Eliche")
        lbl.setObjectName("SectionTitle")

        self.btn_add_cur = QPushButton("+ Aggiungi Elica Corrente")
        self.btn_add_cur.clicked.connect(self.add_current_prop_requested.emit)

        self.btn_refs = QPushButton("⚡ Confronta con le 3 di Riferimento")
        self.btn_refs.setObjectName("PrimaryBtn")
        self.btn_refs.setToolTip(
            "Carica F125_OPT_V2, USA.stp e B-004-2 mantenendo intatte tutte le eliche già caricate nel confronto."
        )
        self.btn_refs.clicked.connect(self.load_all_3_refs_requested.emit)

        btn_rem = QPushButton("Rimuovi")
        btn_rem.clicked.connect(lambda: self.remove_selected_requested.emit(self.tbl_cmp.currentRow()))
        btn_clr = QPushButton("Svuota")
        btn_clr.clicked.connect(self.clear_comparison_requested.emit)

        hl.addWidget(lbl)
        hl.addStretch()
        hl.addWidget(self.btn_add_cur)
        hl.addWidget(self.btn_refs)
        hl.addWidget(btn_rem)
        hl.addWidget(btn_clr)
        root.addWidget(hdr)

        splitter = QSplitter(Qt.Vertical)
        root.addWidget(splitter, 1)

        self.tbl_cmp = QTableWidget(0, 12)
        self.tbl_cmp.setHorizontalHeaderLabels([
            "Elica", "Origine", "D (mm)", "EAR", "Passo 0.7R", "Fz 128km/h",
            "eta 128", "Fz Curva D", "Fz Lift E", "Tempo Giro", "Vmax (km/h)", "0-120 Lift"
        ])
        self.tbl_cmp.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl_cmp.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        style_modern_table(self.tbl_cmp, editable=False, row_height=38)
        self.tbl_cmp.setMinimumHeight(180)
        splitter.addWidget(self.tbl_cmp)

        self.cmp_chart = DarkChartWidget(width=10.5, height=4.4)
        splitter.addWidget(self.cmp_chart)
        splitter.setSizes([230, 460])

    def set_loading_state(self, loading: bool):
        self.btn_refs.setEnabled(not loading)
        self.btn_refs.setText(
            "⏳ Caricamento 3 Eliche..." if loading else "⚡ Confronta con le 3 di Riferimento"
        )

    def refresh_comparison(self, items: list[dict]):
        self.tbl_cmp.setRowCount(len(items))
        if not items:
            self.cmp_chart.plot_comparison(items, self.lang)
            return

        laps = [float(it.get("sim", {}).get("lap", {}).get("lap_time_s") or 999.0) for it in items]
        vmaxs = [float(it.get("sim", {}).get("lap", {}).get("vmax_kmh") or 0.0) for it in items]
        t120s = [float(it.get("sim", {}).get("pull_lift", {}).get("t_0_120_s") or 999.0) for it in items]
        fz_as = [float((it.get("sim", {}).get("cfd_points", {}).get("A_highJ") or {}).get("Fz_N", -9999.0)) for it in items]

        best_lap = min(laps)
        best_vmax = max(vmaxs)
        best_t120 = min(t120s)
        best_fza = max(fz_as)

        for r, item in enumerate(items):
            m = item.get("prop_data", {}).get("metrology", {})
            sim = item.get("sim", {})
            lap = sim.get("lap", {})
            pl = sim.get("pull_lift", {})
            cfd = sim.get("cfd_points", {})

            pt_a = cfd.get("A_highJ", {})
            pt_d = cfd.get("D_turn", {})
            pt_e = cfd.get("E_lift45", {})
            is_real = sim.get("data_source") == "cfd_real"
            src = "CFD Reale" if is_real else ("Misto" if sim.get("data_source") == "mixed" else "Stima")

            fz_a_val = pt_a.get("Fz_N")
            lap_val = lap.get("lap_time_s")
            vmax_val = lap.get("vmax_kmh")
            t120_val = pl.get("t_0_120_s")

            vals = [
                item.get("name", "?"),
                src,
                f"{m.get('D_mm', 0):.1f}",
                f"{m.get('EAR', 0):.3f}",
                f"{m.get('pitch_chord_07_in', 0):.2f}\"",
                f"{fz_a_val:+.1f} N" if fz_a_val is not None else "-",
                f"{pt_a.get('eta_pct', 0):.1f}%" if pt_a else "-",
                f"{pt_d.get('Fz_N', 0):.0f} N" if pt_d else "-",
                f"{pt_e.get('Fz_N', 0):.0f} N" if pt_e else "-",
                f"{lap_val:.2f} s" if lap_val is not None else "-",
                f"{vmax_val:.1f}" if vmax_val is not None else "-",
                f"{t120_val:.2f} s" if t120_val is not None else "-",
            ]
            for c, txt in enumerate(vals):
                fg = None
                bg = None
                bold = False
                align = Qt.AlignLeft | Qt.AlignVCenter if c == 0 else (Qt.AlignCenter | Qt.AlignVCenter)
                if c == 0:
                    fg = "#FFFFFF"
                    bold = True
                elif c == 1:
                    fg = "#34D399" if is_real else "#FBBF24"
                    bold = True
                elif c == 5 and fz_a_val is not None:
                    if float(fz_a_val) < 0:
                        fg = "#F87171"
                        bold = True
                    elif abs(float(fz_a_val) - best_fza) < 0.1 and len(items) > 1:
                        fg = "#22D3EE"
                        bg = (6, 182, 212, 24)
                        bold = True
                elif c == 9 and lap_val is not None and abs(float(lap_val) - best_lap) < 0.01 and len(items) > 1:
                    fg = "#34D399"
                    bg = (16, 185, 129, 26)
                    bold = True
                elif c == 10 and vmax_val is not None and abs(float(vmax_val) - best_vmax) < 0.05 and len(items) > 1:
                    fg = "#34D399"
                    bg = (16, 185, 129, 26)
                    bold = True
                elif c == 11 and t120_val is not None and abs(float(t120_val) - best_t120) < 0.01 and len(items) > 1:
                    fg = "#34D399"
                    bg = (16, 185, 129, 26)
                    bold = True

                self.tbl_cmp.setItem(r, c, make_table_item(txt, align=align, fg_hex=fg, bg_rgba=bg, bold=bold))

        self.cmp_chart.plot_comparison(items, self.lang)
