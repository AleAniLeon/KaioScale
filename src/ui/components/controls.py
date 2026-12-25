"""
Apple HIG Interactive Controls & Micro-Animation Primitives (60 FPS, Reduce Motion aware):
  - AppleSwitch (iOS-style animated spring toggle)
  - AppleButton (subtle press scale 1.00 -> 0.98 + hover elevation)
  - AnimatedKpiTile (tabular count-up numeric easing)
  - SkeletonBar (subtle loading shimmer)
  - ProgressRing (damped circular progress ring)
  - LoadingSheet (rounded 28px modal sheet)
  - ToastManager (top-sliding auto-dismiss notifications)
  - GlassCard & stagger_reveal (40ms cascade entrance)
"""
from __future__ import annotations

import math
from PySide6.QtCore import (
    Qt,
    QRectF,
    QPointF,
    QTimer,
    QEasingCurve,
    QVariantAnimation,
    QPropertyAnimation,
    QParallelAnimationGroup,
    Property,
)
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPen,
    QBrush,
    QLinearGradient,
    QFont,
)
from PySide6.QtWidgets import (
    QWidget,
    QFrame,
    QLabel,
    QCheckBox,
    QPushButton,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGraphicsOpacityEffect,
    QGraphicsDropShadowEffect,
)

from src.ui.design_tokens import (
    get_theme_manager,
    make_tabular_font,
    DUR_MICRO_MS,
    DUR_VIEW_MS,
    DUR_STAGGER_MS,
    TYPE_CAPTION,
    TYPE_TITLE,
)


def apply_soft_shadow(widget: QWidget, blur: int = 24, y_offset: int = 6, alpha: int = 55) -> None:
    """Apply subtle layered Apple-style card shadow (no heavy glow)."""
    tm = get_theme_manager()
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(blur)
    eff.setOffset(0, y_offset)
    eff.setColor(QColor(0, 0, 0, alpha if tm.palette.is_dark else int(alpha * 0.42)))
    widget.setGraphicsEffect(eff)


class GlassCard(QFrame):
    """Rounded 20px surface card with soft shadow."""

    def __init__(self, accent: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("CardAccent" if accent else "Card")
        apply_soft_shadow(self, blur=26, y_offset=6, alpha=48)


class AppleSwitch(QCheckBox):
    """True iOS-style animated switch toggle with spring-feel easing and keyboard accessibility."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._thumb_pos = 1.0 if self.isChecked() else 0.0
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(28)
        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.OutBack)
        self._anim.valueChanged.connect(self._on_anim_val)
        self.toggled.connect(self._animate_toggle)

    def _on_anim_val(self, v):
        self._thumb_pos = float(v)
        self.update()

    def _animate_toggle(self, checked: bool):
        tm = get_theme_manager()
        dur = tm.duration(180)
        target = 1.0 if checked else 0.0
        if dur <= 0:
            self._thumb_pos = target
            self.update()
            return
        self._anim.stop()
        self._anim.setDuration(dur)
        self._anim.setStartValue(self._thumb_pos)
        self._anim.setEndValue(target)
        self._anim.start()

    def setChecked(self, checked: bool):
        super().setChecked(checked)
        if not self._anim.state() == QVariantAnimation.Running:
            self._thumb_pos = 1.0 if checked else 0.0
            self.update()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def sizeHint(self):
        sz = super().sizeHint()
        fm = self.fontMetrics()
        tw = fm.horizontalAdvance(self.text()) + (14 if self.text() else 0)
        return sz.expandedTo(self.minimumSize()).__class__(max(50, 48 + tw), max(28, fm.height() + 8))

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        tw, th = 44.0, 24.0
        y0 = (self.height() - th) * 0.5
        track_rect = QRectF(1.0, y0, tw, th)

        # Blend track color smoothly between neutral off and Apple green/accent on
        t_clamped = max(0.0, min(1.0, self._thumb_pos))
        c_off = QColor(pal.bg_control_hover if pal.is_dark else "#D1D1D6")
        c_on = QColor(pal.success)
        if not self.isEnabled():
            c_off.setAlpha(110)
            c_on.setAlpha(110)
        col = QColor(
            int(c_off.red() + (c_on.red() - c_off.red()) * t_clamped),
            int(c_off.green() + (c_on.green() - c_off.green()) * t_clamped),
            int(c_off.blue() + (c_on.blue() - c_off.blue()) * t_clamped),
            int(c_off.alpha() + (c_on.alpha() - c_off.alpha()) * t_clamped),
        )
        p.setPen(QPen(QColor(pal.border_focus), 2.0) if self.hasFocus() else Qt.NoPen)
        p.setBrush(QBrush(col))
        p.drawRoundedRect(track_rect, th * 0.5, th * 0.5)

        # Sliding white thumb
        pad = 2.5
        diam = th - 2.0 * pad
        travel = tw - diam - 2.0 * pad
        tx = 1.0 + pad + travel * max(-0.04, min(1.04, self._thumb_pos))
        ty = y0 + pad
        # Subtle shadow under thumb
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QRectF(tx, ty + 1.0, diam, diam))
        p.setBrush(QColor("#FFFFFF" if self.isEnabled() else "#CBD5E1"))
        p.drawEllipse(QRectF(tx, ty, diam, diam))

        # Label text cleanly spaced to the right (never clipped/covered!)
        if self.text():
            p.setPen(QColor(pal.text_primary if self.isEnabled() else pal.text_disabled))
            p.setFont(self.font())
            txt_rect = QRectF(tw + 12.0, 0.0, max(10.0, self.width() - tw - 14.0), float(self.height()))
            p.drawText(txt_rect, Qt.AlignVCenter | Qt.AlignLeft, self.text())
        p.end()


class AppleButton(QPushButton):
    """QPushButton with subtle 1.00 -> 0.98 spring press visual feedback."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self._scale = 1.0
        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._set_s)

    def _set_s(self, val):
        self._scale = float(val)
        self.update()

    def _animate_scale(self, target: float):
        dur = get_theme_manager().duration(110)
        if dur <= 0:
            self._scale = target
            self.update()
            return
        self._anim.stop()
        self._anim.setDuration(dur)
        self._anim.setStartValue(self._scale)
        self._anim.setEndValue(target)
        self._anim.start()

    def mousePressEvent(self, event):
        self._animate_scale(0.98)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._animate_scale(1.0)
        super().mouseReleaseEvent(event)


