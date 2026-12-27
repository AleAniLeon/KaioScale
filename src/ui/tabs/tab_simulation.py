"""
Page 3 - Simulazione: Frosted Glass Simulation Studio featuring:
  - Gradient PillSegmentedControl (Rapida vs Completa OpenFOAM v2412)
  - Selectable Frosted Operating-Point Cards (A..E) with live animated status badges
  - Expandable Extensible Matrix Table (fixed header height -> zero Row 1 clipping!)
  - Large Central Orange->Yellow ProgressRing + Live Always-Populated Log
  - Live Scrolling OpenFOAM Residuals Card with elegant placeholder
"""
from __future__ import annotations

import copy
import os
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QCheckBox,
    QComboBox,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QProgressBar,
    QTextEdit,
)

from src.core.constants import STANDARD_CFD_MATRIX
from src.core.config import detect_default_mpi_cores, detect_physical_cpu_cores
from src.ui.design_tokens import get_theme_manager
from src.ui.theme import style_modern_table
from src.ui.components import (
    FrostedGlassCard,
    IconBadge,
    GlassButton,
    GlassSwitch,
    PillSegmentedControl,
    ProgressRing,
    AnimatedStatusGlyph,
    AutoFadeScrollArea,
    svg_icon,
)
from src.ui.widgets.charts import DarkChartWidget


class _PointChipCard(FrostedGlassCard):
    """Selectable Frosted Card representing one CFD operating point (A..E) with live animated vector status icon."""

    toggled_point = Signal(str, bool)

    def __init__(self, pt: dict, parent=None):
        super().__init__(radius=22, elevated=True, parent=parent)
        self.pt_id = str(pt["id"])
        self._code = str(pt.get("code", self.pt_id[:1]))
        self.setMinimumWidth(148)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.chk = QCheckBox(self._code)
        self.chk.setChecked(bool(pt.get("enabled", True)))
        self.chk.setCursor(Qt.PointingHandCursor)
        self.chk.toggled.connect(self._on_chk_toggled)
        top.addWidget(self.chk)
        top.addStretch()

        st_box = QHBoxLayout()
        st_box.setSpacing(5)
        self.status_glyph = AnimatedStatusGlyph(size=18)
        self.lbl_status = QLabel("In coda")
        self.lbl_status.setStyleSheet("font-size: 11px; font-weight: 700;")
        st_box.addWidget(self.status_glyph, 0, Qt.AlignVCenter)
        st_box.addWidget(self.lbl_status, 0, Qt.AlignVCenter)
        top.addLayout(st_box)
        lay.addLayout(top)

        self.lbl_speed = QLabel(f"{float(pt['speed_kmh']):.0f} km/h")
        self.lbl_speed.setStyleSheet("font-size: 17px; font-weight: 700;")
        lay.addWidget(self.lbl_speed)

        yaw = float(pt.get("yaw_deg", 0.0))
        wl_mm = float(pt.get("waterline_y_m", 0.0)) * 1000.0
        extra = f"Deriva +{yaw:.0f}°" if yaw > 0.5 else (f"Lift +{wl_mm:.0f} mm" if wl_mm > 5.0 else "Rettilineo 50%")
        self.lbl_meta = QLabel(f"{float(pt['rpm_prop']):.0f} rpm  •  {extra}")
        self.lbl_meta.setObjectName("MutedText")
        lay.addWidget(self.lbl_meta)

        self._style_code_pill()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _p=None):
        self._style_code_pill()

    def _on_chk_toggled(self, checked: bool):
        self._style_code_pill()
        self.toggled_point.emit(self.pt_id, checked)

    def _style_code_pill(self):
        pal = get_theme_manager().palette
        on = self.chk.isChecked()
        bg = pal.accent_soft if on else pal.bg_control_disabled
        fg = pal.accent if on else pal.text_muted
        bd = pal.accent if on else pal.border_subtle
        self.chk.setStyleSheet(
            f"QCheckBox {{ background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            f"border-radius: 11px; padding: 2px 9px; font-weight: 700; font-size: 12px; }}"
            f"QCheckBox::indicator {{ width: 0px; height: 0px; border: none; background: transparent; }}"
        )

    def set_status(self, status: str):
        pal = get_theme_manager().palette
        styles = {
            "queued": ("In coda", pal.text_muted, None),
            "running": ("In corso", pal.accent, pal.accent),
            "done": ("Completato", pal.success, pal.success),
            "cache": ("CFD Cache", pal.success, pal.success),
            "estimate": ("Stima", pal.indigo, pal.indigo),
            "paused": ("In pausa", pal.warning, pal.warning),
            "cancelled": ("Annullato", pal.warning, None),
            "error": ("Errore", pal.error, pal.error),
        }
        txt, col, border = styles.get(status, ("In coda", pal.text_muted, None))
        self.status_glyph.set_status(status)
        self.lbl_status.setText(txt)
        self.lbl_status.setStyleSheet(f"color: {col}; font-size: 11px; font-weight: 700;")
        self.set_accent_border(border)


