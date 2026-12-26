"""
Golden Numerical Regression Suite (Phase 0.5 Invariant Gate).
Ensures every UI, process-launcher, and DWM transparency change reproduces IDENTICAL
numerical results (lap time, Vmax, 0-120, forces & torques across points A-E) for
F125_OPT_V2.step, USA.stp, and B-004-2.stp in both Rapida and cached Completa modes,
and guarantees exact numerical parity between Easy Mode and Pro Mode.
"""
from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from src.core.constants import DEFAULT_SIM_CONFIG, STANDARD_CFD_MATRIX
from src.core.config import get_examples_dir
from src.geometry.step_loader import load_propeller_file
from src.cfd.runner import CFDCacheManager
from src.physics import run_full_physics_suite


GOLDEN_PATH = ROOT / "tests" / "golden" / "golden_v201_baseline.json"


def _extract_snapshot(sim: dict) -> dict:
    lap = sim["lap"]
    pl = sim["pull_lift"]
    pnl = sim["pull_nolift"]
    pts = {}
    for pid, p in sorted(sim["cfd_points"].items()):
        pts[pid] = {
            k: round(float(p[k]), 6)
            for k in ("Fz_N", "Fx_N", "Fy_N", "Q_Nm", "P_cv", "eta_pct", "Q_pk2pk_Nm")
            if k in p and p[k] is not None
        }
    return {
        "data_source": sim["data_source"],
        "engine_peak_cv": sim["engine_peak_cv"],
        "lap": {
            "lap_time_s": lap["lap_time_s"],
            "vmax_kmh": lap["vmax_kmh"],
            "vmax_eq_kmh": lap["vmax_eq_kmh"],
            "vmax_lap_kmh": lap["vmax_lap_kmh"],
            "length_m": lap["length_m"],
            "boa1_s": lap.get("boa1_s"),
            "boa2_s": lap.get("boa2_s"),
        },
        "pull_lift": {
            "t_0_100_s": pl["t_0_100_s"],
            "t_0_120_s": pl["t_0_120_s"],
            "s_0_120_m": pl["s_0_120_m"],
            "t_65_120_s": pl["t_65_120_s"],
            "s_65_120_m": pl["s_65_120_m"],
            "vmax_kmh": pl["vmax_kmh"],
            "rpm_eng_vmax": pl["rpm_eng_vmax"],
        },
        "pull_nolift": {
            "t_0_120_s": pnl["t_0_120_s"],
            "s_0_120_m": pnl["s_0_120_m"],
        },
        "points": pts,
    }


def _assert_snapshots_identical(actual: dict, expected: dict, label: str) -> None:
    assert actual["data_source"] == expected["data_source"], f"{label}: data_source mismatch"
    assert abs(actual["engine_peak_cv"] - expected["engine_peak_cv"]) <= 1e-6, f"{label}: peak_cv mismatch"
    for sec in ("lap", "pull_lift", "pull_nolift"):
        for k, exp_v in expected[sec].items():
            act_v = actual[sec].get(k)
            if exp_v is None:
                assert act_v is None, f"{label}.{sec}.{k}: expected None, got {act_v}"
            else:
                assert act_v is not None and abs(float(act_v) - float(exp_v)) <= 1e-6, (
                    f"{label}.{sec}.{k}: expected {exp_v}, got {act_v}"
                )
    for pid, exp_pt in expected["points"].items():
        assert pid in actual["points"], f"{label}: missing point {pid}"
        act_pt = actual["points"][pid]
        for k, exp_v in exp_pt.items():
            act_v = act_pt[k]
            assert abs(float(act_v) - float(exp_v)) <= 1e-5, (
                f"{label}.points.{pid}.{k}: expected {exp_v}, got {act_v}"
            )


def test_golden_baseline_exact_reproduction():
    assert GOLDEN_PATH.exists(), f"Missing golden baseline file: {GOLDEN_PATH}"
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    cache = CFDCacheManager()
    ex = get_examples_dir()
    cfg = copy.deepcopy(DEFAULT_SIM_CONFIG)
    mat = copy.deepcopy(STANDARD_CFD_MATRIX)

    checked = 0
    for key, entry in golden["propellers"].items():
        fp = ex / entry["filename"]
        if not fp.exists():
            # Allow CI runners without local-only gitignored proprietary STEP files to still verify F125_OPT_V2
            if key == "F125_OPT_V2":
                pytest.fail(f"Mandatory reference propeller missing: {fp}")
            continue
        pd = load_propeller_file(str(fp))
        assert pd["geom_hash"] == entry["geom_hash"], f"{key}: geometry hash changed!"

        snap_est = _extract_snapshot(run_full_physics_suite(pd, {}, mat, cfg))
        _assert_snapshots_identical(snap_est, entry["rapida_surrogate"], f"{key}[rapida_surrogate]")

        cfd_known = cache.get_all_known_points_for_prop(pd)
        snap_cfd = _extract_snapshot(run_full_physics_suite(pd, cfd_known, mat, cfg))
        _assert_snapshots_identical(snap_cfd, entry["completa_cached"], f"{key}[completa_cached]")
        checked += 1

    assert checked >= 1


def test_easy_and_pro_produce_identical_numbers():
    from PySide6.QtWidgets import QApplication
    from src.ui.main_window import KaioScaleMainWindow

    app = QApplication.instance() or QApplication([])
    win = KaioScaleMainWindow(lang="it", autoload_default=True)
    for _ in range(4):
        app.processEvents()

    # Pro standard simulation
    win.set_ui_mode("pro", animate=False)
    win._run_fast_physics(switch_tab=False)
    pro_snap = _extract_snapshot(win._last_sim_results)

    # Easy 'Gara Standard UIM F125' scenario on exact same propeller & default parameters
    win.set_ui_mode("easy", animate=False)
    win._run_easy_scenario("race_standard")
    easy_snap = _extract_snapshot(win._last_sim_results)

    _assert_snapshots_identical(easy_snap, pro_snap, "Easy_vs_Pro[F125_OPT_V2]")
    win.close()
