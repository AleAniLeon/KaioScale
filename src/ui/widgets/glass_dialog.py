"""
Frosted Liquid-Glass Modal Dialog (`GlassDialog`) replacing all native OS message dialogs.

Supports:
  - Clean frameless translucent rounded sheet (`RADIUS_MODAL`) with `FrostedGlassCard` surface
  - Actionable Italian CFD / File / OTA error dialogs with:
      * "Copia dettagli" (copies message + full traceback to clipboard)
      * "Apri cartella log" (opens `%LOCALAPPDATA%\\KaioScale\\logs` in Explorer)
      * "Riprova"
      * "Passa a Rapida"
      * "Chiudi"
  - Safe headless/offscreen fallback during automated tests (`QT_QPA_PLATFORM=offscreen`)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QTextEdit,
    QVBoxLayout,
)

from src.core.config import get_logs_dir
from src.ui.components import FrostedGlassCard, GlassButton, IconBadge
from src.ui.design_tokens import RADIUS_MODAL, get_theme_manager
from src.ui.mica import apply_window_backdrop


def _is_headless_dialog() -> bool:
    return os.environ.get("QT_QPA_PLATFORM") == "offscreen" or "--smoke-test" in sys.argv


class GlassDialog(QDialog):
    """Frameless frosted-glass modal dialog."""

    def __init__(
        self,
        parent=None,
        *,
        title: str = "KaioScale",
        message: str = "",
        details: str = "",
        kind: str = "info",  # "info" | "warning" | "error" | "success"
        buttons: list[tuple[str, str, str]] | None = None,
        log_dir: Path | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("GlassModal")
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setMinimumWidth(520)
        self.setMaximumWidth(680)

        self._chosen_action: str = "close"
        self._details = details.strip()
        self._message = message.strip()
        self._log_dir = log_dir or get_logs_dir()
        self._drag_offset = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)

        self.card = FrostedGlassCard(radius=RADIUS_MODAL, elevated=True)
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(14)

        icon_map = {
            "error": ("shield", "error"),
            "warning": ("bolt", "warning"),
            "success": ("check", "success"),
            "info": ("sparkle", "accent"),
        }
        ic_name, role = icon_map.get(kind, ("sparkle", "accent"))

        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        hdr.addWidget(IconBadge(ic_name, accent_role=role, size=38))

        title_lbl = QLabel(title)
        title_lbl.setObjectName("SectionTitle")
        title_lbl.setWordWrap(True)
        hdr.addWidget(title_lbl, 1)
        lay.addLayout(hdr)

        body_lbl = QLabel(message)
        body_lbl.setWordWrap(True)
        body_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(body_lbl)

        if self._details:
            self.txt_details = QTextEdit()
            self.txt_details.setReadOnly(True)
            self.txt_details.setPlainText(self._details)
            self.txt_details.setMinimumHeight(110)
            self.txt_details.setMaximumHeight(190)
            lay.addWidget(self.txt_details)

        # Action rows
        util_row = QHBoxLayout()
        util_row.setSpacing(8)
        if self._details or kind in ("error", "warning"):
            self.btn_copy = GlassButton("Copia dettagli")
            self.btn_copy.setObjectName("GhostBtn")
            self.btn_copy.clicked.connect(self._copy_details)
            util_row.addWidget(self.btn_copy)

            self.btn_logs = GlassButton("Apri cartella log")
            self.btn_logs.setObjectName("GhostBtn")
            self.btn_logs.clicked.connect(self._open_logs)
            util_row.addWidget(self.btn_logs)
        util_row.addStretch(1)

        btn_specs = buttons or [("Chiudi", "close", "PrimaryBtn")]
        for label, action_id, obj_name in btn_specs:
            b = GlassButton(label)
            if obj_name:
                b.setObjectName(obj_name)
            b.clicked.connect(lambda _c=False, act=action_id: self._finish(act))
            util_row.addWidget(b)

        lay.addLayout(util_row)
        outer.addWidget(self.card)
        apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, transient=True)

    @property
    def chosen_action(self) -> str:
        return self._chosen_action

    def _copy_details(self):
        payload = f"{self.windowTitle()}\n{self._message}"
        if self._details:
            payload += f"\n\n--- Dettagli Tecnici ---\n{self._details}"
        QApplication.clipboard().setText(payload)
        if hasattr(self, "btn_copy"):
            self.btn_copy.setText("Copiato ✓")

    def _open_logs(self):
        try:
            self._log_dir.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._log_dir)))
        except Exception:
            pass

    def _finish(self, action_id: str):
        self._chosen_action = action_id
        if action_id in ("close", "cancel", "no"):
            self.reject()
        else:
            self.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    # ------------------------------------------------------------------
    # Convenience static helpers
    # ------------------------------------------------------------------
    @classmethod
    def show_info(cls, parent, title: str, message: str, details: str = "") -> str:
        if _is_headless_dialog():
            return "ok"
        dlg = cls(parent, title=title, message=message, details=details, kind="info", buttons=[("OK", "ok", "PrimaryBtn")])
        dlg.exec()
        return dlg.chosen_action

    @classmethod
    def show_warning(cls, parent, title: str, message: str, details: str = "") -> str:
        if _is_headless_dialog():
            return "close"
        dlg = cls(parent, title=title, message=message, details=details, kind="warning", buttons=[("Chiudi", "close", "PrimaryBtn")])
        dlg.exec()
        return dlg.chosen_action

    @classmethod
    def show_error(
        cls,
        parent,
        title: str,
        message: str,
        details: str = "",
        allow_retry: bool = False,
        allow_switch_fast: bool = False,
    ) -> str:
        if _is_headless_dialog():
            return "close"
        btns: list[tuple[str, str, str]] = []
        if allow_switch_fast:
            btns.append(("Passa a Rapida", "switch_fast", "IndigoBtn"))
        if allow_retry:
            btns.append(("Riprova", "retry", "PrimaryBtn"))
        btns.append(("Chiudi", "close", "" if btns else "PrimaryBtn"))
        dlg = cls(parent, title=title, message=message, details=details, kind="error", buttons=btns)
        dlg.exec()
        return dlg.chosen_action