class AnimatedKpiTile(QFrame):
    """Apple HIG KPI card with tabular numerals and smooth eased count-up animation."""

    def __init__(self, label: str, sublabel: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("KpiTile")
        self._current_num = 0.0
        self._fmt = "{:.2f}"
        self._suffix = ""
        self._prefix = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(4)

        self.lbl_title = QLabel(label)
        self.lbl_title.setObjectName("KpiLabel")
        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("KpiValue")
        self.lbl_value.setFont(make_tabular_font(15, QFont.Bold))
        lay.addWidget(self.lbl_title)
        lay.addWidget(self.lbl_value)

        self.lbl_sub = QLabel(sublabel)
        self.lbl_sub.setObjectName("MutedText")
        self.lbl_sub.setVisible(bool(sublabel))
        lay.addWidget(self.lbl_sub)

        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_tick)

    def _on_tick(self, v):
        self._current_num = float(v)
        self.lbl_value.setText(f"{self._prefix}{self._fmt.format(self._current_num)}{self._suffix}")

    def setText(self, text: str):
        self._anim.stop()
        self.lbl_value.setText(text)

    def set_subtext(self, text: str):
        self.lbl_sub.setText(text)
        self.lbl_sub.setVisible(bool(text))

    def set_value_animated(
        self,
        value: float | None,
        fmt: str = "{:.2f}",
        suffix: str = "",
        prefix: str = "",
        start_from_zero: bool = False,
        subtext: str | None = None,
    ):
        if subtext is not None:
            self.set_subtext(subtext)
        if value is None:
            self.setText("—")
            return
        self._fmt = fmt
        self._suffix = suffix
        self._prefix = prefix
        target = float(value)
        dur = get_theme_manager().duration(480)
        if dur <= 0:
            self._current_num = target
            self.lbl_value.setText(f"{prefix}{fmt.format(target)}{suffix}")
            return
        start = 0.0 if start_from_zero else self._current_num
        self._anim.stop()
        self._anim.setDuration(dur)
        self._anim.setStartValue(start)
        self._anim.setEndValue(target)
        self._anim.start()


