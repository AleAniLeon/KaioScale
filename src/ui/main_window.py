"""
KaioScale Main Application Window — v3 Frosted Glassmorphism Architecture:
  - GlassBackdropWidget with softly drifting blurred pastel aura mesh (Light & Dark)
  - Top Liquid Glass Header Bar: Brand Logo + Page Title + Active Prop Chip + Easy/Pro Switch +
    Simula + CFD Pill + [ Chiaro | Scuro ] Switch + Liquid Glass Popover + Settings + Informazioni
  - Left Floating Vertical Pill Sidebar (spring-sliding white circle across 6 sections)
  - Center 36px Rounded Frosted Inner Bay with 60fps OpenGL-safe Crossfade+Slide transitions
  - Bottom Floating Pill Propeller Selector (F125_OPT_V2 | USA | B-004-2 | +)
  - Hardened Async _PropLoadWorker with 45s timeout watchdog, guaranteed cleanup, Retry & logs
"""
from __future__ import annotations

import os
import sys
import json
import copy
import logging
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QThread, Signal, QEasingCurve, QPropertyAnimation
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QMainWindow,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QFileDialog,
    QStackedWidget,
    QGraphicsOpacityEffect,
)

from src.core.constants import DEFAULT_SIM_CONFIG, STANDARD_CFD_MATRIX
from src.core.config import (
    get_assets_dir,
    get_examples_dir,
    get_exports_dir,
    get_logs_dir,
    detect_default_mpi_cores,
)
from src.core.version import APP_RELEASE_NAME, APP_VERSION, APP_VERSION_SHORT
from src.core.updater import UpdateCheckWorker
from src.geometry.step_loader import (
    is_builtin_reference_key,
    load_propeller_file,
    load_reference_propeller,
)
from src.geometry.stl_export import export_aligned_stl
from src.cfd.runner import CFDCacheManager, CFDBatchWorker
from src.physics import run_full_physics_suite
from src.export import export_results_csv, export_results_json, export_results_pdf

from .design_tokens import STATUS_BAR_HEIGHT, get_theme_manager
from .frameless_window import (
    FramelessGlassWindowMixin,
    build_window_caption_buttons,
    toggle_window_fullscreen_or_maximize,
)
from .glass_engine import GlassBackdropWidget, FrostedGlassCard
from .logo import BrandLogoMark, render_logo_icon
from .mica import apply_window_backdrop, set_macos_fullscreen_presentation
from .components import (
    AnimatedTabHost,
    GlassButton,
    GlassCard,
    PillSegmentedControl,
    LoadingSheet,
    ToastManager,
    StatusDotWidget,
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
    TabTelemetry,
    EasyModeView,
)
from .tabs.easy_mode_view import EASY_SCENARIOS
from .widgets.env_wizard import EnvironmentWizardDialog
from .widgets.about_dialog import AboutDialog
from .widgets.update_dialog import UpdateDialog
from .widgets.settings_dialog import SettingsDialog
from .widgets.glass_popover import GlassQuickPopover
from .widgets.glass_dialog import GlassDialog
from .widgets.cfd_preflight_dialog import CfdPreflightDialog

log = logging.getLogger("KaioScale")

_PAGE_TITLES = [
    "Elica & 3D",
    "Parametri",
    "Simulazione",
    "Risultati",
    "Confronto",
    "Export",
    "Telemetrie",
]


def _is_headless() -> bool:
    return os.environ.get("QT_QPA_PLATFORM") == "offscreen" or "--smoke-test" in sys.argv


MAX_COMPARISON_PROPELLERS = 8


class _PropLoadWorker(QThread):
    finished_prop = Signal(int, object, str, str, bool)

    def __init__(self, seq: int, path: str, auto_sim: bool):
        super().__init__()
        self.seq = seq
        self.path = path
        self.auto_sim = auto_sim

    def run(self):
        try:
            if str(self.path).lower().startswith("builtin://") or (
                not os.path.isfile(self.path) and is_builtin_reference_key(self.path)
            ):
                pd = load_reference_propeller(self.path)
            else:
                if not os.path.isfile(self.path):
                    raise FileNotFoundError(f"File elica non trovato: {self.path}")
                pd = load_propeller_file(self.path)
            self.finished_prop.emit(self.seq, pd, self.path, "", self.auto_sim)
        except Exception as e:
            log.exception("Errore caricamento asincrono elica '%s'", self.path)
            self.finished_prop.emit(self.seq, None, self.path, str(e), self.auto_sim)


class _ExportWorker(QThread):
    finished_export = Signal(str, str, str)

    def __init__(self, kind: str, fn, *args, **kwargs):
        super().__init__()
        self.kind = kind
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self):
        try:
            res = self._fn(*self._args, **self._kwargs)
            self.finished_export.emit(self.kind, str(res), "")
        except Exception as e:
            log.exception("Errore esportazione %s", self.kind)
            self.finished_export.emit(self.kind, "", str(e))


class _CompareLoadWorker(QThread):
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
                try:
                    pd = load_reference_propeller(fname)
                except FileNotFoundError:
                    continue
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


class _GlassStatusBarProxy:
    """Lightweight statusBar() adapter routing `.showMessage()` into our integrated glass footer pill."""

    def __init__(self, label: QLabel):
        self._label = label

    def showMessage(self, text: str, _timeout_ms: int = 0):
        self._label.setText(str(text))

    def currentMessage(self) -> str:
        return self._label.text()


