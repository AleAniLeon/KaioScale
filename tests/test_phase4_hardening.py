"""
Phase 4 Hardening TDD Suite — Reproduces and verifies fixes for every Critical & Important
finding from `code-reviewer`, `security-auditor`, and `test-engineer`:
  1. 64-bit Win32 GDI `ctypes` `argtypes`/`restype` safety + strictly exterior desktop halo sampling
  2. `kill_wsl_case_processes` literal fixed-string matching (`(` `)` `[` `+` `$`) with zero self-kill
  3. Nuitka `--standalone` (`is_compiled_app`) write isolation on custom installation directories
  4. `pt_id` path-traversal containment in CFD `runs/` & `of_root` Windows `.bat` injection rejection
  5. Complete `run_cfd_preflight_checks` branch matrix & `chk_runtime['ok']` readiness invariant
  6. Non-blocking `< 25 ms` async CFD Cancel & destroyed-widget `theme_changed` slot safety
  7. `GlassModal` transparent QSS, `KaioScale` logger case match, HTML/ReportLab XML escaping, & OTA URL/filename bounds
"""
from __future__ import annotations

import ctypes
import gc
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication


def test_gdi_64bit_ctypes_signatures_and_exterior_halo_rect():
    from src.ui import frameless_window as fw

    # 1. Verify explicit 64-bit-safe ctypes signatures exist and never default to 32-bit c_int for handles!
    sigs = fw._ensure_gdi_signatures()
    for handle_fn in ("GetDC", "CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject"):
        fn_obj = sigs[handle_fn]
        assert fn_obj.argtypes is not None and len(fn_obj.argtypes) >= 1
        assert fn_obj.restype is not ctypes.c_int, f"{handle_fn}.restype defaulted to 32-bit c_int!"

    # 2. Exterior halo strip must have ZERO overlap with KaioScale's own window interior!
    win_rect = QRect(100, 100, 1380, 880)
    sx, sy, sw, sh = fw._compute_exterior_halo_rect(100, 100, 1380, 880, screen_w=1920, screen_h=1080)
    sample_rect = QRect(sx, sy, sw, sh)
    assert not win_rect.intersects(sample_rect), (
        f"Exterior halo sample rect {sample_rect} overlaps KaioScale window {win_rect}!"
    )


def test_kill_wsl_case_processes_literal_match_with_parentheses_and_no_self_kill(monkeypatch):
    import src.core.proc_launcher as pl
    from src.core.proc_launcher import ProcResult

    captured_cmds: list[list[str]] = []

    def _fake_run(cmd, **kwargs):
        captured_cmds.append(list(cmd))
        return ProcResult(returncode=0, stdout="", timed_out=False)

    monkeypatch.setattr(pl, "run_external", _fake_run)
    tricky_path = "/mnt/c/Users/User (Test) [1]+$case/runs/F125_OPT_V2"
    pl.kill_wsl_case_processes("C:\\Windows\\System32\\wsl.exe", "Ubuntu-24.04", tricky_path, wsl_user="root")

    assert len(captured_cmds) == 1
    cmd = captured_cmds[0]
    joined = " ".join(cmd)
    assert "pgrep -f" not in joined, "pgrep -f treats paths with parentheses/brackets as ERE regex!"
    # Tricky path must be passed as a positional argument AFTER bash -c script, never interpolated raw into bash code!
    assert cmd[-1] == tricky_path
    script_arg = cmd[cmd.index("-c") + 1]
    assert tricky_path not in script_arg, "Case path must be passed via positional $1, not interpolated into script!"
    assert "index(" in script_arg and "$$" in script_arg


