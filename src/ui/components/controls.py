"""
KaioScale v3 Frosted Glass Interactive Controls & 60 FPS Micro-Animation Primitives:
  - IconBadge (36px floating white circular icon badge from reference cards)
  - GlassButton / AppleButton (2px hover lift, 0.97 press scale, cursor sheen, gradient/glass/icon)
  - GlassSwitch / AppleSwitch (Indigo/White spring toggle matching reference Swing/Auto switches)
  - GlassSlider (slim gradient track, expanding white knob + floating value pill bubble)
  - PillSegmentedControl (sliding pill — Orange->Yellow gradient or White elevated)
  - ArcGaugeWidget (thick rounded circular ring gauge with Orange->Yellow or Indigo arc)
  - PillBarChart (rounded vertical pill bars with floating callout bubble like Total Consumption)
  - AnimatedKpiTile (frosted card with large tabular count-up & morphing)
  - AutoFadeScrollArea (slim 6px scrollbar that fades in only during scroll/hover)
  - ProgressRing (gradient orange->yellow damped ring), SkeletonBar, LoadingSheet, ToastManager
"""
from __future__ import annotations

import math
from PySide6.QtCore import (
    Qt,
    QRectF,
    QPointF,
    QSize,
    QTimer,
    Signal,
    QEasingCurve,
    QVariantAnimation,
    QPropertyAnimation,
    QParallelAnimationGroup,
)
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QBrush,
    QLinearGradient,
    QRadialGradient,
    QFont,
    QFontMetricsF,
    QPixmap,
)
from PySide6.QtWidgets import (
    QWidget,
    QFrame,
    QLabel,
    QCheckBox,
    QPushButton,
    QSlider,
    QScrollArea,
    QVBoxLayout,
    QHBoxLayout,
    QGraphicsOpacityEffect,
)

from src.ui.design_tokens import (
    get_theme_manager,
    make_tabular_font,
    parse_color,
    DUR_VIEW_MS,
    DUR_STAGGER_MS,
    RADIUS_CARD,
    hairline_width,
    snap_hairline_rect,
    optical_baseline_y,
)
from src.ui.glass_engine import FrostedGlassCard
from src.ui.components.icons import svg_pixmap, svg_icon


# Backward-compatible alias: every GlassCard is now a true 60fps FrostedGlassCard!
GlassCard = FrostedGlassCard


def apply_soft_shadow(widget: QWidget, blur: int = 24, y_offset: int = 6, alpha: int = 55) -> None:
    """No-op compatibility stub: v3 GlassEngine paints dual-layer shadows directly in QPainter (60fps, OpenGL-safe!)."""
    return


class IconBadge(QWidget):
    """Floating circular white/glass icon badge with exact geometric optical centering."""

    def __init__(self, icon_name: str, accent_role: str = "accent", size: int = 36, parent=None):
        super().__init__(parent)
        self._icon_name = icon_name
        self._accent_role = accent_role
        self.setFixedSize(size + 6, size + 6)
        self._d = float(size)
        get_theme_manager().theme_changed.connect(self._on_theme_update)

    def _on_theme_update(self, _p=None):
        self.update()

    def set_icon(self, icon_name: str, accent_role: str | None = None):
        self._icon_name = icon_name
        if accent_role is not None:
            self._accent_role = accent_role
        self.update()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        dpr = float(self.devicePixelRatioF())
        cx = self.width() * 0.5
        cy = self.height() * 0.5
        r = self._d * 0.5
        rect = QRectF(cx - r, cy - r, self._d, self._d)

        # Soft elevation shadow (stays completely inside reserved 3px border -> zero clipping)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(40, 48, 84, 22 if not pal.is_dark else 70))
        p.drawEllipse(rect.translated(0.0, 2.0))

        # Crisp device-pixel hairline badge disk
        p.setPen(QPen(parse_color(pal.glass_border), hairline_width(dpr)))
        p.setBrush(QColor("#FFFFFF") if not pal.is_dark else QColor("#2B304A"))
        p.drawEllipse(rect)

        col_map = {
            "accent": pal.accent,
            "indigo": pal.indigo,
            "success": pal.success,
            "warning": pal.warning,
            "error": pal.error,
            "cyan": pal.cyan,
            "primary": pal.text_primary,
        }
        col = col_map.get(self._accent_role, pal.accent)
        ic_sz = max(12, int(round(self._d * 0.52)))
        pm = svg_pixmap(self._icon_name, col, ic_sz)
        lw = pm.width() / pm.devicePixelRatio()
        lh = pm.height() / pm.devicePixelRatio()
        p.drawPixmap(QPointF(cx - lw * 0.5, cy - lh * 0.5), pm)
        p.end()


class GlassSwitch(QCheckBox):
    """
    Reference Smart-Home Spring Switch:
      - OFF: soft frosted gray pill track + pure-white floating knob
      - ON: crisp elevated white pill track + vivid Indigo (#5B54E8) circular knob
      - Spring-animated (OutBack) at 60 fps!
    """

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._thumb_pos = 1.0 if self.isChecked() else 0.0
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(30)
        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.OutBack)
        self._anim.valueChanged.connect(self._on_anim_val)
        self.toggled.connect(self._animate_toggle)

    def _on_anim_val(self, v):
        self._thumb_pos = float(v)
        self.update()

    def _animate_toggle(self, checked: bool):
        dur = get_theme_manager().duration(200)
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
        if self._anim.state() != QVariantAnimation.Running:
            self._thumb_pos = 1.0 if checked else 0.0
            self.update()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def sizeHint(self):
        fm = self.fontMetrics()
        tw = fm.horizontalAdvance(self.text()) + (14 if self.text() else 0)
        return QSize(max(52, 50 + tw), max(30, fm.height() + 10))

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        tw, th = 46.0, 26.0
        y0 = (self.height() - th) * 0.5
        track = QRectF(1.0, y0, tw, th)
        t = max(0.0, min(1.0, self._thumb_pos))

        # Track blends from soft mist-gray (OFF) to crisp white / elevated indigo-tinted glass (ON)
        c_off = QColor("#CFD5DE") if not pal.is_dark else QColor("#2D324A")
        c_on = QColor("#FFFFFF") if not pal.is_dark else QColor("#3B4163")
        track_col = QColor(
            int(c_off.red() + (c_on.red() - c_off.red()) * t),
            int(c_off.green() + (c_on.green() - c_off.green()) * t),
            int(c_off.blue() + (c_on.blue() - c_off.blue()) * t),
            240 if self.isEnabled() else 120,
        )
        # Soft drop shadow under track
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(40, 48, 84, 22 if not pal.is_dark else 55))
        p.drawRoundedRect(track.translated(0, 1.5), th * 0.5, th * 0.5)

        p.setPen(QPen(parse_color(pal.glass_border), 1.0))
        p.setBrush(track_col)
        p.drawRoundedRect(track, th * 0.5, th * 0.5)

        # Knob blends from pure white (OFF) to vivid Indigo (ON) — exact match to reference "Swing" toggle!
        kd = th - 6.0
        kx = 4.0 + self._thumb_pos * (tw - kd - 8.0)
        ky = y0 + 3.0
        knob_rect = QRectF(kx, ky, kd, kd)

        c_k_off = QColor("#FFFFFF")
        c_k_on = parse_color(pal.indigo)
        kcol = QColor(
            int(c_k_off.red() + (c_k_on.red() - c_k_off.red()) * t),
            int(c_k_off.green() + (c_k_on.green() - c_k_off.green()) * t),
            int(c_k_off.blue() + (c_k_on.blue() - c_k_off.blue()) * t),
            255 if self.isEnabled() else 140,
        )
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c_k_on.red(), c_k_on.green(), c_k_on.blue(), int(60 * t) + 22))
        p.drawEllipse(knob_rect.translated(0, 1.5))
        p.setBrush(kcol)
        p.drawEllipse(knob_rect)

        if self.text():
            p.setPen(parse_color(pal.text_primary if self.isEnabled() else pal.text_disabled))
            p.setFont(self.font())
            fm = QFontMetricsF(self.font())
            txt_rect = QRectF(tw + 11.0, 0.0, max(10.0, self.width() - tw - 12.0), float(self.height()))
            raw = self.text()
            elided = fm.elidedText(raw, Qt.ElideRight, txt_rect.width())
            if elided != raw and not self.toolTip():
                self.setToolTip(raw)
            by = optical_baseline_y(txt_rect, fm, elided)
            p.drawText(QPointF(txt_rect.left(), by), elided)
        p.end()


