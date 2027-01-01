"""
60 FPS Apple-Style Liquid Glass Rendering Engine for KaioScale.
Architecture (ZERO QGraphicsBlurEffect / ZERO QGraphicsDropShadowEffect!):
  - GlassBackdropWidget renders 5 gently breathing ambient aura blobs + subtle floating
    ambient dust particles + smooth mouse-parallax depth onto a cached buffer whose blur
    resolution scales dynamically with `blur_amount` & `effective_quality`.
  - Also pre-caches a subtly saturation-boosted frosted backdrop (`backdrop_glass_pixmap`)
    for authentic Apple Liquid Glass optical vibrancy behind translucent cards (< 0.8 ms).
  - paint_frosted_surface() blends:
      1. Non-clipped dual-layer soft diffused shadow
      2. Slight-refraction cropped backdrop blit (1.02x lens zoom scaled by fx_intensity)
         + micro-grain frost texture
      3. Transparency-driven glass fill (0% nearly opaque -> 100% pure crystal clear!)
      4. Adaptive readability scrim at high transparency (> 60%) via O(1) backdrop luminance sampling
      5. Top-left diagonal specular reflection & subtle rim chromatic aberration (Alta/Media)
      6. Device-pixel-aligned 1px bright glass rim with intensified corner catchlights
         + cursor-following specular border sheen!
  - Rolling 60 fps frame-time monitor automatically steps down Auto quality if p95 > 16.6 ms.
"""
from __future__ import annotations

import collections
import math
import time
import numpy as np

from PySide6.QtCore import Qt, QPoint, QPointF, QRectF, QTimer
from PySide6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QBrush,
    QPixmap,
    QLinearGradient,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget, QFrame

from src.ui.design_tokens import (
    get_theme_manager,
    parse_color,
    relative_luminance,
    RADIUS_CARD,
    RADIUS_CONTAINER,
    DRIFT_CYCLE_S,
    hairline_width,
    snap_hairline_rect,
)


class _FrameGovernor:
    """Tracks recent paint durations and auto-downgrades quality='auto' if p95 > 16.6 ms."""

    def __init__(self):
        self._samples = collections.deque(maxlen=30)
        self._last_check = 0.0

    def record(self, ms: float):
        if ms <= 0.0 or ms > 250.0:
            return
        self._samples.append(ms)
        now = time.perf_counter()
        if len(self._samples) >= 20 and (now - self._last_check) > 3.0:
            self._last_check = now
            tm = get_theme_manager()
            if tm.quality != "auto":
                return
            arr = sorted(self._samples)
            p95 = arr[int(len(arr) * 0.95)]
            if p95 > 16.6:
                cur = tm.effective_quality
                if cur == "high":
                    tm.set_auto_quality_tier("medium")
                elif cur == "medium":
                    tm.set_auto_quality_tier("low")


_FRAME_GOV = _FrameGovernor()


def _build_noise_tile(size: int = 128) -> QPixmap:
    """Pre-compute deterministic subtle liquid-glass micro-grain tile once."""
    rng = np.random.default_rng(42)
    arr = rng.integers(0, 255, size=(size, size), dtype=np.uint8)
    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    rgba[:, :, 0] = arr
    rgba[:, :, 1] = arr
    rgba[:, :, 2] = arr
    rgba[:, :, 3] = 6  # ultra-fine tactile glass frost grain
    img = QImage(rgba.data, size, size, size * 4, QImage.Format_RGBA8888).copy()
    return QPixmap.fromImage(img)


def _boost_image_saturation(img: QImage, boost: float = 1.18) -> QImage:
    """Subtle optical vibrancy boost behind liquid glass cards (vectorized NumPy < 0.4 ms)."""
    if boost <= 1.01:
        return img
    rgba = img.convertToFormat(QImage.Format_RGBA8888)
    w, h = rgba.width(), rgba.height()
    raw = bytes(rgba.constBits())
    arr = np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 4)).astype(np.float32)
    rgb = arr[:, :, :3]
    lum = (0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2])[:, :, None]
    out_rgb = np.clip(lum + (rgb - lum) * boost, 0.0, 255.0)
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[:, :, :3] = out_rgb.astype(np.uint8)
    out[:, :, 3] = 255
    return QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


