"""
Automated End-to-End Validation Test Suite for KaioScale (UIM F125 Hydro GP).
Verifies geometry metrology, unconditional closed-hub CFD invariant, OpenFOAM cache targets,
calibrated lap / Vmax / 0-120 + lift dynamics, unseen surrogate estimator, diagnostics,
exports (STL/STEP/PDF/CSV/JSON), offline licensing, and Qt6 GUI launch.
"""
import copy
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import pytest

from src.core.constants import DEFAULT_SIM_CONFIG, STANDARD_CFD_MATRIX, VALIDATION_TARGETS
from src.core.config import get_examples_dir
from src.core.licensing import generate_offline_key, get_machine_fingerprint, verify_license_key
from src.geometry.step_loader import load_propeller_file
from src.geometry.stl_export import export_aligned_stl, build_optimized_params_from_metrology
from src.geometry.parametric_builder import generate_parametric_propeller
from src.cfd.case_generator import create_openfoam_v2412_case
from src.cfd.runner import CFDCacheManager
from src.physics import run_full_physics_suite
from src.export import export_results_csv, export_results_json, export_results_pdf


@pytest.fixture(scope="module")
def cache():
    return CFDCacheManager()


@pytest.fixture(scope="module")
def ref_props():
    ex = get_examples_dir()
    out = {"opt_v2": load_propeller_file(str(ex / "F125_OPT_V2.step"))}
    if (ex / "USA.stp").exists():
        out["usa"] = load_propeller_file(str(ex / "USA.stp"))
    if (ex / "B-004-2.stp").exists():
        out["b004_2"] = load_propeller_file(str(ex / "B-004-2.stp"))
    return out


def test_metrology_and_hub_orientation(ref_props):
    m_opt = ref_props["opt_v2"]["metrology"]

    assert 166.0 <= m_opt["D_mm"] <= 169.0
    assert m_opt["n_blades"] == 3 and m_opt["rotation"] == "LH"
    assert abs(m_opt["pitch_chord_07_in"] - 10.37) < 0.25
    assert abs(m_opt["EAR"] - 0.445) < 0.02

    if "usa" in ref_props:
        m_usa = ref_props["usa"]["metrology"]
        assert m_usa["hub_bore_mm"] == 0.0
        assert abs(m_usa["EAR"] - 0.384) < 0.02

    if "b004_2" in ref_props:
        m_b04 = ref_props["b004_2"]["metrology"]
        assert 14.0 <= m_b04["hub_bore_mm"] <= 17.5
        assert m_b04["pitch_entry_07_in"] < 9.0
        assert m_b04["pitch_chord_07_in"] < 10.0


def test_mandatory_closed_hub_cfd_invariant(tmp_path, ref_props):
    case_dir = str(tmp_path / "cfd_closed_hub_test")
    sample_prop = ref_props.get("b004_2") or ref_props["opt_v2"]
    create_openfoam_v2412_case(
        case_dir=case_dir,
        aligned_tris_mm=sample_prop["aligned_tris_mm"],
        speed_kmh=128.0,
        rpm_prop=9000.0,
        n_procs=4,
        end_time_s=0.004,
        waterline_y_m=0.0,
        yaw_deg=0.0,
        mesh_quality="bozza",
    )
    stl_p = Path(case_dir) / "constant" / "triSurface" / "propeller.stl"
    assert stl_p.exists() and stl_p.stat().st_size > 10000

    # Verify vertices inside bore radius (r < 5 mm) exist at both hub ends (plugged axially!)
    z_near_axis = []
    for line in stl_p.read_text(encoding="ascii", errors="ignore").splitlines():
        s = line.strip()
        if s.startswith("vertex "):
            _, xs, ys, zs = s.split()
            r = (float(xs) ** 2 + float(ys) ** 2) ** 0.5
            if r < 0.002:
                z_near_axis.append(float(zs))
    assert len(z_near_axis) >= 6, "Hub bore center plug missing in exported OpenFOAM STL!"
    assert max(z_near_axis) - min(z_near_axis) > 0.025, "Hub bore must be plugged at BOTH front and rear faces!"


