"""
60 FPS Pastel Frosted Interactive Chart Engine powered by pyqtgraph (Qt6 GraphicsView).
Features:
  - Soft pastel curves with translucent gradient area fill beneath
  - Frameless ultra-light axes on transparent frosted glass backdrop
  - Progressive left-to-right curve draw-in (760ms OutCubic) & smooth bar growth
  - Inertia crosshair + enlarged hover dot + clamped frosted glass tooltip (NEVER clips edges!)
  - Clickable pill legend & smooth wheel zoom / pan
  - Animated GPS circuit track with warm Orange->Yellow comet trail synced to 0-120 km/h curve
  - Live scrolling OpenFOAM residuals with elegant non-empty placeholder
  - Smooth A/B morphing transition on comparison updates
"""
from __future__ import annotations

import math
import time
import numpy as np
import pyqtgraph as pg

from PySide6.QtCore import Qt, QTimer, QEasingCurve, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QBrush
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QGraphicsView

from src.ui.design_tokens import (
    get_theme_manager,
    make_tabular_font,
    parse_color,
    DUR_CHART_DRAW_MS,
    DUR_MORPH_MS,
)
from src.ui.glass_engine import find_backdrop

pg.setConfigOptions(antialias=True, useOpenGL=False)


def _decimate_display_xy(xs: np.ndarray, ys: np.ndarray, max_pts: int = 140) -> tuple[np.ndarray, np.ndarray]:
    """
    Display-only polyline decimation for 60 FPS pyqtgraph rendering (NEVER mutates saved results!).
    Preserves exact endpoints and global min/max extrema so peaks and valleys remain 100% accurate.
    """
    n = len(xs)
    if n <= max_pts or max_pts < 16:
        return xs, ys
    idx = np.linspace(0, n - 1, max_pts - 2, dtype=np.int64)
    i_min = int(np.argmin(ys))
    i_max = int(np.argmax(ys))
    keep = np.unique(np.concatenate([idx, np.array([0, i_min, i_max, n - 1], dtype=np.int64)]))
    return xs[keep], ys[keep]


def _area_brush(hex_col: str, alpha_top: int = 44) -> QBrush:
    c = parse_color(hex_col)
    return QBrush(QColor(c.red(), c.green(), c.blue(), alpha_top))


def _style_plot_widget(pw: pg.PlotWidget, title: str, xlabel: str = "", ylabel: str = ""):
    pal = get_theme_manager().palette
    pw.setAttribute(Qt.WA_TranslucentBackground, True)
    pw.setAutoFillBackground(False)
    pw.setBackground(None)
    pw.setStyleSheet("background: transparent; border: none;")
    pw.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
    pw.setOptimizationFlag(QGraphicsView.DontSavePainterState, True)
    pw.setOptimizationFlag(QGraphicsView.DontAdjustForAntialiasing, True)
    vp = pw.viewport()
    if vp is not None:
        vp.setAttribute(Qt.WA_TranslucentBackground, True)
        vp.setAutoFillBackground(False)
        vp.setStyleSheet("background: transparent; border: none;")
    pw.showGrid(x=True, y=True, alpha=0.14 if not pal.is_dark else 0.18)
    pi = pw.getPlotItem()
    pi.setMenuEnabled(False)
    pi.setTitle(title, color=pal.text_primary, size="10.5pt", bold=True)
    # Remove top/right box frame for ultra-clean Apple/smart-home aesthetic
    pi.showAxis("top", False)
    pi.showAxis("right", False)
    grid_col = parse_color(pal.chart_grid)
    grid_col.setAlpha(110)
    for ax_name in ("bottom", "left"):
        ax = pi.getAxis(ax_name)
        ax.setPen(pg.mkPen(grid_col, width=1.0))
        ax.setTextPen(pg.mkPen(pal.chart_axis))
        ax.setTickFont(make_tabular_font(8))
    if xlabel:
        pi.setLabel("bottom", xlabel, color=pal.text_muted)
    if ylabel:
        pi.setLabel("left", ylabel, color=pal.text_muted)
    pw.setMouseEnabled(x=True, y=True)
    return pi


