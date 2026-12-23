"""
Modern Dark-Ocean / Cyan Premium Qt6 Theme & Styling Helpers for KaioScale.
"""

DARK_OCEAN_QSS = """
QMainWindow, QDialog {
    background-color: #07101C;
    color: #E2E8F0;
    font-family: "Segoe UI", "Inter", "Arial", sans-serif;
    font-size: 13px;
}

QWidget {
    color: #E2E8F0;
    font-family: "Segoe UI", "Inter", "Arial", sans-serif;
}

QFrame#HeaderBar {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #081526, stop:1 #0D2238);
    border-bottom: 1px solid #1B3654;
}

QFrame#Card {
    background-color: #0D1827;
    border: 1px solid #1C304A;
    border-radius: 12px;
}

QFrame#CardAccent {
    background-color: #0E1D31;
    border: 1px solid #00A8CC;
    border-radius: 12px;
}

QFrame#KpiTile {
    background-color: #0F1E32;
    border: 1px solid #1E3552;
    border-radius: 10px;
}

QFrame#WarningBanner {
    background-color: rgba(245, 158, 11, 0.12);
    border: 1px solid #D97706;
    border-radius: 10px;
}

QFrame#InfoBanner {
    background-color: rgba(0, 212, 255, 0.10);
    border: 1px solid #0891B2;
    border-radius: 10px;
}

QLabel#AppTitle {
    font-size: 20px;
    font-weight: 700;
    color: #FFFFFF;
    letter-spacing: 0.5px;
}

QLabel#AppSubtitle {
    font-size: 11px;
    color: #7DD3FC;
    font-weight: 500;
}

QLabel#SectionTitle {
    font-size: 14px;
    font-weight: 700;
    color: #38BDF8;
}

QLabel#KpiValue {
    font-size: 20px;
    font-weight: 700;
    color: #FFFFFF;
}

QLabel#KpiLabel {
    font-size: 11px;
    color: #94A3B8;
    font-weight: 600;
}

QLabel#MutedText {
    font-size: 12px;
    color: #94A3B8;
}

QLabel#StatusPill {
    background-color: #10243C;
    color: #E2E8F0;
    border: 1px solid #23476E;
    border-radius: 14px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}

QTabWidget#SubTabs::pane {
    border: 1px solid #1C304A;
    border-radius: 10px;
    background-color: #0B1624;
    padding: 6px;
}

QTabWidget#SubTabs QTabBar::tab {
    background-color: #0D1827;
    color: #94A3B8;
    border: 1px solid #1B2E47;
    border-radius: 7px;
    padding: 7px 14px;
    margin-right: 6px;
    font-size: 12px;
    font-weight: 600;
}

QTabWidget#SubTabs QTabBar::tab:selected {
    background-color: #12314F;
    color: #38BDF8;
    border: 1px solid #22D3EE;
}

QSlider::groove:horizontal {
    height: 6px;
    background: #13253B;
    border-radius: 3px;
}

QSlider::handle:horizontal {
    background: #22D3EE;
    border: 2px solid #0E1D31;
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
}

QSlider::sub-page:horizontal {
    background: #0284C7;
    border-radius: 3px;
}

QTabWidget::pane {
    border: none;
    background-color: #07101C;
    margin-top: 4px;
}

QTabBar::tab {
    background-color: #0D1827;
    color: #94A3B8;
    border: 1px solid #1B2E47;
    border-radius: 8px;
    padding: 9px 18px;
    margin-right: 6px;
    font-weight: 600;
    font-size: 13px;
}

QTabBar::tab:selected {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #06B6D4);
    color: #FFFFFF;
    border: 1px solid #22D3EE;
}

QTabBar::tab:hover:!selected {
    background-color: #13253B;
    color: #E2E8F0;
    border-color: #2E4D73;
}

QPushButton {
    background-color: #14273F;
    color: #E2E8F0;
    border: 1px solid #264366;
    border-radius: 8px;
    padding: 8px 15px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #1A3352;
    border-color: #38BDF8;
}

QPushButton:pressed {
    background-color: #0F2034;
}

QPushButton:disabled {
    background-color: #0C1624;
    color: #475569;
    border-color: #162436;
}

QPushButton#PrimaryBtn {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #00B4D8);
    color: #FFFFFF;
    border: 1px solid #38BDF8;
    padding: 10px 20px;
    font-size: 13px;
}

QPushButton#PrimaryBtn:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0369A1, stop:1 #06B6D4);
}

QPushButton#SuccessBtn {
    background-color: #059669;
    color: #FFFFFF;
    border: 1px solid #10B981;
}

QPushButton#SuccessBtn:hover {
    background-color: #047857;
}

QPushButton#DangerBtn {
    background-color: #991B1B;
    color: #FEE2E2;
    border: 1px solid #EF4444;
}

QPushButton#DangerBtn:hover {
    background-color: #B91C1C;
}

QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox, QTextEdit, QPlainTextEdit {
    background-color: #0A1421;
    color: #F1F5F9;
    border: 1px solid #213856;
    border-radius: 7px;
    padding: 6px 10px;
    selection-background-color: #0284C7;
}

QLineEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus {
    border: 1px solid #22D3EE;
}

QLineEdit:disabled, QDoubleSpinBox:disabled, QSpinBox:disabled, QComboBox:disabled {
    background-color: #070F1A;
    color: #475569;
    border-color: #132033;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QComboBox QAbstractItemView {
    background-color: #0D1827;
    color: #E2E8F0;
    border: 1px solid #22D3EE;
    selection-background-color: #0284C7;
}

QCheckBox, QRadioButton {
    spacing: 8px;
    color: #E2E8F0;
}

QCheckBox::indicator, QRadioButton::indicator {
    width: 17px;
    height: 17px;
    border: 1px solid #33527A;
    border-radius: 4px;
    background-color: #0A1421;
}

QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background-color: #06B6D4;
    border-color: #22D3EE;
}

QTableWidget {
    background-color: #091320;
    alternate-background-color: #0E1B2D;
    color: #E2E8F0;
    gridline-color: transparent;
    border: 1px solid #1B3049;
    border-radius: 10px;
    selection-background-color: rgba(14, 165, 233, 0.22);
    selection-color: #FFFFFF;
    outline: 0;
}

QTableWidget::item {
    padding: 6px 10px;
    border: none;
    border-bottom: 1px solid #15253A;
}

QTableWidget::item:selected {
    background-color: rgba(6, 182, 212, 0.24);
    color: #FFFFFF;
}

QTableWidget::item:hover {
    background-color: rgba(56, 189, 248, 0.08);
}

QHeaderView {
    background-color: #0E1C2F;
    border: none;
}

QHeaderView::section {
    background-color: #0E1C2F;
    color: #7DD3FC;
    font-weight: 700;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.4px;
    padding: 9px 10px;
    border: none;
    border-bottom: 2px solid #0891B2;
    border-right: 1px solid #16283E;
}

QHeaderView::section:last {
    border-right: none;
}

QTableCornerButton::section {
    background-color: #0E1C2F;
    border: none;
    border-bottom: 2px solid #0891B2;
}

QProgressBar {
    background-color: #0A1421;
    border: 1px solid #1E3552;
    border-radius: 7px;
    height: 18px;
    text-align: center;
    color: #FFFFFF;
    font-weight: 700;
}

QProgressBar::chunk {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #22D3EE);
    border-radius: 6px;
}

QScrollBar:vertical {
    background: #07101C;
    width: 9px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background: #213856;
    border-radius: 4px;
    min-height: 28px;
}

QScrollBar::handle:vertical:hover {
    background: #38BDF8;
}

QScrollBar:horizontal {
    background: #07101C;
    height: 9px;
    border-radius: 4px;
}

QScrollBar::handle:horizontal {
    background: #213856;
    border-radius: 4px;
    min-width: 28px;
}

QScrollBar::handle:horizontal:hover {
    background: #38BDF8;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    height: 0px;
    width: 0px;
}

QToolTip {
    background-color: #0F2238;
    color: #F8FAFC;
    border: 1px solid #22D3EE;
    border-radius: 6px;
    padding: 6px 9px;
}
"""


