"""
Apple HIG Animated Segmented Control Navigation & Smooth Crossfade+Slide View Host.
Preserves QTabWidget-compatible API (addTab, count, currentIndex, setCurrentIndex)
while delivering a 60 fps sliding pill indicator and 24px crossfade+slide view transition.
"""
from __future__ import annotations

from PySide6.QtCore import (
    Qt,
    QRectF,
    QPoint,
    Signal,
    QEasingCurve,
    QVariantAnimation,
    QPropertyAnimation,
    QParallelAnimationGroup,
)
from PySide6.QtGui import QColor, QPainter, QBrush, QPen, QFont, QPixmap
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QStackedWidget,
    QLabel,
    QGraphicsOpacityEffect,
)

from src.ui.design_tokens import get_theme_manager, parse_color, DUR_VIEW_MS
from src.ui.components.icons import svg_icon


class AppleSegmentedNav(QWidget):
    """Apple-style segmented control with smooth sliding pill indicator and SF-like SVG icons."""

    currentChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._buttons: list[QPushButton] = []
        self._icon_names: list[str] = []
        self._current = 0
        self._pill_x = 4.0
        self._pill_w = 100.0

        self.setFixedHeight(44)
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(4, 4, 4, 4)
        self._lay.setSpacing(4)

        self._anim_x = QVariantAnimation(self)
        self._anim_x.setEasingCurve(QEasingCurve.InOutCubic)
        self._anim_x.valueChanged.connect(self._on_x)

        self._anim_w = QVariantAnimation(self)
        self._anim_w.setEasingCurve(QEasingCurve.InOutCubic)
        self._anim_w.valueChanged.connect(self._on_w)

        self._grp = QParallelAnimationGroup(self)
        self._grp.addAnimation(self._anim_x)
        self._grp.addAnimation(self._anim_w)

        get_theme_manager().theme_changed.connect(lambda _p: self.refresh_theme())

    def _on_x(self, v):
        self._pill_x = float(v)
        self.update()

    def _on_w(self, v):
        self._pill_w = float(v)
        self.update()

    def add_item(self, label: str, icon_name: str = "") -> int:
        idx = len(self._buttons)
        btn = QPushButton(label)
        btn.setFlat(True)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setCheckable(False)
        btn.setFocusPolicy(Qt.StrongFocus)
        btn.clicked.connect(lambda _c=False, i=idx: self.set_current_index(i))
        self._lay.addWidget(btn)
        self._buttons.append(btn)
        self._icon_names.append(icon_name)
        self.refresh_theme()
        return idx

    def refresh_theme(self):
        pal = get_theme_manager().palette
        for i, btn in enumerate(self._buttons):
            active = (i == self._current)
            fg = pal.text_primary if active else pal.text_secondary
            btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; border-radius: 10px; "
                f"padding: 6px 14px; font-weight: {700 if active else 600}; font-size: 13px; color: {fg}; }}"
                f"QPushButton:hover {{ color: {pal.text_primary}; }}"
                f"QPushButton:focus {{ border: 1.5px solid {pal.border_focus}; }}"
            )
            ic = self._icon_names[i]
            if ic:
                btn.setIcon(svg_icon(ic, pal.accent if active else pal.text_muted, 15))
        self.update()

    def set_current_index(self, idx: int, animate: bool = True):
        if idx < 0 or idx >= len(self._buttons):
            return
        if idx == self._current:
            self._snap_pill()
            return
        self._current = idx
        self.refresh_theme()
        target_btn = self._buttons[idx]
        tx, tw = float(target_btn.x()), float(target_btn.width())
        dur = get_theme_manager().duration(260) if animate else 0
        if dur <= 0 or tw <= 0:
            self._pill_x, self._pill_w = tx, max(tw, 80.0)
            self.update()
        else:
            self._grp.stop()
            self._anim_x.setDuration(dur)
            self._anim_x.setStartValue(self._pill_x)
            self._anim_x.setEndValue(tx)
            self._anim_w.setDuration(dur)
            self._anim_w.setStartValue(self._pill_w)
            self._anim_w.setEndValue(tw)
            self._grp.start()
        self.currentChanged.emit(idx)

    def _snap_pill(self):
        if 0 <= self._current < len(self._buttons):
            b = self._buttons[self._current]
            if b.width() > 0:
                self._pill_x = float(b.x())
                self._pill_w = float(b.width())
                self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._snap_pill()

    def showEvent(self, event):
        super().showEvent(event)
        self._snap_pill()

    def paintEvent(self, event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # Outer segmented track
        track = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setPen(QPen(parse_color(pal.border_subtle), 1.0))
        p.setBrush(QBrush(QColor(pal.bg_control if pal.is_dark else "#E5E6EC")))
        p.drawRoundedRect(track, 13.0, 13.0)

        # Sliding elevated active pill
        if self._buttons:
            pill = QRectF(self._pill_x, 4.0, max(20.0, self._pill_w), self.height() - 8.0)
            # Soft shadow
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 42 if pal.is_dark else 20))
            p.drawRoundedRect(pill.translated(0, 1.5), 10.0, 10.0)
            p.setPen(QPen(parse_color(pal.border_card), 1.0))
            p.setBrush(QBrush(QColor(pal.bg_card_hover if pal.is_dark else "#FFFFFF")))
            p.drawRoundedRect(pill, 10.0, 10.0)
        p.end()


class AnimatedTabHost(QWidget):
    """
    Combines AppleSegmentedNav + QStackedWidget with smooth 60fps crossfade + 24px horizontal slide.
    Exposes standard QTabWidget-compatible methods (.addTab, .count, .currentIndex, .setCurrentIndex).
    """

    currentChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._nav = AppleSegmentedNav()
        self._stack = QStackedWidget()
        self._overlay: QLabel | None = None
        self._trans_grp: QParallelAnimationGroup | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 8)
        lay.setSpacing(10)

        nav_row = QHBoxLayout()
        nav_row.addStretch()
        nav_row.addWidget(self._nav)
        nav_row.addStretch()
        lay.addLayout(nav_row)
        lay.addWidget(self._stack, 1)

        self._nav.currentChanged.connect(self._transition_to)

    @property
    def nav(self) -> AppleSegmentedNav:
        return self._nav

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

        # Snapshot outgoing page to pixmap overlay for tear-free 60fps crossfade + 24px slide
        old_pm = self._stack.currentWidget().grab()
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
        # BUG A1 FIX: Never apply QGraphicsOpacityEffect to a page hosting a QOpenGLWidget!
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
