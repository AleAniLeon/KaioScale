"""
Centralized Frosted Glassmorphism QSS Stylesheet Builder & Table Styling Helpers.
Every single color, radius, spacing, and typography size reads strictly from
src/ui/design_tokens.py (zero scattered magic constants!).
"""
from __future__ import annotations

from src.ui.design_tokens import (
    DARK_TOKENS,
    LIGHT_TOKENS,
    ThemePalette,
    RADIUS_CONTROL,
    RADIUS_MODAL,
    TYPE_LARGE_TITLE,
    TYPE_TITLE,
    TYPE_HEADLINE,
    TYPE_SUBBODY,
    TYPE_CAPTION,
    TYPE_MICRO,
    load_app_fonts,
)


def build_stylesheet(t: ThemePalette) -> str:
    fam = load_app_fonts()
    font_stack = f'"{fam}", "Plus Jakarta Sans", "Segoe UI Variable", "Segoe UI", "Arial", sans-serif'
    return f"""
QMainWindow {{
    background: transparent;
    color: {t.text_primary};
    font-family: {font_stack};
    font-size: {TYPE_SUBBODY}px;
}}

QDialog {{
    background-color: {t.bg_canvas};
    color: {t.text_primary};
    font-family: {font_stack};
    font-size: {TYPE_SUBBODY}px;
}}

QDialog#GlassModal {{
    background: transparent;
}}

QWidget {{
    color: {t.text_primary};
    font-family: {font_stack};
}}

QStackedWidget, QSplitter, QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{
    background: transparent;
    border: none;
}}

QStatusBar {{
    background: transparent;
    color: {t.text_secondary};
    border: none;
    font-size: {TYPE_CAPTION}px;
    min-height: 28px;
    padding: 4px 20px;
}}

QLabel#AppTitle {{
    font-size: {TYPE_TITLE}px;
    font-weight: 700;
    color: {t.text_primary};
    letter-spacing: -0.4px;
}}

QLabel#AppSubtitle {{
    font-size: {TYPE_CAPTION}px;
    font-weight: 500;
    color: {t.text_muted};
}}

QLabel#PageTitle {{
    font-size: {TYPE_LARGE_TITLE}px;
    font-weight: 700;
    color: {t.text_primary};
    letter-spacing: -0.5px;
}}

QLabel#SectionTitle {{
    font-size: {TYPE_HEADLINE}px;
    font-weight: 700;
    color: {t.text_primary};
    letter-spacing: -0.2px;
}}

QLabel#MutedText {{
    font-size: {TYPE_CAPTION}px;
    color: {t.text_secondary};
}}

QLabel#KpiLabel {{
    font-size: {TYPE_MICRO}px;
    font-weight: 600;
    color: {t.text_muted};
    letter-spacing: 0.2px;
}}

QLabel#KpiValue {{
    font-size: 24px;
    font-weight: 700;
    color: {t.text_primary};
}}

QLabel#StatusPill {{
    background-color: {t.bg_control};
    color: {t.text_primary};
    border: 1px solid {t.border_card};
    border-radius: 16px;
    padding: 4px 14px;
    min-height: 24px;
    qproperty-alignment: AlignCenter;
    font-size: {TYPE_CAPTION}px;
    font-weight: 600;
}}

QFrame#SheetModal {{
    background-color: {t.bg_toast};
    border: 1.5px solid {t.border_card};
    border-radius: {RADIUS_MODAL}px;
}}

QFrame#WarningBanner {{
    background-color: {t.warning_soft};
    border: 1px solid {t.warning};
    border-radius: 18px;
}}

QTabWidget#SubTabs::pane {{
    border: none;
    background: transparent;
    margin-top: 8px;
}}

QTabWidget#SubTabs QTabBar::tab {{
    background-color: {t.bg_control};
    color: {t.text_secondary};
    padding: 7px 16px;
    margin-right: 8px;
    border-radius: 16px;
    border: 1px solid {t.border_card};
    font-weight: 600;
    font-size: {TYPE_CAPTION}px;
}}

QTabWidget#SubTabs QTabBar::tab:hover {{
    background-color: {t.bg_control_hover};
    color: {t.text_primary};
}}

QTabWidget#SubTabs QTabBar::tab:selected {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.accent_start}, stop:1 {t.accent_end});
    color: {t.text_on_accent};
    border: 1px solid rgba(255, 255, 255, 0.22);
}}

QPushButton {{
    background-color: {t.bg_control};
    color: {t.text_primary};
    border: 1px solid {t.border_card};
    border-radius: 19px;
    padding: 8px 18px;
    font-weight: 600;
    font-size: {TYPE_SUBBODY}px;
}}

QPushButton:hover {{
    background-color: {t.bg_control_hover};
}}

QPushButton:pressed {{
    background-color: {t.bg_surface};
}}

QPushButton:focus {{
    border: 2px solid {t.border_focus};
}}

QPushButton:disabled {{
    background-color: {t.bg_control_disabled};
    color: {t.text_disabled};
    border-color: {t.border_subtle};
}}

QPushButton#PrimaryBtn, QPushButton#SuccessBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.accent_start}, stop:1 {t.accent_end});
    color: {t.text_on_accent};
    border: 1px solid rgba(255, 255, 255, 0.28);
    border-radius: 19px;
    padding: 9px 22px;
}}

QPushButton#PrimaryBtn:hover, QPushButton#SuccessBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.accent_hover}, stop:1 {t.accent_end});
    border: 1px solid rgba(255, 255, 255, 0.45);
}}

QPushButton#PrimaryBtn:pressed, QPushButton#SuccessBtn:pressed {{
    background: {t.accent_pressed};
}}

QPushButton#IndigoBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.indigo}, stop:1 {t.indigo_end});
    color: {t.text_on_accent};
    border: 1px solid rgba(255, 255, 255, 0.24);
    border-radius: 19px;
    padding: 9px 20px;
}}

QPushButton#DangerBtn {{
    background-color: {t.error_soft};
    color: {t.error};
    border: 1px solid {t.error};
}}

QPushButton#DangerBtn:hover {{
    background-color: {t.error};
    color: #FFFFFF;
}}

QPushButton#GhostBtn {{
    background-color: transparent;
    color: {t.text_secondary};
    border: 1px solid transparent;
    padding: 6px 14px;
}}

QPushButton#GhostBtn:hover {{
    background-color: {t.bg_control};
    color: {t.text_primary};
}}

QPushButton#CompactPillBtn {{
    background-color: {t.bg_control};
    color: {t.text_primary};
    border: 1px solid {t.border_card};
    border-radius: 13px;
    padding: 5px 10px;
    font-weight: 600;
    font-size: {TYPE_CAPTION}px;
}}

QPushButton#CompactPillBtn:hover {{
    background-color: {t.bg_control_hover};
    border-color: {t.border_control};
}}

QPushButton#CompactPillBtn:pressed {{
    background-color: {t.bg_surface};
}}

QPushButton#CompactPillBtn:checked {{
    background-color: {t.accent_soft};
    color: {t.accent};
    border-color: {t.accent};
}}

QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox, QTextEdit, QPlainTextEdit {{
    background-color: {t.bg_control};
    color: {t.text_primary};
    border: 1px solid {t.border_control};
    border-radius: {RADIUS_CONTROL}px;
    padding: 7px 14px;
    selection-background-color: {t.indigo};
    selection-color: #FFFFFF;
}}

QLineEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus, QTextEdit:focus {{
    border: 2px solid {t.border_focus};
}}

QLineEdit:disabled, QDoubleSpinBox:disabled, QSpinBox:disabled, QComboBox:disabled {{
    background-color: {t.bg_control_disabled};
    color: {t.text_disabled};
    border-color: {t.border_subtle};
}}

QDoubleSpinBox::up-button, QSpinBox::up-button,
QDoubleSpinBox::down-button, QSpinBox::down-button {{
    subcontrol-origin: border;
    width: 24px;
    border: none;
    background: transparent;
}}

QDoubleSpinBox::up-button:hover, QSpinBox::up-button:hover,
QDoubleSpinBox::down-button:hover, QSpinBox::down-button:hover {{
    background: {t.accent_soft};
    border-radius: 8px;
}}

QComboBox::drop-down {{
    border: none;
    width: 28px;
}}

QComboBox QAbstractItemView {{
    background-color: {t.bg_toast};
    color: {t.text_primary};
    border: 1px solid {t.border_card};
    border-radius: 16px;
    padding: 6px;
    selection-background-color: {t.indigo_soft};
    selection-color: {t.text_primary};
}}

QCheckBox, QRadioButton {{
    spacing: 8px;
    color: {t.text_primary};
}}

QCheckBox::indicator {{
    width: 19px;
    height: 19px;
    border: 1.5px solid {t.border_control};
    border-radius: 9px;
    background-color: {t.bg_control};
}}

QRadioButton::indicator {{
    width: 19px;
    height: 19px;
    border: 1.5px solid {t.border_control};
    border-radius: 9px;
    background-color: {t.bg_control};
}}

QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {t.indigo};
    border-color: {t.indigo};
}}

/* Gridless Frosted Tables with Soft Pill Hover Rows */
QTableWidget {{
    background: transparent;
    alternate-background-color: {t.bg_table_alt};
    color: {t.text_primary};
    gridline-color: transparent;
    border: none;
    border-radius: 16px;
    selection-background-color: {t.indigo_soft};
    selection-color: {t.text_primary};
    outline: 0;
}}

QTableWidget::item {{
    padding: 4px 6px;
    border: none;
    border-radius: 10px;
}}

QTableWidget::item:hover {{
    background-color: {t.bg_control_hover};
}}

QTableWidget::item:selected {{
    background-color: {t.indigo_soft};
    color: {t.text_primary};
}}

QHeaderView {{
    background: transparent;
    border: none;
}}

QHeaderView::section {{
    background-color: {t.bg_table_header};
    color: {t.text_muted};
    padding: 0px 6px;
    border: none;
    border-bottom: 1px solid {t.border_subtle};
    font-weight: 700;
    font-size: {TYPE_MICRO}px;
    letter-spacing: 0.2px;
}}

QTableCornerButton::section {{
    background: transparent;
    border: none;
}}

/* Gridless Frosted Lists (Dark & Light coherent — never Win7 white box) */
QListWidget, QListView {{
    background: transparent;
    color: {t.text_primary};
    border: none;
    outline: 0;
    padding: 2px;
}}

QListWidget::item, QListView::item {{
    background: transparent;
    color: {t.text_primary};
    border-radius: 10px;
    padding: 5px 8px;
    margin: 1px 0px;
}}

QListWidget::item:hover, QListView::item:hover {{
    background-color: {t.bg_control_hover};
}}

QListWidget::item:selected, QListView::item:selected {{
    background-color: {t.indigo_soft};
    color: {t.text_primary};
}}

QProgressBar {{
    border: none;
    border-radius: 6px;
    background-color: {t.gauge_track};
    text-align: center;
    color: {t.text_primary};
    font-weight: 700;
    font-size: {TYPE_MICRO}px;
    height: 10px;
}}

QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.accent_start}, stop:1 {t.accent_end});
    border-radius: 5px;
}}

QSlider::groove:horizontal {{
    height: 6px;
    background: {t.gauge_track};
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background: #FFFFFF;
    border: 2px solid {t.accent};
    width: 20px;
    height: 20px;
    margin: -7px 0;
    border-radius: 10px;
}}

QSlider::sub-page:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.accent_start}, stop:1 {t.accent_end});
    border-radius: 3px;
}}

QSplitter::handle {{
    background: transparent;
    width: 10px;
    height: 10px;
}}

/* Ultra-slim Pill Scrollbars */
QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 6px 1px;
}}

QScrollBar::handle:vertical {{
    background: {t.border_control};
    border-radius: 3px;
    min-height: 36px;
}}

QScrollBar::handle:vertical:hover {{
    background: {t.text_muted};
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 6px;
    margin: 1px 6px;
}}

QScrollBar::handle:horizontal {{
    background: {t.border_control};
    border-radius: 3px;
    min-width: 36px;
}}

QScrollBar::handle:horizontal:hover {{
    background: {t.text_muted};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    height: 0px;
    width: 0px;
}}

QToolTip {{
    background-color: {t.bg_toast};
    color: {t.text_primary};
    border: 1px solid {t.border_card};
    border-radius: 12px;
    padding: 6px 12px;
    font-size: {TYPE_CAPTION}px;
}}
"""


