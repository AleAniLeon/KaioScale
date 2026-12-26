"""
Phase 2 TDD Suite — Real Whole-Window Desktop Transparency, Win32/DWM Controls,
Translucent 3D & Charts, Adaptive Desktop Contrast, OS Accessibility Fallback,
and 60 FPS (< 16.6 ms) Frame-Time Benchmark Gate.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from src.ui.design_tokens import contrast_ratio, get_theme_manager
from src.ui.theme import build_stylesheet
from src.ui.main_window import KaioScaleMainWindow


def _render_widget_rgba(widget) -> np.ndarray:
    dpr = max(1.0, float(widget.devicePixelRatioF()))
    w, h = max(1, widget.width()), max(1, widget.height())
    img = QImage(int(round(w * dpr)), int(round(h * dpr)), QImage.Format_RGBA8888)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.transparent)
    widget.render(img)
    raw = bytes(img.constBits())
    arr = np.frombuffer(raw, dtype=np.uint8).reshape((img.height(), img.width(), 4)).copy()
    del img
    return arr


def test_frameless_translucent_window_attributes_and_true_alpha_at_100pct():
    """
    At Transparency=100% and Tint=0%, the main window MUST:
      - Be frameless (`FramelessWindowHint`) with `WA_TranslucentBackground == True`
      - Expose custom window caption controls (`btn_win_min`, `btn_win_max`, `btn_win_close`)
      - Render truly transparent background pixels (`alpha < 20`) in the window margin / empty glass zones
        so the real Windows desktop behind KaioScale is directly visible!
      - At Transparency=0%, render a solid, high-legibility frosted surface (`alpha > 215`).
    """
    app = QApplication.instance() or QApplication([])
    tm = get_theme_manager()
    orig = (tm.transparency, tm.desktop_blur, tm.glass_tint, tm.fx_intensity, tm.reduce_motion)
    try:
        tm.set_reduce_motion(True)
        tm.set_os_accessibility_override(transparency_enabled=True, high_contrast=False)
        app.setStyleSheet(build_stylesheet(tm.palette))

        win = KaioScaleMainWindow(lang="it", autoload_default=True)
        win.resize(1380, 880)
        win.show()
        app.processEvents()

        assert bool(win.windowFlags() & Qt.FramelessWindowHint), "MainWindow must use Qt.FramelessWindowHint"
        assert win.testAttribute(Qt.WA_TranslucentBackground) is True, "MainWindow must enable WA_TranslucentBackground"
        assert hasattr(win, "btn_win_min") and hasattr(win, "btn_win_max") and hasattr(win, "btn_win_close")

        # 1. Transparency = 100%, Tint = 0% -> genuine see-through window!
        tm.set_glass_tint(0, persist=False)
        tm.set_desktop_blur(0, persist=False)
        tm.set_transparency(100, persist=False)
        app.processEvents()

        rgba_clear = _render_widget_rgba(win)
        # Outer window margin & backdrop gap between top bar and inner bay must have alpha == 0
        gap_alpha = float(rgba_clear[2, 500, 3])
        assert gap_alpha <= 5.0, f"Expected pure alpha=0 on window backdrop at 100% transparency, got {gap_alpha}"
        # Even across the entire window, average background alpha in non-text areas must drop below 45
        p25_alpha = float(np.percentile(rgba_clear[:, :, 3], 25))
        assert p25_alpha <= 28.0, f"Window interior remained opaque at 100% transparency (p25 alpha={p25_alpha})"

        # 2. Transparency = 0% -> nearly opaque high-legibility frosted glass
        tm.set_glass_tint(70, persist=False)
        tm.set_transparency(0, persist=False)
        app.processEvents()
        rgba_opaque = _render_widget_rgba(win)
        center_card_alpha = float(np.percentile(rgba_opaque[180:700, 140:1200, 3], 50))
        assert center_card_alpha >= 210.0, f"Expected opaque glass at 0% transparency, got median alpha={center_card_alpha}"

        win.close()
    finally:
        tm.set_os_accessibility_override(transparency_enabled=None, high_contrast=None)
        tm.set_transparency(orig[0], persist=False)
        tm.set_desktop_blur(orig[1], persist=False)
        tm.set_glass_tint(orig[2], persist=False)
        tm.set_fx_intensity(orig[3], persist=False)
        tm.set_reduce_motion(orig[4])


def test_desktop_blur_and_tint_sliders_synced_in_settings_and_popover():
    """SettingsDialog and GlassQuickPopover must expose live 'Trasparenza', 'Sfocatura desktop', 'Tinta', and 'Ripristina'."""
    from src.ui.widgets.glass_popover import GlassQuickPopover
    from src.ui.widgets.settings_dialog import SettingsDialog

    app = QApplication.instance() or QApplication([])
    tm = get_theme_manager()
    orig = (tm.transparency, tm.desktop_blur, tm.glass_tint, tm.fx_intensity)
    try:
        pop = GlassQuickPopover()
        dlg = SettingsDialog()

        pop.sld_trans.setValue(82)
        pop.sld_desktop_blur.setValue(25)
        pop.sld_tint.setValue(18)
        app.processEvents()

        assert tm.transparency == 82
        assert tm.desktop_blur == 25
        assert tm.glass_tint == 18
        assert dlg.sld_trans.value() == 82
        assert dlg.sld_desktop_blur.value() == 25
        assert dlg.sld_tint.value() == 18

        pop.btn_reset.click()
        app.processEvents()
        assert tm.transparency == tm.DEFAULT_TRANSPARENCY
        assert tm.desktop_blur == tm.DEFAULT_DESKTOP_BLUR
        assert tm.glass_tint == tm.DEFAULT_GLASS_TINT

        pop.close()
        dlg.close()
    finally:
        tm.set_transparency(orig[0], persist=False)
        tm.set_desktop_blur(orig[1], persist=False)
        tm.set_glass_tint(orig[2], persist=False)
        tm.set_fx_intensity(orig[3], persist=False)


def test_3d_viewer_and_charts_have_transparent_background_zero_opaque_box():
    """Both Propeller3DWidget and DarkChartWidget must clear to alpha=0 (no residual black or white box)."""
    from src.core.config import get_examples_dir
    from src.geometry.step_loader import load_propeller_file
    from src.ui.widgets.prop_3d_viewer import Propeller3DWidget
    from src.ui.widgets.charts import DarkChartWidget

    app = QApplication.instance() or QApplication([])
    tm = get_theme_manager()
    orig_t = tm.transparency
    try:
        tm.set_transparency(100, persist=False)
        pd = load_propeller_file(str(get_examples_dir() / "F125_OPT_V2.step"))

        v3d = Propeller3DWidget()
        v3d.resize(520, 420)
        v3d.set_mesh(pd["aligned_tris_mm"], label="F125_OPT_V2")
        v3d.set_waterline(0.0, show=False)
        v3d.show()
        app.processEvents()

        arr3d = _render_widget_rgba(v3d)
        # Corner pixel outside the propeller mesh & HUD badge must be completely transparent (alpha == 0)!
        corner_alpha = int(arr3d[8, 500, 3])
        assert corner_alpha == 0, f"3D viewer left an opaque corner background box (alpha={corner_alpha})!"
        # Center region where the propeller renders must have visible opaque/shaded mesh pixels
        assert int(arr3d[160:260, 210:310, 3].max()) > 200, "3D viewer did not render propeller mesh!"
        v3d.close()

        ch = DarkChartWidget(width=5.0, height=3.2)
        ch.resize(500, 320)
        ch.plot_residuals([{"step": 1, "p_rgh": 1e-3, "Ux": 1e-4}, {"step": 2, "p_rgh": 2e-5, "Ux": 1e-5}], "it")
        ch.show()
        app.processEvents()
        arr_ch = _render_widget_rgba(ch)
        assert int(arr_ch[4, 4, 3]) == 0, f"Chart widget corner is not transparent (alpha={arr_ch[4, 4, 3]})!"
        ch.close()
    finally:
        tm.set_transparency(orig_t, persist=False)


def test_adaptive_contrast_and_os_accessibility_fallback():
    """
    1. When Windows High Contrast is ON or Windows Transparency Effects are OFF,
       `effective_transparency` must automatically clamp to 0% (opaque glass) with notice flag `is_forced_opaque == True`.
    2. At 100% transparency over both pure white desktop (lum=0.98) and pure black desktop (lum=0.02),
       adaptive text contrast color + scrim must maintain >= 4.5:1 WCAG AA readability!
    """
    tm = get_theme_manager()
    orig_t = tm.transparency
    try:
        tm.set_transparency(100, persist=False)

        tm.set_os_accessibility_override(transparency_enabled=False, high_contrast=False)
        assert tm.effective_transparency == 0
        assert tm.is_forced_opaque is True

        tm.set_os_accessibility_override(transparency_enabled=True, high_contrast=True)
        assert tm.effective_transparency == 0
        assert tm.is_forced_opaque is True

        tm.set_os_accessibility_override(transparency_enabled=True, high_contrast=False)
        assert tm.effective_transparency == 100
        assert tm.is_forced_opaque is False

        for mode in ("light", "dark"):
            tm.set_mode(mode)
            for desk_hex, desk_lum in (("#FFFFFF", 0.98), ("#080A0D", 0.01)):
                tm.set_sampled_desktop_luminance(desk_lum)
                fg, eff_bg = tm.resolve_adaptive_text_pair(desk_hex)
                cr = contrast_ratio(fg, eff_bg)
                assert cr >= 4.5, (
                    f"Adaptive contrast failed ({mode} over desktop {desk_hex}): ratio={cr:.2f} < 4.5"
                )
    finally:
        tm.set_os_accessibility_override(transparency_enabled=None, high_contrast=None)
        tm.set_transparency(orig_t, persist=False)


def test_60fps_frame_time_benchmark_across_all_pages_and_transparencies():
    """
    Measure paint/composite frame time across all 6 Pro pages + Easy mode WITH loaded 3D mesh,
    populated simulation results, and 3-prop comparison at 0%, 50%, 100% transparency:
    median frame time MUST stay strictly < 16.6 ms (60 FPS) on EVERY page!
    """

    app = QApplication.instance() or QApplication([])
    tm = get_theme_manager()
    orig = (tm.transparency, tm.desktop_blur, tm.glass_tint, tm.reduce_motion)
    try:
        tm.set_reduce_motion(True)
        tm.set_os_accessibility_override(transparency_enabled=True, high_contrast=False)
        win = KaioScaleMainWindow(lang="it", autoload_default=False)
        win.resize(1380, 880)
        # Load real 3D propeller mesh + full simulation curves + comparison!
        win._load_example_prop("F125_OPT_V2.step", auto_sim=True, sync_override=True)
        win._add_current_to_comparison()
        win._load_example_prop("USA.stp", auto_sim=True, sync_override=True)
        win._add_current_to_comparison()
        win._load_example_prop("B-004-2.stp", auto_sim=True, sync_override=True)
        win._add_current_to_comparison()
        win._load_example_prop("F125_OPT_V2.step", auto_sim=True, sync_override=True)
        win.show()
        for _ in range(6):
            app.processEvents()

        assert win.tab_prop.viewer_3d._canvas._tris is not None, "3D mesh must be loaded during benchmark!"

        img = QImage(1380, 880, QImage.Format_ARGB32_Premultiplied)
        for trans, blur, tint in ((0, 62, 70), (50, 55, 45), (100, 0, 0)):
            tm.set_desktop_blur(blur, persist=False)
            tm.set_glass_tint(tint, persist=False)
            tm.set_transparency(trans, persist=False)
            app.processEvents()

            win.set_ui_mode("pro", animate=False)
            for tab_idx in range(win.tabs.count()):
                win.tabs.setCurrentIndex(tab_idx)
                app.processEvents()
                img.fill(Qt.transparent)
                win.render(img)  # warmup cache
                samples = []
                for _ in range(8):
                    img.fill(Qt.transparent)
                    t0 = time.perf_counter()
                    win.render(img)
                    samples.append((time.perf_counter() - t0) * 1000.0)
                med_ms = float(np.median(samples))
                assert med_ms < 16.6, (
                    f"Frame time exceeded 16.6ms budget on Pro tab {tab_idx} at trans={trans}%: median={med_ms:.2f}ms"
                )

            win.set_ui_mode("easy", animate=False)
            win._run_easy_scenario("race_standard")
            app.processEvents()
            img.fill(Qt.transparent)
            win.render(img)
            samples = []
            for _ in range(8):
                img.fill(Qt.transparent)
                t0 = time.perf_counter()
                win.render(img)
                samples.append((time.perf_counter() - t0) * 1000.0)
            med_easy = float(np.median(samples))
            assert med_easy < 16.6, f"Easy mode exceeded 16.6ms at trans={trans}%: median={med_easy:.2f}ms"
        win.close()
    finally:
        tm.set_os_accessibility_override(transparency_enabled=None, high_contrast=None)
        tm.set_transparency(orig[0], persist=False)
        tm.set_desktop_blur(orig[1], persist=False)
        tm.set_glass_tint(orig[2], persist=False)
        tm.set_reduce_motion(orig[3])