def test_cfd_validation_targets_and_physics(cache, ref_props):
    cfg = copy.deepcopy(DEFAULT_SIM_CONFIG)
    sims = {}

    for key, pd in ref_props.items():
        cfd = cache.get_all_known_points_for_prop(pd)
        assert len(cfd) == 5, f"Expected 5 verified CFD points for {key}"

        targ = VALIDATION_TARGETS[key]
        assert abs(cfd["A_highJ"]["Fz_N"] - targ["A_Fz_N"]) < 0.5
        assert abs(cfd["A_highJ"]["Q_Nm"] - targ["A_Q_Nm"]) < 0.2
        assert abs(cfd["A_highJ"]["eta_pct"] - targ["A_eta_pct"]) < 0.2
        assert abs(cfd["B_midJ"]["Fz_N"] - targ["B_Fz_N"]) < 0.5
        assert abs(cfd["E_lift45"]["Fz_N"] - targ["E_Fz_N"]) < 0.5
        assert abs(cfd["E_lift45"]["Q_Nm"] - targ["E_Q_Nm"]) < 0.2

        sim = run_full_physics_suite(pd, cfd, STANDARD_CFD_MATRIX, cfg)
        assert sim["data_source"] == "cfd_real"
        sims[key] = sim

        # Check Vmax, Lap Time, and 0-120 Lift accuracy vs reference targets
        assert abs(sim["lap"]["vmax_kmh"] - targ["vmax_kmh"]) <= 0.8
        assert abs(sim["lap"]["lap_time_s"] - targ["lap_s"]) <= 0.9
        t_lift = sim["pull_lift"]["t_0_120_s"]
        assert t_lift is not None and abs(t_lift - targ["t_0_120_lift_s"]) <= 1.2
        # Optimal lift must substantially beat fixed 0-cm height on standing launch
        t_nolift = sim["pull_nolift"]["t_0_120_s"]
        assert t_nolift is None or t_nolift > t_lift + 1.5

    if {"opt_v2", "usa", "b004_2"}.issubset(sims):
        # Strict performance ordering checks
        assert sims["opt_v2"]["lap"]["lap_time_s"] < sims["usa"]["lap"]["lap_time_s"] < sims["b004_2"]["lap"]["lap_time_s"]
        assert sims["opt_v2"]["lap"]["vmax_kmh"] > sims["usa"]["lap"]["vmax_kmh"] > sims["b004_2"]["lap"]["vmax_kmh"]
        assert sims["opt_v2"]["pull_lift"]["t_0_120_s"] < sims["b004_2"]["pull_lift"]["t_0_120_s"] < sims["usa"]["pull_lift"]["t_0_120_s"]

        # Automatic diagnosis must flag B-004-2 as SCARICA with pitch/cup +0.8..1.0 in advice
        diag_b = sims["b004_2"]["diagnosis_it"]
        assert diag_b["status_code"] == "SCARICA"
        assert "0.8" in " ".join(diag_b["recommendations"])


def test_unseen_geometry_surrogate_and_parametric_generation(tmp_path):
    params = build_optimized_params_from_metrology(
        {"D_mm": 165.0, "pitch_chord_07_in": 9.77, "EAR": 0.418, "hub_od_mm": 29.0, "hub_bore_mm": 15.3},
        actual_rpm_eng=14450.0,
    )
    gen = generate_parametric_propeller(params, str(tmp_path), "UNSEEN_CUSTOM_PROP")
    assert Path(gen["step_path"]).exists() and Path(gen["stl_path"]).exists()

    pd_new = load_propeller_file(gen["step_path"])
    sim_est = run_full_physics_suite(pd_new, {}, STANDARD_CFD_MATRIX, DEFAULT_SIM_CONFIG)
    assert sim_est["data_source"] == "estimate"
    assert 120.0 <= sim_est["lap"]["vmax_kmh"] <= 145.0
    assert 35.0 <= sim_est["lap"]["lap_time_s"] <= 43.0
    assert "STIMA" in sim_est["diagnosis_it"]["bullets"][-1]


