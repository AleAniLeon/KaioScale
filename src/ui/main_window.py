"""
KaioScale Main Application Window — Apple HIG Redesign (v2.0.0)
Orchestrates all 6 animated tabs, Windows 11 Mica/Acrylic backdrop, live Dark/Light
theme switching, non-blocking worker threads (STEP/STL load, Optimization, CFD,
Comparison, Exports), unified physics single source of truth, and Toast notifications.
"""
from __future__ import annotations

import os
import sys
import json
import copy
import logging
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QFrame,
    QFileDialog,
    QMessageBox,
    QApplication,
)

from src.core.constants import DEFAULT_SIM_CONFIG, STANDARD_CFD_MATRIX
from src.core.config import get_assets_dir, get_examples_dir, get_exports_dir, detect_default_mpi_cores
from src.core.version import APP_VERSION
from src.core.updater import UpdateCheckWorker
from src.geometry.step_loader import load_propeller_file
from src.geometry.stl_export import export_aligned_stl, build_optimized_params_from_metrology, canonical_opt_stem
from src.geometry.parametric_builder import generate_parametric_propeller
from src.cfd.runner import CFDCacheManager, CFDBatchWorker
from src.physics import run_full_physics_suite
from src.export import export_results_csv, export_results_json, export_results_pdf

from .design_tokens import get_theme_manager
from .mica import apply_window_backdrop
from .components import (
    AnimatedTabHost,
    AppleButton,
    GlassCard,
    LoadingSheet,
    ToastManager,
    svg_icon,
    stagger_reveal,
)
from .tabs import (
    TabPropeller,
    TabParameters,
    TabSimulation,
    TabResults,
    TabComparison,
    TabExport,
)
from .widgets.env_wizard import EnvironmentWizardDialog
from .widgets.license_dialog import LicenseDialog
from .widgets.update_dialog import UpdateDialog
from .widgets.settings_dialog import SettingsDialog

log = logging.getLogger("kaioscale")


def _is_headless() -> bool:
    return os.environ.get("QT_QPA_PLATFORM") == "offscreen" or "--smoke-test" in sys.argv


class _PropLoadWorker(QThread):
    """Non-blocking STEP/STL loader + metrology extractor so the UI stays at 60fps."""

    finished_prop = Signal(object, str, bool, bool)  # prop_data | None, error, auto_sim, is_gen_opt

    def __init__(self, path: str, auto_sim: bool, is_generated_opt: bool):
        super().__init__()
        self.path = path
        self.auto_sim = auto_sim
        self.is_generated_opt = is_generated_opt

    def run(self):
        try:
            pd = load_propeller_file(self.path)
            self.finished_prop.emit(pd, "", self.auto_sim, self.is_generated_opt)
        except Exception as e:
            log.exception("Errore caricamento asincrono elica")
            self.finished_prop.emit(None, str(e), self.auto_sim, self.is_generated_opt)


class _OptGenWorker(QThread):
    """Non-blocking parametric CAD optimizer."""

    finished_gen = Signal(object, str)

    def __init__(self, params: dict, out_dir: str, stem: str):
        super().__init__()
        self.params = copy.deepcopy(params)
        self.out_dir = out_dir
        self.stem = stem

    def run(self):
        try:
            gen = generate_parametric_propeller(self.params, self.out_dir, self.stem)
            self.finished_gen.emit(gen, "")
        except Exception as e:
            log.exception("Errore generazione parametrica")
            self.finished_gen.emit(None, str(e))


class _ExportWorker(QThread):
    """Non-blocking STL / Optimized CAD / PDF / CSV / JSON exporter."""

    finished_export = Signal(str, str, str)  # kind, summary_msg, error

    def __init__(self, kind: str, fn, *args, **kwargs):
        super().__init__()
        self.kind = kind
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self):
        try:
            res = self._fn(*self._args, **self._kwargs)
            if isinstance(res, dict):
                msg = f"STL: {Path(res['stl_path']).name}  •  STEP: {Path(res['step_path']).name}"
            else:
                msg = str(res)
            self.finished_export.emit(self.kind, msg, "")
        except Exception as e:
            log.exception("Errore esportazione %s", self.kind)
            self.finished_export.emit(self.kind, "", str(e))