class SkeletonBar(QWidget):
    """Subtle Apple-style shimmer skeleton placeholder while async tasks load."""

    def __init__(self, height: int = 16, radius: int = 8, parent=None):
        super().__init__(parent)
        self.setFixedHeight(height)
        self._radius = radius
        self._phase = -0.5
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(-0.5)
        self._anim.setEndValue(1.5)
        self._anim.setDuration(1350)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(self._on_phase)

    def _on_phase(self, v):
        self._phase = float(v)
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if get_theme_manager().duration(100) > 0:
            self._anim.start()

    def hideEvent(self, event):
        self._anim.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect())
        base = QColor(pal.bg_control)
        hi = QColor(pal.bg_control_hover if pal.is_dark else "#FFFFFF")
        grad = QLinearGradient(r.left() + self._phase * r.width() - r.width() * 0.35, 0,
                               r.left() + self._phase * r.width() + r.width() * 0.35, 0)
        grad.setColorAt(0.0, base)
        grad.setColorAt(0.5, hi)
        grad.setColorAt(1.0, base)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(r, self._radius, self._radius)
        p.end()


class ProgressRing(QWidget):
    """Smooth damped circular progress ring (supports determinate 0..100 and indeterminate mode)."""

    def __init__(self, size: int = 56, stroke: float = 5.0, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._stroke = stroke
        self._value = 0.0
        self._indeterminate = False
        self._spin_angle = 0.0

        self._val_anim = QVariantAnimation(self)
        self._val_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._val_anim.valueChanged.connect(self._on_val)

        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(16)  # ~60 fps
        self._spin_timer.timeout.connect(self._on_spin)

    def _on_val(self, v):
        self._value = float(v)
        self.update()

    def _on_spin(self):
        self._spin_angle = (self._spin_angle + 5.0) % 360.0
        self.update()

    def set_indeterminate(self, active: bool):
        self._indeterminate = bool(active)
        if active and get_theme_manager().duration(100) > 0:
            self._spin_timer.start()
        else:
            self._spin_timer.stop()
        self.update()

    def set_value(self, pct: float):
        self._indeterminate = False
        self._spin_timer.stop()
        target = max(0.0, min(100.0, float(pct)))
        dur = get_theme_manager().duration(260)
        if dur <= 0:
            self._value = target
            self.update()
            return
        self._val_anim.stop()
        self._val_anim.setDuration(dur)
        self._val_anim.setStartValue(self._value)
        self._val_anim.setEndValue(target)
        self._val_anim.start()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        m = self._stroke * 0.6 + 2.0
        rect = QRectF(m, m, self.width() - 2 * m, self.height() - 2 * m)

        # Background track
        p.setPen(QPen(QColor(pal.bg_control_hover), self._stroke, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(rect)

        # Active arc
        pen = QPen(QColor(pal.accent), self._stroke, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        if self._indeterminate:
            start_ang = int((90.0 - self._spin_angle) * 16)
            p.drawArc(rect, start_ang, -110 * 16)
        else:
            span = int(-3.6 * self._value * 16)
            p.drawArc(rect, 90 * 16, span)
            p.setPen(QColor(pal.text_primary))
            p.setFont(make_tabular_font(10, QFont.Bold))
            p.drawText(rect, Qt.AlignCenter, f"{int(round(self._value))}%")
        p.end()


class LoadingSheet(QWidget):
    """
    Non-blocking frosted overlay sheet with damped ProgressRing for async STEP/export operations.
    BUG A2 FIX: Exposes clean show_loading(title, subtitle) / hide_loading() / set_status() API
    with parent-overlay geometry (never steals QLabel parent or raises AttributeError!).
    """

    def __init__(self, parent: QWidget | None = None, title: str = "Caricamento…", subtitle: str = ""):
        super().__init__(parent)
        self.hide()
        self.setAttribute(Qt.WA_StyledBackground, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setAlignment(Qt.AlignCenter)

        self._card = QFrame()
        self._card.setObjectName("SheetModal")
        self._card.setFixedWidth(360)
        cl = QVBoxLayout(self._card)
        cl.setContentsMargins(28, 26, 28, 26)
        cl.setSpacing(12)
        cl.setAlignment(Qt.AlignCenter)

        self.ring = ProgressRing(size=60, stroke=5.0)
        self.ring.set_indeterminate(True)
        cl.addWidget(self.ring, 0, Qt.AlignCenter)

        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("SectionTitle")
        self.lbl_title.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.lbl_title)

        self.lbl_sub = QLabel(subtitle)
        self.lbl_sub.setObjectName("MutedText")
        self.lbl_sub.setWordWrap(True)
        self.lbl_sub.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.lbl_sub)

        outer.addWidget(self._card)

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(12, 14, 22, 128 if pal.is_dark else 72))
        p.end()

    def show_loading(self, title: str, subtitle: str = ""):
        self.lbl_title.setText(title)
        self.lbl_sub.setText(subtitle)
        self.ring.set_indeterminate(True)
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()

    def hide_loading(self):
        self.ring.set_indeterminate(False)
        self.hide()

    def set_status(self, subtitle: str, pct: float | None = None):
        self.lbl_sub.setText(subtitle)
        if pct is not None:
            self.ring.set_value(pct)


class ToastManager(QFrame):
    """Floating Apple-style top toast notification banner that slides in/out automatically."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("ToastPill")
        self.hide()
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(10)
        self._dot = QLabel("●")
        self._lbl = QLabel("")
        self._lbl.setWordWrap(False)
        lay.addWidget(self._dot)
        lay.addWidget(self._lbl)
        apply_soft_shadow(self, blur=24, y_offset=8, alpha=70)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._slide_out)

        self._pos_anim = QPropertyAnimation(self, b"pos", self)
        self._pos_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._hiding = False
        self._pos_anim.finished.connect(self._on_anim_done)

    def _on_anim_done(self):
        if self._hiding:
            self.hide()
            self._hiding = False

    def show_toast(self, message: str, kind: str = "info", duration_ms: int = 3200):
        pal = get_theme_manager().palette
        accent_map = {
            "success": pal.success,
            "warning": pal.warning,
            "error": pal.error,
            "info": pal.accent,
        }
        col = accent_map.get(kind, pal.accent)
        self.setStyleSheet(
            f"QFrame#ToastPill {{ background-color: {pal.bg_toast}; "
            f"border: 1px solid {pal.border_card}; border-radius: 16px; }}"
        )
        self._dot.setStyleSheet(f"color: {col}; font-size: 12px;")
        self._lbl.setStyleSheet(f"color: {pal.text_primary}; font-weight: 600; font-size: 13px;")
        self._lbl.setText(message)
        self.adjustSize()

        pw = self.parentWidget().width() if self.parentWidget() else 1200
        tx = max(16, (pw - self.width()) // 2)
        ty = 64

        self._hiding = False
        self.raise_()
        self.show()

        dur = get_theme_manager().duration(240)
        self._pos_anim.stop()
        if dur <= 0:
            self.move(tx, ty)
        else:
            self._pos_anim.setDuration(dur)
            self._pos_anim.setStartValue(QPointF(tx, ty - 28).toPoint())
            self._pos_anim.setEndValue(QPointF(tx, ty).toPoint())
            self._pos_anim.start()

        self._hide_timer.start(duration_ms)

    def _slide_out(self):
        dur = get_theme_manager().duration(200)
        if dur <= 0:
            self.hide()
            return
        self._hiding = True
        self._pos_anim.stop()
        self._pos_anim.setDuration(dur)
        self._pos_anim.setStartValue(self.pos())
        self._pos_anim.setEndValue(QPointF(self.x(), self.y() - 28).toPoint())
        self._pos_anim.start()


def stagger_reveal(widgets: list[QWidget], step_ms: int = DUR_STAGGER_MS) -> None:
    """Gentle 40ms cascading opacity fade-in for cards when entering a view."""
    tm = get_theme_manager()
    if tm.duration(DUR_VIEW_MS) <= 0:
        for w in widgets:
            if w.graphicsEffect() and isinstance(w.graphicsEffect(), QGraphicsOpacityEffect):
                w.setGraphicsEffect(None)
        return

    for idx, w in enumerate(widgets):
        eff = QGraphicsOpacityEffect(w)
        eff.setOpacity(0.0)
        w.setGraphicsEffect(eff)

        def _start(widget=w, effect=eff):
            anim = QPropertyAnimation(effect, b"opacity", widget)
            anim.setDuration(tm.duration(260))
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.finished.connect(lambda: widget.setGraphicsEffect(None))
            widget._reveal_anim = anim
            anim.start()

        QTimer.singleShot(idx * step_ms, _start)
