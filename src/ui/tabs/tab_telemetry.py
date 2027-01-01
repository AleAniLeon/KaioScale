"""
Page 7 - TELEMETRIE: Independent Telemetry Acquisition, Archive, and Race-Studio-Grade
Lap Analysis Workspace for KaioScale V3.

Completely decoupled from CFD (`src/cfd/`), propeller CAD (`src/geometry/`), and F125
propeller physics (`src/physics/`). Persists all data in `<data_root>/telemetry/`.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src.core.config import get_exports_dir, get_telemetry_dir
from src.telemetry.analysis import (
    LapComparisonResult,
    build_effective_channels,
    build_session_summary,
    compare_laps,
    detect_oval_gps_laps,
)
from src.telemetry.database import TelemetryDatabase
from src.telemetry.math_channels import MathChannelDef
from src.telemetry.models import (
    CHANNEL_CATEGORY_LABELS_IT,
    CHANNEL_CATEGORY_ORDER,
    TelemetryChannel,
    TelemetrySession,
    format_delta_time,
    format_lap_time,
)
from src.telemetry.mychron_wifi import (
    AIM_PROTOCOL_LIMITATIONS_IT,
    DeviceProbeResult,
    MyChronRemoteSession,
    connect_to_wifi_ssid,
    download_mychron_session,
    probe_mychron_environment,
)
from src.telemetry.parsers import TelemetryParseError, supported_telemetry_extensions
from src.ui.components import (
    AutoFadeScrollArea,
    FrostedGlassCard,
    GlassButton,
    IconBadge,
    PillSegmentedControl,
    svg_icon,
)
from src.ui.design_tokens import get_theme_manager, make_tabular_font, parse_color
from src.ui.mica import apply_window_backdrop
from src.ui.theme import style_modern_table
from src.ui.widgets.glass_dialog import GlassDialog
from src.ui.widgets.math_channel_dialog import MathChannelDialog
from src.ui.widgets.telemetry_charts import TelemetryChartsPanel
from src.ui.widgets.telemetry_gps_map import TelemetryGpsMapWidget


class _TelemetryImportWorker(QThread):
    """Non-blocking batch telemetry file importer (keeps UI thread 100% responsive)."""

    finished_batch = Signal(list, list)  # imported_sessions, errors[(filename, error_msg)]

    def __init__(self, db: TelemetryDatabase, paths: list[str], folder: str = ""):
        super().__init__()
        self._db = db
        self._paths = list(paths)
        self._folder = folder

    def run(self):
        imported: list[TelemetrySession] = []
        errors: list[tuple[str, str]] = []
        for p in self._paths:
            try:
                sess = self._db.import_file(p, folder=self._folder)
                imported.append(sess)
            except TelemetryParseError as exc:
                errors.append((Path(p).name, str(exc)))
            except Exception as exc:
                errors.append((Path(p).name, f"Errore imprevisto durante la lettura: {exc}"))
        self.finished_batch.emit(imported, errors)


class _DeviceProbeWorker(QThread):
    """Non-blocking real OS Wi-Fi + TCP :2000 MyChron session list + RS3 / USB-C scanner."""

    finished_probe = Signal(object)  # DeviceProbeResult

    def __init__(self, custom_host: str = "", extra_dirs: list[str] | None = None):
        super().__init__()
        self._custom_host = custom_host
        self._extra_dirs = extra_dirs or []

    def run(self):
        res = probe_mychron_environment(
            custom_host=self._custom_host,
            extra_dirs=self._extra_dirs,
            fetch_sessions=True,
        )
        self.finished_probe.emit(res)


class _WifiJoinWorker(QThread):
    """Non-blocking OS Wi-Fi join + DHCP wait so joining a MyChron AP never freezes macOS UI."""

    finished_join = Signal(bool, str)

    def __init__(self, ssid: str, password: str = ""):
        super().__init__()
        self._ssid = ssid
        self._password = password

    def run(self):
        ok, msg = connect_to_wifi_ssid(self._ssid, password=self._password)
        self.finished_join.emit(ok, msg)


class _MyChronDownloadWorker(QThread):
    """Non-blocking Wi-Fi session downloader from MyChron TCP :2000 -> TelemetryDatabase."""

    progress_status = Signal(str)
    finished_downloads = Signal(list, list)  # imported_sessions, errors[(filename, msg)]

    def __init__(
        self,
        db: TelemetryDatabase,
        host: str,
        port: int,
        sessions: list[MyChronRemoteSession],
        folder: str = "",
    ):
        super().__init__()
        self._db = db
        self._host = host
        self._port = int(port)
        self._sessions = list(sessions)
        self._folder = folder

    def run(self):
        imported: list[TelemetrySession] = []
        errors: list[tuple[str, str]] = []
        dl_dir = get_telemetry_dir() / "mychron_downloads"
        dl_dir.mkdir(parents=True, exist_ok=True)
        total_n = len(self._sessions)
        for idx, rs in enumerate(self._sessions, start=1):
            try:
                def _prog(rx: int, tot: int, _i=idx, _fn=rs.filename):
                    pct = int(100 * rx / max(1, tot))
                    self.progress_status.emit(
                        f"Download Wi-Fi ({_i}/{total_n}): {_fn} — {pct}% ({rx // 1024}/{max(1, tot // 1024)} KB)…"
                    )

                self.progress_status.emit(f"Download Wi-Fi ({idx}/{total_n}): {rs.filename}…")
                local_path = download_mychron_session(
                    self._host,
                    rs,
                    dl_dir,
                    port=self._port,
                    progress_cb=_prog,
                )
                sess = self._db.import_file(local_path, folder=self._folder)
                # Fill any missing metadata reported by the MyChron session catalog
                upd: dict[str, str] = {}
                if not sess.track and rs.track:
                    upd["track"] = rs.track
                if not sess.driver and rs.driver:
                    upd["driver"] = rs.driver
                if not sess.vehicle and rs.vehicle:
                    upd["vehicle"] = rs.vehicle
                if not sess.date_str and rs.date_str:
                    upd["date_str"] = rs.date_str
                if upd:
                    self._db.update_session_metadata(sess.session_id, **upd)
                imported.append(sess)
            except Exception as exc:
                errors.append((rs.filename, str(exc)))
        self.finished_downloads.emit(imported, errors)


class _SessionEditDialog(QDialog):
    """Liquid Glass dialog to rename & edit session metadata (driver, track, vehicle, folder, notes)."""

    def __init__(self, row: dict, folders: list[str], parent=None):
        super().__init__(parent)
        pal = get_theme_manager().palette
        self.setWindowTitle("Modifica Dettagli Sessione Telemetrica")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(12)

        card = FrostedGlassCard(radius=22, elevated=True)
        fl = QFormLayout(card)
        fl.setContentsMargins(16, 16, 16, 16)
        fl.setSpacing(10)

        self.ed_name = QLineEdit(str(row.get("name", "")))
        self.ed_driver = QLineEdit(str(row.get("driver", "")))
        self.ed_date = QLineEdit(str(row.get("date_str", "")))
        self.ed_track = QLineEdit(str(row.get("track", "")))
        self.ed_vehicle = QLineEdit(str(row.get("vehicle", "")))
        self.ed_device = QLineEdit(str(row.get("device", "")))
        self.cmb_folder = QComboBox()
        self.cmb_folder.setEditable(True)
        self.cmb_folder.addItem("")
        for fd in folders:
            self.cmb_folder.addItem(fd)
        self.cmb_folder.setCurrentText(str(row.get("folder", "")))
        self.ed_notes = QTextEdit(str(row.get("notes", "")))
        self.ed_notes.setMaximumHeight(88)

        fl.addRow("Nome sessione:", self.ed_name)
        fl.addRow("Cartella / Gruppo:", self.cmb_folder)
        fl.addRow("Pilota:", self.ed_driver)
        fl.addRow("Data:", self.ed_date)
        fl.addRow("Pista:", self.ed_track)
        fl.addRow("Kart / Veicolo:", self.ed_vehicle)
        fl.addRow("Dispositivo:", self.ed_device)
        fl.addRow("Annotazioni:", self.ed_notes)
        lay.addWidget(card)

        btns = QHBoxLayout()
        btns.addStretch()
        b_cancel = GlassButton("Annulla")
        b_cancel.clicked.connect(self.reject)
        b_save = GlassButton("Salva Modifiche")
        b_save.setObjectName("PrimaryBtn")
        b_save.clicked.connect(self.accept)
        btns.addWidget(b_cancel)
        btns.addWidget(b_save)
        lay.addLayout(btns)
        apply_window_backdrop(self, is_dark=pal.is_dark, transient=True)

    def values(self) -> dict:
        return {
            "name": self.ed_name.text().strip() or "Sessione",
            "folder": self.cmb_folder.currentText().strip(),
            "driver": self.ed_driver.text().strip(),
            "date_str": self.ed_date.text().strip(),
            "track": self.ed_track.text().strip(),
            "vehicle": self.ed_vehicle.text().strip(),
            "device": self.ed_device.text().strip(),
            "notes": self.ed_notes.toPlainText().strip(),
        }


class _SimpleInputDialog(QDialog):
    """Themed Glass input dialog (replaces native QInputDialog cleanly)."""

    def __init__(self, title: str, prompt: str, default_text: str = "", parent=None):
        super().__init__(parent)
        pal = get_theme_manager().palette
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(12)

        card = FrostedGlassCard(radius=20, elevated=True)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(8)
        lbl = QLabel(prompt)
        lbl.setWordWrap(True)
        self.edit = QLineEdit(default_text)
        cl.addWidget(lbl)
        cl.addWidget(self.edit)
        lay.addWidget(card)

        btns = QHBoxLayout()
        btns.addStretch()
        b_no = GlassButton("Annulla")
        b_no.clicked.connect(self.reject)
        b_ok = GlassButton("Conferma")
        b_ok.setObjectName("PrimaryBtn")
        b_ok.clicked.connect(self.accept)
        btns.addWidget(b_no)
        btns.addWidget(b_ok)
        lay.addLayout(btns)
        apply_window_backdrop(self, is_dark=pal.is_dark, transient=True)

    def text_value(self) -> str:
        return self.edit.text().strip()


class _YScaleDialog(QDialog):
    """Manual Y-axis scale configuration dialog for one telemetry channel."""

    def __init__(self, ch_name: str, cur_range: tuple[float, float] | None, data_min: float, data_max: float, parent=None):
        super().__init__(parent)
        pal = get_theme_manager().palette
        self.setWindowTitle(f"Scala Asse Y — {ch_name}")
        self.setMinimumWidth(360)
        self.reset_auto = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(12)

        card = FrostedGlassCard(radius=20, elevated=True)
        fl = QFormLayout(card)
        fl.setContentsMargins(16, 14, 16, 14)
        fl.setSpacing(10)

        self.spn_min = QDoubleSpinBox()
        self.spn_min.setRange(-1e7, 1e7)
        self.spn_min.setDecimals(2)
        self.spn_min.setValue(cur_range[0] if cur_range else data_min)

        self.spn_max = QDoubleSpinBox()
        self.spn_max.setRange(-1e7, 1e7)
        self.spn_max.setDecimals(2)
        self.spn_max.setValue(cur_range[1] if cur_range else data_max)

        fl.addRow("Minimo Y:", self.spn_min)
        fl.addRow("Massimo Y:", self.spn_max)
        lay.addWidget(card)

        btns = QHBoxLayout()
        b_auto = GlassButton("Scala Automatica")
        b_auto.setObjectName("GhostBtn")
        b_auto.clicked.connect(self._choose_auto)
        b_no = GlassButton("Annulla")
        b_no.clicked.connect(self.reject)
        b_ok = GlassButton("Applica")
        b_ok.setObjectName("PrimaryBtn")
        b_ok.clicked.connect(self.accept)
        btns.addWidget(b_auto)
        btns.addStretch()
        btns.addWidget(b_no)
        btns.addWidget(b_ok)
        lay.addLayout(btns)
        apply_window_backdrop(self, is_dark=pal.is_dark, transient=True)

    def _choose_auto(self):
        self.reset_auto = True
        self.accept()


def _format_short_date(raw: str) -> str:
    """Shorten verbose English/ISO telemetry date strings so archive table cells never clip."""
    s = (raw or "").strip()
    if not s:
        return "—"
    for fmt in (
        "%A, %B %d, %Y",
        "%B %d, %Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%d/%m/%Y",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.strftime("%d/%m/%Y")
        except ValueError:
            continue
    return s[:16]


class _GlassToggleRow(QWidget):
    """
    Modern Liquid Glass pill row replacing legacy Win7-style QListWidget checkboxes.
    Displays an antialiased color-matched circular check indicator, crisp elided title,
    and a right-aligned tabular badge (lap time / delta or channel unit).
    """

    clicked = Signal(object, bool)   # key, new_checked_state
    selected = Signal(object)        # key

    def __init__(
        self,
        key: object,
        title: str,
        badge: str = "",
        *,
        color_hex: str = "#2D7869",
        checked: bool = False,
        tooltip: str = "",
        badge_color_hex: str | None = None,
        search_blob: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.key = key
        self.title = title
        self.badge = badge
        self.color_hex = color_hex
        self._checked = bool(checked)
        self._selected = False
        self._hovered = False
        self.badge_color_hex = badge_color_hex
        self.search_blob = (search_blob or f"{title} {badge}").lower()

        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        if tooltip:
            self.setToolTip(tooltip)

    def is_checked(self) -> bool:
        return self._checked

    def set_checked(self, state: bool) -> None:
        val = bool(state)
        if self._checked != val:
            self._checked = val
            self.update()

    def set_selected(self, state: bool) -> None:
        val = bool(state)
        if self._selected != val:
            self._selected = val
            self.update()

    def set_color(self, color_hex: str) -> None:
        if self.color_hex != color_hex:
            self.color_hex = color_hex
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
            self._checked = not self._checked
            self.selected.emit(self.key)
            self.clicked.emit(self.key, self._checked)
            self.update()
            event.accept()
            return
        if event.button() == Qt.RightButton:
            self.selected.emit(self.key)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _event):
        pal = get_theme_manager().palette
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        accent_col = parse_color(self.color_hex or pal.accent)

        if self._checked:
            fill = QColor(accent_col.red(), accent_col.green(), accent_col.blue(), 34 if not pal.is_dark else 48)
            bd = QColor(accent_col.red(), accent_col.green(), accent_col.blue(), 135 if not pal.is_dark else 165)
        elif self._hovered:
            fill = QColor(255, 255, 255, 110) if not pal.is_dark else QColor(255, 255, 255, 24)
            bd = parse_color(pal.border_control)
        else:
            fill = QColor(255, 255, 255, 58) if not pal.is_dark else QColor(255, 255, 255, 11)
            bd = parse_color(pal.border_subtle)

        if self._selected:
            bd = parse_color(pal.accent)

        path = QPainterPath()
        path.addRoundedRect(rect, 11.0, 11.0)
        p.fillPath(path, fill)
        p.setPen(QPen(bd, 1.35 if self._selected else 0.9))
        p.drawPath(path)

        # Left circular antialiased toggle indicator (colored like the curve/channel!)
        cy = rect.center().y()
        cx = 16.0
        r_dot = 7.5
        dot_rect = QRectF(cx - r_dot, cy - r_dot, 2 * r_dot, 2 * r_dot)
        if self._checked:
            p.setPen(Qt.NoPen)
            p.setBrush(accent_col)
            p.drawEllipse(dot_rect)
            chk_pen = QPen(QColor("#FFFFFF"), 1.75, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(chk_pen)
            p.drawLine(QPointF(cx - 3.3, cy + 0.1), QPointF(cx - 0.8, cy + 2.6))
            p.drawLine(QPointF(cx - 0.8, cy + 2.6), QPointF(cx + 3.6, cy - 2.6))
        else:
            ring_col = parse_color(pal.border_control)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(ring_col, 1.4))
            p.drawEllipse(dot_rect)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(accent_col.red(), accent_col.green(), accent_col.blue(), 110))
            p.drawEllipse(QRectF(cx - 2.5, cy - 2.5, 5.0, 5.0))

        # Right-aligned tabular badge (lap time / delta or channel unit)
        right_edge = rect.right() - 8.0
        badge_w = 0.0
        if self.badge:
            bfont = make_tabular_font(8, QFont.DemiBold)
            p.setFont(bfont)
            bfm = QFontMetrics(bfont)
            tw = bfm.horizontalAdvance(self.badge)
            badge_w = tw + 12.0
            brect = QRectF(right_edge - badge_w, cy - 9.5, badge_w, 19.0)
            b_bg = QColor(255, 255, 255, 115) if not pal.is_dark else QColor(255, 255, 255, 18)
            b_fg = parse_color(self.badge_color_hex or pal.text_secondary)
            if self.badge_color_hex:
                b_bg = QColor(b_fg.red(), b_fg.green(), b_fg.blue(), 26 if not pal.is_dark else 38)
            p.setPen(Qt.NoPen)
            p.setBrush(b_bg)
            p.drawRoundedRect(brect, 7.5, 7.5)
            p.setPen(b_fg)
            p.drawText(brect, Qt.AlignCenter, self.badge)

        # Main title with crisp elision (never clips)
        tfont = make_tabular_font(9, QFont.DemiBold if self._checked else QFont.Normal)
        p.setFont(tfont)
        tfm = QFontMetrics(tfont)
        tx0 = 30.0
        tx1 = (right_edge - badge_w - 6.0) if badge_w > 0 else right_edge
        avail = max(24, int(tx1 - tx0))
        elided = tfm.elidedText(self.title, Qt.ElideRight, avail)
        p.setPen(parse_color(pal.text_primary if self._checked else pal.text_secondary))
        p.drawText(QRectF(tx0, rect.top(), max(24.0, tx1 - tx0), rect.height()), Qt.AlignVCenter | Qt.AlignLeft, elided)
        p.end()


class _GlassToggleList(QWidget):
    """Scrollable Liquid Glass container hosting _GlassToggleRow pill items."""

    item_toggled = Signal(object, bool)
    current_changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._scroll = AutoFadeScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        if self._scroll.viewport() is not None:
            self._scroll.viewport().setStyleSheet("background: transparent;")
        self._host = QWidget()
        self._host.setAttribute(Qt.WA_TranslucentBackground, True)
        self._host.setStyleSheet("background: transparent;")
        self._vlay = QVBoxLayout(self._host)
        self._vlay.setContentsMargins(1, 1, 5, 2)
        self._vlay.setSpacing(4)
        self._vlay.addStretch(1)
        self._scroll.setWidget(self._host)
        lay.addWidget(self._scroll, 1)

        self._rows: list[_GlassToggleRow] = []
        self._by_key: dict[object, _GlassToggleRow] = {}
        self._selected_key: object = None

    def clear(self) -> None:
        for row in self._rows:
            row.setParent(None)
            row.deleteLater()
        self._rows.clear()
        self._by_key.clear()
        self._selected_key = None

    def count(self) -> int:
        return len(self._rows)

    def add_item(
        self,
        key: object,
        title: str,
        badge: str = "",
        *,
        color_hex: str = "#2D7869",
        checked: bool = False,
        tooltip: str = "",
        badge_color_hex: str | None = None,
        search_blob: str = "",
    ) -> _GlassToggleRow:
        row = _GlassToggleRow(
            key,
            title,
            badge,
            color_hex=color_hex,
            checked=checked,
            tooltip=tooltip,
            badge_color_hex=badge_color_hex,
            search_blob=search_blob,
            parent=self._host,
        )
        row.clicked.connect(self._on_row_clicked)
        row.selected.connect(self._on_row_selected)
        self._vlay.insertWidget(len(self._rows), row)
        self._rows.append(row)
        self._by_key[key] = row
        if self._selected_key is None:
            self.set_selected_key(key)
        return row

    def _on_row_clicked(self, key: object, state: bool) -> None:
        self.item_toggled.emit(key, state)

    def _on_row_selected(self, key: object) -> None:
        self.set_selected_key(key)
        self.current_changed.emit(key)

    def set_selected_key(self, key: object) -> None:
        self._selected_key = key
        for r in self._rows:
            r.set_selected(r.key == key)

    def selected_key(self) -> object:
        return self._selected_key

    def checked_keys(self) -> list:
        return [r.key for r in self._rows if r.is_checked()]

    def set_checked(self, key: object, state: bool) -> None:
        row = self._by_key.get(key)
        if row is not None:
            row.set_checked(state)

    def set_item_color(self, key: object, color_hex: str) -> None:
        row = self._by_key.get(key)
        if row is not None:
            row.set_color(color_hex)

    def set_filter(self, text: str) -> None:
        q = (text or "").strip().lower()
        for r in self._rows:
            r.setVisible((not q) or (q in r.search_blob))

    def refresh_theme(self) -> None:
        for r in self._rows:
            r.update()


class TabTelemetry(QWidget):
    """Independent TELEMETRIE section (Archive + Acquisition + Synchronized Lap & GPS Analysis)."""

    toast_requested = Signal(str, str)  # message, kind

    def __init__(self, db: TelemetryDatabase | None = None, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self.db = db or TelemetryDatabase()
        self.setAcceptDrops(True)

        self._sessions_cache: list[dict] = []
        self._active_session: TelemetrySession | None = None
        self._effective_channels: dict[str, TelemetryChannel] = {}
        self._math_defs_by_name: dict[str, MathChannelDef] = {}
        self._remote_sessions: list[MyChronRemoteSession] = []
        self._last_cmp: LapComparisonResult | None = None
        self._last_probe: DeviceProbeResult | None = None
        self._import_worker: _TelemetryImportWorker | None = None
        self._probe_worker: _DeviceProbeWorker | None = None
        self._join_worker: _WifiJoinWorker | None = None
        self._dl_worker: _MyChronDownloadWorker | None = None

        self._channel_colors: dict[str, str] = {}
        self._channel_yranges: dict[str, tuple[float, float]] = {}
        self._updating_controls = False
        self._last_dt_state: str = ""
        self._last_dm_state: str = ""
        self._last_sec_lbl: str = ""
        self._last_live_texts: dict[str, str] = {}
        self._layout_save_timer = QTimer(self)
        self._layout_save_timer.setSingleShot(True)
        self._layout_save_timer.setInterval(320)
        self._layout_save_timer.timeout.connect(self._persist_modular_layout)

        self._build_ui()
        self.refresh_archive()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _notify(self, msg: str, kind: str = "info"):
        self.toast_requested.emit(msg, kind)

    def _on_theme_changed(self, _p=None):
        self._refresh_icons()
        if hasattr(self, "lst_laps"):
            self.lst_laps.refresh_theme()
        if hasattr(self, "lst_channels"):
            self.lst_channels.refresh_theme()
        self._style_modular_splitters()
        self._apply_delta_bar_theme()
        self._last_dt_state = ""
        self._last_dm_state = ""
        self._last_sec_lbl = ""
        if hasattr(self, "_dt_box"):
            self._apply_delta_box_tone(self._dt_box, "neutral")
            self._apply_delta_box_tone(self._dm_box, "neutral")

    # ------------------------------------------------------------------
    # Drag & Drop Multi-File Telemetry Import
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            exts = set(supported_telemetry_extensions()) | {".drk"}
            if any(Path(u.toLocalFile()).suffix.lower() in exts for u in event.mimeData().urls() if u.isLocalFile()):
                event.acceptProposedAction()
                return
        event.ignore()

    def dropEvent(self, event: QDropEvent):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.import_files_async(paths)
            event.acceptProposedAction()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(10)

        # Top View Switcher: Archivio e Acquisizione | Analisi Giri (no '&' mnemonic underline!)
        top_bar = QHBoxLayout()
        top_bar.setSpacing(10)
        self.view_switch = PillSegmentedControl(
            [("Archivio e Acquisizione", "folder"), ("Analisi Giri", "telemetry")],
            pill_style="gradient",
            height=38,
        )
        self.view_switch.currentChanged.connect(self._on_view_switched)
        top_bar.addWidget(self.view_switch)

        self.lbl_active_session_chip = QLabel("Nessuna sessione aperta")
        self.lbl_active_session_chip.setObjectName("MutedText")
        top_bar.addWidget(self.lbl_active_session_chip, 1)

        self.btn_import_quick = GlassButton("Importa Telemetria")
        self.btn_import_quick.setObjectName("PrimaryBtn")
        self.btn_import_quick.clicked.connect(self._browse_import_files)
        top_bar.addWidget(self.btn_import_quick)
        root.addLayout(top_bar)

        self.stack = QStackedWidget()
        self.view_archive = self._build_archive_view()
        self.view_analysis = self._build_analysis_view()
        self.stack.addWidget(self.view_archive)
        self.stack.addWidget(self.view_analysis)
        root.addWidget(self.stack, 1)

        self._refresh_icons()

    def _build_archive_view(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = AutoFadeScrollArea()
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(2, 2, 8, 8)
        lay.setSpacing(12)

        # Row 1: AiM MyChron 5 / 6 Acquisition Card + Manual Drag&Drop Import Card
        acq_row = QHBoxLayout()
        acq_row.setSpacing(12)

        # Card A: MyChron 5 / 6 Wi-Fi & Race Studio 3 / USB-C
        mc_card = FrostedGlassCard(radius=24, elevated=True)
        mcl = QVBoxLayout(mc_card)
        mcl.setContentsMargins(16, 14, 16, 14)
        mcl.setSpacing(8)

        mc_hdr = QHBoxLayout()
        mc_hdr.setSpacing(10)
        mc_hdr.addWidget(IconBadge("wifi", accent_role="accent", size=34))
        mc_t = QLabel("AiM MyChron 5 / 5S / 6 — Wi-Fi & Archivi Locali")
        mc_t.setObjectName("SectionTitle")
        mc_hdr.addWidget(mc_t, 1)
        self.btn_aim_info = GlassButton("Info Protocollo")
        self.btn_aim_info.setObjectName("GhostBtn")
        self.btn_aim_info.clicked.connect(self._show_aim_protocol_info)
        mc_hdr.addWidget(self.btn_aim_info)
        mcl.addLayout(mc_hdr)

        self.lbl_device_status = QLabel(
            "Premi 'Scansiona Dispositivi' per rilevare reti Wi-Fi MyChron 5/6, "
            "cartelle Race Studio 3 o volumi USB-C."
        )
        self.lbl_device_status.setObjectName("MutedText")
        self.lbl_device_status.setWordWrap(True)
        mcl.addWidget(self.lbl_device_status)

        mc_btns_1 = QHBoxLayout()
        mc_btns_1.setSpacing(8)
        self.btn_scan_devices = GlassButton("Scansiona Dispositivi")
        self.btn_scan_devices.clicked.connect(self._scan_mychron_async)

        self.cmb_aim_wifi = QComboBox()
        self.cmb_aim_wifi.addItem("Nessuna rete AiM rilevata", "")
        self.cmb_aim_wifi.setMinimumWidth(185)

        self.btn_join_wifi = GlassButton("Connetti Wi-Fi")
        self.btn_join_wifi.setEnabled(False)
        self.btn_join_wifi.clicked.connect(self._join_selected_wifi)

        mc_btns_1.addWidget(self.btn_scan_devices)
        mc_btns_1.addWidget(self.cmb_aim_wifi, 1)
        mc_btns_1.addWidget(self.btn_join_wifi)
        mcl.addLayout(mc_btns_1)

        mc_btns_2 = QHBoxLayout()
        mc_btns_2.setSpacing(8)
        self.ed_custom_ip = QLineEdit()
        self.ed_custom_ip.setPlaceholderText("IP MyChron (es. 10.0.0.1)")
        self.ed_custom_ip.setMinimumWidth(175)
        self.ed_custom_ip.setMaximumWidth(220)

        self.btn_import_rs3 = GlassButton("Importa da RS3 / USB-C")
        self.btn_import_rs3.setEnabled(False)
        self.btn_import_rs3.clicked.connect(self._import_discovered_rs3_files)

        mc_btns_2.addWidget(self.ed_custom_ip)
        mc_btns_2.addWidget(self.btn_import_rs3)
        mc_btns_2.addStretch()
        mcl.addLayout(mc_btns_2)

        # Live MyChron On-Device Sessions Panel (appears automatically once MyChron TCP :2000 responds!)
        self.mychron_sessions_box = QWidget()
        self.mychron_sessions_box.setAttribute(Qt.WA_TranslucentBackground, True)
        msl = QVBoxLayout(self.mychron_sessions_box)
        msl.setContentsMargins(0, 6, 0, 0)
        msl.setSpacing(6)

        ms_hdr = QHBoxLayout()
        ms_hdr.setSpacing(8)
        self.lbl_mychron_list_title = QLabel("Sessioni rilevate sul MyChron")
        self.lbl_mychron_list_title.setFont(make_tabular_font(9, QFont.DemiBold))
        self.btn_dl_selected_mc = GlassButton("Scarica Selezionate")
        self.btn_dl_selected_mc.setObjectName("PrimaryBtn")
        self.btn_dl_selected_mc.clicked.connect(self._download_selected_mychron_sessions)
        self.btn_dl_new_mc = GlassButton("Scarica Tutte le Nuove")
        self.btn_dl_new_mc.clicked.connect(self._download_all_new_mychron_sessions)
        ms_hdr.addWidget(self.lbl_mychron_list_title, 1)
        ms_hdr.addWidget(self.btn_dl_selected_mc)
        ms_hdr.addWidget(self.btn_dl_new_mc)
        msl.addLayout(ms_hdr)

        self.tbl_mychron_sessions = QTableWidget(0, 7)
        self.tbl_mychron_sessions.setHorizontalHeaderLabels([
            "File", "Data / Ora", "Pista", "Pilota", "Giri", "Dim.", "Stato"
        ])
        mhh = self.tbl_mychron_sessions.horizontalHeader()
        mhh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        mhh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        mhh.setSectionResizeMode(2, QHeaderView.Stretch)
        mhh.setSectionResizeMode(3, QHeaderView.Interactive)
        self.tbl_mychron_sessions.setColumnWidth(3, 110)
        mhh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        mhh.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        mhh.setSectionResizeMode(6, QHeaderView.ResizeToContents)
        style_modern_table(self.tbl_mychron_sessions, editable=False, row_height=30)
        self.tbl_mychron_sessions.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_mychron_sessions.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tbl_mychron_sessions.setMinimumHeight(130)
        self.tbl_mychron_sessions.setMaximumHeight(210)
        self.tbl_mychron_sessions.cellDoubleClicked.connect(lambda _r, _c: self._download_selected_mychron_sessions())
        msl.addWidget(self.tbl_mychron_sessions)

        self.mychron_sessions_box.setVisible(False)
        mcl.addWidget(self.mychron_sessions_box)

        # Card B: Manual Multi-File Import & Drag-and-Drop
        imp_card = FrostedGlassCard(radius=24, elevated=True)
        il = QVBoxLayout(imp_card)
        il.setContentsMargins(16, 14, 16, 14)
        il.setSpacing(8)

        ih = QHBoxLayout()
        ih.setSpacing(10)
        ih.addWidget(IconBadge("download", accent_role="indigo", size=34))
        it = QLabel("Importazione File & Drag-and-Drop")
        it.setObjectName("SectionTitle")
        ih.addWidget(it, 1)
        il.addLayout(ih)

        lbl_drop = QLabel(
            "Trascina uno o più file in questa schermata oppure selezionali manualmente.<br>"
            "Formati nativi: <b>.xrk</b>, <b>.xrz</b> (MyChron 5/5S/6 &amp; RS3), <b>.csv</b> (RS2/RS3), <b>.gpx</b>, <b>.ks_tel</b>."
        )
        lbl_drop.setTextFormat(Qt.RichText)
        lbl_drop.setObjectName("MutedText")
        lbl_drop.setWordWrap(True)
        il.addWidget(lbl_drop)

        ib_row = QHBoxLayout()
        ib_row.setSpacing(8)
        self.btn_browse_files = GlassButton("Seleziona File…")
        self.btn_browse_files.setObjectName("PrimaryBtn")
        self.btn_browse_files.clicked.connect(self._browse_import_files)
        self.btn_import_folder = GlassButton("Scansiona Cartella…")
        self.btn_import_folder.clicked.connect(self._browse_import_folder)
        ib_row.addWidget(self.btn_browse_files)
        ib_row.addWidget(self.btn_import_folder)
        ib_row.addStretch()
        il.addLayout(ib_row)

        acq_row.addWidget(mc_card, 3)
        acq_row.addWidget(imp_card, 2)
        lay.addLayout(acq_row)

        # Row 2: Archive Filter & Folder Management Card
        arch_card = FrostedGlassCard(radius=24, elevated=True)
        al = QVBoxLayout(arch_card)
        al.setContentsMargins(16, 14, 16, 16)
        al.setSpacing(10)

        flt_row = QHBoxLayout()
        flt_row.setSpacing(8)
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("Cerca per nome, pilota, pista, veicolo o note…")
        self.ed_search.textChanged.connect(self._apply_archive_filters)

        self.cmb_folder_filter = QComboBox()
        self.cmb_folder_filter.setMinimumWidth(145)
        self.cmb_folder_filter.currentIndexChanged.connect(self._apply_archive_filters)

        self.cmb_track_filter = QComboBox()
        self.cmb_track_filter.setMinimumWidth(135)
        self.cmb_track_filter.currentIndexChanged.connect(self._apply_archive_filters)

        self.cmb_vehicle_filter = QComboBox()
        self.cmb_vehicle_filter.setMinimumWidth(135)
        self.cmb_vehicle_filter.currentIndexChanged.connect(self._apply_archive_filters)

        self.btn_new_folder = GlassButton("+ Cartella")
        self.btn_new_folder.clicked.connect(self._create_folder_prompt)

        self.btn_del_folder = GlassButton("Rimuovi Cartella")
        self.btn_del_folder.setObjectName("GhostBtn")
        self.btn_del_folder.clicked.connect(self._delete_current_folder)

        flt_row.addWidget(self.ed_search, 2)
        flt_row.addWidget(self.cmb_folder_filter)
        flt_row.addWidget(self.cmb_track_filter)
        flt_row.addWidget(self.cmb_vehicle_filter)
        flt_row.addWidget(self.btn_new_folder)
        flt_row.addWidget(self.btn_del_folder)
        al.addLayout(flt_row)

        # Sessions Table (clean column widths preventing header clipping at 1280px+)
        self.tbl_sessions = QTableWidget(0, 9)
        self.tbl_sessions.setHorizontalHeaderLabels([
            "Sessione", "Cartella", "Pilota", "Data", "Pista", "Veicolo", "Giri", "Miglior", "GPS"
        ])
        hh = self.tbl_sessions.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for col_i, w_px in ((1, 118), (2, 115), (3, 98), (4, 122), (5, 145)):
            hh.setSectionResizeMode(col_i, QHeaderView.Interactive)
            self.tbl_sessions.setColumnWidth(col_i, w_px)
        hh.setSectionResizeMode(6, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(7, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(8, QHeaderView.ResizeToContents)
        style_modern_table(self.tbl_sessions, editable=False, row_height=34)
        self.tbl_sessions.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_sessions.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_sessions.setMinimumHeight(230)
        self.tbl_sessions.itemSelectionChanged.connect(self._on_session_row_selected)
        self.tbl_sessions.cellDoubleClicked.connect(lambda _r, _c: self._open_selected_session_analysis())
        al.addWidget(self.tbl_sessions, 1)

        # Archive Session Actions Bar
        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        self.btn_open_analysis = GlassButton("Apri Analisi Giri")
        self.btn_open_analysis.setObjectName("PrimaryBtn")
        self.btn_open_analysis.setEnabled(False)
        self.btn_open_analysis.clicked.connect(self._open_selected_session_analysis)

        self.btn_edit_sess = GlassButton("Modifica / Rinomina")
        self.btn_edit_sess.setEnabled(False)
        self.btn_edit_sess.clicked.connect(self._edit_selected_session)

        self.btn_dup_sess = GlassButton("Duplica")
        self.btn_dup_sess.setEnabled(False)
        self.btn_dup_sess.clicked.connect(self._duplicate_selected_session)

        self.btn_exp_sess = GlassButton("Esporta")
        self.btn_exp_sess.setEnabled(False)
        self.btn_exp_sess.clicked.connect(self._export_selected_session)

        self.btn_del_sess = GlassButton("Elimina")
        self.btn_del_sess.setObjectName("DangerBtn")
        self.btn_del_sess.setEnabled(False)
        self.btn_del_sess.clicked.connect(self._delete_selected_session)

        act_row.addWidget(self.btn_open_analysis)
        act_row.addWidget(self.btn_edit_sess)
        act_row.addWidget(self.btn_dup_sess)
        act_row.addWidget(self.btn_exp_sess)
        act_row.addStretch()
        act_row.addWidget(self.btn_del_sess)
        al.addLayout(act_row)

        # Quick Session Detail Strip
        self.lbl_session_detail = QLabel(
            "Seleziona una sessione dall'archivio per vederne i dettagli o fai doppio clic per aprire l'analisi."
        )
        self.lbl_session_detail.setTextFormat(Qt.RichText)
        self.lbl_session_detail.setObjectName("MutedText")
        self.lbl_session_detail.setWordWrap(True)
        al.addWidget(self.lbl_session_detail)

        lay.addWidget(arch_card, 1)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        return page

    def _build_analysis_view(self) -> QWidget:
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Race Studio 3-Grade Analysis Toolbar + High-Contrast Delta Bar (all zoom/pan via gestures!)
        tb_card = FrostedGlassCard(radius=20, elevated=True, enable_tilt=False)
        tb_outer = QVBoxLayout(tb_card)
        tb_outer.setContentsMargins(12, 8, 12, 8)
        tb_outer.setSpacing(6)

        tbl = QHBoxLayout()
        tbl.setSpacing(6)

        self.btn_back_archive = GlassButton("Archivio")
        self.btn_back_archive.setObjectName("GhostBtn")
        self.btn_back_archive.clicked.connect(lambda: self.view_switch.set_current_index(0))

        lbl_ref = QLabel("Giro Rif.:")
        lbl_ref.setObjectName("MutedText")
        self.cmb_ref_lap = QComboBox()
        self.cmb_ref_lap.setMinimumWidth(140)
        self.cmb_ref_lap.currentIndexChanged.connect(self._recompute_analysis)

        self.seg_axis = PillSegmentedControl([("Distanza", "ruler"), ("Tempo", "gauge")], pill_style="white", height=30)
        self.seg_axis.currentChanged.connect(lambda _i: self._recompute_analysis())

        self.seg_layout = PillSegmentedControl([("Impila", "layers"), ("Unisci", "chart")], pill_style="white", height=30)
        self.seg_layout.currentChanged.connect(lambda _i: self._recompute_analysis())

        self.btn_add_func = GlassButton("+ Funzione")
        self.btn_add_func.setObjectName("PrimaryBtn")
        self.btn_add_func.setToolTip("Crea una funzione matematica sui grafici stile Race Studio (es. Slip Elica, dV/dt, G Combinato)")
        self.btn_add_func.clicked.connect(self._open_add_math_channel_dialog)

        self.btn_toggle_left = GlassButton("Canali")
        self.btn_toggle_left.setCheckable(True)
        self.btn_toggle_left.setChecked(True)
        self.btn_toggle_left.setToolTip("Mostra o nascondi il pannello laterale sinistro (Giri e Canali)")
        self.btn_toggle_left.toggled.connect(self._on_toggle_left_panel)

        self.btn_toggle_right = GlassButton("Live & GPS")
        self.btn_toggle_right.setCheckable(True)
        self.btn_toggle_right.setChecked(True)
        self.btn_toggle_right.setToolTip("Mostra o nascondi il pannello laterale destro (Valori Live e Circuito GPS)")
        self.btn_toggle_right.toggled.connect(self._on_toggle_right_panel)

        self.btn_toggle_sectors = GlassButton("Analisi & Settori")
        self.btn_toggle_sectors.setCheckable(True)
        self.btn_toggle_sectors.setChecked(False)
        self.btn_toggle_sectors.setToolTip("Mostra o nascondi il pannello di analisi automatica e tabella settori")
        self.btn_toggle_sectors.toggled.connect(self._on_toggle_sectors_panel)

        self.btn_toggle_side = GlassButton("Espandi Grafici")
        self.btn_toggle_side.setCheckable(True)
        self.btn_toggle_side.toggled.connect(self._on_toggle_side_panels)

        tbl.addWidget(self.btn_back_archive)
        tbl.addWidget(lbl_ref)
        tbl.addWidget(self.cmb_ref_lap)
        tbl.addWidget(self.seg_axis)
        tbl.addWidget(self.seg_layout)
        tbl.addStretch()
        tbl.addWidget(self.btn_add_func)
        tbl.addWidget(self.btn_toggle_left)
        tbl.addWidget(self.btn_toggle_right)
        tbl.addWidget(self.btn_toggle_sectors)
        tbl.addWidget(self.btn_toggle_side)
        tb_outer.addLayout(tbl)

        # Row 2: Dedicated High-Contrast Delta Bar (ALWAYS visible, framed pill boxes for Δ TEMPO & Δ METRI!)
        self.delta_bar_widget = QWidget()
        self.delta_bar_widget.setAttribute(Qt.WA_TranslucentBackground, True)
        self.delta_bar_widget.setMinimumHeight(40)
        delta_strip = QHBoxLayout(self.delta_bar_widget)
        delta_strip.setContentsMargins(0, 2, 0, 0)
        delta_strip.setSpacing(10)

        # Pill 1: Δ TEMPO
        self._dt_box = QWidget()
        self._dt_box.setMinimumHeight(36)
        dt_l = QHBoxLayout(self._dt_box)
        dt_l.setContentsMargins(12, 4, 14, 4)
        dt_l.setSpacing(8)
        self._lbl_dt_cap = QLabel("Δ TEMPO")
        self.lbl_live_dt_deltas = QLabel("0.000 s")
        self.lbl_live_dt_deltas.setTextFormat(Qt.RichText)
        self.lbl_live_dt_deltas.setFont(make_tabular_font(15, QFont.Bold))
        self.lbl_live_dt_deltas.setStyleSheet("background: transparent; border: none;")
        dt_l.addWidget(self._lbl_dt_cap)
        dt_l.addWidget(self.lbl_live_dt_deltas)

        # Pill 2: Δ METRI
        self._dm_box = QWidget()
        self._dm_box.setMinimumHeight(36)
        dm_l = QHBoxLayout(self._dm_box)
        dm_l.setContentsMargins(12, 4, 14, 4)
        dm_l.setSpacing(8)
        self._lbl_dm_cap = QLabel("Δ METRI")
        self.lbl_live_dm_deltas = QLabel("0.0 m")
        self.lbl_live_dm_deltas.setTextFormat(Qt.RichText)
        self.lbl_live_dm_deltas.setFont(make_tabular_font(15, QFont.Bold))
        self.lbl_live_dm_deltas.setStyleSheet("background: transparent; border: none;")
        dm_l.addWidget(self._lbl_dm_cap)
        dm_l.addWidget(self.lbl_live_dm_deltas)

        self._apply_delta_box_tone(self._dt_box, "neutral")
        self._apply_delta_box_tone(self._dm_box, "neutral")

        self.lbl_live_sector = QLabel("")
        self.lbl_live_sector.setFont(make_tabular_font(9, QFont.Bold))

        self._lbl_cur_cap = QLabel("Cursore:")
        self._lbl_cur_dot = QLabel("•")

        self.lbl_live_time_val = QLabel("— s")
        self.lbl_live_time_val.setFont(make_tabular_font(10, QFont.DemiBold))

        self.lbl_live_dist_val = QLabel("— m")
        self.lbl_live_dist_val.setFont(make_tabular_font(10, QFont.DemiBold))

        delta_strip.addWidget(self._dt_box, 0)
        delta_strip.addWidget(self._dm_box, 0)
        delta_strip.addStretch(1)
        delta_strip.addWidget(self.lbl_live_sector)
        delta_strip.addWidget(self._lbl_cur_cap)
        delta_strip.addWidget(self.lbl_live_time_val)
        delta_strip.addWidget(self._lbl_cur_dot)
        delta_strip.addWidget(self.lbl_live_dist_val)
        tb_outer.addWidget(self.delta_bar_widget)
        self._apply_delta_bar_theme()

        root.addWidget(tb_card)

        # 3-Pane FULLY MODULAR Splitter: Resizable Left | MASSIVE Center Charts | Resizable Right
        self.analysis_splitter = QSplitter(Qt.Horizontal)
        self.analysis_splitter.setChildrenCollapsible(True)
        self.analysis_splitter.setHandleWidth(7)

        # LEFT PANEL: Freely resizable Laps & Channels panel with internal vertical splitter!
        self.left_ctrl_card = FrostedGlassCard(radius=22, elevated=True, enable_tilt=False)
        self.left_ctrl_card.setMinimumWidth(136)
        self.left_ctrl_card.setMaximumWidth(440)
        lcl = QVBoxLayout(self.left_ctrl_card)
        lcl.setContentsMargins(8, 10, 8, 10)
        lcl.setSpacing(4)

        self.left_v_splitter = QSplitter(Qt.Vertical)
        self.left_v_splitter.setChildrenCollapsible(False)
        self.left_v_splitter.setHandleWidth(6)

        # Top sub-pane: Laps
        laps_pane = QWidget()
        laps_pane.setAttribute(Qt.WA_TranslucentBackground, True)
        laps_pane.setStyleSheet("background: transparent;")
        laps_lay = QVBoxLayout(laps_pane)
        laps_lay.setContentsMargins(0, 0, 0, 2)
        laps_lay.setSpacing(5)

        lap_hdr = QHBoxLayout()
        lap_hdr.setSpacing(3)
        lbl_laps = QLabel("Giri")
        lbl_laps.setObjectName("SectionTitle")
        self.btn_detect_oval_laps = GlassButton("Ovale")
        self.btn_detect_oval_laps.setObjectName("CompactPillBtn")
        self.btn_detect_oval_laps.setToolTip("Rileva automaticamente i giri su circuito ovale/boe dai dati GPS")
        self.btn_detect_oval_laps.clicked.connect(self._redetect_oval_laps)
        self.btn_rename_lap = GlassButton("Rin.")
        self.btn_rename_lap.setObjectName("CompactPillBtn")
        self.btn_rename_lap.setToolTip("Rinomina il giro selezionato")
        self.btn_rename_lap.clicked.connect(self._rename_selected_lap)
        lap_hdr.addWidget(lbl_laps)
        lap_hdr.addStretch()
        lap_hdr.addWidget(self.btn_detect_oval_laps)
        lap_hdr.addWidget(self.btn_rename_lap)
        laps_lay.addLayout(lap_hdr)

        self.lst_laps = _GlassToggleList()
        self.lst_laps.setMinimumHeight(88)
        self.lst_laps.item_toggled.connect(self._on_lap_check_changed)
        laps_lay.addWidget(self.lst_laps, 1)

        # Bottom sub-pane: Channels
        chs_pane = QWidget()
        chs_pane.setAttribute(Qt.WA_TranslucentBackground, True)
        chs_pane.setStyleSheet("background: transparent;")
        chs_lay = QVBoxLayout(chs_pane)
        chs_lay.setContentsMargins(0, 2, 0, 0)
        chs_lay.setSpacing(5)

        ch_hdr = QHBoxLayout()
        ch_hdr.setSpacing(3)
        lbl_chs = QLabel("Canali")
        lbl_chs.setObjectName("SectionTitle")
        self.btn_edit_func = GlassButton("Mod.")
        self.btn_edit_func.setObjectName("CompactPillBtn")
        self.btn_edit_func.setToolTip("Modifica la funzione matematica selezionata")
        self.btn_edit_func.setVisible(False)
        self.btn_edit_func.clicked.connect(self._edit_selected_math_channel)
        self.btn_del_func = GlassButton("✕")
        self.btn_del_func.setObjectName("CompactPillBtn")
        self.btn_del_func.setToolTip("Elimina la funzione matematica selezionata")
        self.btn_del_func.setVisible(False)
        self.btn_del_func.clicked.connect(self._delete_selected_math_channel)
        ch_hdr.addWidget(lbl_chs)
        ch_hdr.addStretch()
        ch_hdr.addWidget(self.btn_edit_func)
        ch_hdr.addWidget(self.btn_del_func)
        chs_lay.addLayout(ch_hdr)

        self.ed_channel_search = QLineEdit()
        self.ed_channel_search.setPlaceholderText("Filtra canali…")
        self.ed_channel_search.setFixedHeight(28)
        self.ed_channel_search.textChanged.connect(lambda txt: self.lst_channels.set_filter(txt))
        chs_lay.addWidget(self.ed_channel_search)

        self.lst_channels = _GlassToggleList()
        self.lst_channels.setMinimumHeight(120)
        self.lst_channels.item_toggled.connect(self._on_channel_check_changed)
        self.lst_channels.current_changed.connect(self._on_channel_selection_changed)
        chs_lay.addWidget(self.lst_channels, 1)

        ch_tools = QHBoxLayout()
        ch_tools.setSpacing(4)
        self.btn_ch_solo = GlassButton("Solo")
        self.btn_ch_solo.setObjectName("CompactPillBtn")
        self.btn_ch_solo.setToolTip("Mostra solo il canale selezionato")
        self.btn_ch_solo.clicked.connect(self._solo_selected_channel)
        self.btn_ch_color = GlassButton("Col.")
        self.btn_ch_color.setObjectName("CompactPillBtn")
        self.btn_ch_color.setToolTip("Personalizza il colore del canale selezionato")
        self.btn_ch_color.clicked.connect(self._pick_channel_color)
        self.btn_ch_scale = GlassButton("Y")
        self.btn_ch_scale.setObjectName("CompactPillBtn")
        self.btn_ch_scale.setToolTip("Imposta scala Y manuale o automatica")
        self.btn_ch_scale.clicked.connect(self._configure_channel_scale)
        ch_tools.addWidget(self.btn_ch_solo, 1)
        ch_tools.addWidget(self.btn_ch_color, 1)
        ch_tools.addWidget(self.btn_ch_scale, 1)
        chs_lay.addLayout(ch_tools)

        self.left_v_splitter.addWidget(laps_pane)
        self.left_v_splitter.addWidget(chs_pane)
        self.left_v_splitter.setStretchFactor(0, 4)
        self.left_v_splitter.setStretchFactor(1, 6)
        self.left_v_splitter.setSizes([190, 340])
        lcl.addWidget(self.left_v_splitter, 1)

        # CENTER PANEL: Spacious Synchronized Multi-Channel Charts (Main Character!)
        self.center_charts_card = FrostedGlassCard(radius=22, elevated=True, enable_tilt=False)
        self.center_charts_card.setMinimumWidth(340)
        ccl = QVBoxLayout(self.center_charts_card)
        ccl.setContentsMargins(10, 8, 10, 8)
        ccl.setSpacing(4)
        self.charts_panel = TelemetryChartsPanel()
        ccl.addWidget(self.charts_panel, 1)

        # RIGHT PANEL (Freely resizable horizontally AND vertically via `right_v_splitter`!):
        #   TOP: Crisp Live Selected Channel Values at Cursor
        #   MIDDLE (optional, hidden by default): Automatic Sector Analysis toggled by 'Analisi & Settori'
        #   BOTTOM: Resizable GPS Circuit Map
        self.right_panel = QWidget()
        self.right_panel.setMinimumWidth(168)
        self.right_panel.setMaximumWidth(520)
        rpl = QVBoxLayout(self.right_panel)
        rpl.setContentsMargins(0, 0, 0, 0)
        rpl.setSpacing(0)

        self.right_v_splitter = QSplitter(Qt.Vertical)
        self.right_v_splitter.setChildrenCollapsible(False)
        self.right_v_splitter.setHandleWidth(6)

        # TOP-RIGHT CARD: Selected Channels Live Values (ultra-legible & compact)
        self.live_readout_card = FrostedGlassCard(radius=20, elevated=True, enable_tilt=False)
        self.live_readout_card.setMinimumHeight(105)
        lrl = QVBoxLayout(self.live_readout_card)
        lrl.setContentsMargins(10, 8, 10, 8)
        lrl.setSpacing(6)

        lr_hdr = QHBoxLayout()
        lr_hdr.setSpacing(6)
        lr_hdr.addWidget(IconBadge("gauge", accent_role="accent", size=22))
        lr_title = QLabel("Valori Live")
        lr_title.setObjectName("SectionTitle")
        lr_hdr.addWidget(lr_title, 1)
        lrl.addLayout(lr_hdr)

        # Scrollable High-Contrast Selected Channels Real-Time Values
        self._live_ch_scroll = AutoFadeScrollArea()
        self._live_ch_scroll.setWidgetResizable(True)
        self._live_ch_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._live_ch_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._live_ch_host = QWidget()
        self._live_ch_host.setAttribute(Qt.WA_TranslucentBackground, True)
        self._live_ch_host.setStyleSheet("background: transparent;")
        self._live_ch_lay = QVBoxLayout(self._live_ch_host)
        self._live_ch_lay.setContentsMargins(0, 1, 2, 1)
        self._live_ch_lay.setSpacing(4)
        self._live_ch_lay.addStretch(1)
        self._live_ch_scroll.setWidget(self._live_ch_host)
        lrl.addWidget(self._live_ch_scroll, 1)
        self.right_v_splitter.addWidget(self.live_readout_card)

        # OPTIONAL ON-DEMAND PANEL: Automatic Summary & Sectors (HIDDEN by default, toggled via button!)
        self.summary_card = FrostedGlassCard(radius=20, elevated=True, enable_tilt=False)
        self.summary_card.setMinimumHeight(115)
        sl = QVBoxLayout(self.summary_card)
        sl.setContentsMargins(10, 8, 10, 8)
        sl.setSpacing(5)
        st_lbl = QLabel("Analisi & Settori")
        st_lbl.setObjectName("SectionTitle")
        sl.addWidget(st_lbl)

        self.lbl_summary_kpis = QLabel("Apri una sessione dall'archivio.")
        self.lbl_summary_kpis.setTextFormat(Qt.RichText)
        self.lbl_summary_kpis.setWordWrap(True)
        sl.addWidget(self.lbl_summary_kpis)

        self.tbl_sectors = QTableWidget(0, 4)
        self.tbl_sectors.setHorizontalHeaderLabels(["Giro", "S1", "S2", "S3"])
        self.tbl_sectors.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl_sectors.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        style_modern_table(self.tbl_sectors, editable=False, row_height=32)
        self.tbl_sectors.setWordWrap(True)
        self.tbl_sectors.setMaximumHeight(128)
        sl.addWidget(self.tbl_sectors)

        self.lbl_anomalies = QLabel("")
        self.lbl_anomalies.setTextFormat(Qt.RichText)
        self.lbl_anomalies.setObjectName("MutedText")
        self.lbl_anomalies.setWordWrap(True)
        sl.addWidget(self.lbl_anomalies)
        self.summary_card.setVisible(False)
        self.right_v_splitter.addWidget(self.summary_card)

        # BOTTOM-RIGHT CARD: Resizable GPS Track Map
        self.gps_card = FrostedGlassCard(radius=20, elevated=True, enable_tilt=False)
        self.gps_card.setMinimumHeight(135)
        gl = QVBoxLayout(self.gps_card)
        gl.setContentsMargins(9, 8, 9, 8)
        gl.setSpacing(4)
        gh = QHBoxLayout()
        gh.setSpacing(6)
        gh.addWidget(IconBadge("map", accent_role="accent", size=22))
        gt = QLabel("Circuito GPS")
        gt.setObjectName("SectionTitle")
        gh.addWidget(gt, 1)
        gl.addLayout(gh)
        self.gps_map = TelemetryGpsMapWidget()
        gl.addWidget(self.gps_map, 1)
        self.right_v_splitter.addWidget(self.gps_card)

        self.right_v_splitter.setStretchFactor(0, 6)
        self.right_v_splitter.setStretchFactor(1, 4)
        self.right_v_splitter.setStretchFactor(2, 5)
        self.right_v_splitter.setSizes([280, 0, 240])
        rpl.addWidget(self.right_v_splitter, 1)

        # Bidirectional cursor synchronization between charts, top delta bar, slim live panel, and GPS map!
        self.charts_panel.cursor_moved.connect(self.gps_map.update_cursor)
        self.charts_panel.cursor_snapshot.connect(self._update_live_readout_panel)
        self.gps_map.track_position_clicked.connect(lambda x: self.charts_panel.set_cursor_x(x, emit_signal=False))

        self.analysis_splitter.addWidget(self.left_ctrl_card)
        self.analysis_splitter.addWidget(self.center_charts_card)
        self.analysis_splitter.addWidget(self.right_panel)
        self.analysis_splitter.setStretchFactor(0, 1)
        self.analysis_splitter.setStretchFactor(1, 10)
        self.analysis_splitter.setStretchFactor(2, 2)
        self.analysis_splitter.setSizes([196, 916, 224])

        self._style_modular_splitters()
        self._restore_modular_layout()
        self.analysis_splitter.splitterMoved.connect(lambda *_a: self._layout_save_timer.start())
        self.left_v_splitter.splitterMoved.connect(lambda *_a: self._layout_save_timer.start())
        self.right_v_splitter.splitterMoved.connect(lambda *_a: self._layout_save_timer.start())

        root.addWidget(self.analysis_splitter, 1)
        return page

    def _style_modular_splitters(self):
        pal = get_theme_manager().palette
        h_qss = (
            f"QSplitter {{ background: transparent; }}"
            f"QSplitter::handle:horizontal {{"
            f" background: {pal.border_subtle}; border-radius: 3px; margin: 28px 1px; }}"
            f"QSplitter::handle:horizontal:hover {{ background: {pal.accent}; }}"
        )
        v_qss = (
            f"QSplitter {{ background: transparent; }}"
            f"QSplitter::handle:vertical {{"
            f" background: {pal.border_subtle}; border-radius: 2px; margin: 1px 22px; }}"
            f"QSplitter::handle:vertical:hover {{ background: {pal.accent}; }}"
        )
        if hasattr(self, "analysis_splitter"):
            self.analysis_splitter.setStyleSheet(h_qss)
        if hasattr(self, "left_v_splitter"):
            self.left_v_splitter.setStyleSheet(v_qss)
        if hasattr(self, "right_v_splitter"):
            self.right_v_splitter.setStyleSheet(v_qss)

    def _apply_delta_bar_theme(self):
        if not hasattr(self, "_lbl_dt_cap"):
            return
        pal = get_theme_manager().palette
        cap_qss = (
            f"color: {pal.text_secondary}; font-size: 10.5px; font-weight: 800; "
            f"letter-spacing: 0.5px; background: transparent; border: none;"
        )
        self._lbl_dt_cap.setStyleSheet(cap_qss)
        self._lbl_dm_cap.setStyleSheet(cap_qss)
        cur_qss = f"color: {pal.text_secondary}; background: transparent; border: none;"
        val_qss = f"color: {pal.text_primary}; background: transparent; border: none;"
        self._lbl_cur_cap.setStyleSheet(cur_qss)
        self._lbl_cur_dot.setStyleSheet(cur_qss)
        self.lbl_live_time_val.setStyleSheet(val_qss)
        self.lbl_live_dist_val.setStyleSheet(val_qss)

    def _apply_delta_box_tone(self, box: QWidget, tone: str):
        """Style a prominent Δ TEMPO / Δ METRI pill box (tone: 'fast' | 'slow' | 'neutral')."""
        pal = get_theme_manager().palette
        if tone == "fast":
            c = parse_color(pal.success)
            bg = f"rgba({c.red()}, {c.green()}, {c.blue()}, {0.16 if not pal.is_dark else 0.24})"
            bd = pal.success
        elif tone == "slow":
            c = parse_color(pal.error)
            bg = f"rgba({c.red()}, {c.green()}, {c.blue()}, {0.15 if not pal.is_dark else 0.23})"
            bd = pal.error
        else:
            bg = "rgba(255, 255, 255, 0.52)" if not pal.is_dark else "rgba(255, 255, 255, 0.08)"
            bd = pal.border_control
        box.setStyleSheet(
            f"QWidget {{ background-color: {bg}; border: 1.5px solid {bd}; border-radius: 12px; }}"
        )

    def _persist_modular_layout(self):
        if not hasattr(self, "analysis_splitter"):
            return
        try:
            hs = self.analysis_splitter.sizes()
            lvs = self.left_v_splitter.sizes()
            rvs = self.right_v_splitter.sizes()
            if sum(hs) > 200:
                get_theme_manager().set_telemetry_layout({
                    "h_sizes": hs,
                    "left_v_sizes": lvs,
                    "right_v_sizes": rvs,
                })
        except Exception:
            pass

    def _restore_modular_layout(self):
        saved = get_theme_manager().telemetry_layout
        if not saved:
            return
        try:
            hs = saved.get("h_sizes")
            if isinstance(hs, list) and len(hs) == 3 and sum(hs) > 200 and hs[1] >= 340:
                self.analysis_splitter.setSizes([int(x) for x in hs])
            lvs = saved.get("left_v_sizes")
            if isinstance(lvs, list) and len(lvs) == 2 and sum(lvs) > 120:
                self.left_v_splitter.setSizes([int(x) for x in lvs])
            rvs = saved.get("right_v_sizes")
            if isinstance(rvs, list) and len(rvs) == 3 and sum(rvs) > 120:
                self.right_v_splitter.setSizes([int(x) for x in rvs])
        except Exception:
            pass

    def _refresh_icons(self):
        pal = get_theme_manager().palette
        self.btn_import_quick.setIcon(svg_icon("download", "#FFFFFF", 14))
        self.btn_browse_files.setIcon(svg_icon("folder", "#FFFFFF", 14))
        self.btn_scan_devices.setIcon(svg_icon("wifi", pal.accent, 14))
        self.btn_open_analysis.setIcon(svg_icon("telemetry", "#FFFFFF", 14))
        self.btn_edit_sess.setIcon(svg_icon("edit", pal.text_primary, 13))
        self.btn_dup_sess.setIcon(svg_icon("copy", pal.text_primary, 13))
        self.btn_exp_sess.setIcon(svg_icon("export", pal.text_primary, 13))
        self.btn_del_sess.setIcon(svg_icon("trash", pal.error, 13))

    # ------------------------------------------------------------------
    # View Switching & Archive Management
    # ------------------------------------------------------------------
    def _on_view_switched(self, idx: int):
        self.stack.setCurrentIndex(idx)
        if idx == 1 and self._active_session is None and self._sessions_cache:
            self.open_session_in_analysis(self._sessions_cache[0]["session_id"])

    def refresh_archive(self):
        cur_folder = self.cmb_folder_filter.currentData() or ""
        cur_track = self.cmb_track_filter.currentData() or ""
        cur_veh = self.cmb_vehicle_filter.currentData() or ""

        self.cmb_folder_filter.blockSignals(True)
        self.cmb_track_filter.blockSignals(True)
        self.cmb_vehicle_filter.blockSignals(True)

        self.cmb_folder_filter.clear()
        self.cmb_folder_filter.addItem("Tutte le cartelle", "")
        for fd in self.db.list_folders():
            self.cmb_folder_filter.addItem(fd, fd)
        fi = self.cmb_folder_filter.findData(cur_folder)
        if fi >= 0:
            self.cmb_folder_filter.setCurrentIndex(fi)

        self.cmb_track_filter.clear()
        self.cmb_track_filter.addItem("Tutte le piste", "")
        for tr in self.db.distinct_values("track"):
            self.cmb_track_filter.addItem(tr, tr)
        ti = self.cmb_track_filter.findData(cur_track)
        if ti >= 0:
            self.cmb_track_filter.setCurrentIndex(ti)

        self.cmb_vehicle_filter.clear()
        self.cmb_vehicle_filter.addItem("Tutti i veicoli", "")
        for vh in self.db.distinct_values("vehicle"):
            self.cmb_vehicle_filter.addItem(vh, vh)
        vi = self.cmb_vehicle_filter.findData(cur_veh)
        if vi >= 0:
            self.cmb_vehicle_filter.setCurrentIndex(vi)

        self.cmb_folder_filter.blockSignals(False)
        self.cmb_track_filter.blockSignals(False)
        self.cmb_vehicle_filter.blockSignals(False)
        self._apply_archive_filters()

    def _apply_archive_filters(self):
        rows = self.db.list_sessions(
            search=self.ed_search.text(),
            folder=str(self.cmb_folder_filter.currentData() or ""),
            track=str(self.cmb_track_filter.currentData() or ""),
            vehicle=str(self.cmb_vehicle_filter.currentData() or ""),
        )
        self._sessions_cache = rows
        self.tbl_sessions.setRowCount(len(rows))
        for r, rec in enumerate(rows):
            raw_date = str(rec.get("date_str", "") or "")
            vals = [
                str(rec.get("name", "")),
                str(rec.get("folder", "") or "—"),
                str(rec.get("driver", "") or "—"),
                _format_short_date(raw_date),
                str(rec.get("track", "") or "—"),
                str(rec.get("vehicle", "") or "—"),
                str(rec.get("lap_count", 0)),
                format_lap_time(rec.get("best_lap_s")),
                "Sì" if rec.get("has_gps") else "No",
            ]
            for c, txt in enumerate(vals):
                it = QTableWidgetItem(txt)
                it.setToolTip(raw_date if (c == 3 and raw_date) else txt)
                if c == 0:
                    it.setData(Qt.UserRole, rec["session_id"])
                if c >= 6:
                    it.setTextAlignment(Qt.AlignCenter)
                self.tbl_sessions.setItem(r, c, it)
        self._on_session_row_selected()

    def _selected_session_row(self) -> dict | None:
        r = self.tbl_sessions.currentRow()
        if 0 <= r < len(self._sessions_cache):
            return self._sessions_cache[r]
        return None

    def _on_session_row_selected(self):
        rec = self._selected_session_row()
        has_sel = rec is not None
        for btn in (self.btn_open_analysis, self.btn_edit_sess, self.btn_dup_sess, self.btn_exp_sess, self.btn_del_sess):
            btn.setEnabled(has_sel)
        if not rec:
            self.lbl_session_detail.setText(
                f"Archivio telemetrie: {len(self._sessions_cache)} sessioni visualizzate. "
                "Importa file .xrk / .xrz / .csv / .gpx o trascinali qui."
            )
            return
        notes_part = f" • Note: {rec['notes']}" if rec.get("notes") else ""
        self.lbl_session_detail.setText(
            f"<b>{rec['name']}</b> — Dispositivo: {rec.get('device') or '—'} • "
            f"Durata: {format_lap_time(rec.get('duration_s'))} • "
            f"File originale conservato: {rec.get('original_filename') or '—'}{notes_part}"
        )

    def _create_folder_prompt(self):
        dlg = _SimpleInputDialog("Nuova Cartella Telemetrie", "Nome della nuova cartella o gruppo:", parent=self)
        if dlg.exec() == QDialog.Accepted and dlg.text_value():
            self.db.create_folder(dlg.text_value())
            self.refresh_archive()
            self._notify(f"Cartella '{dlg.text_value()}' creata.", "success")

    def _delete_current_folder(self):
        fd = str(self.cmb_folder_filter.currentData() or "")
        if not fd:
            self._notify("Seleziona prima una cartella specifica dal menu a tendina.", "warning")
            return
        dlg = GlassDialog(
            self,
            title="Elimina Cartella",
            message=f"Vuoi rimuovere la cartella '{fd}'? Le sessioni contenute non verranno eliminate e torneranno nella radice.",
            kind="warning",
            buttons=[("Annulla", "cancel", ""), ("Rimuovi Cartella", "confirm", "DangerBtn")],
        )
        dlg.exec()
        if dlg.chosen_action == "confirm":
            self.db.delete_folder(fd)
            self.refresh_archive()
            self._notify(f"Cartella '{fd}' rimossa.", "info")

    def _edit_selected_session(self):
        rec = self._selected_session_row()
        if not rec:
            return
        dlg = _SessionEditDialog(rec, self.db.list_folders(), parent=self)
        if dlg.exec() == QDialog.Accepted:
            self.db.update_session_metadata(rec["session_id"], **dlg.values())
            self.refresh_archive()
            if self._active_session and self._active_session.session_id == rec["session_id"]:
                self.open_session_in_analysis(rec["session_id"], switch_view=False)
            self._notify("Dettagli sessione aggiornati.", "success")

    def _duplicate_selected_session(self):
        rec = self._selected_session_row()
        if not rec:
            return
        dup = self.db.duplicate_session(rec["session_id"])
        self.refresh_archive()
        self._notify(f"Sessione duplicata come '{dup.name}'.", "success")

    def _delete_selected_session(self):
        rec = self._selected_session_row()
        if not rec:
            return
        dlg = GlassDialog(
            self,
            title="Conferma Eliminazione Sessione",
            message=(
                f"Vuoi eliminare definitivamente la sessione '{rec['name']}'?\n"
                "Verranno rimossi anche i dati archiviati e la copia del file originale in KaioScale."
            ),
            kind="warning",
            buttons=[("Annulla", "cancel", ""), ("Elimina Definitivamente", "confirm", "DangerBtn")],
        )
        dlg.exec()
        if dlg.chosen_action == "confirm":
            sid = rec["session_id"]
            self.db.delete_session(sid)
            if self._active_session and self._active_session.session_id == sid:
                self._active_session = None
                self.lbl_active_session_chip.setText("Nessuna sessione aperta")
            self.refresh_archive()
            self._notify("Sessione eliminata dall'archivio.", "info")

    def _export_selected_session(self):
        rec = self._selected_session_row()
        if not rec:
            return
        def_name = f"{rec['name']}.ks_tel"
        fp, filt = QFileDialog.getSaveFileName(
            self,
            "Esporta Sessione Telemetrica",
            str(get_exports_dir() / def_name),
            "KaioScale Telemetria (*.ks_tel);;CSV Tabellare (*.csv)",
        )
        if not fp:
            return
        fmt = "csv" if fp.lower().endswith(".csv") or "CSV" in filt else "ks_tel"
        out = self.db.export_session(rec["session_id"], fp, fmt=fmt)
        self._notify(f"Sessione esportata in {out.name}.", "success")

    # ------------------------------------------------------------------
    # Acquisition: Manual Import + AiM MyChron 5 / 6 Real Probe
    # ------------------------------------------------------------------
    def _browse_import_files(self):
        exts = " ".join(f"*{e}" for e in supported_telemetry_extensions())
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Importa File Telemetria (AiM MyChron / CSV / GPX)",
            str(Path.home()),
            f"File Telemetria ({exts});;Tutti i file (*.*)",
        )
        if files:
            self.import_files_async(files)

    def _browse_import_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Seleziona Cartella Dati Race Studio 3 / MyChron", str(Path.home()))
        if not folder:
            return
        exts = set(supported_telemetry_extensions())
        found = [str(p) for p in sorted(Path(folder).rglob("*")) if p.is_file() and p.suffix.lower() in exts]
        if not found:
            self._notify("Nessun file telemetrico supportato trovato nella cartella selezionata.", "warning")
            return
        self.import_files_async(found[:50])

    def import_files_async(self, paths: list[str]):
        if not paths:
            return
        if self._import_worker and self._import_worker.isRunning():
            self._notify("Importazione già in corso, attendi il completamento.", "info")
            return
        folder = str(self.cmb_folder_filter.currentData() or "")
        self.btn_import_quick.setEnabled(False)
        self.btn_browse_files.setEnabled(False)
        self._import_worker = _TelemetryImportWorker(self.db, paths, folder=folder)
        self._import_worker.finished_batch.connect(self._on_import_finished)
        self._import_worker.start()

    def _on_import_finished(self, imported: list, errors: list):
        self.btn_import_quick.setEnabled(True)
        self.btn_browse_files.setEnabled(True)
        self.refresh_archive()

        if imported:
            self._notify(
                f"Importate {len(imported)} session{'e' if len(imported) == 1 else 'i'} telemetric{'a' if len(imported) == 1 else 'he'}.",
                "success",
            )
            if len(imported) == 1 and self._active_session is None:
                self.open_session_in_analysis(imported[0].session_id, switch_view=False)
        if errors:
            details = "\n\n".join(f"• {fn}: {msg}" for fn, msg in errors)
            GlassDialog.show_warning(
                self,
                "Avviso Importazione Telemetrie",
                f"{len(errors)} file non importat{'o' if len(errors) == 1 else 'i'}.",
                details=details,
            )

    def _scan_mychron_async(self):
        if self._probe_worker and self._probe_worker.isRunning():
            return
        self.btn_scan_devices.setEnabled(False)
        self.lbl_device_status.setText("Scansione reti Wi-Fi, handshake MyChron TCP :2000 e elenco sessioni in corso…")
        self._probe_worker = _DeviceProbeWorker(custom_host=self.ed_custom_ip.text().strip())
        self._probe_worker.finished_probe.connect(self._on_device_probe_done)
        self._probe_worker.start()

    def _on_device_probe_done(self, res: DeviceProbeResult):
        self.btn_scan_devices.setEnabled(True)
        self._last_probe = res
        self._remote_sessions = list(res.remote_sessions or [])
        self.lbl_device_status.setText(res.status_summary_it)

        self.cmb_aim_wifi.clear()
        if res.visible_aim_networks:
            for net in res.visible_aim_networks:
                sig = f" ({net.signal_pct}%)" if net.signal_pct is not None else ""
                self.cmb_aim_wifi.addItem(f"{net.ssid}{sig}", net.ssid)
            self.btn_join_wifi.setEnabled(True)
        else:
            self.cmb_aim_wifi.addItem("Nessuna rete AiM visibile", "")
            self.btn_join_wifi.setEnabled(False)

        n_disc = len(res.discovered_files)
        self.btn_import_rs3.setEnabled(n_disc > 0)
        self.btn_import_rs3.setText(f"Importa RS3 / USB-C ({n_disc})" if n_disc > 0 else "Importa da RS3 / USB-C")

        self._populate_mychron_sessions_table()
        if res.tcp_reachable and self._remote_sessions:
            self._notify(
                f"MyChron connesso ({res.tcp_host}): trovate {len(self._remote_sessions)} sessioni pronte al download!",
                "success",
            )

    def _populate_mychron_sessions_table(self):
        sessions = self._remote_sessions
        if not sessions:
            self.mychron_sessions_box.setVisible(False)
            self.tbl_mychron_sessions.setRowCount(0)
            return

        imported_names = self.db.imported_original_filenames()
        pal = get_theme_manager().palette
        new_count = 0
        self.tbl_mychron_sessions.setRowCount(len(sessions))
        for r, rs in enumerate(sessions):
            already = rs.filename.lower() in imported_names
            if not already:
                new_count += 1
            dt_str = f"{rs.date_str} {rs.time_str[:5]}".strip() or "—"
            sz_str = f"{max(1, rs.size_bytes // 1024)} KB" if rs.size_bytes > 0 else "—"
            status_str = "In archivio" if already else "Nuova"
            vals = [
                rs.filename,
                dt_str,
                rs.track or "—",
                rs.driver or "—",
                str(rs.lap_count) if rs.lap_count > 0 else "—",
                sz_str,
                status_str,
            ]
            for c, txt in enumerate(vals):
                it = QTableWidgetItem(txt)
                if c in (0, 4, 5, 6):
                    it.setTextAlignment(Qt.AlignCenter)
                if c == 6:
                    it.setForeground(QBrush(parse_color(pal.text_muted if already else pal.success)))
                    it.setFont(make_tabular_font(8, QFont.DemiBold))
                self.tbl_mychron_sessions.setItem(r, c, it)

        self.lbl_mychron_list_title.setText(
            f"Sessioni sul MyChron ({len(sessions)} totali • {new_count} nuove) — doppio clic o seleziona per scaricare"
        )
        self.btn_dl_new_mc.setEnabled(new_count > 0)
        self.btn_dl_new_mc.setText(f"Scarica Nuove ({new_count})" if new_count > 0 else "Tutte già scaricate")
        self.mychron_sessions_box.setVisible(True)

    def _join_selected_wifi(self):
        ssid = str(self.cmb_aim_wifi.currentData() or "")
        if not ssid:
            return
        if self._join_worker and self._join_worker.isRunning():
            return
        self.btn_join_wifi.setEnabled(False)
        self.lbl_device_status.setText(f"Connessione Wi-Fi a '{ssid}' e attesa IP DHCP MyChron in corso…")
        self._join_worker = _WifiJoinWorker(ssid)
        self._join_worker.finished_join.connect(self._on_wifi_join_done)
        self._join_worker.start()

    def _on_wifi_join_done(self, ok: bool, msg: str):
        self.btn_join_wifi.setEnabled(True)
        self._notify(msg, "success" if ok else "warning")
        # Always probe right after join attempt (on macOS, DHCP may already be up on 10.0.0.x!)
        self._scan_mychron_async()

    def _start_mychron_downloads(self, targets: list[MyChronRemoteSession]):
        if not targets or not self._last_probe or not self._last_probe.tcp_host:
            return
        if self._dl_worker and self._dl_worker.isRunning():
            self._notify("Download dal MyChron già in corso, attendi il completamento.", "info")
            return
        folder = str(self.cmb_folder_filter.currentData() or "")
        self.btn_dl_selected_mc.setEnabled(False)
        self.btn_dl_new_mc.setEnabled(False)
        self.btn_scan_devices.setEnabled(False)
        self._dl_worker = _MyChronDownloadWorker(
            self.db,
            self._last_probe.tcp_host,
            self._last_probe.tcp_port,
            targets,
            folder=folder,
        )
        self._dl_worker.progress_status.connect(self.lbl_device_status.setText)
        self._dl_worker.finished_downloads.connect(self._on_mychron_downloads_finished)
        self._dl_worker.start()

    def _download_selected_mychron_sessions(self):
        sel_rows = sorted({idx.row() for idx in self.tbl_mychron_sessions.selectionModel().selectedRows()})
        if not sel_rows:
            cur_r = self.tbl_mychron_sessions.currentRow()
            if cur_r >= 0:
                sel_rows = [cur_r]
        targets = [self._remote_sessions[r] for r in sel_rows if 0 <= r < len(self._remote_sessions)]
        if not targets:
            self._notify("Seleziona una o più sessioni nella lista del MyChron da scaricare.", "warning")
            return
        self._start_mychron_downloads(targets)

    def _download_all_new_mychron_sessions(self):
        imported = self.db.imported_original_filenames()
        targets = [rs for rs in self._remote_sessions if rs.filename.lower() not in imported]
        if not targets:
            self._notify("Tutte le sessioni del MyChron sono già presenti nell'archivio.", "info")
            return
        self._start_mychron_downloads(targets)

    def _on_mychron_downloads_finished(self, imported: list, errors: list):
        self.btn_dl_selected_mc.setEnabled(True)
        self.btn_dl_new_mc.setEnabled(True)
        self.btn_scan_devices.setEnabled(True)
        self.refresh_archive()
        self._populate_mychron_sessions_table()
        if imported:
            self.lbl_device_status.setText(
                f"Download completato: {len(imported)} session{'e' if len(imported) == 1 else 'i'} importat{'a' if len(imported) == 1 else 'e'} dal MyChron."
            )
            self._notify(
                f"Scaricate e importate {len(imported)} session{'e' if len(imported) == 1 else 'i'} dal MyChron!",
                "success",
            )
            if len(imported) == 1 and self._active_session is None:
                self.open_session_in_analysis(imported[0].session_id, switch_view=False)
        if errors:
            details = "\n\n".join(f"• {fn}: {msg}" for fn, msg in errors)
            GlassDialog.show_warning(
                self,
                "Avviso Download MyChron Wi-Fi",
                f"{len(errors)} session{'e' if len(errors) == 1 else 'i'} non scaricat{'a' if len(errors) == 1 else 'e'}.",
                details=details,
            )

    def _import_discovered_rs3_files(self):
        if not self._last_probe or not self._last_probe.discovered_files:
            return
        self.import_files_async(self._last_probe.discovered_files[:25])

    def _show_aim_protocol_info(self):
        GlassDialog.show_info(
            self,
            "Connessione AiM MyChron 5 / 5S / 6",
            "Dettagli tecnici e modalità ufficiali supportate per i dispositivi AiM.",
            details=AIM_PROTOCOL_LIMITATIONS_IT,
        )

    # ------------------------------------------------------------------
    # Lap & Channel Analysis View
    # ------------------------------------------------------------------
    def _open_selected_session_analysis(self):
        rec = self._selected_session_row()
        if rec:
            self.open_session_in_analysis(rec["session_id"], switch_view=True)

    def open_session_in_analysis(self, session_id: str, switch_view: bool = True):
        sess = self.db.load_session(session_id)
        self._active_session = sess
        self._channel_colors.clear()
        self._channel_yranges.clear()

        meta_bits = [sess.name]
        if sess.track:
            meta_bits.append(sess.track)
        if sess.driver:
            meta_bits.append(sess.driver)
        self.lbl_active_session_chip.setText("  •  ".join(meta_bits))

        self._updating_controls = True
        try:
            # Populate reference lap dropdown + multi-lap comparison checklist
            self.cmb_ref_lap.clear()
            self.lst_laps.clear()
            best_lp = sess.best_lap()
            ref_num = best_lp.lap_number if best_lp else (sess.laps[0].lap_number if sess.laps else 1)

            # Pick 2nd comparison lap automatically (second-fastest full lap if available)
            full_sorted = sorted(
                [lp for lp in sess.laps if lp.lap_type == "full" and lp.duration_s > 1.0],
                key=lambda x: x.duration_s,
            )
            default_checked = {ref_num}
            if len(full_sorted) >= 2:
                default_checked.add(full_sorted[1].lap_number)
            elif len(sess.laps) >= 2:
                default_checked.add(sess.laps[1].lap_number)

            pal = get_theme_manager().palette
            series = tuple(pal.chart_series) if len(pal.chart_series) >= 4 else ("#2D7869", "#D96B27", "#3A7BD5", "#A855F7")
            self.ed_channel_search.clear()

            for li, lp in enumerate(sess.laps):
                star = " ★" if (best_lp and lp.lap_number == best_lp.lap_number) else ""
                delta_str = ""
                badge_col = None
                if best_lp and lp.lap_number != best_lp.lap_number:
                    dt_b = lp.duration_s - best_lp.duration_s
                    delta_str = f" ({dt_b:+.3f}s)"
                    badge_col = pal.success if dt_b < 0 else (pal.error if dt_b > 0.5 else None)
                cmb_txt = f"{lp.label} — {format_lap_time(lp.duration_s)}{delta_str}{star}"
                self.cmb_ref_lap.addItem(cmb_txt, lp.lap_number)

                lap_col = series[li % len(series)]
                badge_txt = format_lap_time(lp.duration_s)
                if best_lp and lp.lap_number == best_lp.lap_number:
                    badge_col = pal.accent
                self.lst_laps.add_item(
                    lp.lap_number,
                    f"{lp.label}{star}",
                    badge_txt,
                    color_hex=lap_col,
                    checked=(lp.lap_number in default_checked),
                    tooltip=cmb_txt,
                    badge_color_hex=badge_col,
                )

            ri = self.cmb_ref_lap.findData(ref_num)
            if ri >= 0:
                self.cmb_ref_lap.setCurrentIndex(ri)
            self.lst_laps.set_selected_key(ref_num)

            # Populate REAL channels + persistent Race Studio Math Channels grouped cleanly
            math_defs = self.db.list_math_channels()
            self._math_defs_by_name = {m.name: m for m in math_defs}
            eff_chs, _math_errs = build_effective_channels(sess, math_defs)
            self._effective_channels = eff_chs

            self.lst_channels.clear()
            default_on: set[str] = set()
            sp_ch = sess.find_speed_channel()
            rpm_ch = sess.find_rpm_channel()
            if sp_ch is not None:
                default_on.add(sp_ch.name)
            if rpm_ch is not None:
                default_on.add(rpm_ch.name)
            for cat_pref in ("temperature", "acceleration", "pressure", "analog"):
                cand = next((c.name for c in sess.channels.values() if c.category == cat_pref), None)
                if cand:
                    default_on.add(cand)
                    break
            if not default_on and eff_chs:
                default_on.add(next(iter(eff_chs.keys())))

            ordered_names: list[str] = []
            for cat in CHANNEL_CATEGORY_ORDER:
                for nm, ch in eff_chs.items():
                    if ch.category == cat and nm not in ordered_names:
                        ordered_names.append(nm)

            for ci, nm in enumerate(ordered_names):
                ch = eff_chs[nm]
                cat_it = CHANNEL_CATEGORY_LABELS_IT.get(ch.category, "Altri")
                mdef = self._math_defs_by_name.get(nm)
                if mdef is not None:
                    ch_col = self._channel_colors.setdefault(nm, mdef.color)
                    disp_title = f"fx · {nm}"
                    badge_txt = "fx"
                    tip = f"Funzione: {nm} = {mdef.expression}"
                else:
                    ch_col = self._channel_colors.get(nm) or series[ci % len(series)]
                    disp_title = nm
                    badge_txt = ""
                    tip = f"{nm}" + (f" [{ch.unit}]" if ch.unit else "") + f" — {cat_it}"
                self.lst_channels.add_item(
                    nm,
                    disp_title,
                    badge_txt,
                    color_hex=ch_col,
                    checked=(nm in default_on),
                    tooltip=tip,
                    badge_color_hex=(ch_col if mdef is not None else None),
                    search_blob=f"{nm} {ch.unit} {cat_it} {'funzione math fx' if mdef else ''}",
                )
            self.btn_detect_oval_laps.setEnabled(bool(sess.has_gps))
            self._on_channel_selection_changed(self.lst_channels.selected_key())
        finally:
            self._updating_controls = False

        if switch_view:
            self.view_switch.set_current_index(1)
        self._recompute_analysis()

    def _selected_lap_numbers(self) -> list[int]:
        return [int(k) for k in self.lst_laps.checked_keys()]

    def _selected_channel_names(self) -> list[str]:
        return [str(k) for k in self.lst_channels.checked_keys()]

    def _on_lap_check_changed(self, _key=None, _state=None):
        if not self._updating_controls:
            self._recompute_analysis()

    def _on_channel_check_changed(self, _key=None, _state=None):
        if not self._updating_controls:
            self._recompute_analysis()

    def _on_range_toggled(self, checked: bool):
        self.charts_panel.set_range_mode(checked)

    def _on_zoom_mode_changed(self, idx: int):
        self.charts_panel.set_interaction_mode("zoom" if idx == 0 else "pan")

    def _on_channel_selection_changed(self, key: object):
        is_math = str(key or "") in self._math_defs_by_name
        self.btn_edit_func.setVisible(is_math)
        self.btn_del_func.setVisible(is_math)

    def _redetect_oval_laps(self):
        if self._active_session is None or not self._active_session.has_gps:
            self._notify("Dati GPS assenti: impossibile rilevare i giri ovale automaticamente.", "warning")
            return
        laps = detect_oval_gps_laps(self._active_session)
        if len(laps) < 2:
            self._notify(
                "Non sono stati trovati almeno 2 passaggi completi sull'ovale GPS (controlla la velocità o la traccia).",
                "warning",
            )
            return
        self.db.replace_session_laps(self._active_session.session_id, laps)
        self.refresh_archive()
        self.open_session_in_analysis(self._active_session.session_id, switch_view=False)
        self._notify(f"Rilevati {len(laps)} giri su circuito ovale GPS e salvati nella sessione.", "success")

    def _open_add_math_channel_dialog(self):
        if self._active_session is None:
            self._notify("Apri prima una sessione telemetrica per aggiungere una funzione.", "warning")
            return
        dlg = MathChannelDialog(self._active_session, existing=None, parent=self)
        if dlg.exec() == QDialog.Accepted:
            mdef = dlg.build_definition()
            try:
                self.db.save_math_channel(mdef)
            except Exception as exc:
                GlassDialog.show_warning(self, "Errore Salvataggio Funzione", str(exc))
                return
            self._refresh_channels_preserving_selection(auto_enable=mdef.name)
            self._notify(f"Funzione '{mdef.name}' aggiunta ai grafici.", "success")

    def _edit_selected_math_channel(self):
        if self._active_session is None:
            return
        nm = str(self.lst_channels.selected_key() or "")
        mdef = self._math_defs_by_name.get(nm)
        if mdef is None:
            return
        dlg = MathChannelDialog(self._active_session, existing=mdef, parent=self)
        if dlg.exec() == QDialog.Accepted:
            updated = dlg.build_definition()
            self.db.save_math_channel(updated)
            self._channel_colors[updated.name] = updated.color
            self._refresh_channels_preserving_selection(auto_enable=updated.name)
            self._notify(f"Funzione '{updated.name}' aggiornata.", "success")

    def _delete_selected_math_channel(self):
        nm = str(self.lst_channels.selected_key() or "")
        mdef = self._math_defs_by_name.get(nm)
        if mdef is None:
            return
        dlg = GlassDialog(
            self,
            title="Elimina Funzione",
            message=f"Vuoi eliminare definitivamente la funzione matematica '{mdef.name}'?",
            kind="warning",
            buttons=[("Annulla", "cancel", ""), ("Elimina", "confirm", "DangerBtn")],
        )
        dlg.exec()
        if dlg.chosen_action == "confirm":
            self.db.delete_math_channel(mdef.channel_id)
            self._channel_colors.pop(mdef.name, None)
            self._channel_yranges.pop(mdef.name, None)
            self._refresh_channels_preserving_selection()
            self._notify(f"Funzione '{mdef.name}' rimossa.", "info")

    def _refresh_channels_preserving_selection(self, auto_enable: str | None = None):
        if self._active_session is None:
            return
        sess = self._active_session
        prev_checked = set(self._selected_channel_names())
        if auto_enable:
            prev_checked.add(auto_enable)
        math_defs = self.db.list_math_channels()
        self._math_defs_by_name = {m.name: m for m in math_defs}
        eff_chs, _ = build_effective_channels(sess, math_defs)
        self._effective_channels = eff_chs

        pal = get_theme_manager().palette
        series = tuple(pal.chart_series) if len(pal.chart_series) >= 4 else ("#2D7869", "#D96B27", "#3A7BD5", "#A855F7")
        self._updating_controls = True
        try:
            self.lst_channels.clear()
            ordered_names: list[str] = []
            for cat in CHANNEL_CATEGORY_ORDER:
                for nm, ch in eff_chs.items():
                    if ch.category == cat and nm not in ordered_names:
                        ordered_names.append(nm)
            for ci, nm in enumerate(ordered_names):
                ch = eff_chs[nm]
                cat_it = CHANNEL_CATEGORY_LABELS_IT.get(ch.category, "Altri")
                mdef = self._math_defs_by_name.get(nm)
                if mdef is not None:
                    ch_col = self._channel_colors.setdefault(nm, mdef.color)
                    disp_title = f"fx · {nm}"
                    badge_txt = "fx"
                    tip = f"Funzione: {nm} = {mdef.expression}"
                else:
                    ch_col = self._channel_colors.get(nm) or series[ci % len(series)]
                    disp_title = nm
                    badge_txt = ""
                    tip = f"{nm}" + (f" [{ch.unit}]" if ch.unit else "") + f" — {cat_it}"
                self.lst_channels.add_item(
                    nm,
                    disp_title,
                    badge_txt,
                    color_hex=ch_col,
                    checked=(nm in prev_checked),
                    tooltip=tip,
                    badge_color_hex=(ch_col if mdef is not None else None),
                    search_blob=f"{nm} {ch.unit} {cat_it} {'funzione math fx' if mdef else ''}",
                )
            if auto_enable and auto_enable in eff_chs:
                self.lst_channels.set_selected_key(auto_enable)
            self._on_channel_selection_changed(self.lst_channels.selected_key())
        finally:
            self._updating_controls = False
        self._recompute_analysis()

    def _on_toggle_left_panel(self, visible: bool):
        self.left_ctrl_card.setVisible(bool(visible))
        if visible and self.btn_toggle_side.isChecked():
            self.btn_toggle_side.blockSignals(True)
            self.btn_toggle_side.setChecked(False)
            self.btn_toggle_side.setText("Espandi Grafici")
            self.btn_toggle_side.blockSignals(False)

    def _on_toggle_right_panel(self, visible: bool):
        self.right_panel.setVisible(bool(visible))
        if visible and self.btn_toggle_side.isChecked():
            self.btn_toggle_side.blockSignals(True)
            self.btn_toggle_side.setChecked(False)
            self.btn_toggle_side.setText("Espandi Grafici")
            self.btn_toggle_side.blockSignals(False)

    def _on_toggle_sectors_panel(self, visible: bool):
        self.summary_card.setVisible(bool(visible))
        if visible:
            if not self.btn_toggle_right.isChecked():
                self.btn_toggle_right.setChecked(True)
            if self.btn_toggle_side.isChecked():
                self.btn_toggle_side.setChecked(False)
            # Ensure summary_card receives visible height inside the vertical splitter
            cur = self.right_v_splitter.sizes()
            if len(cur) == 3 and cur[1] < 110:
                tot = max(420, sum(cur))
                self.right_v_splitter.setSizes([int(tot * 0.42), int(tot * 0.30), int(tot * 0.28)])

    def _on_toggle_side_panels(self, expanded: bool):
        self.btn_toggle_left.blockSignals(True)
        self.btn_toggle_right.blockSignals(True)
        self.btn_toggle_left.setChecked(not expanded)
        self.btn_toggle_right.setChecked(not expanded)
        self.btn_toggle_left.blockSignals(False)
        self.btn_toggle_right.blockSignals(False)
        self.left_ctrl_card.setVisible(not expanded)
        self.right_panel.setVisible(not expanded)
        if not expanded:
            self.summary_card.setVisible(self.btn_toggle_sectors.isChecked())
        self.btn_toggle_side.setText("Mostra Pannelli" if expanded else "Espandi Grafici")

    def _set_label_if_changed(self, key: str, lbl: QLabel, text: str) -> None:
        if self._last_live_texts.get(key) != text:
            self._last_live_texts[key] = text
            lbl.setText(text)

    def _update_live_readout_panel(self, snap: dict):
        """
        Zero-thrash 60-120 fps update of:
          - Framed Top Delta Bar (`Δ TEMPO` and `Δ METRI` pills, always visible in BOTH Distance & Time modes!)
          - Right-side selected channel live cursor values.
        """
        if not snap or self._last_cmp is None:
            return
        pal = get_theme_manager().palette
        ref_ln = int(snap.get("ref_lap_number", 1))
        sec_lbl = str(snap.get("sector_label", "") or "")
        if sec_lbl != self._last_sec_lbl:
            self._last_sec_lbl = sec_lbl
            self.lbl_live_sector.setText(f"[{sec_lbl}]" if sec_lbl else "")
            self.lbl_live_sector.setStyleSheet(
                f"color: {pal.accent}; background: {pal.accent_soft}; border-radius: 8px; padding: 2px 8px;"
                if sec_lbl
                else "background: transparent;"
            )

        t_ref = float(snap.get("ref_time_s", 0.0))
        d_ref = snap.get("ref_dist_m")
        self._set_label_if_changed("_t_ref", self.lbl_live_time_val, f"{t_ref:.2f} s")
        self._set_label_if_changed("_d_ref", self.lbl_live_dist_val, f"{d_ref:.1f} m" if d_ref is not None else "— m")

        lap_deltas: dict = snap.get("lap_deltas", {})
        dt_bits: list[str] = []
        dm_bits: list[str] = []
        first_dt: float | None = None
        first_dm: float | None = None
        for ln, info in lap_deltas.items():
            if ln == ref_ln:
                continue
            dt_v = info.get("delta_t_s")
            dm_v = info.get("delta_m")
            if dt_v is not None:
                if first_dt is None:
                    first_dt = float(dt_v)
                c_dt = pal.success if dt_v < -0.005 else (pal.error if dt_v > 0.005 else pal.text_primary)
                dt_bits.append(f'<span style="color:{c_dt}">G{ln}: {format_delta_time(dt_v)}</span>')
            if dm_v is not None:
                if first_dm is None:
                    first_dm = float(dm_v)
                c_dm = pal.success if dm_v > 0.15 else (pal.error if dm_v < -0.15 else pal.text_primary)
                dm_bits.append(f'<span style="color:{c_dm}">G{ln}: {dm_v:+.1f} m</span>')

        dt_tone = "neutral"
        if first_dt is not None:
            dt_tone = "fast" if first_dt < -0.005 else ("slow" if first_dt > 0.005 else "neutral")
        if dt_tone != self._last_dt_state:
            self._last_dt_state = dt_tone
            self._apply_delta_box_tone(self._dt_box, dt_tone)

        dm_tone = "neutral"
        if first_dm is not None:
            dm_tone = "fast" if first_dm > 0.15 else ("slow" if first_dm < -0.15 else "neutral")
        if dm_tone != self._last_dm_state:
            self._last_dm_state = dm_tone
            self._apply_delta_box_tone(self._dm_box, dm_tone)

        if dt_bits:
            dt_html = " &nbsp; ".join(dt_bits)
        else:
            dt_html = f'<span style="color:{pal.text_secondary}">0.000 s</span> <span style="color:{pal.text_muted}; font-size:10px;">(spunta 2° giro)</span>'
        self._set_label_if_changed("_dt_html", self.lbl_live_dt_deltas, dt_html)

        if dm_bits:
            dm_html = " &nbsp; ".join(dm_bits)
        else:
            dm_html = (
                f'<span style="color:{pal.text_secondary}">0.0 m</span> <span style="color:{pal.text_muted}; font-size:10px;">(spunta 2° giro)</span>'
                if d_ref is not None
                else f'<span style="color:{pal.text_muted}; font-size:11px;">GPS n/d</span>'
            )
        self._set_label_if_changed("_dm_html", self.lbl_live_dm_deltas, dm_html)

        # Zero-allocation widget cache for 60-120 fps live channel cursor updates
        vis_order = [nm for nm in self._selected_channel_names() if nm in snap.get("channels", {})]
        ch_vals: dict = snap.get("channels", {})
        lap_nums = list(lap_deltas.keys())
        cache_sig = (tuple(vis_order), tuple(lap_nums), pal.name, pal.theme_id)
        if getattr(self, "_live_ch_cache_sig", None) != cache_sig:
            self._live_ch_cache_sig = cache_sig
            self._live_ch_widgets: dict[str, tuple[QLabel, QLabel]] = {}
            self._last_live_texts.clear()
            while self._live_ch_lay.count() > 1:
                it = self._live_ch_lay.takeAt(0)
                w = it.widget()
                if w is not None:
                    w.deleteLater()

            bg_row = "rgba(255, 255, 255, 0.44)" if not pal.is_dark else "rgba(255, 255, 255, 0.06)"
            for ci, ch_nm in enumerate(vis_order):
                col = self._channel_colors.get(ch_nm) or pal.chart_series[ci % len(pal.chart_series)]
                row_f = QWidget()
                row_f.setStyleSheet(
                    f"QWidget {{ background-color: {bg_row}; border: 1px solid {pal.border_subtle}; border-radius: 10px; }}"
                )
                rl = QHBoxLayout(row_f)
                rl.setContentsMargins(7, 5, 8, 5)
                rl.setSpacing(5)

                dot = QLabel("●")
                dot.setStyleSheet(f"color: {col}; font-size: 11px; background: transparent; border: none;")
                nm_lbl = QLabel(ch_nm)
                nm_lbl.setStyleSheet(
                    f"color: {pal.text_primary}; font-size: 11px; font-weight: 700; background: transparent; border: none;"
                )
                nm_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
                rl.addWidget(dot, 0)
                rl.addWidget(nm_lbl, 1)

                val_col = QVBoxLayout()
                val_col.setContentsMargins(0, 0, 0, 0)
                val_col.setSpacing(0)
                lbl_v = QLabel("—")
                lbl_v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                lbl_v.setFont(make_tabular_font(12, QFont.Bold))
                lbl_v.setStyleSheet(f"color: {pal.text_primary}; background: transparent; border: none;")
                val_col.addWidget(lbl_v)

                lbl_sub = QLabel("")
                lbl_sub.setTextFormat(Qt.RichText)
                lbl_sub.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                lbl_sub.setFont(make_tabular_font(8, QFont.DemiBold))
                lbl_sub.setStyleSheet("background: transparent; border: none;")
                lbl_sub.setVisible(len(lap_nums) >= 2)
                val_col.addWidget(lbl_sub)

                rl.addLayout(val_col, 0)
                self._live_ch_lay.insertWidget(self._live_ch_lay.count() - 1, row_f)
                self._live_ch_widgets[ch_nm] = (lbl_v, lbl_sub)

        for ch_nm in vis_order:
            per_lap = ch_vals.get(ch_nm) or {}
            pair = self._live_ch_widgets.get(ch_nm)
            if not pair:
                continue
            lbl_v, lbl_sub = pair
            ch_obj = self._effective_channels.get(ch_nm)
            dp = ch_obj.dec_pts if ch_obj else 1
            ref_v = per_lap.get(ref_ln)
            v_txt = f"{ref_v:.{dp}f}" if ref_v is not None else "—"
            self._set_label_if_changed(f"v:{ch_nm}", lbl_v, v_txt)
            if len(lap_nums) >= 2:
                cmp_bits = []
                for li, ln in enumerate(lap_nums):
                    if ln == ref_ln or ln not in per_lap:
                        continue
                    lv = per_lap[ln]
                    lcol = self.charts_panel.lap_color(ln, li)
                    d_str = f" ({lv - ref_v:+.{dp}f})" if ref_v is not None else ""
                    cmp_bits.append(f'<span style="color:{lcol}">G{ln}:{lv:.{dp}f}{d_str}</span>')
                sub_html = "<br>".join(cmp_bits)
                self._set_label_if_changed(f"s:{ch_nm}", lbl_sub, sub_html)
                want_vis = bool(cmp_bits)
                if lbl_sub.isVisible() != want_vis:
                    lbl_sub.setVisible(want_vis)

    def _rename_selected_lap(self):
        if self._active_session is None:
            return
        sel = self.lst_laps.selected_key()
        if sel is None:
            return
        lnum = int(sel)
        lp = next((x for x in self._active_session.laps if x.lap_number == lnum), None)
        if lp is None:
            return
        dlg = _SimpleInputDialog("Rinomina Giro", f"Nuova etichetta per Giro {lnum}:", lp.label, parent=self)
        if dlg.exec() == QDialog.Accepted and dlg.text_value():
            self.db.rename_lap(self._active_session.session_id, lnum, dlg.text_value())
            self.open_session_in_analysis(self._active_session.session_id, switch_view=False)
            self._notify(f"Giro {lnum} rinominato in '{dlg.text_value()}'.", "success")

    def _solo_selected_channel(self):
        sel = self.lst_channels.selected_key()
        if sel is None:
            return
        target = str(sel)
        self._updating_controls = True
        try:
            for row in self.lst_channels._rows:
                row.set_checked(str(row.key) == target)
        finally:
            self._updating_controls = False
        self._recompute_analysis()

    def _pick_channel_color(self):
        sel = self.lst_channels.selected_key()
        if sel is None:
            return
        ch_nm = str(sel)
        init_col = QColor(self._channel_colors.get(ch_nm, get_theme_manager().palette.accent))
        col = QColorDialog.getColor(init_col, self, f"Colore canale {ch_nm}")
        if col.isValid():
            self._channel_colors[ch_nm] = col.name()
            self.lst_channels.set_item_color(ch_nm, col.name())
            self._recompute_analysis()

    def _configure_channel_scale(self):
        if self._active_session is None:
            return
        sel = self.lst_channels.selected_key()
        if sel is None:
            return
        ch_nm = str(sel)
        ch = self._effective_channels.get(ch_nm) or self._active_session.channels.get(ch_nm)
        if ch is None:
            return
        mn, mx, _ = ch.finite_stats()
        dlg = _YScaleDialog(
            ch_nm,
            self._channel_yranges.get(ch_nm),
            mn if mn is not None else 0.0,
            mx if mx is not None else 100.0,
            parent=self,
        )
        if dlg.exec() == QDialog.Accepted:
            if dlg.reset_auto:
                self._channel_yranges.pop(ch_nm, None)
            elif dlg.spn_max.value() > dlg.spn_min.value():
                self._channel_yranges[ch_nm] = (dlg.spn_min.value(), dlg.spn_max.value())
            self._recompute_analysis()

    def _recompute_analysis(self):
        if self._active_session is None or self._updating_controls:
            return
        sess = self._active_session
        ref_lap = int(self.cmb_ref_lap.currentData() or (sess.laps[0].lap_number if sess.laps else 1))
        sel_laps = self._selected_lap_numbers()
        if ref_lap not in sel_laps:
            sel_laps = [ref_lap] + sel_laps
            self.lst_laps.set_checked(ref_lap, True)
        vis_chs = self._selected_channel_names()
        axis_mode = "distance" if self.seg_axis.current_index() == 0 else "time"
        overlay_mode = self.seg_layout.current_index() == 1

        cmp_res = compare_laps(
            sess,
            ref_lap,
            sel_laps,
            vis_chs,
            axis_mode=axis_mode,
            extra_channels=self._effective_channels,
        )
        self._last_cmp = cmp_res
        self.charts_panel.render_comparison(
            sess,
            cmp_res,
            vis_chs,
            overlay_mode=overlay_mode,
            channel_colors=self._channel_colors,
            channel_yranges=self._channel_yranges,
            extra_channels=self._effective_channels,
        )

        # Sync lap toggle pill colors with actual plotted curve colors + GPS map!
        lap_cols = {ln: self.charts_panel.lap_color(ln, i) for i, ln in enumerate(cmp_res.lap_traces.keys())}
        for ln, col_hex in lap_cols.items():
            self.lst_laps.set_item_color(ln, col_hex)
        has_map = self.gps_map.render_map(cmp_res, lap_cols) if sess.has_gps else False
        self.gps_card.setVisible(has_map)

        # Populate automatic summary KPIs (optimized for hydroplane/boat oval & circuit), sector table, anomalies
        summ = build_session_summary(sess, ref_lap_number=ref_lap)
        ref_lp_obj = next((lp for lp in sess.laps if lp.lap_number == ref_lap), None)
        ref_t_str = format_lap_time(ref_lp_obj.duration_s if ref_lp_obj else None)
        best_str = f"G{summ.best_lap_number} ({format_lap_time(summ.best_lap_s)})" if summ.best_lap_number else "—"
        vmax_str = f"{summ.max_speed_kmh:.1f} km/h" if summ.max_speed_kmh is not None else "—"
        vmin_boa_str = f"{summ.min_corner_speed_kmh:.1f} km/h" if summ.min_corner_speed_kmh is not None else "—"
        rpm_str = f"{summ.max_rpm:.0f} rpm" if summ.max_rpm is not None else "—"
        latg_str = f"{summ.max_lat_g:.2f} g" if summ.max_lat_g is not None else "—"
        oval_tag = " &nbsp;•&nbsp; <b>Ovale Motonautico</b>" if cmp_res.is_oval_course else ""

        kpi_lines = [
            f"<b>Giro Rif. (G{ref_lap}):</b> {ref_t_str} &nbsp;•&nbsp; <b>Miglior:</b> {best_str}",
            f"<b>Giro Medio:</b> {format_lap_time(summ.avg_lap_s)} &nbsp;•&nbsp; <b>Vmax:</b> {vmax_str} &nbsp;•&nbsp; <b>Vmin Boa:</b> {vmin_boa_str}",
            f"<b>RPM Max:</b> {rpm_str} &nbsp;•&nbsp; <b>G-lat Max:</b> {latg_str}{oval_tag}",
        ]
        for ln, gl in list(cmp_res.gain_loss_segments.items())[:1]:
            g0, g1 = gl["best_gain_range"]
            l0, l1 = gl["worst_loss_range"]
            u = cmp_res.x_unit
            kpi_lines.append(
                f"<b>G{ln} vs G{ref_lap}:</b> max guadagno {format_delta_time(gl['best_gain_delta_s'])} ({g0:.0f}–{g1:.0f}{u}), "
                f"max perdita {format_delta_time(gl['worst_loss_delta_s'])} ({l0:.0f}–{l1:.0f}{u})"
            )
        self.lbl_summary_kpis.setText("<br>".join(kpi_lines))

        # Dynamic Sector Table (4 oval sectors R1/B1/R2/B2 or 3 standard sectors S1/S2/S3)
        pal = get_theme_manager().palette
        sec_labels = cmp_res.sector_labels or ["S1", "S2", "S3"]
        n_sec = len(sec_labels)
        self.tbl_sectors.setColumnCount(1 + n_sec)
        self.tbl_sectors.setHorizontalHeaderLabels(["Giro"] + sec_labels)
        self.tbl_sectors.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl_sectors.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)

        lap_order = list(cmp_res.sector_times_by_lap.keys())
        self.tbl_sectors.setRowCount(len(lap_order))
        for r, ln in enumerate(lap_order):
            secs = cmp_res.sector_times_by_lap[ln]
            dels = cmp_res.sector_deltas_by_lap[ln]
            it_l = QTableWidgetItem(f"G{ln}" + (" Rif" if ln == ref_lap else ""))
            it_l.setTextAlignment(Qt.AlignCenter)
            it_l.setFont(make_tabular_font(8, QFont.DemiBold))
            self.tbl_sectors.setItem(r, 0, it_l)
            for si in range(min(n_sec, len(secs))):
                if ln == ref_lap:
                    txt = f"{secs[si]:.2f}s"
                    fg = pal.text_primary
                else:
                    txt = f"{secs[si]:.2f}s\n{dels[si]:+.2f}s"
                    fg = pal.success if dels[si] < -0.005 else (pal.error if dels[si] > 0.005 else pal.text_secondary)
                it_s = QTableWidgetItem(txt)
                it_s.setTextAlignment(Qt.AlignCenter)
                it_s.setFont(make_tabular_font(8, QFont.DemiBold if ln != ref_lap else QFont.Normal))
                it_s.setForeground(QBrush(parse_color(fg)))
                self.tbl_sectors.setItem(r, si + 1, it_s)

        if summ.anomalies:
            self.lbl_anomalies.setText("<b>Rilievi dati:</b><br>• " + "<br>• ".join(summ.anomalies))
        else:
            self.lbl_anomalies.setText("Nessuna anomalia rilevata nei segnali e nei campioni della sessione.")

    def get_rox_ai_context(self):
        """
        Return `(active_session, last_comparison, effective_channels)` on-demand when the user
        explicitly clicks the RoxAI orb button. Never runs in background.
        """
        sess = self._active_session
        cmp_res = self._last_cmp
        extra = dict(self._effective_channels) if self._effective_channels else {}
        if sess is None:
            rec = self._selected_session_row()
            if rec and rec.get("session_id"):
                try:
                    sess = self.db.load_session(rec["session_id"])
                    cmp_res = None
                    extra = build_effective_channels(sess, self.db.list_math_channels())
                except Exception:
                    sess = None
        return sess, cmp_res, extra