class _CompareLoadWorker(QThread):
    """Loads reference propellers asynchronously using the EXACT same config/matrix/cache rules."""

    finished_items = Signal(list, object)

    def __init__(
        self,
        filenames: tuple[str, ...],
        cfg: dict,
        mat: list[dict],
        cache: CFDCacheManager,
        sim_memo: dict,
    ):
        super().__init__()
        self.filenames = filenames
        self.cfg = copy.deepcopy(cfg)
        self.mat = copy.deepcopy(mat)
        self.cache = cache
        self.sim_memo = sim_memo

    def run(self):
        try:
            items = []
            cfg_sig = json.dumps(self.cfg, sort_keys=True) + "|" + json.dumps(self.mat, sort_keys=True)
            mesh_q = self.cfg.get("mesh_quality", "standard")
            use_cache = bool(self.cfg.get("use_cfd_cache", True))
            for fname in self.filenames:
                ep = get_examples_dir() / fname
                if not ep.exists():
                    continue
                pd = load_propeller_file(str(ep))
                mkey = (pd["geom_hash"], cfg_sig)
                if mkey in self.sim_memo:
                    sim = self.sim_memo[mkey]
                else:
                    cfd = {}
                    if use_cache:
                        for pt in self.mat:
                            hit = self.cache.lookup(pd, pt, mesh_q)
                            if hit:
                                cfd[pt["id"]] = hit
                    sim = run_full_physics_suite(pd, cfd, self.mat, self.cfg)
                    self.sim_memo[mkey] = sim
                items.append({"name": pd["name"], "prop_data": pd, "sim": sim})
            self.finished_items.emit(items, None)
        except Exception as e:
            log.exception("Errore caricamento confronto 3 eliche")
            self.finished_items.emit([], str(e))


