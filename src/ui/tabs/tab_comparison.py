"""
Tab 5 - 5. Confronto: Apple HIG Side-by-Side A/B Propeller Comparison with
Consistent Lap-Time Source of Truth, Delta vs Leader Column, Skeleton Loading,
and Smooth 60fps Morphing Charts.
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
    QSplitter,
)

from src.ui.design_tokens import get_theme_manager
from src.ui.theme import style_modern_table, make_table_item
from src.ui.components import GlassCard, AppleButton, SkeletonBar, svg_icon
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
        get_theme_manager().theme_changed.connect(lambda _p: self._refresh_icons())

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(0, 4, 0, 4)

        hdr = GlassCard()
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(18, 12, 18, 12)
        hl.setSpacing(10)

        lbl = QLabel("Confronto Affiancato A/B tra Eliche")
        lbl.setObjectName("SectionTitle")

        self.btn_add_cur = AppleButton("Aggiungi Elica Corrente")
        self.btn_add_cur.clicked.connect(self.add_current_prop_requested.emit)

        self.btn_refs = AppleButton("Confronta con 3 Riferimenti")
        self.btn_refs.setObjectName("PrimaryBtn")
        self.btn_refs.setToolTip(
            "Carica F125_OPT_V2, USA.stp e B-004-2 preservando tutte le eliche già presenti nel confronto."
        )
        self.btn_refs.clicked.connect(self.load_all_3_refs_requested.emit)

        self.btn_rem = AppleButton("Rimuovi")
        self.btn_rem.clicked.connect(lambda: self.remove_selected_requested.emit(self.tbl_cmp.currentRow()))
        self.btn_clr = AppleButton("Svuota")
        self.btn_clr.setObjectName("GhostBtn")
        self.btn_clr.clicked.connect(self.clear_comparison_requested.emit)

        hl.addWidget(lbl)
        hl.addStretch()
        hl.addWidget(self.btn_add_cur)
        hl.addWidget(self.btn_refs)
        hl.addWidget(self.btn_rem)
        hl.addWidget(self.btn_clr)
        root.addWidget(hdr)

        self.skeleton_cmp = SkeletonBar(height=16, radius=8)
        self.skeleton_cmp.hide()
        root.addWidget(self.skeleton_cmp)

        splitter = QSplitter(Qt.Vertical)
        root.addWidget(splitter, 1)

        tbl_card = GlassCard()
        tl = QVBoxLayout(tbl_card)
        tl.setContentsMargins(14, 12, 14, 12)
        self.tbl_cmp = QTableWidget(0, 13)
        self.tbl_cmp.setHorizontalHeaderLabels([
            "Elica", "Origine", "D (mm)", "EAR", "Passo 0.7R", "Fz 128 km/h",
            "η 128", "Fz Curva D", "Fz Lift E", "Tempo Giro", "Δ Giro", "Vmax (km/h)", "0–120 Lift"
        ])
        self.tbl_cmp.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl_cmp.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        style_modern_table(self.tbl_cmp, editable=False, row_height=38)
        self.tbl_cmp.setMinimumHeight(185)
        tl.addWidget(self.tbl_cmp)
        splitter.addWidget(tbl_card)

        chart_card = GlassCard()
        cl = QVBoxLayout(chart_card)
        cl.setContentsMargins(12, 12, 12, 12)
        self.cmp_chart = DarkChartWidget(width=10.5, height=4.4)
        cl.addWidget(self.cmp_chart, 1)
        splitter.addWidget(chart_card)
        splitter.setSizes([245, 455])
        self._refresh_icons()

    def _refresh_icons(self):
        pal = get_theme_manager().palette
        self.btn_add_cur.setIcon(svg_icon("plus", pal.text_primary, 14))
        self.btn_refs.setIcon(svg_icon("compare", pal.text_on_accent, 14))
        self.btn_rem.setIcon(svg_icon("trash", pal.text_secondary, 14))

    def set_loading_state(self, loading: bool):
        self.btn_refs.setEnabled(not loading)
        self.skeleton_cmp.setVisible(loading)
        self.btn_refs.setText("Caricamento 3 Eliche…" if loading else "Confronta con 3 Riferimenti")

    def refresh_comparison(self, items: list[dict]):
        pal = get_theme_manager().palette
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
            delta_str = "Leader" if (lap_val is not None and abs(float(lap_val) - best_lap) < 0.005) else (
                f"+{float(lap_val) - best_lap:.2f} s" if lap_val is not None else "—"
            )

            vals = [
                item.get("name", "?"),
                src,
                f"{m.get('D_mm', 0):.1f}",
                f"{m.get('EAR', 0):.3f}",
                f'{m.get("pitch_chord_07_in", 0):.2f}"',
                f"{fz_a_val:+.1f} N" if fz_a_val is not None else "—",
                f"{pt_a.get('eta_pct', 0):.1f}%" if pt_a else "—",
                f"{pt_d.get('Fz_N', 0):.0f} N" if pt_d else "—",
                f"{pt_e.get('Fz_N', 0):.0f} N" if pt_e else "—",
                f"{lap_val:.2f} s" if lap_val is not None else "—",
                delta_str,
                f"{vmax_val:.1f}" if vmax_val is not None else "—",
                f"{t120_val:.2f} s" if t120_val is not None else "—",
            ]
            for c, txt in enumerate(vals):
                fg = None
                bg = None
                bold = False
                align = Qt.AlignLeft | Qt.AlignVCenter if c == 0 else (Qt.AlignCenter | Qt.AlignVCenter)
                if c == 0:
                    fg = pal.text_primary
                    bold = True
                elif c == 1:
                    fg = pal.success if is_real else pal.warning
                    bold = True
                elif c == 5 and fz_a_val is not None:
                    if float(fz_a_val) < 0:
                        fg = pal.error
                        bold = True
                    elif abs(float(fz_a_val) - best_fza) < 0.1 and len(items) > 1:
                        fg = pal.accent
                        bg = (10, 132, 255, 24)
                        bold = True
                elif c in (9, 10) and lap_val is not None and abs(float(lap_val) - best_lap) < 0.01 and len(items) > 1:
                    fg = pal.success
                    bg = (48, 209, 88, 24)
                    bold = True
                elif c == 11 and vmax_val is not None and abs(float(vmax_val) - best_vmax) < 0.05 and len(items) > 1:
                    fg = pal.success
                    bg = (48, 209, 88, 24)
                    bold = True
                elif c == 12 and t120_val is not None and abs(float(t120_val) - best_t120) < 0.01 and len(items) > 1:
                    fg = pal.success
                    bg = (48, 209, 88, 24)
                    bold = True

                self.tbl_cmp.setItem(r, c, make_table_item(txt, align=align, fg_hex=fg, bg_rgba=bg, bold=bold))

        self.cmp_chart.plot_comparison(items, self.lang)
