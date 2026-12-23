"""
Tab 3 - Simulation Control: Fast vs Full (OpenFOAM v2412), Editable CFD Matrix (A..E + Custom),
Live Progress, ETA, Residual Plot, Pause/Resume/Cancel, and interFoam Method Notice.
"""
import copy
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFrame,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QProgressBar,
    QTextEdit,
    QRadioButton,
    QButtonGroup,
    QCheckBox,
    QSplitter,
)

from src.core.constants import STANDARD_CFD_MATRIX
from src.ui.theme import style_modern_table
from src.ui.widgets.charts import DarkChartWidget


class TabSimulation(QWidget):
    start_simulation_requested = Signal(str)  # "rapida" or "completa"
    pause_requested = Signal()
    cancel_requested = Signal()
    open_env_wizard_requested = Signal()

    def __init__(self, matrix_points: list[dict], parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._matrix = copy.deepcopy(matrix_points)
        self._res_history = []
        self._build_ui()
        self.populate_matrix(self._matrix)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(10)
        root.setContentsMargins(10, 10, 10, 10)

        # Mandatory OpenFOAM VOF notice banner
        banner = QFrame()
        banner.setObjectName("WarningBanner")
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(12, 8, 12, 8)
        lbl_b = QLabel(
            "<b>Nota Fisica Obbligatoria OpenFOAM (interFoam VOF):</b> L'analisi CFD usa <i>interFoam</i> multifase aria/acqua con mesh rotante "
            "<i>cyclicAMI</i>, turbolenza <i>kOmegaSST</i> e <b>foro mozzo sempre chiuso/tappato (close_hub_bore=True)</b>. "
            "Senza modello di cavitazione a cambio di fase, Q e rendimento η assoluti risultano più bassi della supercavitazione reale su lago: "
            "<b>il confronto ingegneristico valido è relativo A/B tra eliche.</b>"
        )
        lbl_b.setWordWrap(True)
        bl.addWidget(lbl_b)
        root.addWidget(banner)

        # Mode Selector + Controls
        top_card = QFrame()
        top_card.setObjectName("CardAccent")
        tc = QVBoxLayout(top_card)

        mode_row = QHBoxLayout()
        self.rb_fast = QRadioButton("1. Modalità RAPIDA (secondi) — Simulatore dinamico calibrato (+ Stima Geometrica per nuove eliche)")
        self.rb_full = QRadioButton("2. Modalità COMPLETA (minuti/ore) — Lancia OpenFOAM v2412 reale sui punti selezionati, poi alimenta il simulatore")
        self.rb_fast.setChecked(True)
        self.grp_mode = QButtonGroup(self)
        self.grp_mode.addButton(self.rb_fast)
        self.grp_mode.addButton(self.rb_full)
        mode_row.addWidget(self.rb_fast)
        mode_row.addWidget(self.rb_full)
        tc.addLayout(mode_row)

        act_row = QHBoxLayout()
        self.btn_start = QPushButton("▶ Avvia Simulazione")
        self.btn_start.setObjectName("PrimaryBtn")
        self.btn_start.clicked.connect(self._on_start_clicked)
        self.btn_pause = QPushButton("⏸ Pausa (Salva Stato)")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self.pause_requested.emit)
        self.btn_cancel = QPushButton("✕ Annulla")
        self.btn_cancel.setObjectName("DangerBtn")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_requested.emit)
        self.btn_env = QPushButton("⚙ Verifica / Installa WSL2 + OpenFOAM v2412")
        self.btn_env.clicked.connect(self.open_env_wizard_requested.emit)
        self.chk_use_cache = QCheckBox("Usa Cache CFD")
        self.chk_use_cache.setChecked(True)
        self.chk_use_cache.setToolTip("Deseleziona per forzare il ricalcolo reale OpenFOAM v2412 anche sui punti già presenti in cache.")
        act_row.addWidget(self.btn_start)
        act_row.addWidget(self.btn_pause)
        act_row.addWidget(self.btn_cancel)
        act_row.addWidget(self.chk_use_cache)
        act_row.addStretch()
        act_row.addWidget(self.btn_env)
        tc.addLayout(act_row)
        root.addWidget(top_card)

        splitter = QSplitter(Qt.Vertical)
        root.addWidget(splitter, 1)

        # Matrix Table Card
        mat_card = QFrame()
        mat_card.setObjectName("Card")
        ml = QVBoxLayout(mat_card)
        m_hdr = QHBoxLayout()
        m_title = QLabel("Matrice Punti Operativi CFD (Modificabile ed Estendibile)")
        m_title.setObjectName("SectionTitle")
        btn_add = QPushButton("+ Aggiungi Punto")
        btn_add.clicked.connect(self._add_custom_point)
        btn_rem = QPushButton("- Rimuovi Punto")
        btn_rem.clicked.connect(self._remove_selected_point)
        btn_rst = QPushButton("Ripristina Punti A-E")
        btn_rst.clicked.connect(lambda: self.populate_matrix(copy.deepcopy(STANDARD_CFD_MATRIX)))
        m_hdr.addWidget(m_title)
        m_hdr.addStretch()
        m_hdr.addWidget(btn_add)
        m_hdr.addWidget(btn_rem)
        m_hdr.addWidget(btn_rst)
        ml.addLayout(m_hdr)

        self.tbl_matrix = QTableWidget(0, 7)
        self.tbl_matrix.setHorizontalHeaderLabels([
            "Attivo", "ID / Nome Punto", "Velocità (km/h)", "RPM Elica", "Deriva (°)", "Waterline Y (m)", "T_end (s)"
        ])
        self.tbl_matrix.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl_matrix.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_matrix.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        style_modern_table(self.tbl_matrix, editable=True, row_height=34)
        ml.addWidget(self.tbl_matrix)
        splitter.addWidget(mat_card)

        # Progress + Residuals + Log Split
        mon_w = QWidget()
        mon_l = QHBoxLayout(mon_w)
        mon_l.setContentsMargins(0, 0, 0, 0)
        mon_l.setSpacing(10)

        left_mon = QFrame()
        left_mon.setObjectName("Card")
        lml = QVBoxLayout(left_mon)
        self.lbl_stage = QLabel("Pronto.")
        self.lbl_eta = QLabel("Tempo stimato rimanente: -")
        self.lbl_eta.setObjectName("MutedText")
        self.pbar = QProgressBar()
        self.pbar.setValue(0)
        self.log_tail = QTextEdit()
        self.log_tail.setReadOnly(True)
        lml.addWidget(self.lbl_stage)
        lml.addWidget(self.lbl_eta)
        lml.addWidget(self.pbar)
        lml.addWidget(self.log_tail, 1)

        self.res_chart = DarkChartWidget(width=5.2, height=3.0)
        self.res_chart.plot_residuals([], self.lang)

        mon_l.addWidget(left_mon, 1)
        mon_l.addWidget(self.res_chart, 1)
        splitter.addWidget(mon_w)
        splitter.setSizes([240, 290])

    def populate_matrix(self, pts: list[dict]):
        self._matrix = copy.deepcopy(pts)
        self.tbl_matrix.setRowCount(len(pts))
        for r, pt in enumerate(pts):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            chk.setCheckState(Qt.Checked if pt.get("enabled", True) else Qt.Unchecked)
            self.tbl_matrix.setItem(r, 0, chk)
            cols = [
                str(pt.get("name_it", pt["id"])),
                f"{float(pt['speed_kmh']):.1f}",
                f"{float(pt['rpm_prop']):.0f}",
                f"{float(pt.get('yaw_deg', 0.0)):.1f}",
                f"{float(pt.get('waterline_y_m', 0.0)):.4f}",
                f"{float(pt.get('end_time_s', 0.0056)):.4f}",
            ]
            for ci, txt in enumerate(cols, start=1):
                it = QTableWidgetItem(txt)
                it.setData(Qt.UserRole, pt["id"])
                if ci >= 2:
                    it.setTextAlignment(Qt.AlignCenter)
                self.tbl_matrix.setItem(r, ci, it)

    def get_matrix_points(self) -> list[dict]:
        pts = []
        for r in range(self.tbl_matrix.rowCount()):
            enabled = self.tbl_matrix.item(r, 0).checkState() == Qt.Checked
            it_name = self.tbl_matrix.item(r, 1)
            pid = it_name.data(Qt.UserRole) or f"PT_{r+1}"
            try:
                spd = float(self.tbl_matrix.item(r, 2).text().replace(",", ".").strip())
                rpm = float(self.tbl_matrix.item(r, 3).text().replace(",", ".").strip())
                yaw = float(self.tbl_matrix.item(r, 4).text().replace(",", ".").strip())
                wl = float(self.tbl_matrix.item(r, 5).text().replace(",", ".").strip())
                tend = float(self.tbl_matrix.item(r, 6).text().replace(",", ".").strip())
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
        self.res_chart.plot_residuals([], self.lang)
        self.log_tail.clear()
        mode = "completa" if self.rb_full.isChecked() else "rapida"
        self.start_simulation_requested.emit(mode)

    def set_running_state(self, running: bool, is_cfd: bool = False):
        self.btn_start.setEnabled(not running)
        self.btn_pause.setEnabled(running and is_cfd)
        self.btn_cancel.setEnabled(running and is_cfd)

    def update_progress(self, info: dict):
        self.pbar.setValue(int(info.get("pct", 0)))
        self.lbl_stage.setText(f"[{info.get('point_idx', 0)}/{info.get('n_points', 0)}] {info.get('point_name', '')} — {info.get('stage', '')}")
        eta = info.get("eta_min")
        self.lbl_eta.setText(f"Tempo stimato rimanente: ~{eta} min" if eta is not None else "Tempo stimato rimanente: -")
        if info.get("log_line"):
            self.log_tail.append(info["log_line"])
        res = info.get("residuals")
        if res:
            res_copy = dict(res)
            res_copy["step"] = len(self._res_history) + 1
            self._res_history.append(res_copy)
            self.res_chart.plot_residuals(self._res_history[-80:], self.lang)
