"""
Page 5 - Confronto: Frosted Glass Side-by-Side Propeller Bento Cards with ArcGauges,
'Total Consumption'-Style Rounded Pill Bar Chart, Gridless Comparison Table,
and 60fps Morphing pyqtgraph Curves.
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
)

from src.ui.design_tokens import get_theme_manager
from src.ui.theme import style_modern_table, make_table_item
from src.ui.components import (
    FrostedGlassCard,
    IconBadge,
    GlassButton,
    ArcGaugeWidget,
    PillBarChart,
    SkeletonBar,
    AutoFadeScrollArea,
    svg_icon,
)
from src.ui.widgets.charts import DarkChartWidget


class _PropCompareCard(FrostedGlassCard):
    """Individual Frosted Bento Card for one propeller in the side-by-side comparison row."""

    def __init__(self, item: dict, best_lap: float, is_leader: bool, parent=None):
        super().__init__(accent=is_leader, radius=24, elevated=True, parent=parent)
        pal = get_theme_manager().palette
        sim = item.get("sim", {})
        lap = sim.get("lap", {})
        pl = sim.get("pull_lift", {})
        pt_a = (sim.get("cfd_points") or {}).get("A_highJ", {})
        lap_s = float(lap.get("lap_time_s") or 0.0)
        vmax = float(lap.get("vmax_kmh") or 0.0)
        eta_a = max(0.0, float(pt_a.get("eta_pct", 0.0)))
        delta_txt = "★ Leader" if is_leader else f"+{lap_s - best_lap:.2f} s"

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 12, 10)
        lay.setSpacing(8)

        left = QVBoxLayout()
        left.setSpacing(2)
        nm = QLabel(str(item.get("name", "?")))
        nm.setObjectName("SectionTitle")
        badge = QLabel(delta_txt)
        badge.setStyleSheet(
            f"color: {pal.success if is_leader else pal.text_muted}; font-weight: 700; font-size: 11px;"
        )
        big_lap = QLabel(f"{lap_s:.2f} s")
        big_lap.setStyleSheet(f"color: {pal.text_primary}; font-size: 20px; font-weight: 700;")
        meta = QLabel(f"Vmax {vmax:.1f}  •  0–120: {pl.get('t_0_120_s') or '—'} s")
        meta.setObjectName("MutedText")
        left.addWidget(nm)
        left.addWidget(badge)
        left.addWidget(big_lap)
        left.addWidget(meta)
        lay.addLayout(left, 1)

        gauge = ArcGaugeWidget("η 128", unit="%", min_val=0.0, max_val=50.0, variant="gradient" if is_leader else "indigo", size=78, stroke=7.5)
        gauge.set_value(eta_a, "{:.1f}", "%", subtext="η 128", from_zero=True)
        self.gauge = gauge
        lay.addWidget(gauge, 0, Qt.AlignVCenter)
        self.setMinimumWidth(232)
        self.setMaximumWidth(295)
        self.setFixedHeight(114)


class _HorizontalCardsStrip(AutoFadeScrollArea):
    """Smooth horizontal scroll strip for propeller comparison cards (supports mouse-wheel horizontal scroll)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setFixedHeight(130)
        self.setStyleSheet("QScrollArea { background: transparent; border: none; }")

    def wheelEvent(self, event):
        hbar = self.horizontalScrollBar()
        if hbar.maximum() > 0:
            dy = event.angleDelta().y() or event.angleDelta().x()
            if dy != 0:
                hbar.setValue(hbar.value() - int(dy * 0.65))
                self._wake_bars()
                event.accept()
                return
        super().wheelEvent(event)


