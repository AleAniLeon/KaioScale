"""
Closed-Source EULA + Offline Hardware-Bound Activation Dialog for KaioScale.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QTextEdit,
    QCheckBox,
    QLineEdit,
    QPushButton,
    QFrame,
    QMessageBox,
)

from src.core.licensing import (
    get_machine_fingerprint,
    get_default_eval_key,
    verify_license_key,
    load_eula_text,
    save_license_state,
)
from src.ui.design_tokens import get_theme_manager
from src.ui.logo import BrandLogoMark, render_logo_icon
from src.ui.mica import apply_window_backdrop


class LicenseDialog(QDialog):
    """Displays mandatory EULA acceptance and offline hardware-locked license verification."""

    def __init__(self, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self.machine_id = get_machine_fingerprint()
        self.setWindowTitle("KaioScale — Licenza & Attivazione Offline" if lang == "it" else "KaioScale — EULA & Offline Activation")
        self.setWindowIcon(render_logo_icon("light"))
        self.setMinimumSize(640, 560)

        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.setContentsMargins(18, 18, 18, 18)

        lay.addWidget(BrandLogoMark(icon_size=40, show_subtitle=True))
        title = QLabel("Licenza d'Uso & Attivazione Dispositivo" if lang == "it" else "EULA & Device Activation")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)

        eula_box = QTextEdit()
        eula_box.setReadOnly(True)
        eula_box.setPlainText(load_eula_text())
        eula_box.setMinimumHeight(210)
        lay.addWidget(eula_box)

        self.chk_eula = QCheckBox(
            "Accetto integralmente i termini EULA (uso personale, divieto di copia, rivendita, redistribuzione e decompilazione)."
            if lang == "it"
            else "I accept all EULA terms (personal use, no copying, resale, or decompilation)."
        )
        lay.addWidget(self.chk_eula)

        card = QFrame()
        card.setObjectName("Card")
        c_lay = QVBoxLayout(card)
        c_lay.setSpacing(8)

        lbl_hw = QLabel(f"<b>ID Hardware Macchina (SHA-256):</b> <code>{self.machine_id}</code>")
        lbl_hw.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c_lay.addWidget(lbl_hw)

        row_owner = QHBoxLayout()
        row_owner.addWidget(QLabel("Intestatario:" if lang == "it" else "License Owner:"))
        self.ed_owner = QLineEdit("PERSONAL")
        row_owner.addWidget(self.ed_owner, 1)
        c_lay.addLayout(row_owner)

        row_key = QHBoxLayout()
        row_key.addWidget(QLabel("Chiave Offline:" if lang == "it" else "Offline Key:"))
        self.ed_key = QLineEdit()
        self.ed_key.setPlaceholderText("KS-XXXX-XXXX-XXXX-XXXX")
        row_key.addWidget(self.ed_key, 1)
        btn_eval = QPushButton("Genera Chiave Locale (PC Corrente)" if lang == "it" else "Generate Local PC Key")
        btn_eval.clicked.connect(self._fill_local_key)
        row_key.addWidget(btn_eval)
        c_lay.addLayout(row_key)

        note = QLabel(
            "Nota trasparente: la verifica è interamente offline (nessuna telemetria) legata all'ID hardware tramite firma HMAC-SHA256. "
            "Limita la redistribuzione accidentale tra PC diversi; come ogni protezione lato client offline senza server remoto, non sostituisce il DRM hardware."
            if lang == "it"
            else "Note: Offline HMAC-SHA256 machine lock with zero telemetry. Prevents casual redistribution across machines."
        )
        note.setWordWrap(True)
        note.setObjectName("MutedText")
        c_lay.addWidget(note)
        lay.addWidget(card)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton("Esci" if lang == "it" else "Exit")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("Attiva & Avvia KaioScale" if lang == "it" else "Activate & Launch")
        btn_ok.setObjectName("PrimaryBtn")
        btn_ok.clicked.connect(self._on_activate)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_ok)
        lay.addLayout(btns)
        apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, transient=True)

    def _fill_local_key(self):
        owner = self.ed_owner.text().strip() or "PERSONAL"
        from src.core.licensing import generate_offline_key
        self.ed_key.setText(generate_offline_key(self.machine_id, owner))

    def _on_activate(self):
        if not self.chk_eula.isChecked():
            QMessageBox.warning(self, "EULA", "Devi accettare la licenza d'uso per continuare." if self.lang == "it" else "Accept EULA first.")
            return
        owner = self.ed_owner.text().strip() or "PERSONAL"
        key = self.ed_key.text().strip()
        ok, _mode = verify_license_key(key, owner, self.machine_id)
        if not ok:
            QMessageBox.critical(
                self,
                "Chiave Non Valida",
                "La chiave inserita non corrisponde all'ID Hardware di questo PC." if self.lang == "it" else "Invalid key for this machine.",
            )
            return
        save_license_state(key, owner, eula_accepted=True)
        self.accept()