def test_user_parameter_sensitivity(cache, ref_props):
    pd = ref_props["opt_v2"]
    cfd = cache.get_all_known_points_for_prop(pd)

    base_sim = run_full_physics_suite(pd, cfd, STANDARD_CFD_MATRIX, DEFAULT_SIM_CONFIG)

    heavy_cfg = copy.deepcopy(DEFAULT_SIM_CONFIG)
    heavy_cfg["mass_kg"] = 230.0
    heavy_cfg["water_state"] = "choppy"
    heavy_cfg["wave_height_m"] = 0.14
    heavy_cfg["choppy_aeration"] = 0.08
    heavy_sim = run_full_physics_suite(pd, cfd, STANDARD_CFD_MATRIX, heavy_cfg)

    assert heavy_sim["lap"]["lap_time_s"] > base_sim["lap"]["lap_time_s"]
    assert heavy_sim["lap"]["vmax_kmh"] < base_sim["lap"]["vmax_kmh"]

    custom_track_cfg = copy.deepcopy(DEFAULT_SIM_CONFIG)
    custom_track_cfg["circuit_mode"] = "custom"
    custom_track_cfg["custom_circuit_length_m"] = 950.0
    custom_sim = run_full_physics_suite(pd, cfd, STANDARD_CFD_MATRIX, custom_track_cfg)
    assert custom_sim["lap"]["length_m"] == 950.0


def test_exports_stl_csv_json_pdf(tmp_path, cache, ref_props):
    pd = ref_props["opt_v2"]
    cfd = cache.get_all_known_points_for_prop(pd)
    sim = run_full_physics_suite(pd, cfd, STANDARD_CFD_MATRIX, DEFAULT_SIM_CONFIG)

    stl_out = export_aligned_stl(pd, str(tmp_path / "opt_aligned.stl"), close_hub=False)
    csv_out = export_results_csv(str(tmp_path / "opt.csv"), pd, sim, STANDARD_CFD_MATRIX, DEFAULT_SIM_CONFIG)
    json_out = export_results_json(str(tmp_path / "opt.json"), pd, sim, [{"name": "F125_OPT_V2", "sim": sim}], DEFAULT_SIM_CONFIG)
    pdf_out = export_results_pdf(str(tmp_path / "opt.pdf"), pd, sim, [{"name": "F125_OPT_V2", "prop_data": pd, "sim": sim}], DEFAULT_SIM_CONFIG)

    for fp in (stl_out, csv_out, json_out, pdf_out):
        assert Path(fp).exists() and Path(fp).stat().st_size > 1000
    assert Path(pdf_out).read_bytes().startswith(b"%PDF-1.")


def test_offline_licensing():
    mid = get_machine_fingerprint()
    key = generate_offline_key(mid, "TEST_USER")
    assert verify_license_key(key, "TEST_USER", mid)[0] is True
    assert verify_license_key(key, "WRONG_USER", mid)[0] is False
    assert verify_license_key("KS-AAAA-BBBB-CCCC-DDDD", "TEST_USER", mid)[0] is False


def test_gui_offscreen_smoke():
    from PySide6.QtWidgets import QApplication
    from src.ui.main_window import KaioScaleMainWindow
    app = QApplication.instance() or QApplication([])
    win = KaioScaleMainWindow(lang="it", autoload_default=True)
    win._load_all_3_examples_into_comparison()
    assert win.tabs.count() == 6
    assert len(win._comparison_items) >= 1
    for i in range(win.tabs.count()):
        win.tabs.setCurrentIndex(i)
        app.processEvents()
    win.close()


def test_intel_hypervisor_virtualization_detection(monkeypatch):
    from src.cfd import environment as env_mod

    # 1. Active WSL2 immediately confirms virtualization even on masked Intel WMI
    ok_wsl, _ = env_mod.detect_virtualization_status(wsl_ready=True)
    assert ok_wsl is True

    # 2. Intel WMI masked case: IsProcessorFeaturePresent(21)==0, VirtualizationFirmwareEnabled=False, HypervisorPresent=True
    monkeypatch.setattr(env_mod.ctypes.windll.kernel32, "IsProcessorFeaturePresent", lambda _feat: 0)
    monkeypatch.setattr(env_mod.subprocess, "check_output", lambda *a, **kw: "HP=True;VF=False\n")
    ok_intel, msg_intel = env_mod.detect_virtualization_status(wsl_ready=False)
    assert ok_intel is True and "Hypervisor" in msg_intel

    # 3. Real disabled case: all signals False -> returns False cleanly
    class _FakeCompleted:
        stdout = "Host Name: TEST"
    monkeypatch.setattr(env_mod.subprocess, "check_output", lambda *a, **kw: "HP=False;VF=False\n")
    monkeypatch.setattr(env_mod.subprocess, "run", lambda *a, **kw: _FakeCompleted())
    ok_off, _ = env_mod.detect_virtualization_status(wsl_ready=False)
    assert ok_off is False


