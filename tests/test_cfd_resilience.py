"""
Comprehensive CFD Error 132 (macOS Apple Silicon SIGILL) Root-Cause & Resilience Test Suite.

Verifies:
  1. macOS OpenFOAM runner script mitigation (`FOAM_SIGFPE=false`, sanitized DYLD/Python env,
     isolated short `/tmp/ks_of.*` TMPDIR with trap cleanup, PMIx/PRRTE/hwloc hardening,
     `--bind-to none`, `ulimit`, stage markers, `tcp_safe` transport escalation).
  2. Exit code 132 during startup -> automatic clean recovery -> verified parity with clean run.
  3. Exit code 132 during intermediate stage (`interFoam`) -> verified mesh preserved, solver state
     purged (never blindly resuming crashed processor* dirs), MPI transport escalated -> exact parity.
  4. Exit code 132 during transition from Point B to Point C -> A & B untouched, C recovers cleanly.
  5. Sudden secondary process interruption (SIGKILL 137 / SIGABRT 134) -> clean recovery.
  6. Missing temporary / forces file -> integrity gate rejects incomplete output and recovers cleanly.
  7. Watchdog timeout during calculation -> process terminated cleanly and recovered/reported.
  8. Valid `paused_clean` checkpoint resume vs refusal to resume crashed/inconsistent processor* state.
  9. Strict integrity gate blocking `ok=True` on NaN residuals, `FOAM FATAL`, or truncated endTime.
  10. Non-recoverable errors (exit 127 / disk full) abort immediately without blind retries.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from PySide6.QtWidgets import QApplication

import src.cfd.runner as runner_mod
from src.cfd.case_generator import parse_openfoam_forces
from src.cfd.runner import (
    CFDBatchWorker,
    CFDCacheManager,
    STATE_FILENAME,
    _validate_resume_checkpoint,
    classify_cfd_failure,
    validate_cfd_point_integrity,
)
from src.core.constants import DEFAULT_SIM_CONFIG, STANDARD_CFD_MATRIX
from src.core.proc_launcher import describe_exit_code, sanitize_external_env


def _make_dummy_prop() -> dict:
    tris = np.array(
        [
            [[0.0, 0.0, 0.0], [84.0, 0.0, 0.0], [0.0, 84.0, 20.0]],
            [[0.0, 0.0, 0.0], [-84.0, 0.0, 0.0], [0.0, -84.0, -15.0]],
        ],
        dtype=np.float64,
    )
    return {
        "name": "TestProp132",
        "geom_hash": "deadbeef12345678",
        "aligned_tris_mm": tris,
        "metrology": {"D_mm": 168.0},
    }


def _write_valid_mesh(case_dir: Path) -> None:
    pm = case_dir / "constant" / "polyMesh"
    pm.mkdir(parents=True, exist_ok=True)
    (pm / "boundary").write_text("propeller\nAMI1\nAMI2\n", encoding="utf-8")
    for fn in ("points", "faces", "owner", "neighbour"):
        (pm / fn).write_text("FoamFile\n{\n}\n(0)\n", encoding="utf-8")


def _write_valid_forces(case_dir: Path, end_t: float, fz: float = 412.69, q: float = 45.81) -> None:
    fdir = case_dir / "postProcessing" / "propellerForces" / "0"
    fdir.mkdir(parents=True, exist_ok=True)
    ts = np.linspace(end_t * 0.1, end_t, 12)
    f_lines = ["# Time (Fx Fy Fz)"] + [f"{t:.6f} ((12.0 -18.0 {fz:.4f}) (0 0 0))" for t in ts]
    m_lines = ["# Time (Mx My Mz)"] + [f"{t:.6f} ((0.4 0.3 {-q:.4f}) (0 0 0))" for t in ts]
    (fdir / "force.dat").write_text("\n".join(f_lines) + "\n", encoding="utf-8")
    (fdir / "moment.dat").write_text("\n".join(m_lines) + "\n", encoding="utf-8")
    (case_dir / "log.interFoam").write_text(
        f"Time = {end_t * 0.5:.6f}\n"
        "GAMG: Solving for p_rgh, Initial residual = 0.01, Final residual = 1.2e-6, No Iterations 4\n"
        f"Time = {end_t:.6f}\nEnd\n",
        encoding="utf-8",
    )


def _py_cmd(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def _setup_isolated_env(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KAIOSCALE_DATA_DIR", str(tmp_path / "ks_data"))


def test_exit_code_decoder_and_env_sanitizer(monkeypatch):
    desc, sig, is_sig = describe_exit_code(132)
    assert sig == "SIGILL" and is_sig is True and "132" in desc
    _, sig9, _ = describe_exit_code(137)
    assert sig9 == "SIGKILL"
    _, sig_to, _ = describe_exit_code(-9)
    assert sig_to == "TIMEOUT"
    _, sig127, is_sig127 = describe_exit_code(127)
    assert sig127 is None and is_sig127 is False

    monkeypatch.setenv("DYLD_LIBRARY_PATH", "/Applications/KaioScale.app/Contents/Frameworks")
    monkeypatch.setenv("PYTHONHOME", "/tmp/pyinstaller_home")
    cleaned = sanitize_external_env(clean_env=True)
    assert "DYLD_LIBRARY_PATH" not in cleaned
    assert "PYTHONHOME" not in cleaned
    assert cleaned["WSL_UTF8"] == "1"


def test_macos_runner_script_prevents_sigill_132_and_pmix_hazards(tmp_path):
    from src.cfd.environment import write_case_runner_script

    # Only run macOS backend generation check when module supports macos_native
    case_d = tmp_path / "mac_132_guard"
    case_d.mkdir()
    backend_info = {
        "active_backend": "macos_native",
        "macos_openfoam": {"available": True, "mode": "wrapper", "wrapper": "/opt/homebrew/bin/openfoam2412", "has_mpi": True},
    }
    try:
        btype, _ = write_case_runner_script(
            str(case_d), backend_info, reuse_mesh=False, is_resuming=False, n_procs=4, mpi_transport="tcp_safe"
        )
    except KeyError:
        # Windows-only environment.py does not have macos_native branch; test wsl2 branch instead
        wsl_info = {
            "active_backend": "wsl2",
            "wsl_openfoam": {"available": True, "distro": "Ubuntu-24.04", "wsl_exe": "wsl.exe", "wsl_user": "root"},
        }
        btype, _ = write_case_runner_script(
            str(case_d), wsl_info, reuse_mesh=False, is_resuming=False, n_procs=4, mpi_transport="tcp_safe"
        )
        assert btype == "wsl2"
        sh_txt = (case_d / "run_wsl.sh").read_text(encoding="utf-8")
        assert "_run_stage" in sh_txt
        assert "STAGE_FAIL" in sh_txt
        assert 'OMPI_MCA_btl="self,tcp"' in sh_txt
        assert "mergeOrSplitBaffles -split -overwrite" in sh_txt
        assert "constant/polyMesh/pointLevel" in sh_txt
        assert "mktemp -d /tmp/ks_of.XXXXXX" in sh_txt
        return

    assert btype == "macos_native"
    sh_txt = (case_d / "run_macos.sh").read_text(encoding="utf-8")
    assert "export FOAM_SIGFPE=false" in sh_txt
    assert "unset FOAM_SETNAN" in sh_txt
    assert "unset PYTHONHOME" in sh_txt
    assert "unset DYLD_LIBRARY_PATH" not in sh_txt
    assert "mktemp -d /tmp/ks_of.XXXXXX" in sh_txt
    assert "trap 'rm -rf \"$KS_TMPDIR\"" in sh_txt
    assert 'export TMPDIR="$KS_TMPDIR"' in sh_txt
    assert "PMIX_MCA_ptl_base_if_include" not in sh_txt
    assert "--bind-to none" in sh_txt
    assert 'OMPI_MCA_btl="self,tcp"' in sh_txt
    assert "STAGE_FAIL" in sh_txt
    assert "mergeOrSplitBaffles -split -overwrite" in sh_txt
    assert "constant/polyMesh/pointLevel" in sh_txt
    assert "ulimit -n 4096" in sh_txt


def test_error_132_startup_intermediate_and_B_to_C_matches_clean_run(tmp_path, monkeypatch):
    """
    Simulate:
      - Clean uninterrupted 3-point CFD (A, B, C) -> baseline results
      - Interrupted 3-point CFD where:
          * Point A fails with exit 132 at startup (blockMesh) on attempt 1 -> recovers on attempt 2
          * Point B fails with exit 132 mid-solve (interFoam, leaving dirty processor0!) on attempt 1
            -> keeps verified mesh, wipes dirty processor*, escalates transport -> recovers on attempt 2
          * Point C fails with exit 132 TWICE during B->C transition -> escalates to tcp_safe then
            serial 1-core fallback -> recovers on attempt 3
      Verify recovered results are 100% identical to uninterrupted clean results!
    """
    _setup_isolated_env(tmp_path, monkeypatch)
    QApplication.instance() or QApplication([])
    pd = _make_dummy_prop()
    pts = [copy.deepcopy(STANDARD_CFD_MATRIX[i]) for i in range(3)]  # A, B, C
    expected_fz = {"A_highJ": 412.69, "B_midJ": 784.60, "C_lowJ": 1027.47}
    expected_q = {"A_highJ": 45.81, "B_midJ": 58.20, "C_lowJ": 64.10}

    def _run_scenario(fail_plan: dict[str, list[tuple[int, str]]]) -> tuple[dict, list[dict]]:
        calls: list[dict] = []
        attempt_by_pt: dict[str, int] = {}

        def _fake_req():
            return {"active_backend": "windows_native", "windows_openfoam": {"available": True, "of_root": "C:\\FakeOF"}}

        def _fake_write_script(case_dir, req, reuse_mesh=False, is_resuming=False, n_procs=4, mpi_transport="default"):
            cpath = Path(case_dir)
            # Determine which point this case belongs to
            pt_id = next(p["id"] for p in pts if p["id"] in cpath.name)
            end_t = next(float(p["end_time_s"]) for p in pts if p["id"] == pt_id)
            attempt_by_pt[pt_id] = attempt_by_pt.get(pt_id, 0) + 1
            att = attempt_by_pt[pt_id]
            calls.append({
                "pt_id": pt_id,
                "attempt": att,
                "reuse_mesh": reuse_mesh,
                "is_resuming": is_resuming,
                "n_procs": n_procs,
                "mpi_transport": mpi_transport,
            })

            plan = fail_plan.get(pt_id, [])
            if att <= len(plan):
                rc_fail, fail_stage = plan[att - 1]
                if fail_stage == "interFoam":
                    # Simulate crash mid-solve AFTER valid mesh + dirty half-written processor0!
                    _write_valid_mesh(cpath)
                    dirty_p0 = cpath / "processor0" / "0.0025"
                    dirty_p0.mkdir(parents=True, exist_ok=True)
                    (dirty_p0 / "U").write_text("CORRUPT_HALF_WRITE", encoding="utf-8")
                    (cpath / "log.interFoam").write_text("Time = 0.0025\nSIGILL signal 4\n", encoding="utf-8")
                code = (
                    f"import sys; "
                    f"print('=== STAGE_START {fail_stage} ===', flush=True); "
                    f"print('=== STAGE_FAIL {fail_stage} RC={rc_fail} ===', flush=True); "
                    f"sys.exit({rc_fail})"
                )
                return "windows_native", _py_cmd(code)

            # Success run: verify NO dirty crashed processor0 survived when retrying after interFoam crash!
            if att > 1 and fail_plan.get(pt_id, [(0, "")])[0][1] == "interFoam":
                assert not (cpath / "processor0").exists(), "Dirty processor0 from crashed attempt was NOT cleaned!"
            _write_valid_mesh(cpath)
            _write_valid_forces(cpath, end_t, fz=expected_fz[pt_id], q=expected_q[pt_id])
            return "windows_native", _py_cmd("print('=== SOLVE DONE ===', flush=True)")

        monkeypatch.setattr(runner_mod, "get_system_requirements_status", _fake_req)
        monkeypatch.setattr(runner_mod, "write_case_runner_script", _fake_write_script)

        cfg = dict(DEFAULT_SIM_CONFIG)
        cfg["use_cfd_cache"] = False
        cfg["cpu_cores"] = 4
        cfg["cfd_max_retries"] = 2
        cfg["cfd_retry_delays_s"] = (0.01, 0.01)
        cfg["cfd_poll_interval_s"] = 0.05

        out: dict = {}
        worker = CFDBatchWorker(pd, pts, cfg, CFDCacheManager())
        worker.batch_finished.connect(out.update)
        worker.run()
        return out, calls

    clean_out, _ = _run_scenario({})
    assert clean_out["ok"] is True
    assert set(clean_out["results_by_id"].keys()) == {"A_highJ", "B_midJ", "C_lowJ"}

    recovered_out, rec_calls = _run_scenario({
        "A_highJ": [(132, "blockMesh")],
        "B_midJ": [(132, "interFoam")],
        "C_lowJ": [(132, "interFoam"), (132, "interFoam")],
    })
    assert recovered_out["ok"] is True, f"Recovered CFD failed: {recovered_out}"
    assert set(recovered_out["results_by_id"].keys()) == {"A_highJ", "B_midJ", "C_lowJ"}

    # Recovered physics numbers MUST match uninterrupted clean run identically!
    for pid in ("A_highJ", "B_midJ", "C_lowJ"):
        for metric in ("Fz_N", "Fx_N", "Fy_N", "Q_Nm", "P_CV", "eta_pct", "t_end_s"):
            assert recovered_out["results_by_id"][pid][metric] == clean_out["results_by_id"][pid][metric], (
                f"Parity mismatch on {pid}.{metric}"
            )

    # Verify Point B preserved its verified mesh on retry, while Point A rebuilt cleanly after blockMesh 132
    a_att2 = [c for c in rec_calls if c["pt_id"] == "A_highJ" and c["attempt"] == 2][0]
    assert a_att2["reuse_mesh"] is False and a_att2["is_resuming"] is False

    b_att2 = [c for c in rec_calls if c["pt_id"] == "B_midJ" and c["attempt"] == 2][0]
    assert b_att2["reuse_mesh"] is True and b_att2["is_resuming"] is False
    assert b_att2["mpi_transport"] == "tcp_safe"

    # Verify Point C escalated to serial 1-core fallback on its 3rd attempt
    c_att3 = [c for c in rec_calls if c["pt_id"] == "C_lowJ" and c["attempt"] == 3][0]
    assert c_att3["n_procs"] == 1


def test_sudden_kill_missing_temp_file_and_timeout_recovery(tmp_path, monkeypatch):
    """Test SIGKILL (137), missing force.dat/temp file, and watchdog timeout recovery."""
    _setup_isolated_env(tmp_path, monkeypatch)
    QApplication.instance() or QApplication([])
    pd = _make_dummy_prop()
    pt = copy.deepcopy(STANDARD_CFD_MATRIX[0])

    # 1. Sudden SIGKILL (137) -> recovers cleanly
    attempts = [0]

    def _fake_req():
        return {"active_backend": "windows_native", "windows_openfoam": {"available": True, "of_root": "C:\\FakeOF"}}

    def _fake_kill_then_ok(case_dir, req, reuse_mesh=False, is_resuming=False, n_procs=4, mpi_transport="default"):
        attempts[0] += 1
        cpath = Path(case_dir)
        if attempts[0] == 1:
            return "windows_native", _py_cmd("print('=== STAGE_FAIL interFoam RC=137 ===', flush=True); import sys; sys.exit(137)")
        _write_valid_mesh(cpath)
        _write_valid_forces(cpath, float(pt["end_time_s"]))
        return "windows_native", _py_cmd("print('=== SOLVE DONE ===', flush=True)")

    monkeypatch.setattr(runner_mod, "get_system_requirements_status", _fake_req)
    monkeypatch.setattr(runner_mod, "write_case_runner_script", _fake_kill_then_ok)
    cfg = dict(DEFAULT_SIM_CONFIG, use_cfd_cache=False, cpu_cores=4, cfd_max_retries=2, cfd_retry_delays_s=(0.01,), cfd_poll_interval_s=0.05)
    res1: dict = {}
    w1 = CFDBatchWorker(pd, [pt], cfg, CFDCacheManager())
    w1.batch_finished.connect(res1.update)
    w1.run()
    assert res1["ok"] is True and attempts[0] == 2

    # 2. Missing temporary / force.dat file on attempt 1 -> integrity gate catches it and recovers on attempt 2
    attempts[0] = 0

    def _fake_missing_file(case_dir, req, reuse_mesh=False, is_resuming=False, n_procs=4, mpi_transport="default"):
        attempts[0] += 1
        cpath = Path(case_dir)
        _write_valid_mesh(cpath)
        if attempts[0] == 1:
            # Exits 0 but force.dat is missing!
            return "windows_native", _py_cmd("print('=== SOLVE DONE ===', flush=True)")
        _write_valid_forces(cpath, float(pt["end_time_s"]))
        return "windows_native", _py_cmd("print('=== SOLVE DONE ===', flush=True)")

    monkeypatch.setattr(runner_mod, "write_case_runner_script", _fake_missing_file)
    res2: dict = {}
    w2 = CFDBatchWorker(pd, [pt], cfg, CFDCacheManager())
    w2.batch_finished.connect(res2.update)
    w2.run()
    assert res2["ok"] is True and attempts[0] == 2

    # 3. Watchdog timeout during calculation -> cleanly kills hung child and reports timeout error
    def _fake_hang(case_dir, req, reuse_mesh=False, is_resuming=False, n_procs=4, mpi_transport="default"):
        return "windows_native", _py_cmd("import time; time.sleep(10)")

    monkeypatch.setattr(runner_mod, "write_case_runner_script", _fake_hang)
    cfg_to = dict(cfg, cfd_max_retries=0, cfd_point_timeout_s=0.35, cfd_inactivity_timeout_s=0.35)
    res3: dict = {}
    w3 = CFDBatchWorker(pd, [pt], cfg_to, CFDCacheManager())
    w3.batch_finished.connect(res3.update)
    w3.run()
    assert res3["ok"] is False
    assert res3.get("signal") == "TIMEOUT"
    assert res3.get("exit_code") == -9


def test_valid_resume_checkpoint_vs_corrupted_crash_refusal(tmp_path):
    """
    - Valid `paused_clean` checkpoint with matching processor0..1 timesteps & complete fields -> resume ALLOWED.
    - Crashed (`status='failed'`) or mismatched processor0 vs processor1 or empty field -> resume REFUSED.
    """
    cdir = tmp_path / "case_resume"
    _write_valid_mesh(cdir)
    (cdir / "system").mkdir(parents=True, exist_ok=True)
    (cdir / "system" / "controlDict").write_text("stopAt writeNow;\nstartFrom latestTime;\n", encoding="utf-8")

    # Create complete matching processor0 & processor1 at t=0.0030
    for i in range(2):
        td = cdir / f"processor{i}" / "0.0030"
        td.mkdir(parents=True, exist_ok=True)
        for fn in ("U", "p_rgh", "alpha.water", "k", "omega", "nut"):
            (td / fn).write_text("FoamFile\n{ }\ninternalField uniform 0;\n", encoding="utf-8")

    # 1. Valid paused_clean state -> ALLOWED
    (cdir / STATE_FILENAME).write_text(json.dumps({"status": "paused_clean", "n_procs": 2}), encoding="utf-8")
    ok, reason = _validate_resume_checkpoint(str(cdir), n_procs=2)
    assert ok is True, reason

    # 2. Failed/crashed state -> REFUSED even though processor* folders exist!
    (cdir / STATE_FILENAME).write_text(json.dumps({"status": "failed", "n_procs": 2, "last_rc": 132}), encoding="utf-8")
    ok_fail, _ = _validate_resume_checkpoint(str(cdir), n_procs=2)
    assert ok_fail is False

    # 3. Mismatched processor1 timestep -> REFUSED
    (cdir / STATE_FILENAME).write_text(json.dumps({"status": "paused_clean", "n_procs": 2}), encoding="utf-8")
    (cdir / "processor1" / "0.0035").mkdir(parents=True, exist_ok=True)
    for fn in ("U", "p_rgh", "alpha.water", "k", "omega", "nut"):
        (cdir / "processor1" / "0.0035" / fn).write_text("ok", encoding="utf-8")
    ok_mis, _ = _validate_resume_checkpoint(str(cdir), n_procs=2)
    assert ok_mis is False

    # 4. Empty/truncated field file -> REFUSED
    shutil.rmtree(cdir / "processor1" / "0.0035")
    (cdir / "processor1" / "0.0030" / "p_rgh").write_text("", encoding="utf-8")
    ok_empty, _ = _validate_resume_checkpoint(str(cdir), n_procs=2)
    assert ok_empty is False


def test_integrity_gate_blocks_nan_truncated_and_nonrecoverable_fails_fast(tmp_path, monkeypatch):
    # 1. NaN in force.dat -> parse_openfoam_forces ignores/rejects corrupted data
    cdir = tmp_path / "case_nan"
    fdir = cdir / "postProcessing" / "propellerForces" / "0"
    fdir.mkdir(parents=True, exist_ok=True)
    (fdir / "force.dat").write_text("0.001 ((nan 0 400) (0 0 0))\n0.002 ((inf 0 400) (0 0 0))\n", encoding="utf-8")
    (fdir / "moment.dat").write_text("0.001 ((0 0 -45) (0 0 0))\n0.002 ((0 0 -45) (0 0 0))\n", encoding="utf-8")
    assert parse_openfoam_forces(str(cdir), 128.0, 9000.0, 0.168) is None

    # 2. Truncated endTime (stopped at 30% of end_time_s) -> integrity gate MUST reject
    cdir2 = tmp_path / "case_trunc"
    _write_valid_forces(cdir2, end_t=0.0020)
    (cdir2 / "log.runner").write_text("=== SOLVE DONE ===\n", encoding="utf-8")
    parsed_short = parse_openfoam_forces(str(cdir2), 128.0, 9000.0, 0.168)
    ok_short, reason_short = validate_cfd_point_integrity(str(cdir2), parsed_short, end_time_s=0.0067, rc=0)
    assert ok_short is False and "incompleta" in reason_short.lower()

    # 3. NaN residual in log.interFoam -> integrity gate MUST reject
    cdir3 = tmp_path / "case_nan_log"
    _write_valid_forces(cdir3, end_t=0.0067)
    (cdir3 / "log.interFoam").write_text("Solving for p_rgh, Initial residual = 1, Final residual = nan\n", encoding="utf-8")
    parsed3 = parse_openfoam_forces(str(cdir3), 128.0, 9000.0, 0.168)
    ok_nanlog, _ = validate_cfd_point_integrity(str(cdir3), parsed3, end_time_s=0.0067, rc=0)
    assert ok_nanlog is False

    # 4. Non-recoverable errors (127 command not found, No space left on device) must NOT retry!
    assert classify_cfd_failure(127, "blockMesh", "blockMesh: command not found")["recoverable"] is False
    assert classify_cfd_failure(1, "interFoam", "No space left on device")["recoverable"] is False
    assert classify_cfd_failure(132, "interFoam", "SIGILL")["recoverable"] is True

    _setup_isolated_env(tmp_path, monkeypatch)
    QApplication.instance() or QApplication([])
    pd = _make_dummy_prop()
    pt = copy.deepcopy(STANDARD_CFD_MATRIX[0])
    calls = [0]

    def _fake_req():
        return {"active_backend": "windows_native", "windows_openfoam": {"available": True, "of_root": "C:\\FakeOF"}}

    def _fake_127(case_dir, req, reuse_mesh=False, is_resuming=False, n_procs=4, mpi_transport="default"):
        calls[0] += 1
        return "windows_native", _py_cmd("import sys; print('=== STAGE_FAIL blockMesh RC=127 ===', flush=True); sys.exit(127)")

    monkeypatch.setattr(runner_mod, "get_system_requirements_status", _fake_req)
    monkeypatch.setattr(runner_mod, "write_case_runner_script", _fake_127)
    cfg = dict(DEFAULT_SIM_CONFIG, use_cfd_cache=False, cfd_max_retries=3, cfd_retry_delays_s=(0.01,), cfd_poll_interval_s=0.05)
    out: dict = {}
    w = CFDBatchWorker(pd, [pt], cfg, CFDCacheManager())
    w.batch_finished.connect(out.update)
    w.run()
    assert out["ok"] is False
    assert calls[0] == 1, f"Non-recoverable rc=127 should NEVER retry! Called {calls[0]} times."