class TabSimulation(QWidget):
    start_simulation_requested = Signal(str)
    pause_requested = Signal()
    cancel_requested = Signal()
    open_env_wizard_requested = Signal()
    cfd_options_changed = Signal(str, int)

    def __init__(self, matrix_points: list[dict], parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._matrix = copy.deepcopy(matrix_points)
        self._res_history: list[dict] = []
        self._point_status: dict[str, str] = {}
        self._point_cards: dict[str, _PointChipCard] = {}
        self._build_ui()
        self.populate_matrix(self._matrix)
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _p=None):
        self._refresh_icons()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = AutoFadeScrollArea()
        content = QWidget()
        root = QVBoxLayout(content)
        root.setSpacing(12)
        root.setContentsMargins(2, 2, 8, 6)

        # Control Bar Card
        top_card = FrostedGlassCard(radius=24, elevated=True)
        tc = QVBoxLayout(top_card)
        tc.setContentsMargins(16, 16, 16, 16)
        tc.setSpacing(8)

        row1 = QHBoxLayout()
        row1.setSpacing(12)
        row1.addWidget(IconBadge("play", accent_role="accent", size=34))
        self.seg_mode = PillSegmentedControl(
            [("Rapida (Secondi)", "bolt"), ("Completa OpenFOAM v2412", "cpu")],
            pill_style="gradient",
            height=40,
        )
        row1.addWidget(self.seg_mode)
        row1.addSpacing(8)
        self.chk_use_cache = GlassSwitch("Usa Cache CFD")
        self.chk_use_cache.setChecked(True)
        row1.addWidget(self.chk_use_cache)
        row1.addStretch()
        self.btn_env = GlassButton("Ambiente CFD")
        self.btn_env.clicked.connect(self.open_env_wizard_requested.emit)
        row1.addWidget(self.btn_env)
        tc.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self.btn_start = GlassButton("Avvia Simulazione")
        self.btn_start.setObjectName("PrimaryBtn")
        self.btn_start.clicked.connect(self._on_start_clicked)

        self.btn_pause = GlassButton("Pausa (Salva)")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self.pause_requested.emit)

        self.btn_cancel = GlassButton("Annulla")
        self.btn_cancel.setObjectName("DangerBtn")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_requested.emit)

        self.cmb_mesh_quick = QComboBox()
        self.cmb_mesh_quick.addItem("Veloce (~120k)", "bozza")
        self.cmb_mesh_quick.addItem("Standard (~205k)", "standard")
        self.cmb_mesh_quick.addItem("Alta Def. (~420k)", "fine")
        self.cmb_mesh_quick.setCurrentIndex(1)
        self.cmb_mesh_quick.setMinimumWidth(142)
        self.cmb_mesh_quick.setMaximumWidth(168)
        self.cmb_mesh_quick.setToolTip(
            "Qualità mesh OpenFOAM: Veloce (~3–5 min/punto), Standard validata (~8–12 min/punto), Alta Def."
        )
        self.cmb_mesh_quick.currentIndexChanged.connect(self._emit_cfd_options)

        phys_c = detect_physical_cpu_cores()
        def_c = detect_default_mpi_cores()
        max_c = max(1, os.cpu_count() or 2)
        self.spn_cores_quick = QSpinBox()
        self.spn_cores_quick.setRange(1, max_c)
        self.spn_cores_quick.setValue(def_c)
        self.spn_cores_quick.setSuffix(" core")
        self.spn_cores_quick.setMinimumWidth(86)
        self.spn_cores_quick.setMaximumWidth(98)
        self.spn_cores_quick.setToolTip(
            f"Core MPI paralleli (consigliati {def_c} su {phys_c} core fisici / {max_c} thread per massima velocità)."
        )
        self.spn_cores_quick.valueChanged.connect(self._emit_cfd_options)

        lbl_note = QLabel("interFoam VOF · GAMG · cyclicAMI · <b>mozzo chiuso</b>")
        lbl_note.setObjectName("MutedText")
        lbl_note.setWordWrap(True)

        row2.addWidget(self.btn_start)
        row2.addWidget(self.btn_pause)
        row2.addWidget(self.btn_cancel)
        row2.addWidget(self.cmb_mesh_quick)
        row2.addWidget(self.spn_cores_quick)
        row2.addSpacing(4)
        row2.addWidget(lbl_note, 1)
        tc.addLayout(row2)
        root.addWidget(top_card)

        # Selectable Operating-Point Cards (A..E)
        self._cards_row = QHBoxLayout()
        self._cards_row.setSpacing(10)
        root.addLayout(self._cards_row)

        # Center Bento Split: Big Central ProgressRing + Log  |  Live Residuals Card
        mid_row = QHBoxLayout()
        mid_row.setSpacing(14)

        prog_card = FrostedGlassCard(radius=24, elevated=True)
        pl = QVBoxLayout(prog_card)
        pl.setContentsMargins(16, 14, 16, 14)
        pl.setSpacing(10)

        ring_hdr = QHBoxLayout()
        ring_hdr.setSpacing(16)
        self.ring = ProgressRing(size=88, stroke=8.5)
        ring_hdr.addWidget(self.ring, 0, Qt.AlignVCenter)

        st_col = QVBoxLayout()
        st_col.setSpacing(5)
        self.lbl_stage = QLabel("Pronto per la simulazione")
        self.lbl_stage.setObjectName("SectionTitle")
        self.lbl_stage.setWordWrap(True)
        self.lbl_eta = QLabel("Tempo stimato rimanente: —")
        self.lbl_eta.setObjectName("MutedText")
        self.pbar = QProgressBar()
        self.pbar.setTextVisible(False)
        self.pbar.setFixedHeight(10)
        self.pbar.setValue(0)
        st_col.addWidget(self.lbl_stage)
        st_col.addWidget(self.lbl_eta)
        st_col.addWidget(self.pbar)
        ring_hdr.addLayout(st_col, 1)
        pl.addLayout(ring_hdr)

        self.log_tail = QTextEdit()
        self.log_tail.setReadOnly(True)
        self.log_tail.setMinimumHeight(104)
        self.log_tail.setPlaceholderText("Qui appariranno lo stato dei punti A–E e i log OpenFOAM in tempo reale.")
        pl.addWidget(self.log_tail, 1)

        res_card = FrostedGlassCard(radius=24, elevated=True)
        rl = QVBoxLayout(res_card)
        rl.setContentsMargins(16, 14, 16, 14)
        rl.setSpacing(6)
        rh = QHBoxLayout()
        rh.setSpacing(10)
        rh.addWidget(IconBadge("chart", accent_role="indigo", size=32))
        rt = QLabel("Residui OpenFOAM Live")
        rt.setObjectName("SectionTitle")
        r_sub = QLabel("interFoam · log₁₀")
        r_sub.setObjectName("MutedText")
        rh.addWidget(rt)
        rh.addStretch()
        rh.addWidget(r_sub)
        rl.addLayout(rh)
        self.res_chart = DarkChartWidget(width=5.4, height=3.1)
        self.res_chart.plot_residuals([], self.lang)
        rl.addWidget(self.res_chart, 1)

        mid_row.addWidget(prog_card, 5)
        mid_row.addWidget(res_card, 6)
        root.addLayout(mid_row, 1)

        # Expandable Matrix Editor Card (for custom points — clean 38px header, NEVER clipped!)
        mat_card = FrostedGlassCard(radius=24, elevated=True)
        ml = QVBoxLayout(mat_card)
        ml.setContentsMargins(16, 12, 16, 16)
        ml.setSpacing(8)

        m_hdr = QHBoxLayout()
        m_title = QLabel("Editor Matrice Punti Operativi CFD (A–E Estendibile)")
        m_title.setObjectName("SectionTitle")
        self.btn_toggle_mat = GlassButton("Modifica Tabella")
        self.btn_toggle_mat.setObjectName("GhostBtn")
        self.btn_toggle_mat.setCheckable(True)
        self.btn_toggle_mat.setChecked(False)
        self.btn_toggle_mat.toggled.connect(self._toggle_matrix_editor)

        btn_add = GlassButton("Aggiungi")
        btn_add.clicked.connect(self._add_custom_point)
        btn_rem = GlassButton("Rimuovi")
        btn_rem.clicked.connect(self._remove_selected_point)
        btn_rst = GlassButton("Ripristina A–E")
        btn_rst.setObjectName("GhostBtn")
        btn_rst.clicked.connect(lambda: self.populate_matrix(copy.deepcopy(STANDARD_CFD_MATRIX)))
        m_hdr.addWidget(m_title)
        m_hdr.addStretch()
        m_hdr.addWidget(btn_add)
        m_hdr.addWidget(btn_rem)
        m_hdr.addWidget(btn_rst)
        m_hdr.addWidget(self.btn_toggle_mat)
        ml.addLayout(m_hdr)

        self.tbl_matrix = QTableWidget(0, 8)
        self.tbl_matrix.setHorizontalHeaderLabels([
            "Attivo", "Punto", "Stato", "V (km/h)", "RPM Elica", "Deriva (°)", "Waterline Y (m)", "T_end (s)"
        ])
        self.tbl_matrix.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl_matrix.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_matrix.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tbl_matrix.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        style_modern_table(self.tbl_matrix, editable=True, row_height=36)
        self.tbl_matrix.setMinimumHeight(230)
        self.tbl_matrix.setVisible(False)
        ml.addWidget(self.tbl_matrix)
        root.addWidget(mat_card)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._refresh_icons()

    def _toggle_matrix_editor(self, checked: bool):
        self.tbl_matrix.setVisible(checked)
        self.btn_toggle_mat.setText("Chiudi Tabella" if checked else "Modifica Tabella")

    def _refresh_icons(self):
        pal = get_theme_manager().palette
        self.btn_start.setIcon(svg_icon("play", "#FFFFFF", 14))
        self.btn_pause.setIcon(svg_icon("pause", pal.text_primary, 14))
        self.btn_cancel.setIcon(svg_icon("stop", pal.error, 14))
        self.btn_env.setIcon(svg_icon("cpu", pal.indigo, 15))
        log_bg = "rgba(18, 22, 32, 0.36)" if pal.is_dark else "rgba(255, 255, 255, 0.38)"
        self.log_tail.setStyleSheet(
            f"QTextEdit {{ background-color: {log_bg}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.border_subtle}; border-radius: 14px; padding: 8px 12px; font-size: 11.5px; }}"
        )

    def _on_chip_toggled(self, pt_id: str, enabled: bool):
        for r in range(self.tbl_matrix.rowCount()):
            it_n = self.tbl_matrix.item(r, 1)
            if it_n and str(it_n.data(Qt.UserRole)) == pt_id:
                self.tbl_matrix.item(r, 0).setCheckState(Qt.Checked if enabled else Qt.Unchecked)
                break

    def populate_matrix(self, pts: list[dict]):
        self._matrix = copy.deepcopy(pts)

        # Rebuild selectable frosted cards row
        while self._cards_row.count():
            it = self._cards_row.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._point_cards.clear()

        self.tbl_matrix.setRowCount(len(pts))
        for r, pt in enumerate(pts):
            pid = str(pt["id"])
            if r < 6:
                card = _PointChipCard(pt)
                card.toggled_point.connect(self._on_chip_toggled)
                self._cards_row.addWidget(card, 1)
                self._point_cards[pid] = card

            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            chk.setCheckState(Qt.Checked if pt.get("enabled", True) else Qt.Unchecked)
            self.tbl_matrix.setItem(r, 0, chk)

            it_name = QTableWidgetItem(str(pt.get("name_it", pid)))
            it_name.setData(Qt.UserRole, pid)
            self.tbl_matrix.setItem(r, 1, it_name)

            st_item = QTableWidgetItem("○ In coda")
            st_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            st_item.setTextAlignment(Qt.AlignCenter)
            self.tbl_matrix.setItem(r, 2, st_item)

            cols = [
                f"{float(pt['speed_kmh']):.1f}",
                f"{float(pt['rpm_prop']):.0f}",
                f"{float(pt.get('yaw_deg', 0.0)):.1f}",
                f"{float(pt.get('waterline_y_m', 0.0)):.4f}",
                f"{float(pt.get('end_time_s', 0.0056)):.4f}",
            ]
            for ci, txt in enumerate(cols, start=3):
                it = QTableWidgetItem(txt)
                it.setData(Qt.UserRole, pid)
                it.setTextAlignment(Qt.AlignCenter)
                self.tbl_matrix.setItem(r, ci, it)
        self._refresh_point_badges()

    def set_point_status(self, pt_id: str, status: str):
        self._point_status[pt_id] = status
        if pt_id in self._point_cards:
            self._point_cards[pt_id].set_status(status)
        self._refresh_point_badges()

    def reset_all_point_statuses(self, status: str = "queued"):
        self._point_status.clear()
        for r in range(self.tbl_matrix.rowCount()):
            it_n = self.tbl_matrix.item(r, 1)
            if it_n:
                pid = str(it_n.data(Qt.UserRole) or f"PT_{r+1}")
                self._point_status[pid] = status
                if pid in self._point_cards:
                    self._point_cards[pid].set_status(status)
        self._refresh_point_badges()

    def _refresh_point_badges(self):
        from PySide6.QtGui import QBrush, QColor
        pal = get_theme_manager().palette
        styles = {
            "queued": ("○ In coda", pal.text_muted),
            "running": ("◉ In corso…", pal.accent),
            "done": ("✓ Completato", pal.success),
            "cache": ("✓ CFD Cache", pal.success),
            "estimate": ("◐ Stima", pal.warning),
            "paused": ("⏸ In pausa", pal.warning),
            "cancelled": ("■ Annullato", pal.warning),
            "error": ("✕ Errore", pal.error),
        }
        for r in range(self.tbl_matrix.rowCount()):
            it_n = self.tbl_matrix.item(r, 1)
            it_s = self.tbl_matrix.item(r, 2)
            if not it_n or not it_s:
                continue
            pid = str(it_n.data(Qt.UserRole) or f"PT_{r+1}")
            st = self._point_status.get(pid, "queued")
            label, col = styles.get(st, ("○ In coda", pal.text_muted))
            it_s.setText(label)
            it_s.setForeground(QBrush(QColor(col)))

    def get_matrix_points(self) -> list[dict]:
        pts = []
        for r in range(self.tbl_matrix.rowCount()):
            enabled = self.tbl_matrix.item(r, 0).checkState() == Qt.Checked
            it_name = self.tbl_matrix.item(r, 1)
            pid = it_name.data(Qt.UserRole) or f"PT_{r+1}"
            try:
                spd = float(self.tbl_matrix.item(r, 3).text().replace(",", ".").strip())
                rpm = float(self.tbl_matrix.item(r, 4).text().replace(",", ".").strip())
                yaw = float(self.tbl_matrix.item(r, 5).text().replace(",", ".").strip())
                wl = float(self.tbl_matrix.item(r, 6).text().replace(",", ".").strip())
                tend = float(self.tbl_matrix.item(r, 7).text().replace(",", ".").strip())
            except Exception:
                spd, rpm, yaw, wl, tend = 110.0, 8500.0, 0.0, 0.0, 0.0056
            pts.append({
                "id": str(pid),
                "code": str(pid)[:1],
                "name_it": it_name.text(),
                "speed_kmh": spd,
                "rpm_prop": rpm,
                "yaw_deg": yaw,
                "waterline_y_m": wl,
                "end_time_s": tend,
                "enabled": enabled,
            })
        return pts

    def _add_custom_point(self):
        n = self.tbl_matrix.rowCount() + 1
        pts = self.get_matrix_points()
        pts.append({
            "id": f"P{n}_custom",
            "code": f"P{n}",
            "name_it": f"P{n}) Punto Custom",
            "speed_kmh": 115.0,
            "rpm_prop": 8700.0,
            "yaw_deg": 0.0,
            "waterline_y_m": 0.0,
            "end_time_s": 0.0056,
            "enabled": True,
        })
        self.populate_matrix(pts)
        self.btn_toggle_mat.setChecked(True)

    def _remove_selected_point(self):
        row = self.tbl_matrix.currentRow()
        if row >= 0 and self.tbl_matrix.rowCount() > 1:
            self.tbl_matrix.removeRow(row)
            self.populate_matrix(self.get_matrix_points())

    def _emit_cfd_options(self):
        mesh_q = str(self.cmb_mesh_quick.currentData() or "standard")
        cores = int(self.spn_cores_quick.value())
        self.cfd_options_changed.emit(mesh_q, cores)

    def set_cfd_options(self, mesh_quality: str, cpu_cores: int):
        self.cmb_mesh_quick.blockSignals(True)
        self.spn_cores_quick.blockSignals(True)
        mi = self.cmb_mesh_quick.findData(str(mesh_quality or "standard"))
        if mi >= 0:
            self.cmb_mesh_quick.setCurrentIndex(mi)
        self.spn_cores_quick.setValue(max(1, min(self.spn_cores_quick.maximum(), int(cpu_cores or detect_default_mpi_cores()))))
        self.cmb_mesh_quick.blockSignals(False)
        self.spn_cores_quick.blockSignals(False)

    def set_mode(self, mode: str):
        self.seg_mode.set_current_index(1 if mode == "completa" else 0, animate=False, emit_signal=False)

    def _on_start_clicked(self):
        self._res_history.clear()
        self.log_tail.clear()
        self.reset_all_point_statuses("queued")
        mode = "completa" if self.seg_mode.current_index() == 1 else "rapida"
        if mode == "completa":
            self.res_chart.plot_residuals([], self.lang, "Avvio OpenFOAM v2412 in corso…")
            self.ring.set_indeterminate(True)
        else:
            self.res_chart.plot_residuals([], self.lang, "Calcolo simulatore dinamico rapido in corso…")
        self.start_simulation_requested.emit(mode)

    def set_running_state(self, running: bool, is_cfd: bool = False):
        self.btn_start.setEnabled(not running)
        self.btn_pause.setEnabled(running and is_cfd)
        self.btn_cancel.setEnabled(running and is_cfd)
        self.cmb_mesh_quick.setEnabled(not running)
        self.spn_cores_quick.setEnabled(not running)
        if not running:
            self.ring.set_indeterminate(False)

    def mark_active_point_error(self, error_msg: str, failed_point_id: str | None = None):
        """Stop indeterminate ring, mark active/failing point as 'error', and log summary."""
        self.ring.set_indeterminate(False)
        target_pid = failed_point_id
        if not target_pid:
            for pid, st in self._point_status.items():
                if st == "running":
                    target_pid = pid
                    break
        if not target_pid and self.tbl_matrix.rowCount() > 0:
            it0 = self.tbl_matrix.item(0, 1)
            if it0:
                target_pid = str(it0.data(Qt.UserRole) or "")
        if target_pid:
            self.set_point_status(target_pid, "error")
        first_line = (error_msg or "Errore worker CFD").splitlines()[0]
        self.lbl_stage.setText(f"Errore simulazione CFD — {first_line}")
        self.lbl_eta.setText("Tempo stimato rimanente: interrotto per errore")
        self.log_tail.append(f"[ERRORE] {error_msg}")

    def mark_cancelled(self):
        """Stop indeterminate ring, mark any running point as 'cancelled', and update status labels."""
        self.ring.set_indeterminate(False)
        for pid, st in list(self._point_status.items()):
            if st == "running":
                self.set_point_status(pid, "cancelled")
        self.lbl_stage.setText("Simulazione CFD annullata dall'utente")
        self.lbl_eta.setText("Tempo stimato rimanente: annullata")
        cur_log = self.log_tail.toPlainText()
        if not cur_log.endswith("[ANNULLATO] Simulazione interrotta dall'utente."):
            self.log_tail.append("[ANNULLATO] Simulazione interrotta dall'utente.")

    def mark_paused(self):
        """Stop indeterminate ring and mark active running point as 'paused'."""
        self.ring.set_indeterminate(False)
        for pid, st in list(self._point_status.items()):
            if st == "running":
                self.set_point_status(pid, "paused")
        self.lbl_stage.setText("Simulazione CFD in pausa (salvata su disco)")
        self.lbl_eta.setText("Tempo stimato rimanente: in pausa")
        self.log_tail.append("[PAUSA] Stato OpenFOAM salvato su disco. Premi Avvia per riprendere.")

    def record_fast_simulation_summary(self, prop_name: str, sim_res: dict):
        self.pbar.setValue(100)
        self.ring.set_value(100)
        lap = sim_res.get("lap", {})
        pl = sim_res.get("pull_lift", {})
        src = sim_res.get("data_source", "estimate").upper()
        self.lbl_stage.setText(f"Completato ({src}) — Giro {lap.get('lap_time_s')} s • Vmax {lap.get('vmax_kmh')} km/h")
        self.lbl_eta.setText("Tempo stimato rimanente: 0.0 min (completato)")

        cfd_pts = sim_res.get("cfd_points", {})
        lines = [f"[SIMULAZIONE] {prop_name} — Sorgente: {src}"]
        for pid, pv in cfd_pts.items():
            is_real = pv.get("source") == "cfd_real"
            self.set_point_status(pid, "cache" if is_real else "estimate")
            tag = "CFD Reale" if is_real else "Stima"
            lines.append(
                f"  • {pid} [{tag}]: Fz={pv.get('Fz_N'):+.1f} N | Q={pv.get('Q_Nm'):.2f} Nm | η={pv.get('eta_pct'):.1f}%"
            )
        lines.append(
            f"[GIRO] {lap.get('lap_time_s')} s (Boa1 {lap.get('buoy1_time_s')} s, Boa2 {lap.get('buoy2_time_s')} s) | "
            f"Vmax {lap.get('vmax_kmh')} km/h | 0–120 Lift {pl.get('t_0_120_s') or '—'} s"
        )
        self.log_tail.append("\n".join(lines))

        if not self._res_history:
            self.res_chart.plot_residuals(
                [],
                self.lang,
                f"Completato in Modalità {src}\nGiro {lap.get('lap_time_s')} s • Vmax {lap.get('vmax_kmh')} km/h\n"
                "(Avvia Modalità COMPLETA con cache disattivata per tracciare i residui OpenFOAM live)",
            )

    def update_progress(self, info: dict):
        pct = int(info.get("pct", 0))
        self.pbar.setValue(pct)
        self.ring.set_value(pct)
        self.lbl_stage.setText(f"[{info.get('point_idx', 0)}/{info.get('n_points', 0)}] {info.get('point_name', '')} — {info.get('stage', '')}")
        eta = info.get("eta_min")
        self.lbl_eta.setText(f"Tempo stimato rimanente: ~{eta} min" if eta is not None else "Tempo stimato rimanente: —")

        pid = str(info.get("point_id") or "")
        if not pid:
            pt_idx = int(info.get("point_idx", 0)) - 1
            if 0 <= pt_idx < self.tbl_matrix.rowCount():
                it_n = self.tbl_matrix.item(pt_idx, 1)
                if it_n:
                    pid = str(it_n.data(Qt.UserRole) or "")
        stage = str(info.get("stage", ""))
        if pid:
            if "Cache" in stage:
                self.set_point_status(pid, "cache")
            elif "Completato" in stage:
                self.set_point_status(pid, "done")
            else:
                self.set_point_status(pid, "running")

        if info.get("log_line"):
            self.log_tail.append(info["log_line"])
        res = info.get("residuals")
        if res:
            res_copy = dict(res)
            res_copy["step"] = len(self._res_history) + 1
            self._res_history.append(res_copy)
            self.res_chart.plot_residuals(self._res_history[-100:], self.lang)
