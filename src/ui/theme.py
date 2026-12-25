"""
Centralized Apple HIG QSS Stylesheet Builder & Table Styling Helpers for KaioScale.
All colors, radii, spacing, and typography sizes come strictly from src/ui/design_tokens.py.
"""
from __future__ import annotations

from src.ui.design_tokens import (
    DARK_TOKENS,
    LIGHT_TOKENS,
    ThemePalette,
    RADIUS_CONTROL,
    RADIUS_CARD,
    RADIUS_MODAL,
    TYPE_LARGE_TITLE,
    TYPE_TITLE,
    TYPE_HEADLINE,
    TYPE_BODY,
    TYPE_SUBBODY,
    TYPE_CAPTION,
    load_app_fonts,
)


def build_stylesheet(t: ThemePalette) -> str:
    fam = load_app_fonts()
    font_stack = f'"{fam}", "Segoe UI Variable", "Segoe UI", "Arial", sans-serif'
    return f"""
QMainWindow, QDialog {{
    background-color: {t.bg_window};
    color: {t.text_primary};
    font-family: {font_stack};
    font-size: {TYPE_SUBBODY}px;
}}

QWidget {{
    color: {t.text_primary};
    font-family: {font_stack};
}}

QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{
    background-color: transparent;
    border: none;
}}

QStatusBar {{
    background-color: {t.bg_surface};
    color: {t.text_muted};
    border-top: 1px solid {t.border_subtle};
    font-size: {TYPE_CAPTION}px;
    min-height: 28px;
    padding: 4px 16px;
}}

QFrame#HeaderBar {{
    background-color: {t.bg_sidebar};
    border-bottom: 1px solid {t.border_subtle};
}}

QFrame#Card {{
    background-color: {t.bg_card};
    border: 1px solid {t.border_card};
    border-radius: {RADIUS_CARD}px;
}}

QFrame#CardAccent {{
    background-color: {t.bg_card};
    border: 1px solid {t.accent};
    border-radius: {RADIUS_CARD}px;
}}

QFrame#KpiTile {{
    background-color: {t.bg_card};
    border: 1px solid {t.border_subtle};
    border-radius: 16px;
}}

QFrame#KpiTile:hover {{
    background-color: {t.bg_card_hover};
    border-color: {t.border_control};
}}

QFrame#WarningBanner {{
    background-color: {t.warning_soft};
    border: 1px solid {t.warning};
    border-radius: {RADIUS_CONTROL}px;
}}

QFrame#InfoBanner {{
    background-color: {t.accent_soft};
    border: 1px solid {t.accent};
    border-radius: {RADIUS_CONTROL}px;
}}

QFrame#SheetModal {{
    background-color: {t.bg_card};
    border: 1px solid {t.border_card};
    border-radius: {RADIUS_MODAL}px;
}}

QLabel#LargeTitle {{
    font-size: {TYPE_LARGE_TITLE}px;
    font-weight: 700;
    color: {t.text_primary};
    letter-spacing: -0.6px;
}}

QLabel#AppTitle {{
    font-size: {TYPE_TITLE}px;
    font-weight: 700;
    color: {t.text_primary};
    letter-spacing: -0.4px;
}}

QLabel#AppSubtitle {{
    font-size: {TYPE_CAPTION}px;
    color: {t.text_muted};
    font-weight: 500;
}}

QLabel#SectionTitle {{
    font-size: {TYPE_HEADLINE}px;
    font-weight: 600;
    color: {t.text_primary};
    letter-spacing: -0.2px;
}}

QLabel#BodyText {{
    font-size: {TYPE_BODY}px;
    color: {t.text_primary};
}}

QLabel#KpiValue {{
    font-size: {TYPE_TITLE}px;
    font-weight: 700;
    color: {t.text_primary};
}}

QLabel#KpiLabel {{
    font-size: {TYPE_CAPTION}px;
    color: {t.text_muted};
    font-weight: 600;
}}

QLabel#MutedText {{
    font-size: {TYPE_CAPTION}px;
    color: {t.text_muted};
}}

QLabel#StatusPill {{
    background-color: {t.bg_control};
    color: {t.text_primary};
    border: 1px solid {t.border_subtle};
    border-radius: 14px;
    padding: 5px 14px;
    font-size: {TYPE_CAPTION}px;
    font-weight: 600;
}}

QTabWidget::pane {{
    border: none;
    background-color: transparent;
}}

QTabWidget#SubTabs::pane {{
    border: 1px solid {t.border_subtle};
    border-radius: 16px;
    background-color: {t.bg_card};
    padding: 8px;
}}

QTabWidget#SubTabs QTabBar::tab {{
    background-color: transparent;
    color: {t.text_secondary};
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 7px 14px;
    margin-right: 4px;
    font-size: {TYPE_SUBBODY}px;
    font-weight: 600;
}}

QTabWidget#SubTabs QTabBar::tab:selected {{
    background-color: {t.accent_soft};
    color: {t.accent};
    border-color: {t.accent};
}}

QTabWidget#SubTabs QTabBar::tab:hover:!selected {{
    background-color: {t.bg_control};
    color: {t.text_primary};
}}

QPushButton {{
    background-color: {t.bg_control};
    color: {t.text_primary};
    border: 1px solid {t.border_control};
    border-radius: {RADIUS_CONTROL}px;
    padding: 8px 16px;
    font-weight: 600;
    font-size: {TYPE_SUBBODY}px;
}}

QPushButton:hover {{
    background-color: {t.bg_control_hover};
    border-color: {t.border_focus};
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

QPushButton#PrimaryBtn {{
    background-color: {t.accent};
    color: {t.text_on_accent};
    border: 1px solid {t.accent};
    padding: 9px 18px;
}}

QPushButton#PrimaryBtn:hover {{
    background-color: {t.accent_hover};
    border-color: {t.accent_hover};
}}

QPushButton#PrimaryBtn:pressed {{
    background-color: {t.accent_pressed};
}}

QPushButton#SuccessBtn {{
    background-color: {t.success};
    color: #FFFFFF;
    border: 1px solid {t.success};
    padding: 9px 18px;
}}

QPushButton#SuccessBtn:hover {{
    background-color: {t.success};
    border-color: {t.text_on_accent};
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
    padding: 6px 12px;
}}

QPushButton#GhostBtn:hover {{
    background-color: {t.bg_control};
    color: {t.text_primary};
}}

QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox, QTextEdit, QPlainTextEdit {{
    background-color: {t.bg_control};
    color: {t.text_primary};
    border: 1px solid {t.border_control};
    border-radius: {RADIUS_CONTROL}px;
    padding: 7px 12px;
    selection-background-color: {t.accent};
    selection-color: {t.text_on_accent};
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
    width: 22px;
    border: none;
    background: transparent;
}}

QDoubleSpinBox::up-button:hover, QSpinBox::up-button:hover,
QDoubleSpinBox::down-button:hover, QSpinBox::down-button:hover {{
    background: {t.accent_soft};
    border-radius: 6px;
}}

QComboBox::drop-down {{
    border: none;
    width: 26px;
}}

QComboBox QAbstractItemView {{
    background-color: {t.bg_card};
    color: {t.text_primary};
    border: 1px solid {t.border_card};
    border-radius: 10px;
    padding: 4px;
    selection-background-color: {t.accent};
    selection-color: {t.text_on_accent};
}}

QCheckBox, QRadioButton {{
    spacing: 8px;
    color: {t.text_primary};
}}

QCheckBox::indicator, QRadioButton::indicator {{
    width: 18px;
    height: 18px;
    border: 1px solid {t.border_control};
    border-radius: 6px;
    background-color: {t.bg_control};
}}

QRadioButton::indicator {{
    border-radius: 9px;
}}

QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {t.accent};
    border-color: {t.accent};
}}

QTableWidget {{
    background-color: {t.bg_card};
    alternate-background-color: {t.bg_table_alt};
    color: {t.text_primary};
    gridline-color: transparent;
    border: 1px solid {t.border_subtle};
    border-radius: 14px;
    selection-background-color: {t.accent_soft};
    selection-color: {t.text_primary};
    outline: 0;
}}

QTableWidget::item {{
    padding: 6px 12px;
    border: none;
    border-bottom: 1px solid {t.border_subtle};
}}

QTableWidget::item:selected {{
    background-color: {t.accent_soft};
    color: {t.text_primary};
}}

QTableWidget::item:hover {{
    background-color: {t.bg_card_hover};
}}

QHeaderView {{
    background-color: {t.bg_table_header};
    border: none;
}}

QHeaderView::section {{
    background-color: {t.bg_table_header};
    color: {t.text_muted};
    font-weight: 600;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    padding: 9px 10px;
    border: none;
    border-bottom: 1px solid {t.border_card};
}}

QTableCornerButton::section {{
    background-color: {t.bg_table_header};
    border: none;
    border-bottom: 1px solid {t.border_card};
}}

QProgressBar {{
    background-color: {t.bg_control};
    border: none;
    border-radius: 6px;
    height: 10px;
    text-align: center;
    color: transparent;
}}

QProgressBar::chunk {{
    background-color: {t.accent};
    border-radius: 6px;
}}

QSlider::groove:horizontal {{
    height: 5px;
    background: {t.bg_control};
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background: #FFFFFF;
    border: 2px solid {t.accent};
    width: 18px;
    height: 18px;
    margin: -7px 0;
    border-radius: 9px;
}}

QSlider::sub-page:horizontal {{
    background: {t.accent};
    border-radius: 3px;
}}

QSplitter::handle {{
    background: transparent;
    width: 8px;
    height: 8px;
}}

QScrollArea {{
    background: transparent;
    border: none;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 4px 1px 4px 1px;
}}

QScrollBar::handle:vertical {{
    background: {t.border_control};
    border-radius: 3px;
    min-height: 32px;
}}

QScrollBar::handle:vertical:hover {{
    background: {t.text_muted};
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 6px;
    margin: 1px 4px 1px 4px;
}}

QScrollBar::handle:horizontal {{
    background: {t.border_control};
    border-radius: 3px;
    min-width: 32px;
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
    border-radius: 10px;
    padding: 6px 10px;
    font-size: {TYPE_CAPTION}px;
}}
"""


# Backward-compatible constant used by legacy callers/tests
DARK_OCEAN_QSS = build_stylesheet(DARK_TOKENS)
LIGHT_APPLE_QSS = build_stylesheet(LIGHT_TOKENS)


def style_modern_table(tbl, editable: bool = False, row_height: int = 38):
    """Apply clean Apple HIG table formatting with zero corner artifact and tabular numerals."""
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


def make_table_item(
    text: str,
    align=None,
    fg_hex: str | None = None,
    bg_rgba: tuple[int, int, int, int] | None = None,
    bold: bool = False,
):
    """Build a polished read-only QTableWidgetItem with tabular font and optional semantic tint."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QBrush, QColor, QFont
    from PySide6.QtWidgets import QTableWidgetItem
    from src.ui.design_tokens import make_tabular_font

    it = QTableWidgetItem(text)
    it.setTextAlignment(align if align is not None else (Qt.AlignCenter | Qt.AlignVCenter))
    if fg_hex:
        it.setForeground(QBrush(QColor(fg_hex)))
    if bg_rgba:
        it.setBackground(QBrush(QColor(*bg_rgba)))
    it.setFont(make_tabular_font(10, QFont.DemiBold if bold else QFont.Normal))
    return it