def _attach_crosshair(pw: pg.PlotWidget, x_unit: str, y_unit: str, curves_ref: list):
    """Attach smooth hover vertical crosshair, enlarged hover marker, and edge-clamped frosted tooltip."""
    pal = get_theme_manager().palette
    vline = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen(pal.indigo, width=1.2, style=Qt.DashLine))
    vline.setVisible(False)
    pw.addItem(vline, ignoreBounds=True)

    hover_dot = pg.ScatterPlotItem(pxMode=True)
    hover_dot.setVisible(False)
    pw.addItem(hover_dot, ignoreBounds=True)

    tip = pg.TextItem(
        anchor=(0, 1),
        fill=pg.mkBrush(parse_color(pal.bg_toast)),
        border=pg.mkPen(parse_color(pal.glass_border), width=1.2),
    )
    tip.setColor(pal.text_primary)
    tip.setFont(make_tabular_font(8, QFont.DemiBold))
    tip.setVisible(False)
    pw.addItem(tip, ignoreBounds=True)

    state = {"target_x": None, "curr_x": None, "last_ts": 0.0}

    def _on_move(pos):
        now = time.monotonic()
        if (now - state["last_ts"]) < 0.016:
            return
        state["last_ts"] = now
        bd = find_backdrop(pw)
        if bd is not None and hasattr(bd, "mark_interaction"):
            bd.mark_interaction()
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
            dot_pts = []
            for lbl, xs, ys, col in curves_ref:
                if len(xs) >= 2 and xs[0] <= cx <= xs[-1]:
                    yv = float(np.interp(cx, xs, ys))
                    lines.append(f"{lbl}: {yv:.1f} {y_unit}")
                    y_anchor = yv
                    dot_pts.append({"pos": (cx, yv), "size": 10, "brush": pg.mkBrush(col), "pen": pg.mkPen("#FFFFFF", width=2.0)})
            if dot_pts:
                hover_dot.setData(dot_pts)
                hover_dot.setVisible(True)
            else:
                hover_dot.setVisible(False)

            tip.setText("\n".join(lines))
            # Edge-clamped dynamic anchor so tooltip NEVER clips off right, left, top, or bottom edges!
            (xmin, xmax), (ymin, ymax) = vb.viewRange()
            x_frac = (cx - xmin) / max(1e-6, xmax - xmin)
            y_frac = (y_anchor - ymin) / max(1e-6, ymax - ymin)
            ax = 1.0 if x_frac > 0.52 else 0.0
            ay = 0.0 if y_frac > 0.68 else 1.0
            tip.setAnchor((ax, ay))
            tip.setPos(cx, y_anchor)
            tip.setVisible(True)
        else:
            vline.setVisible(False)
            hover_dot.setVisible(False)
            tip.setVisible(False)

    pw.scene().sigMouseMoved.connect(_on_move)
    pw._kaio_mouse_cb = _on_move


