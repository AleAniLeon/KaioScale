"""
KaioScale v3 Smart-Home Frosted Glass Navigation Architecture:
  - FloatingPillSidebar: Vertical floating frosted pill rail on the left with 6 uniform-stroke
    SVG icons and a pure-white shadowed circle that slides smoothly with spring easing (OutBack).
  - BottomPropellerPillBar: Floating bottom frosted pill bar ('F125_OPT_V2 | USA | B-004-2 | +')
    matching the smart-home room selector with sliding white active pill & floating circular '+' button.
  - AnimatedTabHost: Combines Left FloatingPillSidebar + Rounded 36px GlassInnerContainer +
    OpenGL-safe 60fps crossfade+24px slide transitions + BottomPropellerPillBar.
    Preserves QTabWidget-compatible API (.addTab, .count, .currentIndex, .setCurrentIndex).
"""
from __future__ import annotations

from PySide6.QtCore import (
    Qt,
    QEvent,
    QRectF,
    QPoint,
    QPointF,
    QTimer,
    Signal,
    QEasingCurve,
    QVariantAnimation,
    QPropertyAnimation,
    QParallelAnimationGroup,
)
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QStackedWidget,
    QLabel,
    QGraphicsOpacityEffect,
)

from src.ui.design_tokens import (
    DUR_MICRO_MS,
    DUR_VIEW_MS,
    TYPE_CAPTION,
    get_theme_manager,
    hairline_width,
    make_tabular_font,
    optical_baseline_y,
    parse_color,
    snap_hairline_rect,
)
from src.ui.glass_engine import GlassInnerContainer, paint_frosted_surface
from src.ui.components.icons import svg_icon