class TabComparison(QWidget):
    load_all_3_refs_requested = Signal()
    add_current_prop_requested = Signal()
    remove_selected_requested = Signal(int)
    clear_comparison_requested = Signal()

    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._build_ui()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _p=None):
        self._refresh_icons()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = AutoFadeScrollArea()
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setSpacing(12)
        root.setContentsMargins(2, 2, 8, 6)

        # Top Action Card
        hdr = FrostedGlassCard(radius=24, elevated=True)
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(18, 12, 18, 12)
        hl.setSpacing(10)
        hl.addWidget(IconBadge("compare", accent_role="indigo", size=34))
        lbl = QLabel("Confronto Affiancato A/B tra Eliche")
        lbl.setObjectName("SectionTitle")

        self.btn_add_cur = GlassButton("Aggiungi Corrente")
        self.btn_add_cur.clicked.connect(self.add_current_prop_requested.emit)

        self.btn_refs = GlassButton("Confronta con 3 Riferimenti")
        self.btn_refs.setObjectName("PrimaryBtn")
        self.btn_refs.clicked.connect(self.load_all_3_refs_requested.emit)

        self.btn_rem = GlassButton("Rimuovi")
        self.btn_rem.clicked.connect(lambda: self.remove_selected_requested.emit(self.tbl_cmp.currentRow()))
        self.btn_clr = GlassButton("Svuota")
        self.btn_clr.setObjectName("GhostBtn")
        self.btn_clr.clicked.connect(self.clear_comparison_requested.emit)

        hl.addWidget(lbl)
        hl.addStretch()
        hl.addWidget(self.btn_add_cur)
        hl.addWidget(self.btn_refs)
        hl.addWidget(self.btn_rem)
        hl.addWidget(self.btn_clr)
        root.addWidget(hdr)

        self.skeleton_cmp = SkeletonBar(height=14, radius=7)
        self.skeleton_cmp.hide()
        root.addWidget(self.skeleton_cmp)

        # Side-by-Side Propeller Cards (scrollable horizontally for 4+ props) + Anchored Vmax PillBar Card
        bento_top = QHBoxLayout()
        bento_top.setSpacing(12)

        self._cards_strip = _HorizontalCardsStrip()
        self._cards_inner = QWidget()
        self._cards_inner.setAttribute(Qt.WA_TranslucentBackground, True)
        self._prop_cards_row = QHBoxLayout(self._cards_inner)
        self._prop_cards_row.setContentsMargins(0, 0, 4, 4)
        self._prop_cards_row.setSpacing(10)
        self._cards_strip.setWidget(self._cards_inner)
        bento_top.addWidget(self._cards_strip, 1)

        bar_card = FrostedGlassCard(radius=24, elevated=True)
        bar_card.setMinimumWidth(236)
        bar_card.setMaximumWidth(310)
        bar_card.setFixedHeight(130)
        bl = QVBoxLayout(bar_card)
        bl.setContentsMargins(14, 10, 14, 6)
        bl.setSpacing(2)
        bh = QHBoxLayout()
        bh.addWidget(IconBadge("bolt", accent_role="accent", size=24))
        bt = QLabel("Vmax (km/h)")
        bt.setObjectName("SectionTitle")
        bh.addWidget(bt)
        bh.addStretch()
        bl.addLayout(bh)
        self.pill_bars = PillBarChart(unit="")
        self.pill_bars.setMinimumHeight(88)
        bl.addWidget(self.pill_bars)
        bento_top.addWidget(bar_card, 0)
        root.addLayout(bento_top)

        # Morphing Comparison Curves Card
        chart_card = FrostedGlassCard(radius=24, elevated=True)
        cl = QVBoxLayout(chart_card)
        cl.setContentsMargins(16, 10, 16, 10)
        self.cmp_chart = DarkChartWidget(width=10.5, height=3.2)
        cl.addWidget(self.cmp_chart, 1)
        root.addWidget(chart_card)

        # Clean Gridless Summary Table Card (concise non-clipping headers + full tooltips)
        tbl_card = FrostedGlassCard(radius=24, elevated=True)
        tl = QVBoxLayout(tbl_card)
        tl.setContentsMargins(16, 12, 16, 16)
        self.tbl_cmp = QTableWidget(0, 13)
        cmp_headers = [
            ("Elica", "Nome elica confrontata"),
            ("Origine", "CFD Reale OpenFOAM, Misto o Stima"),
            ("D (mm)", "Diametro esterno elica (mm)"),
            ("EAR", "Rapporto area espansa pale"),
            ("Passo", "Passo geometrico corda a 0.7R (pollici)"),
            ("Fz 128", "Spinta assiale al Punto A — 128 km/h (N)"),
            ("η 128", "Rendimento VOF al Punto A — 128 km/h (%)"),
            ("Fz D", "Spinta in curva SX +12° — Punto D (N)"),
            ("Fz E", "Spinta partenza con lift 45 mm — Punto E (N)"),
            ("Giro", "Tempo giro completo circuito UIM 1171 m (s)"),
            ("Δ Giro", "Distacco dal tempo migliore (s)"),
            ("Vmax", "Velocità massima a fine rettilineo (km/h)"),
            ("0–120", "Tempo accelerazione 0–120 km/h con lift (s)"),
        ]
        self.tbl_cmp.setHorizontalHeaderLabels([h[0] for h in cmp_headers])
        for ci, (_, tip) in enumerate(cmp_headers):
            it_h = self.tbl_cmp.horizontalHeaderItem(ci)
            if it_h:
                it_h.setToolTip(tip)
        self.tbl_cmp.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl_cmp.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_cmp.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tbl_cmp.horizontalHeader().setMinimumSectionSize(56)
        style_modern_table(self.tbl_cmp, editable=False, row_height=36)
        self.tbl_cmp.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.tbl_cmp.setMinimumHeight(156)
        tl.addWidget(self.tbl_cmp)
        root.addWidget(tbl_card)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._refresh_icons()

    def _refresh_icons(self):
        pal = get_theme_manager().palette
        self.btn_add_cur.setIcon(svg_icon("plus", pal.text_primary, 14))
        self.btn_refs.setIcon(svg_icon("compare", "#FFFFFF", 14))
        self.btn_rem.setIcon(svg_icon("trash", pal.text_secondary, 14))

    def replay_gauge_animations(self):
        for i in range(self._prop_cards_row.count()):
            w = self._prop_cards_row.itemAt(i).widget()
            if isinstance(w, _PropCompareCard):
                w.gauge.replay_animation(delay_ms=40 + i * 90)
        self.pill_bars.replay_animation()

    def set_loading_state(self, loading: bool):
        self.btn_refs.setEnabled(not loading)
        self.skeleton_cmp.setVisible(loading)
        self.btn_refs.setText("Caricamento 3 Eliche…" if loading else "Confronta con 3 Riferimenti")

    def refresh_comparison(self, items: list[dict]):
        pal = get_theme_manager().palette
        while self._prop_cards_row.count():
            it = self._prop_cards_row.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        self.tbl_cmp.setRowCount(len(items))
        if not items:
            self.pill_bars.set_data([], [])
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
        best_v_idx = vmaxs.index(best_vmax) if vmaxs else 0

        # Populate ALL side-by-side propeller cards inside the horizontal scroll strip + PillBarChart
        for idx, it in enumerate(items):
            is_leader = abs(laps[idx] - best_lap) < 0.005
            self._prop_cards_row.addWidget(_PropCompareCard(it, best_lap, is_leader))
        self._prop_cards_row.addStretch(1)

        # Fit table cleanly to show all compared rows (up to 8 visible without vertical scroll)
        hdr_h = max(36, self.tbl_cmp.horizontalHeader().height())
        need_h = min(340, hdr_h + max(3, len(items)) * 36 + 12)
        self.tbl_cmp.setMinimumHeight(need_h)
        self.tbl_cmp.setMaximumHeight(need_h)

        short_names = [str(it.get("name", "?")).replace("F125_", "")[:7] for it in items]
        self.pill_bars.set_data(short_names, vmaxs, highlight_idx=best_v_idx, unit="")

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
                item.get("name", "?"), src, f"{m.get('D_mm', 0):.1f}", f"{m.get('EAR', 0):.3f}",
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
            from src.ui.design_tokens import parse_color as _pc
            _ac = _pc(pal.accent)
            _sc = _pc(pal.success)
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
                        bg = (_ac.red(), _ac.green(), _ac.blue(), 26)
                        bold = True
                elif c in (9, 10) and lap_val is not None and abs(float(lap_val) - best_lap) < 0.01 and len(items) > 1:
                    fg = pal.success
                    bg = (_sc.red(), _sc.green(), _sc.blue(), 24)
                    bold = True
                elif c == 11 and vmax_val is not None and abs(float(vmax_val) - best_vmax) < 0.05 and len(items) > 1:
                    fg = pal.success
                    bg = (_sc.red(), _sc.green(), _sc.blue(), 24)
                    bold = True
                elif c == 12 and t120_val is not None and abs(float(t120_val) - best_t120) < 0.01 and len(items) > 1:
                    fg = pal.success
                    bg = (_sc.red(), _sc.green(), _sc.blue(), 24)
                    bold = True

                self.tbl_cmp.setItem(r, c, make_table_item(txt, align=align, fg_hex=fg, bg_rgba=bg, bold=bold))

        self.cmp_chart.plot_comparison(items, self.lang)