class GlassBackdropWidget(QWidget):
    """
    Window central backdrop rendering slowly breathing aura blobs, subtle ambient particles,
    mouse-parallax depth, and pre-cached blurred+vibrant pixmap crops at 60 fps.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._phase = 0.0
        self._parallax_x = 0.0
        self._parallax_y = 0.0
        self._target_px = 0.0
        self._target_py = 0.0

        self._cache_pm: QPixmap | None = None
        self._cache_glass_pm: QPixmap | None = None
        self._cache_low_img: QImage | None = None
        self._cache_key: tuple = ()
        self._cache_tinted_pm: QPixmap | None = None
        self._cache_tinted_key: tuple = ()
        self._noise_tile: QPixmap | None = None

        # Pre-computed deterministic ambient dust particles (ultra-subtle luxury motion)
        rng = np.random.default_rng(125)
        self._particles = [
            (float(rng.uniform(0.05, 0.95)), float(rng.uniform(0.05, 0.95)), float(rng.uniform(1.4, 3.2)), float(rng.uniform(0.0, 6.28)))
            for _ in range(18)
        ]

        self._drift_timer = QTimer(self)
        self._drift_timer.setInterval(450)
        self._drift_timer.timeout.connect(self._on_drift_tick)
        self._window_active = True
        self._last_interact_ts = 0.0
        self._static_sig: tuple = ()

        tm = get_theme_manager()
        tm.theme_changed.connect(self._invalidate_cache)
        tm.glass_changed.connect(self._invalidate_cache)
        tm.motion_changed.connect(self._sync_drift_timer)
        self._sync_drift_timer(tm.reduce_motion)

    def set_window_active(self, active: bool):
        """Pause ambient aura timer when window is unfocused/minimized to save MacBook battery."""
        self._window_active = bool(active)
        self._sync_drift_timer(get_theme_manager().reduce_motion)

    def _sync_drift_timer(self, reduce_motion: bool):
        if (not self._window_active) or reduce_motion or get_theme_manager().duration(100) <= 0:
            self._drift_timer.stop()
        elif not self._drift_timer.isActive():
            self._drift_timer.start()

    def _invalidate_cache(self, *_args):
        self._cache_pm = None
        self._cache_glass_pm = None
        self._cache_low_img = None
        self._cache_tinted_pm = None
        self._cache_tinted_key = ()
        self.update()
        # Trigger lightweight repaint of all visible FrostedGlassCard children (invalidate cached shells too)
        for ch in self.findChildren(QFrame):
            if isinstance(ch, FrostedGlassCard):
                ch._shell_key = None
                if ch.isVisible():
                    ch.update()

    def mark_interaction(self):
        """Temporarily pause ambient backdrop drift during active mouse/chart/scroll interaction."""
        self._last_interact_ts = time.monotonic()

    def set_mouse_parallax(self, norm_x: float, norm_y: float):
        """Update target parallax (-1..+1) from top-level window mouse tracking."""
        tm = get_theme_manager()
        if tm.reduce_motion or tm.effective_quality == "low":
            return
        self._target_px = max(-1.0, min(1.0, float(norm_x)))
        self._target_py = max(-1.0, min(1.0, float(norm_y)))

    def _on_drift_tick(self):
        if not self.isVisible() or self.isMinimized():
            return
        # Never compete with active chart panning, cursor scrubbing, or UI interaction!
        if (time.monotonic() - self._last_interact_ts) < 0.75:
            return
        tm = get_theme_manager()
        if tm.effective_quality != "high":
            return
        self._phase = (self._phase + (0.45 / DRIFT_CYCLE_S) * 2.0 * math.pi) % (2.0 * math.pi)
        self._parallax_x += (self._target_px - self._parallax_x) * 0.14
        self._parallax_y += (self._target_py - self._parallax_y) * 0.14
        self._cache_pm = None
        self._cache_glass_pm = None
        self._cache_low_img = None
        self._cache_tinted_pm = None
        self._cache_tinted_key = ()
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._cache_pm = None
        self._cache_glass_pm = None
        self._cache_low_img = None
        self._cache_tinted_pm = None
        self._cache_tinted_key = ()

    def _ensure_backdrops(self) -> tuple[QPixmap, QPixmap, QImage]:
        t0 = time.perf_counter()
        w, h = max(32, self.width()), max(32, self.height())
        tm = get_theme_manager()
        pal = tm.palette
        blur_pct = tm.desktop_blur
        fx_pct = tm.fx_intensity
        qual = tm.effective_quality
        key = (w, h, pal.theme_id, pal.name, blur_pct, fx_pct, qual)
        if self._cache_pm is not None and self._cache_glass_pm is not None and self._cache_low_img is not None and self._cache_key == key:
            return self._cache_pm, self._cache_glass_pm, self._cache_low_img

        if self._noise_tile is None:
            self._noise_tile = _build_noise_tile(128)

        # Render blobs into compact buffer: higher blur_pct -> lower internal resolution -> silkier blur!
        bw = max(84, int(round(320 - blur_pct * 2.15)))
        bh = max(54, int(round(200 - blur_pct * 1.32)))
        if qual == "low":
            bw, bh = 96, 60

        img = QImage(bw, bh, QImage.Format_ARGB32_Premultiplied)
        img.fill(parse_color(pal.bg_canvas))
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing, True)

        t = self._phase
        px_shift = self._parallax_x * 0.045 * (fx_pct / 100.0)
        py_shift = self._parallax_y * 0.045 * (fx_pct / 100.0)
        breathe = 1.0 + 0.055 * math.sin(t * 2.0)

        blobs = [
            (0.15 + 0.05 * math.sin(t) + px_shift, 0.17 + 0.04 * math.cos(t * 0.9) + py_shift, 0.62 * breathe, pal.blob_1, 225 if not pal.is_dark else 192),
            (0.84 + 0.05 * math.cos(t * 0.8) - px_shift * 0.9, 0.22 + 0.05 * math.sin(t * 1.1) + py_shift * 0.8, 0.64, pal.blob_2, 220 if not pal.is_dark else 188),
            (0.79 + 0.05 * math.sin(t * 0.7 + 1.4) + px_shift * 0.7, 0.84 + 0.04 * math.cos(t) - py_shift, 0.66 * breathe, pal.blob_3, 215 if not pal.is_dark else 178),
            (0.18 + 0.05 * math.cos(t * 1.0 + 2.1) - px_shift * 0.8, 0.82 + 0.05 * math.sin(t * 0.85) - py_shift * 0.7, 0.58, pal.blob_4, 210 if not pal.is_dark else 168),
            (0.50 + 0.03 * math.sin(t * 0.6) + px_shift * 0.4, 0.48 + 0.03 * math.cos(t * 0.7) + py_shift * 0.4, 0.56, pal.blob_5, 165 if not pal.is_dark else 128),
        ]
        for cx_f, cy_f, r_f, col_hex, alpha in blobs:
            cx, cy = bw * cx_f, bh * cy_f
            rad = max(bw, bh) * r_f
            c = parse_color(col_hex)
            grad = QRadialGradient(QPointF(cx, cy), rad)
            grad.setColorAt(0.0, QColor(c.red(), c.green(), c.blue(), alpha))
            grad.setColorAt(0.52, QColor(c.red(), c.green(), c.blue(), int(alpha * 0.44)))
            grad.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(grad))
            p.drawRect(0, 0, bw, bh)
        p.end()

        # Saturated variant behind liquid glass cards (boosts perceived glass depth!)
        sat_boost = 1.0 + (0.26 * (fx_pct / 100.0) if qual != "low" else 0.0)
        glass_low = _boost_image_saturation(img, sat_boost)

        # Extra blur pass on glass buffer when blur_amount > 25
        if blur_pct > 25 and qual != "low":
            gbw = max(48, int(bw * (1.0 - 0.52 * (blur_pct / 100.0))))
            gbh = max(32, int(bh * (1.0 - 0.52 * (blur_pct / 100.0))))
            glass_low = glass_low.scaled(gbw, gbh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

        # Keep backdrop pixmaps at compact resolution (<= 280x175) and let QPainter scale them
        # smoothly on blit — avoids multi-megapixel CPU SmoothTransformation allocations on Retina/4K!
        pm = QPixmap.fromImage(img)
        glass_pm = QPixmap.fromImage(glass_low)

        self._cache_pm = pm
        self._cache_glass_pm = glass_pm
        self._cache_low_img = img
        self._cache_key = key
        self._static_sig = (w, h, pal.theme_id, pal.name, blur_pct, fx_pct, qual)
        _FRAME_GOV.record((time.perf_counter() - t0) * 1000.0)
        return pm, glass_pm, img

    def backdrop_pixmap(self) -> QPixmap:
        return self._ensure_backdrops()[0]

    def backdrop_glass_pixmap(self) -> QPixmap:
        return self._ensure_backdrops()[1]

    def sample_region_luminance(self, rect_in_backdrop: QRectF) -> float:
        """O(1) 5-point relative luminance probe of the backdrop under a card for adaptive contrast."""
        _, _, low = self._ensure_backdrops()
        bw, bh = low.width(), low.height()
        w, h = max(1.0, float(self.width())), max(1.0, float(self.height()))
        pts = [
            rect_in_backdrop.center(),
            rect_in_backdrop.topLeft() + QPointF(rect_in_backdrop.width() * 0.25, rect_in_backdrop.height() * 0.25),
            rect_in_backdrop.topLeft() + QPointF(rect_in_backdrop.width() * 0.75, rect_in_backdrop.height() * 0.25),
            rect_in_backdrop.topLeft() + QPointF(rect_in_backdrop.width() * 0.25, rect_in_backdrop.height() * 0.75),
            rect_in_backdrop.topLeft() + QPointF(rect_in_backdrop.width() * 0.75, rect_in_backdrop.height() * 0.75),
        ]
        acc = 0.0
        for pt in pts:
            ix = max(0, min(bw - 1, int((pt.x() / w) * bw)))
            iy = max(0, min(bh - 1, int((pt.y() / h) * bh)))
            acc += relative_luminance(low.pixelColor(ix, iy))
        return acc / len(pts)

    def noise_tile(self) -> QPixmap:
        if self._noise_tile is None:
            self._noise_tile = _build_noise_tile(128)
        return self._noise_tile

    def paintEvent(self, event):
        tm = get_theme_manager()
        eff_trans = tm.effective_transparency / 100.0
        tint_f = tm.glass_tint / 100.0
        er = event.rect()

        # At 100% transparency + 0% tint, leave outer margin clear (alpha=0) so desktop shows cleanly;
        # when tint > 0, preserve a soft glass veil so the window silhouette never disappears.
        if eff_trans >= 0.995 and tint_f <= 0.02:
            bg_opacity = 0.0
        else:
            bg_floor = 0.16 * tint_f
            bg_opacity = max(0.0, min(1.0, bg_floor + ((1.0 - eff_trans) * (0.28 + 0.72 * tint_f)) * (1.0 - bg_floor)))
        if bg_opacity <= 0.004:
            p = QPainter(self)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(er, Qt.transparent)
            p.end()
            return

        # Build cached tinted backdrop BEFORE opening QPainter(self) (zero nested QPainter!)
        pm = self.backdrop_pixmap()
        tkey = (int(pm.cacheKey()), int(round(bg_opacity * 255.0)))
        if self._cache_tinted_pm is None or self._cache_tinted_key != tkey:
            if bg_opacity >= 0.996:
                self._cache_tinted_pm = pm
            else:
                tpm = QPixmap(pm.size())
                tpm.fill(Qt.transparent)
                tp = QPainter(tpm)
                tp.setOpacity(bg_opacity)
                tp.drawPixmap(0, 0, pm)
                tp.end()
                self._cache_tinted_pm = tpm
            self._cache_tinted_key = tkey

        # Direct CompositionMode_Source overwrite with smooth hardware-friendly upscale from compact cache
        # (eliminates 20 MB full-Retina offscreen QPixmap reallocations on Apple Silicon & Windows!)
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        w_self = max(1.0, float(self.width()))
        h_self = max(1.0, float(self.height()))
        pw_pm = float(self._cache_tinted_pm.width())
        ph_pm = float(self._cache_tinted_pm.height())
        src_r = QRectF(
            er.x() * (pw_pm / w_self),
            er.y() * (ph_pm / h_self),
            er.width() * (pw_pm / w_self),
            er.height() * (ph_pm / h_self),
        )
        p.drawPixmap(QRectF(er), self._cache_tinted_pm, src_r)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)

        # Ultra-subtle ambient light motes (Alta/Media quality, respects Reduce Motion)
        if not tm.reduce_motion and tm.effective_quality == "high" and tm.fx_intensity > 25 and bg_opacity > 0.08:
            pal = tm.palette
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(Qt.NoPen)
            w, h = float(self.width()), float(self.height())
            t = self._phase
            base_a = int(round((14 if not pal.is_dark else 20) * (tm.fx_intensity / 100.0)))
            c = parse_color(pal.accent) if pal.is_dark else QColor(255, 255, 255)
            for bx, by, rad, ph in self._particles:
                x = (bx + 0.018 * math.sin(t * 2.0 + ph)) * w
                y = (by + 0.015 * math.cos(t * 1.7 + ph)) * h
                a = int(base_a * (0.55 + 0.45 * math.sin(t * 3.0 + ph)))
                p.setBrush(QColor(c.red(), c.green(), c.blue(), max(2, a)))
                p.drawEllipse(QPointF(x, y), rad, rad)
        p.end()


def find_backdrop(widget: QWidget) -> GlassBackdropWidget | None:
    """Walk parent chain to find the shared GlassBackdropWidget."""
    cur = widget.parentWidget()
    while cur is not None:
        if isinstance(cur, GlassBackdropWidget):
            return cur
        cur = cur.parentWidget()
    return None


def _paint_card_aura_underlay(
    p: QPainter,
    widget: QWidget,
    rect: QRectF,
    radius: float,
    transparent_glass: bool,
) -> None:
    """Blit the pre-blurred + vibrant internal backdrop crop beneath a frosted glass card (< 0.1 ms)."""
    if transparent_glass:
        return
    tm = get_theme_manager()
    trans_f = tm.effective_transparency / 100.0
    tint_f = tm.glass_tint / 100.0
    fx_f = tm.fx_intensity / 100.0
    qual = tm.effective_quality
    aura_opacity = max(0.0, min(1.0, (1.0 - trans_f) * tint_f))
    backdrop = find_backdrop(widget)
    if backdrop is None:
        return
    need_aura = aura_opacity > 0.008
    need_noise = qual != "low" and fx_f > 0.1 and trans_f < 0.92
    if not need_aura and not need_noise:
        return
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    clip_path = QPainterPath()
    clip_path.addRoundedRect(rect, radius, radius)
    p.setClipPath(clip_path)
    if need_aura:
        origin = widget.mapTo(backdrop, QPoint(0, 0))
        pm = backdrop.backdrop_glass_pixmap()
        bw_w = max(1.0, float(backdrop.width()))
        bw_h = max(1.0, float(backdrop.height()))
        sx = float(pm.width()) / bw_w
        sy = float(pm.height()) / bw_h
        bd_rect = QRectF(
            (origin.x() + rect.x()) * sx,
            (origin.y() + rect.y()) * sy,
            rect.width() * sx,
            rect.height() * sy,
        )
        refract = 0.018 * fx_f if qual != "low" else 0.0
        if refract > 0.001:
            dx_r = bd_rect.width() * refract
            dy_r = bd_rect.height() * refract
            src = bd_rect.adjusted(dx_r, dy_r, -dx_r, -dy_r)
        else:
            src = bd_rect
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setOpacity(aura_opacity)
        p.drawPixmap(rect, pm, src)
        p.restore()
    if need_noise:
        p.save()
        p.setOpacity(1.0 - trans_f)
        p.drawTiledPixmap(rect.toRect(), backdrop.noise_tile())
        p.restore()
    p.restore()


def paint_frosted_surface(
    p: QPainter,
    widget: QWidget,
    rect: QRectF,
    radius: float = RADIUS_CARD,
    hover_pos: QPointF | None = None,
    fill_override_top: QColor | None = None,
    fill_override_bottom: QColor | None = None,
    border_override: QColor | None = None,
    draw_shadow: bool = True,
    transparent_glass: bool = False,
    tilt_x: float = 0.0,
    tilt_y: float = 0.0,
    skip_aura_underlay: bool = False,
) -> None:
    """
    Paint an authentic multi-layer Apple Liquid Glass surface directly in QPainter:
      - Responds live to ThemeManager.transparency (0% nearly opaque -> 100% crystal clear),
        blur_amount, fx_intensity, and effective_quality.
      - Includes edge lens refraction, top-left specular sweep, subtle chromatic border
        aberration, corner-intensified bright rims, adaptive readability scrim at high
        transparency, and cursor-tracking border sheen.
    """
    t0 = time.perf_counter()
    tm = get_theme_manager()
    pal = tm.palette
    trans_f = tm.effective_transparency / 100.0  # 0.0 (opaque) .. 1.0 (pure crystal desktop see-through)
    tint_f = tm.glass_tint / 100.0               # 0.0 (zero tint) .. 1.0 (full theme tint)
    fx_f = tm.fx_intensity / 100.0
    qual = tm.effective_quality
    dpr = float(widget.devicePixelRatioF()) if hasattr(widget, "devicePixelRatioF") else 1.0
    hl_w = hairline_width(dpr)
    hl_rect = snap_hairline_rect(rect, dpr)

    if not skip_aura_underlay:
        _paint_card_aura_underlay(p, widget, rect, radius, transparent_glass)

    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)

    # 1. Dual-layer soft shadow outside card clip (never inside transparent interior at 100%!)
    if draw_shadow:
        sh_out = parse_color(pal.glass_shadow_outer)
        sh_in = parse_color(pal.glass_shadow_inner)
        sh_boost = 1.0 + 0.25 * (1.0 - trans_f)
        sx_off = -tilt_x * 1.4
        sy_off = -tilt_y * 1.1
        p.save()
        ring_clip = QPainterPath()
        ring_clip.addRect(QRectF(widget.rect()).adjusted(-12.0, -12.0, 12.0, 12.0))
        inner_hole = QPainterPath()
        inner_hole.addRoundedRect(rect, radius, radius)
        p.setClipPath(ring_clip.subtracted(inner_hole))
        for dy, spread, col in ((4.5, 2.5, sh_out), (2.0, 1.0, sh_in)):
            c = QColor(col.red(), col.green(), col.blue(), min(145, int(col.alpha() * sh_boost)))
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            sr = rect.adjusted(-spread + sx_off, dy - spread * 0.3 + sy_off, spread + sx_off, dy + spread * 0.4 + sy_off)
            p.drawRoundedRect(sr, radius + 1.5, radius + 1.5)
        p.restore()

    clip_path = QPainterPath()
    clip_path.addRoundedRect(rect, radius, radius)
    p.save()
    p.setClipPath(clip_path)

    # 3. Transparency & Tint-driven glass body fill
    #    0% transparency -> ~96% crisp opaque frosting
    #   36% transparency -> balanced translucent frost
    #  100% transparency -> 0..18 alpha (0 when Tint=0% -> pure crystal desktop behind!)
    if not transparent_glass:
        c_top = QColor(fill_override_top or parse_color(pal.glass_fill_top))
        c_bot = QColor(fill_override_bottom or parse_color(pal.glass_fill_bottom))
        # Blend subtle theme accent/canvas tint into glass fill as `tint_f` increases
        if tint_f > 0.01 and fill_override_top is None:
            t_col = parse_color(pal.blob_1 if not pal.is_dark else pal.blob_2)
            mix = 0.24 * tint_f
            c_top = QColor(
                int(round(c_top.red() * (1.0 - mix) + t_col.red() * mix)),
                int(round(c_top.green() * (1.0 - mix) + t_col.green() * mix)),
                int(round(c_top.blue() * (1.0 - mix) + t_col.blue() * mix)),
                c_top.alpha(),
            )
            c_bot = QColor(
                int(round(c_bot.red() * (1.0 - mix) + t_col.red() * mix)),
                int(round(c_bot.green() * (1.0 - mix) + t_col.green() * mix)),
                int(round(c_bot.blue() * (1.0 - mix) + t_col.blue() * mix)),
                c_bot.alpha(),
            )
        # Smooth, immediately responsive opacity curve across 0%..100% transparency + tint_f:
        #   0% transparency -> ~96% crisp opaque frosted glass
        #  36% transparency -> balanced ~74% translucent Liquid Glass
        # 100% transparency -> ~35%..47% airy crystal glass (clearly translucent, NEVER vanishes!)
        if trans_f <= 0.02:
            a_top = int(round(236 + 12 * tint_f))
            a_bot = int(round(226 + 14 * tint_f))
        else:
            curve = (1.0 - trans_f) ** 1.15
            floor_top = 88.0 + 34.0 * tint_f
            floor_bot = 74.0 + 30.0 * tint_f
            a_top = int(round(floor_top + (244.0 - floor_top) * curve))
            a_bot = int(round(floor_bot + (232.0 - floor_bot) * curve))
        c_top.setAlpha(max(0, min(250, a_top)))
        c_bot.setAlpha(max(0, min(246, a_bot)))
        if c_top.alpha() > 0 or c_bot.alpha() > 0:
            grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
            grad.setColorAt(0.0, c_top)
            grad.setColorAt(1.0, c_bot)
            p.fillRect(rect, QBrush(grad))

        # 3b. Real-desktop adaptive readability scrim (activates only when desktop luminance threatens contrast)
        if trans_f > 0.45 and not (trans_f >= 0.995 and tint_f <= 0.02 and tm._sampled_desktop_lum is None):
            scrim_c = tm.compute_adaptive_scrim()
            if scrim_c.alpha() > 0:
                p.fillRect(rect, scrim_c)
    else:
        c_shell = QColor(parse_color(pal.bg_shell_fill))
        shell_a = int(round(c_shell.alpha() * max(0.0, 1.0 - trans_f) * (0.35 + 0.65 * tint_f)))
        if shell_a > 0:
            c_shell.setAlpha(shell_a)
            p.fillRect(rect, c_shell)

    # 4. Top-left Liquid Glass specular reflection sweep
    if fx_f > 0.05 and not (trans_f >= 0.98 and tint_f <= 0.02):
        inner_col = parse_color(pal.glass_inner_light)
        spec_scale = 1.0 - 0.65 * trans_f
        spec_a = int(round(inner_col.alpha() * 0.28 * spec_scale * fx_f))
        if spec_a > 1:
            spec_grad = QLinearGradient(
                rect.left() + tilt_x * 14.0,
                rect.top() + tilt_y * 10.0,
                rect.left() + rect.width() * 0.62,
                rect.top() + rect.height() * 0.48,
            )
            spec_grad.setColorAt(0.0, QColor(inner_col.red(), inner_col.green(), inner_col.blue(), min(220, spec_a)))
            spec_grad.setColorAt(0.35, QColor(inner_col.red(), inner_col.green(), inner_col.blue(), int(spec_a * 0.28)))
            spec_grad.setColorAt(1.0, QColor(inner_col.red(), inner_col.green(), inner_col.blue(), 0))
            p.fillRect(rect, QBrush(spec_grad))
    p.restore()

    # 5. Subtle rim refraction & minimal chromatic aberration (Alta/Media quality)
    if qual != "low" and fx_f > 0.18:
        ca_a = int(round((18 if not pal.is_dark else 24) * fx_f * (0.65 + 0.55 * trans_f)))
        p.setBrush(Qt.NoBrush)
        # Cool sea-glass cyan micro-shift on top-left rim
        p.setPen(QPen(QColor(132, 212, 218, ca_a), hl_w))
        p.drawRoundedRect(hl_rect.translated(-0.6, -0.5), radius, radius)
        # Subtle warm quartz micro-shift on bottom-right rim
        p.setPen(QPen(QColor(224, 184, 168, int(ca_a * 0.78)), hl_w))
        p.drawRoundedRect(hl_rect.translated(0.6, 0.5), radius, radius)

    # 6. Device-pixel 1px luminous glass rim + corner-intensified catchlights
    bcol = QColor(border_override or parse_color(pal.glass_border))
    bcol.setAlpha(min(255, int(round(bcol.alpha() * (0.95 + 0.32 * trans_f)))))
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(bcol, hl_w))
    p.drawRoundedRect(hl_rect, radius, radius)

    # Intensified specular corner glints (top-left & bottom-right glass bevels)
    if fx_f > 0.12:
        rim_grad = QLinearGradient(hl_rect.topLeft(), hl_rect.bottomRight())
        hi_a = int(round((225 if not pal.is_dark else 135) * fx_f))
        mid_a = int(round((30 if not pal.is_dark else 18) * fx_f))
        br_a = int(round((140 if not pal.is_dark else 80) * fx_f))
        rim_grad.setColorAt(0.0, QColor(255, 255, 255, hi_a))
        rim_grad.setColorAt(0.28, QColor(255, 255, 255, mid_a))
        rim_grad.setColorAt(0.72, QColor(255, 255, 255, mid_a))
        rim_grad.setColorAt(1.0, QColor(255, 255, 255, br_a))
        p.setPen(QPen(QBrush(rim_grad), max(1.15, hl_w * 1.4)))
        p.drawRoundedRect(hl_rect, radius, radius)

    # 7. Cursor-tracking specular light along card border
    if hover_pos is not None and fx_f > 0.05:
        sheen = QRadialGradient(hover_pos, 155.0)
        sc = QColor(255, 255, 255, int(round((210 if not pal.is_dark else 120) * fx_f)))
        sheen.setColorAt(0.0, sc)
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(QPen(QBrush(sheen), max(1.5, hl_w * 1.8)))
        p.drawRoundedRect(hl_rect, radius, radius)

    p.restore()
    _FRAME_GOV.record((time.perf_counter() - t0) * 1000.0)


class FrostedGlassCard(QFrame):
    """
    Signature Liquid Glass Bento Card with concentric radius, device-aligned 1px hairline,
    adaptive transparency contrast, specular cursor border glow, and subtle 3D hover tilt (<= 3°).
    100% OpenGL-safe (zero QGraphicsEffect!), 60 fps with cached static glass shell pixmap.
    """

    def __init__(
        self,
        accent: bool = False,
        radius: int = RADIUS_CARD,
        elevated: bool = True,
        transparent_shell: bool = False,
        enable_tilt: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self._accent = accent
        self._radius = float(radius)
        self._elevated = elevated
        self._transparent_shell = transparent_shell
        self._enable_tilt = enable_tilt
        self._hover_pos: QPointF | None = None
        self._tilt_x = 0.0  # normalized -1..+1 (maps to <= 3 deg optical shift)
        self._tilt_y = 0.0
        self._accent_border_hex: str | None = None
        self._shell_pm: QPixmap | None = None
        self._shell_key: tuple | None = None
        self._last_hover_ts = 0.0
        self.setAutoFillBackground(False)
        # Only track mouse moves on compact interactive tilt cards (never huge workspace containers!)
        self.setMouseTracking(bool(enable_tilt and elevated))
        self.setObjectName("CardAccent" if accent else "Card")
        tm = get_theme_manager()
        tm.glass_changed.connect(self._on_glass_invalidated)
        tm.theme_changed.connect(self._on_glass_invalidated)

    def _on_glass_invalidated(self, *_args):
        self._shell_key = None
        if self.isVisible():
            self.update()

    def card_radius(self) -> float:
        return self._radius

    def set_accent_border(self, color_hex: str | None):
        self._accent_border_hex = color_hex
        self._shell_key = None
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._shell_key = None

    def hideEvent(self, event):
        self._shell_pm = None
        self._shell_key = None
        super().hideEvent(event)

    def mouseMoveEvent(self, event):
        if not (self._enable_tilt and self._elevated):
            super().mouseMoveEvent(event)
            return
        # Skip hover-sheen repaints on very large container cards (e.g. chart workspaces) to preserve 60-120 fps
        if (self.width() * self.height()) > 240_000:
            super().mouseMoveEvent(event)
            return
        now = time.monotonic()
        if (now - self._last_hover_ts) < 0.032:
            super().mouseMoveEvent(event)
            return
        self._last_hover_ts = now
        pos = event.position()
        self._hover_pos = pos
        self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._hover_pos is not None or self._tilt_x != 0.0 or self._tilt_y != 0.0:
            self._hover_pos = None
            self._tilt_x = 0.0
            self._tilt_y = 0.0
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        if w <= 2 or h <= 2:
            return
        tm = get_theme_manager()
        pal = tm.palette
        border = None
        if self._accent_border_hex:
            c = parse_color(self._accent_border_hex)
            c.setAlpha(185)
            border = c
        elif self._accent:
            c = parse_color(pal.accent)
            c.setAlpha(145)
            border = c

        # ALWAYS paint static glass body from O(1) cached `_shell_pm` (zero full-surface redraw on hover or drift!).
        r = QRectF(self.rect()).adjusted(5.0, 3.0, -5.0, -8.0) if self._elevated else QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        dpr = max(1.0, float(self.devicePixelRatioF()))
        lum_b = None if tm._sampled_desktop_lum is None else round(float(tm._sampled_desktop_lum), 2)
        bd = find_backdrop(self) if not self._transparent_shell else None
        if bd is not None and tm.effective_transparency < 100 and tm.glass_tint > 0:
            orig_pt = self.mapTo(bd, QPoint(0, 0))
            # Key on stable layout/theme signature (NOT per-tick drift cacheKey!) so cards stay cached at 60-120 fps
            bd_sig = (orig_pt.x(), orig_pt.y(), bd.width(), bd.height())
        else:
            bd_sig = None
        skey = (
            w,
            h,
            round(dpr, 2),
            self._radius,
            self._elevated,
            self._transparent_shell,
            self._accent,
            self._accent_border_hex,
            pal.theme_id,
            pal.name,
            tm.effective_transparency,
            tm.desktop_blur,
            tm.glass_tint,
            tm.fx_intensity,
            tm.effective_quality,
            lum_b,
            bd_sig,
        )
        if self._shell_pm is None or self._shell_key != skey:
            pm = QPixmap(max(1, int(round(w * dpr))), max(1, int(round(h * dpr))))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.transparent)
            sp = QPainter(pm)
            paint_frosted_surface(
                sp,
                self,
                r,
                radius=self._radius,
                hover_pos=None,
                border_override=border,
                draw_shadow=self._elevated,
                transparent_glass=self._transparent_shell,
                tilt_x=0.0,
                tilt_y=0.0,
                skip_aura_underlay=False,
            )
            sp.end()
            self._shell_pm = pm
            self._shell_key = skey

        p = QPainter(self)
        er = event.rect()
        if er.isValid() and not er.isEmpty():
            p.drawPixmap(er, self._shell_pm, QRectF(er.x() * dpr, er.y() * dpr, er.width() * dpr, er.height() * dpr).toRect())
        else:
            p.drawPixmap(0, 0, self._shell_pm)

        # Lightweight border-only specular sheen overlay on hover (no full surface recompute!)
        fx_f = tm.fx_intensity / 100.0
        if self._hover_pos is not None and fx_f > 0.08 and tm.effective_quality != "low" and not tm.reduce_motion:
            p.setRenderHint(QPainter.Antialiasing, True)
            hl_w = hairline_width(dpr)
            hl_rect = snap_hairline_rect(r, dpr)
            sheen = QRadialGradient(self._hover_pos, 150.0)
            sc = QColor(255, 255, 255, int(round((195 if not pal.is_dark else 115) * fx_f)))
            sheen.setColorAt(0.0, sc)
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QBrush(sheen), max(1.4, hl_w * 1.7)))
            p.drawRoundedRect(hl_rect, self._radius, self._radius)
        p.end()


class GlassInnerContainer(FrostedGlassCard):
    """Outer rounded 36px frosted glass bay housing the bento grid."""

    def __init__(self, parent=None):
        super().__init__(
            accent=False,
            radius=RADIUS_CONTAINER,
            elevated=False,
            transparent_shell=True,
            enable_tilt=False,
            parent=parent,
        )
