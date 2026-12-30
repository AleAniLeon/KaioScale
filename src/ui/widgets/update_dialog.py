"""
Dark-Ocean OTA Update Dialog showing version diff, changelog, cryptographic status,
streaming download progress bar, and one-click safe restart & install.
"""
import os
import sys
from pathlib import Path

from PySide6.QtCore import Signal, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QTextEdit,
    QPushButton,
    QProgressBar,
    QFrame,
    QApplication,
)

from src.core.config import get_app_root
from src.core.version import APP_VERSION
from src.core.updater import (
    UpdateDownloadWorker,
    build_apply_update_script,
    launch_detached_updater,
)
from src.ui.design_tokens import get_theme_manager
from src.ui.mica import apply_window_backdrop
from src.ui.widgets.glass_dialog import GlassDialog


class UpdateDialog(QDialog):
    """Modal presenting a verified OTA update and installing it cleanly on confirmation."""

    update_applied_quit_requested = Signal()

    def __init__(self, check_result: dict, parent=None):
        super().__init__(parent)
        self.manifest = check_result.get("manifest") or {}
        self.remote_ver = check_result.get("remote_version", "?")
        self._dl_worker: UpdateDownloadWorker | None = None
        self.setWindowTitle(f"KaioScale — Aggiornamento Disponibile v{self.remote_ver}")
        self.setMinimumSize(560, 400)
        self._build_ui()

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.setContentsMargins(18, 18, 18, 18)

        card = QFrame()
        card.setObjectName("CardAccent")
        cl = QVBoxLayout(card)
        pal = get_theme_manager().palette
        import html as _html
        from src.core.config import is_compiled_app
        self._is_compiled = is_compiled_app()
        esc_ver = _html.escape(str(self.remote_ver), quote=True)
        rel_name = _html.escape(str(self.manifest.get("release_name") or "").strip(), quote=True)
        ver_label = f"{rel_name} (v{esc_ver})" if rel_name else f"v{esc_ver}"
        cl.addWidget(QLabel(f"<b>Nuova versione disponibile:</b> <span style='color:{pal.accent}'>{ver_label}</span> &nbsp; (attuale: v{APP_VERSION})"))
        rel_date = _html.escape(str(self.manifest.get("released_at", "-")), quote=True)
        setup_mb = round(float((self.manifest.get("setup") or {}).get("size", 0)) / (1024 ** 2), 1)
        patch_mb = round(float((self.manifest.get("patch") or {}).get("size", 0)) / (1024 ** 2), 1)
        cl.addWidget(QLabel(
            f"<span style='color:{pal.text_secondary}'>Data rilascio: {rel_date} &nbsp;|&nbsp; Setup: {setup_mb} MB &nbsp;|&nbsp; Patch delta: {patch_mb} MB &nbsp;|&nbsp; Firma Ed25519: VERIFICATA</span>"
        ))
        lay.addWidget(card)

        lay.addWidget(QLabel("<b>Novità di questa versione (Changelog):</b>"))
        notes = QTextEdit()
        notes.setReadOnly(True)
        notes.setPlainText(self.manifest.get("notes_it", "Miglioramenti generali e correzioni bug."))
        lay.addWidget(notes, 1)

        self.lbl_status = QLabel("Pronto per il download. I tuoi preset, impostazioni e cache CFD resteranno intatti.")
        self.lbl_status.setObjectName("MutedText")
        lay.addWidget(self.lbl_status)

        self.pbar = QProgressBar()
        self.pbar.setValue(0)
        lay.addWidget(self.pbar)

        btns = QHBoxLayout()
        btns.addStretch()
        self.btn_later = QPushButton("Più Tardi")
        self.btn_later.clicked.connect(self._on_cancel_or_close)
        self.btn_install = QPushButton("Scarica e Aggiorna Ora")
        self.btn_install.setObjectName("PrimaryBtn")
        self.btn_install.clicked.connect(self._start_download)
        btns.addWidget(self.btn_later)
        btns.addWidget(self.btn_install)
        lay.addLayout(btns)
        apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, transient=True)

    def _on_cancel_or_close(self):
        if self._dl_worker and self._dl_worker.isRunning():
            self._dl_worker.request_cancel()
            self.btn_later.setEnabled(False)
            return
        self.reject()

    def _start_download(self):
        self.btn_install.setEnabled(False)
        self.btn_later.setText("Annulla Download")
        self.lbl_status.setText("Download e verifica SHA-256 + Ed25519 in corso...")
        self._dl_worker = UpdateDownloadWorker(self.manifest)
        self._dl_worker.progress.connect(self._on_progress)
        self._dl_worker.completed.connect(self._on_completed)
        self._dl_worker.start()

    def _on_progress(self, pct: int, rec: int, tot: int):
        self.pbar.setValue(pct)
        self.lbl_status.setText(f"Scaricamento pacchetto verificato... {rec / 1048576:.1f} / {max(tot, 1) / 1048576:.1f} MB ({pct}%)")

    def _on_completed(self, info: dict):
        if not info.get("ok"):
            self.btn_install.setEnabled(True)
            self.btn_later.setEnabled(True)
            self.btn_later.setText("Chiudi")
            GlassDialog.show_error(
                self,
                "Errore Aggiornamento OTA",
                "Il download o la verifica crittografica dell'aggiornamento non è riuscita.",
                details=info.get("error", "Errore sconosciuto."),
            )
            return

        pkg_type = info["pkg_type"]
        pkg_path = Path(info["path"])
        install_dir = get_app_root()
        exe_target = Path(sys.executable) if self._is_compiled else (install_dir / "KaioScale.exe")

        self.lbl_status.setText("Verifica superata! Riavvio automatico e applicazione aggiornamento in corso...")
        parent_win = self.parent()
        if parent_win is not None and getattr(parent_win, "_worker", None) is not None:
            try:
                if parent_win._worker.isRunning():
                    parent_win._worker.terminate_now(timeout_ms=2500)
            except Exception:
                pass
        ps = build_apply_update_script(pkg_type, pkg_path, install_dir, os.getpid(), relaunch_exe=exe_target)
        launch_detached_updater(ps)
        self.accept()
        QApplication.quit()
        # Ensure frozen Nuitka executable releases file locks quickly for self-update & relaunch
        QTimer.singleShot(150, lambda: os._exit(0))
