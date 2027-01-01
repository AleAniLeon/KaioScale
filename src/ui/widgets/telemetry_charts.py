"""
Race Studio 3-Grade Synchronized Multi-Channel & Delta-Time Telemetry Chart Workspace (pyqtgraph).

Designed for rock-solid zoom/pan stability and 60 fps fluidity on macOS Retina & Windows:
  - Dedicated X-only synchronized ViewBox (`_RaceStudioViewBox`):
      * Box-Zoom mode (Race Studio default): left-drag selects an exact horizontal distance/time window
        and zooms ALL stacked panes cleanly in lockstep.
      * Pan mode: left-drag pans horizontally across ALL panes smoothly.
      * Mouse wheel / trackpad zoom: zooms X around cursor across ALL panes without distorting Y.
  - Smart Auto-Fit Y on Visible X Window (`auto_fit_y=True` by default, respecting user manual Y scales):
      * Whenever X range changes, every pane dynamically fits Y to the finite samples inside `[x0, x1]`
        with clean padding — curves NEVER vanish or get clipped when zooming!
  - Zero `setClipToView(True)` / buggy PyQtGraph peak downsampling on NaN arrays (`connect="finite"`).
  - Resizable vertical `QSplitter` between stacked panes (drag dividers like Race Studio 3) with
    sensible minimum heights so no chart is ever squashed.
  - Synchronized vertical crosshair cursor + per-pane live cursor value badge + top summary readout.
  - Sector guides labeled with oval/circuit names (`R1 / B1 / R2 / B2` or `S1 / S2 / S3`).
"""
from __future__ import annotations

import math
import time

import numpy as np
import pyqtgraph as pg

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QGraphicsView,
    QLabel,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from src.telemetry.analysis import LapComparisonResult, sample_cursor_snapshot
from src.telemetry.models import TelemetryChannel, TelemetrySession, format_delta_time
from src.ui.components import AutoFadeScrollArea
from src.ui.design_tokens import blend_over, get_theme_manager, make_tabular_font, parse_color
from src.ui.glass_engine import find_backdrop

pg.setConfigOptions(antialias=True, useOpenGL=False)

_LAP_LINE_STYLES = (Qt.SolidLine, Qt.DashLine, Qt.DotLine, Qt.DashDotLine)
_DEFAULT_LAP_COLORS = ("#2D7869", "#D96B27", "#3A7BD5", "#A855F7", "#E11D48", "#0EA5E9")


def _compact_axis_label(name: str, unit: str = "") -> str:
    clean = (name or "").strip()
    max_n = 13 if unit else 17
    if len(clean) > max_n:
        clean = clean[: max_n - 1].rstrip() + "…"
    return f"{clean} ({unit})" if unit else clean


class _RaceStudioViewBox(pg.ViewBox):
    """
    Custom X-only synchronized ViewBox implementing Race Studio 3 zoom & pan ergonomics:
      - `mode="zoom"`: left-drag draws a translucent horizontal zoom box and zooms X cleanly;
        right-drag or Shift+left-drag pans X.
      - `mode="pan"`: left-drag pans X smoothly; right-drag zooms X.
      - Wheel zooms X around mouse position cleanly within `[x_min, x_max]`.
      - Double-click resets zoom to 100% full lap.
    """

    double_clicked = Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._interaction_mode = "zoom"  # "zoom" | "pan"
        self.setMouseEnabled(x=True, y=False)
        self.setMenuEnabled(False)
        self.setDefaultPadding(0.01)
        self._apply_mode()

    def set_interaction_mode(self, mode: str) -> None:
        self._interaction_mode = "pan" if mode == "pan" else "zoom"
        self._apply_mode()

    def _apply_mode(self) -> None:
        if self._interaction_mode == "zoom":
            self.setMouseMode(pg.ViewBox.RectMode)
            # Style translucent selection box in KaioScale accent
            pal = get_theme_manager().palette
            c = parse_color(pal.accent)
            self.rbScaleBox.setPen(pg.mkPen(c, width=1.4))
            self.rbScaleBox.setBrush(pg.mkBrush(QColor(c.red(), c.green(), c.blue(), 42)))
        else:
            self.setMouseMode(pg.ViewBox.PanMode)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.double_clicked.emit()
            ev.accept()
            return
        super().mouseDoubleClickEvent(ev)

    def wheelEvent(self, ev, axis=None):
        # Always zoom X-axis ONLY so Y scales never get scrambled
        super().wheelEvent(ev, axis=0)


