"""
Tab 3 - 3. Simulazione: Apple HIG Simulation Studio with:
  - Damped ProgressRing + smooth ETA
  - Live per-point status chips (A..E: In coda -> In corso -> Completato ✓)
  - Always-populated simulation log & pyqtgraph live scrolling residuals (with elegant placeholder)
  - Direct Cache switch & 1-click OpenFOAM Environment Wizard launcher
"""
from __future__ import annotations

import copy
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QFrame,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QProgressBar,
    QTextEdit,
    QRadioButton,
    QButtonGroup,
    QSplitter,
)

from src.core.constants import STANDARD_CFD_MATRIX
from src.ui.design_tokens import get_theme_manager
from src.ui.theme import style_modern_table
from src.ui.components import GlassCard, AppleButton, AppleSwitch, ProgressRing, svg_icon
from src.ui.widgets.charts import DarkChartWidget


class TabSimulation(QWidget):
    start_simulation_requested = Signal(str)
    pause_requested = Signal()
    cancel_requested = Signal()
    open_env_wizard_requested = Signal()

    def __init__(self, matrix_points: list[dict], parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._matrix = copy.deepcopy(matrix_points)
        self._res_history: list[dict] = []
        self._point_status: dict[str, str] = {}
        self._build_ui()
        self.populate_matrix(self._matrix)
        get_theme_manager().theme_changed.connect(lambda _p: self._refresh_icons())

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(0, 4, 0, 4)

        # Compact OpenFOAM VOF notice banner
        banner = QFrame()
        banner.setObjectName("WarningBanner")
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(16, 10, 16, 10)
        lbl_b = QLabel(
            "<b>Nota OpenFOAM (interFoam VOF):</b> Mesh rotante <i>cyclicAMI</i>, turbolenza <i>kOmegaSST</i> e "
            "<b>foro mozzo sempre chiuso (close_hub_bore=True)</b>. Senza cambio di fase, Q e η assoluti sono più bassi "
            "della supercavitazione reale: <b>il confronto valido è relativo A/B tra eliche.</b>"
        )
        lbl_b.setWordWrap(True)
        bl.addWidget(lbl_b)
        root.addWidget(banner)

        # Control Card
        top_card = GlassCard()
        tc = QVBoxLayout(top_card)
        tc.setContentsMargins(20, 14, 20, 14)
        tc.setSpacing(10)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(20)
        self.rb_fast = QRadioButton("Modalità RAPIDA (secondi) — Simulatore calibrato / Stima")
        self.rb_full = QRadioButton("Modalità COMPLETA (OpenFOAM v2412) — CFD reale sui punti attivi")
        self.rb_fast.setChecked(True)
        self.grp_mode = QButtonGroup(self)
        self.grp_mode.addButton(self.rb_fast)
        self.grp_mode.addButton(self.rb_full)
        mode_row.addWidget(self.rb_fast)
        mode_row.addWidget(self.rb_full)
        mode_row.addStretch()
        tc.addLayout(mode_row)

        act_row = QHBoxLayout()
        act_row.setSpacing(10)
        self.btn_start = AppleButton("Avvia Simulazione")
        self.btn_start.setObjectName("PrimaryBtn")
        self.btn_start.clicked.connect(self._on_start_clicked)

        self.btn_pause = AppleButton("Pausa (Salva)")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self.pause_requested.emit)

        self.btn_cancel = AppleButton("Annulla")
        self.btn_cancel.setObjectName("DangerBtn")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_requested.emit)

        self.chk_use_cache = AppleSwitch("Usa Cache CFD")
        self.chk_use_cache.setChecked(True)
        self.chk_use_cache.setToolTip("Deseleziona per forzare il calcolo reale OpenFOAM v2412 da zero.")

        self.btn_env = AppleButton("Configura OpenFOAM / WSL2")
        self.btn_env.clicked.connect(self.open_env_wizard_requested.emit)

        act_row.addWidget(self.btn_start)
        act_row.addWidget(self.btn_pause)
        act_row.addWidget(self.btn_cancel)
        act_row.addSpacing(8)
        act_row.addWidget(self.chk_use_cache)
        act_row.addStretch()
        act_row.addWidget(self.btn_env)
        tc.addLayout(act_row)
        root.addWidget(top_card)

        splitter = QSplitter(Qt.Vertical)
        root.addWidget(splitter, 1)

        # Matrix Table Card (with live Status column!)
        mat_card = GlassCard()
        ml = QVBoxLayout(mat_card)
        ml.setContentsMargins(18, 14, 18, 14)
        ml.setSpacing(8)

        m_hdr = QHBoxLayout()
        m_title = QLabel("Matrice Punti Operativi CFD (A–E Estendibile)")
        m_title.setObjectName("SectionTitle")
        btn_add = AppleButton("Aggiungi Punto")
        btn_add.clicked.connect(self._add_custom_point)
        btn_rem = AppleButton("Rimuovi")
        btn_rem.clicked.connect(self._remove_selected_point)
        btn_rst = AppleButton("Ripristina A–E")
        btn_rst.setObjectName("GhostBtn")
        btn_rst.clicked.connect(lambda: self.populate_matrix(copy.deepcopy(STANDARD_CFD_MATRIX)))
        m_hdr.addWidget(m_title)
        m_hdr.addStretch()
        m_hdr.addWidget(btn_add)
        m_hdr.addWidget(btn_rem)
        m_hdr.addWidget(btn_rst)
        ml.addLayout(m_hdr)

        self.tbl_matrix = QTableWidget(0, 8)
        self.tbl_matrix.setHorizontalHeaderLabels([
            "Attivo", "Punto", "Stato", "V (km/h)", "RPM Elica", "Deriva (°)", "Waterline Y (m)", "T_end (s)"
        ])
        self.tbl_matrix.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl_matrix.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_matrix.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tbl_matrix.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tbl_matrix.horizontalHeader().setFixedHeight(36)
        self.tbl_matrix.setMinimumHeight(215)
        style_modern_table(self.tbl_matrix, editable=True, row_height=34)
        ml.addWidget(self.tbl_matrix)
        splitter.addWidget(mat_card)

        # Bottom Monitor Split: Ring + Smooth Progress + Log | Live Residuals Chart
        mon_w = QWidget()
        mon_l = QHBoxLayout(mon_w)
        mon_l.setContentsMargins(0, 4, 0, 0)
        mon_l.setSpacing(14)

        left_mon = GlassCard()
        lml = QVBoxLayout(left_mon)
        lml.setContentsMargins(18, 14, 18, 14)
        lml.setSpacing(10)

        ring_row = QHBoxLayout()
        ring_row.setSpacing(14)
        self.ring = ProgressRing(size=54, stroke=5.0)
        ring_row.addWidget(self.ring)

        st_col = QVBoxLayout()
        st_col.setSpacing(2)
        self.lbl_stage = QLabel("Pronto.")
        self.lbl_stage.setObjectName("SectionTitle")
        self.lbl_eta = QLabel("Tempo stimato rimanente: —")
        self.lbl_eta.setObjectName("MutedText")
        self.pbar = QProgressBar()
        self.pbar.setValue(0)
        st_col.addWidget(self.lbl_stage)
        st_col.addWidget(self.lbl_eta)
        st_col.addWidget(self.pbar)
        ring_row.addLayout(st_col, 1)
        lml.addLayout(ring_row)

        self.log_tail = QTextEdit()
        self.log_tail.setReadOnly(True)
        self.log_tail.setPlaceholderText("Qui appariranno in tempo reale lo stato della simulazione, i punti completati e i log OpenFOAM.")
        lml.addWidget(self.log_tail, 1)

        right_mon = GlassCard()
        rml = QVBoxLayout(right_mon)
        rml.setContentsMargins(12, 12, 12, 12)
        self.res_chart = DarkChartWidget(width=5.4, height=3.2)
        self.res_chart.plot_residuals([], self.lang)
        rml.addWidget(self.res_chart, 1)

        mon_l.addWidget(left_mon, 5)
        mon_l.addWidget(right_mon, 6)
        splitter.addWidget(mon_w)
        splitter.setSizes([240, 310])
        self._refresh_icons()

    def _refresh_icons(self):
        pal = get_theme_manager().palette
        self.btn_start.setIcon(svg_icon("play", pal.text_on_accent, 14))
        self.btn_pause.setIcon(svg_icon("pause", pal.text_primary, 14))
        self.btn_cancel.setIcon(svg_icon("stop", pal.error, 14))
        self.btn_env.setIcon(svg_icon("cpu", pal.accent, 15))

    def populate_matrix(self, pts: list[dict]):
        self._matrix = copy.deepcopy(pts)
        self.tbl_matrix.setRowCount(len(pts))
        for r, pt in enumerate(pts):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            chk.setCheckState(Qt.Checked if pt.get("enabled", True) else Qt.Unchecked)
            self.tbl_matrix.setItem(r, 0, chk)

            it_name = QTableWidgetItem(str(pt.get("name_it", pt["id"])))
            it_name.setData(Qt.UserRole, pt["id"])
            self.tbl_matrix.setItem(r, 1, it_name)

            st_item = QTableWidgetItem("In coda")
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
                it.setData(Qt.UserRole, pt["id"])
                it.setTextAlignment(Qt.AlignCenter)
                self.tbl_matrix.setItem(r, ci, it)
        self._refresh_point_badges()

    def set_point_status(self, pt_id: str, status: str):
        """Update per-point status pill: 'queued' | 'running' | 'done' | 'cache' | 'estimate' | 'error'."""
        self._point_status[pt_id] = status
        self._refresh_point_badges()

    def reset_all_point_statuses(self, status: str = "queued"):
        self._point_status.clear()
        for r in range(self.tbl_matrix.rowCount()):
            it_n = self.tbl_matrix.item(r, 1)
            if it_n:
                self._point_status[str(it_n.data(Qt.UserRole) or f"PT_{r+1}")] = status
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

    def _remove_selected_point(self):
        row = self.tbl_matrix.currentRow()
        if row >= 0 and self.tbl_matrix.rowCount() > 1:
            self.tbl_matrix.removeRow(row)

    def set_mode(self, mode: str):
        if mode == "completa":
            self.rb_full.setChecked(True)
        else:
            self.rb_fast.setChecked(True)

    def _on_start_clicked(self):
        self._res_history.clear()
        self.log_tail.clear()
        self.reset_all_point_statuses("queued")
        mode = "completa" if self.rb_full.isChecked() else "rapida"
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
        if not running:
            self.ring.set_indeterminate(False)

    def record_fast_simulation_summary(self, prop_name: str, sim_res: dict):
        """
        FIXED BUG: Never leave log_tail or res_chart blank after Rapid/Cached simulation completes!
        Updates all point A-E statuses, writes concise engineering summary to log_tail,
        and renders a clean status card in res_chart if no live OpenFOAM residuals ran.
        """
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

        # Update point status pill cleanly
        pt_idx = int(info.get("point_idx", 0)) - 1
        stage = str(info.get("stage", ""))
        if 0 <= pt_idx < self.tbl_matrix.rowCount():
            it_n = self.tbl_matrix.item(pt_idx, 1)
            if it_n:
                pid = str(it_n.data(Qt.UserRole) or "")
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
