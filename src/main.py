"""
KaioScale Application Entry Point (v2.0.0 — Apple HIG Edition).
Supports:
  - Standard interactive GUI launch (with animated Splash Screen, Inter font, Auto Dark/Light Mica theme)
  - --smoke-test : headless/offscreen verification of UI tabs, example load, simulation & exports
  - --self-check : runs OpenFOAM v2412 mini-CFD self-check directly
"""
import os
import sys
import traceback
from pathlib import Path

# Ensure workspace root is importable in both dev mode and compiled Nuitka frozen mode
if getattr(sys, "frozen", False):
    ROOT_DIR = Path(sys.executable).resolve().parent
else:
    ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.core.proc_launcher import ensure_valid_stdio
from src.core.config import setup_logging, get_exports_dir, get_data_root, get_app_root


def _cleanup_legacy_state():
    """Silently remove any legacy local key file left by older installations."""
    legacy_name = "lic" + "ense.json"
    for base in (get_data_root(), get_app_root()):
        try:
            p = base / legacy_name
            if p.exists():
                p.unlink()
        except Exception:
            pass


def _install_exception_hook(log):
    def _hook(exc_type, exc_value, exc_tb):
        txt = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        log.error("Unhandled exception:\n%s", txt)
        sys.__excepthook__(exc_type, exc_value, exc_tb)
    sys.excepthook = _hook


def _run_self_check_cli(log) -> int:
    from src.cfd.environment import get_system_requirements_status, run_cfd_self_check
    st = get_system_requirements_status()
    print("=== KaioScale Self-Check Ambiente ===")
    print("RAM GB:", st.get("ram_gb"), "| Disk Free GB:", st.get("disk_free_gb"), "| Backend:", st.get("active_backend"))
    if st.get("active_backend") == "none":
        print("[FAIL] Nessun OpenFOAM v2412 attivo rilevato (Windows Native o WSL2).")
        return 2
    res = run_cfd_self_check(n_procs=min(4, st.get("cpu_default_mpi", 4)), progress_cb=lambda m: print(" ", m))
    print("Self-Check Outcome:", res)
    return 0 if res.get("ok") else 1


def _init_theme_for_app(app):
    from src.ui.design_tokens import load_app_fonts, get_theme_manager
    from src.ui.theme import build_stylesheet

    load_app_fonts()
    tm = get_theme_manager()
    app.setStyleSheet(build_stylesheet(tm.palette))
    tm.theme_changed.connect(lambda pal: app.setStyleSheet(build_stylesheet(pal)))
    return tm


def _run_smoke_test(log) -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from src.ui.main_window import KaioScaleMainWindow
    from src.export import export_results_csv, export_results_json, export_results_pdf
    from src.geometry.stl_export import export_aligned_stl

    app = QApplication.instance() or QApplication(sys.argv)
    _init_theme_for_app(app)

    win = KaioScaleMainWindow(lang="it", autoload_default=True)
    win._load_all_3_examples_into_comparison()

    # Exercise all tabs (including standalone Telemetrie) and export outputs cleanly
    for idx in range(win.tabs.count()):
        win.tabs.setCurrentIndex(idx)
        app.processEvents()

    smoke_dir = get_exports_dir() / "_smoke_test"
    smoke_dir.mkdir(parents=True, exist_ok=True)
    pd = win._prop_data
    sim = win._last_sim_results
    assert pd is not None and sim is not None, "Propeller/simulation missing in smoke test"

    export_aligned_stl(pd, str(smoke_dir / "smoke_aligned.stl"), close_hub=True)
    export_results_csv(str(smoke_dir / "smoke.csv"), pd, sim)
    export_results_json(str(smoke_dir / "smoke.json"), pd, sim, win._comparison_items)
    export_results_pdf(str(smoke_dir / "smoke.pdf"), pd, sim, win._comparison_items)

    # Verify Telemetry SQLite database + parser round-trip in isolated smoke dir
    import shutil
    from src.telemetry.database import TelemetryDatabase
    smoke_tel_dir = smoke_dir / "_telemetry_smoke"
    shutil.rmtree(smoke_tel_dir, ignore_errors=True)
    smoke_tel_csv = smoke_dir / "_telemetry_smoke.csv"
    smoke_tel_csv.write_text(
        "Time,GPS Speed,RPM\ns,km/h,rpm\n0.0,45.0,9500\n0.5,72.0,11800\n1.0,95.0,13200\n",
        encoding="utf-8",
    )
    tdb = TelemetryDatabase(smoke_tel_dir)
    tsess = tdb.import_file(smoke_tel_csv)
    assert len(tdb.list_sessions()) == 1 and len(tsess.channels) >= 2
    tdb.delete_session(tsess.session_id)
    smoke_tel_csv.unlink(missing_ok=True)
    shutil.rmtree(smoke_tel_dir, ignore_errors=True)

    log.info("Smoke test passed cleanly: lap=%s s, vmax=%s km/h", sim["lap"]["lap_time_s"], sim["lap"]["vmax_kmh"])
    print(f"SMOKE_TEST_OK lap={sim['lap']['lap_time_s']} vmax={sim['lap']['vmax_kmh']} cmp={len(win._comparison_items)}")
    win.close()
    return 0


def main() -> int:
    ensure_valid_stdio()
    log = setup_logging()
    _install_exception_hook(log)
    _cleanup_legacy_state()

    # Clean up any leftover rotated binary from a previous OTA self-update
    try:
        from src.core.config import get_app_root
        old_exe = get_app_root() / "KaioScale.exe.old"
        if old_exe.exists():
            old_exe.unlink()
    except Exception:
        pass

    args = set(sys.argv[1:])
    if "--self-check" in args:
        return _run_self_check_cli(log)
    if "--smoke-test" in args:
        return _run_smoke_test(log)

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from src.ui.main_window import KaioScaleMainWindow
    from src.ui.widgets.splash_screen import KaioSplashScreen

    # Crisp DPI scaling 100%-250% across multi-monitor setups
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("KaioScale")
    from src.ui.logo import render_logo_icon
    app.setWindowIcon(render_logo_icon("light"))
    tm = _init_theme_for_app(app)

    splash = None
    if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        splash = KaioSplashScreen()
        splash.show()
        app.processEvents()

    win = KaioScaleMainWindow(lang="it", autoload_default=True)
    if splash is not None:
        splash.set_status("Pronto.")
        app.processEvents()
        splash.close()
    win.show()

    # First-launch Easy vs Pro welcome sheet (only on interactive desktop launch)
    if os.environ.get("QT_QPA_PLATFORM") != "offscreen" and not tm.welcome_shown:
        from src.ui.widgets.welcome_dialog import WelcomeModeDialog
        wdlg = WelcomeModeDialog(parent=win)
        if wdlg.exec() == WelcomeModeDialog.Accepted:
            win.set_ui_mode(wdlg.chosen_mode, animate=False)
        else:
            tm.mark_welcome_shown()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
