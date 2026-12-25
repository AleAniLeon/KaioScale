"""
60 FPS Fluid Interactive Chart Engine powered by pyqtgraph (Qt6 GraphicsView).
Features:
  - Progressive left-to-right curve draw-in animation (780ms OutCubic)
  - Smooth bar growth from 0 to target value
  - Inertia hover crosshair + floating glass tooltip readout
  - Interactive legend toggling & smooth wheel zoom / pan
  - Animated GPS circuit track with fading comet trail synchronized with lap/0-120 speed
  - Elegant non-empty placeholder state for OpenFOAM live residuals
  - Smooth A/B morphing transition on comparison updates
  - Full Dark & Light Apple HIG theme reactivity + Reduce Motion support
"""
from __future__ import annotations

import math
import numpy as np
import pyqtgraph as pg

from PySide6.QtCore import Qt, QTimer, QEasingCurve, QVariantAnimation
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame

from src.ui.design_tokens import (
    get_theme_manager,
    make_tabular_font,
    parse_color,
    DUR_CHART_DRAW_MS,
    DUR_MORPH_MS,
)

pg.setConfigOptions(antialias=True, useOpenGL=False)


def _style_plot_widget(pw: pg.PlotWidget, title: str, xlabel: str = "", ylabel: str = ""):
    pal = get_theme_manager().palette
    pw.setBackground(pal.chart_bg)
    pw.showGrid(x=True, y=True, alpha=0.22 if pal.is_dark else 0.35)
    pi = pw.getPlotItem()
    pi.setMenuEnabled(False)
    pi.setTitle(title, color=pal.text_primary, size="11pt", bold=True)
    for ax_name in ("bottom", "left", "right"):
        ax = pi.getAxis(ax_name)
        ax.setPen(pg.mkPen(pal.chart_grid, width=1))
        ax.setTextPen(pg.mkPen(pal.chart_axis))
        ax.setTickFont(make_tabular_font(8))
    if xlabel:
        pi.setLabel("bottom", xlabel, color=pal.text_secondary)
    if ylabel:
        pi.setLabel("left", ylabel, color=pal.text_secondary)
    pw.setMouseEnabled(x=True, y=True)
    return pi


def _attach_crosshair(pw: pg.PlotWidget, x_unit: str, y_unit: str, curves_ref: list):
    """Attach smooth hover vertical crosshair and floating readout label."""
    pal = get_theme_manager().palette
    vline = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen(pal.accent, width=1.1, style=Qt.DashLine))
    vline.setVisible(False)
    pw.addItem(vline, ignoreBounds=True)

    tip = pg.TextItem(anchor=(0, 1), fill=pg.mkBrush(parse_color(pal.bg_toast)), border=pg.mkPen(parse_color(pal.border_card)))
    tip.setColor(pal.text_primary)
    tip.setFont(make_tabular_font(8, QFont.DemiBold))
    tip.setVisible(False)
    pw.addItem(tip, ignoreBounds=True)

    state = {"target_x": None, "curr_x": None}

    def _on_move(pos):
        vb = pw.getPlotItem().vb
        if pw.sceneBoundingRect().contains(pos):
            mp = vb.mapSceneToView(pos)
            state["target_x"] = float(mp.x())
            if state["curr_x"] is None or get_theme_manager().duration(100) <= 0:
                state["curr_x"] = state["target_x"]
            else:
                state["curr_x"] = state["curr_x"] * 0.55 + state["target_x"] * 0.45
            cx = state["curr_x"]
            vline.setPos(cx)
            vline.setVisible(True)

            lines = [f"{cx:.1f} {x_unit}"]
            y_anchor = float(mp.y())
            for lbl, xs, ys, _col in curves_ref:
                if len(xs) >= 2 and xs[0] <= cx <= xs[-1]:
                    yv = float(np.interp(cx, xs, ys))
                    lines.append(f"{lbl}: {yv:.1f} {y_unit}")
                    y_anchor = yv
            tip.setText("\n".join(lines))
            # BUG A3 FIX: Dynamically flip anchor so tooltip NEVER clips off right or top edges!
            (xmin, xmax), (ymin, ymax) = vb.viewRange()
            x_frac = (cx - xmin) / max(1e-6, xmax - xmin)
            y_frac = (y_anchor - ymin) / max(1e-6, ymax - ymin)
            ax = 1.0 if x_frac > 0.56 else 0.0
            ay = 0.0 if y_frac > 0.72 else 1.0
            tip.setAnchor((ax, ay))
            tip.setPos(cx, y_anchor)
            tip.setVisible(True)
        else:
            vline.setVisible(False)
            tip.setVisible(False)

    pw.scene().sigMouseMoved.connect(_on_move)