def test_no_repeated_opt_stacking_and_comparison_preservation(tmp_path):
    from PySide6.QtWidgets import QApplication
    from src.geometry.stl_export import canonical_opt_stem
    from src.ui.main_window import KaioScaleMainWindow

    assert canonical_opt_stem("USA") == "USA_OPT"
    assert canonical_opt_stem("USA_OPT") == "USA_OPT"
    assert canonical_opt_stem("USA_OPT_OPT_F125_OPT") == "USA_OPT"

    app = QApplication.instance() or QApplication([])
    win = KaioScaleMainWindow(lang="it", autoload_default=False)
    ex = get_examples_dir()
    base_file = ex / "USA.stp" if (ex / "USA.stp").exists() else (ex / "F125_OPT_V2.step")
    expected_opt = canonical_opt_stem(base_file.stem)
    win._load_prop_path(str(base_file), auto_sim=True)

    # Generate optimized variant 3 times repeatedly -> name stays canonical, geometry stays stable
    win._generate_and_load_optimized()
    assert win._prop_data["name"] == expected_opt
    p_first = win._prop_data["metrology"]["pitch_chord_07_in"]
    win._generate_and_load_optimized()
    win._generate_and_load_optimized()
    assert win._prop_data["name"] == expected_opt
    assert abs(win._prop_data["metrology"]["pitch_chord_07_in"] - p_first) < 0.05

    # Ensure active custom/optimized propeller is NEVER wiped when loading the reference propellers!
    win._add_current_to_comparison()
    win._load_all_3_examples_into_comparison()
    names = [c["name"] for c in win._comparison_items]
    assert expected_opt in names
    assert "F125_OPT_V2" in names
    win.close()


def test_wsl_setup_powershell_syntax_and_wizard():
    import subprocess
    ps_file = ROOT / "installer" / "setup_wsl_openfoam.ps1"
    assert ps_file.exists()
    chk = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            (
                f"$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile('{str(ps_file)}',[ref]$null,[ref]$e); "
                "if ($e.Count -gt 0) { $e; exit 1 }"
            ),
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert chk.returncode == 0, chk.stderr

    from PySide6.QtWidgets import QApplication
    from src.ui.widgets.env_wizard import EnvironmentWizardDialog
    app = QApplication.instance() or QApplication([])
    dlg = EnvironmentWizardDialog(lang="it")
    assert dlg._resolve_wsl_script_path().exists()
    dlg.close()