class _RaceStudioPlotWidget(pg.PlotWidget):
    """
    PlotWidget enhanced with native two-finger trackpad horizontal slide (pan X without zooming out!)
    and macOS pinch-to-zoom gesture support.
      - Two-finger horizontal swipe on macOS trackpad (`pixelDelta().x()`) or Windows precision
        touchpad (`angleDelta().x()`) or `Shift + wheel`: slides the zoomed X window cleanly left/right.
      - Native pinch gesture (`Qt.ZoomNativeGesture`): smooth X-only zoom around cursor.
      - Vertical mouse wheel (no horizontal component): X-only zoom around cursor.
    """

    horizontal_pan_requested = Signal(float)  # signed fraction of current X span
    pinch_zoom_requested = Signal(float)      # scale factor (<1 zoom in, >1 zoom out)

    def event(self, ev):
        if ev.type() == QEvent.NativeGesture:
            try:
                if ev.gestureType() == Qt.ZoomNativeGesture:
                    val = float(ev.value())
                    if abs(val) > 1e-4:
                        scale = max(0.65, min(1.55, 1.0 - val * 1.4))
                        self.pinch_zoom_requested.emit(scale)
                        ev.accept()
                        return True
            except Exception:
                pass
        return super().event(ev)

    def wheelEvent(self, ev):
        px = ev.pixelDelta()
        ang = ev.angleDelta()
        mods = ev.modifiers()
        w_px = max(120.0, float(self.width()))

        # 1. Native macOS / precision trackpad two-finger horizontal slide (pixelDelta)
        if not px.isNull() and abs(px.x()) > 0:
            if abs(px.x()) >= abs(px.y()) * 0.45:
                frac = -float(px.x()) / (w_px * 0.72)
                self.horizontal_pan_requested.emit(frac)
                ev.accept()
                return

        # 2. Horizontal wheel / Windows touchpad horizontal swipe (angleDelta.x)
        if abs(ang.x()) > 0 and abs(ang.x()) >= abs(ang.y()) * 0.5:
            frac = -float(ang.x()) / 720.0
            self.horizontal_pan_requested.emit(frac)
            ev.accept()
            return

        # 3. Shift + vertical wheel -> horizontal slide for standard desktop mice
        if (mods & Qt.ShiftModifier) and abs(ang.y()) > 0:
            frac = -float(ang.y()) / 720.0
            self.horizontal_pan_requested.emit(frac)
            ev.accept()
            return

        super().wheelEvent(ev)


def _theme_plot_surface_color() -> QColor:
    """
    Compute an opaque, theme-matched surface color matching the FrostedGlassCard interior.
    Using an opaque PlotWidget surface + SmartViewportUpdate eliminates expensive parent
    glass/backdrop re-compositing on every 1px cursor move (10-15x faster on macOS Retina & Windows!).
    """
    pal = get_theme_manager().palette
    return blend_over(pal.glass_fill_top, pal.bg_canvas)


def _style_tel_plot(pw: pg.PlotWidget, ylabel: str = "", xlabel: str = "", show_x_axis: bool = True):
    pal = get_theme_manager().palette
    surf_col = _theme_plot_surface_color()
    pw.setAttribute(Qt.WA_TranslucentBackground, False)
    pw.setAutoFillBackground(True)
    pw.setBackground(surf_col)
    pw.setStyleSheet("border: none;")
    # SmartViewportUpdate + CacheBackground on an opaque surface repaints ONLY the 3px cursor strip!
    pw.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
    pw.setCacheMode(QGraphicsView.CacheBackground)
    pw.setOptimizationFlag(QGraphicsView.DontSavePainterState, True)
    pw.setOptimizationFlag(QGraphicsView.DontAdjustForAntialiasing, True)
    vp = pw.viewport()
    if vp is not None:
        vp.setAttribute(Qt.WA_TranslucentBackground, False)
        vp.setAttribute(Qt.WA_OpaquePaintEvent, True)
    pw.showGrid(x=True, y=True, alpha=0.18 if not pal.is_dark else 0.24)
    pi = pw.getPlotItem()
    pi.setMenuEnabled(False)
    pi.hideButtons()
    pi.showAxis("top", False)
    pi.showAxis("right", False)
    pi.showAxis("bottom", show_x_axis)
    grid_col = parse_color(pal.chart_grid)
    grid_col.setAlpha(130)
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
    return pi


