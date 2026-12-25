"""
Automated Geometric Precision, Optical Centering (<= 1.0 px), Concentric Radii,
and Multi-DPI (100% / 125% / 150% / 200%) Audit Test Suite for KaioScale.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import pytest
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QFontMetricsF, QImage, QPainter
from PySide6.QtWidgets import QApplication, QTableWidget, QPushButton, QLabel

from src.ui.design_tokens import (
    COLOR_THEMES,
    RADIUS_CARD,
    RADIUS_CONTAINER,
    RADIUS_INNER_TILE,
    blend_over,
    concentric_radius,
    contrast_ratio,
    get_theme_manager,
    hairline_width,
    load_app_fonts,
    optical_baseline_y,
    snap_hairline_rect,
)
from src.ui.theme import build_stylesheet
from src.ui.components import (
    ArcGaugeWidget,
    GlassButton,
    IconBadge,
    PillSegmentedControl,
    ProgressRing,
    svg_icon,
)
from src.ui.main_window import KaioScaleMainWindow


def _measure_ink_center_delta(widget, margin_x: int = 8, margin_y: int = 6) -> tuple[float, float]:
    """
    Render a widget onto an offscreen QImage (copying bytes safely out of Qt memory),
    detect visual ink pixels relative to each column's top interior background sample
    (immune to horizontal gradients and outer rounded caps), and measure |dx|, |dy|
    vs the widget's geometric center in logical pixels.
    """
    dpr = max(1.0, float(widget.devicePixelRatioF()))
    w, h = widget.width(), widget.height()
    img = QImage(int(round(w * dpr)), int(round(h * dpr)), QImage.Format_RGBA8888)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.transparent)
    widget.render(img)

    raw = bytes(img.constBits())
    arr = np.frombuffer(raw, dtype=np.uint8).reshape((img.height(), img.width(), 4)).copy()
    del img

    mx = int(round(margin_x * dpr))
    my = int(round(margin_y * dpr))
    inner = arr[my : max(my + 1, arr.shape[0] - my), mx : max(mx + 1, arr.shape[1] - mx)]
    col_ref = inner[0:1, :, :3].astype(np.float32)
    diff = np.linalg.norm(inner[:, :, :3].astype(np.float32) - col_ref, axis=2)
    mask = (diff > 30.0) & (inner[:, :, 3] > 80)
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return 0.0, 0.0
    ink_cx = (float(xs.min() + xs.max()) * 0.5 + mx) / dpr
    ink_cy = (float(ys.min() + ys.max()) * 0.5 + my) / dpr
    return abs(ink_cx - w * 0.5), abs(ink_cy - h * 0.5)


def test_concentric_radii_and_device_hairlines():
    # Outer container (36) with 12px padding -> card radius 24; card (24) with 8px padding -> inner tile 16
    assert concentric_radius(RADIUS_CONTAINER, 12) == float(RADIUS_CARD)
    assert concentric_radius(RADIUS_CARD, 8) == float(RADIUS_INNER_TILE)

    for dpr in (1.0, 1.25, 1.5, 2.0):
        hw = hairline_width(dpr)
        assert abs(hw * dpr - 1.0) < 1e-6, f"Hairline not 1 physical pixel at dpr={dpr}"
        sr = snap_hairline_rect(QRectF(10.0, 10.0, 200.0, 100.0), dpr)
        # Edges must sit on half-pixel physical centers (k + 0.5)
        for edge in (sr.left(), sr.top(), sr.right(), sr.bottom()):
            frac = (edge * dpr) % 1.0
            assert abs(frac - 0.5) < 1e-3, f"Unsnapped hairline edge {edge} at dpr={dpr} (frac={frac})"


def test_wcag_aa_contrast_all_three_themes():
    """Verify WCAG AA contrast (>= 4.5:1) across Pietra & Salvia, Oceano, and Grafite (Light & Dark)."""
    assert set(COLOR_THEMES.keys()) == {"stone_sage", "ocean", "graphite"}
    for tid, (light_p, dark_p) in COLOR_THEMES.items():
        for pal in (light_p, dark_p):
            card_eff = blend_over(pal.glass_fill_bottom, pal.bg_canvas)
            cr_pri = contrast_ratio(pal.text_primary, card_eff)
            cr_sec = contrast_ratio(pal.text_secondary, card_eff)
            cr_mut = contrast_ratio(pal.text_muted, card_eff)
            cr_btn = contrast_ratio(pal.text_on_accent, pal.accent_start)
            assert cr_pri >= 7.0, f"{tid}/{pal.name} text_primary contrast {cr_pri:.2f} < 7.0"
            assert cr_sec >= 4.5, f"{tid}/{pal.name} text_secondary contrast {cr_sec:.2f} < 4.5"
            assert cr_mut >= 4.5, f"{tid}/{pal.name} text_muted contrast {cr_mut:.2f} < 4.5"
            assert cr_btn >= 4.5, f"{tid}/{pal.name} button text contrast {cr_btn:.2f} < 4.5"


def test_liquid_glass_sliders_popover_and_quality():
    from src.ui.widgets.glass_popover import GlassQuickPopover

    app = QApplication.instance() or QApplication([])
    tm = get_theme_manager()
    tm.set_reduce_motion(True)
    orig = (tm.transparency, tm.blur_amount, tm.fx_intensity, tm.quality)
    try:
        pop = GlassQuickPopover()
        for val in (0, 50, 100):
            tm.set_transparency(val, persist=False)
            assert tm.transparency == val
            assert pop.sld_trans.value() == val
        tm.set_blur_amount(80, persist=False)
        tm.set_fx_intensity(90, persist=False)
        tm.set_quality("medium", persist=False)
        assert tm.effective_quality == "medium"
        tm.reset_glass_defaults()
        assert tm.transparency == tm.DEFAULT_TRANSPARENCY
        assert tm.blur_amount == tm.DEFAULT_BLUR
        assert tm.fx_intensity == tm.DEFAULT_FX_INTENSITY
        assert tm.quality == tm.DEFAULT_QUALITY
        pop.close()
    finally:
        tm.set_transparency(orig[0], persist=False)
        tm.set_blur_amount(orig[1], persist=False)
        tm.set_fx_intensity(orig[2], persist=False)
        tm.set_quality(orig[3], persist=False)


def test_easy_and_pro_mode_numerical_parity_and_pro_preservation():
    """
    Fase 5 verification:
      - Easy & Pro produce IDENTICAL numbers on identical inputs
      - Switching to Easy or running Easy scenarios NEVER overwrites Pro custom parameters
      - Customizing Pro shows 'Parametri personalizzati' banner in Easy
      - WelcomeModeDialog initializes cleanly
    """
    from src.ui.widgets.welcome_dialog import WelcomeModeDialog

    app = QApplication.instance() or QApplication([])
    tm = get_theme_manager()
    tm.set_reduce_motion(True)
    orig_mode = tm.ui_mode

    win = KaioScaleMainWindow(lang="it", autoload_default=True)
    win.resize(1380, 880)
    win._load_all_3_examples_into_comparison()
    win.set_ui_mode("pro", animate=False)
    app.processEvents()

    # Record Pro reference numbers
    win._run_fast_physics(switch_tab=False)
    pro_res = dict(win._last_sim_results)

    # Switch to Easy and run 'race_standard' -> MUST match Pro to exact float equality!
    win.set_ui_mode("easy", animate=False)
    assert win.easy_view.custom_banner.isVisible() is False
    win._run_easy_scenario("race_standard")
    easy_res = dict(win._last_sim_results)

    assert easy_res["lap"]["lap_time_s"] == pro_res["lap"]["lap_time_s"]
    assert easy_res["lap"]["vmax_kmh"] == pro_res["lap"]["vmax_kmh"]
    assert easy_res["pull_lift"]["t_0_120_s"] == pro_res["pull_lift"]["t_0_120_s"]
    assert easy_res["cfd_points"]["A_highJ"]["Fz_N"] == pro_res["cfd_points"]["A_highJ"]["Fz_N"]
    assert easy_res["cfd_points"]["A_highJ"]["eta_pct"] == pro_res["cfd_points"]["A_highJ"]["eta_pct"]

    # Customize mass in Pro -> Easy must display custom badge & NEVER overwrite Pro settings!
    win.set_ui_mode("pro", animate=False)
    win.tab_params.spn_mass.setValue(215.0)
    win.tab_params.chk_lift.setChecked(True)
    app.processEvents()
    win.set_ui_mode("easy", animate=False)
    win.show()
    app.processEvents()
    assert win.easy_view.custom_banner.isHidden() is False
    win._run_easy_scenario("straight_fast")
    assert win.tab_params.spn_mass.value() == 215.0
    assert win.tab_params.chk_lift.isChecked() is True

    # Clicking 'Mostra dettagli (Pro)' returns to Pro Tab 4 on same prop
    win._open_pro_details_from_easy()
    assert win._mode_stack.currentIndex() == 0
    assert win.tabs.currentIndex() == 3

    wd = WelcomeModeDialog()
    assert wd.chosen_mode in ("easy", "pro")
    wd.close()

    tm.set_ui_mode(orig_mode)
    win.close()


def test_optical_centering_within_1px_on_primitives():
    app = QApplication.instance() or QApplication([])
    load_app_fonts()
    tm = get_theme_manager()
    tm.set_reduce_motion(True)
    tm.set_mode("light")
    app.setStyleSheet(build_stylesheet(tm.palette))

    # 1. Text-only Primary GlassButton
    b1 = GlassButton("Simula")
    b1.setObjectName("PrimaryBtn")
    b1.setFixedSize(160, 40)
    b1.move(200, 200)
    b1.show()
    app.processEvents()
    dx1, dy1 = _measure_ink_center_delta(b1, margin_x=20, margin_y=6)
    assert dx1 <= 1.0 and dy1 <= 1.0, f"PrimaryBtn optical centering drift: dx={dx1:.2f}px dy={dy1:.2f}px"

    # 2. Icon + Text GlassButton (unified group centered as single unit)
    b2 = GlassButton("Sfoglia")
    b2.setObjectName("PrimaryBtn")
    b2.setIcon(svg_icon("folder", "#FFFFFF", 15))
    b2.setFixedSize(170, 40)
    b2.move(200, 260)
    b2.show()
    app.processEvents()
    dx2, dy2 = _measure_ink_center_delta(b2, margin_x=20, margin_y=6)
    assert dx2 <= 1.0 and dy2 <= 1.0, f"Icon+Text GlassButton drift: dx={dx2:.2f}px dy={dy2:.2f}px"

    # 3. Icon-only circular GlassButton
    b3 = GlassButton("")
    b3.setIcon(svg_icon("settings", "#222428", 16))
    b3.setFixedSize(40, 40)
    b3.move(200, 320)
    b3.show()
    app.processEvents()
    dx3, dy3 = _measure_ink_center_delta(b3, margin_x=10, margin_y=10)
    assert dx3 <= 1.0 and dy3 <= 1.0, f"Icon-only GlassButton drift: dx={dx3:.2f}px dy={dy3:.2f}px"

    # 4. IconBadge centered disk + SVG glyph
    ib = IconBadge("propeller", accent_role="accent", size=36)
    ib.move(260, 320)
    ib.show()
    app.processEvents()
    dx4, dy4 = _measure_ink_center_delta(ib, margin_x=10, margin_y=10)
    assert dx4 <= 1.0 and dy4 <= 1.0, f"IconBadge drift: dx={dx4:.2f}px dy={dy4:.2f}px"

    # 5. ProgressRing centered percentage label
    ring = ProgressRing(size=96, stroke=8.0)
    ring.set_value(88.0)
    ring.move(320, 320)
    ring.show()
    app.processEvents()
    dx5, dy5 = _measure_ink_center_delta(ring, margin_x=24, margin_y=24)
    assert dx5 <= 1.0 and dy5 <= 1.0, f"ProgressRing % drift: dx={dx5:.2f}px dy={dy5:.2f}px"

    # 6. ArcGaugeWidget centered numeric + subtext group
    ag = ArcGaugeWidget("η 128", unit="%", min_val=0.0, max_val=50.0, size=120, stroke=9.0)
    ag.set_value(34.0, "{:.1f}", "%", subtext="η 128")
    ag.move(430, 320)
    ag.show()
    app.processEvents()
    dx6, dy6 = _measure_ink_center_delta(ag, margin_x=24, margin_y=24)
    assert dx6 <= 1.0 and dy6 <= 1.0, f"ArcGaugeWidget drift: dx={dx6:.2f}px dy={dy6:.2f}px"

    # 7. Long label elision + automatic tooltip on GlassButton
    b_long = GlassButton("Etichetta Molto Lunga Che Non Deve Mai Sbordare Dal Pulsante")
    b_long.setFixedSize(110, 38)
    b_long.move(200, 380)
    b_long.show()
    app.processEvents()
    b_long.grab()
    assert b_long.toolTip() == "Etichetta Molto Lunga Che Non Deve Mai Sbordare Dal Pulsante"

    for w in (b1, b2, b3, ib, ring, ag, b_long):
        w.close()


def test_all_pages_headers_pills_and_navigation_geometry():
    app = QApplication.instance() or QApplication([])
    tm = get_theme_manager()
    tm.set_reduce_motion(True)

    win = KaioScaleMainWindow(lang="it", autoload_default=True)
    win.resize(1380, 880)
    win._load_all_3_examples_into_comparison()
    win.show()
    app.processEvents()

    # Check sidebar active circle matches active button geometric center within 1.0 px
    for i in range(win.tabs.count()):
        win.tabs.setCurrentIndex(i)
        app.processEvents()
        btn = win.tabs.nav._buttons[i]
        cy_btn = float(btn.geometry().center().y())
        assert abs(win.tabs.nav._circle_y - cy_btn) <= 1.0, (
            f"Sidebar circle off-center at tab {i}: circle_y={win.tabs.nav._circle_y} vs btn_cy={cy_btn}"
        )

        # Check every visible table header fits inside its column width without clipping
        page = win.tabs.currentWidget()
        for tbl in page.findChildren(QTableWidget):
            if not tbl.isVisible():
                continue
            hh = tbl.horizontalHeader()
            fm = QFontMetricsF(hh.font())
            for col in range(tbl.columnCount()):
                item = tbl.horizontalHeaderItem(col)
                if not item or not item.text():
                    continue
                sec_w = hh.sectionSize(col)
                txt_w = fm.horizontalAdvance(item.text().upper())
                assert txt_w <= sec_w + 1.0, (
                    f"Page {i+1} table header '{item.text()}' clips: text={txt_w:.1f}px > col={sec_w}px"
                )

    # Check PillSegmentedControl active pill matches active button bounds within 1.0 px
    ts = win.theme_switch
    active_b = ts._buttons[ts.current_index()]
    assert abs(ts._pill_x - float(active_b.x())) <= 1.0
    assert abs(ts._pill_w - float(active_b.width())) <= 1.0

    win.close()


@pytest.mark.parametrize("scale_str", ["1.0", "1.25", "1.5", "2.0"])
def test_multi_dpi_centering_and_layout(scale_str):
    """Run optical centering & layout verification inside fresh subprocesses at 100%, 125%, 150%, 200% DPI."""
    code = (
        "import os, sys; os.environ['QT_QPA_PLATFORM']='offscreen'; "
        f"sys.path.insert(0, r'{str(ROOT)}'); "
        "from PySide6.QtWidgets import QApplication; "
        "from src.ui.design_tokens import get_theme_manager, load_app_fonts; "
        "from src.ui.theme import build_stylesheet; "
        "from src.ui.components import GlassButton, ProgressRing, ArcGaugeWidget, svg_icon; "
        "from tests.test_ui_geometry import _measure_ink_center_delta; "
        "app = QApplication([]); load_app_fonts(); tm = get_theme_manager(); tm.set_reduce_motion(True); "
        "app.setStyleSheet(build_stylesheet(tm.palette)); "
        "b = GlassButton('Simula'); b.setObjectName('PrimaryBtn'); b.setIcon(svg_icon('play','#FFFFFF',15)); "
        "b.setFixedSize(160, 40); b.move(200, 200); b.show(); app.processEvents(); "
        "dx, dy = _measure_ink_center_delta(b, margin_x=20, margin_y=6); "
        "assert dx <= 1.0 and dy <= 1.0, f'DPI {os.environ.get(\"QT_SCALE_FACTOR\")} drift dx={dx:.2f} dy={dy:.2f}'; "
        "r = ProgressRing(96, 8.0); r.set_value(75.0); r.move(200, 260); r.show(); app.processEvents(); "
        "dxr, dyr = _measure_ink_center_delta(r, margin_x=24, margin_y=24); "
        "assert dxr <= 1.0 and dyr <= 1.0, f'Ring DPI drift dx={dxr:.2f} dy={dyr:.2f}'; "
        "print(f'DPI_OK scale={os.environ.get(\"QT_SCALE_FACTOR\")} dpr={b.devicePixelRatioF():.2f} dx={dx:.2f} dy={dy:.2f}')"
    )
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_SCALE_FACTOR"] = scale_str
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=25)
    assert res.returncode == 0, f"Multi-DPI check failed at {scale_str}:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}"