class _AnimatedGlassTooltip(QWidget):
    """
    Frosted-glass pill tooltip for FloatingPillSidebar icons with 140 ms OutCubic
    fade + 6 px horizontal slide-in (respects Reduce Motion, zero mouse interception).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._text = ""
        self._progress = 1.0
        self._anchor_pos = QPoint(0, 0)
        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_tick)
        self.hide()

    def text(self) -> str:
        return self._text

    def _on_tick(self, v):
        self._progress = float(v)
        dx = int(round((1.0 - self._progress) * -6.0))
        self.move(self._anchor_pos.x() + dx, self._anchor_pos.y())
        self.update()

    def show_for(self, btn: QWidget, text: str):
        host = btn.window()
        if host is None:
            return
        if self.parentWidget() is not host:
            self.setParent(host)
        self._text = text
        f = make_tabular_font(TYPE_CAPTION - 1, QFont.DemiBold)
        fm = QFontMetricsF(f)
        w = int(round(fm.horizontalAdvance(text) + 24.0))
        h = 30
        self.setFixedSize(w, h)
        top_left = btn.mapTo(host, QPoint(btn.width() + 10, (btn.height() - h) // 2))
        self._anchor_pos = top_left
        dur = get_theme_manager().duration(DUR_MICRO_MS)
        self._anim.stop()
        if dur <= 0:
            self._progress = 1.0
            self.move(self._anchor_pos)
        else:
            self._progress = 0.0
            self.move(self._anchor_pos.x() - 6, self._anchor_pos.y())
            self._anim.setDuration(dur)
            self._anim.setStartValue(0.0)
            self._anim.setEndValue(1.0)
            self._anim.start()
        self.show()
        self.raise_()
        self.update()

    def hide_tooltip(self):
        self._anim.stop()
        self.hide()

    def paintEvent(self, event):
        if not self._text:
            return
        pal = get_theme_manager().palette
        dpr = max(1.0, float(self.devicePixelRatioF()))
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setOpacity(max(0.0, min(1.0, self._progress)))
        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -2.0)
        rad = rect.height() * 0.5
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(18, 22, 34, 42 if not pal.is_dark else 96))
        p.drawRoundedRect(rect.translated(0.0, 1.5), rad, rad)
        bg = parse_color(pal.bg_toast)
        bg.setAlpha(242)
        p.setBrush(bg)
        p.setPen(QPen(parse_color(pal.glass_border), hairline_width(dpr)))
        p.drawRoundedRect(snap_hairline_rect(rect, dpr), rad, rad)
        f = make_tabular_font(TYPE_CAPTION - 1, QFont.DemiBold)
        p.setFont(f)
        fm = QFontMetricsF(f)
        p.setPen(parse_color(pal.text_primary))
        tw = fm.horizontalAdvance(self._text)
        tx = rect.center().x() - tw * 0.5
        by = optical_baseline_y(rect, fm, self._text)
        p.drawText(QPointF(tx, by), self._text)
        p.end()


class FloatingPillSidebar(QWidget):
    """
    Vertical floating frosted glass pill rail on the left with spring-sliding white circular badge.
    Exposes ._buttons with exact Italian labels preserved in accessible text/tooltips.
    """

    currentChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._buttons: list[QPushButton] = []
        self._labels: list[str] = []
        self._icon_names: list[str] = []
        self._current = 0
        self._circle_y = 8.0
        self._morph_t = 0.0
        self._glass_tip = _AnimatedGlassTooltip(self)

        self.setFixedWidth(64)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(8, 12, 8, 12)
        self._lay.setSpacing(10)
        self._lay.setAlignment(Qt.AlignTop | Qt.AlignHCenter)

        self._anim_y = QVariantAnimation(self)
        self._anim_y.setEasingCurve(QEasingCurve.OutBack)
        self._anim_y.valueChanged.connect(self._on_y)

        self._anim_m = QVariantAnimation(self)
        self._anim_m.setEasingCurve(QEasingCurve.InOutSine)
        self._anim_m.valueChanged.connect(self._on_m)

        self._grp = QParallelAnimationGroup(self)
        self._grp.addAnimation(self._anim_y)
        self._grp.addAnimation(self._anim_m)

        get_theme_manager().theme_changed.connect(self._on_theme_refresh)
        get_theme_manager().glass_changed.connect(self.update)

    def _on_theme_refresh(self, _p=None):
        self.refresh_theme()

    def _on_y(self, v):
        self._circle_y = float(v)
        self.update()

    def _on_m(self, v):
        self._morph_t = float(v)
        self.update()

    def add_item(self, label: str, icon_name: str = "") -> int:
        idx = len(self._buttons)
        btn = QPushButton("")
        btn.setFlat(True)
        btn.setFixedSize(46, 46)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFocusPolicy(Qt.StrongFocus)
        btn.setToolTip("")
        btn.setProperty("glass_tooltip", f"{label}  •  Ctrl+{idx + 1}")
        btn.setAccessibleName(label)
        # Store exact section label for tests & header sync while rendering clean icon-only rail
        btn.setProperty("section_label", label)
        btn.installEventFilter(self)
        btn.clicked.connect(lambda _c=False, i=idx: self.set_current_index(i))
        self._lay.addWidget(btn, 0, Qt.AlignHCenter)
        self._buttons.append(btn)
        self._labels.append(label)
        self._icon_names.append(icon_name)
        self.refresh_theme()
        return idx

    def section_labels(self) -> list[str]:
        return list(self._labels)

    def eventFilter(self, watched, event):
        if watched in self._buttons:
            et = event.type()
            if et == QEvent.Enter:
                tip_txt = str(watched.property("glass_tooltip") or "")
                if tip_txt:
                    self._glass_tip.show_for(watched, tip_txt)
            elif et in (QEvent.Leave, QEvent.MouseButtonPress, QEvent.Hide):
                self._glass_tip.hide_tooltip()
        return super().eventFilter(watched, event)

    def refresh_theme(self):
        pal = get_theme_manager().palette
        for i, btn in enumerate(self._buttons):
            active = (i == self._current)
            ic_col = "#1E1F28" if active else pal.text_secondary
            btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; border-radius: 23px; padding: 0px; }}"
                f"QPushButton:focus {{ border: 2px solid {pal.border_focus}; }}"
            )
            ic = self._icon_names[i]
            if ic:
                btn.setIcon(svg_icon(ic, ic_col, 20))
                btn.setIconSize(btn.size() * 0.46)
        self.update()

    def set_current_index(self, idx: int, animate: bool = True):
        if idx < 0 or idx >= len(self._buttons):
            return
        changed = (idx != self._current)
        self._current = idx
        self.refresh_theme()
        b = self._buttons[idx]
        ty = float(b.geometry().center().y())
        dur = get_theme_manager().duration(280) if (animate and changed) else 0
        if dur <= 0 or b.height() <= 0:
            self._circle_y = ty
            self._morph_t = 0.0
            self.update()
        else:
            self._grp.stop()
            self._anim_y.setDuration(dur)
            self._anim_y.setStartValue(self._circle_y)
            self._anim_y.setEndValue(ty)
            self._anim_m.setDuration(dur)
            self._anim_m.setStartValue(0.0)
            self._anim_m.setEndValue(1.0)
            self._grp.start()
        if changed:
            self.currentChanged.emit(idx)

    def _snap(self):
        if 0 <= self._current < len(self._buttons):
            b = self._buttons[self._current]
            if b.height() > 0:
                self._circle_y = float(b.geometry().center().y())
                self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._snap()

    def showEvent(self, event):
        super().showEvent(event)
        self._snap()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # Frosted vertical pill container matching left sidebar in reference
        rail_h = max(100.0, float(self.sizeHint().height()))
        rail_rect = QRectF(3.0, 2.0, self.width() - 6.0, min(self.height() - 4.0, rail_h + 6.0))
        paint_frosted_surface(
            p,
            self,
            rail_rect,
            radius=(self.width() - 6.0) * 0.5,
            draw_shadow=True,
            transparent_glass=False,
        )

        # Sliding liquid droplet white circle (vertical squash & stretch during motion!)
        if self._buttons:
            import math as _m
            stretch = _m.sin(_m.pi * self._morph_t)
            cx = self.width() * 0.5
            rx = 22.0 * (1.0 - 0.13 * stretch)
            ry = 22.0 * (1.0 + 0.24 * stretch)
            circle = QRectF(cx - rx, self._circle_y - ry, rx * 2.0, ry * 2.0)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(40, 48, 84, 30 if not pal.is_dark else 84))
            p.drawRoundedRect(circle.translated(0, 2.5), rx, rx)
            p.setBrush(QColor("#FFFFFF"))
            p.drawRoundedRect(circle, rx, rx)
        p.end()


# Backward-compatible name alias
AppleSegmentedNav = FloatingPillSidebar


class BottomPropellerPillBar(QWidget):
    """
    Floating Bottom Pill Propeller Selector supporting up to 8 propellers simultaneously:
      [ (F125_OPT_V2)  USA  B-004-2  Custom1  Custom2 ... (max 8) ]  (+)
    Right-click any pill (when >1 present) to remove it from the dock & comparison.
    """

    MAX_SLOTS = 8
    DEFAULT_REFS: tuple[tuple[str, str], ...] = (
        ("F125_OPT_V2", "F125_OPT_V2.step"),
        ("USA", "USA.stp"),
        ("B-004-2", "B-004-2.stp"),
    )

    propeller_selected = Signal(str)  # filename or path
    propeller_removed = Signal(str, str)  # (label, key)
    add_file_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[tuple[str, str]] = list(self.DEFAULT_REFS)
        self._buttons: list[QPushButton] = []
        self._current = 0
        self._pill_x = 6.0
        self._pill_w = 110.0

        self.setFixedHeight(54)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 2, 0, 2)
        outer.setSpacing(12)
        outer.addStretch()

        self._bar_box = QWidget()
        self._bar_box.setFixedHeight(48)
        self._bar_box.installEventFilter(self)
        self._bar_lay = QHBoxLayout(self._bar_box)
        self._bar_lay.setContentsMargins(6, 5, 6, 5)
        self._bar_lay.setSpacing(4)

        self._btn_add = QPushButton("")
        self._btn_add.setFixedSize(44, 44)
        self._btn_add.setCursor(Qt.PointingHandCursor)
        self._btn_add.setToolTip(f"Carica un file elica personalizzato (.stp / .step / .stl) — max {self.MAX_SLOTS}")
        self._btn_add.clicked.connect(self.add_file_clicked.emit)

        outer.addWidget(self._bar_box)
        outer.addWidget(self._btn_add)
        outer.addStretch()

        self._ax = QVariantAnimation(self)
        self._ax.setEasingCurve(QEasingCurve.OutBack)
        self._ax.valueChanged.connect(self._on_x)

        self._aw = QVariantAnimation(self)
        self._aw.setEasingCurve(QEasingCurve.OutCubic)
        self._aw.valueChanged.connect(self._on_w)

        self._grp = QParallelAnimationGroup(self)
        self._grp.addAnimation(self._ax)
        self._grp.addAnimation(self._aw)

        self._rebuild_buttons()
        get_theme_manager().theme_changed.connect(self._on_theme_refresh)
        get_theme_manager().glass_changed.connect(self.update)

    @staticmethod
    def _norm_key(name: str, key: str = "") -> tuple[str, str]:
        import os as _os
        n = str(name or "").strip().lower()
        k = str(key or "").strip()
        if k.lower().startswith("builtin://"):
            k = k[len("builtin://"):]
        k_base = _os.path.splitext(_os.path.basename(k))[0].lower() if k else ""
        return n, k_base

    def count(self) -> int:
        return len(self._items)

    def _find_index(self, prop_name: str, source_path: str = "") -> int:
        n_target, k_target = self._norm_key(prop_name, source_path)
        sp_norm = str(source_path or "").strip().lower()
        for idx, (lbl, key) in enumerate(self._items):
            n_cur, k_cur = self._norm_key(lbl, key)
            if sp_norm and sp_norm == str(key or "").strip().lower():
                return idx
            if n_target and (n_target == n_cur or n_target == k_cur):
                return idx
            if k_target and (k_target == n_cur or k_target == k_cur):
                return idx
        return -1

    def has_propeller(self, prop_name: str, source_path: str = "") -> bool:
        return self._find_index(prop_name, source_path) >= 0

    def is_full_for(self, prop_name: str, source_path: str = "") -> bool:
        return len(self._items) >= self.MAX_SLOTS and not self.has_propeller(prop_name, source_path)

    def _on_theme_refresh(self, _p=None):
        self.refresh_theme()

    def _on_x(self, v):
        self._pill_x = float(v)
        self.update()

    def _on_w(self, v):
        self._pill_w = float(v)
        self.update()

    def _rebuild_buttons(self):
        for b in self._buttons:
            self._bar_lay.removeWidget(b)
            b.deleteLater()
        self._buttons.clear()

        n = len(self._items)
        max_len = 18 if n <= 4 else (14 if n <= 6 else 11)
        for idx, (label, key) in enumerate(self._items):
            disp = label if len(label) <= max_len else (label[: max_len - 1] + "…")
            b = QPushButton(disp)
            b.setFlat(True)
            b.setFixedHeight(38)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.StrongFocus)
            b.setToolTip(f"{label}\nClic: seleziona  •  Clic destro: rimuovi dalla barra")
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(
                lambda pos, i=idx, btn=b: self._show_pill_context_menu(i, btn.mapToGlobal(pos))
            )
            b.clicked.connect(lambda _c=False, i=idx, k=key: self._on_btn_clicked(i, k))
            self._bar_lay.addWidget(b)
            self._buttons.append(b)
        self._btn_add.setToolTip(
            f"Carica un file elica personalizzato ({n}/{self.MAX_SLOTS})"
            if n < self.MAX_SLOTS
            else f"Barra piena ({n}/{self.MAX_SLOTS}): rimuovi un'elica dal confronto per aggiungerne un'altra"
        )
        self.refresh_theme()
        self._bar_lay.activate()
        self._bar_box.adjustSize()
        if self.layout() is not None:
            self.layout().activate()
        self._snap()
        QTimer.singleShot(0, self._snap)

    def _show_pill_context_menu(self, idx: int, global_pos):
        if len(self._items) <= 1 or not (0 <= idx < len(self._items)):
            return
        from PySide6.QtWidgets import QMenu
        lbl, key = self._items[idx]
        menu = QMenu(self)
        act_rem = menu.addAction(f"Rimuovi '{lbl}' dalla barra e dal confronto")
        chosen = menu.exec(global_pos)
        if chosen is act_rem:
            self.remove_propeller(lbl, key)
            self.propeller_removed.emit(lbl, key)

    def eventFilter(self, watched, event):
        if watched is self._bar_box and event.type() in (QEvent.Resize, QEvent.Move, QEvent.LayoutRequest):
            if self._grp.state() != QParallelAnimationGroup.Running:
                self._snap()
        return super().eventFilter(watched, event)

    def _on_btn_clicked(self, idx: int, key: str):
        self.set_active_index(idx, animate=True)
        self.propeller_selected.emit(key)

    def sync_active_propeller(self, prop_name: str, source_path: str = "") -> bool:
        """
        Highlight matching chip or append a new chip up to MAX_SLOTS (8).
        Returns True if selected/added, False if the dock is already full (8/8).
        """
        existing = self._find_index(prop_name, source_path)
        if existing >= 0:
            self.set_active_index(existing, animate=True)
            return True
        if len(self._items) >= self.MAX_SLOTS:
            return False
        self._items.append((str(prop_name), source_path or str(prop_name)))
        new_idx = len(self._items) - 1
        self._current = new_idx
        self._rebuild_buttons()
        self.set_active_index(new_idx, animate=False)
        QTimer.singleShot(0, self._snap)
        return True

    def remove_propeller(self, prop_name: str, source_path: str = "") -> bool:
        """Remove a propeller pill from the dock (keeping at least 1 item)."""
        if len(self._items) <= 1:
            return False
        idx = self._find_index(prop_name, source_path)
        if idx < 0:
            return False
        self._items.pop(idx)
        if self._current >= len(self._items):
            self._current = len(self._items) - 1
        elif idx < self._current:
            self._current = max(0, self._current - 1)
        self._rebuild_buttons()
        self.set_active_index(self._current, animate=False)
        QTimer.singleShot(0, self._snap)
        return True

    def reset_to_defaults(self, keep_active: tuple[str, str] | None = None):
        """Restore the 3 built-in reference pills (optionally preserving the currently active custom propeller)."""
        self._items = list(self.DEFAULT_REFS)
        self._current = 0
        if keep_active is not None:
            nm, sp = keep_active
            if nm and not self.has_propeller(nm, sp):
                self._items.append((nm, sp or nm))
                self._current = len(self._items) - 1
            elif nm:
                self._current = max(0, self._find_index(nm, sp))
        self._rebuild_buttons()
        self.set_active_index(self._current, animate=False)
        QTimer.singleShot(0, self._snap)

    def set_active_index(self, idx: int, animate: bool = True):
        if idx < 0 or idx >= len(self._buttons):
            return
        self._current = idx
        self.refresh_theme()
        b = self._buttons[idx]
        origin = b.mapTo(self, QPoint(0, 0))
        tx, tw = float(origin.x()), float(b.width())
        dur = get_theme_manager().duration(260) if animate else 0
        if dur <= 0 or tw <= 0:
            self._pill_x, self._pill_w = tx, max(tw, 64.0)
            self.update()
        else:
            self._grp.stop()
            self._ax.setDuration(dur)
            self._ax.setStartValue(self._pill_x)
            self._ax.setEndValue(tx)
            self._aw.setDuration(dur)
            self._aw.setStartValue(self._pill_w)
            self._aw.setEndValue(tw)
            self._grp.start()

    def _snap(self):
        if 0 <= self._current < len(self._buttons):
            b = self._buttons[self._current]
            if b.width() > 0:
                origin = b.mapTo(self, QPoint(0, 0))
                self._pill_x, self._pill_w = float(origin.x()), float(b.width())
                self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._snap()

    def showEvent(self, event):
        super().showEvent(event)
        self._snap()

    def refresh_theme(self):
        pal = get_theme_manager().palette
        n = len(self._buttons)
        pad_x = 18 if n <= 4 else (12 if n <= 6 else 9)
        fsize = 13 if n <= 4 else (12 if n <= 6 else 11)
        for i, btn in enumerate(self._buttons):
            active = (i == self._current)
            fg = "#1E1F28" if active else pal.text_secondary
            btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; border-radius: 19px; "
                f"padding: 0px {pad_x}px; font-weight: {700 if active else 600}; font-size: {fsize}px; color: {fg}; }}"
                f"QPushButton:hover {{ color: {fg if active else pal.text_primary}; }}"
            )
        bg_add = "#FFFFFF" if not pal.is_dark else "#2B304A"
        fg_add = "#1E1F28" if not pal.is_dark else "#F4F5FA"
        self._btn_add.setIcon(svg_icon("plus", fg_add, 18))
        self._btn_add.setStyleSheet(
            f"QPushButton {{ background-color: {bg_add}; border: 1px solid {pal.border_card}; "
            f"border-radius: 22px; padding: 0px; }}"
            f"QPushButton:hover {{ border-color: {pal.accent}; }}"
        )
        self.update()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # Frosted pill bar behind the propeller items
        bar_pos = self._bar_box.mapTo(self, QPoint(0, 0))
        bar_rect = QRectF(bar_pos.x(), bar_pos.y(), self._bar_box.width(), self._bar_box.height())
        paint_frosted_surface(
            p,
            self,
            bar_rect,
            radius=bar_rect.height() * 0.5,
            draw_shadow=True,
            transparent_glass=False,
        )

        # Pure white elevated sliding pill behind active propeller (strictly clipped inside bar_rect)
        if self._buttons and self._pill_w > 10 and bar_rect.width() > 16:
            p.save()
            clip = QPainterPath()
            clip.addRoundedRect(bar_rect.adjusted(2.0, 2.0, -2.0, -2.0), max(1.0, (bar_rect.height() - 4.0) * 0.5), max(1.0, (bar_rect.height() - 4.0) * 0.5))
            p.setClipPath(clip)
            pill = QRectF(self._pill_x, bar_rect.top() + 5.0, self._pill_w, bar_rect.height() - 10.0)
            pr = pill.height() * 0.5
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(40, 48, 84, 28 if not pal.is_dark else 80))
            p.drawRoundedRect(pill.translated(0, 2.0), pr, pr)
            p.setBrush(QColor("#FFFFFF"))
            p.drawRoundedRect(pill, pr, pr)
            p.restore()
        p.end()


class AnimatedTabHost(QWidget):
    """
    Combines:
      - Left FloatingPillSidebar (6 sections)
      - Center 36px rounded GlassInnerContainer wrapping QStackedWidget (crossfade + 24px slide)
      - Bottom floating BottomPropellerPillBar
    Exposes standard QTabWidget-compatible API (.addTab, .count, .currentIndex, .setCurrentIndex).
    """

    currentChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._nav = FloatingPillSidebar()
        self._bottom_bar = BottomPropellerPillBar()
        self._stack = QStackedWidget()
        self._overlay: QLabel | None = None
        self._trans_grp: QParallelAnimationGroup | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 4, 18, 8)
        root.setSpacing(10)

        mid = QHBoxLayout()
        mid.setSpacing(14)

        # Left floating pill sidebar + bottom-left free slot hosting RoxAI orb (shown ONLY in Telemetrie)
        from src.ui.widgets.rox_ai_panel import RoxAiOrbButton

        self._rox_ai_btn = RoxAiOrbButton(self)
        self._rox_ai_btn.hide()

        side_col = QVBoxLayout()
        side_col.setContentsMargins(0, 12, 0, 10)
        side_col.addWidget(self._nav, 0, Qt.AlignTop | Qt.AlignHCenter)
        side_col.addStretch(1)
        side_col.addWidget(self._rox_ai_btn, 0, Qt.AlignBottom | Qt.AlignHCenter)
        mid.addLayout(side_col)

        # Large frosted inner container (36px radius, 12px pad -> 24px concentric bento cards!)
        self._inner_bay = GlassInnerContainer()
        bay_l = QVBoxLayout(self._inner_bay)
        bay_l.setContentsMargins(12, 12, 12, 12)
        bay_l.setSpacing(0)
        bay_l.addWidget(self._stack, 1)
        mid.addWidget(self._inner_bay, 1)

        root.addLayout(mid, 1)
        root.addWidget(self._bottom_bar)

        self._nav.currentChanged.connect(self._transition_to)

    @property
    def nav(self) -> FloatingPillSidebar:
        return self._nav

    @property
    def bottom_bar(self) -> BottomPropellerPillBar:
        return self._bottom_bar

    @property
    def rox_ai_button(self):
        return self._rox_ai_btn

    def addTab(self, widget: QWidget, label: str, icon_name: str = "") -> int:
        idx = self._stack.addWidget(widget)
        self._nav.add_item(label, icon_name=icon_name)
        if idx == 0:
            self._nav.set_current_index(0, animate=False)
        return idx

    def count(self) -> int:
        return self._stack.count()

    def currentIndex(self) -> int:
        return self._stack.currentIndex()

    def currentWidget(self) -> QWidget:
        return self._stack.currentWidget()

    def setCurrentIndex(self, idx: int):
        if idx < 0 or idx >= self._stack.count():
            return
        self._nav.set_current_index(idx, animate=True)

    def _cleanup_overlay(self):
        if self._overlay is not None:
            self._overlay.deleteLater()
            self._overlay = None

    def _transition_to(self, next_idx: int):
        old_idx = self._stack.currentIndex()
        if old_idx == next_idx:
            return
        dur = get_theme_manager().duration(DUR_VIEW_MS)
        if dur <= 0 or not self._stack.isVisible() or self._stack.width() < 50:
            self._stack.setCurrentIndex(next_idx)
            self.currentChanged.emit(next_idx)
            return

        old_pm = self._stack.currentWidget().grab()
        # Subtle blur-out effect on outgoing frame via fast smooth downscale->upscale (<1.5ms!)
        if get_theme_manager().effective_quality != "low" and old_pm.width() > 64:
            tiny = old_pm.scaled(
                max(32, old_pm.width() // 6),
                max(32, old_pm.height() // 6),
                Qt.IgnoreAspectRatio,
                Qt.SmoothTransformation,
            )
            old_pm = tiny.scaled(old_pm.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self._cleanup_overlay()
        self._stack.setCurrentIndex(next_idx)
        direction = 1 if next_idx > old_idx else -1

        ov = QLabel(self._stack)
        ov.setPixmap(old_pm)
        ov.setGeometry(0, 0, self._stack.width(), self._stack.height())
        ov.show()
        ov.raise_()
        self._overlay = ov

        op_old = QGraphicsOpacityEffect(ov)
        op_old.setOpacity(1.0)
        ov.setGraphicsEffect(op_old)

        new_w = self._stack.currentWidget()
        has_gl_child = any(c.__class__.__name__ == "_OpenGLPropCanvas" for c in new_w.findChildren(QWidget))

        a_old_op = QPropertyAnimation(op_old, b"opacity")
        a_old_op.setDuration(dur)
        a_old_op.setStartValue(1.0)
        a_old_op.setEndValue(0.0)
        a_old_op.setEasingCurve(QEasingCurve.OutCubic)

        a_old_pos = QPropertyAnimation(ov, b"pos")
        a_old_pos.setDuration(dur)
        a_old_pos.setStartValue(QPoint(0, 0))
        a_old_pos.setEndValue(QPoint(-24 * direction, 0))
        a_old_pos.setEasingCurve(QEasingCurve.OutCubic)

        grp = QParallelAnimationGroup(self)
        grp.addAnimation(a_old_op)
        grp.addAnimation(a_old_pos)

        if not has_gl_child:
            op_new = QGraphicsOpacityEffect(new_w)
            op_new.setOpacity(0.0)
            new_w.setGraphicsEffect(op_new)
            a_new_op = QPropertyAnimation(op_new, b"opacity")
            a_new_op.setDuration(dur)
            a_new_op.setStartValue(0.0)
            a_new_op.setEndValue(1.0)
            a_new_op.setEasingCurve(QEasingCurve.OutCubic)
            grp.addAnimation(a_new_op)

        def _done():
            self._cleanup_overlay()
            if not has_gl_child:
                new_w.setGraphicsEffect(None)

        grp.finished.connect(_done)
        self._trans_grp = grp
        grp.start()
        self.currentChanged.emit(next_idx)