def test_cfd_runner_scripts_wsl_resume_singlecore_and_dynamic_ami(tmp_path, ref_props):
    from src.cfd.environment import write_case_runner_script
    from src.cfd.runner import _has_complete_mesh, _can_resume_case, _collect_failure_diagnostics
    from src.core.config import save_preset_json, load_preset_json

    wsl_backend = {
        "active_backend": "wsl2",
        "wsl_openfoam": {"distro": "KaioScale-Ubuntu", "wsl_exe": "wsl.exe", "wsl_user": "root"},
    }

    # 1. WSL2 fresh mesh + multi-core: must allow root OpenMPI and include all stages
    c1 = str(tmp_path / "wsl fresh case")
    os.makedirs(c1, exist_ok=True)
    bt1, cmd1 = write_case_runner_script(c1, wsl_backend, reuse_mesh=False, is_resuming=False, n_procs=6)
    sh1 = (Path(c1) / "run_wsl.sh").read_text(encoding="utf-8")
    assert bt1 == "wsl2" and "-u" in cmd1 and "root" in cmd1
    assert "OMPI_ALLOW_RUN_AS_ROOT=1" in sh1 and "--allow-run-as-root" in sh1
    assert "blockMesh" in sh1 and "snappyHexMesh" in sh1 and "decomposePar -force" in sh1

    # 2. WSL2 reused mesh (Point B/C): MUST NOT have empty 'if ... then fi' syntax error!
    c2 = str(tmp_path / "wsl reuse case")
    os.makedirs(c2, exist_ok=True)
    write_case_runner_script(c2, wsl_backend, reuse_mesh=True, is_resuming=False, n_procs=6)
    sh2 = (Path(c2) / "run_wsl.sh").read_text(encoding="utf-8")
    assert "blockMesh" not in sh2 and "if [ ! -d \"constant/polyMesh\"" not in sh2
    assert "setFields" in sh2 and "decomposePar -force" in sh2 and "--allow-run-as-root" in sh2

    # 3. WSL2 resume after pause: MUST NOT wipe saved processor* folders via setFields/decomposePar!
    c3 = str(tmp_path / "wsl resume case")
    os.makedirs(c3, exist_ok=True)
    write_case_runner_script(c3, wsl_backend, reuse_mesh=True, is_resuming=True, n_procs=6)
    sh3 = (Path(c3) / "run_wsl.sh").read_text(encoding="utf-8")
    assert "setFields" not in sh3 and "decomposePar" not in sh3 and "interFoam -parallel" in sh3

    # 4. Single-core (n_procs=1): serial interFoam without decomposePar/mpirun
    c4 = str(tmp_path / "wsl serial case")
    os.makedirs(c4, exist_ok=True)
    write_case_runner_script(c4, wsl_backend, reuse_mesh=False, is_resuming=False, n_procs=1)
    sh4 = (Path(c4) / "run_wsl.sh").read_text(encoding="utf-8")
    assert "decomposePar" not in sh4 and "mpirun" not in sh4 and "interFoam > log.interFoam" in sh4

    # 5. Complete mesh vs corrupt partial mesh check + resume detection
    part_dir = tmp_path / "partial_mesh"
    (part_dir / "constant" / "polyMesh").mkdir(parents=True)
    (part_dir / "constant" / "polyMesh" / "boundary").write_text("inletWater outlet", encoding="utf-8")
    assert _has_complete_mesh(str(part_dir)) is False
    (part_dir / "constant" / "polyMesh" / "boundary").write_text("propeller AMI1 AMI2", encoding="utf-8")
    assert _has_complete_mesh(str(part_dir)) is True
    assert _can_resume_case(str(part_dir), 4) is False

    # 6. Dynamic AMI sizing for larger propeller (D=210 mm -> scaled 1.25x)
    big_tris = ref_props["opt_v2"]["aligned_tris_mm"] * 1.25
    big_case = str(tmp_path / "big_prop_case")
    create_openfoam_v2412_case(big_case, big_tris, n_procs=4, end_time_s=0.001, mesh_quality="bozza")
    shm_txt = (Path(big_case) / "system" / "snappyHexMeshDict").read_text(encoding="utf-8")
    import re as _re
    m_rad = _re.search(r"amiCylinder[\s\S]*?radius\s+([0-9.]+);", shm_txt)
    assert m_rad is not None and float(m_rad.group(1)) > 0.120

    # 7. Failure diagnostic extractor picks actual failing log
    (part_dir / "log.snappyHexMesh").write_text("--> FOAM FATAL ERROR: bad surface\n", encoding="utf-8")
    diag = _collect_failure_diagnostics(str(part_dir))
    assert "log.snappyHexMesh" in diag and "FOAM FATAL ERROR" in diag

    # 8. Preset save without optional matrix argument must not raise TypeError
    pr = str(tmp_path / "test_preset.json")
    save_preset_json(pr, DEFAULT_SIM_CONFIG)
    cfg_back, _ = load_preset_json(pr)
    assert cfg_back["mass_kg"] == DEFAULT_SIM_CONFIG["mass_kg"]


