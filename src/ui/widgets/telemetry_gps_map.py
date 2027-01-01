"""
Interactive Synchronized GPS Circuit Track Map Widget (pyqtgraph).

Shown ONLY when valid GPS coordinates exist in the telemetry session.
Features:
  - Aspect-locked real circuit geometry in local meters
  - Start/Finish marker + highlighted Sector 1 / 2 / 3 boundaries
  - Overlaid trajectories of all compared laps to visualize line differences
  - Live synchronized cursor dot(s) moving along each selected lap
  - Click anywhere on the track to jump ALL synchronized telemetry charts to that exact corner!
"""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QGraphicsView, QLabel, QVBoxLayout, QWidget

from src.telemetry.analysis import LapComparisonResult
from src.ui.design_tokens import blend_over, get_theme_manager, make_tabular_font, parse_color


class TelemetryGpsMapWidget(QWidget):
    """Interactive GPS track map synchronized bidirectionally with TelemetryChartsPanel."""

    track_position_clicked = Signal(float)  # Emits X (distance m or time s) of clicked track point

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        self.lbl_hint = QLabel("Clicca un punto del circuito per sincronizzare il cursore sui grafici.")
        self.lbl_hint.setObjectName("MutedText")
        self.lbl_hint.setWordWrap(True)
        self.lbl_hint.setFont(make_tabular_font(8))
        lay.addWidget(self.lbl_hint)

        self.plot = pg.PlotWidget()
        self.plot.setMinimumHeight(140)
        pal = get_theme_manager().palette
        surf_col = blend_over(pal.glass_fill_top, pal.bg_canvas)
        self.plot.setAttribute(Qt.WA_TranslucentBackground, False)
        self.plot.setAutoFillBackground(True)
        self.plot.setBackground(surf_col)
        self.plot.setStyleSheet("border: none;")
        self.plot.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.plot.setCacheMode(QGraphicsView.CacheBackground)
        self.plot.setOptimizationFlag(QGraphicsView.DontSavePainterState, True)
        self.plot.setOptimizationFlag(QGraphicsView.DontAdjustForAntialiasing, True)
        vp = self.plot.viewport()
        if vp is not None:
            vp.setAttribute(Qt.WA_TranslucentBackground, False)
            vp.setAttribute(Qt.WA_OpaquePaintEvent, True)
        pi = self.plot.getPlotItem()
        pi.setMenuEnabled(False)
        pi.setAspectLocked(True)
        pi.showAxis("top", False)
        pi.showAxis("right", False)
        pi.showAxis("bottom", False)
        pi.showAxis("left", False)
        lay.addWidget(self.plot, 1)

        self._cmp: LapComparisonResult | None = None
        self._lap_colors: dict[int, str] = {}
        self._ref_xy: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None  # (x_grid, rx, ry)
        self._lap_xy_on_grid: list[tuple[np.ndarray, np.ndarray]] = []
        self._cursor_brushes: list = []
        self._cursor_pens: list = []
        self._cursor_sizes: list[int] = []
        self._last_cursor_x: float | None = None
        self._cursor_scatter: pg.ScatterPlotItem | None = None

        self.plot.scene().sigMouseClicked.connect(self._on_map_clicked)
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _p=None):
        if self._cmp is not None:
            self.render_map(self._cmp, self._lap_colors)

    def render_map(self, cmp_res: LapComparisonResult, lap_colors: dict[int, str] | None = None) -> bool:
        """Render overlaid GPS trajectories, S/F line, and sectors. Returns False if GPS missing."""
        self._cmp = cmp_res
        self._lap_colors = dict(lap_colors or {})
        pal = get_theme_manager().palette
        self.plot.setBackground(blend_over(pal.glass_fill_top, pal.bg_canvas))
        self.plot.clear()
        self._ref_xy = None
        self._lap_xy_on_grid = []
        self._cursor_brushes = []
        self._cursor_pens = []
        self._cursor_sizes = []
        self._last_cursor_x = None
        self._cursor_scatter = None

        ref_tr = cmp_res.lap_traces.get(cmp_res.ref_lap_number)
        if ref_tr is None or not ref_tr.has_gps or ref_tr.x_m is None or ref_tr.y_m is None:
            self.lbl_hint.setText("Dati GPS non disponibili per questa sessione.")
            return False

        pal = get_theme_manager().palette
        course_tag = "Ovale Motonautico GPS" if cmp_res.is_oval_course else "Tracciato GPS"
        self.lbl_hint.setText(
            f"{course_tag} ({ref_tr.lap_length_m:.0f} m) — clicca sul percorso per sincronizzare i grafici."
        )

        # Base neutral track ribbon on reference lap
        self.plot.plot(
            ref_tr.x_m,
            ref_tr.y_m,
            pen=pg.mkPen(parse_color(pal.gauge_track), width=6.0),
        )

        # Draw each selected lap trajectory
        xg = cmp_res.x_grid
        for idx, (ln, tr) in enumerate(cmp_res.lap_traces.items()):
            if not tr.has_gps or tr.x_m is None or tr.y_m is None:
                continue
            col = self._lap_colors.get(ln) or pal.chart_series[idx % len(pal.chart_series)]
            width = 2.8 if ln == cmp_res.ref_lap_number else 2.0
            style = Qt.SolidLine if ln == cmp_res.ref_lap_number else Qt.DashLine
            self.plot.plot(tr.x_m, tr.y_m, pen=pg.mkPen(col, width=width, style=style))

        # Reference XY mapped onto x_grid for instant cursor & click lookup
        if cmp_res.axis_mode == "distance" and ref_tr.lap_length_m > 1.0:
            rx = np.interp(xg, ref_tr.dist_m, ref_tr.x_m)
            ry = np.interp(xg, ref_tr.dist_m, ref_tr.y_m)
        else:
            rx = np.interp(np.minimum(xg, ref_tr.t_rel_s[-1]), ref_tr.t_rel_s, ref_tr.x_m)
            ry = np.interp(np.minimum(xg, ref_tr.t_rel_s[-1]), ref_tr.t_rel_s, ref_tr.y_m)
        self._ref_xy = (xg, rx, ry)

        # Start / Finish marker
        sf_dot = pg.ScatterPlotItem(
            x=[float(rx[0])],
            y=[float(ry[0])],
            size=11,
            symbol="s",
            brush=pg.mkBrush("#FFFFFF"),
            pen=pg.mkPen(pal.accent, width=2.4),
        )
        self.plot.addItem(sf_dot)
        sf_txt = pg.TextItem("S/F", color=pal.text_primary, anchor=(0.0, 1.0))
        sf_txt.setFont(make_tabular_font(8, QFont.Bold))
        sf_txt.setPos(float(rx[0]), float(ry[0]))
        self.plot.addItem(sf_txt)

        # Sector boundary markers (R1/B1/R2/B2 for boat ovals, or S1/S2/S3)
        for si, bx in enumerate(cmp_res.sector_bounds_x[1:-1], start=1):
            sx = float(np.interp(bx, xg, rx))
            sy = float(np.interp(bx, xg, ry))
            lbl_sec = cmp_res.sector_labels[si] if si < len(cmp_res.sector_labels) else f"S{si + 1}"
            sdot = pg.ScatterPlotItem(
                x=[sx], y=[sy], size=8, symbol="o",
                brush=pg.mkBrush(pal.indigo), pen=pg.mkPen("#FFFFFF", width=1.6),
            )
            self.plot.addItem(sdot)
            stxt = pg.TextItem(lbl_sec, color=pal.indigo, anchor=(0.5, 1.2))
            stxt.setFont(make_tabular_font(8, QFont.DemiBold))
            stxt.setPos(sx, sy)
            self.plot.addItem(stxt)

        # Highlight Boat Oval Buoy Apexes (Boa 1 / Boa 2) when oval course detected
        for bx_m, by_m, blbl in cmp_res.buoy_points_xy:
            bdot = pg.ScatterPlotItem(
                x=[bx_m], y=[by_m], size=10, symbol="d",
                brush=pg.mkBrush(pal.warning), pen=pg.mkPen("#FFFFFF", width=1.8),
            )
            self.plot.addItem(bdot)
            btxt = pg.TextItem(blbl, color=pal.warning, anchor=(0.5, -0.25))
            btxt.setFont(make_tabular_font(8, QFont.Bold))
            btxt.setPos(bx_m, by_m)
            self.plot.addItem(btxt)

        # Pre-compute aligned XY tracks & cached brush/pen arrays ONCE per render
        # so 60-120Hz cursor updates are O(1) with ZERO QBrush/QPen/np.interp allocations!
        self._lap_xy_on_grid = [(rx, ry)]
        ref_col = self._lap_colors.get(cmp_res.ref_lap_number, pal.accent)
        self._cursor_brushes = [pg.mkBrush(ref_col)]
        self._cursor_pens = [pg.mkPen("#FFFFFF", width=2.2)]
        self._cursor_sizes = [13]
        x_end = float(xg[-1]) if len(xg) > 0 else 1.0
        for idx, (ln, tr) in enumerate(cmp_res.lap_traces.items()):
            if ln == cmp_res.ref_lap_number or not tr.has_gps or tr.x_m is None or tr.y_m is None:
                continue
            if cmp_res.axis_mode == "distance" and tr.lap_length_m > 1.0 and x_end > 1.0:
                s_q = xg * (tr.lap_length_m / x_end)
                lx = np.interp(s_q, tr.dist_m, tr.x_m)
                ly = np.interp(s_q, tr.dist_m, tr.y_m)
            else:
                tq = np.minimum(xg, float(tr.t_rel_s[-1]))
                lx = np.interp(tq, tr.t_rel_s, tr.x_m)
                ly = np.interp(tq, tr.t_rel_s, tr.y_m)
            self._lap_xy_on_grid.append((lx, ly))
            col = self._lap_colors.get(ln) or pal.chart_series[idx % len(pal.chart_series)]
            self._cursor_brushes.append(pg.mkBrush(col))
            self._cursor_pens.append(pg.mkPen("#FFFFFF", width=1.8))
            self._cursor_sizes.append(10)

        # Live synchronized cursor markers
        self._cursor_scatter = pg.ScatterPlotItem(pxMode=True)
        self.plot.addItem(self._cursor_scatter, ignoreBounds=True)
        self.update_cursor(float(xg[0]))
        self.plot.autoRange(padding=0.08)
        return True

    def update_cursor(self, x_val: float) -> None:
        if self._cmp is None or self._cursor_scatter is None or self._ref_xy is None or not self._lap_xy_on_grid:
            return
        xg = self._ref_xy[0]
        n = len(xg)
        if n < 2:
            return
        x0, x1 = float(xg[0]), float(xg[-1])
        x_c = max(x0, min(x1, float(x_val)))
        if self._last_cursor_x is not None and abs(x_c - self._last_cursor_x) < 1e-4:
            return
        self._last_cursor_x = x_c

        span = x1 - x0
        if span > 1e-12:
            pos = (x_c - x0) / span * (n - 1)
            i0 = int(pos)
            if i0 >= n - 1:
                i0, i1, frac = n - 2, n - 1, 1.0
            else:
                i1, frac = i0 + 1, pos - i0
        else:
            i0 = i1 = 0
            frac = 0.0

        xs = [float(lx[i0]) + (float(lx[i1]) - float(lx[i0])) * frac for lx, _ in self._lap_xy_on_grid]
        ys = [float(ly[i0]) + (float(ly[i1]) - float(ly[i0])) * frac for _, ly in self._lap_xy_on_grid]
        self._cursor_scatter.setData(
            x=xs,
            y=ys,
            size=self._cursor_sizes,
            brush=self._cursor_brushes,
            pen=self._cursor_pens,
        )

    def _on_map_clicked(self, ev) -> None:
        if self._ref_xy is None or ev.button() != Qt.LeftButton:
            return
        scene_pos = ev.scenePos()
        if not self.plot.sceneBoundingRect().contains(scene_pos):
            return
        mp = self.plot.getPlotItem().vb.mapSceneToView(scene_pos)
        xg, rx, ry = self._ref_xy
        d2 = (rx - float(mp.x())) ** 2 + (ry - float(mp.y())) ** 2
        best_i = int(np.argmin(d2))
        x_hit = float(xg[best_i])
        self.update_cursor(x_hit)
        self.track_position_clicked.emit(x_hit)
