"""
RoxAI Liquid Glass Floating Orb Button & Telemetry AI Engineer Assistant Panel.

- `RoxAiOrbButton`: bespoke 56x56 floating circular Liquid Glass orb painted with a custom
  3-blade AI propeller + neural spark ring, positioned in the free bottom-left slot of
  KaioScale's Telemetrie workspace. Zero AI activity occurs until the user clicks it!
- `RoxAiAssistantDialog`: non-blocking Liquid Glass engineer drawer displaying real-time
  automatic telemetry findings ("chicche" & thermal/RPM/cavitation/sector alerts), one-click
  smart prompts, optional free AI backend selector, and guarded Italian telemetry chat.
"""
from __future__ import annotations

import html
import math
import re

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.telemetry.models import format_lap_time
from src.telemetry.rox_ai_diagnostics import (
    RoxDiagnosticReport,
    RoxFinding,
    run_rox_telemetry_diagnostics,
)
from src.telemetry.rox_ai_engine import (
    RoxAiConfig,
    RoxAiReply,
    load_rox_config,
    query_rox_ai,
    save_rox_config,
)
from src.ui.components import (
    AutoFadeScrollArea,
    FrostedGlassCard,
    GlassButton,
    svg_icon,
)
from src.ui.design_tokens import get_theme_manager, parse_color
from src.ui.glass_engine import paint_frosted_surface
from src.ui.mica import apply_window_backdrop