class KaioScaleMainWindow(QMainWindow):
    def __init__(self, lang: str = "it", autoload_default: bool = True):
        super().__init__()
        self.lang = lang
        self.setWindowTitle(f"KaioScale v{APP_VERSION} — UIM Formula 125 Hydro GP")
        self.resize(1360, 880)
        self.setMinimumSize(1020, 680)

        ico_p = get_assets_dir() / "icon.ico"
        if ico_p.exists():
            self.setWindowIcon(QIcon(str(ico_p)))

        self._cache = CFDCacheManager()
        self._worker: CFDBatchWorker | None = None
        self._prop_worker: _PropLoadWorker | None = None
        self._opt_worker: _OptGenWorker | None = None
        self._exp_worker: _ExportWorker | None = None
        self._cmp_worker: _CompareLoadWorker | None = None
        self._upd_worker: UpdateCheckWorker | None = None

        self._sim_memo: dict = {}
        self._prop_data: dict | None = None
        self._base_prop_before_opt: dict | None = None
        self._base_sim_before_opt: dict | None = None
        self._last_cfd_results: dict = {}
        self._last_sim_results: dict | None = None
        self._comparison_items: list[dict] = []
        self._revealed_tabs: set[int] = set()

        self._sim_config = copy.deepcopy(DEFAULT_SIM_CONFIG)
        self._sim_config["cpu_cores"] = detect_default_mpi_cores()
        self._matrix = copy.deepcopy(STANDARD_CFD_MATRIX)

        self._param_recompute_timer = QTimer(self)
        self._param_recompute_timer.setSingleShot(True)
        self._param_recompute_timer.timeout.connect(self._recompute_after_param_change)

        self._build_ui()
        self._wire_signals()
        self._wire_shortcuts()

        # Apply Windows 11 Mica / Dark-Light titlebar + react live to theme changes
        tm = get_theme_manager()
        self._apply_window_theme(tm.palette)
        tm.theme_changed.connect(self._apply_window_theme)

        if autoload_default:
            self._load_example_prop("F125_OPT_V2.step", auto_sim=True, sync_override=True)

        if not _is_headless():
            QTimer.singleShot(800, self._refresh_env_badge)
            QTimer.singleShot(1600, lambda: self._check_updates(silent=True))

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Sleek Apple HIG Integrated Command Header
        hdr = QFrame()
        hdr.setObjectName("HeaderBar")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(20, 12, 20, 12)
        hl.setSpacing(10)

        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        t1 = QLabel("KaioScale")
        t1.setObjectName("AppTitle")
        t2 = QLabel("UIM F125 Hydro GP  •  CFD & Telemetria")
        t2.setObjectName("AppSubtitle")
        title_box.addWidget(t1)
        title_box.addWidget(t2)
        hl.addLayout(title_box)
        hl.addSpacing(8)

        self.lbl_active_pill = QLabel("Nessuna elica caricata")
        self.lbl_active_pill.setObjectName("StatusPill")
        hl.addWidget(self.lbl_active_pill)
        hl.addStretch()

        self.btn_quick_run_top = AppleButton("Simula Rapida")
        self.btn_quick_run_top.setObjectName("SuccessBtn")
        self.btn_quick_run_top.setToolTip("Esegue subito la simulazione fisica rapida con i parametri attuali.")
        self.btn_quick_run_top.clicked.connect(lambda: self._run_fast_physics(switch_tab=True))

        self.btn_env_top = AppleButton("Ambiente CFD")
        self.btn_env_top.setToolTip("Verifica e installa OpenFOAM v2412 (Windows Nativo o WSL2).")
        self.btn_env_top.clicked.connect(self._open_env_wizard)

        self.btn_upd_top = AppleButton(f"v{APP_VERSION}")
        self.btn_upd_top.setToolTip("Verifica aggiornamenti OTA firmati su GitHub Releases.")
        self.btn_upd_top.clicked.connect(lambda: self._check_updates(silent=False))

        self.btn_theme_top = AppleButton("")
        self.btn_theme_top.setObjectName("GhostBtn")
        self.btn_theme_top.setFixedWidth(40)
        self.btn_theme_top.setToolTip("Alterna tema Scuro / Chiaro.")
        self.btn_theme_top.clicked.connect(self._toggle_quick_theme)

        self.btn_settings_top = AppleButton("")
        self.btn_settings_top.setObjectName("GhostBtn")
        self.btn_settings_top.setFixedWidth(40)
        self.btn_settings_top.setToolTip("Impostazioni tema, 'Riduci movimento' e ambiente (Ctrl+,).")
        self.btn_settings_top.clicked.connect(self._open_settings_dialog)

        self.btn_lic_top = AppleButton("Licenza")
        self.btn_lic_top.setObjectName("GhostBtn")
        self.btn_lic_top.clicked.connect(self._open_license_dialog)

        hl.addWidget(self.btn_quick_run_top)
        hl.addWidget(self.btn_env_top)
        hl.addWidget(self.btn_upd_top)
        hl.addWidget(self.btn_theme_top)
        hl.addWidget(self.btn_settings_top)
        hl.addWidget(self.btn_lic_top)
        root.addWidget(hdr)

        # Animated Segmented Control + 60fps Crossfade/Slide Host
        self.tabs = AnimatedTabHost()
        root.addWidget(self.tabs, 1)

        self.tab_prop = TabPropeller(lang=self.lang)
        self.tab_params = TabParameters(self._sim_config, lang=self.lang)
        self.tab_sim = TabSimulation(self._matrix, lang=self.lang)
        self.tab_res = TabResults(lang=self.lang)
        self.tab_cmp = TabComparison(lang=self.lang)
        self.tab_exp = TabExport(lang=self.lang)

        # Exact required Italian tab names
        self.tabs.addTab(self.tab_prop, "1. Elica", icon_name="propeller")
        self.tabs.addTab(self.tab_params, "2. Parametri", icon_name="sliders")
        self.tabs.addTab(self.tab_sim, "3. Simulazione", icon_name="play")
        self.tabs.addTab(self.tab_res, "4. Risultati", icon_name="chart")
        self.tabs.addTab(self.tab_cmp, "5. Confronto", icon_name="compare")
        self.tabs.addTab(self.tab_exp, "6. Export", icon_name="export")

        self.toasts = ToastManager(self)
        self.loading_sheet = LoadingSheet(self)
        self.statusBar().showMessage("KaioScale pronto.")

    def _wire_signals(self):
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self.tab_prop.load_file_requested.connect(lambda p: self._load_prop_path(p, auto_sim=False))
        self.tab_prop.load_example_requested.connect(lambda fn: self._load_example_prop(fn, auto_sim=True))
        self.tab_prop.generate_optimized_requested.connect(self._generate_and_load_optimized)
        self.tab_prop.run_quick_sim_requested.connect(self._trigger_quick_or_switch)
        self.tab_prop.add_to_comparison_requested.connect(self._add_current_to_comparison)

        self.tab_params.config_changed.connect(self._on_config_changed)
        self.tab_params.preset_loaded.connect(self._on_preset_loaded)

        self.tab_sim.start_simulation_requested.connect(self._start_simulation)
        self.tab_sim.pause_requested.connect(self._pause_cfd)
        self.tab_sim.cancel_requested.connect(self._cancel_cfd)
        self.tab_sim.open_env_wizard_requested.connect(self._open_env_wizard)

        self.tab_res.add_to_comparison_requested.connect(self._add_current_to_comparison)
        self.tab_res.compare_with_refs_requested.connect(self._compare_current_with_refs)
        self.tab_res.go_export_requested.connect(lambda: self.tabs.setCurrentIndex(5))

        self.tab_cmp.add_current_prop_requested.connect(self._add_current_to_comparison)
        self.tab_cmp.load_all_3_refs_requested.connect(self._load_all_3_examples_into_comparison)
        self.tab_cmp.remove_selected_requested.connect(self._remove_comparison_row)
        self.tab_cmp.clear_comparison_requested.connect(self._clear_comparison)

        self.tab_exp.export_stl_aligned_requested.connect(self._on_export_aligned_stl)
        self.tab_exp.export_optimized_cad_requested.connect(self._on_export_optimized_cad)
        self.tab_exp.export_pdf_requested.connect(self._on_export_pdf)
        self.tab_exp.export_csv_requested.connect(self._on_export_csv)
        self.tab_exp.export_json_requested.connect(self._on_export_json)

    def _wire_shortcuts(self):
        for i in range(6):
            sc = QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self)
            sc.activated.connect(lambda idx=i: self.tabs.setCurrentIndex(idx))
        sc_set = QShortcut(QKeySequence("Ctrl+,"), self)
        sc_set.activated.connect(self._open_settings_dialog)

    def _apply_window_theme(self, pal):
        apply_window_backdrop(self, is_dark=pal.is_dark, transient=False)
        self.btn_quick_run_top.setIcon(svg_icon("play", "#FFFFFF", 14))
        self.btn_env_top.setIcon(svg_icon("cpu", pal.accent, 15))
        self.btn_upd_top.setIcon(svg_icon("download", pal.text_secondary, 14))
        self.btn_theme_top.setIcon(svg_icon("sun" if pal.is_dark else "moon", pal.text_primary, 16))
        self.btn_settings_top.setIcon(svg_icon("settings", pal.text_primary, 16))
        # Refresh dynamic pill/table colors if data is loaded
        if self._prop_data is not None and self._last_sim_results is not None:
            self.tab_res.display_results(self._prop_data, self._last_sim_results)
        if self._comparison_items:
            self.tab_cmp.refresh_comparison(self._comparison_items)

    def _toggle_quick_theme(self):
        tm = get_theme_manager()
        new_mode = "light" if tm.palette.is_dark else "dark"
        tm.set_mode(new_mode)
        self.toasts.show_toast(
            f"Tema {'Chiaro' if new_mode == 'light' else 'Scuro'} attivato",
            kind="info",
            duration_ms=2000,
        )

    def _on_tab_changed(self, idx: int):
        if idx in self._revealed_tabs or _is_headless():
            return
        self._revealed_tabs.add(idx)
        w = self.tabs.currentWidget()
        if w is not None:
            cards = w.findChildren(GlassCard)
            if cards:
                stagger_reveal(cards[:6], step_ms=40)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.loading_sheet.isVisible():
            self.loading_sheet.setGeometry(self.rect())

    def _refresh_env_badge(self):
        try:
            from src.cfd.environment import detect_wsl_openfoam, detect_windows_openfoam
            pal = get_theme_manager().palette
            win_info = detect_windows_openfoam()
            wsl_info = detect_wsl_openfoam()
            if win_info.get("available"):
                self.btn_env_top.setText("● OpenFOAM Win")
                self.btn_env_top.setStyleSheet(f"border-color: {pal.success}; color: {pal.success};")
            elif wsl_info.get("available"):
                self.btn_env_top.setText("● OpenFOAM WSL2")
                self.btn_env_top.setStyleSheet(f"border-color: {pal.success}; color: {pal.success};")
            else:
                self.btn_env_top.setText("Configura CFD")
                self.btn_env_top.setStyleSheet(f"border-color: {pal.warning}; color: {pal.warning};")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Unified Single Source of Truth for Physics & Config Updates
    # ------------------------------------------------------------------
    def _compute_sim_for_prop(self, pd: dict, override_cfd: dict | None = None) -> dict:
        """
        Single source of truth used by BOTH TabResults (KPI) and TabComparison!
        Guarantees identical lap time, Vmax, and delta vs USA across the whole app.
        """
        mesh_q = self._sim_config.get("mesh_quality", "standard")
        use_cache = bool(self._sim_config.get("use_cfd_cache", True))
        cfd_for_run: dict = {}
        for pt in self._matrix:
            pid = pt["id"]
            if override_cfd and pid in override_cfd:
                cfd_for_run[pid] = override_cfd[pid]
            elif use_cache:
                hit = self._cache.lookup(pd, pt, mesh_q)
                if hit:
                    cfd_for_run[pid] = hit
        return run_full_physics_suite(pd, cfd_for_run, self._matrix, self._sim_config)

    def _on_config_changed(self, cfg: dict):
        self._sim_config = cfg
        self._sim_memo.clear()
        self.tab_sim.set_mode(cfg.get("sim_mode", "rapida"))
        self.tab_sim.chk_use_cache.setChecked(bool(cfg.get("use_cfd_cache", True)))
        if self._prop_data is not None and cfg.get("sim_mode", "rapida") == "rapida":
            self._param_recompute_timer.start(320)

    def _recompute_after_param_change(self):
        if self._prop_data is None:
            return
        self._run_fast_physics(switch_tab=False)
        if self._comparison_items:
            for item in self._comparison_items:
                pd_i = item["prop_data"]
                override = self._last_cfd_results if (self._prop_data and pd_i["geom_hash"] == self._prop_data["geom_hash"]) else None
                item["sim"] = self._compute_sim_for_prop(pd_i, override_cfd=override)
            self.tab_cmp.refresh_comparison(self._comparison_items)

    def _on_preset_loaded(self, cfg: dict, mat):
        self._sim_config = cfg
        self._sim_memo.clear()
        if mat:
            self.tab_sim.populate_matrix(mat)
            self._matrix = self.tab_sim.get_matrix_points()
        self.toasts.show_toast("Preset JSON caricato e applicato.", kind="success")
        if self._prop_data is not None:
            self._recompute_after_param_change()

    # ------------------------------------------------------------------
    # Propeller Loading (Async Sheet in GUI, Sync in Headless)
    # ------------------------------------------------------------------
    def _load_example_prop(self, filename: str, auto_sim: bool = True, sync_override: bool = False):
        ep = get_examples_dir() / filename
        if not ep.exists():
            QMessageBox.warning(self, "File mancante", f"Esempio non trovato:\n{ep}")
            return
        self._load_prop_path(str(ep), auto_sim=auto_sim, sync_override=sync_override)

    def _load_prop_path(
        self,
        path: str,
        auto_sim: bool = False,
        is_generated_opt: bool = False,
        sync_override: bool = False,
    ):
        if _is_headless() or sync_override:
            try:
                pd = load_propeller_file(path)
                self._finish_load_prop(pd, auto_sim=auto_sim, is_generated_opt=is_generated_opt)
            except Exception as e:
                log.exception("Errore caricamento file elica")
                QMessageBox.critical(self, "Errore Lettura STEP/STL", f"Impossibile caricare '{path}':\n{e}")
            return

        if self._prop_worker and self._prop_worker.isRunning():
            return
        self.tab_prop.set_loading_skeleton(True)
        self.loading_sheet.show_loading(
            f"Caricamento {Path(path).name}",
            "Estrazione mesh 3D, allineamento asse +Z e metrologia radiale 0.3R–0.9R…",
        )
        self._prop_worker = _PropLoadWorker(path, auto_sim, is_generated_opt)
        self._prop_worker.finished_prop.connect(self._on_prop_loaded_async)
        self._prop_worker.start()

    def _on_prop_loaded_async(self, pd, err: str, auto_sim: bool, is_generated_opt: bool):
        self.loading_sheet.hide_loading()
        self.tab_prop.set_loading_skeleton(False)
        if err or pd is None:
            QMessageBox.critical(self, "Errore Lettura STEP/STL", f"Impossibile caricare il file:\n{err}")
            return
        self._finish_load_prop(pd, auto_sim=auto_sim, is_generated_opt=is_generated_opt)
        self.toasts.show_toast(
            f"Caricata {pd['name']} — D {pd['metrology']['D_mm']:.1f} mm • Passo {pd['metrology']['pitch_chord_07_in']:.2f}\"",
            kind="success",
        )

    def _finish_load_prop(self, pd: dict, auto_sim: bool = False, is_generated_opt: bool = False):
        self._prop_data = pd
        if not is_generated_opt:
            self._base_prop_before_opt = pd
            self._base_sim_before_opt = None
        known_cfd = self._cache.get_all_known_points_for_prop(pd, self._sim_config.get("mesh_quality", "standard"))
        self._last_cfd_results = dict(known_cfd)
        self.tab_prop.display_propeller(pd, has_known_cfd=(len(known_cfd) > 0))
        badge_src = "CFD Reale" if known_cfd else "Stima"
        self.lbl_active_pill.setText(
            f"● {pd['name']}  |  D {pd['metrology']['D_mm']:.1f} mm  •  Passo {pd['metrology']['pitch_chord_07_in']:.2f}\"  ({badge_src})"
        )
        self.statusBar().showMessage(
            f"Caricata {pd['name']} (D={pd['metrology']['D_mm']} mm, Passo 0.7R={pd['metrology']['pitch_chord_07_in']}\")."
        )
        if auto_sim:
            self._run_fast_physics(switch_tab=False)

    def _generate_and_load_optimized(self):
        if self._prop_data is None:
            self.toasts.show_toast("Carica prima un'elica di base da ottimizzare.", kind="warning")
            return
        source_prop = self._base_prop_before_opt or self._prop_data
        actual_rpm = 14000.0
        src_sim = self._base_sim_before_opt or self._last_sim_results
        if src_sim:
            actual_rpm = float(
                src_sim.get("lap", {}).get("rpm_eng_vmax")
                or src_sim.get("pull_lift", {}).get("rpm_eng_vmax")
                or 14000.0
            )
        base = canonical_opt_stem(source_prop["name"])
        params = build_optimized_params_from_metrology(source_prop["metrology"], actual_rpm_eng=actual_rpm)
        params["PROP_NAME"] = base
        out_dir = str(get_exports_dir() / "_generated_opt")

        if _is_headless():
            gen = generate_parametric_propeller(params, out_dir, base)
            self._load_prop_path(gen["step_path"], auto_sim=True, is_generated_opt=True, sync_override=True)
            return

        if self._opt_worker and self._opt_worker.isRunning():
            return
        self.loading_sheet.show_loading(
            "Ottimizzazione Parametrica CLEAVER",
            f"Generazione variante canonica {base} centrata su 13.950–14.100 RPM…",
        )
        self._opt_worker = _OptGenWorker(params, out_dir, base)
        self._opt_worker.finished_gen.connect(self._on_opt_generated)
        self._opt_worker.start()

    def _on_opt_generated(self, gen, err: str):
        self.loading_sheet.hide_loading()
        if err or not gen:
            QMessageBox.critical(self, "Errore Ottimizzazione", err or "Generazione fallita.")
            return
        self._load_prop_path(gen["step_path"], auto_sim=True, is_generated_opt=True)
        self.toasts.show_toast(f"Variante ottimizzata generata: {Path(gen['step_path']).name}", kind="success")

    # ------------------------------------------------------------------
    # Simulation & OpenFOAM CFD Execution
    # ------------------------------------------------------------------
    def _trigger_quick_or_switch(self):
        if self._prop_data is None:
            self.toasts.show_toast("Carica prima un'elica STEP/STL.", kind="warning")
            return
        cfg = self.tab_params.get_config()
        if cfg.get("sim_mode") == "completa":
            self.tabs.setCurrentIndex(2)
        else:
            self._run_fast_physics(switch_tab=True)

    def _start_simulation(self, mode: str):
        if self._prop_data is None:
            self.toasts.show_toast("Carica prima un'elica nella scheda 1. Elica.", kind="warning")
            return
        self._sim_config = self.tab_params.get_config()
        self._sim_config["sim_mode"] = mode
        self._sim_config["use_cfd_cache"] = self.tab_sim.chk_use_cache.isChecked()
        self._matrix = self.tab_sim.get_matrix_points()
        self._sim_memo.clear()

        if mode == "rapida":
            self._run_fast_physics(switch_tab=True)
            return

        if self._worker and self._worker.isRunning():
            return
        self.tab_sim.set_running_state(True, is_cfd=True)
        self._worker = CFDBatchWorker(self._prop_data, self._matrix, self._sim_config, self._cache)
        self._worker.progress_updated.connect(self.tab_sim.update_progress)
        self._worker.point_completed.connect(self._on_cfd_point_done)
        self._worker.batch_finished.connect(self._on_cfd_batch_finished)
        self._worker.start()

    def _on_cfd_point_done(self, pt_id: str, res_dict: dict):
        self._last_cfd_results[pt_id] = res_dict

    def _pause_cfd(self):
        if self._worker and self._worker.isRunning():
            self._worker.request_pause()
            self.toasts.show_toast("Pausa richiesta: OpenFOAM sta salvando l'istante corrente…", kind="info")

    def _cancel_cfd(self):
        if self._worker and self._worker.isRunning():
            self._worker.request_cancel()
            self.toasts.show_toast("Simulazione CFD annullata.", kind="warning")

    def _on_cfd_batch_finished(self, info: dict):
        self.tab_sim.set_running_state(False, is_cfd=False)
        for k, v in info.get("results_by_id", {}).items():
            self._last_cfd_results[k] = v

        if info.get("error"):
            QMessageBox.warning(self, "Errore OpenFOAM", info["error"])
            return
        if info.get("paused"):
            self.toasts.show_toast("Simulazione CFD in pausa su disco. Premi Avvia per riprendere.", kind="info", duration_ms=4200)
            return
        if not info.get("cancelled"):
            self.toasts.show_toast("Simulazione CFD OpenFOAM completata!", kind="success")
            self._run_fast_physics(switch_tab=True)

    def _run_fast_physics(self, switch_tab: bool = True):
        if self._prop_data is None:
            return
        self._sim_config = self.tab_params.get_config()
        self._sim_config["use_cfd_cache"] = self.tab_sim.chk_use_cache.isChecked()
        self._matrix = self.tab_sim.get_matrix_points()

        res = self._compute_sim_for_prop(self._prop_data, override_cfd=self._last_cfd_results)
        self._last_sim_results = res
        if self._base_prop_before_opt is self._prop_data:
            self._base_sim_before_opt = res

        self.tab_res.display_results(self._prop_data, res)
        self.tab_exp.sync_rpm(float(res.get("pull_lift", {}).get("rpm_eng_vmax", 14000.0)))

        # FIXED BUG: Always populate Tab 3 log & residuals status card!
        self.tab_sim.record_fast_simulation_summary(self._prop_data["name"], res)

        # FIXED BUG: Keep Tab 5 Comparison 100% synchronized with Tab 4 KPIs!
        if self._comparison_items:
            updated_cmp = False
            cur_h = self._prop_data["geom_hash"]
            for item in self._comparison_items:
                if item["prop_data"]["geom_hash"] == cur_h:
                    item["sim"] = res
                    updated_cmp = True
            if updated_cmp:
                self.tab_cmp.refresh_comparison(self._comparison_items)

        if switch_tab:
            self.tabs.setCurrentIndex(3)

    # ------------------------------------------------------------------
    # Side-by-Side A/B Comparison
    # ------------------------------------------------------------------
    def _add_current_to_comparison(self):
        if self._prop_data is None or self._last_sim_results is None:
            return
        nm = self._prop_data["name"]
        self._comparison_items = [
            c for c in self._comparison_items if c["prop_data"]["geom_hash"] != self._prop_data["geom_hash"]
        ]
        self._comparison_items.append({
            "name": nm,
            "prop_data": self._prop_data,
            "sim": self._last_sim_results,
        })
        self.tab_cmp.refresh_comparison(self._comparison_items)
        self.tabs.setCurrentIndex(4)
        self.toasts.show_toast(f"'{nm}' aggiunta al confronto A/B.", kind="success")

    def _compare_current_with_refs(self):
        self._load_all_3_examples_into_comparison()
        self.tabs.setCurrentIndex(4)

    def _merge_comparison_refs(self, ref_items: list[dict]):
        """Preserve user-loaded/active propellers AND enforce single-source-of-truth sim data."""
        merged: list[dict] = []
        seen_hashes: set[str] = set()

        if self._prop_data is not None and self._last_sim_results is not None:
            cur_h = self._prop_data["geom_hash"]
            if all(c["prop_data"]["geom_hash"] != cur_h for c in self._comparison_items):
                merged.append({
                    "name": self._prop_data["name"],
                    "prop_data": self._prop_data,
                    "sim": self._last_sim_results,
                })
                seen_hashes.add(cur_h)

        ref_by_hash = {it["prop_data"]["geom_hash"]: it for it in ref_items}
        for old in self._comparison_items:
            h = old["prop_data"]["geom_hash"]
            if h not in seen_hashes:
                # If this row is the currently active prop, keep exact active sim
                if self._prop_data and h == self._prop_data["geom_hash"] and self._last_sim_results is not None:
                    merged.append({"name": old["name"], "prop_data": old["prop_data"], "sim": self._last_sim_results})
                else:
                    merged.append(ref_by_hash.get(h, old))
                seen_hashes.add(h)

        for it in ref_items:
            h = it["prop_data"]["geom_hash"]
            if h not in seen_hashes:
                if self._prop_data and h == self._prop_data["geom_hash"] and self._last_sim_results is not None:
                    merged.append({"name": it["name"], "prop_data": it["prop_data"], "sim": self._last_sim_results})
                else:
                    merged.append(it)
                seen_hashes.add(h)

        self._comparison_items = merged

    def _load_all_3_examples_into_comparison(self):
        self._sim_config = self.tab_params.get_config()
        self._sim_config["use_cfd_cache"] = self.tab_sim.chk_use_cache.isChecked()
        self._matrix = self.tab_sim.get_matrix_points()
        filenames = ("F125_OPT_V2.step", "USA.stp", "B-004-2.stp")

        if _is_headless():
            ref_items = []
            for fname in filenames:
                ep = get_examples_dir() / fname
                if not ep.exists():
                    continue
                pd = load_propeller_file(str(ep))
                sim = self._compute_sim_for_prop(pd)
                ref_items.append({"name": pd["name"], "prop_data": pd, "sim": sim})
            self._merge_comparison_refs(ref_items)
            self.tab_cmp.refresh_comparison(self._comparison_items)
            return

        if self._cmp_worker and self._cmp_worker.isRunning():
            return
        self.tab_cmp.set_loading_state(True)
        self.statusBar().showMessage("Caricamento asincrono delle 3 eliche di riferimento…")
        self._cmp_worker = _CompareLoadWorker(filenames, self._sim_config, self._matrix, self._cache, self._sim_memo)
        self._cmp_worker.finished_items.connect(self._on_compare_3_loaded)
        self._cmp_worker.start()

    def _on_compare_3_loaded(self, items: list, err):
        self.tab_cmp.set_loading_state(False)
        if err:
            QMessageBox.warning(self, "Errore Confronto", str(err))
            return
        self._merge_comparison_refs(items)
        self.tab_cmp.refresh_comparison(self._comparison_items)
        self.toasts.show_toast(f"Confronto aggiornato ({len(self._comparison_items)} eliche).", kind="success")

    def _remove_comparison_row(self, row: int):
        if 0 <= row < len(self._comparison_items):
            rem = self._comparison_items.pop(row)
            self.tab_cmp.refresh_comparison(self._comparison_items)
            self.toasts.show_toast(f"Rimossa '{rem['name']}' dal confronto.", kind="info")

    def _clear_comparison(self):
        self._comparison_items.clear()
        self.tab_cmp.refresh_comparison(self._comparison_items)
        self.toasts.show_toast("Confronto svuotato.", kind="info")

    # ------------------------------------------------------------------
    # Async Non-Blocking Exports (STL / STEP / PDF / CSV / JSON)
    # ------------------------------------------------------------------
    def _run_export_async(self, kind: str, title: str, fn, *args, **kwargs):
        if _is_headless():
            fn(*args, **kwargs)
            return
        if self._exp_worker and self._exp_worker.isRunning():
            return
        self.loading_sheet.show_loading(title, "Elaborazione esportazione in background…")
        self._exp_worker = _ExportWorker(kind, fn, *args, **kwargs)
        self._exp_worker.finished_export.connect(self._on_export_done)
        self._exp_worker.start()

    def _on_export_done(self, kind: str, msg: str, err: str):
        self.loading_sheet.hide_loading()
        if err:
            QMessageBox.critical(self, f"Errore Export {kind}", err)
            return
        self.toasts.show_toast(f"{kind} esportato: {Path(msg).name if not '•' in msg else msg}", kind="success", duration_ms=4200)
        self.statusBar().showMessage(f"Esportato ({kind}): {msg}")

    def _on_export_aligned_stl(self, close_hub: bool):
        if self._prop_data is None:
            return
        def_name = f"{self._prop_data['name']}_aligned{'_closedhub' if close_hub else ''}.stl"
        fp, _ = QFileDialog.getSaveFileName(self, "Salva STL Allineata", str(get_exports_dir() / def_name), "STL (*.stl)")
        if fp:
            self._run_export_async("STL", "Esportazione STL Allineata", export_aligned_stl, self._prop_data, fp, close_hub=close_hub)

    def _on_export_optimized_cad(self, actual_rpm: float):
        if self._prop_data is None:
            return
        src_prop = self._base_prop_before_opt or self._prop_data
        stem = canonical_opt_stem(src_prop["name"])
        fp, _ = QFileDialog.getSaveFileName(
            self, "Scegli Nome Base per Variante Ottimizzata (.stl + .step)",
            str(get_exports_dir() / stem), "STEP (*.step)"
        )
        if fp:
            p = Path(fp)
            params = build_optimized_params_from_metrology(src_prop["metrology"], actual_rpm_eng=actual_rpm)
            self._run_export_async(
                "CAD Ottimizzato",
                "Generazione & Export Variante Ottimizzata",
                generate_parametric_propeller,
                params,
                str(p.parent),
                p.stem,
            )

    def _on_export_pdf(self):
        if self._prop_data is None or self._last_sim_results is None:
            self.toasts.show_toast("Esegui prima una simulazione per esportare il PDF.", kind="warning")
            return
        fp, _ = QFileDialog.getSaveFileName(
            self, "Salva Report PDF", str(get_exports_dir() / f"{self._prop_data['name']}_report.pdf"), "PDF (*.pdf)"
        )
        if fp:
            self._run_export_async(
                "Report PDF",
                "Generazione Report Tecnico PDF (A4)",
                export_results_pdf,
                fp,
                self._prop_data,
                self._last_sim_results,
                copy.deepcopy(self._comparison_items),
                copy.deepcopy(self._sim_config),
                self.lang,
            )

    def _on_export_csv(self):
        if self._prop_data is None or self._last_sim_results is None:
            return
        fp, _ = QFileDialog.getSaveFileName(
            self, "Salva Dati CSV", str(get_exports_dir() / f"{self._prop_data['name']}_dati.csv"), "CSV (*.csv)"
        )
        if fp:
            self._run_export_async(
                "CSV",
                "Esportazione Dati CSV",
                export_results_csv,
                fp,
                self._prop_data,
                self._last_sim_results,
                copy.deepcopy(self._matrix),
                copy.deepcopy(self._sim_config),
            )

    def _on_export_json(self):
        if self._prop_data is None or self._last_sim_results is None:
            return
        fp, _ = QFileDialog.getSaveFileName(
            self, "Salva Archivio JSON", str(get_exports_dir() / f"{self._prop_data['name']}_dati.json"), "JSON (*.json)"
        )
        if fp:
            self._run_export_async(
                "JSON",
                "Esportazione Archivio JSON",
                export_results_json,
                fp,
                self._prop_data,
                self._last_sim_results,
                copy.deepcopy(self._comparison_items),
                copy.deepcopy(self._sim_config),
            )

    # ------------------------------------------------------------------
    # Dialogs & OTA Updates
    # ------------------------------------------------------------------
    def _open_env_wizard(self):
        dlg = EnvironmentWizardDialog(self, lang=self.lang)
        dlg.exec()
        self._refresh_env_badge()

    def _open_settings_dialog(self):
        dlg = SettingsDialog(self)
        dlg.open_env_wizard_requested.connect(self._open_env_wizard)
        dlg.exec()

    def _open_license_dialog(self):
        dlg = LicenseDialog(self, lang=self.lang)
        dlg.exec()

    def _check_updates(self, silent: bool = False):
        if self._upd_worker and self._upd_worker.isRunning():
            return
        if not silent:
            self.statusBar().showMessage("Controllo aggiornamenti OTA in corso…")
        self._upd_worker = UpdateCheckWorker(silent=silent)
        self._upd_worker.checked.connect(self._on_update_checked)
        self._upd_worker.start()

    def _on_update_checked(self, info: dict):
        silent = bool(info.get("silent", False))
        pal = get_theme_manager().palette
        if info.get("ok") and info.get("update_available"):
            self.btn_upd_top.setText(f"● Aggiorna v{info['remote_version']}")
            self.btn_upd_top.setStyleSheet(
                f"background-color: {pal.accent}; color: {pal.text_on_accent}; border-color: {pal.accent};"
            )
            if self._worker and self._worker.isRunning():
                self.toasts.show_toast(
                    f"Nuova versione v{info['remote_version']} disponibile (applicala al termine della CFD).",
                    kind="info",
                    duration_ms=4500,
                )
                return
            dlg = UpdateDialog(info, parent=self)
            dlg.exec()
            return

        if silent:
            return
        if info.get("not_configured"):
            self.toasts.show_toast(f"Versione v{APP_VERSION} — canale OTA non configurato.", kind="info")
        elif not info.get("ok"):
            self.toasts.show_toast(f"Verifica aggiornamenti fallita: {info.get('error', '')}", kind="warning")
        else:
            self.toasts.show_toast(f"KaioScale v{APP_VERSION} è già all'ultima versione.", kind="success")
