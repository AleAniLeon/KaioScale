"""
Quick Top-Bar Liquid Glass Popover:
Floating translucent popover panel directly under the top-bar glass button with live sliders for:
  - Trasparenza (0% opaco -> 100% cristallo trasparente)
  - Sfocatura sfondo (0% -> 100%)
  - Intensità effetti & riflessi (0% -> 100%)
  - Qualità (Auto / Alta / Media / Bassa)
  - Ripristina default
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QPoint, QRectF
from PySide6.QtGui import QPainter, QFont
from PySide6.QtWidgets import (
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QComboBox,
)

from src.ui.design_tokens import get_theme_manager, make_tabular_font, parse_color, hairline_width
from src.ui.components import GlassSlider, GlassButton, IconBadge


class GlassQuickPopover(QFrame):
    """Floating Apple-style frosted popover for live Liquid Glass tuning from the top bar."""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(332)

        tm = get_theme_manager()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        hdr.addWidget(IconBadge("water", accent_role="accent", size=28))
        title = QLabel("Liquid Glass")
        title.setObjectName("SectionTitle")
        self.btn_reset = GlassButton("Ripristina")
        self.btn_reset.setObjectName("GhostBtn")
        self.btn_reset.setFixedHeight(28)
        self.btn_reset.clicked.connect(self._on_reset)
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self.btn_reset)
        lay.addLayout(hdr)

        self.sld_trans, self.lbl_trans = self._add_slider(lay, "Trasparenza", tm.transparency)
        self.sld_desktop_blur, self.lbl_desktop_blur = self._add_slider(lay, "Sfocatura desktop", tm.desktop_blur)
        self.sld_blur, self.lbl_blur = self.sld_desktop_blur, self.lbl_desktop_blur
        self.sld_tint, self.lbl_tint = self._add_slider(lay, "Tinta", tm.glass_tint)
        self.sld_fx, self.lbl_fx = self._add_slider(lay, "Intensità effetti", tm.fx_intensity)

        self.sld_trans.valueChanged.connect(lambda v: self._on_slider("trans", v))
        self.sld_desktop_blur.valueChanged.connect(lambda v: self._on_slider("blur", v))
        self.sld_tint.valueChanged.connect(lambda v: self._on_slider("tint", v))
        self.sld_fx.valueChanged.connect(lambda v: self._on_slider("fx", v))

        q_row = QHBoxLayout()
        ql = QLabel("Qualità")
        ql.setObjectName("MutedText")
        self.cmb_qual = QComboBox()
        self.cmb_qual.addItem("Auto (60 fps)", "auto")
        self.cmb_qual.addItem("Alta", "high")
        self.cmb_qual.addItem("Media", "medium")
        self.cmb_qual.addItem("Bassa", "low")
        qi = self.cmb_qual.findData(tm.quality)
        if qi >= 0:
            self.cmb_qual.setCurrentIndex(qi)
        self.cmb_qual.currentIndexChanged.connect(lambda: tm.set_quality(self.cmb_qual.currentData()))
        q_row.addWidget(ql)
        q_row.addStretch()
        q_row.addWidget(self.cmb_qual)
        lay.addLayout(q_row)

        self.lbl_hint = QLabel("A 100% mostra il desktop reale dietro l'app con contrasto adattivo.")
        self.lbl_hint.setObjectName("MutedText")
        self.lbl_hint.setWordWrap(True)
        lay.addWidget(self.lbl_hint)

        tm.glass_changed.connect(self.sync_from_manager)

    def _add_slider(self, parent_lay, label: str, initial: int):
        top = QHBoxLayout()
        lb = QLabel(label)
        lb.setObjectName("MutedText")
        val = QLabel(f"{initial}%")
        val.setFont(make_tabular_font(9, QFont.DemiBold))
        top.addWidget(lb)
        top.addStretch()
        top.addWidget(val)
        parent_lay.addLayout(top)

        sld = GlassSlider(Qt.Horizontal, unit="%")
        sld.setRange(0, 100)
        sld.setValue(initial)
        parent_lay.addWidget(sld)
        return sld, val

    def _on_slider(self, kind: str, v: int):
        tm = get_theme_manager()
        if kind == "trans":
            self.lbl_trans.setText(f"{v}%")
            tm.set_transparency(v, persist=True)
        elif kind == "blur":
            self.lbl_desktop_blur.setText(f"{v}%")
            tm.set_desktop_blur(v, persist=True)
        elif kind == "tint":
            self.lbl_tint.setText(f"{v}%")
            tm.set_glass_tint(v, persist=True)
        elif kind == "fx":
            self.lbl_fx.setText(f"{v}%")
            tm.set_fx_intensity(v, persist=True)

    def _on_reset(self):
        get_theme_manager().reset_glass_defaults()
        self.sync_from_manager()

    def sync_from_manager(self):
        tm = get_theme_manager()
        for sld, lbl, val in (
            (self.sld_trans, self.lbl_trans, tm.transparency),
            (self.sld_desktop_blur, self.lbl_desktop_blur, tm.desktop_blur),
            (self.sld_tint, self.lbl_tint, tm.glass_tint),
            (self.sld_fx, self.lbl_fx, tm.fx_intensity),
        ):
            lbl.setText(f"{val}%")
            if sld.value() != val:
                sld.blockSignals(True)
                sld.setValue(val)
                sld.blockSignals(False)
        if tm.is_forced_opaque:
            self.lbl_hint.setText("Vetro opaco attivo: Effetti di trasparenza disattivati o Alto Contrasto attivo in Windows.")
        else:
            self.lbl_hint.setText("A 100% mostra il desktop reale dietro l'app con contrasto adattivo.")
        qi = self.cmb_qual.findData(tm.quality)
        if qi >= 0 and self.cmb_qual.currentIndex() != qi:
            self.cmb_qual.blockSignals(True)
            self.cmb_qual.setCurrentIndex(qi)
            self.cmb_qual.blockSignals(False)
        self.update()

    def popup_below(self, anchor_widget):
        self.sync_from_manager()
        self.adjustSize()
        pos = anchor_widget.mapToGlobal(QPoint(anchor_widget.width() - self.width(), anchor_widget.height() + 8))
        self.move(pos)
        self.show()
        self.raise_()

    def paintEvent(self, event):
        from PySide6.QtGui import QPen
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        dpr = float(self.devicePixelRatioF())
        r = QRectF(4.0, 4.0, self.width() - 8.0, self.height() - 10.0)
        p.setPen(Qt.NoPen)
        p.setBrush(parse_color(pal.glass_shadow_outer))
        p.drawRoundedRect(r.translated(0.0, 4.0), 22.0, 22.0)
        bg = parse_color(pal.bg_toast)
        p.setPen(QPen(parse_color(pal.glass_border), hairline_width(dpr)))
        p.setBrush(bg)
        p.drawRoundedRect(r, 22.0, 22.0)
        p.end()
