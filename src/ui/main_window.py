"""
KaioScale Main Application Window orchestrating all 6 tabs, live CFD worker,
automatic results propagation, parametric builder, comparison manager, and exports.
"""
import os
import sys
import json
import copy
import logging
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFrame,
    QTabWidget,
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

log = logging.getLogger("kaioscale")


class _CompareLoadWorker(QThread):
    finished_items = Signal(list, object)

    def __init__(self, filenames: tuple[str, ...], cfg: dict, mat: list[dict], cache: CFDCacheManager, sim_memo: dict):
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
            for fname in self.filenames:
                ep = get_examples_dir() / fname
                if not ep.exists():
                    continue
                pd = load_propeller_file(str(ep))
                mkey = (pd["geom_hash"], cfg_sig)
                if mkey in self.sim_memo:
                    sim = self.sim_memo[mkey]
                else:
                    cfd = self.cache.get_all_known_points_for_prop(pd, mesh_q)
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
        self.setWindowTitle(f"KaioScale v{APP_VERSION} — UIM Formula 125 Hydro GP Propeller Analyzer & CFD Suite")
        self.resize(1320, 860)

        ico_p = get_assets_dir() / "icon.ico"
        if ico_p.exists():
            self.setWindowIcon(QIcon(str(ico_p)))

        self._cache = CFDCacheManager()
        self._worker: CFDBatchWorker | None = None
        self._cmp_worker: _CompareLoadWorker | None = None
        self._upd_worker: UpdateCheckWorker | None = None
        self._sim_memo: dict = {}
        self._prop_data: dict | None = None
        self._base_prop_before_opt: dict | None = None
        self._base_sim_before_opt: dict | None = None
        self._last_cfd_results: dict = {}
        self._last_sim_results: dict | None = None
        self._comparison_items: list[dict] = []

        self._sim_config = copy.deepcopy(DEFAULT_SIM_CONFIG)
        self._sim_config["cpu_cores"] = detect_default_mpi_cores()
        self._matrix = copy.deepcopy(STANDARD_CFD_MATRIX)

        self._param_recompute_timer = QTimer(self)
        self._param_recompute_timer.setSingleShot(True)
        self._param_recompute_timer.timeout.connect(self._recompute_after_param_change)

        self._build_ui()
        self._wire_signals()

        if autoload_default:
            self._load_example_prop("F125_OPT_V2.step", auto_sim=True)

        # Non-blocking background checks after startup
        import os as _os
        if _os.environ.get("QT_QPA_PLATFORM") != "offscreen" and "--smoke-test" not in _os.sys.argv:
            QTimer.singleShot(800, self._refresh_env_badge)
            QTimer.singleShot(1500, lambda: self._check_updates(silent=True))

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Sleek Command Header Bar
        hdr = QFrame()
        hdr.setObjectName("HeaderBar")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(16, 10, 16, 10)
        hl.setSpacing(10)
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        t1 = QLabel("KaioScale")
        t1.setObjectName("AppTitle")
        t2 = QLabel("UIM F125 Hydro GP  •  CFD & Race Telemetry")
        t2.setObjectName("AppSubtitle")
        title_box.addWidget(t1)
        title_box.addWidget(t2)
        hl.addLayout(title_box)

        self.lbl_active_pill = QLabel("Nessuna elica caricata")
        self.lbl_active_pill.setObjectName("StatusPill")
        hl.addWidget(self.lbl_active_pill)
        hl.addStretch()

        self.btn_quick_run_top = QPushButton("⚡ Simula Rapida")
        self.btn_quick_run_top.setObjectName("SuccessBtn")
        self.btn_quick_run_top.setToolTip("Esegue la simulazione rapida aggiornata con i parametri attuali.")
        self.btn_quick_run_top.clicked.connect(lambda: self._run_fast_physics(switch_tab=True))

        self.btn_upd_top = QPushButton(f"Aggiornamenti (v{APP_VERSION})")
        self.btn_upd_top.clicked.connect(lambda: self._check_updates(silent=False))
        self.btn_env_top = QPushButton("⚙ Ambiente CFD / WSL2")
        self.btn_env_top.clicked.connect(self._open_env_wizard)
        self.btn_lic_top = QPushButton("Licenza")
        self.btn_lic_top.clicked.connect(self._open_license_dialog)
        hl.addWidget(self.btn_quick_run_top)
        hl.addWidget(self.btn_env_top)
        hl.addWidget(self.btn_upd_top)
        hl.addWidget(self.btn_lic_top)
        root.addWidget(hdr)

        # Main 6-Tab Workspace
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        root.addWidget(self.tabs, 1)

        self.tab_prop = TabPropeller(lang=self.lang)
        self.tab_params = TabParameters(self._sim_config, lang=self.lang)
        self.tab_sim = TabSimulation(self._matrix, lang=self.lang)
        self.tab_res = TabResults(lang=self.lang)
        self.tab_cmp = TabComparison(lang=self.lang)
        self.tab_exp = TabExport(lang=self.lang)

        self.tabs.addTab(self.tab_prop, "Elica & 3D")
        self.tabs.addTab(self.tab_params, "Parametri")
        self.tabs.addTab(self.tab_sim, "Simulazione & CFD")
        self.tabs.addTab(self.tab_res, "Risultati")
        self.tabs.addTab(self.tab_cmp, "Confronto")
        self.tabs.addTab(self.tab_exp, "Export")

        self.statusBar().showMessage("KaioScale pronto.")

    def _wire_signals(self):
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

    def _refresh_env_badge(self):
        try:
            from src.cfd.environment import detect_wsl_openfoam, detect_windows_openfoam
            ok = bool(detect_wsl_openfoam().get("available") or detect_windows_openfoam().get("available"))
            if ok:
                self.btn_env_top.setText("● CFD OpenFOAM Pronto")
                self.btn_env_top.setStyleSheet("border-color: #10B981; color: #34D399;")
            else:
                self.btn_env_top.setText("⚙ Configura WSL2 / CFD")
                self.btn_env_top.setStyleSheet("border-color: #D97706; color: #FBBF24;")
        except Exception:
            pass

    def _on_config_changed(self, cfg: dict):
        self._sim_config = cfg
        self.tab_sim.set_mode(cfg.get("sim_mode", "rapida"))
        self.tab_sim.chk_use_cache.setChecked(bool(cfg.get("use_cfd_cache", True)))
        if self._prop_data is not None and cfg.get("sim_mode", "rapida") == "rapida":
            self._param_recompute_timer.start(350)

    def _recompute_after_param_change(self):
        if self._prop_data is None:
            return
        self._run_fast_physics(switch_tab=False)
        # Re-evaluate comparison items cleanly under updated config if present
        if self._comparison_items:
            mesh_q = self._sim_config.get("mesh_quality", "standard")
            for item in self._comparison_items:
                pd_i = item["prop_data"]
                cfd_i = self._cache.get_all_known_points_for_prop(pd_i, mesh_q)
                item["sim"] = run_full_physics_suite(pd_i, cfd_i, self._matrix, self._sim_config)
            self.tab_cmp.refresh_comparison(self._comparison_items)

    def _on_preset_loaded(self, cfg: dict, mat):
        self._sim_config = cfg
        if mat:
            self.tab_sim.populate_matrix(mat)
        self.statusBar().showMessage("Preset JSON caricato.")
        if self._prop_data is not None:
            self._run_fast_physics(switch_tab=False)

    def _load_example_prop(self, filename: str, auto_sim: bool = True):
        ep = get_examples_dir() / filename
        if not ep.exists():
            QMessageBox.warning(self, "File mancante", f"Esempio non trovato:\n{ep}")
            return
        self._load_prop_path(str(ep), auto_sim=auto_sim)

    def _load_prop_path(self, path: str, auto_sim: bool = False, is_generated_opt: bool = False):
        try:
            self.statusBar().showMessage(f"Caricamento geometria {Path(path).name}...")
            QApplication.processEvents()
            pd = load_propeller_file(path)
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
        except Exception as e:
            log.exception("Errore caricamento file elica")
            QMessageBox.critical(self, "Errore Lettura STEP/STL", f"Impossibile caricare '{path}':\n{e}")

    def _generate_and_load_optimized(self):
        if self._prop_data is None:
            QMessageBox.information(self, "Elica Assente", "Carica prima un'elica di base da ottimizzare.")
            return
        # Always derive optimization from the ORIGINAL un-optimized baseline propeller so repeated
        # clicks NEVER compound _OPT_OPT suffixes or drift into surreal geometries.
        source_prop = self._base_prop_before_opt or self._prop_data
        actual_rpm = 14000.0
        src_sim = self._base_sim_before_opt or self._last_sim_results
        if src_sim:
            actual_rpm = float(src_sim.get("lap", {}).get("rpm_eng_vmax") or src_sim.get("pull_lift", {}).get("rpm_eng_vmax") or 14000.0)
        base = canonical_opt_stem(source_prop["name"])
        params = build_optimized_params_from_metrology(source_prop["metrology"], actual_rpm_eng=actual_rpm)
        params["PROP_NAME"] = base
        out_dir = str(get_exports_dir() / "_generated_opt")
        try:
            gen = generate_parametric_propeller(params, out_dir, base)
            self._load_prop_path(gen["step_path"], auto_sim=True, is_generated_opt=True)
            self.statusBar().showMessage(
                f"Generata e caricata variante ottimizzata canonica da '{source_prop['name']}': {Path(gen['step_path']).name}"
            )
        except Exception as e:
            log.exception("Errore generazione parametrica")
            QMessageBox.critical(self, "Errore Ottimizzazione", str(e))

    def _trigger_quick_or_switch(self):
        if self._prop_data is None:
            QMessageBox.warning(self, "Attenzione", "Carica prima un'elica STEP/STL.")
            return
        cfg = self.tab_params.get_config()
        if cfg.get("sim_mode") == "completa":
            self.tabs.setCurrentIndex(2)
        else:
            self._run_fast_physics(switch_tab=True)

    def _start_simulation(self, mode: str):
        if self._prop_data is None:
            QMessageBox.warning(self, "Attenzione", "Carica prima un'elica STEP/STL nel tab Elica.")
            return
        self._sim_config = self.tab_params.get_config()
        self._sim_config["sim_mode"] = mode
        self._sim_config["use_cfd_cache"] = self.tab_sim.chk_use_cache.isChecked()
        self._matrix = self.tab_sim.get_matrix_points()

        if mode == "rapida":
            self._run_fast_physics(switch_tab=True)
            return

        # Modalità COMPLETA (OpenFOAM v2412 reale)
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
            self.statusBar().showMessage("Pausa richiesta: OpenFOAM salverà l'istante corrente (writeNow)...")

    def _cancel_cfd(self):
        if self._worker and self._worker.isRunning():
            self._worker.request_cancel()
            self.statusBar().showMessage("Simulazione CFD annullata.")

    def _on_cfd_batch_finished(self, info: dict):
        self.tab_sim.set_running_state(False, is_cfd=False)
        for k, v in info.get("results_by_id", {}).items():
            self._last_cfd_results[k] = v

        if info.get("error"):
            QMessageBox.warning(self, "Errore OpenFOAM", info["error"])
            return
        if info.get("paused"):
            QMessageBox.information(
                self, "Simulazione in Pausa",
                "OpenFOAM ha salvato l'avanzamento su disco. Premi nuovamente 'Avvia Simulazione' per riprendere da latestTime.",
            )
            return
        if not info.get("cancelled"):
            self._run_fast_physics(switch_tab=True)

    def _run_fast_physics(self, switch_tab: bool = True):
        if self._prop_data is None:
            return
        self._sim_config = self.tab_params.get_config()
        self._matrix = self.tab_sim.get_matrix_points()

        # Always check cache for each enabled point if use_cfd_cache is enabled
        cfd_for_run = {}
        mesh_q = self._sim_config.get("mesh_quality", "standard")
        use_cache = bool(self._sim_config.get("use_cfd_cache", True))
        for pt in self._matrix:
            pid = pt["id"]
            if pid in self._last_cfd_results:
                cfd_for_run[pid] = self._last_cfd_results[pid]
            elif use_cache:
                hit = self._cache.lookup(self._prop_data, pt, mesh_q)
                if hit:
                    cfd_for_run[pid] = hit

        res = run_full_physics_suite(self._prop_data, cfd_for_run, self._matrix, self._sim_config)
        self._last_sim_results = res
        if self._base_prop_before_opt is self._prop_data:
            self._base_sim_before_opt = res
        self.tab_res.display_results(self._prop_data, res)
        self.tab_exp.sync_rpm(float(res.get("pull_lift", {}).get("rpm_eng_vmax", 14000.0)))
        self.tab_sim.pbar.setValue(100)
        self.tab_sim.lbl_stage.setText(
            f"Completato ({res['data_source'].upper()}): Giro {res['lap']['lap_time_s']} s | Vmax {res['lap']['vmax_kmh']} km/h"
        )
        if switch_tab:
            self.tabs.setCurrentIndex(3)

    def _add_current_to_comparison(self):
        if self._prop_data is None or self._last_sim_results is None:
            return
        nm = self._prop_data["name"]
        # Replace if same hash/name already in list, else append
        self._comparison_items = [c for c in self._comparison_items if c["prop_data"]["geom_hash"] != self._prop_data["geom_hash"]]
        self._comparison_items.append({
            "name": nm,
            "prop_data": self._prop_data,
            "sim": self._last_sim_results,
        })
        self.tab_cmp.refresh_comparison(self._comparison_items)
        self.tabs.setCurrentIndex(4)

    def _compare_current_with_refs(self):
        self._load_all_3_examples_into_comparison()
        self.tabs.setCurrentIndex(4)

    def _merge_comparison_refs(self, ref_items: list[dict]):
        """
        Preserve any user-loaded / currently active propeller(s) in comparison!
        Never delete user props when adding the 3 reference propellers.
        """
        merged: list[dict] = []
        seen_hashes: set[str] = set()

        # 1) Keep currently loaded active propeller first if it isn't already in comparison
        if self._prop_data is not None and self._last_sim_results is not None:
            cur_h = self._prop_data["geom_hash"]
            if all(c["prop_data"]["geom_hash"] != cur_h for c in self._comparison_items):
                merged.append({"name": self._prop_data["name"], "prop_data": self._prop_data, "sim": self._last_sim_results})
                seen_hashes.add(cur_h)

        # 2) Preserve existing items already added by the user (refresh reference ones in-place if updated)
        ref_by_hash = {it["prop_data"]["geom_hash"]: it for it in ref_items}
        for old in self._comparison_items:
            h = old["prop_data"]["geom_hash"]
            if h not in seen_hashes:
                merged.append(ref_by_hash.get(h, old))
                seen_hashes.add(h)

        # 3) Append missing reference propellers without disturbing existing user entries
        for it in ref_items:
            h = it["prop_data"]["geom_hash"]
            if h not in seen_hashes:
                merged.append(it)
                seen_hashes.add(h)

        self._comparison_items = merged

    def _load_all_3_examples_into_comparison(self):
        cfg = self.tab_params.get_config()
        mat = self.tab_sim.get_matrix_points()
        filenames = ("F125_OPT_V2.step", "USA.stp", "B-004-2.stp")

        # Synchronous execution in headless/automated test contexts; non-blocking QThread in live UI
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or "--smoke-test" in sys.argv:
            ref_items = []
            mesh_q = cfg.get("mesh_quality", "standard")
            for fname in filenames:
                ep = get_examples_dir() / fname
                if not ep.exists():
                    continue
                pd = load_propeller_file(str(ep))
                cfd = self._cache.get_all_known_points_for_prop(pd, mesh_q)
                sim = run_full_physics_suite(pd, cfd, mat, cfg)
                ref_items.append({"name": pd["name"], "prop_data": pd, "sim": sim})
            self._merge_comparison_refs(ref_items)
            self.tab_cmp.refresh_comparison(self._comparison_items)
            self.statusBar().showMessage(f"Confronto aggiornato ({len(self._comparison_items)} eliche, incluse le tue eliche caricate).")
            return

        if self._cmp_worker and self._cmp_worker.isRunning():
            return
        self.tab_cmp.set_loading_state(True)
        self.statusBar().showMessage("Caricamento asincrono delle 3 eliche di riferimento in corso...")
        self._cmp_worker = _CompareLoadWorker(filenames, cfg, mat, self._cache, self._sim_memo)
        self._cmp_worker.finished_items.connect(self._on_compare_3_loaded)
        self._cmp_worker.start()

    def _on_compare_3_loaded(self, items: list, err):
        self.tab_cmp.set_loading_state(False)
        if err:
            QMessageBox.warning(self, "Errore Confronto", str(err))
            return
        self._merge_comparison_refs(items)
        self.tab_cmp.refresh_comparison(self._comparison_items)
        self.statusBar().showMessage(f"Confronto aggiornato ({len(self._comparison_items)} eliche, incluse le tue eliche caricate).")

    def _remove_comparison_row(self, row: int):
        if 0 <= row < len(self._comparison_items):
            self._comparison_items.pop(row)
            self.tab_cmp.refresh_comparison(self._comparison_items)

    def _clear_comparison(self):
        self._comparison_items.clear()
        self.tab_cmp.refresh_comparison(self._comparison_items)

    def _on_export_aligned_stl(self, close_hub: bool):
        if self._prop_data is None:
            return
        def_name = f"{self._prop_data['name']}_aligned{'_closedhub' if close_hub else ''}.stl"
        fp, _ = QFileDialog.getSaveFileName(self, "Salva STL Allineata", str(get_exports_dir() / def_name), "STL (*.stl)")
        if fp:
            out = export_aligned_stl(self._prop_data, fp, close_hub=close_hub)
            QMessageBox.information(self, "STL Esportata", f"File STL salvato in:\n{out}")

    def _on_export_optimized_cad(self, actual_rpm: float):
        if self._prop_data is None:
            return
        fp, _ = QFileDialog.getSaveFileName(
            self, "Scegli Base Nome per Variante Ottimizzata (.stl + .step)",
            str(get_exports_dir() / f"{self._prop_data['name']}_OPT"), "STEP (*.step)"
        )
        if fp:
            p = Path(fp)
            src_prop = self._base_prop_before_opt or self._prop_data
            params = build_optimized_params_from_metrology(src_prop["metrology"], actual_rpm_eng=actual_rpm)
            res = generate_parametric_propeller(params, str(p.parent), p.stem)
            QMessageBox.information(
                self, "Variante Ottimizzata Esportata",
                f"Esportati con successo:\nSTL: {res['stl_path']}\nSTEP: {res['step_path']}",
            )

    def _on_export_pdf(self):
        if self._prop_data is None or self._last_sim_results is None:
            QMessageBox.information(self, "Dati mancanti", "Esegui prima una simulazione per esportare il report.")
            return
        fp, _ = QFileDialog.getSaveFileName(
            self, "Salva Report PDF", str(get_exports_dir() / f"{self._prop_data['name']}_report.pdf"), "PDF (*.pdf)"
        )
        if fp:
            out = export_results_pdf(fp, self._prop_data, self._last_sim_results, self._comparison_items, self._sim_config, self.lang)
            QMessageBox.information(self, "PDF Esportato", f"Report tecnico PDF salvato in:\n{out}")

    def _on_export_csv(self):
        if self._prop_data is None or self._last_sim_results is None:
            return
        fp, _ = QFileDialog.getSaveFileName(
            self, "Salva Dati CSV", str(get_exports_dir() / f"{self._prop_data['name']}_dati.csv"), "CSV (*.csv)"
        )
        if fp:
            out = export_results_csv(fp, self._prop_data, self._last_sim_results, self._matrix, self._sim_config)
            QMessageBox.information(self, "CSV Esportato", f"Tabella CSV salvata in:\n{out}")

    def _on_export_json(self):
        if self._prop_data is None or self._last_sim_results is None:
            return
        fp, _ = QFileDialog.getSaveFileName(
            self, "Salva Archivio JSON", str(get_exports_dir() / f"{self._prop_data['name']}_dati.json"), "JSON (*.json)"
        )
        if fp:
            out = export_results_json(fp, self._prop_data, self._last_sim_results, self._comparison_items, self._sim_config)
            QMessageBox.information(self, "JSON Esportato", f"Archivio JSON salvato in:\n{out}")

    def _open_env_wizard(self):
        dlg = EnvironmentWizardDialog(self, lang=self.lang)
        dlg.exec()
        self._refresh_env_badge()

    def _open_license_dialog(self):
        dlg = LicenseDialog(self, lang=self.lang)
        dlg.exec()

    def _check_updates(self, silent: bool = False):
        if self._upd_worker and self._upd_worker.isRunning():
            return
        if not silent:
            self.statusBar().showMessage("Controllo aggiornamenti OTA in corso...")
        self._upd_worker = UpdateCheckWorker(silent=silent)
        self._upd_worker.checked.connect(self._on_update_checked)
        self._upd_worker.start()

    def _on_update_checked(self, info: dict):
        silent = bool(info.get("silent", False))
        if info.get("ok") and info.get("update_available"):
            # Do not interrupt an active CFD batch with an unexpected modal if silent; highlight button too
            self.btn_upd_top.setText(f"● Aggiorna a v{info['remote_version']}")
            self.btn_upd_top.setStyleSheet("background-color: #0284C7; color: #FFFFFF; border-color: #22D3EE;")
            if self._worker and self._worker.isRunning():
                self.statusBar().showMessage(
                    f"Nuova versione v{info['remote_version']} disponibile (applicala al termine della CFD)."
                )
                return
            dlg = UpdateDialog(info, parent=self)
            dlg.exec()
            return

        if silent:
            return
        if info.get("not_configured"):
            QMessageBox.information(
                self,
                "Canale OTA",
                f"Versione installata: v{APP_VERSION}.\nCanale GitHub Releases non ancora collegato.",
            )
        elif not info.get("ok"):
            QMessageBox.warning(
                self,
                "Controllo Aggiornamenti",
                f"Impossibile verificare aggiornamenti in questo momento:\n{info.get('error', '')}",
            )
        else:
            QMessageBox.information(
                self,
                "KaioScale Aggiornato",
                f"Stai già usando l'ultima versione disponibile (v{APP_VERSION}).",
            )
