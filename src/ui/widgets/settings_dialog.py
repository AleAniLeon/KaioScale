"""
Liquid Glass Settings Dialog:
  - 3 Curated Color Themes with Live Visual Preview Cards ("Pietra & Salvia", "Oceano", "Grafite")
  - Polarity Selector (Chiaro / Scuro / Automatico Windows)
  - Liquid Glass Controls (Trasparenza 0-100%, Sfocatura, Intensità effetti, Qualità, Ripristina)
  - Accessibility 'Riduci movimento' Toggle
  - Quick OpenFOAM Environment Wizard
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QRectF, Signal
from PySide6.QtGui import QPainter, QPen, QBrush, QLinearGradient, QFont
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QComboBox,
    QWidget,
)

from src.core.version import APP_VERSION
from src.ui.design_tokens import (
    COLOR_THEMES,
    COLOR_THEME_META,
    get_theme_manager,
    make_tabular_font,
    parse_color,
    hairline_width,
)
from src.ui.logo import BrandLogoMark, render_logo_icon
from src.ui.mica import apply_window_backdrop
from src.ui.components import FrostedGlassCard, GlassSwitch, GlassButton, GlassSlider


class _ThemePreviewCard(QWidget):
    """Clickable visual swatch preview card for one of the 3 curated color themes."""

    selected = Signal(str)

    def __init__(self, theme_id: str, title: str, desc: str, parent=None):
        super().__init__(parent)
        self.theme_id = theme_id
        self._title = title
        self._desc = desc
        self._hovered = False
        self.setFixedHeight(102)
        self.setMinimumWidth(148)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"{title} — {desc}")
        get_theme_manager().theme_changed.connect(self._on_tm_changed)

    def _on_tm_changed(self, _p):
        self.update()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.selected.emit(self.theme_id)
            event.accept()

    def paintEvent(self, event):
        tm = get_theme_manager()
        cur_pal = tm.palette
        light_p, dark_p = COLOR_THEMES[self.theme_id]
        sw_pal = dark_p if cur_pal.is_dark else light_p
        is_active = (tm.color_theme == self.theme_id)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        dpr = float(self.devicePixelRatioF())
        r = QRectF(2.0, 2.0, self.width() - 4.0, self.height() - 4.0)

        # Card backdrop
        bg_c = parse_color(cur_pal.bg_control_hover if (is_active or self._hovered) else cur_pal.bg_control)
        b_col = parse_color(cur_pal.accent if is_active else cur_pal.border_control)
        p.setPen(QPen(b_col, 2.0 if is_active else hairline_width(dpr)))
        p.setBrush(bg_c)
        p.drawRoundedRect(r, 16.0, 16.0)

        # Mini palette preview strip (ambient canvas + glass card + accent dot)
        sw = QRectF(r.left() + 10.0, r.top() + 10.0, r.width() - 20.0, 40.0)
        bg_g = QLinearGradient(sw.left(), sw.top(), sw.right(), sw.bottom())
        bg_g.setColorAt(0.0, parse_color(sw_pal.blob_1))
        bg_g.setColorAt(0.5, parse_color(sw_pal.bg_canvas))
        bg_g.setColorAt(1.0, parse_color(sw_pal.blob_3))
        p.setPen(QPen(parse_color(sw_pal.glass_border), hairline_width(dpr)))
        p.setBrush(QBrush(bg_g))
        p.drawRoundedRect(sw, 10.0, 10.0)

        # Mini glass chip inside preview
        chip = QRectF(sw.left() + 8.0, sw.top() + 8.0, sw.width() * 0.56, 24.0)
        p.setPen(Qt.NoPen)
        p.setBrush(parse_color(sw_pal.glass_fill_top))
        p.drawRoundedRect(chip, 7.0, 7.0)

        # Signature accent pill dot inside preview
        acc_g = QLinearGradient(sw.right() - 34.0, sw.top(), sw.right() - 8.0, sw.bottom())
        acc_g.setColorAt(0.0, parse_color(sw_pal.accent_start))
        acc_g.setColorAt(1.0, parse_color(sw_pal.accent_end))
        p.setBrush(QBrush(acc_g))
        p.drawRoundedRect(QRectF(sw.right() - 32.0, sw.top() + 11.0, 22.0, 18.0), 9.0, 9.0)

        # Theme title + active indicator
        p.setPen(parse_color(cur_pal.text_primary))
        p.setFont(make_tabular_font(9, QFont.Bold if is_active else QFont.DemiBold))
        lbl = f"✓ {self._title}" if is_active else self._title
        p.drawText(QRectF(r.left() + 10.0, sw.bottom() + 6.0, r.width() - 20.0, 18.0), Qt.AlignLeft | Qt.AlignVCenter, lbl)

        p.setPen(parse_color(cur_pal.text_muted))
        p.setFont(make_tabular_font(7, QFont.Normal))
        short_d = p.fontMetrics().elidedText(self._desc, Qt.ElideRight, int(r.width() - 20.0))
        p.drawText(QRectF(r.left() + 10.0, sw.bottom() + 23.0, r.width() - 20.0, 16.0), Qt.AlignLeft | Qt.AlignVCenter, short_d)
        p.end()


class SettingsDialog(QDialog):
    open_env_wizard_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Impostazioni & Aspetto — KaioScale")
        tm = get_theme_manager()
        self.setWindowIcon(render_logo_icon("dark" if tm.palette.is_dark else "light", palette=tm.palette))
        self.setMinimumWidth(560)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        # Brand Header
        about_card = FrostedGlassCard(radius=24, elevated=True)
        al = QVBoxLayout(about_card)
        al.setContentsMargins(16, 14, 16, 14)
        al.setSpacing(6)
        al.addWidget(BrandLogoMark(icon_size=38, show_subtitle=True))
        info = QLabel(
            f"<b>Versione v{APP_VERSION}</b>  •  Open Source MIT  •  "
            "Palette, trasparenza Liquid Glass e animazioni si applicano in tempo reale."
        )
        info.setWordWrap(True)
        info.setObjectName("MutedText")
        al.addWidget(info)
        lay.addWidget(about_card)

        # Theme Palette Swatches Card (3 Curated Themes)
        pal_card = FrostedGlassCard(radius=24, elevated=True)
        pl = QVBoxLayout(pal_card)
        pl.setContentsMargins(16, 14, 16, 16)
        pl.setSpacing(10)

        row_mode = QHBoxLayout()
        t_lbl = QLabel("Tema Colore & Polarità")
        t_lbl.setObjectName("SectionTitle")
        row_mode.addWidget(t_lbl)
        row_mode.addStretch()
        self.cmb_theme = QComboBox()
        self.cmb_theme.addItem("Chiaro", "light")
        self.cmb_theme.addItem("Scuro", "dark")
        self.cmb_theme.addItem("Automatico (Windows)", "auto")
        idx = self.cmb_theme.findData(tm.mode)
        if idx >= 0:
            self.cmb_theme.setCurrentIndex(idx)
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_changed)
        row_mode.addWidget(self.cmb_theme)
        pl.addLayout(row_mode)

        sw_row = QHBoxLayout()
        sw_row.setSpacing(10)
        self._preview_cards: list[_ThemePreviewCard] = []
        for tid, title, desc in COLOR_THEME_META:
            pc = _ThemePreviewCard(tid, title, desc)
            pc.selected.connect(tm.set_color_theme)
            self._preview_cards.append(pc)
            sw_row.addWidget(pc, 1)
        pl.addLayout(sw_row)
        lay.addWidget(pal_card)

        # Liquid Glass Controls Card (Trasparenza, Sfocatura, Intensità, Qualità, Ripristina)
        glass_card = FrostedGlassCard(radius=24, elevated=True)
        gl = QVBoxLayout(glass_card)
        gl.setContentsMargins(16, 14, 16, 16)
        gl.setSpacing(8)

        gh = QHBoxLayout()
        gt = QLabel("Liquid Glass & Effetti Visivi")
        gt.setObjectName("SectionTitle")
        self.btn_reset_glass = GlassButton("Ripristina")
        self.btn_reset_glass.setObjectName("GhostBtn")
        self.btn_reset_glass.clicked.connect(self._on_reset_glass)
        gh.addWidget(gt)
        gh.addStretch()
        gh.addWidget(self.btn_reset_glass)
        gl.addLayout(gh)

        self.sld_trans = self._make_slider_row(gl, "Trasparenza", 0, 100, tm.transparency, "%")
        self.sld_desktop_blur = self._make_slider_row(gl, "Sfocatura desktop", 0, 100, tm.desktop_blur, "%")
        self.sld_blur = self.sld_desktop_blur
        self.sld_tint = self._make_slider_row(gl, "Tinta vetro", 0, 100, tm.glass_tint, "%")
        self.sld_fx = self._make_slider_row(gl, "Intensità effetti & riflessi", 0, 100, tm.fx_intensity, "%")

        self.sld_trans.valueChanged.connect(lambda v: tm.set_transparency(v, persist=True))
        self.sld_desktop_blur.valueChanged.connect(lambda v: tm.set_desktop_blur(v, persist=True))
        self.sld_tint.valueChanged.connect(lambda v: tm.set_glass_tint(v, persist=True))
        self.sld_fx.valueChanged.connect(lambda v: tm.set_fx_intensity(v, persist=True))

        self.lbl_os_notice = QLabel("")
        self.lbl_os_notice.setObjectName("MutedText")
        self.lbl_os_notice.setWordWrap(True)
        gl.addWidget(self.lbl_os_notice)

        q_row = QHBoxLayout()
        ql = QLabel("Qualità grafica")
        ql.setObjectName("MutedText")
        self.cmb_quality = QComboBox()
        self.cmb_quality.addItem("Automatica (60 fps adattiva)", "auto")
        self.cmb_quality.addItem("Alta (rifrazione + grana + luce)", "high")
        self.cmb_quality.addItem("Media (bilanciata)", "medium")
        self.cmb_quality.addItem("Bassa (massima reattività)", "low")
        qi = self.cmb_quality.findData(tm.quality)
        if qi >= 0:
            self.cmb_quality.setCurrentIndex(qi)
        self.cmb_quality.currentIndexChanged.connect(lambda: tm.set_quality(self.cmb_quality.currentData()))
        q_row.addWidget(ql)
        q_row.addStretch()
        q_row.addWidget(self.cmb_quality)
        gl.addLayout(q_row)

        self.sw_motion = GlassSwitch("Riduci movimento (disattiva animazioni e parallasse)")
        self.sw_motion.setChecked(tm.reduce_motion)
        self.sw_motion.toggled.connect(tm.set_reduce_motion)
        gl.addWidget(self.sw_motion)
        lay.addWidget(glass_card)

        btn_row = QHBoxLayout()
        btn_cfd = GlassButton("Ambiente CFD OpenFOAM…")
        btn_cfd.clicked.connect(self._open_cfd)
        btn_close = GlassButton("Fine")
        btn_close.setObjectName("PrimaryBtn")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_cfd)
        btn_row.addStretch()
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)

        apply_window_backdrop(self, is_dark=tm.palette.is_dark, transient=True)
        tm.theme_changed.connect(self._on_live_theme)
        tm.glass_changed.connect(self._sync_glass_controls)
        tm.glass_changed.connect(self._on_live_glass)

    def _disconnect_theme_signals(self):
        tm = get_theme_manager()
        for sig, slot in (
            (tm.theme_changed, self._on_live_theme),
            (tm.glass_changed, self._sync_glass_controls),
            (tm.glass_changed, self._on_live_glass),
        ):
            try:
                sig.disconnect(slot)
            except Exception:
                pass

    def done(self, result):
        self._disconnect_theme_signals()
        super().done(result)

    def closeEvent(self, event):
        self._disconnect_theme_signals()
        super().closeEvent(event)

    def _on_live_glass(self):
        if self.isVisible():
            apply_window_backdrop(self, is_dark=get_theme_manager().palette.is_dark, transient=True)
            self.update()

    def _make_slider_row(self, parent_lay, label: str, lo: int, hi: int, val: int, unit: str) -> GlassSlider:
        row = QHBoxLayout()
        row.setSpacing(12)
        lb = QLabel(label)
        lb.setObjectName("MutedText")
        lb.setMinimumWidth(168)
        sld = GlassSlider(Qt.Horizontal, unit=unit)
        sld.setRange(lo, hi)
        sld.setValue(val)
        val_lbl = QLabel(f"{val}{unit}")
        val_lbl.setFont(make_tabular_font(9, QFont.DemiBold))
        val_lbl.setMinimumWidth(42)
        val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        sld.valueChanged.connect(lambda v, l=val_lbl, u=unit: l.setText(f"{v}{u}"))
        row.addWidget(lb)
        row.addWidget(sld, 1)
        row.addWidget(val_lbl)
        parent_lay.addLayout(row)
        return sld

    def _sync_glass_controls(self):
        tm = get_theme_manager()
        for sld, v in (
            (self.sld_trans, tm.transparency),
            (self.sld_desktop_blur, tm.desktop_blur),
            (self.sld_tint, tm.glass_tint),
            (self.sld_fx, tm.fx_intensity),
        ):
            if sld.value() != v:
                sld.blockSignals(True)
                sld.setValue(v)
                sld.blockSignals(False)
        if tm.is_forced_opaque:
            self.lbl_os_notice.setText("● Vetro opaco automatico attivo (Trasparenza disattivata o Alto Contrasto attivo in Windows).")
            self.lbl_os_notice.show()
        else:
            self.lbl_os_notice.hide()
        qi = self.cmb_quality.findData(tm.quality)
        if qi >= 0 and self.cmb_quality.currentIndex() != qi:
            self.cmb_quality.blockSignals(True)
            self.cmb_quality.setCurrentIndex(qi)
            self.cmb_quality.blockSignals(False)

    def _on_reset_glass(self):
        get_theme_manager().reset_glass_defaults()

    def _on_live_theme(self, pal):
        apply_window_backdrop(self, is_dark=pal.is_dark, transient=True)
        self.setWindowIcon(render_logo_icon("dark" if pal.is_dark else "light", palette=pal))

    def _on_theme_changed(self):
        mode = self.cmb_theme.currentData()
        get_theme_manager().set_mode(mode)

    def _open_cfd(self):
        self.accept()
        self.open_env_wizard_requested.emit()