def style_modern_table(tbl, editable: bool = False, row_height: int = 34):
    """Apply clean modern dark-slate web-style formatting to any QTableWidget."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractItemView

    tbl.setAlternatingRowColors(True)
    tbl.setShowGrid(False)
    tbl.setWordWrap(False)
    tbl.setFocusPolicy(Qt.NoFocus)
    tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
    tbl.setSelectionMode(QAbstractItemView.SingleSelection)
    tbl.verticalHeader().setVisible(False)
    tbl.verticalHeader().setDefaultSectionSize(row_height)
    tbl.horizontalHeader().setHighlightSections(False)
    tbl.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
    tbl.horizontalHeader().setFixedHeight(36)
    if not editable:
        tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)


def make_table_item(text: str, align=None, fg_hex: str | None = None, bg_rgba: tuple[int, int, int, int] | None = None, bold: bool = False):
    """Build a polished read-only QTableWidgetItem with optional semantic foreground/background tint."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QBrush, QColor, QFont
    from PySide6.QtWidgets import QTableWidgetItem

    it = QTableWidgetItem(text)
    it.setTextAlignment(align if align is not None else (Qt.AlignCenter | Qt.AlignVCenter))
    if fg_hex:
        it.setForeground(QBrush(QColor(fg_hex)))
    if bg_rgba:
        it.setBackground(QBrush(QColor(*bg_rgba)))
    if bold:
        f = QFont("Segoe UI", 9, QFont.Bold)
        it.setFont(f)
    return it