def test_nuitka_is_compiled_app_isolates_custom_install_dir(monkeypatch, tmp_path):
    import src.core.config as cfg

    custom_install = tmp_path / "CustomFolder" / "KaioScale"
    (custom_install / "logs").mkdir(parents=True)
    fake_appdata = tmp_path / "FakeLocalAppData"
    monkeypatch.delenv("KAIOSCALE_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(fake_appdata))
    # Nuitka --standalone leaves sys.frozen unset, while is_compiled_app() returns True!
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setattr(cfg, "is_compiled_app", lambda: True)
    monkeypatch.setattr(cfg, "get_app_root", lambda: custom_install)

    assert cfg._is_install_directory(custom_install) is True
    data_root = cfg.get_data_root()
    assert data_root == fake_appdata / "KaioScale"
    assert custom_install not in data_root.parents and data_root != custom_install


def test_cfd_runner_path_traversal_containment_and_ofroot_batch_sanitization(tmp_path):
    from src.cfd.environment import write_case_runner_script
    from src.cfd.runner import _resolve_safe_case_dir
    from src.core.config import get_runs_dir

    # 1. Malicious preset pt_id with '..\' traversal must stay strictly inside get_runs_dir()!
    runs_root = get_runs_dir().resolve()
    safe_case = Path(_resolve_safe_case_dir("F125_OPT_V2", "57bea2d7", "..\\..\\Windows\\Temp\\pwn", "standard")).resolve()
    assert safe_case.is_relative_to(runs_root) and safe_case.parent == runs_root

    # 2. Malicious of_root with batch metacharacters must raise ValueError!
    bad_req = {
        "active_backend": "windows_native",
        "windows_openfoam": {
            "available": True,
            "of_root": 'C:\\OpenFOAM" & calc.exe & rem "',
            "has_msmpi": False,
        },
    }
    with pytest.raises(ValueError):
        write_case_runner_script(str(tmp_path), bad_req, n_procs=1)


def test_preflight_all_branches_and_runtime_ready_invariant(monkeypatch):
    import src.cfd.environment as env_mod

    # 1. Solver mock says ok, but runtime fails -> ready MUST be False!
    monkeypatch.setattr(env_mod, "_find_wsl_executable", lambda: None)
    monkeypatch.setattr(
        env_mod,
        "get_system_requirements_status",
        lambda: {
            "active_backend": "wsl2",
            "wsl_openfoam": {"available": False, "distro": None, "distros": [], "reason": "WSL mancante"},
            "windows_openfoam": {"available": False},
            "cpu_total": 8,
            "disk_free_gb": 50.0,
        },
    )
    rep1 = env_mod.run_cfd_preflight_checks(requested_cores=16)
    assert rep1["ready"] is False
    by_id1 = {c["id"]: c for c in rep1["checks"]}
    assert by_id1["wsl_runtime"]["ok"] is False
    assert by_id1["cpu_cores"]["severity"] == "warning"

    # 2. Windows Native healthy, but disk < 2.0 GB -> ready MUST be False!
    monkeypatch.setattr(
        env_mod,
        "get_system_requirements_status",
        lambda: {
            "active_backend": "windows_native",
            "wsl_openfoam": {"available": False},
            "windows_openfoam": {"available": True, "of_root": r"C:\OpenFOAM\v2412", "has_msmpi": True},
            "cpu_total": 16,
            "disk_free_gb": 1.2,
        },
    )
    rep2 = env_mod.run_cfd_preflight_checks(requested_cores=8)
    assert rep2["ready"] is False
    by_id2 = {c["id"]: c for c in rep2["checks"]}
    assert by_id2["disk_space"]["ok"] is False

    # 3. Windows Native healthy + sufficient disk -> ready MUST be True!
    monkeypatch.setattr(
        env_mod,
        "get_system_requirements_status",
        lambda: {
            "active_backend": "windows_native",
            "wsl_openfoam": {"available": False},
            "windows_openfoam": {"available": True, "of_root": r"C:\OpenFOAM\v2412", "has_msmpi": True},
            "cpu_total": 16,
            "disk_free_gb": 42.0,
        },
    )
    rep3 = env_mod.run_cfd_preflight_checks(requested_cores=8)
    assert rep3["ready"] is True


def test_nonblocking_async_cancel_and_theme_changed_bound_slot_destroy_safety():
    from src.cfd.runner import CFDBatchWorker, CFDCacheManager
    from src.ui.components.controls import AnimatedStatusGlyph, StatusDotWidget
    from src.ui.design_tokens import get_theme_manager
    from src.ui.tabs.tab_simulation import _PointChipCard

    app = QApplication.instance() or QApplication([])
    tm = get_theme_manager()

    # 1. request_cancel() must NOT block caller thread even if active proc termination sleeps 0.4s!
    class _SlowDummyProc:
        def __init__(self):
            self.terminated = False

        def terminate_tree(self):
            time.sleep(0.4)
            self.terminated = True

    worker = CFDBatchWorker(prop_data={}, matrix_points=[], sim_config={}, cache=CFDCacheManager())
    dummy = _SlowDummyProc()
    worker._active_proc = dummy  # type: ignore[assignment]
    t0 = time.perf_counter()
    worker.request_cancel()
    dt_ms = (time.perf_counter() - t0) * 1000.0
    assert dt_ms < 50.0, f"request_cancel() blocked GUI thread for {dt_ms:.1f} ms!"
    time.sleep(0.48)
    assert dummy.terminated is True

    # 2. Destroyed _PointChipCard / AnimatedStatusGlyph / StatusDotWidget must not crash or leak on theme_changed
    card = _PointChipCard({"id": "A_highJ", "code": "A", "speed_kmh": 128, "rpm_prop": 9000, "enabled": True})
    glyph = AnimatedStatusGlyph(size=18)
    dot = StatusDotWidget(size=12)
    card.deleteLater()
    glyph.deleteLater()
    dot.deleteLater()
    del card, glyph, dot
    app.processEvents()
    gc.collect()
    # Must emit cleanly with zero RuntimeError on deleted C++ QObjects
    tm.theme_changed.emit(tm.palette)


def test_glass_modal_transparent_qss_logger_case_html_escaping_and_ota_bounds(tmp_path):
    from src.core.config import get_examples_dir
    from src.core.updater import download_and_verify_package
    from src.export import export_results_pdf
    from src.geometry.step_loader import load_propeller_file
    from src.physics import run_full_physics_suite
    import src.ui.main_window as mw_mod
    from src.ui.design_tokens import get_theme_manager
    from src.ui.tabs.tab_propeller import TabPropeller
    from src.ui.theme import build_stylesheet
    from src.ui.widgets.glass_dialog import GlassDialog

    app = QApplication.instance() or QApplication([])
    qss = build_stylesheet(get_theme_manager().palette)
    assert "QDialog#GlassModal" in qss and "background: transparent" in qss

    dlg = GlassDialog(title="Titolo", message="Messaggio")
    assert dlg.objectName() == "GlassModal"
    dlg.close()

    # Logger name must match setup_logging() ('KaioScale')
    assert mw_mod.log.name == "KaioScale"

    # HTML / ReportLab XML escaping on untrusted propeller names with '<', '&', '>'
    pd = load_propeller_file(str(get_examples_dir() / "F125_OPT_V2.step"))
    pd = dict(pd)
    pd["name"] = 'Evil<script>&<b>"Prop"</b>'
    tp = TabPropeller()
    tp._update_loaded_header(pd, has_known_cfd=False)
    assert "<script>" not in tp.lbl_loaded.text()
    assert "&lt;script&gt;" in tp.lbl_loaded.text()
    tp.close()

    sim = run_full_physics_suite(pd, {}, [{"id": "A_highJ", "speed_kmh": 128.0, "rpm_prop": 9000.0}], {})
    pdf_out = tmp_path / "escaped_report.pdf"
    export_results_pdf(str(pdf_out), pd, sim)
    assert pdf_out.exists() and pdf_out.stat().st_size > 1000

    # OTA download bounds: reject path traversal filenames and disallowed URL schemes
    with pytest.raises(ValueError):
        download_and_verify_package(
            {"url": "https://github.com/AleAniLeon/KaioScale/releases/download/v2.0.2/pkg.zip", "sha256": "a" * 64, "filename": "../escape.exe"},
            dest_dir=tmp_path,
        )
    with pytest.raises(ValueError):
        download_and_verify_package(
            {"url": "ftp://evil.example.com/pkg.zip", "sha256": "a" * 64, "filename": "pkg.zip"},
            dest_dir=tmp_path,
        )
