"""
High-Performance Synchronized Multi-Channel & Delta-Time Telemetry Chart Panel (pyqtgraph).

Features:
  - Stacked or Overlaid channel visualization with linked X-axis zoom & pan (`setXLink`)
  - Dedicated Delta-Time (`Δt`) track plot with green (gain) / red (loss) area shading
  - Synchronized vertical cursor crosshair across ALL charts + external GPS map (`cursor_moved`)
  - Live point-value readout strip displaying exact interpolated values for every visible channel & lap
  - Toggleable interval selection (`LinearRegionItem`) with live Δs / Δt / speed statistics
  - Per-channel color customization and manual Y-scale bounds
  - Peak-preserving auto-downsampling (`autoDownsample=True`, `clipToView=True`) for smooth 60 fps
    even on long 100k+ sample recordings with many channels
"""
from __future__ import annotations

import math
import numpy as np
import pyqtgraph as pg

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QGraphicsView,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from src.telemetry.analysis import LapComparisonResult
from src.telemetry.models import TelemetrySession, format_delta_time
from src.ui.design_tokens import get_theme_manager, make_tabular_font, parse_color

pg.setConfigOptions(antialias=True, useOpenGL=False)

_LAP_LINE_STYLES = (Qt.SolidLine, Qt.DashLine, Qt.DotLine, Qt.DashDotLine)
_DEFAULT_LAP_COLORS = ("#2D7869", "#D96B27", "#3A7BD5", "#A855F7", "#E11D48", "#0EA5E9")


def _compact_axis_label(name: str, unit: str = "") -> str:
    """Short, never-clipped left Y-axis label with unit."""
    clean = (name or "").strip()
    max_n = 11 if unit else 15
    if len(clean) > max_n:
        clean = clean[: max_n - 1].rstrip() + "…"
    return f"{clean} ({unit})" if unit else clean


def _style_tel_plot(pw: pg.PlotWidget, ylabel: str = "", xlabel: str = "", show_x_axis: bool = True):
    pal = get_theme_manager().palette
    pw.setAttribute(Qt.WA_TranslucentBackground, True)
    pw.setAutoFillBackground(False)
    pw.setBackground(None)
    pw.setStyleSheet("background: transparent; border: none;")
    pw.setOptimizationFlags(
        QGraphicsView.DontSavePainterState | QGraphicsView.DontAdjustForAntialiasing
    )
    pw.setViewportUpdateMode(QGraphicsView.MinimalViewportUpdate)
    vp = pw.viewport()
    if vp is not None:
        vp.setAttribute(Qt.WA_TranslucentBackground, True)
        vp.setAutoFillBackground(False)
        vp.setStyleSheet("background: transparent; border: none;")
    pw.showGrid(x=True, y=True, alpha=0.16 if not pal.is_dark else 0.22)
    pi = pw.getPlotItem()
    pi.setMenuEnabled(False)
    pi.showAxis("top", False)
    pi.showAxis("right", False)
    pi.showAxis("bottom", show_x_axis)
    grid_col = parse_color(pal.chart_grid)
    grid_col.setAlpha(120)
    for ax_name in ("bottom", "left"):
        ax = pi.getAxis(ax_name)
        ax.enableAutoSIPrefix(False)
        ax.setPen(pg.mkPen(grid_col, width=1.0))
        ax.setTextPen(pg.mkPen(pal.chart_axis))
        ax.setTickFont(make_tabular_font(8))
        if ax_name == "left":
            ax.setWidth(66)
    if ylabel:
        pi.setLabel("left", ylabel, color=pal.text_secondary, **{"font-size": "9pt"})
    if xlabel and show_x_axis:
        pi.setLabel("bottom", xlabel, color=pal.text_muted, **{"font-size": "9pt"})
    pw.setMouseEnabled(x=True, y=True)
    return pi