AppleSwitch = GlassSwitch


class GlassButton(QPushButton):
    """
    Gel Pill Glass Button with:
      - Smooth hover elevation lift + cursor-tracking rim glow
      - Gel press compression (0.96) + soft spring bounce release (OutBack)
      - Radial light-wave ripple emanating from exact click point
    """

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self._scale = 1.0
        self._lift = 0.0
        self._hover_pos: QPointF | None = None
        self._ripple_pos: QPointF | None = None
        self._ripple_t = 0.0

        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.OutBack)
        self._anim.valueChanged.connect(self._on_scale)

        self._lift_anim = QVariantAnimation(self)
        self._lift_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._lift_anim.valueChanged.connect(self._on_lift)

        self._ripple_anim = QVariantAnimation(self)
        self._ripple_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._ripple_anim.valueChanged.connect(self._on_ripple)

    def _on_scale(self, v):
        self._scale = float(v)
        self.update()

    def _on_lift(self, v):
        self._lift = float(v)
        self.update()

    def _on_ripple(self, v):
        self._ripple_t = float(v)
        self.update()

    def _animate_scale(self, target: float, spring: bool = False):
        dur = get_theme_manager().duration(180 if spring else 105)
        if dur <= 0:
            self._scale = target
            self.update()
            return
        self._anim.stop()
        self._anim.setEasingCurve(QEasingCurve.OutBack if spring else QEasingCurve.OutCubic)
        self._anim.setDuration(dur)
        self._anim.setStartValue(self._scale)
        self._anim.setEndValue(target)
        self._anim.start()

    def _animate_lift(self, target: float):
        dur = get_theme_manager().duration(150)
        if dur <= 0:
            self._lift = target
            self.update()
            return
        self._lift_anim.stop()
        self._lift_anim.setDuration(dur)
        self._lift_anim.setStartValue(self._lift)
        self._lift_anim.setEndValue(target)
        self._lift_anim.start()

    def enterEvent(self, event):
        if self.isEnabled() and not get_theme_manager().reduce_motion:
            self._animate_lift(-1.5)
        super().enterEvent(event)

    def mouseMoveEvent(self, event):
        self._hover_pos = event.position()
        if not get_theme_manager().reduce_motion:
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover_pos = None
        self._animate_lift(0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled():
            self._animate_scale(0.96, spring=False)
            dur = get_theme_manager().duration(420)
            if dur > 0 and get_theme_manager().effective_quality != "low":
                self._ripple_pos = event.position()
                self._ripple_anim.stop()
                self._ripple_anim.setDuration(dur)
                self._ripple_anim.setStartValue(0.0)
                self._ripple_anim.setEndValue(1.0)
                self._ripple_anim.start()
        super().mousePressEvent(event)

    def _content_metrics(self) -> tuple[float, float, float, float]:
        """Return (h_pad, ic_sz, gap, text_advance) used identically by sizeHint() and paintEvent()."""
        fm = QFontMetricsF(self.font())
        raw_txt = self.text().replace("&&", "&")
        has_icon = not self.icon().isNull()
        h_ref = max(28.0, float(self.height() or 36.0) - 5.0)
        ic_sz = 15.0 if raw_txt else min(18.0, h_ref * 0.50)
        gap = 7.0 if (has_icon and raw_txt) else 0.0
        h_pad = 9.0 if (self.objectName() == "GhostBtn" and raw_txt) else (12.0 if raw_txt else 4.0)
        adv = fm.horizontalAdvance(raw_txt) if raw_txt else 0.0
        return h_pad, ic_sz, gap, adv

    def sizeHint(self) -> QSize:
        if not self.text():
            return super().sizeHint()
        h_pad, ic_sz, gap, adv = self._content_metrics()
        has_icon = not self.icon().isNull()
        w = int(math.ceil(2.0 + 2.0 * h_pad + (ic_sz + gap if has_icon else 0.0) + adv + 6.0))
        h = max(34, QFontMetricsF(self.font()).height() + 16)
        return QSize(w, h)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def mouseReleaseEvent(self, event):
        self._animate_scale(1.0, spring=True)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        obj = self.objectName()
        # Paint crisp native full-pill buttons directly so gradients & border-radius NEVER clip in Windows Qt style!
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        w, h = float(self.width()), float(self.height())
        cx, cy = w * 0.5, h * 0.5
        if abs(self._scale - 1.0) > 0.002 or abs(self._lift) > 0.05:
            p.translate(cx, cy + self._lift)
            p.scale(self._scale, self._scale)
            p.translate(-cx, -cy)

        dpr = float(self.devicePixelRatioF())
        hl_w = hairline_width(dpr)
        rect = QRectF(1.0, 2.5, w - 2.0, h - 5.0)
        hl_rect = snap_hairline_rect(rect, dpr)
        rad = rect.height() * 0.5
        hovered = self.underMouse() and self.isEnabled()
        pressed = self.isDown() and self.isEnabled()

        if obj in ("PrimaryBtn", "SuccessBtn"):
            if not self.isEnabled():
                p.setPen(Qt.NoPen)
                p.setBrush(parse_color(pal.bg_control_disabled))
                p.drawRoundedRect(rect, rad, rad)
                fg = parse_color(pal.text_disabled)
            else:
                sh_col = parse_color(pal.accent)
                sh_col.setAlpha(62 if hovered else 38)
                p.setPen(Qt.NoPen)
                p.setBrush(sh_col)
                p.drawRoundedRect(rect.translated(0, 2.0 if hovered else 1.5), rad, rad)
                grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
                c0 = parse_color(pal.accent_pressed if pressed else (pal.accent_hover if hovered else pal.accent_start))
                c1 = parse_color(pal.accent_end)
                grad.setColorAt(0.0, c0)
                grad.setColorAt(1.0, c1)
                p.setPen(QPen(QColor(255, 255, 255, 78), hl_w))
                p.setBrush(QBrush(grad))
                p.drawRoundedRect(hl_rect, rad, rad)
                fg = parse_color(pal.text_on_accent)
        elif obj == "IndigoBtn":
            sh_col = parse_color(pal.indigo)
            sh_col.setAlpha(54 if hovered else 32)
            p.setPen(Qt.NoPen)
            p.setBrush(sh_col)
            p.drawRoundedRect(rect.translated(0, 2.0), rad, rad)
            grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
            grad.setColorAt(0.0, parse_color(pal.indigo))
            grad.setColorAt(1.0, parse_color(pal.indigo_end))
            p.setPen(QPen(QColor(255, 255, 255, 65), hl_w))
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(hl_rect, rad, rad)
            fg = parse_color(pal.text_on_accent)
        elif obj == "DangerBtn":
            bg = parse_color(pal.error if hovered else pal.error_soft)
            p.setPen(QPen(parse_color(pal.error), hl_w))
            p.setBrush(bg)
            p.drawRoundedRect(hl_rect, rad, rad)
            fg = QColor("#FFFFFF") if hovered else parse_color(pal.error)
        elif obj == "GhostBtn":
            if hovered:
                p.setPen(QPen(parse_color(pal.glass_border), hl_w))
                p.setBrush(parse_color(pal.bg_control))
                p.drawRoundedRect(hl_rect, rad, rad)
            fg = parse_color(pal.text_primary if hovered else pal.text_secondary)
        else:
            if self.isEnabled():
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(40, 48, 84, (22 if hovered else 12) if not pal.is_dark else 52))
                p.drawRoundedRect(rect.translated(0, 1.5), rad, rad)
            bg = parse_color(pal.bg_control_hover if hovered else (pal.bg_control if self.isEnabled() else pal.bg_control_disabled))
            bcol = parse_color(pal.border_focus if self.hasFocus() else pal.glass_border)
            p.setPen(QPen(bcol, max(1.5, hl_w * 2.0) if self.hasFocus() else hl_w))
            p.setBrush(bg)
            p.drawRoundedRect(hl_rect, rad, rad)
            fg = parse_color(pal.text_primary if self.isEnabled() else pal.text_disabled)

        # Gel light ripple wave from click point + cursor border glow (clipped inside pill)
        if (self._ripple_pos is not None and 0.0 < self._ripple_t < 0.99) or (hovered and self._hover_pos is not None):
            p.save()
            clip = QPainterPath()
            clip.addRoundedRect(rect, rad, rad)
            p.setClipPath(clip)
            if self._ripple_pos is not None and 0.0 < self._ripple_t < 0.99:
                max_r = max(w, h) * 0.95
                rr = max_r * self._ripple_t
                ra = int(round(105 * (1.0 - self._ripple_t)))
                rg = QRadialGradient(self._ripple_pos, max(6.0, rr))
                rg.setColorAt(0.0, QColor(255, 255, 255, ra))
                rg.setColorAt(0.7, QColor(255, 255, 255, int(ra * 0.35)))
                rg.setColorAt(1.0, QColor(255, 255, 255, 0))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(rg))
                p.drawEllipse(self._ripple_pos, rr, rr)
            if hovered and self._hover_pos is not None and not get_theme_manager().reduce_motion:
                hg = QRadialGradient(self._hover_pos, 72.0)
                hg.setColorAt(0.0, QColor(255, 255, 255, 70 if obj in ("PrimaryBtn", "SuccessBtn", "IndigoBtn") else 115))
                hg.setColorAt(1.0, QColor(255, 255, 255, 0))
                p.setPen(QPen(QBrush(hg), 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(hl_rect, rad, rad)
            p.restore()

        # Draw optically centered unified [icon + gap + text] group with automatic ellipsis + tooltip
        p.setFont(self.font())
        p.setPen(fg)
        fm = QFontMetricsF(self.font())
        raw_txt = self.text().replace("&&", "&")
        has_icon = not self.icon().isNull()
        ic_sz = 15.0 if raw_txt else min(18.0, rect.height() * 0.50)
        gap = 7.0 if (has_icon and raw_txt) else 0.0
        h_pad = 9.0 if (obj == "GhostBtn" and raw_txt) else (12.0 if raw_txt else 4.0)
        avail_txt_w = max(8.0, rect.width() - 2.0 * h_pad - (ic_sz + gap if has_icon else 0.0))
        elided_txt = fm.elidedText(raw_txt, Qt.ElideRight, avail_txt_w) if raw_txt else ""
        if elided_txt != raw_txt and raw_txt and not self.toolTip():
            self.setToolTip(raw_txt)

        tbr = fm.tightBoundingRect(elided_txt) if elided_txt else QRectF()
        tw = tbr.width() if (elided_txt and tbr.width() > 0.0) else (fm.horizontalAdvance(elided_txt) if elided_txt else 0.0)
        total_w = (ic_sz if has_icon else 0.0) + gap + tw
        x0 = rect.center().x() - total_w * 0.5
        if has_icon:
            pm = self.icon().pixmap(QSize(int(round(ic_sz)), int(round(ic_sz))), dpr)
            lw = pm.width() / max(1.0, pm.devicePixelRatio())
            lh = pm.height() / max(1.0, pm.devicePixelRatio())
            p.drawPixmap(QPointF(x0 + (ic_sz - lw) * 0.5, rect.center().y() - lh * 0.5), pm)
            x0 += ic_sz + gap
        if elided_txt:
            by = optical_baseline_y(rect, fm, elided_txt)
            x_draw = x0 - (tbr.left() if tbr.width() > 0.0 else 0.0)
            p.drawText(QPointF(x_draw, by), elided_txt)
        p.end()


AppleButton = GlassButton


class PillSegmentedControl(QWidget):
    """
    Reference Smart-Home Segmented Pill Control:
      - style='gradient' -> Orange->Yellow sliding active pill (like '8 watt | 9 watt | 12 watt')
      - style='white'    -> Pure-white elevated sliding pill (like '[ Light | Dark ]' or bottom room bar)
    """

    currentChanged = Signal(int)

    def __init__(self, items: list[tuple[str, str]] | None = None, pill_style: str = "white", height: int = 40, parent=None):
        super().__init__(parent)
        self._pill_style = pill_style  # "white" | "gradient"
        self._buttons: list[QPushButton] = []
        self._icon_names: list[str] = []
        self._current = 0
        self._pill_x = 4.0
        self._pill_w = 80.0
        self._morph_t = 0.0  # 0..1 liquid droplet squash & stretch curve

        self.setFixedHeight(height)
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(4, 4, 4, 4)
        self._lay.setSpacing(4)

        self._ax = QVariantAnimation(self)
        self._ax.setEasingCurve(QEasingCurve.OutBack)
        self._ax.valueChanged.connect(self._on_x)

        self._aw = QVariantAnimation(self)
        self._aw.setEasingCurve(QEasingCurve.OutCubic)
        self._aw.valueChanged.connect(self._on_w)

        self._am = QVariantAnimation(self)
        self._am.setEasingCurve(QEasingCurve.InOutSine)
        self._am.valueChanged.connect(self._on_morph)

        self._grp = QParallelAnimationGroup(self)
        self._grp.addAnimation(self._ax)
        self._grp.addAnimation(self._aw)
        self._grp.addAnimation(self._am)

        if items:
            for lbl, ic in items:
                self.add_item(lbl, ic)

        get_theme_manager().theme_changed.connect(self._on_theme_refresh)

    def _on_theme_refresh(self, _p=None):
        self.refresh_theme()

    def _on_x(self, v):
        self._pill_x = float(v)
        self.update()

    def _on_w(self, v):
        self._pill_w = float(v)
        self.update()

    def _on_morph(self, v):
        self._morph_t = float(v)
        self.update()

    def add_item(self, label: str, icon_name: str = "") -> int:
        idx = len(self._buttons)
        btn = QPushButton(label)
        btn.setFlat(True)
        btn.setFixedHeight(max(24, self.height() - 8))
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFocusPolicy(Qt.StrongFocus)
        btn.clicked.connect(lambda _c=False, i=idx: self.set_current_index(i))
        self._lay.addWidget(btn)
        self._buttons.append(btn)
        self._icon_names.append(icon_name)
        self.refresh_theme()
        return idx

    def count(self) -> int:
        return len(self._buttons)

    def current_index(self) -> int:
        return self._current

    def set_current_index(self, idx: int, animate: bool = True, emit_signal: bool = True):
        if idx < 0 or idx >= len(self._buttons):
            return
        changed = (idx != self._current)
        self._current = idx
        self.refresh_theme()
        b = self._buttons[idx]
        tx, tw = float(b.x()), float(b.width())
        dur = get_theme_manager().duration(260) if (animate and changed) else 0
        if dur <= 0 or tw <= 0:
            self._pill_x, self._pill_w, self._morph_t = tx, max(tw, 48.0), 0.0
            self.update()
        else:
            self._grp.stop()
            self._ax.setDuration(dur)
            self._ax.setStartValue(self._pill_x)
            self._ax.setEndValue(tx)
            self._aw.setDuration(dur)
            self._aw.setStartValue(self._pill_w)
            self._aw.setEndValue(tw)
            self._am.setDuration(dur)
            self._am.setStartValue(0.0)
            self._am.setEndValue(1.0)
            self._grp.start()
        if changed and emit_signal:
            self.currentChanged.emit(idx)

    def _snap(self):
        if 0 <= self._current < len(self._buttons):
            b = self._buttons[self._current]
            if b.width() > 0:
                self._pill_x, self._pill_w = float(b.x()), float(b.width())
                self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._snap()

    def showEvent(self, event):
        super().showEvent(event)
        self._snap()

    def refresh_theme(self):
        pal = get_theme_manager().palette
        for i, btn in enumerate(self._buttons):
            active = (i == self._current)
            if active and self._pill_style == "gradient":
                fg = "#FFFFFF"
                ic_col = "#FFFFFF"
            elif active:
                fg = "#1E1F28"
                ic_col = pal.accent
            else:
                fg = pal.text_secondary
                ic_col = pal.text_muted
            h_pad = 7 if self.height() <= 36 else 14
            btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; border-radius: {(self.height() - 8) // 2}px; "
                f"padding: 0px {h_pad}px; font-weight: {700 if active else 600}; font-size: 12px; color: {fg}; }}"
                f"QPushButton:hover {{ color: {fg if active else pal.text_primary}; }}"
            )
            ic = self._icon_names[i]
            if ic:
                btn.setIcon(svg_icon(ic, ic_col, 14))
            # Ensure segment button NEVER truncates its icon + label in tight toolbars
            fm_b = QFontMetricsF(btn.font())
            need_w = int(math.ceil(fm_b.horizontalAdvance(btn.text()) + (22 if ic else 0) + h_pad * 2 + 6))
            btn.setMinimumWidth(need_w)
        self.update()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        h = float(self.height())
        r = h * 0.5

        # Outer frosted pill track
        track = QRectF(0.5, 0.5, self.width() - 1.0, h - 1.0)
        p.setPen(QPen(parse_color(pal.glass_border), 1.0))
        p.setBrush(parse_color(pal.bg_control))
        p.drawRoundedRect(track, r, r)

        # Sliding liquid-droplet active pill (squash & stretch mid-flight!)
        if self._buttons:
            stretch = math.sin(math.pi * self._morph_t)
            extra_w = self._pill_w * 0.14 * stretch
            squash_y = 2.2 * stretch
            pill = QRectF(
                self._pill_x - extra_w * 0.5,
                4.0 + squash_y,
                max(24.0, self._pill_w + extra_w),
                max(14.0, h - 8.0 - 2.0 * squash_y),
            )
            pr = pill.height() * 0.5
            # Soft shadow
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(40, 48, 84, 28 if not pal.is_dark else 75))
            p.drawRoundedRect(pill.translated(0, 2.0), pr, pr)

            if self._pill_style == "gradient":
                grad = QLinearGradient(pill.left(), 0, pill.right(), 0)
                grad.setColorAt(0.0, parse_color(pal.accent_start))
                grad.setColorAt(1.0, parse_color(pal.accent_end))
                p.setBrush(QBrush(grad))
            else:
                p.setBrush(QColor("#FFFFFF"))
            p.drawRoundedRect(pill, pr, pr)
        p.end()


class ArcGaugeWidget(QWidget):
    """
    Signature Smart-Home Circular Ring Gauge (e.g., η @ 128 / RPM Vmax).
    Features thick rounded gradient arc, ambient bloom halo, velocity-reactive comet head orb,
    ultra-fluid 920ms OutExpo sweep + numeric count-up, automatic replay on tab reveal,
    and optically centered tabular readout.
    """

    def __init__(
        self,
        title: str = "",
        unit: str = "%",
        min_val: float = 0.0,
        max_val: float = 100.0,
        variant: str = "gradient",  # "gradient" | "indigo"
        size: int = 128,
        stroke: float = 11.0,
        parent=None,
    ):
        super().__init__(parent)
        self._title = title
        self._unit = unit
        self._min = float(min_val)
        self._max = float(max_val)
        self._variant = variant
        self._stroke = stroke
        self._val = float(min_val)
        self._target_val = float(min_val)
        self._start_val = float(min_val)
        self._has_value = False
        self._pending_reveal = False
        self._anim_t = 1.0
        self._fmt = "{:.1f}"
        self._subtext = title
        self._static_pm: QPixmap | None = None
        self._static_key: tuple | None = None
        self.setFixedSize(size, size)

        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.OutExpo)
        self._anim.valueChanged.connect(self._on_anim_t)
        self._delay_timer = QTimer(self)
        self._delay_timer.setSingleShot(True)
        self._delay_timer.timeout.connect(self._start_sweep)
        get_theme_manager().theme_changed.connect(self._on_theme_update)

    def _on_theme_update(self, _p=None):
        self._static_pm = None
        self._static_key = None
        self.update()

    def _on_anim_t(self, t):
        ft = float(t)
        self._anim_t = ft
        self._val = self._start_val + (self._target_val - self._start_val) * ft
        self._static_pm = None
        self._static_key = None
        self.update()

    def _start_sweep(self):
        dur = get_theme_manager().duration(920)
        if dur <= 0:
            self._val = self._target_val
            self._anim_t = 1.0
            self.update()
            return
        self._anim.stop()
        self._anim.setDuration(dur)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def replay_animation(self, delay_ms: int = 0):
        """Replay an ultra-fluid sweep from min_val -> target_val (used on tab reveal)."""
        if not self._has_value:
            return
        self._delay_timer.stop()
        self._anim.stop()
        dur = get_theme_manager().duration(920)
        if dur <= 0:
            self._val = self._target_val
            self._anim_t = 1.0
            self.update()
            return
        self._start_val = self._min
        self._val = self._min
        self._anim_t = 0.0
        self.update()
        if delay_ms > 0:
            self._delay_timer.start(int(delay_ms))
        else:
            self._start_sweep()

    def showEvent(self, event):
        super().showEvent(event)
        if self._pending_reveal and self._has_value:
            self._pending_reveal = False
            self.replay_animation(delay_ms=40)

    def set_value(self, value: float, fmt: str = "{:.1f}", unit: str | None = None, subtext: str | None = None, from_zero: bool = False):
        self._fmt = fmt
        if unit is not None:
            self._unit = unit
        if subtext is not None:
            self._subtext = subtext
        target = float(value)
        self._target_val = target
        self._has_value = True
        self._delay_timer.stop()
        dur = get_theme_manager().duration(920)
        if dur <= 0:
            self._val = target
            self._anim_t = 1.0
            self.update()
            return
        if not self.isVisible():
            # Defer dramatic sweep until the user actually opens this tab!
            self._pending_reveal = True
            self._val = self._min
            self._anim_t = 0.0
            self.update()
            return
        self._pending_reveal = False
        self._start_val = self._min if from_zero else self._val
        self._anim.stop()
        self._anim.setDuration(dur)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def _paint_gauge(self, p: QPainter):
        pal = get_theme_manager().palette
        p.setRenderHint(QPainter.Antialiasing, True)
        m = self._stroke * 0.75 + 4.0
        rect = QRectF(m, m, self.width() - 2 * m, self.height() - 2 * m)

        # Soft sage-gray background ring track
        p.setPen(QPen(parse_color(pal.gauge_track), self._stroke, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(rect)

        frac = max(0.0, min(1.0, (self._val - self._min) / max(1e-6, self._max - self._min)))
        if frac > 0.005:
            # Momentum factor peaks mid-sweep and settles softly at 1.0
            motion_energy = math.sin(math.pi * max(0.0, min(1.0, self._anim_t)))
            head_col = parse_color(pal.indigo_end if self._variant == "indigo" else pal.accent_end)
            span = int(-360.0 * frac * 16.0)

            # Soft ambient bloom glow beneath the active arc (intensifies during sweep!)
            glow_a = int(round((28 + 46 * motion_energy) * (1.25 if pal.is_dark else 1.0)))
            glow_col = QColor(head_col.red(), head_col.green(), head_col.blue(), min(110, glow_a))
            p.setPen(QPen(glow_col, self._stroke + 4.5 + 2.5 * motion_energy, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(rect, 90 * 16, span)

            # Crisp primary gradient arc
            grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
            if self._variant == "indigo":
                grad.setColorAt(0.0, parse_color(pal.indigo))
                grad.setColorAt(1.0, parse_color(pal.cyan))
            else:
                grad.setColorAt(0.0, parse_color(pal.accent_start))
                grad.setColorAt(1.0, parse_color(pal.accent_end))
            p.setPen(QPen(QBrush(grad), self._stroke, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(rect, 90 * 16, span)

            # Luminous liquid comet head orb along moving arc tip
            ang_rad = math.radians(90.0 - 360.0 * frac)
            rx = rect.width() * 0.5
            ry = rect.height() * 0.5
            hx = rect.center().x() + rx * math.cos(ang_rad)
            hy = rect.center().y() - ry * math.sin(ang_rad)
            orb_r = self._stroke * (1.15 + 0.35 * motion_energy)
            halo = QRadialGradient(QPointF(hx, hy), orb_r * 1.25)
            halo.setColorAt(0.0, QColor(255, 255, 255, min(255, int(215 + 40 * motion_energy))))
            halo.setColorAt(0.42, QColor(head_col.red(), head_col.green(), head_col.blue(), min(220, int(135 + 65 * motion_energy))))
            halo.setColorAt(1.0, QColor(head_col.red(), head_col.green(), head_col.blue(), 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(halo))
            p.drawEllipse(QPointF(hx, hy), orb_r, orb_r)

        # Center bold tabular readout + subtle caption optically centered as one unified block!
        val_txt = f"{self._fmt.format(self._val)}{self._unit}"
        fs = 16 if self.width() >= 120 else 12
        f_val = make_tabular_font(fs, QFont.Bold)
        fm_val = QFontMetricsF(f_val)
        tb_val = fm_val.tightBoundingRect(val_txt)

        cx = rect.center().x()
        cy = rect.center().y()

        if self._subtext:
            f_sub = make_tabular_font(8 if self.width() >= 120 else 7, QFont.DemiBold)
            fm_sub = QFontMetricsF(f_sub)
            max_sub_w = max(24.0, rect.width() - self._stroke * 1.4 - 10.0)
            sub_el = fm_sub.elidedText(self._subtext, Qt.ElideRight, max_sub_w)
            tb_sub = fm_sub.tightBoundingRect(sub_el)
            gap = 5.0 if self.width() >= 110 else 3.5
            total_h = tb_val.height() + gap + tb_sub.height()
            top_y = cy - total_h * 0.5

            val_baseline = top_y - tb_val.top()
            sub_baseline = top_y + tb_val.height() + gap - tb_sub.top()

            p.setPen(parse_color(pal.text_primary))
            p.setFont(f_val)
            vw = tb_val.width() if tb_val.width() > 0.0 else fm_val.horizontalAdvance(val_txt)
            vx = cx - vw * 0.5 - (tb_val.left() if tb_val.width() > 0.0 else 0.0)
            p.drawText(QPointF(vx, val_baseline), val_txt)

            p.setPen(parse_color(pal.text_muted))
            p.setFont(f_sub)
            sw = tb_sub.width() if tb_sub.width() > 0.0 else fm_sub.horizontalAdvance(sub_el)
            sx = cx - sw * 0.5 - (tb_sub.left() if tb_sub.width() > 0.0 else 0.0)
            p.drawText(QPointF(sx, sub_baseline), sub_el)
        else:
            p.setPen(parse_color(pal.text_primary))
            p.setFont(f_val)
            vw = tb_val.width() if tb_val.width() > 0.0 else fm_val.horizontalAdvance(val_txt)
            vx = cx - vw * 0.5 - (tb_val.left() if tb_val.width() > 0.0 else 0.0)
            by = optical_baseline_y(rect, fm_val, val_txt)
            p.drawText(QPointF(vx, by), val_txt)

    def paintEvent(self, event):
        settled = (self._anim_t >= 0.999) and (self._anim.state() != QVariantAnimation.Running)
        if settled:
            pal = get_theme_manager().palette
            dpr = max(1.0, float(self.devicePixelRatioF()))
            key = (
                self.width(),
                self.height(),
                round(dpr, 2),
                pal.theme_id,
                pal.name,
                round(self._val, 4),
                self._subtext,
                self._unit,
                self._variant,
            )
            if self._static_pm is None or self._static_key != key:
                pm = QPixmap(max(1, int(round(self.width() * dpr))), max(1, int(round(self.height() * dpr))))
                pm.setDevicePixelRatio(dpr)
                pm.fill(Qt.transparent)
                sp = QPainter(pm)
                self._paint_gauge(sp)
                sp.end()
                self._static_pm = pm
                self._static_key = key
            p = QPainter(self)
            p.drawPixmap(0, 0, self._static_pm)
            p.end()
            return

        p = QPainter(self)
        self._paint_gauge(p)
        p.end()


class PillBarChart(QWidget):
    """
    Reference Smart-Home Rounded Pill Bar Chart ('Total Consumption' style):
      - Pale sage-gray vertical rounded bars
      - Highlighted leader/hovered bar in Orange->Yellow gradient
      - Floating crisp white pill callout bubble above the highlighted bar!
      - Smooth growth animation from 0 + morphing on updates
    """

    def __init__(self, unit: str = "", parent=None):
        super().__init__(parent)
        self._unit = unit
        self._labels: list[str] = []
        self._values: list[float] = []
        self._display_vals: list[float] = []
        self._start_vals: list[float] = []
        self._highlight_idx = 0
        self._hover_idx = -1
        self._bar_rects: list[QRectF] = []
        self.setMinimumHeight(140)
        self.setMouseTracking(True)

        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.OutBack)
        self._anim.valueChanged.connect(self._on_tick)
        get_theme_manager().theme_changed.connect(self._on_theme_update)

    def _on_theme_update(self, _p=None):
        self.update()

    def set_data(self, labels: list[str], values: list[float], highlight_idx: int = 0, unit: str | None = None):
        if unit is not None:
            self._unit = unit
        self._labels = list(labels)
        self._values = [float(v) for v in values]
        self._highlight_idx = max(0, min(len(values) - 1, highlight_idx)) if values else 0
        if len(self._display_vals) == len(self._values):
            self._start_vals = list(self._display_vals)
        else:
            self._start_vals = [0.0] * len(self._values)
            self._display_vals = [0.0] * len(self._values)

        dur = get_theme_manager().duration(620)
        if dur <= 0:
            self._display_vals = list(self._values)
            self.update()
            return
        self._anim.stop()
        self._anim.setDuration(dur)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def replay_animation(self):
        if not self._values:
            return
        dur = get_theme_manager().duration(760)
        if dur <= 0:
            self._display_vals = list(self._values)
            self.update()
            return
        self._start_vals = [0.0] * len(self._values)
        self._display_vals = [0.0] * len(self._values)
        self._anim.stop()
        self._anim.setDuration(dur)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def _on_tick(self, t):
        ft = float(t)
        self._display_vals = [
            s + (e - s) * ft for s, e in zip(self._start_vals, self._values)
        ]
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.position()
        nh = -1
        for i, r in enumerate(self._bar_rects):
            if r.adjusted(-12, -20, 12, 16).contains(pos):
                nh = i
                break
        if nh != self._hover_idx:
            self._hover_idx = nh
            self.update()

    def leaveEvent(self, event):
        if self._hover_idx != -1:
            self._hover_idx = -1
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        if not self._display_vals:
            p.end()
            return

        top_pad = 34.0
        bot_pad = 24.0
        usable_h = max(24.0, h - top_pad - bot_pad)
        n = len(self._display_vals)
        max_v = max(1e-6, max(abs(v) for v in self._values) * 1.05)
        col_w = (w - 24.0) / max(1, n)
        bar_w = min(22.0, max(12.0, col_w * 0.34))
        active_i = self._hover_idx if self._hover_idx >= 0 else self._highlight_idx

        self._bar_rects = []
        for i, val in enumerate(self._display_vals):
            cx = 12.0 + col_w * (i + 0.5)
            bh = max(12.0, (abs(val) / max_v) * usable_h)
            by = top_pad + usable_h - bh
            br = QRectF(cx - bar_w * 0.5, by, bar_w, bh)
            self._bar_rects.append(br)

            p.setPen(Qt.NoPen)
            if i == active_i:
                grad = QLinearGradient(0, br.top(), 0, br.bottom())
                grad.setColorAt(0.0, parse_color(pal.accent_start))
                grad.setColorAt(1.0, parse_color(pal.accent_end))
                p.setBrush(QBrush(grad))
            else:
                p.setBrush(parse_color(pal.bar_inactive))
            p.drawRoundedRect(br, bar_w * 0.5, bar_w * 0.5)

            # Bottom axis label
            p.setPen(parse_color(pal.text_primary if i == active_i else pal.text_muted))
            p.setFont(make_tabular_font(8, QFont.DemiBold if i == active_i else QFont.Normal))
            p.drawText(QRectF(cx - col_w * 0.5, h - bot_pad + 3, col_w, 18), Qt.AlignCenter, self._labels[i])

            # Floating crisp white callout pill above active/hovered bar
            if i == active_i:
                txt = f"{self._values[i]:.1f}{self._unit}"
                p.setFont(make_tabular_font(8, QFont.Bold))
                tw = max(44.0, p.fontMetrics().horizontalAdvance(txt) + 16.0)
                bx = max(4.0, min(w - tw - 4.0, cx - tw * 0.5))
                bub = QRectF(bx, max(2.0, br.top() - 26.0), tw, 21.0)
                p.setBrush(QColor(40, 48, 84, 24 if not pal.is_dark else 75))
                p.drawRoundedRect(bub.translated(0, 2.0), 10.5, 10.5)
                p.setPen(QPen(parse_color(pal.glass_border), 1.0))
                p.setBrush(QColor("#FFFFFF") if not pal.is_dark else QColor("#2C314D"))
                p.drawRoundedRect(bub, 10.5, 10.5)
                p.setPen(parse_color(pal.text_primary))
                p.drawText(bub, Qt.AlignCenter, txt)
        p.end()


class GlassSlider(QSlider):
    """Slim gradient slider with expanding white circular knob & floating value pill bubble."""

    def __init__(self, orientation=Qt.Horizontal, unit: str = "", parent=None):
        super().__init__(orientation, parent)
        self._unit = unit
        self._hovered = False
        self._pressed = False
        self.setMinimumHeight(34)
        self.setMouseTracking(True)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def _value_from_x(self, x: float) -> int:
        pad = 12.0
        span_w = max(10.0, float(self.width()) - 2.0 * pad)
        frac = max(0.0, min(1.0, (float(x) - pad) / span_w))
        lo, hi = self.minimum(), self.maximum()
        return int(round(lo + frac * (hi - lo)))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.orientation() == Qt.Horizontal:
            self._pressed = True
            self.setSliderDown(True)  # Qt emits sliderPressed automatically
            val = self._value_from_x(event.position().x())
            if val != self.value():
                self.setValue(val)
            self.update()
            event.accept()
            return
        self._pressed = True
        self.update()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._pressed and (event.buttons() & Qt.LeftButton) and self.orientation() == Qt.Horizontal:
            val = self._value_from_x(event.position().x())
            if val != self.value():
                self.setValue(val)
                self.sliderMoved.emit(val)
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._pressed and self.orientation() == Qt.Horizontal:
            self._pressed = False
            self.setSliderDown(False)  # Qt emits sliderReleased automatically
            self.update()
            event.accept()
            return
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        cy = h * 0.62
        pad = 12.0
        span_w = max(10.0, w - 2 * pad)
        frac = (self.value() - self.minimum()) / max(1.0, float(self.maximum() - self.minimum()))
        kx = pad + frac * span_w

        # Inactive groove
        p.setPen(Qt.NoPen)
        p.setBrush(parse_color(pal.gauge_track))
        p.drawRoundedRect(QRectF(pad, cy - 3.0, span_w, 6.0), 3.0, 3.0)

        # Active Orange->Yellow fill
        grad = QLinearGradient(pad, 0, kx, 0)
        grad.setColorAt(0.0, parse_color(pal.accent_start))
        grad.setColorAt(1.0, parse_color(pal.accent_end))
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(QRectF(pad, cy - 3.0, max(4.0, kx - pad), 6.0), 3.0, 3.0)

        # Glass refractive knob (grows smoothly on hover/press with specular lens core)
        kr = 11.2 if (self._hovered or self._pressed) else 9.0
        p.setBrush(QColor(40, 48, 84, 34 if not pal.is_dark else 88))
        p.drawEllipse(QPointF(kx, cy + 1.8), kr, kr)
        p.setPen(QPen(parse_color(pal.accent), 1.8))
        if self._hovered or self._pressed:
            kg = QRadialGradient(QPointF(kx - kr * 0.28, cy - kr * 0.28), kr * 1.35)
            kg.setColorAt(0.0, QColor(255, 255, 255, 252))
            kg.setColorAt(0.75, QColor(242, 246, 245, 224))
            kg.setColorAt(1.0, parse_color(pal.accent_soft))
            p.setBrush(QBrush(kg))
        else:
            p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(kx, cy), kr, kr)

        # Floating value pill bubble above knob during hover/drag
        if self._hovered or self._pressed:
            txt = f"{self.value()}{self._unit}"
            p.setFont(make_tabular_font(8, QFont.Bold))
            tw = max(36.0, p.fontMetrics().horizontalAdvance(txt) + 12.0)
            bx = max(2.0, min(w - tw - 2.0, kx - tw * 0.5))
            bub = QRectF(bx, 0.5, tw, 17.0)
            p.setPen(QPen(parse_color(pal.glass_border), 1.0))
            p.setBrush(QColor("#FFFFFF") if not pal.is_dark else QColor("#2C314D"))
            p.drawRoundedRect(bub, 8.5, 8.5)
            p.setPen(parse_color(pal.text_primary))
            p.drawText(bub, Qt.AlignCenter, txt)
        p.end()


class AutoFadeScrollArea(QScrollArea):
    """Transparent scroll area whose slim scrollbar appears smoothly only on hover or scroll."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._fade_timer = QTimer(self)
        self._fade_timer.setSingleShot(True)
        self._fade_timer.timeout.connect(self._hide_bars)
        self.verticalScrollBar().valueChanged.connect(self._wake_bars)
        self.horizontalScrollBar().valueChanged.connect(self._wake_bars)
        self._hide_bars()

    def _wake_bars(self):
        self.verticalScrollBar().setStyleSheet("")
        self.horizontalScrollBar().setStyleSheet("")
        self._fade_timer.start(950)

    def _hide_bars(self):
        stealth = "QScrollBar::handle { background: transparent; }"
        self.verticalScrollBar().setStyleSheet(stealth)
        self.horizontalScrollBar().setStyleSheet(stealth)

    def enterEvent(self, event):
        self._wake_bars()
        super().enterEvent(event)

    def wheelEvent(self, event):
        self._wake_bars()
        super().wheelEvent(event)


class AnimatedKpiTile(FrostedGlassCard):
    """Frosted Bento KPI tile with concentric radius, uniform 8-pt padding, and optical count-up."""

    def __init__(
        self,
        label: str,
        icon_name: str = "",
        accent_role: str = "accent",
        radius: int = RADIUS_CARD,
        reserve_subtext_row: bool = False,
        parent=None,
    ):
        super().__init__(accent=False, radius=radius, elevated=True, parent=parent)
        self._reserve_subtext_row = bool(reserve_subtext_row)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        hdr.setAlignment(Qt.AlignVCenter)
        if icon_name:
            self._badge = IconBadge(icon_name, accent_role=accent_role, size=28)
            hdr.addWidget(self._badge, 0, Qt.AlignVCenter)
        self.lbl_title = QLabel(label)
        self.lbl_title.setObjectName("KpiLabel")
        self.lbl_title.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.lbl_title.setToolTip(label)
        if self._reserve_subtext_row:
            self.lbl_title.setFixedHeight(18)
        hdr.addWidget(self.lbl_title, 1)
        lay.addLayout(hdr)

        self.lbl_value = QLabel("—")
        self.lbl_value.setObjectName("KpiValue")
        self.lbl_value.setFont(make_tabular_font(19, QFont.Bold))
        if self._reserve_subtext_row:
            self.lbl_value.setFixedHeight(22)
        lay.addWidget(self.lbl_value)

        self.lbl_sub = QLabel("")
        self.lbl_sub.setObjectName("MutedText")
        if self._reserve_subtext_row:
            self.lbl_sub.setFixedHeight(15)
            self.lbl_sub.show()
        else:
            self.lbl_sub.hide()
        lay.addWidget(self.lbl_sub)

        self._current_num = 0.0
        self._fmt = "{:.2f}"
        self._suffix = ""
        self._prefix = ""
        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.OutBack)
        self._anim.valueChanged.connect(self._on_tick)

    def _on_tick(self, v):
        self._current_num = float(v)
        self.lbl_value.setText(f"{self._prefix}{self._fmt.format(self._current_num)}{self._suffix}")

    def setText(self, text: str):
        self._anim.stop()
        self.lbl_value.setText(text)

    def set_subtext(self, text: str):
        self.lbl_sub.setText(text)
        if self._reserve_subtext_row:
            self.lbl_sub.show()
        else:
            self.lbl_sub.setVisible(bool(text))

    def set_value_animated(
        self,
        value: float | None,
        fmt: str = "{:.2f}",
        suffix: str = "",
        prefix: str = "",
        subtext: str | None = None,
        start_from_zero: bool = False,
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
    """Subtle frosted shimmer skeleton placeholder while async tasks load."""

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
        base = parse_color(pal.gauge_track)
        hi = QColor("#FFFFFF") if not pal.is_dark else parse_color(pal.bg_control_hover)
        grad = QLinearGradient(
            r.left() + self._phase * r.width() - r.width() * 0.35, 0,
            r.left() + self._phase * r.width() + r.width() * 0.35, 0,
        )
        grad.setColorAt(0.0, base)
        grad.setColorAt(0.5, hi)
        grad.setColorAt(1.0, base)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(r, self._radius, self._radius)
        p.end()


class ProgressRing(QWidget):
    """Smooth damped Orange->Yellow circular progress ring (determinate & indeterminate)."""

    def __init__(self, size: int = 64, stroke: float = 6.5, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._stroke = stroke
        self._value = 0.0
        self._indeterminate = False
        self._spin_angle = 0.0
        self._static_pm: QPixmap | None = None
        self._static_key: tuple | None = None

        self._val_anim = QVariantAnimation(self)
        self._val_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._val_anim.valueChanged.connect(self._on_val)

        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(16)
        self._spin_timer.timeout.connect(self._on_spin)

    def _on_val(self, v):
        self._value = float(v)
        self._static_pm = None
        self._static_key = None
        self.update()

    def _on_spin(self):
        self._spin_angle = (self._spin_angle + 5.0) % 360.0
        self.update()

    def set_indeterminate(self, active: bool):
        self._indeterminate = bool(active)
        self._static_pm = None
        self._static_key = None
        if active and get_theme_manager().duration(100) > 0:
            self._spin_timer.start()
        else:
            self._spin_timer.stop()
        self.update()

    def set_value(self, pct: float):
        self._indeterminate = False
        self._spin_timer.stop()
        self._static_pm = None
        self._static_key = None
        target = max(0.0, min(100.0, float(pct)))
        dur = get_theme_manager().duration(280)
        if dur <= 0:
            self._value = target
            self.update()
            return
        self._val_anim.stop()
        self._val_anim.setDuration(dur)
        self._val_anim.setStartValue(self._value)
        self._val_anim.setEndValue(target)
        self._val_anim.start()

    def _paint_ring(self, p: QPainter):
        pal = get_theme_manager().palette
        p.setRenderHint(QPainter.Antialiasing, True)
        m = self._stroke * 0.65 + 2.0
        rect = QRectF(m, m, self.width() - 2 * m, self.height() - 2 * m)

        p.setPen(QPen(parse_color(pal.gauge_track), self._stroke, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(rect)

        grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        grad.setColorAt(0.0, parse_color(pal.accent_start))
        grad.setColorAt(1.0, parse_color(pal.accent_end))
        p.setPen(QPen(QBrush(grad), self._stroke, Qt.SolidLine, Qt.RoundCap))
        if self._indeterminate:
            # Subtle pulsing liquid aura around spinning ring
            pulse = 0.5 + 0.5 * math.sin(math.radians(self._spin_angle * 2.0))
            ac = parse_color(pal.accent)
            halo = QRadialGradient(rect.center(), rect.width() * 0.62)
            halo.setColorAt(0.55, QColor(ac.red(), ac.green(), ac.blue(), 0))
            halo.setColorAt(0.82, QColor(ac.red(), ac.green(), ac.blue(), int(22 + 34 * pulse)))
            halo.setColorAt(1.0, QColor(ac.red(), ac.green(), ac.blue(), 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(halo))
            p.drawEllipse(rect.adjusted(-4, -4, 4, 4))

            p.setPen(QPen(QBrush(grad), self._stroke, Qt.SolidLine, Qt.RoundCap))
            start_ang = int((90.0 - self._spin_angle) * 16)
            p.drawArc(rect, start_ang, -115 * 16)
        else:
            span = int(-3.6 * self._value * 16)
            p.drawArc(rect, 90 * 16, span)
            p.setPen(parse_color(pal.text_primary))
            fs = 15 if self.width() >= 96 else 10
            f_pct = make_tabular_font(fs, QFont.Bold)
            p.setFont(f_pct)
            fm = QFontMetricsF(f_pct)
            txt = f"{int(round(self._value))}%"
            tbr = fm.tightBoundingRect(txt)
            tw = tbr.width() if tbr.width() > 0.0 else fm.horizontalAdvance(txt)
            tx = rect.center().x() - tw * 0.5 - (tbr.left() if tbr.width() > 0.0 else 0.0)
            by = optical_baseline_y(rect, fm, txt)
            p.drawText(QPointF(tx, by), txt)

    def paintEvent(self, event):
        settled = (not self._indeterminate) and (self._val_anim.state() != QVariantAnimation.Running)
        if settled:
            pal = get_theme_manager().palette
            dpr = max(1.0, float(self.devicePixelRatioF()))
            key = (self.width(), self.height(), round(dpr, 2), pal.theme_id, pal.name, round(self._value, 2))
            if self._static_pm is None or self._static_key != key:
                pm = QPixmap(max(1, int(round(self.width() * dpr))), max(1, int(round(self.height() * dpr))))
                pm.setDevicePixelRatio(dpr)
                pm.fill(Qt.transparent)
                sp = QPainter(pm)
                self._paint_ring(sp)
                sp.end()
                self._static_pm = pm
                self._static_key = key
            p = QPainter(self)
            p.drawPixmap(0, 0, self._static_pm)
            p.end()
            return
        p = QPainter(self)
        self._paint_ring(p)
        p.end()


class LoadingSheet(QWidget):
    """Frosted glass overlay sheet with damped ProgressRing for async STEP/export operations."""

    def __init__(self, parent: QWidget | None = None, title: str = "Caricamento…", subtitle: str = ""):
        super().__init__(parent)
        self.hide()
        self.setAttribute(Qt.WA_StyledBackground, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setAlignment(Qt.AlignCenter)

        self._card = QFrame()
        self._card.setObjectName("SheetModal")
        self._card.setFixedWidth(370)
        cl = QVBoxLayout(self._card)
        cl.setContentsMargins(28, 26, 28, 26)
        cl.setSpacing(12)
        cl.setAlignment(Qt.AlignCenter)

        self.ring = ProgressRing(size=64, stroke=6.0)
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
        p.fillRect(self.rect(), QColor(14, 16, 28, 130 if pal.is_dark else 70))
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
    """Floating frosted glass pill toast sliding smoothly from top with light spring easing."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("ToastPill")
        self.hide()
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 10, 18, 10)
        lay.setSpacing(10)
        self._dot = QLabel("●")
        self._lbl = QLabel("")
        self._lbl.setWordWrap(False)
        lay.addWidget(self._dot)
        lay.addWidget(self._lbl)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._slide_out)

        self._pos_anim = QPropertyAnimation(self, b"pos", self)
        self._pos_anim.setEasingCurve(QEasingCurve.OutBack)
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
            "info": pal.indigo,
        }
        col = accent_map.get(kind, pal.indigo)
        self.setStyleSheet(
            f"QFrame#ToastPill {{ background-color: {pal.bg_toast}; "
            f"border: 1.5px solid {pal.border_card}; border-radius: 20px; }}"
        )
        self._dot.setStyleSheet(f"color: {col}; font-size: 13px;")
        self._lbl.setStyleSheet(f"color: {pal.text_primary}; font-weight: 600; font-size: 13px;")
        self._lbl.setText(message)
        self.adjustSize()

        pw = self.parentWidget().width() if self.parentWidget() else 1280
        tx = max(16, (pw - self.width()) // 2)
        ty = 72

        self._hiding = False
        self.raise_()
        self.show()

        dur = get_theme_manager().duration(280)
        self._pos_anim.stop()
        self._pos_anim.setEasingCurve(QEasingCurve.OutBack)
        if dur <= 0:
            self.move(tx, ty)
        else:
            self._pos_anim.setDuration(dur)
            self._pos_anim.setStartValue(QPointF(tx, ty - 34).toPoint())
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
        self._pos_anim.setEasingCurve(QEasingCurve.InCubic)
        self._pos_anim.setDuration(dur)
        self._pos_anim.setStartValue(self.pos())
        self._pos_anim.setEndValue(QPointF(self.x(), self.y() - 32).toPoint())
        self._pos_anim.start()


class CompletionCheckmark(QWidget):
    """Animated drawing checkmark with a refined, sober radial burst of 8 light particles."""

    def __init__(self, size: int = 28, parent=None):
        super().__init__(parent)
        self.setFixedSize(size + 12, size + 12)
        self._sz = float(size)
        self._t = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_t)

    def _on_t(self, v):
        self._t = float(v)
        self.update()

    def trigger(self):
        self.show()
        dur = get_theme_manager().duration(520)
        if dur <= 0:
            self._t = 1.0
            self.update()
            return
        self._anim.stop()
        self._anim.setDuration(dur)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx, cy = self.width() * 0.5, self.height() * 0.5
        r = self._sz * 0.42
        sc = parse_color(pal.success)

        # Sober 8-particle burst expanding & fading cleanly around ring
        if 0.12 < self._t < 0.96 and get_theme_manager().effective_quality != "low":
            bt = (self._t - 0.12) / 0.84
            pa = int(round(170 * (1.0 - bt)))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(sc.red(), sc.green(), sc.blue(), pa))
            for k in range(8):
                ang = k * (math.pi * 0.25)
                dist = r * (0.95 + 0.65 * bt)
                pr = max(1.0, 2.2 * (1.0 - bt * 0.6))
                p.drawEllipse(QPointF(cx + math.cos(ang) * dist, cy + math.sin(ang) * dist), pr, pr)

        # Crisp filled soft-success badge circle
        p.setPen(QPen(sc, 1.5))
        p.setBrush(parse_color(pal.success_soft))
        p.drawEllipse(QPointF(cx, cy), r, r)

        # Progressive two-segment checkmark draw-in
        draw_t = min(1.0, self._t / 0.65)
        if draw_t > 0.02:
            p0 = QPointF(cx - r * 0.42, cy + r * 0.04)
            p1 = QPointF(cx - r * 0.08, cy + r * 0.36)
            p2 = QPointF(cx + r * 0.46, cy - r * 0.30)
            p.setPen(QPen(sc, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if draw_t <= 0.45:
                k = draw_t / 0.45
                p.drawLine(p0, QPointF(p0.x() + (p1.x() - p0.x()) * k, p0.y() + (p1.y() - p0.y()) * k))
            else:
                p.drawLine(p0, p1)
                k = (draw_t - 0.45) / 0.55
                p.drawLine(p1, QPointF(p1.x() + (p2.x() - p1.x()) * k, p1.y() + (p2.y() - p1.y()) * k))
        p.end()


def stagger_reveal(widgets: list[QWidget], step_ms: int = DUR_STAGGER_MS) -> None:
    """Gentle 45ms cascading fade-in for non-OpenGL cards when entering a view."""
    tm = get_theme_manager()
    safe_widgets = [
        w for w in widgets
        if not any(c.__class__.__name__ == "_OpenGLPropCanvas" for c in w.findChildren(QWidget))
    ]
    if tm.duration(DUR_VIEW_MS) <= 0:
        for w in safe_widgets:
            if w.graphicsEffect() and isinstance(w.graphicsEffect(), QGraphicsOpacityEffect):
                w.setGraphicsEffect(None)
        return

    for idx, w in enumerate(safe_widgets):
        eff = QGraphicsOpacityEffect(w)
        eff.setOpacity(0.0)
        w.setGraphicsEffect(eff)

        def _start(widget=w, effect=eff):
            anim = QPropertyAnimation(effect, b"opacity", widget)
            anim.setDuration(tm.duration(280))
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.finished.connect(lambda: widget.setGraphicsEffect(None))
            widget._reveal_anim = anim
            anim.start()

        QTimer.singleShot(idx * step_ms, _start)


class AnimatedStatusGlyph(QWidget):
    """
    60 FPS Vector Animated Status Icon for CFD Operating Points (A..E) & Pipeline Steps.
    States: 'queued', 'running', 'done', 'cache', 'estimate', 'error'.
    Geometrically centered around (w/2, h/2) within <= 0.2 px across 100/125/150/200% DPI.
    """

    def __init__(self, size: int = 18, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._status = "queued"
        self._angle = 0.0
        self._draw_t = 1.0

        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(28)
        self._spin_timer.timeout.connect(self._tick_spin)

        self._draw_anim = QVariantAnimation(self)
        self._draw_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._draw_anim.valueChanged.connect(self._on_draw_t)

        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _p=None):
        self.update()

    def status(self) -> str:
        return self._status

    def _tick_spin(self):
        if not self.isVisible():
            return
        self._angle = (self._angle + 12.0) % 360.0
        self.update()

    def _on_draw_t(self, v):
        self._draw_t = float(v)
        self.update()

    def hideEvent(self, event):
        self._spin_timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self._status == "running" and get_theme_manager().duration(100) > 0:
            self._spin_timer.start()

    def set_status(self, status: str):
        prev = self._status
        self._status = str(status or "queued")
        tm = get_theme_manager()
        if self._status == "running" and tm.duration(100) > 0:
            if not self._spin_timer.isActive():
                self._spin_timer.start()
        else:
            self._spin_timer.stop()

        if self._status in ("done", "cache", "error") and prev != self._status and tm.duration(220) > 0:
            self._draw_anim.stop()
            self._draw_anim.setDuration(tm.duration(240))
            self._draw_anim.setStartValue(0.15)
            self._draw_anim.setEndValue(1.0)
            self._draw_anim.start()
        else:
            self._draw_t = 1.0
        self.update()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx = self.width() * 0.5
        cy = self.height() * 0.5
        r = min(cx, cy) - 2.0
        ring_rect = QRectF(cx - r, cy - r, r * 2.0, r * 2.0)

        st = self._status
        if st == "running":
            col = parse_color(pal.accent)
            track = QColor(col.red(), col.green(), col.blue(), 46)
            p.setPen(QPen(track, 1.8))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(ring_rect)
            p.setPen(QPen(col, 2.0, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(ring_rect, int((90.0 - self._angle) * 16), -120 * 16)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(cx, cy), r * 0.24, r * 0.24)
        elif st in ("done", "cache"):
            col = parse_color(pal.success)
            fill = QColor(col.red(), col.green(), col.blue(), 34)
            p.setPen(QPen(col, 1.6))
            p.setBrush(fill)
            p.drawEllipse(ring_rect)
            # Symmetric checkmark centered optically inside ring_rect
            t = max(0.0, min(1.0, self._draw_t))
            p0 = QPointF(cx - r * 0.40, cy + r * 0.02)
            p1 = QPointF(cx - r * 0.10, cy + r * 0.30)
            p2 = QPointF(cx + r * 0.42, cy - r * 0.28)
            p.setPen(QPen(col, 1.85, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if t <= 0.45:
                k = t / 0.45
                p.drawLine(p0, QPointF(p0.x() + (p1.x() - p0.x()) * k, p0.y() + (p1.y() - p0.y()) * k))
            else:
                p.drawLine(p0, p1)
                k = (t - 0.45) / 0.55
                p.drawLine(p1, QPointF(p1.x() + (p2.x() - p1.x()) * k, p1.y() + (p2.y() - p1.y()) * k))
        elif st == "estimate":
            col = parse_color(pal.indigo)
            fill = QColor(col.red(), col.green(), col.blue(), 30)
            p.setPen(QPen(col, 1.5))
            p.setBrush(fill)
            p.drawEllipse(ring_rect)
            # Centered vector diamond core
            d = r * 0.42
            path = QPainterPath()
            path.moveTo(cx, cy - d)
            path.lineTo(cx + d, cy)
            path.lineTo(cx, cy + d)
            path.lineTo(cx - d, cy)
            path.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawPath(path)
        elif st == "error":
            col = parse_color(pal.error)
            fill = QColor(col.red(), col.green(), col.blue(), 34)
            p.setPen(QPen(col, 1.6))
            p.setBrush(fill)
            p.drawEllipse(ring_rect)
            d = r * 0.34 * max(0.2, self._draw_t)
            p.setPen(QPen(col, 1.85, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
            p.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d))
        elif st == "cancelled":
            col = parse_color(pal.warning)
            fill = QColor(col.red(), col.green(), col.blue(), 30)
            p.setPen(QPen(col, 1.5))
            p.setBrush(fill)
            p.drawEllipse(ring_rect)
            # Centered stop square
            s = r * 0.34
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(cx - s, cy - s, s * 2.0, s * 2.0), 1.4, 1.4)
        elif st == "paused":
            col = parse_color(pal.warning)
            fill = QColor(col.red(), col.green(), col.blue(), 30)
            p.setPen(QPen(col, 1.5))
            p.setBrush(fill)
            p.drawEllipse(ring_rect)
            # Centered twin pause bars
            bh = r * 0.68
            bw = max(1.6, r * 0.20)
            gap = r * 0.16
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(cx - gap - bw, cy - bh * 0.5, bw, bh), 0.9, 0.9)
            p.drawRoundedRect(QRectF(cx + gap, cy - bh * 0.5, bw, bh), 0.9, 0.9)
        else:
            # 'queued': concentric hairline ring + subtle centered waiting dot (never an empty circle!)
            col = parse_color(pal.text_muted)
            fill = QColor(col.red(), col.green(), col.blue(), 22)
            p.setPen(QPen(col, 1.4, Qt.SolidLine))
            p.setBrush(fill)
            p.drawEllipse(ring_rect)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(cx, cy), r * 0.26, r * 0.26)
        p.end()


class StatusDotWidget(QWidget):
    """Crisp device-pixel centered status indicator dot for the integrated frosted status bar."""

    def __init__(self, size: int = 12, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._role = "success"
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _p=None):
        self.update()

    def set_role(self, role: str):
        self._role = role
        self.update()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        role_map = {
            "success": pal.success,
            "accent": pal.accent,
            "indigo": pal.indigo,
            "warning": pal.warning,
            "error": pal.error,
        }
        col = parse_color(role_map.get(self._role, pal.success))
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx, cy = self.width() * 0.5, self.height() * 0.5
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(col.red(), col.green(), col.blue(), 58))
        p.drawEllipse(QPointF(cx, cy), 5.2, 5.2)
        p.setBrush(col)
        p.drawEllipse(QPointF(cx, cy), 3.1, 3.1)
        p.end()