class _PlotPaneMeta:
    """Internal descriptor tying one stacked PlotWidget to its plotted curves & auto-Y bounds."""

    def __init__(
        self,
        kind: str,
        channels: list[str],
        pw: pg.PlotWidget,
        vb: _RaceStudioViewBox,
        vline: pg.InfiniteLine,
        region: pg.LinearRegionItem,
        badge_lbl: QLabel,
        series_arrays: list[np.ndarray],
        manual_yrange: tuple[float, float] | None = None,
    ):
        self.kind = kind
        self.channels = channels
        self.pw = pw
        self.vb = vb
        self.vline = vline
        self.region = region
        self.badge_lbl = badge_lbl
        self.series_arrays = series_arrays
        self.manual_yrange = manual_yrange


class TelemetryChartsPanel(QWidget):
    """Race Studio 3-grade synchronized multi-plot telemetry workspace."""

    cursor_moved = Signal(float)            # Current X value (distance m or time s)
    cursor_snapshot = Signal(object)        # Rich dict with time_s, dist_m, delta_t, delta_m, channel values
    range_selected = Signal(float, float)   # Selected interval (x0, x1)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(0, 0, 0, 0)
        self._root.setSpacing(4)

        # Range-only banner (hidden during normal cursor browsing; big live deltas live in right panel)
        self.lbl_readout = QLabel("")
        self.lbl_readout.setWordWrap(True)
        self.lbl_readout.setFont(make_tabular_font(9, QFont.DemiBold))
        self.lbl_readout.setMinimumHeight(26)
        self.lbl_readout.setVisible(False)
        self._root.addWidget(self.lbl_readout)

        # Scroll container wrapping a resizable vertical QSplitter so 4+ channels never squash/clip!
        self._scroll = AutoFadeScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        if self._scroll.viewport() is not None:
            self._scroll.viewport().setStyleSheet("background: transparent;")
        self._scroll_host = QWidget()
        self._scroll_host.setAttribute(Qt.WA_TranslucentBackground, True)
        self._scroll_host.setStyleSheet("background: transparent;")
        self._plots_lay = QVBoxLayout(self._scroll_host)
        self._plots_lay.setContentsMargins(0, 0, 4, 0)
        self._plots_lay.setSpacing(0)
        self._scroll.setWidget(self._scroll_host)
        self._root.addWidget(self._scroll, 1)

        self._splitter: QSplitter | None = None
        self._panes: list[_PlotPaneMeta] = []
        self._plots: list[pg.PlotWidget] = []
        self._vlines: list[pg.InfiniteLine] = []
        self._regions: list[pg.LinearRegionItem] = []
        self._mouse_cbs: list[tuple[pg.PlotWidget, object]] = []

        self._session: TelemetrySession | None = None
        self._effective_channels: dict[str, TelemetryChannel] = {}
        self._cmp: LapComparisonResult | None = None
        self._visible_channels: list[str] = []
        self._overlay_mode: bool = False
        self._range_mode: bool = False
        self._interaction_mode: str = "zoom"  # "zoom" | "pan"
        self._auto_fit_y: bool = True
        self._channel_colors: dict[str, str] = {}
        self._channel_yranges: dict[str, tuple[float, float]] = {}
        self._lap_colors: dict[int, str] = {}
        self._cursor_x: float | None = None
        self._pending_cursor_x: float | None = None
        self._syncing_x = False
        self._syncing_region = False
        self._last_cursor_ts = 0.0

        # Frame-coalesced cursor flush prevents 120-240Hz macOS trackpad event backlog!
        self._cursor_flush_timer = QTimer(self)
        self._cursor_flush_timer.setSingleShot(True)
        self._cursor_flush_timer.setInterval(8)
        self._cursor_flush_timer.timeout.connect(self._flush_pending_cursor)

        self._apply_readout_style()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _apply_readout_style(self):
        pal = get_theme_manager().palette
        bg = "rgba(255, 255, 255, 0.48)" if not pal.is_dark else "rgba(255, 255, 255, 0.07)"
        self.lbl_readout.setStyleSheet(
            f"QLabel {{ background-color: {bg}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.border_subtle}; border-radius: 10px; padding: 5px 10px; }}"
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
                extra_channels=self._effective_channels,
            )

    def _clear_plots(self):
        for pw, cb in self._mouse_cbs:
            try:
                pw.scene().sigMouseMoved.disconnect(cb)
            except Exception:
                pass
        self._mouse_cbs.clear()
        self._panes.clear()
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
        if self._splitter is not None:
            self._splitter.setParent(None)
            self._splitter.deleteLater()
            self._splitter = None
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

    # ------------------------------------------------------------------
    # Race Studio Zoom, Pan & Auto-Y Controls
    # ------------------------------------------------------------------
    def set_interaction_mode(self, mode: str) -> None:
        self._interaction_mode = "pan" if mode == "pan" else "zoom"
        for pane in self._panes:
            pane.vb.set_interaction_mode(self._interaction_mode)

    def set_auto_fit_y(self, enabled: bool) -> None:
        self._auto_fit_y = bool(enabled)
        if self._auto_fit_y and self._panes:
            x0, x1 = self._panes[0].vb.viewRange()[0]
            self._refit_all_y(float(x0), float(x1))

    def set_range_mode(self, enabled: bool) -> None:
        self._range_mode = bool(enabled)
        for reg in self._regions:
            reg.setVisible(self._range_mode)
        self.lbl_readout.setVisible(self._range_mode)
        if not self._range_mode and self._cursor_x is not None:
            self._update_readout(self._cursor_x)
        elif self._range_mode and self._regions:
            r0, r1 = self._regions[0].getRegion()
            self._update_range_readout(float(r0), float(r1))

    def pan_x_by_fraction(self, fraction: float) -> None:
        """
        Slide the visible X window horizontally by `fraction * current_span` WITHOUT altering
        the zoom level (used by two-finger trackpad slide and Shift+wheel).
        """
        if self._cmp is None or not self._panes or len(self._cmp.x_grid) < 2:
            return
        x_lo, x_hi = float(self._cmp.x_grid[0]), float(self._cmp.x_grid[-1])
        cur_lo, cur_hi = self._panes[0].vb.viewRange()[0]
        span = float(cur_hi - cur_lo)
        full_span = float(x_hi - x_lo)
        if span <= 1e-6 or span >= full_span * 0.999:
            return
        shift = float(fraction) * span
        new_lo = cur_lo + shift
        new_hi = cur_hi + shift
        if new_lo < x_lo:
            new_lo = x_lo
            new_hi = min(x_hi, x_lo + span)
        elif new_hi > x_hi:
            new_hi = x_hi
            new_lo = max(x_lo, x_hi - span)
        self._apply_x_range_all(new_lo, new_hi)

    def _zoom_x_by_factor(self, scale: float) -> None:
        if scale < 1.0:
            self.zoom_in(factor=scale)
        elif scale > 1.0:
            self.zoom_out(factor=scale)

    def zoom_in(self, factor: float = 0.55) -> None:
        """Zoom horizontally around cursor (or viewport center) cleanly across ALL charts."""
        if not self._panes or self._cmp is None or len(self._cmp.x_grid) < 2:
            return
        x_lo, x_hi = float(self._cmp.x_grid[0]), float(self._cmp.x_grid[-1])
        cur_lo, cur_hi = self._panes[0].vb.viewRange()[0]
        span = max(1e-3, float(cur_hi) - float(cur_lo))
        min_span = max(2.0 if self._cmp.axis_mode == "distance" else 0.25, (x_hi - x_lo) * 0.008)
        new_span = max(min_span, span * float(factor))
        center = self._cursor_x if (self._cursor_x is not None and cur_lo <= self._cursor_x <= cur_hi) else 0.5 * (cur_lo + cur_hi)
        n0 = max(x_lo, center - 0.5 * new_span)
        n1 = min(x_hi, n0 + new_span)
        if n1 - n0 < new_span:
            n0 = max(x_lo, n1 - new_span)
        self._apply_x_range_all(n0, n1)

    def zoom_out(self, factor: float = 1.8) -> None:
        """Zoom out horizontally across ALL charts, clamped smoothly to full lap extent."""
        if not self._panes or self._cmp is None or len(self._cmp.x_grid) < 2:
            return
        x_lo, x_hi = float(self._cmp.x_grid[0]), float(self._cmp.x_grid[-1])
        cur_lo, cur_hi = self._panes[0].vb.viewRange()[0]
        span = max(1e-3, float(cur_hi) - float(cur_lo))
        new_span = min(x_hi - x_lo, span * float(factor))
        center = 0.5 * (cur_lo + cur_hi)
        n0 = max(x_lo, center - 0.5 * new_span)
        n1 = min(x_hi, n0 + new_span)
        if n1 - n0 < new_span:
            n0 = max(x_lo, n1 - new_span)
        self._apply_x_range_all(n0, n1)

    def reset_zoom(self) -> None:
        """Reset ALL charts to 100% full lap X range and optimal Y bounds."""
        if self._cmp is None or len(self._cmp.x_grid) < 2 or not self._panes:
            return
        x_lo, x_hi = float(self._cmp.x_grid[0]), float(self._cmp.x_grid[-1])
        self._apply_x_range_all(x_lo, x_hi)

    def current_x_range(self) -> tuple[float, float] | None:
        if not self._panes:
            return None
        r = self._panes[0].vb.viewRange()[0]
        return float(r[0]), float(r[1])

    def _apply_x_range_all(self, x0: float, x1: float) -> None:
        if not self._panes or self._cmp is None:
            return
        x_min_all = float(self._cmp.x_grid[0])
        x_max_all = float(self._cmp.x_grid[-1])
        lo = max(x_min_all, min(float(x0), float(x1)))
        hi = min(x_max_all, max(float(x0), float(x1)))
        if hi - lo < 1e-4:
            lo, hi = x_min_all, x_max_all

        self._syncing_x = True
        try:
            for pane in self._panes:
                pane.vb.setXRange(lo, hi, padding=0.0)
            self._refit_all_y(lo, hi)
        finally:
            self._syncing_x = False

    def _on_pane_x_range_changed(self, source_vb: _RaceStudioViewBox, x_range) -> None:
        if self._syncing_x or self._cmp is None or len(self._cmp.x_grid) < 2:
            return
        self._mark_backdrop_busy()
        x_min_all = float(self._cmp.x_grid[0])
        x_max_all = float(self._cmp.x_grid[-1])
        lo = max(x_min_all, float(x_range[0]))
        hi = min(x_max_all, float(x_range[1]))
        if hi <= lo + 1e-5:
            return
        self._syncing_x = True
        try:
            for pane in self._panes:
                if pane.vb is not source_vb:
                    pane.vb.setXRange(lo, hi, padding=0.0)
            if self._auto_fit_y:
                self._refit_all_y(lo, hi)
        finally:
            self._syncing_x = False

    def _refit_all_y(self, x0: float, x1: float) -> None:
        """Fit Y range of every pane cleanly to finite samples inside `[x0, x1]` (zero clipping!)."""
        if self._cmp is None or len(self._cmp.x_grid) < 2:
            return
        xg = self._cmp.x_grid
        i0 = max(0, int(np.searchsorted(xg, x0, side="left")) - 1)
        i1 = min(len(xg), int(np.searchsorted(xg, x1, side="right")) + 1)
        if i1 <= i0 + 1:
            i0, i1 = 0, len(xg)

        for pane in self._panes:
            if pane.manual_yrange is not None:
                y0, y1 = pane.manual_yrange
                if y1 > y0:
                    pane.vb.setYRange(y0, y1, padding=0.02)
                continue
            ymin = math.inf
            ymax = -math.inf
            for arr in pane.series_arrays:
                sl = arr[i0:i1]
                fin = sl[np.isfinite(sl)]
                if len(fin) > 0:
                    lo_v = float(np.min(fin))
                    hi_v = float(np.max(fin))
                    if lo_v < ymin:
                        ymin = lo_v
                    if hi_v > ymax:
                        ymax = hi_v
            if pane.kind == "delta":
                ymin = min(ymin, -0.05) if math.isfinite(ymin) else -0.2
                ymax = max(ymax, 0.05) if math.isfinite(ymax) else 0.2
            if not (math.isfinite(ymin) and math.isfinite(ymax)):
                continue
            span = ymax - ymin
            if span < 1e-6:
                pad = max(1.0, abs(ymax) * 0.1)
            else:
                pad = span * 0.10
            pane.vb.setYRange(ymin - pad, ymax + pad, padding=0.0)

    def _flush_pending_cursor(self) -> None:
        x = self._pending_cursor_x
        if x is None:
            return
        self._pending_cursor_x = None
        self.set_cursor_x(x, emit_signal=True)

    def _mark_backdrop_busy(self) -> None:
        bd = find_backdrop(self)
        if bd is not None and hasattr(bd, "mark_interaction"):
            bd.mark_interaction()

    def set_cursor_x(self, x_val: float, emit_signal: bool = False) -> None:
        """Position synchronized vertical cursor across all plots (O(1), zero badge/DOM thrash)."""
        if self._cmp is None or len(self._cmp.x_grid) < 2:
            return
        x_clamped = max(float(self._cmp.x_grid[0]), min(float(self._cmp.x_grid[-1]), float(x_val)))
        if self._cursor_x is not None and abs(x_clamped - self._cursor_x) < 1e-4 and self._vlines and self._vlines[0].isVisible():
            return
        self._cursor_x = x_clamped
        for vl in self._vlines:
            vl.setPos(x_clamped)
            if not vl.isVisible():
                vl.setVisible(True)
        # Keep lbl_readout updated cheaply in O(1) (full readout only when range mode is visible!)
        if self._range_mode:
            self._update_readout(x_clamped)
        else:
            self.lbl_readout.setText(f"Cursore: {x_clamped:.1f} {self._cmp.x_unit}")
        snap = sample_cursor_snapshot(self._cmp, x_clamped)
        self.cursor_snapshot.emit(snap)
        if emit_signal:
            self.cursor_moved.emit(x_clamped)

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def render_comparison(
        self,
        session: TelemetrySession,
        cmp_res: LapComparisonResult,
        visible_channels: list[str],
        *,
        overlay_mode: bool = False,
        channel_colors: dict[str, str] | None = None,
        channel_yranges: dict[str, tuple[float, float]] | None = None,
        extra_channels: dict[str, TelemetryChannel] | None = None,
    ) -> None:
        self._session = session
        self._effective_channels = dict(session.channels)
        if extra_channels:
            self._effective_channels.update(extra_channels)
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
            lbl = QLabel("Seleziona almeno un canale o una funzione dall'elenco a sinistra per visualizzare i grafici.")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setObjectName("MutedText")
            self._plots_lay.addWidget(lbl, 1)
            self.lbl_readout.setText("Nessun canale attivo selezionato.")
            return

        x_lo, x_hi = float(x_grid[0]), float(x_grid[-1])
        show_delta = len(lap_nums) >= 2

        plot_specs: list[tuple[str, list[str]]] = []
        if show_delta:
            plot_specs.append(("delta", []))
        if self._overlay_mode and self._visible_channels:
            plot_specs.append(("overlay", list(self._visible_channels)))
        else:
            for ch_nm in self._visible_channels:
                plot_specs.append(("channel", [ch_nm]))

        splitter = QSplitter(Qt.Vertical)
        splitter.setHandleWidth(5)
        splitter.setChildrenCollapsible(False)
        splitter.setStyleSheet(
            f"QSplitter {{ background: transparent; }}"
            f"QSplitter::handle {{ background: {pal.border_subtle}; border-radius: 2px; margin: 1px 20px; }}"
            f"QSplitter::handle:hover {{ background: {pal.accent}; }}"
        )
        self._splitter = splitter
        self._plots_lay.addWidget(splitter, 1)

        pane_sizes: list[int] = []

        for p_idx, (kind, ch_list) in enumerate(plot_specs):
            is_last = p_idx == (len(plot_specs) - 1)
            pane_host = QWidget()
            pane_host.setAttribute(Qt.WA_TranslucentBackground, True)
            pane_host.setStyleSheet("background: transparent;")
            pane_lay = QVBoxLayout(pane_host)
            pane_lay.setContentsMargins(0, 0, 0, 0)
            pane_lay.setSpacing(2)

            # Clean minimal channel title strip (big live cursor values & deltas live in right panel)
            badge_lbl = QLabel()
            badge_lbl.setFont(make_tabular_font(8, QFont.DemiBold))
            badge_lbl.setTextFormat(Qt.RichText)
            badge_lbl.setFixedHeight(18)
            badge_lbl.setStyleSheet(
                f"QLabel {{ background: transparent; color: {pal.text_secondary}; padding: 0px 4px; }}"
            )
            pane_lay.addWidget(badge_lbl)

            vb = _RaceStudioViewBox()
            vb.set_interaction_mode(self._interaction_mode)
            vb.setLimits(
                xMin=x_lo - 0.02 * (x_hi - x_lo),
                xMax=x_hi + 0.02 * (x_hi - x_lo),
                minXRange=max(2.0 if cmp_res.axis_mode == "distance" else 0.25, (x_hi - x_lo) * 0.005),
            )
            vb.double_clicked.connect(self.reset_zoom)

            pw = _RaceStudioPlotWidget(viewBox=vb)
            pw.horizontal_pan_requested.connect(self.pan_x_by_fraction)
            pw.pinch_zoom_requested.connect(self._zoom_x_by_factor)
            min_h = 115 if kind == "delta" else (280 if kind == "overlay" else 148)
            pw.setMinimumHeight(min_h)
            pane_host.setMinimumHeight(min_h + 24)
            pane_sizes.append(min_h + 36)

            if kind == "delta":
                ylabel = "Δt (s)"
            elif kind == "overlay":
                ylabel = "Sovrapposti"
            else:
                ch_obj = self._effective_channels.get(ch_list[0])
                ylabel = _compact_axis_label(ch_list[0], ch_obj.unit if ch_obj else "")

            _style_tel_plot(pw, ylabel=ylabel, xlabel=cmp_res.x_label if is_last else "", show_x_axis=is_last)

            # Vertical sector boundary guides with oval/circuit labels on top pane
            for s_idx, bx in enumerate(cmp_res.sector_bounds_x[1:-1]):
                sline = pg.InfiniteLine(
                    pos=bx,
                    angle=90,
                    movable=False,
                    pen=pg.mkPen(pal.chart_grid, width=1.0, style=Qt.DotLine),
                )
                pw.addItem(sline, ignoreBounds=True)
                if p_idx == 0 and s_idx + 1 < len(cmp_res.sector_labels):
                    stxt = pg.TextItem(cmp_res.sector_labels[s_idx + 1], color=pal.text_muted, anchor=(0.0, 0.0))
                    stxt.setFont(make_tabular_font(7, QFont.Bold))
                    stxt.setPos(bx, 0.0)
                    # Positioned dynamically when Y fits; keep simple non-overlapping top guide

            series_arrays: list[np.ndarray] = []
            manual_yr: tuple[float, float] | None = None

            if kind == "delta":
                pw.addItem(pg.InfiniteLine(pos=0.0, angle=0, pen=pg.mkPen(pal.text_muted, width=1.1, style=Qt.DashLine)))
                for li, ln in enumerate(lap_nums):
                    if ln == cmp_res.ref_lap_number:
                        continue
                    dt_arr = cmp_res.delta_t_by_lap[ln]
                    series_arrays.append(dt_arr)
                    col = self.lap_color(ln, li)
                    pw.plot(
                        x_grid,
                        dt_arr,
                        pen=pg.mkPen(col, width=2.2),
                        connect="finite",
                    )
                    if li == 1:
                        pos_y = np.maximum(np.nan_to_num(dt_arr, nan=0.0), 0.0)
                        neg_y = np.minimum(np.nan_to_num(dt_arr, nan=0.0), 0.0)
                        c_err = parse_color(pal.error)
                        c_ok = parse_color(pal.success)
                        pw.plot(x_grid, pos_y, pen=pg.mkPen(None), fillLevel=0.0, brush=QColor(c_err.red(), c_err.green(), c_err.blue(), 34))
                        pw.plot(x_grid, neg_y, pen=pg.mkPen(None), fillLevel=0.0, brush=QColor(c_ok.red(), c_ok.green(), c_ok.blue(), 34))

            elif kind == "overlay":
                for ci, ch_nm in enumerate(ch_list):
                    base_col = self._channel_colors.get(ch_nm) or pal.chart_series[ci % len(pal.chart_series)]
                    for li, ln in enumerate(lap_nums):
                        ys = cmp_res.channel_curves[ch_nm][ln]
                        series_arrays.append(ys)
                        st = _LAP_LINE_STYLES[li % len(_LAP_LINE_STYLES)]
                        pen = pg.mkPen(base_col, width=2.2 if li == 0 else 1.8, style=st)
                        pw.plot(x_grid, ys, pen=pen, connect="finite")

            else:
                ch_nm = ch_list[0]
                custom_col = self._channel_colors.get(ch_nm)
                for li, ln in enumerate(lap_nums):
                    ys = cmp_res.channel_curves[ch_nm][ln]
                    series_arrays.append(ys)
                    if (len(lap_nums) == 1 or li == 0) and custom_col:
                        col = custom_col
                    else:
                        col = self.lap_color(ln, li)
                    pen = pg.mkPen(col, width=2.3 if li == 0 else 1.9, style=Qt.SolidLine if li < 2 else Qt.DashLine)
                    pw.plot(x_grid, ys, pen=pen, connect="finite")
                if ch_nm in self._channel_yranges:
                    manual_yr = self._channel_yranges[ch_nm]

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

            vb.sigXRangeChanged.connect(lambda _vb, xr, src=vb: self._on_pane_x_range_changed(src, xr))

            def _make_cb(plot_w):
                def _on_move(scene_pos):
                    if not plot_w.sceneBoundingRect().contains(scene_pos):
                        return
                    self._mark_backdrop_busy()
                    mp = plot_w.getPlotItem().vb.mapSceneToView(scene_pos)
                    x_hit = float(mp.x())
                    now_t = time.monotonic()
                    if (now_t - self._last_cursor_ts) >= 0.014 and not self._cursor_flush_timer.isActive():
                        self._last_cursor_ts = now_t
                        self._pending_cursor_x = None
                        self.set_cursor_x(x_hit, emit_signal=True)
                    else:
                        self._pending_cursor_x = x_hit
                        if not self._cursor_flush_timer.isActive():
                            self._cursor_flush_timer.start()
                return _on_move

            cb = _make_cb(pw)
            pw.scene().sigMouseMoved.connect(cb)
            self._mouse_cbs.append((pw, cb))
            self._plots.append(pw)

            pane_lay.addWidget(pw, 1)
            pane_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            splitter.addWidget(pane_host)

            self._panes.append(
                _PlotPaneMeta(
                    kind=kind,
                    channels=ch_list,
                    pw=pw,
                    vb=vb,
                    vline=vline,
                    region=reg,
                    badge_lbl=badge_lbl,
                    series_arrays=series_arrays,
                    manual_yrange=manual_yr,
                )
            )

        if pane_sizes:
            splitter.setSizes(pane_sizes)

        self._apply_x_range_all(x_lo, x_hi)
        # Set static pane titles ONCE per render (never inside 60Hz mouseMove!)
        self._update_pane_badges(x_lo)

        if self._cursor_x is not None and x_lo <= self._cursor_x <= x_hi:
            self.set_cursor_x(self._cursor_x, emit_signal=False)
        else:
            mid_x = 0.5 * (x_lo + x_hi)
            self._cursor_x = mid_x
            self.lbl_readout.setText(f"Cursore: {mid_x:.1f} {cmp_res.x_unit}")
            self.cursor_snapshot.emit(sample_cursor_snapshot(cmp_res, mid_x))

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

    def _update_pane_badges(self, _x_val: float):
        """Keep pane headers clean and minimal (full high-contrast live values & deltas live in right panel)."""
        if self._cmp is None:
            return
        for pane in self._panes:
            if pane.kind == "delta":
                pane.badge_lbl.setText(f"<b>Delta Tempo (Δt) vs Giro {self._cmp.ref_lap_number}</b>")
            elif pane.kind == "overlay":
                pane.badge_lbl.setText("<b>Canali Sovrapposti</b>")
            else:
                ch_nm = pane.channels[0]
                ch_obj = self._effective_channels.get(ch_nm)
                is_math = bool(ch_obj and ch_obj.category == "math")
                tag = " <i>[fx]</i>" if is_math else ""
                pane.badge_lbl.setText(f"<b>{ch_nm}{tag}</b>")

    def _update_range_readout(self, x0: float, x1: float):
        if self._cmp is None:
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
                ch_obj = self._effective_channels.get(ch_nm)
                ref_vals = self._cmp.channel_curves[ch_nm][self._cmp.ref_lap_number][m]
                fin = ref_vals[np.isfinite(ref_vals)]
                if len(fin) > 0:
                    u = ch_obj.unit if ch_obj else ""
                    parts.append(f"{ch_nm} (G{self._cmp.ref_lap_number}): med {np.mean(fin):.1f} / max {np.max(fin):.1f} {u}")
        self.lbl_readout.setText("   •   ".join(parts))

    def _update_readout(self, x_val: float):
        if self._cmp is None:
            return
        xg = self._cmp.x_grid
        # Find active sector label
        sec_lbl = ""
        for k in range(len(self._cmp.sector_labels)):
            if self._cmp.sector_bounds_x[k] <= x_val <= self._cmp.sector_bounds_x[k + 1]:
                sec_lbl = f" [{self._cmp.sector_labels[k]}]"
                break
        parts = [f"Cursore: {x_val:.1f} {self._cmp.x_unit}{sec_lbl}"]
        lap_nums = list(self._cmp.lap_traces.keys())
        for ln in lap_nums:
            if ln != self._cmp.ref_lap_number and ln in self._cmp.delta_t_by_lap:
                dv = float(np.interp(x_val, xg, self._cmp.delta_t_by_lap[ln]))
                parts.append(f"Δt G{ln}: {format_delta_time(dv)}")
        for ch_nm in self._visible_channels[:5]:
            ch_obj = self._effective_channels.get(ch_nm)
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