def test_v2_bugfixes_radial_table_sim_log_lap_consistency_and_themes():
    """
    Regression suite for all 4 v2.0.0 reported UI/data bugs + Apple HIG theming:
      1. Radial pitch/chord table in Tab 1 shows real non-zero pitches (> 8.0"), never 0.00".
      2. Tab 3 simulation log_tail is populated after rapid/cached simulation completes.
      3. Tab 4 KPI lap time and Tab 5 Comparison lap time match identically for the same propeller.
      4. Dark/Light theme switching + Reduce Motion toggle work seamlessly.
    """
    from PySide6.QtWidgets import QApplication
    from src.ui.design_tokens import get_theme_manager
    from src.ui.main_window import KaioScaleMainWindow

    app = QApplication.instance() or QApplication([])
    tm = get_theme_manager()
    tm.set_reduce_motion(True)

    win = KaioScaleMainWindow(lang="it", autoload_default=True)
    win._load_all_3_examples_into_comparison()

    # 1. Exact required Italian tab names
    nav_labels = [b.text() for b in win.tabs.nav._buttons]
    assert nav_labels == [
        "1. Elica",
        "2. Parametri",
        "3. Simulazione",
        "4. Risultati",
        "5. Confronto",
        "6. Export",
    ]

    # 2. Radial sections table in Tab 1 must have real non-zero pitch values
    tbl_s = win.tab_prop.tbl_sections
    assert tbl_s.rowCount() >= 5
    pitches = []
    for r in range(tbl_s.rowCount()):
        p_ch = float(tbl_s.item(r, 2).text().replace('"', "").strip())
        p_in = float(tbl_s.item(r, 3).text().replace('"', "").strip())
        p_ex = float(tbl_s.item(r, 4).text().replace('"', "").strip())
        pitches.append((p_ch, p_in, p_ex))
    assert any(p[0] > 8.0 and p[1] > 7.5 and p[2] > 8.0 for p in pitches), f"Radial pitches stuck at zero: {pitches}"

    # 3. Tab 3 log must NOT be empty after rapid/cached simulation completes
    assert "F125_OPT_V2" in win.tab_sim.log_tail.toPlainText()
    assert "GIRO" in win.tab_sim.log_tail.toPlainText()

    # 4. Tab 4 KPI lap time MUST identically match Tab 5 Comparison lap time for active prop
    kpi_lap_txt = win.tab_res._kpis["lap"].lbl_value.text().strip()
    cmp_tbl = win.tab_cmp.tbl_cmp
    matched_row = None
    for r in range(cmp_tbl.rowCount()):
        if cmp_tbl.item(r, 0).text().strip() == win._prop_data["name"]:
            matched_row = r
            break
    assert matched_row is not None
    cmp_lap_txt = cmp_tbl.item(matched_row, 9).text().strip()
    assert kpi_lap_txt == cmp_lap_txt, f"KPI lap ({kpi_lap_txt}) != Comparison lap ({cmp_lap_txt})"

    # 5. Live Dark / Light theme switch + Reduce Motion
    tm.set_mode("light")
    assert tm.palette.is_dark is False
    tm.set_mode("dark")
    assert tm.palette.is_dark is True
    assert tm.reduce_motion is True
    assert tm.duration(300) == 0  # reduce_motion active
    tm.set_reduce_motion(False)
    assert tm.reduce_motion is False
    tm.set_mode("auto")
    win.close()


def test_windows_native_openfoam_installer_and_msmpi_fallback(tmp_path):
    import subprocess
    from src.cfd.environment import write_case_runner_script

    ps_win = ROOT / "installer" / "setup_openfoam_windows.ps1"
    assert ps_win.exists()
    chk = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            (
                f"$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile('{str(ps_win)}',[ref]$null,[ref]$e); "
                "if ($e.Count -gt 0) { $e; exit 1 }"
            ),
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert chk.returncode == 0, chk.stderr

    # Verify Windows Native script falls back gracefully to serial interFoam when MS-MPI is absent
    case_dir = str(tmp_path / "win_serial_case")
    os.makedirs(case_dir, exist_ok=True)
    win_no_mpi = {
        "active_backend": "windows_native",
        "windows_openfoam": {"available": True, "of_root": "C:\\OpenFOAM\\v2412", "has_msmpi": False},
    }
    bt, _cmd = write_case_runner_script(case_dir, win_no_mpi, reuse_mesh=False, is_resuming=False, n_procs=8)
    bat = (Path(case_dir) / "run_win.bat").read_text(encoding="utf-8")
    assert bt == "windows_native"
    assert "chcp 65001" in bat
    assert "mpiexec" not in bat and "interFoam > log.interFoam" in bat