class DarkChartWidget(QWidget):
    """
    60 FPS Pastel Frosted pyqtgraph Chart Container supporting:
      - plot_cfd_summary
      - plot_lap_and_launch (with area-filled curves & synced animated GPS comet track)
      - plot_residuals (with live scrolling & elegant placeholder)
      - plot_comparison (with smooth A/B morphing transition)
    """

    def __init__(self, width=7.5, height=4.2, dpi=105, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(int(height * 64))
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(0, 0, 0, 0)
        self._root.setSpacing(10)

        self._row = QHBoxLayout()
        self._row.setSpacing(12)
        self._root.addLayout(self._row, 1)

        self._anims: list[QVariantAnimation] = []
        self._gps_timer = QTimer(self)
        self._gps_timer.setInterval(24)
        self._gps_timer.timeout.connect(self._tick_gps)
        self._gps_state: dict | None = None
        self._last_mode: tuple[str, tuple] | None = None
        self._prev_cmp_map: dict[str, tuple[np.ndarray, np.ndarray]] = {}

        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _pal):
        if self._last_mode is not None:
            fn_name, args = self._last_mode
            fn = getattr(self, fn_name, None)
            if callable(fn):
                fn(*args)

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
                cb = getattr(w, "_kaio_mouse_cb", None)
                if cb is not None:
                    try:
                        w.scene().sigMouseMoved.disconnect(cb)
                    except Exception:
                        pass
                    w._kaio_mouse_cb = None
                try:
                    w.clear()
                    w.close()
                except Exception:
                    pass
                w.setParent(None)
                w.deleteLater()

    def _animate_draw_in(self, curve_data_pairs: list, duration_ms: int = DUR_CHART_DRAW_MS):
        decimated_pairs = []
        for item, xs, ys in curve_data_pairs:
            if hasattr(item, "setClipToView"):
                item.setClipToView(True)
            dxs, dys = _decimate_display_xy(np.asarray(xs, dtype=np.float64), np.asarray(ys, dtype=np.float64))
            decimated_pairs.append((item, dxs, dys))
        curve_data_pairs = decimated_pairs
        dur = get_theme_manager().duration(duration_ms)
        if dur <= 0:
            for item, xs, ys in curve_data_pairs:
                item.setData(xs, ys)
            return

        # Subtle glowing comet head tracking the leading edge of each drawing curve!
        pal = get_theme_manager().palette
        comet_items = []
        if get_theme_manager().effective_quality != "low":
            for item, _xs, _ys in curve_data_pairs:
                vb = item.getViewBox()
                if vb is not None:
                    c_dot = pg.ScatterPlotItem(
                        pxMode=True,
                        size=11,
                        brush=pg.mkBrush("#FFFFFF"),
                        pen=pg.mkPen(pal.accent, width=2.6),
                    )
                    vb.addItem(c_dot, ignoreBounds=True)
                    comet_items.append((vb, c_dot))

        anim = QVariantAnimation(self)
        anim.setDuration(dur)
        anim.setStartValue(0.02)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)

        def _step(val):
            frac = float(val)
            for idx, (item, xs, ys) in enumerate(curve_data_pairs):
                n = max(2, int(round(len(xs) * frac)))
                item.setData(xs[:n], ys[:n])
                if idx < len(comet_items):
                    comet_items[idx][1].setData([xs[n - 1]], [ys[n - 1]])

        def _done():
            for vb, c_dot in comet_items:
                try:
                    vb.removeItem(c_dot)
                except Exception:
                    pass

        anim.valueChanged.connect(_step)
        anim.finished.connect(_done)
        self._anims.append(anim)
        anim.start()

    # ------------------------------------------------------------------
    # 1. CFD Operating Matrix Summary (Points A..E)
    # ------------------------------------------------------------------
    def plot_cfd_summary(self, cfd_points: dict, lang: str = "it"):
        self._last_mode = ("plot_cfd_summary", (cfd_points, lang))
        self._clear_widgets()
        pal = get_theme_manager().palette

        pw1 = pg.PlotWidget()
        pw2 = pg.PlotWidget()
        self._row.addWidget(pw1, 1)
        self._row.addWidget(pw2, 1)

        if not cfd_points:
            _style_plot_widget(pw1, "Spinta Fz (N) — Nessun dato")
            _style_plot_widget(pw2, "Coppia Q & Rendimento η")
            return

        ids = list(cfd_points.keys())
        labels = [pid.split("_")[0] for pid in ids]
        x = np.arange(len(ids), dtype=np.float64)
        fz = np.array([float(cfd_points[k].get("Fz_N", 0.0)) for k in ids])
        q = np.array([float(cfd_points[k].get("Q_Nm", 0.0)) for k in ids])
        eta = np.array([float(cfd_points[k].get("eta_pct", 0.0)) for k in ids])

        pi1 = _style_plot_widget(pw1, "Spinta Fz per Punto CFD (N)", ylabel="Spinta Fz (N)")
        pi1.getAxis("bottom").setTicks([[(i, lbl) for i, lbl in enumerate(labels)]])
        pw1.addItem(pg.InfiniteLine(pos=0, angle=0, pen=pg.mkPen(pal.chart_grid, width=1)))
        brushes1 = [pg.mkBrush(pal.accent if v >= 0 else pal.error) for v in fz]
        bar1 = pg.BarGraphItem(x=x, height=np.zeros_like(fz), width=0.48, brushes=brushes1, pen=None)
        pw1.addItem(bar1)
        pw1.setYRange(min(-80.0, float(np.min(fz)) * 1.15), max(200.0, float(np.max(fz)) * 1.18))

        pi2 = _style_plot_widget(pw2, "Coppia Q (Nm) & Rendimento η (%)", ylabel="Valore")
        pi2.getAxis("bottom").setTicks([[(i, lbl) for i, lbl in enumerate(labels)]])
        pw2.addLegend(offset=(8, 8), labelTextColor=pal.text_secondary)
        bar2 = pg.BarGraphItem(x=x - 0.16, height=np.zeros_like(q), width=0.28, brush=pal.indigo, pen=None, name="Coppia Q (Nm)")
        bar3 = pg.BarGraphItem(x=x + 0.16, height=np.zeros_like(eta), width=0.28, brush=pal.accent, pen=None, name="Rendimento η (%)")
        pw2.addItem(bar2)
        pw2.addItem(bar3)
        pw2.setYRange(min(-15.0, float(np.min(eta)) * 1.2), max(55.0, float(max(np.max(q), np.max(eta))) * 1.2))

        dur = get_theme_manager().duration(620)
        if dur <= 0:
            bar1.setOpts(height=fz)
            bar2.setOpts(height=q)
            bar3.setOpts(height=eta)
        else:
            anim = QVariantAnimation(self)
            anim.setDuration(dur)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)

            def _grow(v):
                f = float(v)
                bar1.setOpts(height=fz * f)
                bar2.setOpts(height=q * f)
                bar3.setOpts(height=eta * f)

            anim.valueChanged.connect(_grow)
            self._anims.append(anim)
            anim.start()

    # ------------------------------------------------------------------
    # 2. Lap Speed + 0-120 Launch + Animated Synchronized GPS Track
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
            min_y = max(40.0, float(np.min(v_arr)) - 8.0)
            c1 = pw_lap.plot(
                [], [],
                pen=pg.mkPen(pal.accent, width=2.8),
                fillLevel=min_y,
                brush=_area_brush(pal.accent, 38),
                name=f"{prop_name} ({lap.get('lap_time_s')} s)",
            )
            draw_items.append((c1, s_arr, v_arr))
            lap_curves_meta.append((prop_name, s_arr, v_arr, pal.accent))
            if lap.get("aim_v_kmh") and len(lap["aim_v_kmh"]) == len(lap["s"]):
                va = np.asarray(lap["aim_v_kmh"], dtype=np.float64)
                c_ref = pw_lap.plot([], [], pen=pg.mkPen(pal.indigo, width=1.6, style=Qt.DashLine), name="Telemetria Ref")
                draw_items.append((c_ref, s_arr, va))
                lap_curves_meta.append(("Ref", s_arr, va, pal.indigo))
            pw_lap.setXRange(0, float(s_arr[-1]), padding=0.02)
            pw_lap.setYRange(min_y, max(142.0, float(np.max(v_arr)) + 6.0))
        _attach_crosshair(pw_lap, "m", "km/h", lap_curves_meta)

        pull_curves_meta = []
        pw_0120.addLegend(offset=(8, 8), labelTextColor=pal.text_secondary)
        pw_0120.addItem(pg.InfiniteLine(pos=120.0, angle=0, pen=pg.mkPen(pal.text_muted, width=1.0, style=Qt.DotLine)))
        t_lift_arr = np.array([])
        v_lift_arr = np.array([])
        if pl.get("t") and pl.get("v_kmh"):
            t_lift_arr = np.asarray(pl["t"], dtype=np.float64)
            v_lift_arr = np.asarray(pl["v_kmh"], dtype=np.float64)
            cl = pw_0120.plot(
                [], [],
                pen=pg.mkPen(pal.indigo, width=2.8),
                fillLevel=0.0,
                brush=_area_brush(pal.indigo, 34),
                name=f"Con Lift ({pl.get('t_0_120_s') or '—'} s)",
            )
            draw_items.append((cl, t_lift_arr, v_lift_arr))
            pull_curves_meta.append(("Con Lift", t_lift_arr, v_lift_arr, pal.indigo))
        if pnl.get("t") and pnl.get("v_kmh"):
            tnl = np.asarray(pnl["t"], dtype=np.float64)
            vnl = np.asarray(pnl["v_kmh"], dtype=np.float64)
            cnl = pw_0120.plot([], [], pen=pg.mkPen(pal.accent, width=2.0, style=Qt.DashLine), name=f"Lift Fisso ({pnl.get('t_0_120_s') or '—'} s)")
            draw_items.append((cnl, tnl, vnl))
            pull_curves_meta.append(("Lift Fisso", tnl, vnl, pal.accent))
        pw_0120.setXRange(0, 22, padding=0.02)
        pw_0120.setYRange(0, 145, padding=0.04)
        _attach_crosshair(pw_0120, "s", "km/h", pull_curves_meta)

        sync_dot_0120 = pw_0120.plot(
            [], [], pen=None, symbol="o", symbolSize=10,
            symbolBrush=pal.accent, symbolPen=pg.mkPen("#FFFFFF", width=2.0),
        )

        gx = np.asarray(lap.get("x") or [], dtype=np.float64)
        gy = np.asarray(lap.get("y") or [], dtype=np.float64)
        if len(gx) < 10:
            th = np.linspace(0, 2 * np.pi, 140)
            gx = 210.0 * np.cos(th)
            gy = 70.0 * np.sin(th)
        elif len(gx) > 160:
            idx_g = np.linspace(0, len(gx) - 1, 160, dtype=np.int64)
            gx = gx[idx_g]
            gy = gy[idx_g]
        pw_gps.plot(gx, gy, pen=pg.mkPen(parse_color(pal.gauge_track), width=4.0))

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

    def plot_single_lap_curve(self, sim_results: dict, prop_name: str, lang: str = "it"):
        """Single spacious speed-on-lap chart tailored for Easy Mode simplified results."""
        self._last_mode = ("plot_single_lap_curve", (sim_results, prop_name, lang))
        self._clear_widgets()
        pal = get_theme_manager().palette

        pw_lap = pg.PlotWidget()
        self._row.addWidget(pw_lap, 1)
        _style_plot_widget(pw_lap, "Profilo Velocità sul Giro UIM F125 (1171 m)", "Distanza (m)", "Velocità (km/h)")

        lap = sim_results.get("lap", {})
        draw_items = []
        meta = []
        pw_lap.addLegend(offset=(10, 10), labelTextColor=pal.text_secondary)
        if lap.get("s") and lap.get("v_kmh"):
            s_arr = np.asarray(lap["s"], dtype=np.float64)
            v_arr = np.asarray(lap["v_kmh"], dtype=np.float64)
            min_y = max(40.0, float(np.min(v_arr)) - 8.0)
            c1 = pw_lap.plot(
                [], [],
                pen=pg.mkPen(pal.accent, width=3.0),
                fillLevel=min_y,
                brush=_area_brush(pal.accent, 42),
                name=f"{prop_name}  ({lap.get('lap_time_s')} s · Vmax {lap.get('vmax_kmh')} km/h)",
            )
            draw_items.append((c1, s_arr, v_arr))
            meta.append((prop_name, s_arr, v_arr, pal.accent))
            if lap.get("aim_v_kmh") and len(lap["aim_v_kmh"]) == len(lap["s"]):
                va = np.asarray(lap["aim_v_kmh"], dtype=np.float64)
                c_ref = pw_lap.plot([], [], pen=pg.mkPen(pal.indigo, width=1.8, style=Qt.DashLine), name="Telemetria Riferimento")
                draw_items.append((c_ref, s_arr, va))
                meta.append(("Riferimento", s_arr, va, pal.indigo))
            pw_lap.setXRange(0, float(s_arr[-1]), padding=0.02)
            pw_lap.setYRange(min_y, max(142.0, float(np.max(v_arr)) + 6.0))
        _attach_crosshair(pw_lap, "m", "km/h", meta)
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
        c_start = parse_color(pal.accent_start)
        c_end = parse_color(pal.accent_end)
        brushes = []
        sizes = []
        for rank in range(len(idxs)):
            frac = (rank + 1) / max(1, len(idxs))
            r = int(c_end.red() + (c_start.red() - c_end.red()) * frac)
            g = int(c_end.green() + (c_start.green() - c_end.green()) * frac)
            b = int(c_end.blue() + (c_start.blue() - c_end.blue()) * frac)
            brushes.append(pg.mkBrush(QColor(r, g, b, int(24 + 196 * (frac ** 1.6)))))
            sizes.append(4.0 + 5.0 * frac)

        st["trail_item"].setData(x=gx[idxs], y=gy[idxs], brush=brushes, pen=None, size=sizes)
        st["head_item"].setData(
            x=[gx[idx]], y=[gy[idx]],
            brush=pg.mkBrush(pal.indigo), pen=pg.mkPen("#FFFFFF", width=2.0), size=12,
        )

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
        _style_plot_widget(pw, "", "Aggiornamento", "log₁₀(Residuo)")

        if not res_history:
            msg = placeholder_msg or "In attesa di dati OpenFOAM live…\nAvvia Modalità COMPLETA per visualizzare la convergenza in tempo reale."
            pw.setXRange(0, 10)
            pw.setYRange(-6, 0)
            txt = pg.TextItem(msg, anchor=(0.5, 0.5), color=pal.text_muted)
            txt.setFont(make_tabular_font(10))
            txt.setPos(5.0, -3.0)
            pw.addItem(txt)
            return

        pw.addLegend(offset=(-12, 8), labelTextColor=pal.text_secondary)
        xs_all = [r.get("step", i + 1) for i, r in enumerate(res_history)]
        series_defs = [
            ("Ux", pal.chart_series[0]),
            ("Uy", pal.chart_series[1]),
            ("Uz", pal.chart_series[2]),
            ("p_rgh", pal.chart_series[3]),
            ("alpha.water", pal.chart_series[4]),
        ]
        curves_meta = []
        for var, col in series_defs:
            tx = [float(x) for x, r in zip(xs_all, res_history) if var in r and r[var] > 0]
            ys = [math.log10(max(1e-12, float(r[var]))) for r in res_history if var in r and r[var] > 0]
            if ys:
                pw.plot(tx, ys, pen=pg.mkPen(col, width=2.4), name=var)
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

        pw1.addLegend(offset=(-12, 8), labelTextColor=pal.text_secondary)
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
                sx_full = np.asarray(lap["s"], dtype=np.float64)
                vy_full = np.asarray(lap["v_kmh"], dtype=np.float64)
                sx, vy = _decimate_display_xy(sx_full, vy_full)
                curve1 = pw1.plot([], [], pen=pg.mkPen(col, width=2.6), name=f"{nm} ({lap.get('lap_time_s')} s)")
                curve1.setClipToView(True)
                c1_meta.append((nm, sx_full, vy_full, col))
                new_cmp_map[f"lap:{nm}"] = (sx, vy)
                if f"lap:{nm}" in self._prev_cmp_map and len(self._prev_cmp_map[f"lap:{nm}"][1]) == len(vy):
                    morph_targets.append((curve1, sx, self._prev_cmp_map[f"lap:{nm}"][1], vy))
                else:
                    draw_targets.append((curve1, sx, vy))

            if pl.get("t") and pl.get("v_kmh"):
                tx_full = np.asarray(pl["t"], dtype=np.float64)
                vy2_full = np.asarray(pl["v_kmh"], dtype=np.float64)
                tx, vy2 = _decimate_display_xy(tx_full, vy2_full)
                curve2 = pw2.plot([], [], pen=pg.mkPen(col, width=2.6), name=f"{nm} ({pl.get('t_0_120_s') or '—'} s)")
                curve2.setClipToView(True)
                c2_meta.append((nm, tx_full, vy2_full, col))
                new_cmp_map[f"pull:{nm}"] = (tx, vy2)
                if f"pull:{nm}" in self._prev_cmp_map and len(self._prev_cmp_map[f"pull:{nm}"][1]) == len(vy2):
                    morph_targets.append((curve2, tx, self._prev_cmp_map[f"pull:{nm}"][1], vy2))
                else:
                    draw_targets.append((curve2, tx, vy2))

        self._prev_cmp_map = new_cmp_map
        if c1_meta:
            all_v = [float(np.max(m[2])) for m in c1_meta if len(m[2]) > 0]
            all_vmin = [float(np.min(m[2])) for m in c1_meta if len(m[2]) > 0]
            if all_v and all_vmin:
                pw1.setYRange(max(40.0, min(all_vmin) - 6.0), max(all_v) + 18.0, padding=0.02)
        pw2.setXRange(0, 22, padding=0.02)
        pw2.setYRange(0, 148, padding=0.04)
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
