"""
UI Polish & Geometric Refinement Verification Suite:
  - TabPropeller: identical Y baselines across all 8 geometry mini-cards, zero stray orange/warning
    on 'Rake Uscita' or 'Nuova Geometria', unclipped 'Distribuzione Radiale' card & expanded table.
  - TabSimulation: custom QPainter AnimatedStatusGlyph on cards A-E (zero empty Unicode '○' circle),
    zero duplicate title overlap on 'Residui OpenFOAM Live', zero overlap between stage/ETA/pbar/log
    even with long stage strings at 1280x720 minimum window size.
  - Top Bar, Sidebar & Status Bar: zero 'Sim...' or prop-chip truncation at 1280x720, integrated
    frosted glass status bar with live status dot, animated frosted sidebar tooltip on hover.
  - Multi-DPI (100% / 125% / 150% / 200%): <= 1.0 px optical centering across containers.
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

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QFontMetricsF
from PySide6.QtWidgets import QApplication

from src.ui.design_tokens import get_theme_manager, load_app_fonts
from src.ui.theme import build_stylesheet
from src.ui.main_window import KaioScaleMainWindow


def test_tab_propeller_uniform_baselines_zero_orange_and_unclipped_radial_card():
    app = QApplication.instance() or QApplication([])
    load_app_fonts()
    tm = get_theme_manager()
    tm.set_reduce_motion(True)
    tm.set_color_theme("stone_sage")
    tm.set_mode("light")
    app.setStyleSheet(build_stylesheet(tm.palette))

    win = KaioScaleMainWindow(lang="it", autoload_default=False)
    win.resize(1380, 880)
    win.set_ui_mode("pro", animate=False)
    win._load_example_prop("F125_OPT_V2.step", auto_sim=True, sync_override=True)
    win.tabs.setCurrentIndex(0)
    win.show()
    for _ in range(5):
        app.processEvents()

    tp = win.tab_prop
    # 1. All 4 horizontal pairs of geometry mini-cards MUST share the exact same title & value Y baseline!
    pairs = [
        ("diam", "ear"),
        ("p_chord", "p_exit"),
        ("p_entry", "rake"),
        ("t_te", "hub_bore"),
    ]
    for k_left, k_right in pairs:
        tl = tp._kv_tiles[k_left]
        tr = tp._kv_tiles[k_right]
        dy_title = abs(float(tl.lbl_title.geometry().y()) - float(tr.lbl_title.geometry().y()))
        dy_val = abs(float(tl.lbl_value.geometry().y()) - float(tr.lbl_value.geometry().y()))
        assert tl.lbl_sub.isVisible() and tr.lbl_sub.isVisible(), (
            f"All sibling geometry tiles must reserve uniform 3-row metrics ({k_left} vs {k_right})!"
        )
        assert dy_title <= 1.0, f"Title baseline mismatch ({k_left} vs {k_right}): dy={dy_title}px"
        assert dy_val <= 1.0, f"Value baseline mismatch ({k_left} vs {k_right}): dy={dy_val}px"

    # 2. Zero stray warning/orange on 'Rake Uscita' badge or 'Nuova Geometria' header!
    assert tp._kv_tiles["rake"]._badge._accent_role != "warning", "Rake Uscita must not use warning/orange accent!"
    tp._update_loaded_header(win._prop_data, has_known_cfd=False)
    html = tp.lbl_loaded.text().lower()
    assert tm.palette.warning.lower() not in html, f"Nuova Geometria still uses warning/orange color: {html}"

    # 3. 'Distribuzione Radiale' card header must be unclipped above the fold at 1380x880,
    #    and expanding it must give tbl_sections full unclipped height for all 7 radial rows!
    vp_h = tp.right_scroll.viewport().height()
    sec_bottom = tp.sec_card.geometry().bottom()
    assert sec_bottom <= vp_h + 2, (
        f"Collapsed 'Distribuzione Radiale' card is clipped at bottom: sec_bottom={sec_bottom} > viewport_h={vp_h}"
    )
    tp.btn_toggle_secs.click()
    app.processEvents()
    assert tp.tbl_sections.isVisible() is True
    assert tp.tbl_sections.height() >= 265, f"Expanded radial table too short ({tp.tbl_sections.height()}px), clips rows!"

    win.close()


def test_tab_simulation_no_overlaps_animated_status_icons_and_clean_residuals():
    from src.ui.components.controls import AnimatedStatusGlyph

    app = QApplication.instance() or QApplication([])
    load_app_fonts()
    tm = get_theme_manager()
    tm.set_reduce_motion(True)
    app.setStyleSheet(build_stylesheet(tm.palette))

    win = KaioScaleMainWindow(lang="it", autoload_default=False)
    win.resize(1280, 720)  # Minimum supported resolution stress check!
    win.set_ui_mode("pro", animate=False)
    win._load_example_prop("F125_OPT_V2.step", auto_sim=True, sync_override=True)
    win.tabs.setCurrentIndex(2)
    win.show()
    for _ in range(5):
        app.processEvents()

    ts = win.tab_sim
    # 1. Cards A-E must use AnimatedStatusGlyph (zero Unicode '○' text circle!)
    assert len(ts._point_cards) == 5
    for pid, card in ts._point_cards.items():
        assert hasattr(card, "status_glyph") and isinstance(card.status_glyph, AnimatedStatusGlyph)
        assert "○" not in card.lbl_status.text()
        for st in ("queued", "running", "done", "cache", "estimate", "error"):
            card.set_status(st)
            assert card.status_glyph.status() == st

    # 2. Residuals PlotWidget must NOT render a duplicate internal title colliding with 'Residui OpenFOAM Live'
    pw_list = ts.res_chart.findChildren(object)
    plot_items = [w.getPlotItem() for w in pw_list if hasattr(w, "getPlotItem")]
    assert len(plot_items) == 1
    title_txt = (plot_items[0].titleLabel.text or "").strip()
    assert title_txt == "", f"Duplicate internal plot title '{title_txt}' still collides with card header!"

    # 3. Long progress stage text at 1280x720 must NOT overlap lbl_eta, pbar, or log_tail, and pbar text is hidden!
    assert ts.pbar.isTextVisible() is False, "QProgressBar internal text must be disabled so 11px text never clips in 10px bar!"
    ts.update_progress({
        "pct": 42,
        "point_idx": 1,
        "n_points": 5,
        "point_name": "A) Velocità Max Rettilineo (128 km/h, 9000 rpm)",
        "stage": "Esecuzione MPI interFoam VOF (t = 0.0024 s)",
        "eta_min": 6.4,
        "log_line": "Time = 0.0024 | Courant max = 0.42 | p_rgh = 1.8e-4",
    })
    app.processEvents()

    r_stage = ts.lbl_stage.geometry()
    r_eta = ts.lbl_eta.geometry()
    r_pbar = ts.pbar.geometry()
    r_log = ts.log_tail.geometry()
    assert r_stage.bottom() <= r_eta.top() + 1, f"lbl_stage overlaps lbl_eta: {r_stage} vs {r_eta}"
    assert r_eta.bottom() <= r_pbar.top() + 1, f"lbl_eta overlaps pbar: {r_eta} vs {r_pbar}"
    assert r_pbar.bottom() <= r_log.top() + 1, f"pbar overlaps log_tail: {r_pbar} vs {r_log}"
    assert r_log.bottom() <= ts.log_tail.parentWidget().height() - 8, "log_tail overflows prog_card bottom!"

    win.close()


def test_top_bar_no_truncation_at_1280x720_and_animated_sidebar_tooltip():
    app = QApplication.instance() or QApplication([])
    load_app_fonts()
    tm = get_theme_manager()
    tm.set_reduce_motion(True)
    app.setStyleSheet(build_stylesheet(tm.palette))

    win = KaioScaleMainWindow(lang="it", autoload_default=False)
    win.resize(1280, 720)
    win.set_ui_mode("pro", animate=False)
    win._load_example_prop("F125_OPT_V2.step", auto_sim=True, sync_override=True)
    win.show()
    for _ in range(5):
        app.processEvents()

    # 1. NO button or pill in the top bar may elide with '...' or overlap its neighbor at 1280x720!
    top_btns = [win.btn_quick_run_top, win.btn_env_top, win.btn_upd_top, win.btn_about_top]
    for tb in top_btns:
        fm_b = QFontMetricsF(tb.font())
        raw_t = tb.text().replace("&&", "&")
        has_ic = not tb.icon().isNull()
        h_pad = 9.0 if tb.objectName() == "GhostBtn" else (12.0 if raw_t else 4.0)
        avail_w = (tb.width() - 2.0) - 2.0 * h_pad - (22.0 if (has_ic and raw_t) else 0.0)
        elided = fm_b.elidedText(raw_t, Qt.ElideRight, avail_w)
        assert elided == raw_t, (
            f"Top bar button '{raw_t}' elided to '{elided}' (width={tb.width()}px, avail={avail_w:.1f}px) at 1280x720!"
        )

    ordered_top = [
        win._brand,
        win.lbl_page_title,
        win.lbl_active_pill,
        win.mode_switch,
        win.btn_quick_run_top,
        win.btn_env_top,
        win.theme_switch,
        win.btn_glass_top,
        win.btn_upd_top,
        win.btn_settings_top,
        win.btn_about_top,
        win.btn_win_min.parentWidget(),
    ]
    for w_prev, w_next in zip(ordered_top, ordered_top[1:]):
        assert w_prev.geometry().right() <= w_next.geometry().left() + 1, (
            f"Top bar overlap at 1280x720 between {w_prev} ({w_prev.geometry()}) and {w_next} ({w_next.geometry()})!"
        )

    # 2. Active propeller chip text must fit completely inside lbl_active_pill without clipping quotes!
    fm_pill = QFontMetricsF(win.lbl_active_pill.font())
    pill_txt_w = fm_pill.horizontalAdvance(win.lbl_active_pill.text()) + 24.0
    assert win.lbl_active_pill.width() >= pill_txt_w - 1.0, (
        f"Active prop pill clips '{win.lbl_active_pill.text()}': width={win.lbl_active_pill.width()}px < {pill_txt_w:.1f}px"
    )

    # 3. Integrated glass status bar has live status dot widget
    assert hasattr(win, "status_dot") and win.status_dot.isVisible()

    # 4. FloatingPillSidebar shows animated frosted glass tooltip on button hover
    nav = win.tabs.nav
    assert hasattr(nav, "_glass_tip")
    b0 = nav._buttons[2]
    enter_ev = QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10))
    QApplication.sendEvent(b0, enter_ev)
    app.processEvents()
    assert nav._glass_tip.isVisible() is True
    assert "Simulazione" in nav._glass_tip.text()
    QApplication.sendEvent(b0, QEvent(QEvent.Leave))
    app.processEvents()

    win.close()


@pytest.mark.parametrize("scale_str", ["1.0", "1.25", "1.5", "2.0"])
def test_multi_dpi_centering_across_all_containers(scale_str):
    """Verify <= 1.0 px optical centering across PillSegmentedControl, AnimatedStatusGlyph, and GlassButton at 100/125/150/200% DPI."""
    code = "\n".join([
        "import os, sys",
        "os.environ['QT_QPA_PLATFORM'] = 'offscreen'",
        f"sys.path.insert(0, r'{str(ROOT)}')",
        "from PySide6.QtWidgets import QApplication",
        "from src.ui.design_tokens import get_theme_manager, load_app_fonts",
        "from src.ui.theme import build_stylesheet",
        "from src.ui.components import GlassButton, PillSegmentedControl, IconBadge, svg_icon",
        "from src.ui.components.controls import AnimatedStatusGlyph",
        "from tests.test_ui_geometry import _measure_ink_center_delta",
        "app = QApplication([])",
        "load_app_fonts()",
        "tm = get_theme_manager()",
        "tm.set_reduce_motion(True)",
        "app.setStyleSheet(build_stylesheet(tm.palette))",
        "b = GlassButton('Simula'); b.setObjectName('PrimaryBtn'); b.setIcon(svg_icon('play','#FFFFFF',14))",
        "b.setFixedSize(124, 36); b.show()",
        "ib = IconBadge('bolt', accent_role='accent', size=34); ib.show()",
        "sg = AnimatedStatusGlyph(size=18); sg.set_status('done'); sg.show()",
        "seg = PillSegmentedControl([('Easy','sparkle'),('Pro','sliders')], height=36); seg.resize(190, 36); seg.show()",
        "app.processEvents()",
        "for name, w, mx, my in [('btn', b, 16, 6), ('badge', ib, 9, 9), ('glyph', sg, 2, 2)]:",
        "    dx, dy = _measure_ink_center_delta(w, margin_x=mx, margin_y=my)",
        "    assert dx <= 1.0 and dy <= 1.0, f'{name} DPI={os.environ.get(\"QT_SCALE_FACTOR\")} dx={dx:.2f} dy={dy:.2f}'",
        "b0 = seg._buttons[seg.current_index()]",
        "assert abs(seg._pill_x - float(b0.x())) <= 1.0 and abs(seg._pill_w - float(b0.width())) <= 1.0",
        "print('DPI_OK', os.environ.get('QT_SCALE_FACTOR'))",
    ])
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_SCALE_FACTOR"] = scale_str
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=25)
    assert res.returncode == 0, f"Multi-DPI centering failed at {scale_str}:\n{res.stdout}\n{res.stderr}"
