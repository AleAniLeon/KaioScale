"""
System Requirements, WSL2 + Ubuntu + OpenFOAM v2412 Guided Setup & Live Log Wizard.
"""
import os
import sys
import subprocess
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFrame,
    QTextEdit,
    QProgressBar,
    QMessageBox,
)

from src.cfd.environment import get_system_requirements_status, run_cfd_self_check
from src.core.config import get_app_root, get_logs_dir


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
        self._wsl_proc: subprocess.Popen | None = None
        self._wsl_log_pos: int = 0
        self._wsl_log_path: Path | None = None
        self._wsl_poll_timer = QTimer(self)
        self._wsl_poll_timer.timeout.connect(self._poll_wsl_setup)

        self.setWindowTitle("KaioScale — Configurazione Ambiente CFD (WSL2 / OpenFOAM v2412)")
        self.setMinimumSize(760, 600)

        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.setContentsMargins(18, 18, 18, 18)

        lbl = QLabel("Diagnostica Requisiti PC & Solver Esterno OpenFOAM v2412 (GPL esterno)")
        lbl.setObjectName("SectionTitle")
        lay.addWidget(lbl)

        self.status_card = QFrame()
        self.status_card.setObjectName("Card")
        self.st_lay = QVBoxLayout(self.status_card)
        self.lbl_diag = QLabel("Scansione in corso...")
        self.lbl_diag.setWordWrap(True)
        self.st_lay.addWidget(self.lbl_diag)
        lay.addWidget(self.status_card)

        btn_row = QHBoxLayout()
        self.btn_refresh = QPushButton("Aggiorna Stato")
        self.btn_refresh.clicked.connect(self.refresh_status)
        self.btn_install_wsl = QPushButton("⚡ Installa / Ripara WSL2 + OpenFOAM v2412")
        self.btn_install_wsl.setObjectName("PrimaryBtn")
        self.btn_install_wsl.clicked.connect(self._launch_wsl_setup)
        self.btn_selfcheck = QPushButton("Avvia Self-Check Mini-CFD")
        self.btn_selfcheck.setObjectName("SuccessBtn")
        self.btn_selfcheck.clicked.connect(self._run_selfcheck)
        btn_row.addWidget(self.btn_refresh)
        btn_row.addWidget(self.btn_install_wsl)
        btn_row.addWidget(self.btn_selfcheck)
        lay.addLayout(btn_row)

        self.pbar = QProgressBar()
        self.pbar.setRange(0, 100)
        self.pbar.setValue(0)
        lay.addWidget(self.pbar)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        lay.addWidget(self.log_box, 1)

        close_row = QHBoxLayout()
        close_row.addStretch()
        btn_ok = QPushButton("Chiudi")
        btn_ok.clicked.connect(self.accept)
        close_row.addWidget(btn_ok)
        lay.addLayout(close_row)

        self.refresh_status()

    def _resolve_wsl_script_path(self) -> Path:
        candidates = [
            get_app_root() / "installer" / "setup_wsl_openfoam.ps1",
            Path(__file__).resolve().parents[3] / "installer" / "setup_wsl_openfoam.ps1",
        ]
        for c in candidates:
            if c.exists():
                return c
        return candidates[0]

    def _resolve_wsl_setup_log(self) -> Path:
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            return Path(local_app) / "KaioScale" / "logs" / "wsl_openfoam_setup.log"
        return get_logs_dir() / "wsl_openfoam_setup.log"

    def refresh_status(self):
        st = get_system_requirements_status()
        virt_ok = st.get("virtualization_bios")
        virt_detail = st.get("virtualization_detail", "")
        if virt_ok is True:
            virt_str = virt_detail or "Attiva (OK)"
        elif virt_ok is False:
            virt_str = virt_detail or "DISATTIVATA IN BIOS — Abilitare SVM/VT-x"
        else:
            virt_str = virt_detail or "Sconosciuto"
        wsl = st.get("wsl", {})
        win_of = st.get("windows_openfoam", {})

        wsl_ready = bool(wsl.get("available") or wsl.get("ready"))
        win_ready = bool(win_of.get("available") or win_of.get("ready"))
        wsl_badge = f"<span style='color:#34D399'>PRONTO ({wsl.get('distro')})</span>" if wsl_ready else f"<span style='color:#FBBF24'>Non configurato ({wsl.get('reason', '-')})</span>"

        txt = (
            f"<b>RAM Sistema:</b> {st.get('ram_gb')} GB {'(OK)' if st.get('ram_ok') else '(Minimo 8 GB consigliati)'}<br>"
            f"<b>Spazio Disco Libero:</b> {st.get('disk_free_gb')} GB {'(OK)' if st.get('disk_ok') else '(Servono >=12 GB per WSL2 + OpenFOAM)'}<br>"
            f"<b>Virtualizzazione BIOS (VT-x / AMD-V):</b> {virt_str}<br>"
            f"<b>CPU Logical Cores (MPI default N-1):</b> {st.get('cpu_total')} totali -> {st.get('cpu_default_mpi')} usati<br>"
            f"<b>Backend WSL2 Ubuntu + OpenFOAM v2412:</b> {wsl_badge}<br>"
            f"<b>Backend Windows OpenFOAM v2412 Native:</b> {'PRONTO' if win_ready else 'Non installato'}<br>"
            f"<b>Backend Attivo Selezionato:</b> <span style='color:#22D3EE'>{st.get('active_backend').upper()}</span>"
        )
        self.lbl_diag.setText(txt)
        if virt_ok is False:
            self.log_box.append(
                "[ATTENZIONE BIOS] Virtualizzazione Hardware disabilitata: riavvia il PC, entra nel BIOS/UEFI (F2 / Canc / F10), "
                "attiva 'Intel Virtualization Technology (VT-x)' o 'AMD SVM Mode' per usare WSL2."
            )

    def _launch_wsl_setup(self):
        if self._wsl_proc is not None and self._wsl_proc.poll() is None:
            return
        ps_path = self._resolve_wsl_script_path()
        if not ps_path.exists():
            QMessageBox.information(self, "Script Setup", f"Script setup non trovato in:\n{ps_path}")
            return

        self._wsl_log_path = self._resolve_wsl_setup_log()
        self._wsl_log_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._wsl_log_path.write_text("", encoding="utf-8")
        except Exception:
            pass
        self._wsl_log_pos = 0

        exe_arg = sys.executable if getattr(sys, "frozen", False) else ""
        local_app = os.environ.get("LOCALAPPDATA") or str(self._wsl_log_path.parents[2])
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
            self.btn_install_wsl.setEnabled(False)
            self.btn_selfcheck.setEnabled(False)
            self.pbar.setRange(0, 0)
            self.log_box.append(f"[SETUP] Avvio installazione guidata WSL2 + Ubuntu + OpenFOAM v2412...")
            self.log_box.append(f"[SETUP] Segui il log qui sotto (e conferma eventuale prompt Amministratore UAC di Windows).")
            self._wsl_proc = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE)
            self._wsl_poll_timer.start(400)
        except Exception as e:
            self.btn_install_wsl.setEnabled(True)
            self.btn_selfcheck.setEnabled(True)
            self.pbar.setRange(0, 100)
            QMessageBox.warning(self, "Errore Avvio", str(e))

    def _poll_wsl_setup(self):
        # Tail setup log live into UI box
        if self._wsl_log_path and self._wsl_log_path.exists():
            try:
                data = self._wsl_log_path.read_text(encoding="utf-8", errors="replace")
                if len(data) > self._wsl_log_pos:
                    chunk = data[self._wsl_log_pos:]
                    self._wsl_log_pos = len(data)
                    for ln in chunk.splitlines():
                        if ln.strip():
                            self.log_box.append(ln)
            except Exception:
                pass

        if self._wsl_proc is not None and self._wsl_proc.poll() is not None:
            rc = self._wsl_proc.returncode
            self._wsl_poll_timer.stop()
            self._wsl_proc = None
            self.btn_install_wsl.setEnabled(True)
            self.btn_selfcheck.setEnabled(True)
            self.pbar.setRange(0, 100)
            self.pbar.setValue(100 if rc == 0 else 0)
            self.refresh_status()
            if rc == 0:
                self.log_box.append("[SETUP] Configurazione WSL2 + OpenFOAM v2412 completata! Puoi eseguire il Self-Check.")
            elif rc == 3010:
                self.log_box.append("[SETUP] Riavvio Windows richiesto per completare WSL2: dopo il riavvio proseguirà in automatico.")
            else:
                self.log_box.append(f"[SETUP] Terminato con codice {rc}. Controlla le righe [ERROR] qui sopra.")

    def _run_selfcheck(self):
        self.btn_selfcheck.setEnabled(False)
        self.pbar.setRange(0, 0)
        self.log_box.append("[SELF-CHECK] Avvio mini-simulazione OpenFOAM VOF su elica parametrica di test...")
        self._worker = _SelfCheckWorker()
        self._worker.progressed.connect(lambda m: self.log_box.append(m))
        self._worker.finished_res.connect(self._on_selfcheck_done)
        self._worker.start()

    def _on_selfcheck_done(self, res: dict):
        self.btn_selfcheck.setEnabled(True)
        self.pbar.setRange(0, 100)
        if res.get("ok"):
            self.pbar.setValue(100)
            p = res.get("result") if isinstance(res.get("result"), dict) else res
            self.log_box.append(
                f"[PASS] Self-check OpenFOAM ({res.get('backend')}, {res.get('cores_used', '?')} core, {res.get('duration_s', '?')} s) superato! "
                f"Fz={p.get('Fz_N')} N, Q={p.get('Q_Nm')} Nm, eta={p.get('eta_pct')}%"
            )
            self.refresh_status()
        else:
            self.pbar.setValue(0)
            self.log_box.append(f"[ERRORE] Self-check fallito: {res.get('error')}")