class TelemetryChartsPanel(QWidget):
    """Synchronized multi-plot telemetry workspace supporting stacked & overlay modes."""

    cursor_moved = Signal(float)            # Current X value (distance m or time s)
    range_selected = Signal(float, float)   # Selected interval (x0, x1)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(0, 0, 0, 0)
        self._root.setSpacing(6)

        self.lbl_readout = QLabel("Passa il cursore sui grafici per leggere i valori puntuali di tutti i canali.")
        self.lbl_readout.setWordWrap(True)
        self.lbl_readout.setFont(make_tabular_font(9, QFont.DemiBold))
        self.lbl_readout.setMinimumHeight(26)
        self._root.addWidget(self.lbl_readout)

        self._plots_host = QWidget()
        self._plots_host.setAttribute(Qt.WA_TranslucentBackground, True)
        self._plots_lay = QVBoxLayout(self._plots_host)
        self._plots_lay.setContentsMargins(0, 0, 0, 0)
        self._plots_lay.setSpacing(4)
        self._root.addWidget(self._plots_host, 1)

        self._plots: list[pg.PlotWidget] = []
        self._vlines: list[pg.InfiniteLine] = []
        self._regions: list[pg.LinearRegionItem] = []
        self._mouse_cbs: list[tuple[pg.PlotWidget, object]] = []

        self._session: TelemetrySession | None = None
        self._cmp: LapComparisonResult | None = None
        self._visible_channels: list[str] = []
        self._overlay_mode: bool = False
        self._range_mode: bool = False
        self._channel_colors: dict[str, str] = {}
        self._channel_yranges: dict[str, tuple[float, float]] = {}
        self._lap_colors: dict[int, str] = {}
        self._cursor_x: float | None = None
        self._syncing_region = False

        self._apply_readout_style()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _apply_readout_style(self):
        pal = get_theme_manager().palette
        bg = "rgba(255, 255, 255, 0.42)" if not pal.is_dark else "rgba(255, 255, 255, 0.06)"
        self.lbl_readout.setStyleSheet(
            f"QLabel {{ background-color: {bg}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.border_subtle}; border-radius: 10px; padding: 4px 10px; }}"
        )

    def _on_theme_changed(self, _p=None):
        self._apply_readout_style()
        if self._session is not None and self._cmp is not None:
            self.render_comparison(
                self._session,
                self._cmp,
                self._visible_channels,
                overlay_mode=self._overlay_mode,
                channel_colors=self._channel_colors,
                channel_yranges=self._channel_yranges,
            )

    def _clear_plots(self):
        for pw, cb in self._mouse_cbs:
            try:
                pw.scene().sigMouseMoved.disconnect(cb)
            except Exception:
                pass
        self._mouse_cbs.clear()
        self._vlines.clear()
        self._regions.clear()
        for pw in self._plots:
            try:
                pw.clear()
                pw.close()
            except Exception:
                pass
            pw.setParent(None)
            pw.deleteLater()
        self._plots.clear()
        while self._plots_lay.count():
            it = self._plots_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def lap_color(self, lap_number: int, idx: int = 0) -> str:
        if lap_number in self._lap_colors:
            return self._lap_colors[lap_number]
        pal = get_theme_manager().palette
        palette = tuple(pal.chart_series) if len(pal.chart_series) >= 4 else _DEFAULT_LAP_COLORS
        col = palette[idx % len(palette)]
        self._lap_colors[lap_number] = col
        return col

    def set_range_mode(self, enabled: bool) -> None:
        self._range_mode = bool(enabled)
        for reg in self._regions:
            reg.setVisible(self._range_mode)
        if not self._range_mode and self._cursor_x is not None:
            self._update_readout(self._cursor_x)
        elif self._range_mode and self._regions:
            r0, r1 = self._regions[0].getRegion()
            self._update_range_readout(float(r0), float(r1))

    def reset_zoom(self) -> None:
        for pw in self._plots:
            pw.getPlotItem().enableAutoRange()
        if self._cmp is not None and len(self._cmp.x_grid) >= 2 and self._plots:
            self._plots[0].setXRange(float(self._cmp.x_grid[0]), float(self._cmp.x_grid[-1]), padding=0.01)

    def set_cursor_x(self, x_val: float, emit_signal: bool = False) -> None:
        """Externally position the synchronized vertical cursor across all plots (e.g. from GPS map click)."""
        if self._cmp is None or len(self._cmp.x_grid) < 2:
            return
        x_clamped = max(float(self._cmp.x_grid[0]), min(float(self._cmp.x_grid[-1]), float(x_val)))
        self._cursor_x = x_clamped
        for vl in self._vlines:
            vl.setPos(x_clamped)
            vl.setVisible(True)
        self._update_readout(x_clamped)
        if emit_signal:
            self.cursor_moved.emit(x_clamped)

    def render_comparison(
        self,
        session: TelemetrySession,
        cmp_res: LapComparisonResult,
        visible_channels: list[str],
        *,
        overlay_mode: bool = False,
        channel_colors: dict[str, str] | None = None,
        channel_yranges: dict[str, tuple[float, float]] | None = None,
    ) -> None:
        self._session = session
        self._cmp = cmp_res
        self._visible_channels = [c for c in visible_channels if c in cmp_res.channel_curves]
        self._overlay_mode = bool(overlay_mode)
        self._channel_colors = dict(channel_colors or {})
        self._channel_yranges = dict(channel_yranges or {})
        self._clear_plots()

        pal = get_theme_manager().palette
        x_grid = cmp_res.x_grid
        lap_nums = list(cmp_res.lap_traces.keys())
        self._lap_colors.clear()
        for i, ln in enumerate(lap_nums):
            self.lap_color(ln, i)

        if not self._visible_channels and len(lap_nums) <= 1:
            lbl = QLabel("Seleziona almeno un canale dall'elenco a sinistra per visualizzare i grafici.")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setObjectName("MutedText")
            self._plots_lay.addWidget(lbl, 1)
            self.lbl_readout.setText("Nessun canale attivo selezionato.")
            return

        x_lo, x_hi = float(x_grid[0]), float(x_grid[-1])
        show_delta = len(lap_nums) >= 2

        # Build list of plot specifications: ("delta", None) + channels (stacked or overlaid)
        plot_specs: list[tuple[str, list[str]]] = []
        if show_delta:
            plot_specs.append(("delta", []))
        if self._overlay_mode and self._visible_channels:
            plot_specs.append(("overlay", list(self._visible_channels)))
        else:
            for ch_nm in self._visible_channels:
                plot_specs.append(("channel", [ch_nm]))

        master_pw: pg.PlotWidget | None = None
        for p_idx, (kind, ch_list) in enumerate(plot_specs):
            is_last = p_idx == (len(plot_specs) - 1)
            pw = pg.PlotWidget()
            pw.setMinimumHeight(112 if kind == "delta" else (240 if kind == "overlay" else 145))

            if kind == "delta":
                ylabel = "Δt (s)"
            elif kind == "overlay":
                ylabel = "Sovrapposti"
            else:
                ch_obj = session.channels.get(ch_list[0])
                ylabel = _compact_axis_label(ch_list[0], ch_obj.unit if ch_obj else "")

            pi = _style_tel_plot(pw, ylabel=ylabel, xlabel=cmp_res.x_label if is_last else "", show_x_axis=is_last)
            if master_pw is None:
                master_pw = pw
            else:
                pw.setXLink(master_pw)

            # Vertical sector boundary guides
            for bx in cmp_res.sector_bounds_x[1:-1]:
                sline = pg.InfiniteLine(
                    pos=bx,
                    angle=90,
                    movable=False,
                    pen=pg.mkPen(pal.chart_grid, width=1.0, style=Qt.DotLine),
                )
                pw.addItem(sline, ignoreBounds=True)

            leg_bg = QColor(255, 255, 255, 175) if not pal.is_dark else QColor(20, 26, 36, 175)
            leg_bd = parse_color(pal.border_subtle)
            pw.addLegend(
                offset=(10, 4),
                labelTextColor=pal.text_primary,
                brush=pg.mkBrush(leg_bg),
                pen=pg.mkPen(leg_bd, width=0.8),
                verSpacing=-4,
            )

            if kind == "delta":
                pw.addItem(pg.InfiniteLine(pos=0.0, angle=0, pen=pg.mkPen(pal.text_muted, width=1.1, style=Qt.DashLine)))
                for li, ln in enumerate(lap_nums):
                    if ln == cmp_res.ref_lap_number:
                        continue
                    dt_arr = cmp_res.delta_t_by_lap[ln]
                    col = self.lap_color(ln, li)
                    lp_lbl = cmp_res.lap_traces[ln].lap.label
                    curve = pw.plot(
                        x_grid,
                        dt_arr,
                        pen=pg.mkPen(col, width=2.2),
                        name=f"{lp_lbl} vs G{cmp_res.ref_lap_number} ({dt_arr[-1]:+.3f}s)",
                    )
                    curve.setClipToView(True)
                    curve.setDownsampling(auto=True, method="peak")
                    if li == 1:
                        # Subtle green (faster < 0) / red (slower > 0) shading on primary comparison lap
                        pos_y = np.maximum(dt_arr, 0.0)
                        neg_y = np.minimum(dt_arr, 0.0)
                        c_err = parse_color(pal.error)
                        c_ok = parse_color(pal.success)
                        pw.plot(x_grid, pos_y, pen=pg.mkPen(None), fillLevel=0.0, brush=QColor(c_err.red(), c_err.green(), c_err.blue(), 34))
                        pw.plot(x_grid, neg_y, pen=pg.mkPen(None), fillLevel=0.0, brush=QColor(c_ok.red(), c_ok.green(), c_ok.blue(), 34))

            elif kind == "overlay":
                for ci, ch_nm in enumerate(ch_list):
                    ch_obj = session.channels[ch_nm]
                    base_col = self._channel_colors.get(ch_nm) or pal.chart_series[ci % len(pal.chart_series)]
                    for li, ln in enumerate(lap_nums):
                        ys = cmp_res.channel_curves[ch_nm][ln]
                        st = _LAP_LINE_STYLES[li % len(_LAP_LINE_STYLES)]
                        pen = pg.mkPen(base_col, width=2.2 if li == 0 else 1.8, style=st)
                        u = f" [{ch_obj.unit}]" if ch_obj.unit else ""
                        curve = pw.plot(x_grid, ys, pen=pen, name=f"{ch_nm}{u} · G{ln}")
                        curve.setClipToView(True)
                        curve.setDownsampling(auto=True, method="peak")

            else:
                ch_nm = ch_list[0]
                ch_obj = session.channels[ch_nm]
                custom_col = self._channel_colors.get(ch_nm)
                for li, ln in enumerate(lap_nums):
                    ys = cmp_res.channel_curves[ch_nm][ln]
                    if len(lap_nums) == 1 and custom_col:
                        col = custom_col
                    elif li == 0 and custom_col:
                        col = custom_col
                    else:
                        col = self.lap_color(ln, li)
                    lp_lbl = cmp_res.lap_traces[ln].lap.label
                    pen = pg.mkPen(col, width=2.4 if li == 0 else 2.0, style=Qt.SolidLine if li < 2 else Qt.DashLine)
                    curve = pw.plot(x_grid, ys, pen=pen, name=f"{lp_lbl}")
                    curve.setClipToView(True)
                    curve.setDownsampling(auto=True, method="peak")
                if ch_nm in self._channel_yranges:
                    y0, y1 = self._channel_yranges[ch_nm]
                    if y1 > y0:
                        pw.setYRange(y0, y1, padding=0.02)

            # Synchronized vertical cursor line
            vline = pg.InfiniteLine(
                angle=90,
                movable=False,
                pen=pg.mkPen(pal.accent, width=1.4, style=Qt.DashLine),
            )
            vline.setVisible(False)
            pw.addItem(vline, ignoreBounds=True)
            self._vlines.append(vline)

            # Synchronized interval selection region
            c_acc = parse_color(pal.accent)
            reg = pg.LinearRegionItem(
                values=(x_lo + 0.15 * (x_hi - x_lo), x_lo + 0.35 * (x_hi - x_lo)),
                brush=pg.mkBrush(QColor(c_acc.red(), c_acc.green(), c_acc.blue(), 36)),
                pen=pg.mkPen(pal.accent, width=1.2),
            )
            reg.setBounds((x_lo, x_hi))
            reg.setVisible(self._range_mode)
            reg.sigRegionChanged.connect(lambda r=reg: self._on_region_changed(r))
            pw.addItem(reg, ignoreBounds=True)
            self._regions.append(reg)

            def _make_cb(plot_w):
                def _on_move(scene_pos):
                    if plot_w.sceneBoundingRect().contains(scene_pos):
                        mp = plot_w.getPlotItem().vb.mapSceneToView(scene_pos)
                        self.set_cursor_x(float(mp.x()), emit_signal=True)
                return _on_move

            cb = _make_cb(pw)
            pw.scene().sigMouseMoved.connect(cb)
            self._mouse_cbs.append((pw, cb))
            self._plots.append(pw)
            self._plots_lay.addWidget(pw, 1 if kind == "delta" else 2)

        if master_pw is not None:
            master_pw.setXRange(x_lo, x_hi, padding=0.01)

        if self._cursor_x is not None and x_lo <= self._cursor_x <= x_hi:
            self.set_cursor_x(self._cursor_x, emit_signal=False)
        else:
            mid_x = 0.5 * (x_lo + x_hi)
            self._update_readout(mid_x)

    def _on_region_changed(self, source_reg: pg.LinearRegionItem):
        if self._syncing_region:
            return
        self._syncing_region = True
        try:
            r0, r1 = source_reg.getRegion()
            for reg in self._regions:
                if reg is not source_reg:
                    reg.setRegion((r0, r1))
            self._update_range_readout(float(r0), float(r1))
            self.range_selected.emit(float(r0), float(r1))
        finally:
            self._syncing_region = False

    def _update_range_readout(self, x0: float, x1: float):
        if self._cmp is None or self._session is None:
            return
        lo, hi = (x0, x1) if x0 <= x1 else (x1, x0)
        xg = self._cmp.x_grid
        parts = [f"Intervallo: {lo:.1f} → {hi:.1f} {self._cmp.x_unit} (Δ={hi - lo:.1f} {self._cmp.x_unit})"]
        for ln, dt_arr in self._cmp.delta_t_by_lap.items():
            if ln == self._cmp.ref_lap_number:
                continue
            d0 = float(np.interp(lo, xg, dt_arr))
            d1 = float(np.interp(hi, xg, dt_arr))
            parts.append(f"Δt G{ln}: {format_delta_time(d1 - d0)}")
        m = (xg >= lo) & (xg <= hi)
        if bool(np.any(m)):
            for ch_nm in self._visible_channels[:3]:
                ch_obj = self._session.channels.get(ch_nm)
                ref_vals = self._cmp.channel_curves[ch_nm][self._cmp.ref_lap_number][m]
                fin = ref_vals[np.isfinite(ref_vals)]
                if len(fin) > 0:
                    u = ch_obj.unit if ch_obj else ""
                    parts.append(f"{ch_nm} (G{self._cmp.ref_lap_number}): med {np.mean(fin):.1f} / max {np.max(fin):.1f} {u}")
        self.lbl_readout.setText("   •   ".join(parts))

    def _update_readout(self, x_val: float):
        if self._cmp is None or self._session is None:
            return
        xg = self._cmp.x_grid
        parts = [f"Cursore: {x_val:.1f} {self._cmp.x_unit}"]
        lap_nums = list(self._cmp.lap_traces.keys())
        for ln in lap_nums:
            if ln != self._cmp.ref_lap_number and ln in self._cmp.delta_t_by_lap:
                dv = float(np.interp(x_val, xg, self._cmp.delta_t_by_lap[ln]))
                parts.append(f"Δt G{ln}: {format_delta_time(dv)}")
        for ch_nm in self._visible_channels[:6]:
            ch_obj = self._session.channels.get(ch_nm)
            u = f" {ch_obj.unit}" if (ch_obj and ch_obj.unit) else ""
            dp = ch_obj.dec_pts if ch_obj else 1
            vals_txt = []
            for ln in lap_nums[:3]:
                arr = self._cmp.channel_curves[ch_nm][ln]
                v = float(np.interp(x_val, xg, np.nan_to_num(arr, nan=math.nan)))
                if math.isfinite(v):
                    vals_txt.append(f"G{ln}:{v:.{dp}f}")
            if vals_txt:
                parts.append(f"{ch_nm}: {' / '.join(vals_txt)}{u}")
        self.lbl_readout.setText("   •   ".join(parts))
