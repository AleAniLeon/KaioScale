"""
Animated Frosted-Glass Pre-Flight Checklist Dialog before running "Completa OpenFOAM v2412".

Verifies asynchronously (without ever blocking the UI thread):
  1. WSL2 distro & version / Windows Native OpenFOAM
  2. OpenFOAM v2412 (`interFoam` + MPI)
  3. Available vs requested CPU cores
  4. Free disk space
  5. Write permissions in `%LOCALAPPDATA%\\KaioScale\\runs`
  6. Safe path translation (`wslpath` / POSIX quoting)

If any blocking requirement is missing, offers clear Italian recovery actions:
  - "Configura OpenFOAM / WSL" (`action == "open_wizard"`)
  - "Passa a Rapida" (`action == "switch_fast"`)
  - "Annulla" (`action == "cancel"`)
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout

from src.cfd.environment import run_cfd_preflight_checks
from src.ui.components import FrostedGlassCard, GlassButton, IconBadge, ProgressRing
from src.ui.design_tokens import RADIUS_MODAL, concentric_radius, get_theme_manager
from src.ui.mica import apply_window_backdrop


class _PreflightWorker(QThread):
    finished_report = Signal(dict)

    def __init__(self, requested_cores: int):
        super().__init__()
        self.requested_cores = requested_cores

    def run(self):
        rep = run_cfd_preflight_checks(requested_cores=self.requested_cores)
        self.finished_report.emit(rep)


class _CheckItemRow(FrostedGlassCard):
    def __init__(self, title: str, parent=None):
        super().__init__(radius=int(concentric_radius(RADIUS_MODAL, 12)), elevated=False, parent=parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)

        self.lbl_badge = QLabel("◌")
        self.lbl_badge.setFixedWidth(22)
        self.lbl_badge.setAlignment(Qt.AlignCenter)
        self.lbl_badge.setStyleSheet("font-size: 15px; font-weight: 700;")
        lay.addWidget(self.lbl_badge)

        col = QVBoxLayout()
        col.setSpacing(2)
        self.lbl_title = QLabel(title)
        self.lbl_title.setStyleSheet("font-weight: 700; font-size: 13px;")
        self.lbl_detail = QLabel("Verifica in corso…")
        self.lbl_detail.setObjectName("MutedText")
        self.lbl_detail.setWordWrap(True)
        col.addWidget(self.lbl_title)
        col.addWidget(self.lbl_detail)
        lay.addLayout(col, 1)

        self.lbl_status = QLabel("…")
        self.lbl_status.setStyleSheet("font-size: 12px; font-weight: 700;")
        lay.addWidget(self.lbl_status)

    def apply_result(self, item: dict):
        pal = get_theme_manager().palette
        ok = bool(item.get("ok"))
        sev = item.get("severity", "info")
        if ok and sev != "warning":
            sym, col = "✓", pal.success
        elif ok and sev == "warning":
            sym, col = "!", pal.warning
        else:
            sym, col = "✕", pal.error
        self.lbl_badge.setText(sym)
        self.lbl_badge.setStyleSheet(f"color: {col}; font-size: 15px; font-weight: 700;")
        self.lbl_status.setText(str(item.get("status_text", "OK" if ok else "Mancante")))
        self.lbl_status.setStyleSheet(f"color: {col}; font-size: 12px; font-weight: 700;")
        self.lbl_detail.setText(str(item.get("detail", "")))
        self.set_accent_border(col if not ok else None)


_LIVE_PREFLIGHT_WORKERS: list[_PreflightWorker] = []


class CfdPreflightDialog(QDialog):
    """Animated pre-flight environment gate before launching Completa OpenFOAM."""

    def __init__(self, requested_cores: int, parent=None, auto_accept_on_ready: bool = True):
        super().__init__(parent)
        self.setObjectName("GlassModal")
        self.requested_cores = requested_cores
        self.auto_accept_on_ready = auto_accept_on_ready
        self.chosen_action = "cancel"
        self.report: dict | None = None
        self._worker: _PreflightWorker | None = None
        self._reveal_queue: list[tuple[_CheckItemRow, dict]] = []

        self.setWindowTitle("Pre-flight Ambiente CFD OpenFOAM v2412")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setMinimumWidth(580)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)

        self.card = FrostedGlassCard(radius=RADIUS_MODAL, elevated=True)
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        hdr.addWidget(IconBadge("cpu", accent_role="accent", size=38))
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        t_lbl = QLabel("Pre-flight Ambiente CFD OpenFOAM v2412")
        t_lbl.setObjectName("SectionTitle")
        self.lbl_sub = QLabel("Controllo rapido di WSL2, OpenFOAM v2412, core MPI, spazio disco e permessi…")
        self.lbl_sub.setObjectName("MutedText")
        self.lbl_sub.setWordWrap(True)
        tcol.addWidget(t_lbl)
        tcol.addWidget(self.lbl_sub)
        hdr.addLayout(tcol, 1)
        self.ring = ProgressRing(size=38, stroke=4.0)
        self.ring.set_indeterminate(True)
        hdr.addWidget(self.ring)
        lay.addLayout(hdr)

        self._rows_box = QVBoxLayout()
        self._rows_box.setSpacing(8)
        self._rows: dict[str, _CheckItemRow] = {}
        specs = [
            ("wsl_runtime", "Sottosistema WSL2 / Runtime Sistema"),
            ("solver_backend", "Solver OpenFOAM v2412 & MPI"),
            ("cpu_cores", "Core CPU Paralleli Richiesti vs Disponibili"),
            ("disk_space", "Spazio Libero su Disco"),
            ("runs_permissions", "Permessi Cartella Utente (%LOCALAPPDATA%\\KaioScale\\runs)"),
            ("path_translation", "Traduzione Percorsi & Quoting WSL"),
        ]
        for cid, title in specs:
            r = _CheckItemRow(title)
            self._rows[cid] = r
            self._rows_box.addWidget(r)
        lay.addLayout(self._rows_box)

        self.btn_bar = QHBoxLayout()
        self.btn_bar.setSpacing(10)
        self.btn_cancel = GlassButton("Annulla")
        self.btn_cancel.setObjectName("GhostBtn")
        self.btn_cancel.clicked.connect(lambda: self._finish("cancel"))

        self.btn_wizard = GlassButton("Configura OpenFOAM / WSL")
        self.btn_wizard.clicked.connect(lambda: self._finish("open_wizard"))
        self.btn_wizard.hide()

        self.btn_fast = GlassButton("Passa a Rapida")
        self.btn_fast.setObjectName("IndigoBtn")
        self.btn_fast.clicked.connect(lambda: self._finish("switch_fast"))
        self.btn_fast.hide()

        self.btn_proceed = GlassButton("Avvia Completa")
        self.btn_proceed.setObjectName("PrimaryBtn")
        self.btn_proceed.setEnabled(False)
        self.btn_proceed.clicked.connect(lambda: self._finish("proceed"))

        self.btn_bar.addWidget(self.btn_cancel)
        self.btn_bar.addStretch(1)
        self.btn_bar.addWidget(self.btn_wizard)
        self.btn_bar.addWidget(self.btn_fast)
        self.btn_bar.addWidget(self.btn_proceed)
        lay.addLayout(self.btn_bar)
        outer.addWidget(self.card)

        apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, transient=True)

        self._closed = False
        self._reveal_timer = QTimer(self)
        self._reveal_timer.setInterval(55 if get_theme_manager().duration(100) > 0 else 0)
        self._reveal_timer.timeout.connect(self._reveal_next_row)

        self._auto_accept_timer = QTimer(self)
        self._auto_accept_timer.setSingleShot(True)
        self._auto_accept_timer.timeout.connect(lambda: self._finish("proceed"))

        self._start_checks()

    def _start_checks(self):
        w = _PreflightWorker(self.requested_cores)
        self._worker = w
        _LIVE_PREFLIGHT_WORKERS.append(w)
        w.finished_report.connect(self._on_report_ready)
        w.finished.connect(lambda worker=w: (_LIVE_PREFLIGHT_WORKERS.remove(worker) if worker in _LIVE_PREFLIGHT_WORKERS else None, worker.deleteLater()))
        w.start()

    def _on_report_ready(self, rep: dict):
        if self._closed:
            return
        self.report = rep
        self.ring.set_indeterminate(False)
        self.ring.set_value(100 if rep.get("ready") else 0)
        self._reveal_queue.clear()
        for item in rep.get("checks", []):
            row = self._rows.get(item["id"])
            if row is not None:
                self._reveal_queue.append((row, item))
        if self._reveal_timer.interval() <= 0:
            while self._reveal_queue:
                self._reveal_next_row()
        else:
            self._reveal_timer.start()

    def _reveal_next_row(self):
        if self._closed:
            self._reveal_timer.stop()
            return
        if not self._reveal_queue:
            self._reveal_timer.stop()
            self._finalize_state()
            return
        row, item = self._reveal_queue.pop(0)
        row.apply_result(item)

    def _finalize_state(self):
        if self._closed:
            return
        rep = self.report or {}
        ready = bool(rep.get("ready"))
        self.lbl_sub.setText(str(rep.get("summary_it", "")))
        if ready:
            self.btn_proceed.setEnabled(True)
            if self.auto_accept_on_ready:
                self._auto_accept_timer.start(220 if get_theme_manager().duration(100) > 0 else 0)
        else:
            self.btn_proceed.hide()
            self.btn_wizard.show()
            self.btn_fast.show()

    def _finish(self, action: str):
        self._closed = True
        self._reveal_timer.stop()
        self._auto_accept_timer.stop()
        self.chosen_action = action
        if action == "proceed":
            self.accept()
        else:
            self.reject()