class DarkChartWidget(QWidget):
    """
    60 FPS pyqtgraph Interactive Chart Container supporting:
      - plot_cfd_summary
      - plot_lap_and_launch (with synchronized animated GPS circuit & comet trail)
      - plot_residuals (with live scrolling & elegant placeholder)
      - plot_comparison (with smooth A/B morphing transition)
    """

    def __init__(self, width=7.5, height=4.2, dpi=105, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(int(height * 68))
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(0, 0, 0, 0)
        self._root.setSpacing(10)

        self._row = QHBoxLayout()
        self._row.setSpacing(12)
        self._root.addLayout(self._row, 1)

        self._anims: list[QVariantAnimation] = []
        self._gps_timer = QTimer(self)
        self._gps_timer.setInterval(24)  # ~42-60 fps ultra-lightweight comet update
        self._gps_timer.timeout.connect(self._tick_gps)
        self._gps_state: dict | None = None
        self._last_mode: tuple | None = None
        self._prev_cmp_map: dict[str, tuple[np.ndarray, np.ndarray]] = {}

        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _clear_widgets(self):
        self._gps_timer.stop()
        self._gps_state = None
        for a in self._anims:
            try:
                a.stop()
            except Exception:
                pass
        self._anims.clear()
        while self._row.count():
            it = self._row.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()

    def _on_theme_changed(self, _pal):
        if not self._last_mode:
            return
        fn_name, args = self._last_mode
        fn = getattr(self, fn_name, None)
        if callable(fn):
            fn(*args)

    def _animate_draw_in(self, items_and_data: list[tuple], duration_ms: int = DUR_CHART_DRAW_MS):
        dur = get_theme_manager().duration(duration_ms)
        if dur <= 0:
            for item, xs, ys in items_and_data:
                item.setData(xs, ys)
            return

        anim = QVariantAnimation(self)
        anim.setDuration(dur)
        anim.setStartValue(0.02)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)

        def _step(v):
            frac = float(v)
            for item, xs, ys in items_and_data:
                n = len(xs)
                if n <= 2:
                    item.setData(xs, ys)
                else:
                    k = max(2, int(round(n * frac)))
                    item.setData(xs[:k], ys[:k])

        anim.valueChanged.connect(_step)
        self._anims.append(anim)
        anim.start()

    # ------------------------------------------------------------------
    # 1. CFD Summary (Animated Bars + Dual Curve Efficiency & Torque)
    # ------------------------------------------------------------------
    def plot_cfd_summary(self, cfd_points: dict, lang: str = "it"):
        self._last_mode = ("plot_cfd_summary", (cfd_points, lang))
        self._clear_widgets()
        pal = get_theme_manager().palette

        pw1 = pg.PlotWidget()
        pw2 = pg.PlotWidget()
        self._row.addWidget(pw1, 1)
        self._row.addWidget(pw2, 1)

        _style_plot_widget(pw1, "Spinta Fz (N) • Blu = CFD, Ambra = Stima", "Punto", "Fz (N)")
        _style_plot_widget(pw2, "Rendimento VOF (%) e Coppia Q (Nm)", "Punto", "η (%) / Q (Nm)")

        if not cfd_points:
            lbl = pg.TextItem("Nessun punto CFD disponibile", anchor=(0.5, 0.5), color=pal.text_muted)
            pw1.addItem(lbl)
            return

        pids = list(cfd_points.keys())
        xs = np.arange(len(pids), dtype=np.float64)
        ticks = [(int(i), f"{k.split('_')[0]} ({int(cfd_points[k].get('v_kmh', 0))})") for i, k in enumerate(pids)]
        pw1.getPlotItem().getAxis("bottom").setTicks([ticks])
        pw2.getPlotItem().getAxis("bottom").setTicks([ticks])

        fzs = np.array([float(cfd_points[k].get("Fz_N", 0.0)) for k in pids], dtype=np.float64)
        etas = np.array([float(cfd_points[k].get("eta_pct", 0.0)) for k in pids], dtype=np.float64)
        qs = np.array([float(cfd_points[k].get("Q_Nm", 0.0)) for k in pids], dtype=np.float64)
        brushes = [
            pg.mkBrush(pal.accent if cfd_points[k].get("source") == "cfd_real" else pal.warning)
            for k in pids
        ]

        pw1.addItem(pg.InfiniteLine(pos=0.0, angle=0, pen=pg.mkPen(pal.text_muted, width=1)))
        bar = pg.BarGraphItem(x=xs, height=np.zeros_like(fzs), width=0.52, brushes=brushes, pen=pg.mkPen(None))
        pw1.addItem(bar)
        ymin = min(0.0, float(np.min(fzs)) * 1.15)
        ymax = max(100.0, float(np.max(fzs)) * 1.15)
        pw1.setYRange(ymin, ymax, padding=0.05)

        dur = get_theme_manager().duration(620)
        if dur <= 0:
            bar.setOpts(height=fzs)
        else:
            ba = QVariantAnimation(self)
            ba.setDuration(dur)
            ba.setStartValue(0.0)
            ba.setEndValue(1.0)
            ba.setEasingCurve(QEasingCurve.OutCubic)
            ba.valueChanged.connect(lambda v: bar.setOpts(height=fzs * float(v)))
            self._anims.append(ba)
            ba.start()

        leg = pw2.addLegend(offset=(10, 10), labelTextColor=pal.text_secondary)
        c_eta = pw2.plot([], [], pen=pg.mkPen(pal.success, width=2.6), symbol="o", symbolSize=7,
                         symbolBrush=pal.success, name="Rendimento η VOF (%)")
        c_q = pw2.plot([], [], pen=pg.mkPen(pal.cyan, width=2.2, style=Qt.DashLine), symbol="s", symbolSize=6,
                       symbolBrush=pal.cyan, name="Coppia Q (Nm)")
        self._animate_draw_in([(c_eta, xs, etas), (c_q, xs, qs)], duration_ms=650)

    # ------------------------------------------------------------------
    # 2. Circuit Lap Speed + 0-120 Launch + Animated Synchronized GPS Track
    # ------------------------------------------------------------------
    def plot_lap_and_launch(self, sim_results: dict, prop_name: str, lang: str = "it"):
        self._last_mode = ("plot_lap_and_launch", (sim_results, prop_name, lang))
        self._clear_widgets()
        pal = get_theme_manager().palette

        pw_lap = pg.PlotWidget()
        pw_0120 = pg.PlotWidget()
        pw_gps = pg.PlotWidget()
        self._row.addWidget(pw_lap, 4)
        self._row.addWidget(pw_0120, 4)
        self._row.addWidget(pw_gps, 3)

        lap = sim_results.get("lap", {})
        pl = sim_results.get("pull_lift", {})
        pnl = sim_results.get("pull_nolift", {})

        _style_plot_widget(pw_lap, "Velocità su Giro (1171 m)", "Distanza (m)", "km/h")
        _style_plot_widget(pw_0120, "Partenza 0–120 km/h & Lift", "Tempo (s)", "km/h")
        _style_plot_widget(pw_gps, "Tracciato GPS Live", "X (m)", "Y (m)")
        pw_gps.getPlotItem().setAspectLocked(True)

        draw_items = []
        lap_curves_meta = []
        pw_lap.addLegend(offset=(8, 8), labelTextColor=pal.text_secondary)
        if lap.get("s") and lap.get("v_kmh"):
            s_arr = np.asarray(lap["s"], dtype=np.float64)
            v_arr = np.asarray(lap["v_kmh"], dtype=np.float64)
            c1 = pw_lap.plot([], [], pen=pg.mkPen(pal.accent, width=2.5), name=f"{prop_name} ({lap.get('lap_time_s')} s)")
            draw_items.append((c1, s_arr, v_arr))
            lap_curves_meta.append((prop_name, s_arr, v_arr, pal.accent))
            if lap.get("aim_v_kmh") and len(lap["aim_v_kmh"]) == len(lap["s"]):
                va = np.asarray(lap["aim_v_kmh"], dtype=np.float64)
                c_ref = pw_lap.plot([], [], pen=pg.mkPen(pal.text_muted, width=1.4, style=Qt.DashLine), name="Telemetria Ref")
                draw_items.append((c_ref, s_arr, va))
                lap_curves_meta.append(("Ref", s_arr, va, pal.text_muted))
            pw_lap.setXRange(0, float(s_arr[-1]), padding=0.02)
            pw_lap.setYRange(max(40.0, float(np.min(v_arr)) - 8.0), max(142.0, float(np.max(v_arr)) + 6.0))
        _attach_crosshair(pw_lap, "m", "km/h", lap_curves_meta)

        pull_curves_meta = []
        pw_0120.addLegend(offset=(8, 8), labelTextColor=pal.text_secondary)
        pw_0120.addItem(pg.InfiniteLine(pos=120.0, angle=0, pen=pg.mkPen(pal.text_muted, width=1.0, style=Qt.DotLine)))
        t_lift_arr = np.array([])
        v_lift_arr = np.array([])
        if pl.get("t") and pl.get("v_kmh"):
            t_lift_arr = np.asarray(pl["t"], dtype=np.float64)
            v_lift_arr = np.asarray(pl["v_kmh"], dtype=np.float64)
            cl = pw_0120.plot([], [], pen=pg.mkPen(pal.success, width=2.6), name=f"Con Lift ({pl.get('t_0_120_s') or '—'} s)")
            draw_items.append((cl, t_lift_arr, v_lift_arr))
            pull_curves_meta.append(("Con Lift", t_lift_arr, v_lift_arr, pal.success))
        if pnl.get("t") and pnl.get("v_kmh"):
            tnl = np.asarray(pnl["t"], dtype=np.float64)
            vnl = np.asarray(pnl["v_kmh"], dtype=np.float64)
            cnl = pw_0120.plot([], [], pen=pg.mkPen(pal.warning, width=1.9, style=Qt.DashLine), name=f"Lift Fisso ({pnl.get('t_0_120_s') or '—'} s)")
            draw_items.append((cnl, tnl, vnl))
            pull_curves_meta.append(("Lift Fisso", tnl, vnl, pal.warning))
        pw_0120.setXRange(0, 22, padding=0.02)
        pw_0120.setYRange(0, 145, padding=0.04)
        _attach_crosshair(pw_0120, "s", "km/h", pull_curves_meta)

        # Synchronized marker on 0-120 curve + GPS track comet trail!
        sync_dot_0120 = pw_0120.plot([], [], pen=None, symbol="o", symbolSize=9, symbolBrush=pal.accent, symbolPen=pg.mkPen("#FFFFFF", width=1.5))

        gx = np.asarray(lap.get("x") or [], dtype=np.float64)
        gy = np.asarray(lap.get("y") or [], dtype=np.float64)
        if len(gx) < 10:
            # Generate clean parametric oval coordinates when custom track has no GPS XY
            th = np.linspace(0, 2 * np.pi, 180)
            gx = 210.0 * np.cos(th)
            gy = 70.0 * np.sin(th)
        pw_gps.plot(gx, gy, pen=pg.mkPen(parse_color(pal.border_control), width=3.2))

        trail_len = 26
        trail_scatter = pg.ScatterPlotItem(pxMode=True)
        head_scatter = pg.ScatterPlotItem(pxMode=True)
        pw_gps.addItem(trail_scatter)
        pw_gps.addItem(head_scatter)

        self._gps_state = {
            "gx": gx,
            "gy": gy,
            "idx": 0,
            "trail_len": trail_len,
            "trail_item": trail_scatter,
            "head_item": head_scatter,
            "sync_dot": sync_dot_0120,
            "t_lift": t_lift_arr,
            "v_lift": v_lift_arr,
        }
        self._render_gps_frame()
        if get_theme_manager().duration(100) > 0:
            self._gps_timer.start()

        self._animate_draw_in(draw_items, duration_ms=DUR_CHART_DRAW_MS)

    def _tick_gps(self):
        if not self._gps_state:
            return
        n = len(self._gps_state["gx"])
        if n < 3:
            return
        self._gps_state["idx"] = (self._gps_state["idx"] + max(1, n // 220)) % n
        self._render_gps_frame()

    def _render_gps_frame(self):
        st = self._gps_state
        if not st:
            return
        pal = get_theme_manager().palette
        gx, gy = st["gx"], st["gy"]
        n = len(gx)
        idx = st["idx"] % n
        tlen = min(st["trail_len"], n - 1)
        idxs = [(idx - k) % n for k in range(tlen, 0, -1)]
        accent = QColor(pal.accent)
        brushes = []
        sizes = []
        for rank in range(len(idxs)):
            frac = (rank + 1) / max(1, len(idxs))
            c = QColor(accent.red(), accent.green(), accent.blue(), int(22 + 190 * (frac ** 1.6)))
            brushes.append(pg.mkBrush(c))
            sizes.append(4.0 + 4.5 * frac)

        st["trail_item"].setData(x=gx[idxs], y=gy[idxs], brush=brushes, pen=None, size=sizes)
        st["head_item"].setData(
            x=[gx[idx]], y=[gy[idx]],
            brush=pg.mkBrush(pal.cyan), pen=pg.mkPen("#FFFFFF", width=1.8), size=11,
        )

        # Synchronize marker along 0-120 km/h curve
        tl, vl = st["t_lift"], st["v_lift"]
        if len(tl) > 5:
            frac_lap = idx / float(max(1, n - 1))
            j = min(len(tl) - 1, int(frac_lap * min(len(tl) - 1, int(22.0 / 0.025))))
            st["sync_dot"].setData([tl[j]], [vl[j]])

    # ------------------------------------------------------------------
    # 3. Live OpenFOAM Residuals (Scrolling Log10 + Elegant Placeholder)
    # ------------------------------------------------------------------
    def plot_residuals(self, res_history: list[dict], lang: str = "it", placeholder_msg: str | None = None):
        self._last_mode = ("plot_residuals", (res_history, lang, placeholder_msg))
        self._clear_widgets()
        pal = get_theme_manager().palette

        pw = pg.PlotWidget()
        self._row.addWidget(pw, 1)
        _style_plot_widget(pw, "Residui OpenFOAM interFoam (Scala Log₁₀)", "Aggiornamento", "log₁₀(Residuo)")

        if not res_history:
            msg = placeholder_msg or "In attesa di dati OpenFOAM live…\nAvvia Modalità COMPLETA per visualizzare la convergenza in tempo reale."
            pw.setXRange(0, 10)
            pw.setYRange(-6, 0)
            txt = pg.TextItem(msg, anchor=(0.5, 0.5), color=pal.text_muted)
            txt.setFont(make_tabular_font(10))
            txt.setPos(5.0, -3.0)
            pw.addItem(txt)
            return

        pw.addLegend(offset=(8, 8), labelTextColor=pal.text_secondary)
        xs_all = [r.get("step", i + 1) for i, r in enumerate(res_history)]
        series_defs = [
            ("Ux", pal.chart_series[0]),
            ("Uy", pal.chart_series[5]),
            ("Uz", pal.chart_series[3]),
            ("p_rgh", pal.chart_series[2]),
            ("alpha.water", pal.chart_series[1]),
        ]
        curves_meta = []
        for var, col in series_defs:
            tx = [float(x) for x, r in zip(xs_all, res_history) if var in r and r[var] > 0]
            ys = [math.log10(max(1e-12, float(r[var]))) for r in res_history if var in r and r[var] > 0]
            if ys:
                pw.plot(tx, ys, pen=pg.mkPen(col, width=2.2), name=var)
                curves_meta.append((var, np.asarray(tx), np.asarray(ys), col))
        _attach_crosshair(pw, "step", "log10", curves_meta)

    # ------------------------------------------------------------------
    # 4. Side-by-Side A/B Comparison with Smooth Morphing
    # ------------------------------------------------------------------
    def plot_comparison(self, items: list[dict], lang: str = "it"):
        self._last_mode = ("plot_comparison", (items, lang))
        self._clear_widgets()
        pal = get_theme_manager().palette

        pw1 = pg.PlotWidget()
        pw2 = pg.PlotWidget()
        self._row.addWidget(pw1, 1)
        self._row.addWidget(pw2, 1)

        _style_plot_widget(pw1, "Confronto Velocità su Giro (km/h)", "Distanza (m)", "km/h")
        _style_plot_widget(pw2, "Confronto Accelerazione 0–120 km/h (Con Lift)", "Tempo (s)", "km/h")

        if not items:
            lbl = pg.TextItem(
                "Aggiungi almeno un'elica al confronto\no carica le 3 eliche di riferimento.",
                anchor=(0.5, 0.5), color=pal.text_muted,
            )
            lbl.setPos(0.5, 0.5)
            pw1.setXRange(0, 1)
            pw1.setYRange(0, 1)
            pw1.addItem(lbl)
            return

        pw1.addLegend(offset=(8, 8), labelTextColor=pal.text_secondary)
        pw2.addLegend(offset=(8, 8), labelTextColor=pal.text_secondary)
        pw2.addItem(pg.InfiniteLine(pos=120.0, angle=0, pen=pg.mkPen(pal.text_muted, width=1.0, style=Qt.DotLine)))

        c1_meta, c2_meta = [], []
        morph_targets = []
        draw_targets = []
        new_cmp_map: dict[str, tuple[np.ndarray, np.ndarray]] = {}

        for i, item in enumerate(items):
            col = pal.chart_series[i % len(pal.chart_series)]
            sim = item.get("sim", {})
            lap = sim.get("lap", {})
            pl = sim.get("pull_lift", {})
            nm = item.get("name", f"Prop {i+1}")

            if lap.get("s") and lap.get("v_kmh"):
                sx = np.asarray(lap["s"], dtype=np.float64)
                vy = np.asarray(lap["v_kmh"], dtype=np.float64)
                curve1 = pw1.plot([], [], pen=pg.mkPen(col, width=2.4), name=f"{nm} ({lap.get('lap_time_s')} s)")
                c1_meta.append((nm, sx, vy, col))
                new_cmp_map[f"lap:{nm}"] = (sx, vy)
                if f"lap:{nm}" in self._prev_cmp_map and len(self._prev_cmp_map[f"lap:{nm}"][1]) == len(vy):
                    morph_targets.append((curve1, sx, self._prev_cmp_map[f"lap:{nm}"][1], vy))
                else:
                    draw_targets.append((curve1, sx, vy))

            if pl.get("t") and pl.get("v_kmh"):
                tx = np.asarray(pl["t"], dtype=np.float64)
                vy2 = np.asarray(pl["v_kmh"], dtype=np.float64)
                curve2 = pw2.plot([], [], pen=pg.mkPen(col, width=2.4), name=f"{nm} ({pl.get('t_0_120_s') or '—'} s)")
                c2_meta.append((nm, tx, vy2, col))
                new_cmp_map[f"pull:{nm}"] = (tx, vy2)
                if f"pull:{nm}" in self._prev_cmp_map and len(self._prev_cmp_map[f"pull:{nm}"][1]) == len(vy2):
                    morph_targets.append((curve2, tx, self._prev_cmp_map[f"pull:{nm}"][1], vy2))
                else:
                    draw_targets.append((curve2, tx, vy2))

        self._prev_cmp_map = new_cmp_map
        pw2.setXRange(0, 22, padding=0.02)
        pw2.setYRange(0, 145, padding=0.04)
        _attach_crosshair(pw1, "m", "km/h", c1_meta)
        _attach_crosshair(pw2, "s", "km/h", c2_meta)

        if draw_targets:
            self._animate_draw_in(draw_targets, duration_ms=680)
        if morph_targets:
            dur = get_theme_manager().duration(DUR_MORPH_MS)
            if dur <= 0:
                for curve, xs, _y0, y1 in morph_targets:
                    curve.setData(xs, y1)
            else:
                ma = QVariantAnimation(self)
                ma.setDuration(dur)
                ma.setStartValue(0.0)
                ma.setEndValue(1.0)
                ma.setEasingCurve(QEasingCurve.OutCubic)
                ma.valueChanged.connect(
                    lambda v: [c.setData(xs, y0 + (y1 - y0) * float(v)) for c, xs, y0, y1 in morph_targets]
                )
                self._anims.append(ma)
                ma.start()