def paint_rox_propeller_ai_emblem(p: QPainter, cx: float, cy: float, radius: float, is_dark: bool) -> None:
    """
    Paint the bespoke RoxAI emblem:
      - Luminous AI sea-glass teal -> cyan -> electric indigo orbital ring
      - Stylized 3-blade Left-Hand F125 surface-piercing propeller
      - Crisp 4-point AI neural spark star at top-right blade tip
    """
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)

    # Outer luminous AI orbital ring
    ring_grad = QConicalGradient(cx, cy, 45.0)
    ring_grad.setColorAt(0.0, QColor("#38D9C0"))
    ring_grad.setColorAt(0.35, QColor("#4FA8E8"))
    ring_grad.setColorAt(0.70, QColor("#7B6CF6"))
    ring_grad.setColorAt(1.0, QColor("#38D9C0"))
    p.setPen(QPen(QBrush(ring_grad), max(1.6, radius * 0.11)))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(cx, cy), radius * 0.90, radius * 0.90)

    # Soft inner radial glow
    glow = QRadialGradient(cx, cy, radius * 0.85)
    glow.setColorAt(0.0, QColor(56, 217, 192, 68 if is_dark else 52))
    glow.setColorAt(0.65, QColor(79, 168, 232, 26 if is_dark else 20))
    glow.setColorAt(1.0, QColor(123, 108, 246, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(glow)
    p.drawEllipse(QPointF(cx, cy), radius * 0.84, radius * 0.84)

    # 3 swept cleaver propeller blades (LH 120° symmetry)
    blade_grad = QLinearGradient(cx - radius * 0.6, cy - radius * 0.6, cx + radius * 0.6, cy + radius * 0.6)
    blade_grad.setColorAt(0.0, QColor("#24B8A4") if not is_dark else QColor("#5EEAD4"))
    blade_grad.setColorAt(0.55, QColor("#3B82C4") if not is_dark else QColor("#67C5F5"))
    blade_grad.setColorAt(1.0, QColor("#6357D6") if not is_dark else QColor("#A39BFF"))
    p.setBrush(blade_grad)
    p.setPen(QPen(QColor(255, 255, 255, 160 if not is_dark else 90), max(0.7, radius * 0.035)))

    br = radius * 0.66
    for k in range(3):
        p.save()
        p.translate(cx, cy)
        p.rotate(-25.0 + k * 120.0)
        blade = QPainterPath()
        blade.moveTo(0.0, -radius * 0.10)
        blade.cubicTo(
            radius * 0.34, -br * 0.30,
            radius * 0.40, -br * 0.88,
            radius * 0.04, -br,
        )
        blade.cubicTo(
            -radius * 0.22, -br * 0.88,
            -radius * 0.16, -br * 0.32,
            0.0, -radius * 0.10,
        )
        p.drawPath(blade)
        p.restore()

    # Center propeller hub + bright core node
    p.setPen(QPen(QColor("#FFFFFF"), max(1.1, radius * 0.06)))
    p.setBrush(QColor("#1E293B") if not is_dark else QColor("#0F172A"))
    p.drawEllipse(QPointF(cx, cy), radius * 0.19, radius * 0.19)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#5EEAD4"))
    p.drawEllipse(QPointF(cx, cy), radius * 0.08, radius * 0.08)

    # Iconic 4-point AI neural spark star at upper-right
    sx = cx + radius * 0.56
    sy = cy - radius * 0.54
    sr = radius * 0.26
    star = QPainterPath()
    for i in range(8):
        ang = math.radians(i * 45.0)
        r_pt = sr if i % 2 == 0 else sr * 0.30
        pt = QPointF(sx + r_pt * math.cos(ang), sy + r_pt * math.sin(ang))
        if i == 0:
            star.moveTo(pt)
        else:
            star.lineTo(pt)
    star.closeSubpath()
    p.setBrush(QColor("#FFFFFF") if is_dark else QColor("#24B8A4"))
    p.setPen(QPen(QColor("#5EEAD4") if is_dark else QColor("#FFFFFF"), max(0.7, radius * 0.03)))
    p.drawPath(star)
    p.restore()


class RoxAiOrbButton(QPushButton):
    """
    Circular Liquid Glass floating orb placed in the free bottom-left slot of the app
    when inside the Telemetrie section. Activates RoxAI ONLY when clicked.
    """

    def __init__(self, parent=None):
        super().__init__("", parent)
        self._hovered = False
        self._pressed = False
        self.setFixedSize(58, 58)
        self.setCursor(Qt.PointingHandCursor)
        self.setFlat(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip(
            "RoxAI — Ingegnere di Pista AI (Telemetrie)\n"
            "Clicca per analizzare anomalie, temperature, giri, boe ed elica"
        )
        self.setAccessibleName("RoxAI Assistente Telemetrie")
        get_theme_manager().theme_changed.connect(lambda _p: self.update())
        get_theme_manager().glass_changed.connect(self.update)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        self._pressed = True
        self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        inset = 3.5 if self._pressed else (2.0 if self._hovered else 3.0)
        rect = QRectF(inset, inset, self.width() - 2.0 * inset, self.height() - 2.0 * inset)

        # Hover luminous halo behind the circular Liquid Glass orb
        if self._hovered:
            halo = QRadialGradient(rect.center(), rect.width() * 0.56)
            halo.setColorAt(0.0, QColor(56, 217, 192, 95))
            halo.setColorAt(0.7, QColor(79, 168, 232, 42))
            halo.setColorAt(1.0, QColor(79, 168, 232, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawEllipse(QRectF(0.0, 0.0, self.width(), self.height()))

        paint_frosted_surface(
            p,
            self,
            rect,
            radius=rect.width() * 0.5,
            border_override=QColor("#38D9C0") if self._hovered else None,
            draw_shadow=True,
            transparent_glass=False,
        )

        # Draw RoxAI 3-blade AI propeller emblem dead-center
        paint_rox_propeller_ai_emblem(
            p,
            rect.center().x(),
            rect.center().y(),
            rect.width() * 0.38,
            is_dark=pal.is_dark,
        )

        # Tiny crisp "AI" pill tag anchored at bottom-right rim of orb
        tag_r = QRectF(self.width() - 22.0, self.height() - 17.0, 20.0, 14.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#249E8E") if not pal.is_dark else QColor("#2DBFA8"))
        p.drawRoundedRect(tag_r, 7.0, 7.0)
        f = p.font()
        f.setPointSize(7)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(tag_r, Qt.AlignCenter, "AI")
        p.end()


class _RoxEmblemWidget(QWidget):
    """Compact header emblem widget painting the RoxAI propeller+AI spark logo."""

    def __init__(self, size: int = 40, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        paint_rox_propeller_ai_emblem(p, self.width() * 0.5, self.height() * 0.5, self.width() * 0.46, pal.is_dark)
        p.end()


class _RoxAiQueryWorker(QThread):
    """Non-blocking background thread executing guarded RoxAI queries."""

    finished_reply = Signal(object)  # RoxAiReply

    def __init__(
        self,
        question: str,
        report: RoxDiagnosticReport | None,
        history: list[dict[str, str]],
        config: RoxAiConfig,
    ):
        super().__init__()
        self._question = question
        self._report = report
        self._history = list(history)
        self._config = config

    def run(self):
        reply = query_rox_ai(
            self._question,
            self._report,
            history=self._history,
            config=self._config,
        )
        self.finished_reply.emit(reply)


def _format_markdown_safe(text: str) -> str:
    """Safely render basic bold/italic/bullet formatting into HTML (100% XSS-escaped)."""
    esc = html.escape(str(text or ""), quote=True)
    esc = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc)
    esc = re.sub(r"\*(.+?)\*", r"<i>\1</i>", esc)
    esc = esc.replace("\n", "<br>")
    return esc


class _FindingChipButton(QPushButton):
    """Clickable Liquid Glass finding card inside RoxAI's automatic telemetry insights strip."""

    def __init__(self, finding: RoxFinding, parent=None):
        super().__init__(parent)
        self.finding = finding
        self.setCursor(Qt.PointingHandCursor)
        self.setFlat(True)
        pal = get_theme_manager().palette

        sev_col = {
            "critical": pal.error,
            "warning": pal.warning,
            "insight": pal.accent,
            "ok": pal.success,
        }.get(finding.severity, pal.accent)
        sev_icon = {
            "critical": "● CRITICO",
            "warning": "● ATTENZIONE",
            "insight": "✦ CHICCA",
            "ok": "✓ OK",
        }.get(finding.severity, "•")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(6)
        lbl_sev = QLabel(sev_icon)
        lbl_sev.setStyleSheet(f"color: {sev_col}; font-size: 10px; font-weight: 800; background: transparent;")
        top.addWidget(lbl_sev)
        top.addStretch()
        if finding.metric_badge:
            lbl_b = QLabel(finding.metric_badge)
            lbl_b.setStyleSheet(
                f"color: {pal.text_primary}; background: {pal.bg_control}; "
                f"border-radius: 8px; padding: 1px 6px; font-size: 10px; font-weight: 700;"
            )
            top.addWidget(lbl_b)
        lay.addLayout(top)

        lbl_t = QLabel(finding.title)
        lbl_t.setWordWrap(True)
        lbl_t.setStyleSheet(f"color: {pal.text_primary}; font-size: 12px; font-weight: 700; background: transparent;")
        lay.addWidget(lbl_t)

        lbl_d = QLabel(finding.detail)
        lbl_d.setWordWrap(True)
        lbl_d.setStyleSheet(f"color: {pal.text_secondary}; font-size: 11px; background: transparent;")
        lay.addWidget(lbl_d)

        c = parse_color(sev_col)
        bg_c = QColor(c.red(), c.green(), c.blue(), 28 if pal.is_dark else 20)
        bd_c = QColor(c.red(), c.green(), c.blue(), 120 if pal.is_dark else 95)
        self.setStyleSheet(
            f"QPushButton {{ text-align: left; border-radius: 16px; "
            f"background-color: rgba({bg_c.red()},{bg_c.green()},{bg_c.blue()},{bg_c.alpha()}); "
            f"border: 1px solid rgba({bd_c.red()},{bd_c.green()},{bd_c.blue()},{bd_c.alpha()}); }}"
            f"QPushButton:hover {{ border: 1.5px solid {sev_col}; }}"
        )
        self.setMinimumWidth(250)
        self.setMaximumWidth(320)
        self.setMinimumHeight(92)
        self.setToolTip("Clicca per chiedere a RoxAI l'analisi dettagliata di questo rilevamento")


class RoxAiAssistantDialog(QDialog):
    """
    Interactive Liquid Glass RoxAI Telemetry Engineer Assistant.
    Only instantiated / activated when the user clicks the bottom-left RoxAI orb!
    """

    def __init__(self, context_provider, parent=None):
        super().__init__(parent)
        self._context_provider = context_provider
        self._config: RoxAiConfig = load_rox_config()
        self._report: RoxDiagnosticReport | None = None
        self._history: list[dict[str, str]] = []
        self._worker: _RoxAiQueryWorker | None = None
        self._last_session_id: str | None = None

        self.setWindowTitle("RoxAI — Ingegnere di Pista AI")
        self.setModal(False)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.resize(840, 680)
        self.setMinimumSize(680, 520)

        self._drag_pos: QPointF | None = None
        self._build_ui()
        get_theme_manager().theme_changed.connect(self._apply_theme)
        self._apply_theme()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)

        self._shell = FrostedGlassCard(radius=28, elevated=True, enable_tilt=False)
        root = QVBoxLayout(self._shell)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        # Header Bar (draggable)
        self._hdr_bar = QWidget()
        hl = QHBoxLayout(self._hdr_bar)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(10)

        hl.addWidget(_RoxEmblemWidget(42))
        t_col = QVBoxLayout()
        t_col.setSpacing(1)
        t_row = QHBoxLayout()
        t_row.setSpacing(8)
        self.lbl_title = QLabel("RoxAI")
        self.lbl_title.setStyleSheet("font-size: 19px; font-weight: 800;")
        self.lbl_badge = QLabel("V4 AI POWERED")
        self.lbl_badge.setStyleSheet(
            "font-size: 10px; font-weight: 800; padding: 2px 8px; border-radius: 9px; "
            "background: rgba(45, 165, 148, 0.22); color: #249E8E;"
        )
        t_row.addWidget(self.lbl_title)
        t_row.addWidget(self.lbl_badge)
        t_row.addStretch()
        self.lbl_subtitle = QLabel("Ingegnere di Pista AI • Analisi Telemetrie, Motore, Elica & Guida")
        self.lbl_subtitle.setObjectName("MutedText")
        t_col.addLayout(t_row)
        t_col.addWidget(self.lbl_subtitle)
        hl.addLayout(t_col, 1)

        self.lbl_backend = QLabel("Auto • Gratis")
        self.lbl_backend.setObjectName("MutedText")
        self.lbl_backend.setStyleSheet("font-size: 11px; font-weight: 700; padding: 4px 10px; border-radius: 10px;")
        hl.addWidget(self.lbl_backend)

        self.btn_refresh = GlassButton("Aggiorna")
        self.btn_refresh.setToolTip("Riesegui la scansione diagnostica sulla sessione e sui giri attualmente selezionati")
        self.btn_refresh.clicked.connect(self.refresh_from_active_session)
        hl.addWidget(self.btn_refresh)

        self.btn_cfg = GlassButton("Motore AI")
        self.btn_cfg.setCheckable(True)
        self.btn_cfg.toggled.connect(self._toggle_settings_drawer)
        hl.addWidget(self.btn_cfg)

        self.btn_close = GlassButton("✕")
        self.btn_close.setFixedSize(34, 34)
        self.btn_close.setObjectName("GhostBtn")
        self.btn_close.clicked.connect(self.hide)
        hl.addWidget(self.btn_close)
        root.addWidget(self._hdr_bar)

        # Collapsible Free AI Engine Settings Drawer
        self._cfg_card = FrostedGlassCard(radius=18, elevated=False, enable_tilt=False)
        self._cfg_card.setVisible(False)
        cl = QHBoxLayout(self._cfg_card)
        cl.setContentsMargins(14, 10, 14, 10)
        cl.setSpacing(10)
        cl.addWidget(QLabel("Motore:"))
        self.cmb_provider = QComboBox()
        self.cmb_provider.addItem("Auto — Cloud Gratis + Fallback Locale (Consigliato)", "auto")
        self.cmb_provider.addItem("Pollinations AI (Cloud Gratis, nessuna chiave)", "pollinations")
        self.cmb_provider.addItem("Ollama Locale (100% offline su questo PC/Mac)", "ollama")
        self.cmb_provider.addItem("Google Gemini Free Tier (richiede chiave gratuita AI Studio)", "gemini")
        self.cmb_provider.addItem("Groq Free Tier (richiede chiave gratuita Groq)", "groq")
        self.cmb_provider.addItem("Solo RoxAI Core Locale (Offline istantaneo)", "offline")
        idx = self.cmb_provider.findData(self._config.provider)
        if idx >= 0:
            self.cmb_provider.setCurrentIndex(idx)
        self.cmb_provider.currentIndexChanged.connect(self._on_provider_changed)
        cl.addWidget(self.cmb_provider, 1)

        self.edt_api_key = QLineEdit(self._config.api_key)
        self.edt_api_key.setEchoMode(QLineEdit.Password)
        self.edt_api_key.setPlaceholderText("Chiave gratuita opzionale (solo Gemini / Groq)")
        self.edt_api_key.setVisible(self._config.provider in ("gemini", "groq"))
        cl.addWidget(self.edt_api_key, 1)

        self.btn_save_cfg = GlassButton("Salva")
        self.btn_save_cfg.setObjectName("PrimaryBtn")
        self.btn_save_cfg.clicked.connect(self._save_engine_settings)
        cl.addWidget(self.btn_save_cfg)
        root.addWidget(self._cfg_card)

        # Session Status & Automatic Insights Strip ("Rilevamenti & Chicche")
        self._insights_card = FrostedGlassCard(radius=20, elevated=False, enable_tilt=False)
        il = QVBoxLayout(self._insights_card)
        il.setContentsMargins(14, 10, 14, 10)
        il.setSpacing(6)

        i_hdr = QHBoxLayout()
        self.lbl_session_banner = QLabel("Nessuna sessione selezionata")
        self.lbl_session_banner.setStyleSheet("font-size: 12.5px; font-weight: 700;")
        self.lbl_session_kpis = QLabel("")
        self.lbl_session_kpis.setObjectName("MutedText")
        i_hdr.addWidget(self.lbl_session_banner, 1)
        i_hdr.addWidget(self.lbl_session_kpis)
        il.addLayout(i_hdr)

        self._findings_scroll = AutoFadeScrollArea()
        self._findings_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._findings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._findings_scroll.setFixedHeight(112)
        self._findings_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._findings_inner = QWidget()
        self._findings_inner.setAttribute(Qt.WA_TranslucentBackground, True)
        self._findings_row = QHBoxLayout(self._findings_inner)
        self._findings_row.setContentsMargins(0, 2, 0, 2)
        self._findings_row.setSpacing(10)
        self._findings_scroll.setWidget(self._findings_inner)
        il.addWidget(self._findings_scroll)
        root.addWidget(self._insights_card)

        # Quick Context-Aware Prompt Chips
        self._quick_row = QHBoxLayout()
        self._quick_row.setSpacing(8)
        self._quick_buttons: list[GlassButton] = []
        root.addLayout(self._quick_row)

        # Chat Feed
        self._chat_scroll = AutoFadeScrollArea()
        self._chat_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._chat_scroll.setWidgetResizable(True)
        self._chat_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._chat_container = QWidget()
        self._chat_container.setAttribute(Qt.WA_TranslucentBackground, True)
        self._chat_layout = QVBoxLayout(self._chat_container)
        self._chat_layout.setContentsMargins(4, 4, 8, 8)
        self._chat_layout.setSpacing(10)
        self._chat_layout.addStretch(1)
        self._chat_scroll.setWidget(self._chat_container)
        root.addWidget(self._chat_scroll, 1)

        # Typing Status Row
        self.lbl_thinking = QLabel("")
        self.lbl_thinking.setObjectName("MutedText")
        self.lbl_thinking.setVisible(False)
        root.addWidget(self.lbl_thinking)

        # Input Row
        in_row = QHBoxLayout()
        in_row.setSpacing(8)
        self.edt_prompt = QLineEdit()
        self.edt_prompt.setPlaceholderText(
            "Chiedi a RoxAI sulla telemetria (es. \"Temperature sballate?\", \"Dove perdo in boa?\", \"Cavitazione?\")…"
        )
        self.edt_prompt.setMinimumHeight(40)
        self.edt_prompt.returnPressed.connect(self._on_send_clicked)

        self.btn_send = GlassButton("Chiedi a RoxAI")
        self.btn_send.setObjectName("PrimaryBtn")
        self.btn_send.setMinimumHeight(40)
        self.btn_send.clicked.connect(self._on_send_clicked)

        self.btn_clear = GlassButton("Pulisci")
        self.btn_clear.setObjectName("GhostBtn")
        self.btn_clear.setMinimumHeight(40)
        self.btn_clear.clicked.connect(self._clear_chat)

        in_row.addWidget(self.edt_prompt, 1)
        in_row.addWidget(self.btn_send)
        in_row.addWidget(self.btn_clear)
        root.addLayout(in_row)

        # Guardrail Scope Notice Footer
        self.lbl_guard = QLabel(
            "RoxAI risponde solo a domande su telemetrie, giri, sensori motore, elica e tecnica di guida • 100% gratuito"
        )
        self.lbl_guard.setObjectName("MutedText")
        self.lbl_guard.setStyleSheet("font-size: 10.5px;")
        root.addWidget(self.lbl_guard)

        outer.addWidget(self._shell)

    def _apply_theme(self, _pal=None):
        pal = get_theme_manager().palette
        self.lbl_backend.setStyleSheet(
            f"font-size: 11px; font-weight: 700; padding: 4px 10px; border-radius: 10px; "
            f"background: {pal.bg_control}; color: {pal.text_secondary};"
        )
        self.btn_refresh.setIcon(svg_icon("refresh", pal.text_secondary, 13))
        self.btn_cfg.setIcon(svg_icon("settings", pal.text_secondary, 13))
        apply_window_backdrop(self, is_dark=pal.is_dark, transient=True)
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, transient=True)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.position().y() <= 72:
            self._drag_pos = event.globalPosition() - QPointF(self.frameGeometry().topLeft())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            pt = event.globalPosition() - self._drag_pos
            self.move(int(pt.x()), int(pt.y()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def _toggle_settings_drawer(self, checked: bool):
        self._cfg_card.setVisible(checked)

    def _on_provider_changed(self):
        prov = str(self.cmb_provider.currentData() or "auto")
        self.edt_api_key.setVisible(prov in ("gemini", "groq"))

    def _save_engine_settings(self):
        self._config.provider = str(self.cmb_provider.currentData() or "auto")
        self._config.api_key = self.edt_api_key.text().strip()
        save_rox_config(self._config)
        self._cfg_card.setVisible(False)
        self.btn_cfg.setChecked(False)
        self.lbl_backend.setText(f"Motore: {self._config.provider.upper()}")

    def refresh_from_active_session(self):
        """Scan the currently active/selected telemetry session and update insight cards."""
        session, cmp_res, extra_chs = self._context_provider()
        self._report = run_rox_telemetry_diagnostics(session, comparison=cmp_res, extra_channels=extra_chs)

        # Clear finding cards
        while self._findings_row.count():
            item = self._findings_row.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        # Clear quick prompt buttons
        for b in self._quick_buttons:
            self._quick_row.removeWidget(b)
            b.deleteLater()
        self._quick_buttons.clear()

        if self._report is None:
            self.lbl_session_banner.setText("Nessuna telemetria aperta — apri o seleziona una sessione")
            self.lbl_session_kpis.setText("")
            lbl_empty = QLabel(
                "Apri una sessione dall'Archivio Telemetrie (o importa un file .xrz / .xrk / .csv / .gpx) "
                "e premi 'Aggiorna' per attivare la diagnosi automatica RoxAI."
            )
            lbl_empty.setObjectName("MutedText")
            lbl_empty.setWordWrap(True)
            self._findings_row.addWidget(lbl_empty)
            if not self._history:
                self._append_bubble(
                    "assistant",
                    "Ciao! Sono **RoxAI**, il tuo ingegnere di pista AI. Apri una telemetria in Archivio e chiedimi "
                    "di controllare temperature, RPM, cavitazione elica, boe o confronto giri.",
                    badge="Pronto",
                )
            return

        r = self._report
        if r.session_id != self._last_session_id:
            self._last_session_id = r.session_id
            self._clear_chat(silent=True)
            n_crit, n_warn = r.critical_count(), r.warning_count()
            intro = f"Ho scansionato **{r.session_name}** ({r.lap_count} giri, {len(r.available_channels)} canali reali)."
            if n_crit or n_warn:
                intro += f" Rilevati **{n_crit} alert critici** e **{n_warn} attenzioni** nei card qui sopra."
            else:
                intro += " Nessun allarme critico rilevato."
            if r.theoretical_best_s is not None and r.recoverable_margin_s is not None and r.recoverable_margin_s >= 0.05:
                intro += (
                    f" Il tuo giro teorico è **{format_lap_time(r.theoretical_best_s)}** "
                    f"(margine recuperabile **-{r.recoverable_margin_s:.2f} s**)."
                )
            intro += "\n\nClicca una card sopra oppure fammi una domanda!"
            self._append_bubble("assistant", intro, badge="Scansione Rapida")

        vtag = {"boat_f125": "Motonautica F125", "kart": "Kart", "generic": "Telemetria"}.get(r.vehicle_class, "")
        self.lbl_session_banner.setText(f"Sessione attiva: {r.session_name}  •  {vtag}")
        kpi_bits = [f"{r.lap_count} giri"]
        if r.best_lap_s is not None:
            kpi_bits.append(f"Best G{r.best_lap_number}: {format_lap_time(r.best_lap_s)}")
        if r.theoretical_best_s is not None:
            kpi_bits.append(f"Teorico: {format_lap_time(r.theoretical_best_s)}")
        if r.consistency_pct is not None:
            kpi_bits.append(f"Consistenza: {r.consistency_pct:.0f}%")
        self.lbl_session_kpis.setText("  •  ".join(kpi_bits))

        for finding in r.findings[:8]:
            chip = _FindingChipButton(finding)
            prompt = finding.follow_up_prompt or f"Spiega in dettaglio: {finding.title}"
            chip.clicked.connect(lambda _c=False, p=prompt: self.ask_question(p))
            self._findings_row.addWidget(chip)
        self._findings_row.addStretch(1)

        for qp in r.quick_prompts[:4]:
            btn = GlassButton(qp if len(qp) <= 34 else (qp[:33] + "…"))
            btn.setToolTip(qp)
            btn.setStyleSheet("padding: 5px 10px; font-size: 11.5px;")
            btn.clicked.connect(lambda _c=False, q=qp: self.ask_question(q))
            self._quick_row.addWidget(btn)
            self._quick_buttons.append(btn)

    def _append_bubble(self, role: str, text: str, badge: str = ""):
        pal = get_theme_manager().palette
        row_w = QWidget()
        row_w.setAttribute(Qt.WA_TranslucentBackground, True)
        rl = QHBoxLayout(row_w)
        rl.setContentsMargins(0, 0, 0, 0)

        bubble = QFrame()
        bl = QVBoxLayout(bubble)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.setSpacing(4)

        if role == "user":
            rl.addStretch(1)
            bubble.setStyleSheet(
                f"QFrame {{ background-color: {pal.accent_start}; border-radius: 16px; border: none; }}"
            )
            lbl = QLabel(_format_markdown_safe(text))
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lbl.setStyleSheet("color: #FFFFFF; font-size: 12.5px; background: transparent;")
            bl.addWidget(lbl)
            bubble.setMaximumWidth(540)
            rl.addWidget(bubble)
        else:
            bubble.setStyleSheet(
                f"QFrame {{ background-color: {pal.bg_control}; "
                f"border: 1px solid {pal.border_card}; border-radius: 16px; }}"
            )
            hdr = QHBoxLayout()
            hdr.setSpacing(6)
            who = QLabel("RoxAI")
            who.setStyleSheet(f"color: {pal.accent}; font-size: 11px; font-weight: 800; background: transparent;")
            hdr.addWidget(who)
            if badge:
                bd = QLabel(badge)
                bd.setStyleSheet(f"color: {pal.text_muted}; font-size: 10px; font-weight: 600; background: transparent;")
                hdr.addWidget(bd)
            hdr.addStretch()
            bl.addLayout(hdr)

            lbl = QLabel(_format_markdown_safe(text))
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lbl.setStyleSheet(f"color: {pal.text_primary}; font-size: 12.5px; background: transparent;")
            bl.addWidget(lbl)
            bubble.setMaximumWidth(640)
            rl.addWidget(bubble)
            rl.addStretch(1)

        # Insert before trailing stretch
        insert_idx = max(0, self._chat_layout.count() - 1)
        self._chat_layout.insertWidget(insert_idx, row_w)
        sb = self._chat_scroll.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _clear_chat(self, silent: bool = False):
        self._history.clear()
        while self._chat_layout.count() > 1:
            item = self._chat_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        if not silent:
            self._append_bubble(
                "assistant",
                "Chat azzerata. Chiedimi qualsiasi cosa sulla telemetria caricata!",
                badge="Pronto",
            )

    def _on_send_clicked(self):
        txt = self.edt_prompt.text().strip()
        if not txt:
            return
        self.edt_prompt.clear()
        self.ask_question(txt)

    def ask_question(self, question: str):
        if self._worker is not None and self._worker.isRunning():
            return
        q = str(question or "").strip()
        if not q:
            return
        self._append_bubble("user", q)
        self._set_busy(True)

        self._worker = _RoxAiQueryWorker(q, self._report, self._history, self._config)
        self._worker.finished_reply.connect(lambda rep, user_q=q: self._on_reply(user_q, rep))
        self._worker.start()

    def _set_busy(self, busy: bool):
        self.btn_send.setEnabled(not busy)
        self.edt_prompt.setEnabled(not busy)
        self.lbl_thinking.setVisible(busy)
        if busy:
            self.lbl_thinking.setText("✦ RoxAI sta analizzando i segnali telemetrici…")

    def _on_reply(self, user_q: str, reply: RoxAiReply):
        self._set_busy(False)
        self.lbl_backend.setText(reply.backend_used)
        self._append_bubble("assistant", reply.text, badge=reply.backend_used)
        if not reply.blocked:
            self._history.append({"role": "user", "content": user_q})
            self._history.append({"role": "assistant", "content": reply.text})
            if len(self._history) > 12:
                self._history = self._history[-12:]
        sb = self._chat_scroll.verticalScrollBar()
        sb.setValue(sb.maximum())
        self.edt_prompt.setFocus()
