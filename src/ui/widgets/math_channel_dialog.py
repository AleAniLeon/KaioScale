"""
Race Studio-Style "Aggiungi Funzione" (Math Channel Editor) Liquid Glass Dialog.

Allows creating or editing vectorized computed channels using:
  - Ready-to-use Hydroplane / Boat Racing & Race Studio templates (1-click fill)
  - Clickable channel pills inserting `[Channel Name]` at cursor
  - Clickable operator & Race Studio function chips (`deriv`, `smooth`, `clamp`, `if`, `sqrt`, ...)
  - Instant live formula syntax & preview stats (`Min • Med • Max`) on the active session
  - Custom name, unit, decimal precision, and curve color swatch
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.telemetry.math_channels import (
    MATH_CHANNEL_PRESETS,
    MathChannelDef,
    validate_math_formula,
)
from src.telemetry.models import TelemetrySession
from src.ui.components import AutoFadeScrollArea, FrostedGlassCard, GlassButton, IconBadge
from src.ui.design_tokens import get_theme_manager, make_tabular_font
from src.ui.mica import apply_window_backdrop


_QUICK_FUNCS: tuple[tuple[str, str], ...] = (
    ("deriv()", "deriv()"),
    ("smooth(, 9)", "smooth(, 9)"),
    ("lowpass(, 2)", "lowpass(, 2)"),
    ("integ()", "integ()"),
    ("sqrt()", "sqrt()"),
    ("abs()", "abs()"),
    ("clamp(, 0, 100)", "clamp(, 0, 100)"),
    ("if(a > 0, x, 0)", "if(RPM > 2000, Speed, 0)"),
    ("min(, )", "min(, )"),
    ("max(, )", "max(, )"),
)


class MathChannelDialog(QDialog):
    """Liquid Glass Race Studio 'Aggiungi Funzione' editor dialog."""

    def __init__(
        self,
        session: TelemetrySession | None,
        existing: MathChannelDef | None = None,
        parent=None,
    ):
        super().__init__(parent)
        pal = get_theme_manager().palette
        self._session = session
        self._existing = existing
        self._color_hex = existing.color if existing else "#8B5CF6"
        self._is_valid = False

        self.setWindowTitle("Modifica Funzione (Math Channel)" if existing else "Aggiungi Funzione — Race Studio Math Channel")
        self.setMinimumSize(640, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        hdr.addWidget(IconBadge("telemetry", accent_role="indigo", size=34))
        ttl = QLabel("Aggiungi Funzione Matematica sui Grafici" if not existing else f"Modifica Funzione — {existing.name}")
        ttl.setObjectName("SectionTitle")
        hdr.addWidget(ttl, 1)
        root.addLayout(hdr)

        # Preset row
        preset_card = FrostedGlassCard(radius=18, elevated=True)
        pl = QHBoxLayout(preset_card)
        pl.setContentsMargins(12, 8, 12, 8)
        pl.setSpacing(8)
        lbl_p = QLabel("Template Rapidi (Motonautica / Race Studio):")
        lbl_p.setObjectName("MutedText")
        self.cmb_presets = QComboBox()
        self.cmb_presets.addItem("— Seleziona un template pronto —", -1)
        for i, pr in enumerate(MATH_CHANNEL_PRESETS):
            self.cmb_presets.addItem(pr["title"], i)
        self.cmb_presets.currentIndexChanged.connect(self._on_preset_selected)
        pl.addWidget(lbl_p)
        pl.addWidget(self.cmb_presets, 1)
        root.addWidget(preset_card)

        # Metadata form card
        meta_card = FrostedGlassCard(radius=18, elevated=True)
        fl = QFormLayout(meta_card)
        fl.setContentsMargins(14, 12, 14, 12)
        fl.setSpacing(8)

        row_top = QHBoxLayout()
        row_top.setSpacing(8)
        self.ed_name = QLineEdit(existing.name if existing else "")
        self.ed_name.setPlaceholderText("es. Slip Elica, Acc Long, Vel/RPM…")
        self.ed_unit = QLineEdit(existing.unit if existing else "")
        self.ed_unit.setPlaceholderText("es. %, g, km/h, °C")
        self.ed_unit.setMaximumWidth(120)

        self.spn_dec = QSpinBox()
        self.spn_dec.setRange(0, 4)
        self.spn_dec.setValue(existing.dec_pts if existing else 2)
        self.spn_dec.setMaximumWidth(70)

        self.btn_color = GlassButton("Colore")
        self.btn_color.setFixedWidth(96)
        self.btn_color.clicked.connect(self._pick_color)
        self._refresh_color_btn()

        row_top.addWidget(self.ed_name, 2)
        row_top.addWidget(QLabel("Unità:"))
        row_top.addWidget(self.ed_unit)
        row_top.addWidget(QLabel("Dec:"))
        row_top.addWidget(self.spn_dec)
        row_top.addWidget(self.btn_color)
        fl.addRow("Nome:", row_top)

        self.ed_desc = QLineEdit(existing.description if existing else "")
        self.ed_desc.setPlaceholderText("Descrizione facoltativa della funzione…")
        fl.addRow("Note:", self.ed_desc)
        root.addWidget(meta_card)

        # Formula + Channel Pills + Function Chips Card
        expr_card = FrostedGlassCard(radius=18, elevated=True)
        el = QVBoxLayout(expr_card)
        el.setContentsMargins(14, 12, 14, 12)
        el.setSpacing(8)

        lbl_f = QLabel(
            "Formula (usa <b>[Nome Canale]</b> oppure alias rapidi <b>Speed</b>, <b>RPM</b>, <b>Time</b>, <b>Dist</b>):"
        )
        lbl_f.setTextFormat(Qt.RichText)
        el.addWidget(lbl_f)

        self.ed_expr = QPlainTextEdit(existing.expression if existing else "")
        self.ed_expr.setFont(make_tabular_font(10, QFont.DemiBold))
        self.ed_expr.setPlaceholderText("es. smooth(deriv(Speed / 3.6) / 9.80665, 9)")
        self.ed_expr.setFixedHeight(74)
        self.ed_expr.textChanged.connect(self._validate_live)
        el.addWidget(self.ed_expr)

        # Quick function chips
        fn_lbl = QLabel("Funzioni rapide (clicca per inserire):")
        fn_lbl.setObjectName("MutedText")
        el.addWidget(fn_lbl)
        fn_grid = QGridLayout()
        fn_grid.setSpacing(5)
        for idx, (lbl_txt, snippet) in enumerate(_QUICK_FUNCS):
            b = GlassButton(lbl_txt)
            b.setObjectName("CompactPillBtn")
            b.clicked.connect(lambda _c=False, sn=snippet: self._insert_snippet(sn))
            fn_grid.addWidget(b, idx // 5, idx % 5)
        el.addLayout(fn_grid)

        # Clickable session channel pills
        ch_lbl = QLabel("Canali della sessione (clicca per inserire [Canale]):")
        ch_lbl.setObjectName("MutedText")
        el.addWidget(ch_lbl)

        ch_scroll = AutoFadeScrollArea()
        ch_scroll.setWidgetResizable(True)
        ch_scroll.setFixedHeight(92)
        ch_host = QWidget()
        ch_host.setAttribute(Qt.WA_TranslucentBackground, True)
        ch_grid = QGridLayout(ch_host)
        ch_grid.setContentsMargins(2, 2, 4, 2)
        ch_grid.setSpacing(5)
        ch_names = list(session.channels.keys()) if session is not None else ["GPS Speed", "RPM", "Water Temp"]
        for idx, nm in enumerate(ch_names):
            ch_obj = session.channels.get(nm) if session is not None else None
            u_str = f" ({ch_obj.unit})" if (ch_obj and ch_obj.unit) else ""
            b = GlassButton(f"{nm}{u_str}")
            b.setObjectName("CompactPillBtn")
            b.clicked.connect(lambda _c=False, cnm=nm: self._insert_snippet(f"[{cnm}]"))
            ch_grid.addWidget(b, idx // 3, idx % 3)
        ch_scroll.setWidget(ch_host)
        el.addWidget(ch_scroll)

        # Live validation preview label
        self.lbl_preview = QLabel("")
        self.lbl_preview.setFont(make_tabular_font(9, QFont.DemiBold))
        self.lbl_preview.setWordWrap(True)
        el.addWidget(self.lbl_preview)
        root.addWidget(expr_card, 1)

        # Footer buttons
        btns = QHBoxLayout()
        btns.addStretch()
        b_cancel = GlassButton("Annulla")
        b_cancel.clicked.connect(self.reject)
        self.btn_save = GlassButton("Salva e Aggiungi ai Grafici" if not existing else "Salva Modifiche")
        self.btn_save.setObjectName("PrimaryBtn")
        self.btn_save.clicked.connect(self._on_accept)
        btns.addWidget(b_cancel)
        btns.addWidget(self.btn_save)
        root.addLayout(btns)

        self.ed_name.textChanged.connect(self._sync_save_btn)
        self._validate_live()
        apply_window_backdrop(self, is_dark=pal.is_dark, transient=True)

    def _refresh_color_btn(self):
        self.btn_color.setStyleSheet(
            f"QPushButton {{ border: 2px solid {self._color_hex}; color: {self._color_hex}; font-weight: 700; }}"
        )

    def _pick_color(self):
        col = QColorDialog.getColor(QColor(self._color_hex), self, "Colore Funzione")
        if col.isValid():
            self._color_hex = col.name()
            self._refresh_color_btn()

    def _on_preset_selected(self, idx: int):
        p_idx = self.cmb_presets.currentData()
        if p_idx is None or int(p_idx) < 0:
            return
        pr = MATH_CHANNEL_PRESETS[int(p_idx)]
        self.ed_name.setText(pr["name"])
        self.ed_unit.setText(pr["unit"])
        self.ed_desc.setText(pr["description"])
        self.spn_dec.setValue(int(pr.get("dec_pts", "2")))
        self._color_hex = pr.get("color", "#8B5CF6")
        self._refresh_color_btn()
        self.ed_expr.setPlainText(pr["expression"])

    def _insert_snippet(self, snippet: str):
        cur = self.ed_expr.textCursor()
        cur.insertText(snippet)
        self.ed_expr.setTextCursor(cur)
        self.ed_expr.setFocus()

    def _validate_live(self):
        pal = get_theme_manager().palette
        ok, msg, _stats = validate_math_formula(self._session, self.ed_expr.toPlainText())
        self._is_valid = ok
        col = pal.success if ok else pal.error
        self.lbl_preview.setStyleSheet(f"QLabel {{ color: {col}; }}")
        self.lbl_preview.setText(("✓ " if ok else "✕ ") + msg)
        self._sync_save_btn()

    def _sync_save_btn(self):
        self.btn_save.setEnabled(bool(self._is_valid and self.ed_name.text().strip()))

    def _on_accept(self):
        self._validate_live()
        if self._is_valid and self.ed_name.text().strip():
            self.accept()

    def build_definition(self) -> MathChannelDef:
        return MathChannelDef(
            channel_id=self._existing.channel_id if self._existing else "",
            name=self.ed_name.text().strip(),
            expression=self.ed_expr.toPlainText().strip(),
            unit=self.ed_unit.text().strip(),
            color=self._color_hex,
            dec_pts=int(self.spn_dec.value()),
            description=self.ed_desc.text().strip(),
            enabled=True,
        )