class KaioScaleMainWindow(FramelessGlassWindowMixin, QMainWindow):
    prop_load_completed = Signal(bool, str)

    def __init__(self, lang: str = "it", autoload_default: bool = True):
        super().__init__()
        self._init_frameless_glass_window()
        self.lang = lang
        self.setWindowTitle(f"{APP_RELEASE_NAME} (v{APP_VERSION}) — UIM Formula 125 Hydro GP")
        self.resize(1380, 880)
        self.setMinimumSize(1280, 720)

        ico_p = get_assets_dir() / "icon.ico"
        self.setWindowIcon(QIcon(str(ico_p)) if ico_p.exists() else render_logo_icon("light"))

        self._cache = CFDCacheManager()
        self._worker: CFDBatchWorker | None = None
        self._prop_workers: list[_PropLoadWorker] = []
        self._load_seq = 0
        self._active_load_path = ""
        self._active_load_auto_sim = False
        self._prop_load_timeout_ms = 45000
        self._exp_worker: _ExportWorker | None = None
        self._cmp_worker: _CompareLoadWorker | None = None
        self._upd_worker: UpdateCheckWorker | None = None

        self._sim_memo: dict = {}
        self._prop_data: dict | None = None
        self._last_cfd_results: dict = {}
        self._last_sim_results: dict | None = None
        self._comparison_items: list[dict] = []
        self._revealed_tabs: set[int] = set()
        self._last_easy_sig: tuple | None = None
        self._rox_ai_dialog = None

        self._sim_config = copy.deepcopy(DEFAULT_SIM_CONFIG)
        self._sim_config["cpu_cores"] = detect_default_mpi_cores()
        self._matrix = copy.deepcopy(STANDARD_CFD_MATRIX)

        self._param_recompute_timer = QTimer(self)
        self._param_recompute_timer.setSingleShot(True)
        self._param_recompute_timer.timeout.connect(self._recompute_after_param_change)

        self._load_timeout_timer = QTimer(self)
        self._load_timeout_timer.setSingleShot(True)
        self._load_timeout_timer.timeout.connect(self._on_prop_load_timeout)

        self._glass_sync_timer = QTimer(self)
        self._glass_sync_timer.setSingleShot(True)
        self._glass_sync_timer.setInterval(75)
        self._glass_sync_timer.timeout.connect(self._apply_glass_settings_debounced)

        self._build_ui()
        self._wire_signals()
        self._wire_shortcuts()

        tm = get_theme_manager()
        self._apply_window_theme(tm.palette)
        tm.theme_changed.connect(self._apply_window_theme)
        tm.glass_changed.connect(self._on_glass_settings_changed)

        if autoload_default:
            self._load_example_prop("F125_OPT_V2.step", auto_sim=True, sync_override=True)

        if not _is_headless():
            QTimer.singleShot(800, self._refresh_env_badge)
            QTimer.singleShot(1600, lambda: self._check_updates(silent=True))

    def _build_ui(self):
        # Soft pastel blurred mesh central backdrop
        central = GlassBackdropWidget()
        self.backdrop = central
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 10, 14, 4)
        root.setSpacing(6)

        # =====================================================================
        # TOP FROSTED GLASS HEADER BAR (Exact smart-home top bar structure!)
        # =====================================================================
        hdr = FrostedGlassCard(radius=24, elevated=True, enable_tilt=False)
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(10, 7, 10, 7)
        hl.setSpacing(5)

        self._brand = BrandLogoMark(icon_size=32, show_subtitle=False)
        hl.addWidget(self._brand)

        self.lbl_page_title = QLabel("Elica & 3D")
        self.lbl_page_title.setObjectName("SectionTitle")
        hl.addWidget(self.lbl_page_title)

        self.lbl_active_pill = QLabel("Nessuna elica")
        self.lbl_active_pill.setObjectName("StatusPill")
        self.lbl_active_pill.setMinimumWidth(148)
        self.lbl_active_pill.setMaximumWidth(256)
        hl.addWidget(self.lbl_active_pill)
        hl.addStretch(1)

        # Liquid Easy | Pro mode selector
        self.mode_switch = PillSegmentedControl(
            [("Easy", "sparkle"), ("Pro", "sliders")],
            pill_style="gradient",
            height=36,
        )
        self.mode_switch.setToolTip("Passa tra Modalità Easy (3 passi guidati) e Modalità Pro (completa)")
        self.mode_switch.currentChanged.connect(self._on_mode_pill_changed)

        self.btn_quick_run_top = GlassButton("Simula")
        self.btn_quick_run_top.setObjectName("PrimaryBtn")
        self.btn_quick_run_top.setFixedHeight(36)
        self.btn_quick_run_top.setToolTip("Esegue la simulazione fisica rapida aggiornata.")
        self.btn_quick_run_top.clicked.connect(lambda: self._run_fast_physics(switch_tab=True))

        self.btn_env_top = GlassButton("CFD")
        self.btn_env_top.setFixedHeight(36)
        self.btn_env_top.setToolTip("Stato e installazione OpenFOAM v2412 (Windows Nativo o WSL2).")
        self.btn_env_top.clicked.connect(self._open_env_wizard)

        # Unified Light / Dark liquid pill switch (never clips at 1280px+)
        self.theme_switch = PillSegmentedControl(
            [("Chiaro", "sun"), ("Scuro", "moon")],
            pill_style="white",
            height=36,
        )
        self.theme_switch.currentChanged.connect(self._on_theme_pill_changed)

        self.btn_upd_top = GlassButton(APP_VERSION_SHORT)
        self.btn_upd_top.setObjectName("GhostBtn")
        self.btn_upd_top.setFixedHeight(34)
        self.btn_upd_top.setToolTip(f"{APP_RELEASE_NAME} (v{APP_VERSION}) — Controlla aggiornamenti OTA opzionali su GitHub Releases.")
        self.btn_upd_top.clicked.connect(lambda: self._check_updates(silent=False))

        self.btn_glass_top = GlassButton("")
        self.btn_glass_top.setFixedSize(36, 36)
        self.btn_glass_top.setToolTip("Controllo rapido Liquid Glass (Trasparenza, Sfocatura, Effetti)")
        self._glass_popover: GlassQuickPopover | None = None
        self.btn_glass_top.clicked.connect(self._toggle_glass_popover)

        self.btn_settings_top = GlassButton("")
        self.btn_settings_top.setFixedSize(36, 36)
        self.btn_settings_top.setToolTip("Impostazioni, Temi Colore e Riduci movimento (Ctrl+,)")
        self.btn_settings_top.clicked.connect(self._open_settings_dialog)

        self.btn_about_top = GlassButton("Info")
        self.btn_about_top.setObjectName("GhostBtn")
        self.btn_about_top.setFixedHeight(34)
        self.btn_about_top.setToolTip("Informazioni su KaioScale, versione, crediti, cartella log e note open source")
        self.btn_about_top.clicked.connect(self._open_about_dialog)

        hl.addWidget(self.mode_switch)
        hl.addWidget(self.btn_quick_run_top)
        hl.addWidget(self.btn_env_top)
        hl.addWidget(self.theme_switch)
        hl.addWidget(self.btn_glass_top)
        hl.addWidget(self.btn_upd_top)
        hl.addWidget(self.btn_settings_top)
        hl.addWidget(self.btn_about_top)

        cap_box, self.btn_win_min, self.btn_win_max, self.btn_win_close = build_window_caption_buttons(self)
        hl.addWidget(cap_box)
        self._bind_header_drag_bar(hdr)
        root.addWidget(hdr)

        # =====================================================================
        # MODE STACK: Pro Workspace (AnimatedTabHost) <-> Easy Guided Workspace
        # =====================================================================
        self._mode_stack = QStackedWidget()
        self.tabs = AnimatedTabHost()
        self.easy_view = EasyModeView()
        self._mode_stack.addWidget(self.tabs)       # index 0 = Pro
        self._mode_stack.addWidget(self.easy_view)  # index 1 = Easy
        root.addWidget(self._mode_stack, 1)

        tm_init = get_theme_manager()
        self._ui_mode = tm_init.ui_mode
        self._mode_stack.setCurrentIndex(1 if self._ui_mode == "easy" else 0)
        self.mode_switch.set_current_index(0 if self._ui_mode == "easy" else 1, animate=False, emit_signal=False)
        if self._ui_mode == "easy":
            self.lbl_page_title.setText("Modalità Easy")

        self.tab_prop = TabPropeller(lang=self.lang)
        self.tab_params = TabParameters(self._sim_config, lang=self.lang)
        self.tab_sim = TabSimulation(self._matrix, lang=self.lang)
        self.tab_res = TabResults(lang=self.lang)
        self.tab_cmp = TabComparison(lang=self.lang)
        self.tab_exp = TabExport(lang=self.lang)
        self.tab_tel = TabTelemetry(lang=self.lang)

        self.tabs.addTab(self.tab_prop, "1. Elica", icon_name="propeller")
        self.tabs.addTab(self.tab_params, "2. Parametri", icon_name="sliders")
        self.tabs.addTab(self.tab_sim, "3. Simulazione", icon_name="play")
        self.tabs.addTab(self.tab_res, "4. Risultati", icon_name="chart")
        self.tabs.addTab(self.tab_cmp, "5. Confronto", icon_name="compare")
        self.tabs.addTab(self.tab_exp, "6. Export", icon_name="export")
        self.tabs.addTab(self.tab_tel, "Telemetrie", icon_name="telemetry")

        self.toasts = ToastManager(self)
        self.loading_sheet = LoadingSheet(parent=self)

        # Integrated Frosted-Glass Footer Status Bar (replaces plain native QStatusBar!)
        self.glass_status_bar = FrostedGlassCard(radius=16, elevated=False, enable_tilt=False)
        self.glass_status_bar.setFixedHeight(STATUS_BAR_HEIGHT)
        sbl = QHBoxLayout(self.glass_status_bar)
        sbl.setContentsMargins(14, 4, 16, 4)
        sbl.setSpacing(8)
        self.status_dot = StatusDotWidget(size=12)
        self.lbl_status_msg = QLabel("KaioScale pronto.")
        self.lbl_status_msg.setObjectName("MutedText")
        self.lbl_status_right = QLabel(f"{APP_RELEASE_NAME} (v{APP_VERSION})  •  UIM Formula 125 Hydro GP")
        self.lbl_status_right.setObjectName("MutedText")
        sbl.addWidget(self.status_dot, 0, Qt.AlignVCenter)
        sbl.addWidget(self.lbl_status_msg, 1, Qt.AlignVCenter)
        sbl.addWidget(self.lbl_status_right, 0, Qt.AlignVCenter)
        root.addWidget(self.glass_status_bar)

        self._status_proxy = _GlassStatusBarProxy(self.lbl_status_msg)
        self.statusBar().showMessage("KaioScale pronto.")

    def statusBar(self):  # type: ignore[override]
        if hasattr(self, "_status_proxy"):
            return self._status_proxy
        return super().statusBar()

    def showEvent(self, event):
        super().showEvent(event)
        self._ensure_win32_frame_styles()
        apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, transient=False)
        if os.name == "nt" and not _is_headless() and not self._desktop_lum_timer.isActive():
            self._desktop_lum_timer.start()
            QTimer.singleShot(150, self._poll_desktop_luminance)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if sys.platform == "darwin" and not _is_headless() and hasattr(self, "_glass_sync_timer"):
            self._glass_sync_timer.start()

    def changeEvent(self, event):
        from PySide6.QtCore import QEvent

        super().changeEvent(event)
        if event.type() in (QEvent.ActivationChange, QEvent.WindowStateChange):
            bd = getattr(self, "backdrop", None)
            if bd is not None and hasattr(bd, "set_window_active"):
                bd.set_window_active(self.isActiveWindow() and not self.isMinimized())
            if sys.platform == "darwin" and not _is_headless():
                is_fs_active = bool(self.isFullScreen() and self.isActiveWindow() and not self.isMinimized())
                set_macos_fullscreen_presentation(self, is_fs_active)
                if event.type() == QEvent.WindowStateChange and hasattr(self, "_glass_sync_timer"):
                    self._glass_sync_timer.start()
            btn_max = getattr(self, "btn_win_max", None)
            if btn_max is not None:
                btn_max.update()

    def _on_glass_settings_changed(self):
        if _is_headless():
            self._apply_glass_settings_debounced()
        else:
            self._glass_sync_timer.start()

    def _apply_glass_settings_debounced(self):
        apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, transient=False)
        cw = self.centralWidget()
        if cw is not None:
            cw.update()
        self.update()

    def _wire_signals(self):
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.tabs.bottom_bar.propeller_selected.connect(self._on_bottom_bar_prop_selected)
        self.tabs.bottom_bar.propeller_removed.connect(self._on_bottom_bar_prop_removed)
        self.tabs.bottom_bar.add_file_clicked.connect(self._on_bottom_bar_add_clicked)
        self.tabs.rox_ai_button.clicked.connect(self._open_rox_ai_assistant)

        self.tab_prop.load_file_requested.connect(lambda p: self._load_prop_path(p, auto_sim=True))
        self.tab_prop.load_example_requested.connect(lambda fn: self._load_example_prop(fn, auto_sim=True))
        self.tab_prop.run_quick_sim_requested.connect(self._trigger_quick_or_switch)
        self.tab_prop.add_to_comparison_requested.connect(self._add_current_to_comparison)

        self.tab_params.config_changed.connect(self._on_config_changed)
        self.tab_params.preset_loaded.connect(self._on_preset_loaded)

        self.tab_sim.start_simulation_requested.connect(self._start_simulation)
        self.tab_sim.pause_requested.connect(self._pause_cfd)
        self.tab_sim.cancel_requested.connect(self._cancel_cfd)
        self.tab_sim.open_env_wizard_requested.connect(self._open_env_wizard)
        self.tab_sim.cfd_options_changed.connect(self._on_sim_cfd_options_changed)

        self.tab_res.add_to_comparison_requested.connect(self._add_current_to_comparison)
        self.tab_res.compare_with_refs_requested.connect(self._compare_current_with_refs)
        self.tab_res.go_export_requested.connect(lambda: self.tabs.setCurrentIndex(5))

        self.tab_cmp.add_current_prop_requested.connect(self._add_current_to_comparison)
        self.tab_cmp.load_all_3_refs_requested.connect(self._load_all_3_examples_into_comparison)
        self.tab_cmp.remove_selected_requested.connect(self._remove_comparison_row)
        self.tab_cmp.clear_comparison_requested.connect(self._clear_comparison)

        self.tab_exp.export_stl_aligned_requested.connect(self._on_export_aligned_stl)
        self.tab_exp.export_pdf_requested.connect(self._on_export_pdf)
        self.tab_exp.export_csv_requested.connect(self._on_export_csv)
        self.tab_exp.export_json_requested.connect(self._on_export_json)
        self.tab_tel.toast_requested.connect(
            lambda msg, kind: self.toasts.show_toast(msg, kind=kind)
        )

        self.easy_view.select_example_requested.connect(lambda fn: self._load_example_prop(fn, auto_sim=True))
        self.easy_view.load_custom_file_requested.connect(lambda p: self._load_prop_path(p, auto_sim=True))
        self.easy_view.run_easy_simulation_requested.connect(self._run_easy_scenario)
        self.easy_view.reset_pro_defaults_requested.connect(self._reset_pro_defaults_from_easy)
        self.easy_view.show_details_pro_requested.connect(self._open_pro_details_from_easy)

    def _wire_shortcuts(self):
        for i in range(self.tabs.count()):
            sc = QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self)
            sc.activated.connect(lambda idx=i: self.tabs.setCurrentIndex(idx))
        sc_set = QShortcut(QKeySequence("Ctrl+,"), self)
        sc_set.activated.connect(self._open_settings_dialog)
        sc_fs = QShortcut(QKeySequence.FullScreen, self)
        sc_fs.activated.connect(lambda: toggle_window_fullscreen_or_maximize(self))
        sc_f11 = QShortcut(QKeySequence("F11"), self)
        sc_f11.activated.connect(lambda: toggle_window_fullscreen_or_maximize(self))
        sc_esc = QShortcut(QKeySequence("Escape"), self)
        sc_esc.activated.connect(self._exit_fullscreen_if_active)

    def _exit_fullscreen_if_active(self):
        if self.isFullScreen():
            toggle_window_fullscreen_or_maximize(self)

    def _warn_propeller_slot_limit(self):
        msg = (
            f"Puoi tenere al massimo {MAX_COMPARISON_PROPELLERS} eliche contemporaneamente "
            f"nella barra e nel confronto.\n\n"
            f"Rimuovine una dal confronto (o fai clic destro su un'elica nella barra in basso) "
            f"prima di aggiungerne un'altra."
        )
        self.toasts.show_toast(
            f"Limite {MAX_COMPARISON_PROPELLERS} eliche raggiunto: rimuovine una dal confronto.",
            kind="warning",
            duration_ms=4200,
        )
        if not _is_headless():
            GlassDialog.show_warning(self, f"Limite {MAX_COMPARISON_PROPELLERS} Eliche Raggiunto", msg)

    def _on_bottom_bar_add_clicked(self):
        if self.tabs.bottom_bar.count() >= MAX_COMPARISON_PROPELLERS:
            self._warn_propeller_slot_limit()
            return
        self.tab_prop._browse_file()

    def _on_bottom_bar_prop_removed(self, label: str, key: str):
        before = len(self._comparison_items)
        lbl_l = str(label or "").strip().lower()
        key_l = str(key or "").strip().lower()
        self._comparison_items = [
            c
            for c in self._comparison_items
            if str(c.get("name", "")).strip().lower() != lbl_l
            and str(c.get("prop_data", {}).get("source_path", "")).strip().lower() != key_l
        ]
        if len(self._comparison_items) != before:
            self.tab_cmp.refresh_comparison(self._comparison_items)
        self.toasts.show_toast(f"Rimossa '{label}' dalla barra e dal confronto.", kind="info")

    def _on_bottom_bar_prop_selected(self, key: str):
        if str(key).lower().startswith("builtin://"):
            self._load_example_prop(key, auto_sim=True)
        elif os.path.isabs(key) and os.path.isfile(key):
            self._load_prop_path(key, auto_sim=True)
        else:
            self._load_example_prop(key, auto_sim=True)

    def _on_mode_pill_changed(self, idx: int):
        self.set_ui_mode("easy" if idx == 0 else "pro", animate=True)

    def set_ui_mode(self, mode: str, animate: bool = True):
        if mode not in ("easy", "pro"):
            return
        self._ui_mode = mode
        get_theme_manager().set_ui_mode(mode)
        self.mode_switch.set_current_index(0 if mode == "easy" else 1, animate=animate, emit_signal=False)
        target_idx = 1 if mode == "easy" else 0
        if self._mode_stack.currentIndex() != target_idx:
            dur = get_theme_manager().duration(260) if animate else 0
            self._mode_stack.setCurrentIndex(target_idx)
            if dur > 0 and target_idx == 1:
                eff = QGraphicsOpacityEffect(self.easy_view)
                eff.setOpacity(0.0)
                self.easy_view.setGraphicsEffect(eff)
                anim = QPropertyAnimation(eff, b"opacity", self.easy_view)
                anim.setDuration(dur)
                anim.setStartValue(0.0)
                anim.setEndValue(1.0)
                anim.setEasingCurve(QEasingCurve.OutCubic)
                anim.finished.connect(lambda: self.easy_view.setGraphicsEffect(None))
                self._mode_anim = anim
                anim.start()
        if mode == "easy":
            self.lbl_page_title.setText("Modalità Easy")
            self.easy_view.set_pro_customized(self._is_pro_customized())
            if self._prop_data is not None:
                self.easy_view.sync_propeller(self._prop_data)
                if self._last_sim_results is not None:
                    sig = (id(self._prop_data), id(self._last_sim_results), len(self._comparison_items))
                    if sig != self._last_easy_sig:
                        self._last_easy_sig = sig
                        self.easy_view.display_results(self._prop_data, self._last_sim_results, self._comparison_items)
        else:
            idx = self.tabs.currentIndex()
            if 0 <= idx < len(_PAGE_TITLES):
                self.lbl_page_title.setText(_PAGE_TITLES[idx])

    def _is_pro_customized(self) -> bool:
        """Detect if the user modified physical parameters in Pro relative to standard UIM F125 defaults."""
        cfg = self.tab_params.get_config()
        checks = (
            abs(float(cfg.get("mass_kg", 190.0)) - float(DEFAULT_SIM_CONFIG["mass_kg"])) > 0.2,
            abs(float(cfg.get("gear_ratio", 1.5556)) - float(DEFAULT_SIM_CONFIG["gear_ratio"])) > 0.002,
            abs(float(cfg.get("engine_power_scale", 1.06)) - float(DEFAULT_SIM_CONFIG["power_scale"])) > 0.005,
            abs(float(cfg.get("base_immersion_pct", 50.0)) - float(DEFAULT_SIM_CONFIG["base_submergence_pct"])) > 0.2,
            abs(float(cfg.get("lift_travel_mm", 45.0)) - float(DEFAULT_SIM_CONFIG["lift_stroke_mm"])) > 0.2,
            cfg.get("water_state", "smooth") == "choppy",
            cfg.get("circuit_mode", "reference") == "custom",
        )
        return any(checks)

    def _reset_pro_defaults_from_easy(self):
        self.tab_params._on_reset()
        self.easy_view.set_pro_customized(False)
        self.toasts.show_toast("Parametri UIM F125 ripristinati allo standard.", kind="info")

    def _open_pro_details_from_easy(self):
        self.set_ui_mode("pro", animate=True)
        self.tabs.setCurrentIndex(3)

    def _run_easy_scenario(self, scenario_id: str):
        """
        Run the chosen Easy scenario using the EXACT same physics engine as Pro.
        NEVER overwrites Pro parameters in TabParameters!
        """
        if self._prop_data is None:
            self.toasts.show_toast("Seleziona prima un'elica.", kind="warning")
            return
        scen = next((s for s in EASY_SCENARIOS if s["id"] == scenario_id), EASY_SCENARIOS[0])
        base_cfg = copy.deepcopy(self.tab_params.get_config())
        eff_cfg = copy.deepcopy(base_cfg)
        for k, v in scen.get("config_overrides", {}).items():
            eff_cfg[k] = v
        # Ensure lift flag maps identically to physics keys
        if "lift_enabled" in eff_cfg:
            eff_cfg["lift_active"] = bool(eff_cfg["lift_enabled"])

        allowed_ids = set(scen.get("point_ids", []))
        eff_mat = copy.deepcopy(STANDARD_CFD_MATRIX)
        for pt in eff_mat:
            pt["enabled"] = (pt["id"] in allowed_ids) if allowed_ids else True

        mesh_q = eff_cfg.get("mesh_quality", "standard")
        use_cache = bool(eff_cfg.get("use_cfd_cache", True))
        cfd_for_run: dict = {}
        for pt in eff_mat:
            pid = pt["id"]
            if self._last_cfd_results and pid in self._last_cfd_results:
                cfd_for_run[pid] = self._last_cfd_results[pid]
            elif use_cache:
                hit = self._cache.lookup(self._prop_data, pt, mesh_q)
                if hit:
                    cfd_for_run[pid] = hit

        res = run_full_physics_suite(self._prop_data, cfd_for_run, eff_mat, eff_cfg)
        self._last_sim_results = res
        self.tab_res.display_results(self._prop_data, res)
        self.tab_sim.record_fast_simulation_summary(self._prop_data["name"], res)
        self.easy_view.display_results(self._prop_data, res, self._comparison_items)
        self.easy_view.set_step(2)

    def _on_theme_pill_changed(self, idx: int):
        new_mode = "dark" if idx == 1 else "light"
        tm = get_theme_manager()
        if (tm.palette.is_dark and new_mode == "dark") or (not tm.palette.is_dark and new_mode == "light"):
            return
        tm.set_mode(new_mode)
        pal = tm.palette
        self.toasts.show_toast(
            f"Tema {pal.theme_label} ({'Scuro' if pal.is_dark else 'Chiaro'}) attivato",
            kind="info",
            duration_ms=1900,
        )

    def _apply_window_theme(self, pal):
        apply_window_backdrop(self, is_dark=pal.is_dark, transient=False)
        self.setWindowIcon(render_logo_icon("dark" if pal.is_dark else "light", palette=pal))
        self.theme_switch.set_current_index(1 if pal.is_dark else 0, animate=False, emit_signal=False)
        self.btn_quick_run_top.setIcon(svg_icon("play", "#FFFFFF", 14))
        self.btn_env_top.setIcon(svg_icon("cpu", pal.indigo, 15))
        self.btn_glass_top.setIcon(svg_icon("water", pal.accent, 16))
        self.btn_settings_top.setIcon(svg_icon("settings", pal.text_primary, 16))
        round_style = (
            f"QPushButton {{ background-color: {pal.bg_control}; border: 1px solid {pal.border_card}; "
            f"border-radius: 18px; padding: 0px; }}"
            f"QPushButton:hover {{ background-color: {pal.bg_control_hover}; }}"
        )
        self.btn_glass_top.setStyleSheet(round_style)
        self.btn_settings_top.setStyleSheet(round_style)
        if self._prop_data is not None and self._last_sim_results is not None:
            self.tab_res.display_results(self._prop_data, self._last_sim_results)
        if self._comparison_items:
            self.tab_cmp.refresh_comparison(self._comparison_items)

    def _on_tab_changed(self, idx: int):
        if 0 <= idx < len(_PAGE_TITLES):
            self.lbl_page_title.setText(_PAGE_TITLES[idx])
        # Telemetrie is fully independent from propeller selector dock and exposes the RoxAI orb bottom-left
        if hasattr(self.tabs, "bottom_bar"):
            self.tabs.bottom_bar.setVisible(idx != 6)
        if hasattr(self.tabs, "rox_ai_button"):
            self.tabs.rox_ai_button.setVisible(idx == 6)
        if idx != 6 and self._rox_ai_dialog is not None and self._rox_ai_dialog.isVisible():
            self._rox_ai_dialog.hide()
        if idx == 3:
            self.tab_res.replay_gauge_animations()
        elif idx == 4:
            self.tab_cmp.replay_gauge_animations()
        if idx in self._revealed_tabs or _is_headless():
            return
        self._revealed_tabs.add(idx)
        w = self.tabs.currentWidget()
        if w is not None and idx != 0:
            cards = w.findChildren(GlassCard)
            if cards:
                stagger_reveal(cards[:6], step_ms=45)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.loading_sheet.isVisible():
            self.loading_sheet.setGeometry(self.rect())

    def _refresh_env_badge(self):
        try:
            pal = get_theme_manager().palette
            if sys.platform == "darwin":
                from src.cfd.environment import detect_docker_openfoam, detect_macos_openfoam

                mac_info = detect_macos_openfoam()
                doc_info = detect_docker_openfoam()
                if mac_info.get("available"):
                    self.btn_env_top.setText("● CFD Mac")
                    self.btn_env_top.setToolTip("OpenFOAM v2412 nativo macOS attivo e pronto.")
                    self.btn_env_top.setStyleSheet(f"border-color: {pal.success}; color: {pal.success}; padding: 6px 12px;")
                elif doc_info.get("available"):
                    self.btn_env_top.setText("● CFD Docker")
                    self.btn_env_top.setToolTip("OpenFOAM v2412 via Docker/Colima attivo e pronto.")
                    self.btn_env_top.setStyleSheet(f"border-color: {pal.success}; color: {pal.success}; padding: 6px 12px;")
                else:
                    self.btn_env_top.setText("● CFD Setup")
                    self.btn_env_top.setToolTip("OpenFOAM macOS non ancora configurato: clicca per configurarlo.")
                    self.btn_env_top.setStyleSheet(f"border-color: {pal.indigo}; color: {pal.indigo}; padding: 6px 12px;")
                return
            from src.cfd.environment import detect_windows_openfoam, detect_wsl_openfoam

            win_info = detect_windows_openfoam()
            wsl_info = detect_wsl_openfoam()
            if win_info.get("available"):
                self.btn_env_top.setText("● CFD Win")
                self.btn_env_top.setToolTip("OpenFOAM v2412 Windows Nativo attivo e pronto.")
                self.btn_env_top.setStyleSheet(f"border-color: {pal.success}; color: {pal.success}; padding: 6px 12px;")
            elif wsl_info.get("available"):
                self.btn_env_top.setText("● CFD WSL2")
                self.btn_env_top.setToolTip("OpenFOAM v2412 WSL2 attivo e pronto.")
                self.btn_env_top.setStyleSheet(f"border-color: {pal.success}; color: {pal.success}; padding: 6px 12px;")
            else:
                self.btn_env_top.setText("● CFD Setup")
                self.btn_env_top.setToolTip("OpenFOAM non ancora configurato: clicca per configurarlo.")
                self.btn_env_top.setStyleSheet(f"border-color: {pal.indigo}; color: {pal.indigo}; padding: 6px 12px;")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Unified Single Source of Truth for Physics & Config Updates
    # ------------------------------------------------------------------
    def _compute_sim_for_prop(self, pd: dict, override_cfd: dict | None = None) -> dict:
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
        self.easy_view.set_pro_customized(self._is_pro_customized())
        self.tab_sim.set_mode(cfg.get("sim_mode", "rapida"))
        self.tab_sim.chk_use_cache.setChecked(bool(cfg.get("use_cfd_cache", True)))
        self.tab_sim.set_cfd_options(
            cfg.get("mesh_quality", "standard"),
            int(cfg.get("cpu_cores") or detect_default_mpi_cores()),
        )
        if self._prop_data is not None and cfg.get("sim_mode", "rapida") == "rapida":
            self._param_recompute_timer.start(320)

    def _on_sim_cfd_options_changed(self, mesh_quality: str, cpu_cores: int):
        self.tab_params.cmb_mesh.blockSignals(True)
        self.tab_params.spn_cores.blockSignals(True)
        mi = self.tab_params.cmb_mesh.findData(mesh_quality)
        if mi >= 0:
            self.tab_params.cmb_mesh.setCurrentIndex(mi)
        self.tab_params.spn_cores.setValue(max(1, min(self.tab_params.spn_cores.maximum(), int(cpu_cores))))
        self.tab_params.cmb_mesh.blockSignals(False)
        self.tab_params.spn_cores.blockSignals(False)
        self._sim_config["mesh_quality"] = mesh_quality
        self._sim_config["cpu_cores"] = int(cpu_cores)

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
    # Bulletproof Async Propeller Loading (Timeout + Finally + Retry)
    # ------------------------------------------------------------------
    def _close_loading_ui(self):
        self._load_timeout_timer.stop()
        self.loading_sheet.hide_loading()
        self.tab_prop.set_loading_skeleton(False)
        cw = self.centralWidget()
        if cw is not None:
            cw.update()
        self.update()

    def _show_prop_load_error(self, path: str, err: str, auto_sim: bool):
        log_file = get_logs_dir() / "kaioscale.log"
        log.error("Caricamento elica fallito (%s): %s", path, err)
        self.statusBar().showMessage(f"Errore caricamento {Path(path).name}: {err}")
        self.prop_load_completed.emit(False, err)
        if _is_headless():
            return
        act = GlassDialog.show_error(
            self,
            "Errore Caricamento Elica",
            f"Impossibile caricare '{Path(path).name}'.",
            details=f"{err}\n\nLog diagnostico salvato in:\n{log_file}",
            allow_retry=True,
        )
        if act == "retry":
            self._load_prop_path(path, auto_sim=auto_sim)

    def _load_example_prop(self, filename: str, auto_sim: bool = True, sync_override: bool = False):
        clean_name = str(filename or "").strip()
        if clean_name.lower().startswith("builtin://"):
            clean_name = clean_name[len("builtin://"):]
        ep = get_examples_dir() / os.path.basename(clean_name)
        if ep.exists():
            self._load_prop_path(str(ep), auto_sim=auto_sim, sync_override=sync_override)
            return
        if is_builtin_reference_key(clean_name):
            self._load_prop_path(f"builtin://{os.path.basename(clean_name)}", auto_sim=auto_sim, sync_override=sync_override)
            return
        self._close_loading_ui()
        self._show_prop_load_error(
            str(ep),
            f"File di riferimento '{filename}' non trovato nella cartella risorse ({get_examples_dir()}).",
            auto_sim=auto_sim,
        )

    def _load_prop_path(self, path: str, auto_sim: bool = False, sync_override: bool = False):
        is_ref_uri = str(path).lower().startswith("builtin://")
        cand_stem = Path(path[len("builtin://"):] if is_ref_uri else path).stem
        if not is_ref_uri and self.tabs.bottom_bar.is_full_for(cand_stem, path):
            self._warn_propeller_slot_limit()
            self.prop_load_completed.emit(False, "Limite massimo di 8 eliche raggiunto.")
            return

        if sync_override:
            try:
                pd = load_reference_propeller(path) if is_ref_uri else load_propeller_file(path)
                self._finish_load_prop(pd, auto_sim=auto_sim)
                self.prop_load_completed.emit(True, pd["name"])
            except Exception as e:
                log.exception("Errore caricamento sincrono elica '%s'", path)
                self._show_prop_load_error(path, str(e), auto_sim=auto_sim)
            finally:
                self._close_loading_ui()
            return

        self._load_seq += 1
        seq = self._load_seq
        self._active_load_path = path
        self._active_load_auto_sim = auto_sim

        try:
            self.tab_prop.set_loading_skeleton(True)
            self.loading_sheet.show_loading(
                f"Caricamento {Path(path).name}",
                "Estrazione mesh 3D, allineamento asse +Z e metrologia radiale 0.3R–0.9R…",
            )
            self.statusBar().showMessage(f"Caricamento asincrono {Path(path).name}…")
            w = _PropLoadWorker(seq, path, auto_sim)
            w.finished_prop.connect(self._on_prop_loaded_async)
            w.finished.connect(lambda worker=w: self._cleanup_prop_worker(worker))
            self._prop_workers.append(w)
            self._load_timeout_timer.start(self._prop_load_timeout_ms)
            w.start()
        except Exception as e:
            self._close_loading_ui()
            self._show_prop_load_error(path, str(e), auto_sim=auto_sim)

    def _cleanup_prop_worker(self, worker: _PropLoadWorker):
        try:
            if worker in self._prop_workers:
                self._prop_workers.remove(worker)
            worker.deleteLater()
        except Exception:
            pass

    def _on_prop_load_timeout(self):
        self._load_seq += 1
        self._close_loading_ui()
        self._show_prop_load_error(
            self._active_load_path or "elica",
            f"Timeout superato ({self._prop_load_timeout_ms // 1000} s) durante la lettura del file CAD.",
            auto_sim=self._active_load_auto_sim,
        )

    def _on_prop_loaded_async(self, seq: int, pd, path: str, err: str, auto_sim: bool):
        if seq != self._load_seq:
            return
        try:
            if err or pd is None:
                self._show_prop_load_error(path, err or "Geometria vuota o non leggibile.", auto_sim=auto_sim)
                return
            self._finish_load_prop(pd, auto_sim=auto_sim)
            self.toasts.show_toast(
                f"Caricata {pd['name']} — D {pd['metrology']['D_mm']:.1f} mm • Passo {pd['metrology']['pitch_chord_07_in']:.2f}\"",
                kind="success",
            )
            self.prop_load_completed.emit(True, pd["name"])
        except Exception as e:
            log.exception("Errore post-elaborazione elica '%s'", path)
            self._show_prop_load_error(path, str(e), auto_sim=auto_sim)
        finally:
            self._close_loading_ui()

    def _finish_load_prop(self, pd: dict, auto_sim: bool = False):
        self._prop_data = pd
        known_cfd = self._cache.get_all_known_points_for_prop(pd, self._sim_config.get("mesh_quality", "standard"))
        self._last_cfd_results = dict(known_cfd)
        self.tab_prop.display_propeller(pd, has_known_cfd=(len(known_cfd) > 0))
        self.tabs.bottom_bar.sync_active_propeller(pd["name"], pd.get("source_path", ""))
        self.easy_view.sync_propeller(pd)
        badge_src = "CFD Reale" if known_cfd else "Stima"
        pill_txt = f"● {pd['name']} · {pd['metrology']['pitch_chord_07_in']:.2f}\""
        self.lbl_active_pill.setText(pill_txt)
        self.lbl_active_pill.ensurePolished()
        from PySide6.QtGui import QFontMetricsF
        fm_pill = QFontMetricsF(self.lbl_active_pill.font())
        need_w = min(220, max(148, int(round(fm_pill.horizontalAdvance(pill_txt) + 28.0))))
        self.lbl_active_pill.setFixedWidth(need_w)
        self.lbl_active_pill.setToolTip(
            f"{pd['name']} — D {pd['metrology']['D_mm']:.1f} mm • Passo 0.7R {pd['metrology']['pitch_chord_07_in']:.2f}\" ({badge_src})"
        )
        self.statusBar().showMessage(
            f"Elica attiva: {pd['name']}  |  D={pd['metrology']['D_mm']} mm  |  Passo 0.7R={pd['metrology']['pitch_chord_07_in']}\""
        )
        if auto_sim:
            self._run_fast_physics(switch_tab=False)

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
            self.toasts.show_toast("Carica prima un'elica nella sezione Elica.", kind="warning")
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

        # Pre-flight CFD environment checklist whenever at least one enabled point requires OpenFOAM
        mesh_q = self._sim_config.get("mesh_quality", "standard")
        use_cache = bool(self._sim_config.get("use_cfd_cache", True))
        needs_solver = any(
            pt.get("enabled", True) and not (use_cache and self._cache.lookup(self._prop_data, pt, mesh_q))
            for pt in self._matrix
        )
        if needs_solver and not _is_headless():
            req_cores = int(self._sim_config.get("cpu_cores") or detect_default_mpi_cores())
            pf = CfdPreflightDialog(requested_cores=req_cores, parent=self, auto_accept_on_ready=True)
            pf.exec()
            if pf.chosen_action == "open_wizard":
                self.tab_sim.set_running_state(False, is_cfd=False)
                self._open_env_wizard()
                return
            if pf.chosen_action == "switch_fast":
                self.tab_sim.set_running_state(False, is_cfd=False)
                self.tab_sim.set_mode("rapida")
                self._run_fast_physics(switch_tab=True)
                return
            if pf.chosen_action != "proceed":
                self.tab_sim.set_running_state(False, is_cfd=False)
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
            self.tab_sim.btn_cancel.setEnabled(False)
            self.tab_sim.btn_pause.setEnabled(False)
            self.tab_sim.mark_cancelled()
            self.toasts.show_toast("Simulazione CFD annullata.", kind="warning")

    def _on_cfd_batch_finished(self, info: dict):
        self.tab_sim.set_running_state(False, is_cfd=False)
        for k, v in info.get("results_by_id", {}).items():
            self._last_cfd_results[k] = v

        if info.get("error"):
            self.tab_sim.mark_active_point_error(info["error"], info.get("failed_point_id"))
            act = GlassDialog.show_error(
                self,
                "Errore Simulazione OpenFOAM",
                info["error"],
                details=info.get("traceback", ""),
                allow_retry=True,
                allow_switch_fast=True,
            )
            if act == "retry":
                QTimer.singleShot(0, lambda: self._start_simulation("completa"))
            elif act == "switch_fast":
                self.tab_sim.set_mode("rapida")
                self._run_fast_physics(switch_tab=True)
            return
        if info.get("paused"):
            self.tab_sim.mark_paused()
            self.toasts.show_toast("Simulazione CFD in pausa su disco. Premi Avvia per riprendere.", kind="info", duration_ms=4200)
            return
        if info.get("cancelled"):
            self.tab_sim.mark_cancelled()
            return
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

        self.tab_res.display_results(self._prop_data, res)
        self.tab_sim.record_fast_simulation_summary(self._prop_data["name"], res)
        self.easy_view.display_results(self._prop_data, res, self._comparison_items)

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
        cur_h = self._prop_data["geom_hash"]
        already_in = any(c["prop_data"]["geom_hash"] == cur_h for c in self._comparison_items)
        if not already_in and len(self._comparison_items) >= MAX_COMPARISON_PROPELLERS:
            self._warn_propeller_slot_limit()
            return
        self._comparison_items = [
            c for c in self._comparison_items if c["prop_data"]["geom_hash"] != cur_h
        ]
        self._comparison_items.append({
            "name": nm,
            "prop_data": self._prop_data,
            "sim": self._last_sim_results,
        })
        self.tab_cmp.refresh_comparison(self._comparison_items)
        self.tabs.setCurrentIndex(4)
        self.toasts.show_toast(f"'{nm}' aggiunta al confronto A/B ({len(self._comparison_items)}/{MAX_COMPARISON_PROPELLERS}).", kind="success")

    def _compare_current_with_refs(self):
        self._load_all_3_examples_into_comparison()
        self.tabs.setCurrentIndex(4)

    def _merge_comparison_refs(self, ref_items: list[dict]):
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

        self._comparison_items = merged[:MAX_COMPARISON_PROPELLERS]

    def _load_all_3_examples_into_comparison(self):
        self._sim_config = self.tab_params.get_config()
        self._sim_config["use_cfd_cache"] = self.tab_sim.chk_use_cache.isChecked()
        self._matrix = self.tab_sim.get_matrix_points()
        filenames = ("F125_OPT_V2.step", "USA.stp", "B-004-2.stp")

        if _is_headless():
            ref_items = []
            for fname in filenames:
                try:
                    pd = load_reference_propeller(fname)
                except FileNotFoundError:
                    continue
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
            GlassDialog.show_warning(self, "Errore Confronto", "Impossibile caricare le eliche di riferimento.", details=str(err))
            return
        self._merge_comparison_refs(items)
        self.tab_cmp.refresh_comparison(self._comparison_items)
        self.toasts.show_toast(f"Confronto aggiornato ({len(self._comparison_items)} eliche).", kind="success")

    def _remove_comparison_row(self, row: int):
        if 0 <= row < len(self._comparison_items):
            rem = self._comparison_items.pop(row)
            self.tabs.bottom_bar.remove_propeller(
                rem.get("name", ""),
                rem.get("prop_data", {}).get("source_path", ""),
            )
            self.tab_cmp.refresh_comparison(self._comparison_items)
            self.toasts.show_toast(f"Rimossa '{rem['name']}' dal confronto.", kind="info")

    def _clear_comparison(self):
        self._comparison_items.clear()
        keep = (
            (self._prop_data["name"], self._prop_data.get("source_path", ""))
            if self._prop_data is not None
            else None
        )
        self.tabs.bottom_bar.reset_to_defaults(keep_active=keep)
        self.tab_cmp.refresh_comparison(self._comparison_items)
        self.toasts.show_toast("Confronto svuotato.", kind="info")

    # ------------------------------------------------------------------
    # Async Non-Blocking Exports (STL / PDF / CSV / JSON)
    # ------------------------------------------------------------------
    def _run_export_async(self, kind: str, title: str, fn, *args, **kwargs):
        if _is_headless():
            out = fn(*args, **kwargs)
            self.tab_exp.mark_exported(kind, Path(str(out)).name)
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
            GlassDialog.show_error(self, f"Errore Export {kind}", f"Esportazione {kind} non riuscita.", details=err)
            return
        fname = Path(msg).name
        self.tab_exp.mark_exported(kind, fname)
        self.toasts.show_toast(f"{kind} esportato: {fname}", kind="success", duration_ms=4200)
        self.statusBar().showMessage(f"Esportato ({kind}): {msg}")

    def _on_export_aligned_stl(self, close_hub: bool):
        if self._prop_data is None:
            return
        def_name = f"{self._prop_data['name']}_aligned{'_closedhub' if close_hub else ''}.stl"
        fp, _ = QFileDialog.getSaveFileName(self, "Salva STL Allineata", str(get_exports_dir() / def_name), "STL (*.stl)")
        if fp:
            self._run_export_async("STL", "Esportazione STL Allineata", export_aligned_stl, self._prop_data, fp, close_hub=close_hub)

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

    def _open_rox_ai_assistant(self):
        """Activate RoxAI Telemetry Assistant ONLY when the user clicks the bottom-left RoxAI orb."""
        from .widgets.rox_ai_panel import RoxAiAssistantDialog

        if self._rox_ai_dialog is None:
            self._rox_ai_dialog = RoxAiAssistantDialog(self.tab_tel.get_rox_ai_context, parent=self)
        self._rox_ai_dialog.refresh_from_active_session()
        if not self._rox_ai_dialog.isVisible():
            geo = self.frameGeometry()
            x = geo.left() + max(24, (geo.width() - self._rox_ai_dialog.width()) // 2)
            y = geo.top() + max(36, (geo.height() - self._rox_ai_dialog.height()) // 2)
            self._rox_ai_dialog.move(x, y)
            self._rox_ai_dialog.show()
        self._rox_ai_dialog.raise_()
        self._rox_ai_dialog.activateWindow()

    def _toggle_glass_popover(self):
        if self._glass_popover is None:
            self._glass_popover = GlassQuickPopover(self)
        if self._glass_popover.isVisible():
            self._glass_popover.hide()
        else:
            self._glass_popover.popup_below(self.btn_glass_top)

    def _open_settings_dialog(self):
        dlg = SettingsDialog(self)
        dlg.open_env_wizard_requested.connect(self._open_env_wizard)
        dlg.exec()
        dlg.deleteLater()
        cw = self.centralWidget()
        if cw is not None:
            cw.update()
        self.update()

    def _open_about_dialog(self):
        dlg = AboutDialog(self, lang=self.lang)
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
        if info.get("ok") and info.get("update_available"):
            self.btn_upd_top.setText(f"● Aggiorna v{info['remote_version']}")
            self.btn_upd_top.setObjectName("PrimaryBtn")
            self.btn_upd_top.style().unpolish(self.btn_upd_top)
            self.btn_upd_top.style().polish(self.btn_upd_top)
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

    def closeEvent(self, event):
        if self._worker and self._worker.isRunning():
            if not _is_headless():
                dlg = GlassDialog(
                    self,
                    title="Simulazione CFD in corso",
                    message=(
                        "È attualmente in corso una simulazione CFD OpenFOAM.\n\n"
                        "Sei sicuro di voler chiudere KaioScale? "
                        "La simulazione e tutti i processi OpenFOAM attivi verranno interrotti immediatamente."
                    ),
                    kind="warning",
                    buttons=[
                        ("Continua Simulazione", "cancel", ""),
                        ("Interrompi e Chiudi", "confirm", "DangerBtn"),
                    ],
                )
                dlg.exec()
                if dlg.chosen_action != "confirm":
                    event.ignore()
                    return
            try:
                self._worker.terminate_now(timeout_ms=3500)
            except Exception:
                pass
        try:
            if self._rox_ai_dialog is not None:
                self._rox_ai_dialog.close()
            if sys.platform == "darwin":
                set_macos_fullscreen_presentation(self, False)
            self._desktop_lum_timer.stop()
            self._param_recompute_timer.stop()
            self._load_timeout_timer.stop()
        except Exception:
            pass
        super().closeEvent(event)
