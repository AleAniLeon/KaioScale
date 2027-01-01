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
from src.ui.design_tokens import get_theme_manager, make_tabular_font, parse_color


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
        self.plot.setMinimumHeight(210)
        self.plot.setAttribute(Qt.WA_TranslucentBackground, True)
        self.plot.setAutoFillBackground(False)
        self.plot.setBackground(None)
        self.plot.setStyleSheet("background: transparent; border: none;")
        self.plot.setViewportUpdateMode(QGraphicsView.BoundingRectViewportUpdate)
        vp = self.plot.viewport()
        if vp is not None:
            vp.setAttribute(Qt.WA_TranslucentBackground, True)
            vp.setAutoFillBackground(False)
            vp.setStyleSheet("background: transparent; border: none;")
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
        self.plot.clear()
        self._ref_xy = None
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

        # Live synchronized cursor markers
        self._cursor_scatter = pg.ScatterPlotItem(pxMode=True)
        self.plot.addItem(self._cursor_scatter, ignoreBounds=True)
        self.update_cursor(float(xg[0]))
        self.plot.autoRange(padding=0.08)
        return True

    def update_cursor(self, x_val: float) -> None:
        if self._cmp is None or self._cursor_scatter is None or self._ref_xy is None:
            return
        pal = get_theme_manager().palette
        xg, rx, ry = self._ref_xy
        x_c = max(float(xg[0]), min(float(xg[-1]), float(x_val)))
        pts = []

        # Reference lap marker
        ref_x = float(np.interp(x_c, xg, rx))
        ref_y = float(np.interp(x_c, xg, ry))
        ref_col = self._lap_colors.get(self._cmp.ref_lap_number, pal.accent)
        pts.append({
            "pos": (ref_x, ref_y),
            "size": 13,
            "brush": pg.mkBrush(ref_col),
            "pen": pg.mkPen("#FFFFFF", width=2.2),
        })

        # Compared lap markers at the corresponding track distance / time
        for idx, (ln, tr) in enumerate(self._cmp.lap_traces.items()):
            if ln == self._cmp.ref_lap_number or not tr.has_gps or tr.x_m is None or tr.y_m is None:
                continue
            if self._cmp.axis_mode == "distance" and tr.lap_length_m > 1.0 and float(xg[-1]) > 1.0:
                s_q = x_c * (tr.lap_length_m / float(xg[-1]))
                cx = float(np.interp(s_q, tr.dist_m, tr.x_m))
                cy = float(np.interp(s_q, tr.dist_m, tr.y_m))
            else:
                cx = float(np.interp(min(x_c, float(tr.t_rel_s[-1])), tr.t_rel_s, tr.x_m))
                cy = float(np.interp(min(x_c, float(tr.t_rel_s[-1])), tr.t_rel_s, tr.y_m))
            col = self._lap_colors.get(ln) or pal.chart_series[idx % len(pal.chart_series)]
            pts.append({
                "pos": (cx, cy),
                "size": 10,
                "brush": pg.mkBrush(col),
                "pen": pg.mkPen("#FFFFFF", width=1.8),
            })

        self._cursor_scatter.setData(pts)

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
