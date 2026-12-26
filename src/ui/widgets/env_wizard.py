"""
Apple HIG Guided CFD Environment Setup & Self-Check Wizard:
  - Option 1 (RECOMMENDED on Windows): 1-Click Official ESI OpenFOAM v2412 Native Windows + MS-MPI
    (Zero WSL2, zero Hyper-V, zero BIOS VT-x changes, zero reboot!)
  - Option 2 (Linux Backend): WSL2 + Ubuntu 24.04 LTS + OpenFOAM v2412 (no Microsoft Store)
  - Live log tailing inside app + Copy Log button + Mini-CFD Self-Check
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QTextEdit,
    QProgressBar,
    QApplication,
)

from src.cfd.environment import get_system_requirements_status, run_cfd_self_check
from src.core.config import get_app_root, get_logs_dir
from src.core.proc_launcher import ManagedProcess
from src.ui.design_tokens import get_theme_manager
from src.ui.mica import apply_window_backdrop
from src.ui.components import GlassCard, AppleButton, ProgressRing
from src.ui.widgets.glass_dialog import GlassDialog


class _SelfCheckWorker(QThread):
    progressed = Signal(str)
    finished_res = Signal(dict)

    def run(self):
        res = run_cfd_self_check(n_procs=4, progress_cb=lambda msg: self.progressed.emit(msg))
        self.finished_res.emit(res)


class EnvironmentWizardDialog(QDialog):
    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._worker = None
        self._setup_proc: ManagedProcess | None = None
        self._setup_log_pos: int = 0
        self._setup_log_path: Path | None = None
        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll_setup)

        self.setWindowTitle("KaioScale — Configurazione Ambiente CFD OpenFOAM v2412")
        self.setMinimumSize(800, 640)

        lay = QVBoxLayout(self)
        lay.setSpacing(14)
        lay.setContentsMargins(20, 20, 20, 20)

        hdr = QLabel("Ambiente Solver CFD OpenFOAM v2412 (GPLv3 esterno)")
        hdr.setObjectName("AppTitle")
        lay.addWidget(hdr)

        sub = QLabel(
            "Consigliato su Windows 10/11: OpenFOAM v2412 Nativo Windows + MS-MPI "
            "(nessun riavvio, nessun WSL2 o modifica BIOS richiesta)."
        )
        sub.setObjectName("MutedText")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        self.status_card = GlassCard()
        self.st_lay = QVBoxLayout(self.status_card)
        self.st_lay.setContentsMargins(18, 14, 18, 14)
        self.lbl_diag = QLabel("Scansione sistema in corso…")
        self.lbl_diag.setWordWrap(True)
        self.st_lay.addWidget(self.lbl_diag)
        lay.addWidget(self.status_card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.btn_install_win = AppleButton("Installa OpenFOAM Windows + MS-MPI (Consigliato)")
        self.btn_install_win.setObjectName("PrimaryBtn")
        self.btn_install_win.clicked.connect(lambda: self._launch_setup_script("setup_openfoam_windows.ps1", "openfoam_setup.log"))

        self.btn_install_wsl = AppleButton("Installa via WSL2 Ubuntu")
        self.btn_install_wsl.clicked.connect(lambda: self._launch_setup_script("setup_wsl_openfoam.ps1", "wsl_openfoam_setup.log"))

        self.btn_selfcheck = AppleButton("Avvia Self-Check Mini-CFD")
        self.btn_selfcheck.setObjectName("SuccessBtn")
        self.btn_selfcheck.clicked.connect(self._run_selfcheck)

        btn_row.addWidget(self.btn_install_win)
        btn_row.addWidget(self.btn_install_wsl)
        btn_row.addWidget(self.btn_selfcheck)
        lay.addLayout(btn_row)

        prog_row = QHBoxLayout()
        self.ring = ProgressRing(size=36, stroke=4.0)
        self.pbar = QProgressBar()
        self.pbar.setRange(0, 100)
        self.pbar.setValue(0)
        self.btn_refresh = AppleButton("Aggiorna Stato")
        self.btn_refresh.setObjectName("GhostBtn")
        self.btn_refresh.clicked.connect(self.refresh_status)
        prog_row.addWidget(self.ring)
        prog_row.addWidget(self.pbar, 1)
        prog_row.addWidget(self.btn_refresh)
        lay.addLayout(prog_row)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        lay.addWidget(self.log_box, 1)

        close_row = QHBoxLayout()
        btn_copy = AppleButton("Copia Log Diagnostico")
        btn_copy.setObjectName("GhostBtn")
        btn_copy.clicked.connect(self._copy_log)
        close_row.addWidget(btn_copy)
        close_row.addStretch()
        btn_ok = AppleButton("Chiudi")
        btn_ok.clicked.connect(self.accept)
        close_row.addWidget(btn_ok)
        lay.addLayout(close_row)

        apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, transient=True)
        self.refresh_status()

    def _copy_log(self):
        QApplication.clipboard().setText(self.log_box.toPlainText())
        self.log_box.append("[INFO] Log copiato negli appunti.")

    def _resolve_script(self, script_name: str) -> Path:
        candidates = [
            get_app_root() / "installer" / script_name,
            Path(__file__).resolve().parents[3] / "installer" / script_name,
        ]
        for c in candidates:
            if c.exists():
                return c
        return candidates[0]

    def _resolve_wsl_script_path(self) -> Path:
        """Backward-compatible helper tested in pytest."""
        return self._resolve_script("setup_wsl_openfoam.ps1")

    def _resolve_setup_log(self, log_name: str) -> Path:
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            return Path(local_app) / "KaioScale" / "logs" / log_name
        return get_logs_dir() / log_name

    def refresh_status(self):
        pal = get_theme_manager().palette
        st = get_system_requirements_status()
        virt_ok = st.get("virtualization_bios")
        virt_detail = st.get("virtualization_detail", "")
        virt_str = virt_detail or ("Attiva (OK)" if virt_ok is True else "Non attiva (non richiesta per Windows Native)")

        wsl = st.get("wsl", {})
        win_of = st.get("windows_openfoam", {})
        wsl_ready = bool(wsl.get("available") or wsl.get("ready"))
        win_ready = bool(win_of.get("available") or win_of.get("ready"))
        has_mpi = bool(win_of.get("has_msmpi", False))

        win_badge = (
            f"<span style='color:{pal.success}; font-weight:700;'>● PRONTO</span> "
            f"({'MS-MPI multi-core attivo' if has_mpi else '1 core — MS-MPI opzionale'})"
            if win_ready
            else f"<span style='color:{pal.warning};'>Non installato</span>"
        )
        wsl_badge = (
            f"<span style='color:{pal.success}; font-weight:700;'>● PRONTO ({wsl.get('distro')})</span>"
            if wsl_ready
            else f"<span style='color:{pal.text_muted};'>Non configurato ({wsl.get('reason', '—')})</span>"
        )
        active = st.get("active_backend", "none").upper()
        act_col = pal.success if active != "NONE" else pal.warning

        txt = (
            f"<b>RAM Sistema:</b> {st.get('ram_gb')} GB {'(OK)' if st.get('ram_ok') else '(consigliati ≥ 8 GB)'}  •  "
            f"<b>Disco Libero:</b> {st.get('disk_free_gb')} GB<br>"
            f"<b>CPU Logical Cores (MPI default N−1):</b> {st.get('cpu_total')} totali → {st.get('cpu_default_mpi')} usati<br>"
            f"<b>Virtualizzazione BIOS (solo per WSL2):</b> {virt_str}<br>"
            f"<b>1. OpenFOAM v2412 Nativo Windows:</b> {win_badge}<br>"
            f"<b>2. OpenFOAM v2412 WSL2 Ubuntu:</b> {wsl_badge}<br>"
            f"<b>Backend Attivo Selezionato:</b> <span style='color:{act_col}; font-weight:700;'>{active}</span>"
        )
        self.lbl_diag.setText(txt)

    def _launch_setup_script(self, script_name: str, log_name: str):
        if self._setup_proc is not None and self._setup_proc.poll() is None:
            return
        ps_path = self._resolve_script(script_name)
        if not ps_path.exists():
            GlassDialog.show_info(self, "Script Setup", f"Script setup non trovato in:\n{ps_path}")
            return

        self._setup_log_path = self._resolve_setup_log(log_name)
        self._setup_log_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._setup_log_path.write_text("", encoding="utf-8")
        except Exception:
            pass
        self._setup_log_pos = 0

        exe_arg = sys.executable if getattr(sys, "frozen", False) else ""
        local_app = os.environ.get("LOCALAPPDATA") or str(self._setup_log_path.parents[2])
        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ps_path),
            "-FromApp",
            "-TargetLocalAppData",
            local_app,
        ]
        if exe_arg:
            cmd.extend(["-AppExe", exe_arg])

        try:
            self.btn_install_win.setEnabled(False)
            self.btn_install_wsl.setEnabled(False)
            self.btn_selfcheck.setEnabled(False)
            self.pbar.setRange(0, 0)
            self.ring.set_indeterminate(True)
            self.log_box.append(f"[SETUP] Avvio {script_name}…")
            mp = ManagedProcess(cmd, new_console=True)
            mp.start()
            self._setup_proc = mp
            self._poll_timer.start(400)
        except Exception as e:
            self._restore_buttons()
            GlassDialog.show_error(self, "Errore Avvio Setup", "Impossibile avviare lo script di configurazione.", details=str(e))

    def _restore_buttons(self):
        self.btn_install_win.setEnabled(True)
        self.btn_install_wsl.setEnabled(True)
        self.btn_selfcheck.setEnabled(True)
        self.pbar.setRange(0, 100)
        self.ring.set_indeterminate(False)

    def _poll_setup(self):
        if self._setup_log_path and self._setup_log_path.exists():
            try:
                data = self._setup_log_path.read_text(encoding="utf-8", errors="replace")
                if len(data) > self._setup_log_pos:
                    chunk = data[self._setup_log_pos:]
                    self._setup_log_pos = len(data)
                    for ln in chunk.splitlines():
                        if ln.strip():
                            self.log_box.append(ln)
            except Exception:
                pass

        if self._setup_proc is not None and self._setup_proc.poll() is not None:
            rc = self._setup_proc.returncode
            self._setup_proc.close()
            self._poll_timer.stop()
            self._setup_proc = None
            self._restore_buttons()
            self.pbar.setValue(100 if rc == 0 else 0)
            self.ring.set_value(100 if rc == 0 else 0)
            self.refresh_status()
            if rc == 0:
                self.log_box.append("[SETUP] Installazione OpenFOAM v2412 completata! Puoi eseguire il Self-Check.")
            elif rc == 3010:
                self.log_box.append("[SETUP] Riavvio Windows richiesto per completare WSL2.")
            else:
                self.log_box.append(f"[SETUP] Terminato con codice {rc}. Controlla le righe [ERROR] sopra.")

    def _run_selfcheck(self):
        self.btn_selfcheck.setEnabled(False)
        self.pbar.setRange(0, 0)
        self.ring.set_indeterminate(True)
        self.log_box.append("[SELF-CHECK] Avvio mini-simulazione OpenFOAM VOF su elica parametrica di test…")
        self._worker = _SelfCheckWorker()
        self._worker.progressed.connect(lambda m: self.log_box.append(m))
        self._worker.finished_res.connect(self._on_selfcheck_done)
        self._worker.start()

    def _on_selfcheck_done(self, res: dict):
        self._restore_buttons()
        if res.get("ok"):
            self.pbar.setValue(100)
            self.ring.set_value(100)
            p = res.get("result") if isinstance(res.get("result"), dict) else res
            self.log_box.append(
                f"[PASS] Self-check OpenFOAM ({res.get('backend')}, {res.get('cores_used', '?')} core, {res.get('duration_s', '?')} s) superato! "
                f"Fz={p.get('Fz_N')} N, Q={p.get('Q_Nm')} Nm, η={p.get('eta_pct')}%"
            )
            self.refresh_status()
        else:
            self.pbar.setValue(0)
            self.ring.set_value(0)
            self.log_box.append(f"[ERRORE] Self-check fallito: {res.get('error')}")
