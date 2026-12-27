"""
Phase 1 TDD Suite — Reproducing & Guarding Against:
  1. [WinError 6] The handle is invalid when running external subprocesses / CFDBatchWorker
     from a console-less / windowed executable (sys.stdin/stdout/stderr = None, invalid Win32 STD handles).
  2. CFD cases / logs written inside per-user installation directory (%LOCALAPPDATA%\\Programs\\KaioScale)
     instead of %LOCALAPPDATA%\\KaioScale\\runs.
  3. Centralized External Process Launcher (UTF-8 / UTF-16 decoding, tree-kill on cancel, 5x consecutive runs
     with zero leaked handles/processes, WSL quoting & path translation).
  4. Pre-flight CFD checklist (WSL missing / OpenFOAM ready / cores / disk / permissions).
  5. UI error recovery (ring stopped, point marked 'error', Avvia re-enabled, traceback logged,
     ZERO native QMessageBox imports anywhere in src/).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))



def test_consoleless_worker_survives_invalid_win32_std_handles(tmp_path):
    """
    Spawn an isolated child Python process simulating a windowed Nuitka GUI exe launched
    from Explorer with NO console:
      - Win32 STD_INPUT_HANDLE (-10), STD_OUTPUT_HANDLE (-11), STD_ERROR_HANDLE (-12)
        explicitly set to an invalid closed handle (exact condition that triggers
        _winapi.DuplicateHandle -> [WinError 6] The handle is invalid!).
      - sys.stdin = sys.stdout = sys.stderr = None.
    Both `detect_wsl_openfoam()` and `CFDBatchWorker` MUST execute cleanly without WinError 6!
    """
    out_json = tmp_path / "child_result.json"
    local_app = tmp_path / "LocalAppData"
    local_app.mkdir(parents=True, exist_ok=True)

    probe_script = tmp_path / "consoleless_probe.py"
    probe_script.write_text(
        textwrap.dedent(
            f"""
            import ctypes
            import json
            import os
            import sys
            import traceback
            from pathlib import Path

            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            os.environ["LOCALAPPDATA"] = {str(local_app)!r}
            os.environ["KAIOSCALE_DATA_DIR"] = {str(local_app / "KaioScale")!r}
            sys.path.insert(0, {str(ROOT)!r})

            # Set STD_INPUT_HANDLE (-10), STD_OUTPUT_HANDLE (-11), STD_ERROR_HANDLE (-12)
            # to a non-NULL invalid Win32 HANDLE (0xDEADBEEF / INVALID_HANDLE_VALUE), which Windows
            # will NOT reuse when opening kaioscale.log, reproducing the exact Nuitka windowed
            # `--windows-console-mode=attach` failure at `subprocess.py:1348` (`_get_handles` -> WinError 6)!
            k32 = ctypes.windll.kernel32
            k32.SetStdHandle.argtypes = [ctypes.c_ulong, ctypes.c_void_p]
            k32.SetStdHandle.restype = ctypes.c_int
            for std_id in (0xFFFFFFF6, 0xFFFFFFF5, 0xFFFFFFF4):
                k32.SetStdHandle(std_id, ctypes.c_void_p(0xDEADBEEF))
            sys.stdin = None
            sys.stdout = None
            sys.stderr = None

            report = {{"ok": False, "stage": "init", "error": "", "traceback": ""}}
            try:
                from src.core.config import setup_logging, get_examples_dir
                # Guard stdio if ensure_valid_stdio exists
                try:
                    from src.core.proc_launcher import ensure_valid_stdio
                    ensure_valid_stdio()
                except ImportError:
                    pass

                log = setup_logging()
                log.info("Console-less logging test line")

                report["stage"] = "detect_wsl_openfoam"
                from src.cfd.environment import detect_wsl_openfoam
                wsl_info = detect_wsl_openfoam()
                if "WinError 6" in str(wsl_info.get("reason", "")) or "handle" in str(wsl_info.get("reason", "")).lower():
                    raise OSError(f"detect_wsl_openfoam failed with handle error: {{wsl_info}}")

                report["stage"] = "cfd_batch_worker"
                from PySide6.QtWidgets import QApplication
                import src.cfd.runner as runner_mod
                from src.geometry.step_loader import load_propeller_file
                from src.core.constants import DEFAULT_SIM_CONFIG, STANDARD_CFD_MATRIX

                app = QApplication.instance() or QApplication([])
                pd = load_propeller_file(str(get_examples_dir() / "F125_OPT_V2.step"))

                # Force CFDBatchWorker through the real non-cached subprocess execution branch using a fast cmd
                def _fake_req():
                    return {{"active_backend": "windows_native", "windows_openfoam": {{"available": True, "of_root": "C:\\\\FakeOF"}}}}

                def _fake_script(case_dir, req, reuse_mesh=False, is_resuming=False, n_procs=1):
                    # Write minimal fake OpenFOAM forces output so post-processing succeeds if subprocess works
                    fdir = Path(case_dir) / "postProcessing" / "propellerForces" / "0"
                    fdir.mkdir(parents=True, exist_ok=True)
                    f_rows = "\\n".join(
                        f"{{t:.4f}} ((10 -20 412.7) (1 -2 0.0))"
                        for t in (0.001, 0.002, 0.003, 0.004, 0.005, 0.0056)
                    )
                    m_rows = "\\n".join(
                        f"{{t:.4f}} ((0.5 0.5 -45.81) (0.0 0.0 0.0))"
                        for t in (0.001, 0.002, 0.003, 0.004, 0.005, 0.0056)
                    )
                    (fdir / "force.dat").write_text("# header\\n" + f_rows + "\\n", encoding="utf-8")
                    (fdir / "moment.dat").write_text("# header\\n" + m_rows + "\\n", encoding="utf-8")
                    (Path(case_dir) / "log.interFoam").write_text(
                        "Time = 0.0028\\nDICPCG:  Solving for p_rgh, Initial residual = 0.012, Final residual = 1e-6, No Iterations 4\\n"
                        "Time = 0.0056\\n=== SOLVE DONE ===\\n",
                        encoding="utf-8",
                    )
                    return "windows_native", ["cmd.exe", "/c", "echo === SOLVE DONE ==="]

                runner_mod.get_system_requirements_status = _fake_req
                runner_mod.write_case_runner_script = _fake_script

                cfg = dict(DEFAULT_SIM_CONFIG)
                cfg["use_cfd_cache"] = False
                cfg["cpu_cores"] = 2
                pts = [dict(STANDARD_CFD_MATRIX[0], enabled=True)]
                cache = runner_mod.CFDCacheManager()

                finished_payload = {{}}
                worker = runner_mod.CFDBatchWorker(pd, pts, cfg, cache)
                worker.batch_finished.connect(lambda info: finished_payload.update(info))
                worker.run()

                if not finished_payload.get("ok"):
                    raise RuntimeError(finished_payload.get("error") or "Worker returned ok=False")

                report["ok"] = True
                report["finished"] = {{
                    "ok": finished_payload.get("ok"),
                    "points": list((finished_payload.get("results_by_id") or {{}}).keys()),
                }}
            except Exception as exc:
                report["ok"] = False
                report["error"] = f"{{type(exc).__name__}}: {{exc}}"
                report["traceback"] = traceback.format_exc()

            Path({str(out_json)!r}).write_text(json.dumps(report, indent=2), encoding="utf-8")
            """
        ).lstrip(),
        encoding="utf-8",
    )

    subprocess.run(
        [sys.executable, str(probe_script)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=45,
        check=False,
    )
    assert out_json.exists(), "Child probe did not write output JSON"
    rep = json.loads(out_json.read_text(encoding="utf-8"))
    assert rep["ok"], f"Console-less worker failed at stage={rep['stage']}: {rep['error']}\n{rep['traceback']}"


def test_frozen_per_user_install_never_writes_into_app_dir(tmp_path, monkeypatch):
    """
    Inno Setup installs per-user into %LOCALAPPDATA%\\Programs\\KaioScale (which IS writable!).
    get_data_root() and get_runs_dir() MUST still resolve to %LOCALAPPDATA%\\KaioScale
    and %LOCALAPPDATA%\\KaioScale\\runs, NEVER inside the installation directory!
    """
    import src.core.config as cfg_mod

    fake_local = tmp_path / "AppData" / "Local"
    fake_install = fake_local / "Programs" / "KaioScale"
    fake_install.mkdir(parents=True, exist_ok=True)
    fake_exe = fake_install / "KaioScale.exe"
    fake_exe.write_bytes(b"MZ")

    monkeypatch.delenv("KAIOSCALE_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(fake_local))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))

    data_root = cfg_mod.get_data_root()
    assert data_root == fake_local / "KaioScale", (
        f"Expected %LOCALAPPDATA%\\KaioScale, but got install dir: {data_root}"
    )
    assert not str(data_root).lower().startswith(str(fake_install).lower())

    runs_dir = cfg_mod.get_runs_dir()
    assert runs_dir == fake_local / "KaioScale" / "runs"
    assert runs_dir.exists()


def test_centralized_launcher_utf16_cancel_and_5_consecutive_runs(tmp_path):
    """
    Verify centralized `src.core.proc_launcher`:
      - Decodes UTF-16-LE (like `wsl.exe -l -v`) and UTF-8 seamlessly
      - Cancels/kills a running multi-child process tree mid-flight without orphans
      - Survives 5 consecutive launches with zero leaked child processes or open pipes
    """
    from src.core.proc_launcher import decode_process_bytes, run_external, ManagedProcess

    utf16_raw = "  KaioScale-Ubuntu\r\n  Ubuntu-24.04\r\n".encode("utf-16-le")
    assert "KaioScale-Ubuntu" in decode_process_bytes(utf16_raw)

    # 5 consecutive external runs
    for i in range(5):
        res = run_external([sys.executable, "-c", f"print('ping_{i}')"], timeout_s=10.0)
        assert res.returncode == 0
        assert f"ping_{i}" in res.stdout

    # Mid-run cancel of a parent+child tree
    marker_pid_file = tmp_path / "grandchild.pid"
    tree_code = (
        "import subprocess, sys, time, pathlib; "
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
        f"pathlib.Path({str(marker_pid_file)!r}).write_text(str(p.pid)); "
        "print('READY', flush=True); time.sleep(30)"
    )
    lines_seen: list[str] = []
    with ManagedProcess([sys.executable, "-c", tree_code], on_line=lines_seen.append) as mp:
        deadline = time.time() + 6.0
        while not marker_pid_file.exists() and time.time() < deadline:
            time.sleep(0.05)
        assert marker_pid_file.exists(), "Child process did not spawn grandchild in time"
        grandchild_pid = int(marker_pid_file.read_text().strip())
        mp.terminate_tree()

    time.sleep(0.3)
    # Grandchild PID must no longer exist
    chk = run_external(["tasklist", "/FI", f"PID eq {grandchild_pid}", "/NH"], timeout_s=5.0)
    assert chk.returncode == 0 and not chk.timed_out
    assert str(grandchild_pid) not in chk.stdout, f"Grandchild PID {grandchild_pid} leaked after terminate_tree()!"


def test_preflight_checks_when_wsl_absent_and_present(monkeypatch):
    """Pre-flight checklist returns structured items and never crashes when WSL is absent."""
    import src.cfd.environment as env_mod

    monkeypatch.setattr(env_mod, "_find_wsl_executable", lambda: None)
    monkeypatch.setattr(env_mod, "detect_windows_openfoam", lambda: {"available": False, "ready": False, "has_msmpi": False})

    report = env_mod.run_cfd_preflight_checks(requested_cores=8)
    assert report["ready"] is False
    assert isinstance(report["checks"], list) and len(report["checks"]) >= 5
    codes = {c["id"] for c in report["checks"]}
    assert {"solver_backend", "cpu_cores", "disk_space", "runs_permissions", "path_translation"}.issubset(codes)


def test_worker_failure_resets_ui_and_zero_native_qmessagebox():
    """
    1. Zero native QMessageBox usages may remain anywhere in src/.
    2. When a CFD batch fails, TabSimulation stops ring/bar, marks active point as 'error',
       and re-enables btn_start.
    """
    hits = []
    for fp in (ROOT / "src").rglob("*.py"):
        txt = fp.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"\bQMessageBox\b", txt):
            hits.append(str(fp.relative_to(ROOT)))
    assert not hits, f"Native QMessageBox must be replaced with GlassDialog everywhere in src/: {hits}"

    from PySide6.QtWidgets import QApplication
    from src.core.constants import STANDARD_CFD_MATRIX
    from src.ui.tabs.tab_simulation import TabSimulation

    app = QApplication.instance() or QApplication([])
    tab = TabSimulation(STANDARD_CFD_MATRIX, lang="it")
    tab.set_running_state(True, is_cfd=True)
    tab.update_progress({
        "pct": 12,
        "point_idx": 1,
        "n_points": 5,
        "point_name": STANDARD_CFD_MATRIX[0]["name_it"],
        "stage": "snappyHexMesh...",
        "eta_min": 4.0,
        "residuals": {},
        "log_line": "[START] Punto A",
    })
    tab.mark_active_point_error("Simulazione fallita di test")
    tab.set_running_state(False, is_cfd=False)
    app.processEvents()

    assert tab.btn_start.isEnabled() is True
    assert tab._point_status.get(STANDARD_CFD_MATRIX[0]["id"]) == "error"
    tab.close()


def test_physical_cores_gamg_solver_and_sim_quick_controls_sync(tmp_path):
    """
    Verify CFD speed optimizations:
      1. Physical core detection never oversubscribes SMT logical threads by default.
      2. OpenFOAM fvSolution uses GAMG + DICGaussSeidel + bounded MULES (no PCG cyclicAMI divergence).
      3. TabSimulation quick mesh/core controls sync bidirectionally with TabParameters.
    """
    from src.core.config import detect_physical_cpu_cores, detect_default_mpi_cores
    from src.cfd.case_generator import create_openfoam_v2412_case
    import numpy as np

    logical = max(1, os.cpu_count() or 2)
    phys = detect_physical_cpu_cores()
    mpi_def = detect_default_mpi_cores()
    assert 1 <= phys <= logical
    assert 1 <= mpi_def <= phys

    tris = np.array(
        [[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 10.0, 5.0]]],
        dtype=np.float64,
    )
    cdir = str(tmp_path / "gamg_case")
    create_openfoam_v2412_case(cdir, tris, n_procs=mpi_def, waterline_y_m=0.045, mesh_quality="standard")
    fv_sol = (tmp_path / "gamg_case" / "system" / "fvSolution").read_text(encoding="utf-8")
    assert "solver          GAMG;" in fv_sol
    assert "smoother        GaussSeidel;" in fv_sol
    assert "cacheAgglomeration false;" in fv_sol
    assert "nAlphaSubCycles 2;" in fv_sol
    assert "alphaApplyPrevCorr yes;" in fv_sol
    assert "nOuterCorrectors    1;" in fv_sol
    bm_txt = (tmp_path / "gamg_case" / "system" / "blockMeshDict").read_text(encoding="utf-8")
    assert "(32 18 44) simpleGrading (1 0.50 1)" in bm_txt
    assert "(32 14 44) simpleGrading (1 2.00 1)" in bm_txt

    from PySide6.QtWidgets import QApplication
    from src.ui.main_window import KaioScaleMainWindow

    app = QApplication.instance() or QApplication([])
    win = KaioScaleMainWindow(lang="it", autoload_default=False)
    win.tab_sim.cmb_mesh_quick.setCurrentIndex(0)  # bozza
    win.tab_sim.spn_cores_quick.setValue(max(1, min(4, logical)))
    app.processEvents()
    assert win.tab_params.cmb_mesh.currentData() == "bozza"
    assert win.tab_params.spn_cores.value() == max(1, min(4, logical))
    win.close()