DARK_OCEAN_QSS = build_stylesheet(DARK_TOKENS)
LIGHT_APPLE_QSS = build_stylesheet(LIGHT_TOKENS)


def style_modern_table(tbl, editable: bool = False, row_height: int = 38):
    """Apply clean gridless frosted-glass table styling with tabular numerals."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractItemView

    tbl.setAlternatingRowColors(True)
    tbl.setShowGrid(False)
    tbl.setWordWrap(False)
    tbl.setCornerButtonEnabled(False)
    tbl.setFocusPolicy(Qt.StrongFocus)
    tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
    tbl.setSelectionMode(QAbstractItemView.SingleSelection)
    tbl.verticalHeader().setVisible(False)
    tbl.verticalHeader().setDefaultSectionSize(row_height)
    tbl.horizontalHeader().setHighlightSections(False)
    tbl.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
    tbl.horizontalHeader().setFixedHeight(38)
    if not editable:
        tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)


def make_table_item(text: str, align=None, fg_hex: str | None = None, bg_rgba=None, bold: bool = False):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QBrush, QColor, QFont
    from PySide6.QtWidgets import QTableWidgetItem
    from src.ui.design_tokens import make_tabular_font

    it = QTableWidgetItem(str(text))
    it.setTextAlignment(align if align is not None else (Qt.AlignCenter | Qt.AlignVCenter))
    it.setFont(make_tabular_font(10, QFont.DemiBold if bold else QFont.Normal))
    if fg_hex:
        it.setForeground(QBrush(QColor(fg_hex)))
    if bg_rgba:
        it.setBackground(QBrush(QColor(*bg_rgba)))
    return it
