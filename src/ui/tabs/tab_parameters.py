"""
Tab 2 - Physics, Boat, Lift, Water State, Engine Curve, Circuit, CPU Cores & JSON Presets.
"""
import copy
import numpy as np
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QFrame,
    QDoubleSpinBox,
    QSpinBox,
    QComboBox,
    QCheckBox,
    QScrollArea,
    QFileDialog,
    QMessageBox,
    QLineEdit,
)

from src.core.constants import DEFAULT_SIM_CONFIG, ENG_RPM_PTS, ENG_TQ_CRANK_BASE
from src.core.config import detect_default_mpi_cores, save_preset_json, load_preset_json


class TabParameters(QWidget):
    config_changed = Signal(dict)
    preset_loaded = Signal(dict, object)  # sim_config, matrix_or_none

    def __init__(self, sim_config: dict, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._cfg = copy.deepcopy(sim_config)
        self._build_ui()
        self.apply_config_to_widgets(self._cfg)

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setSpacing(12)

        grid = QGridLayout()
        grid.setSpacing(12)

        # Card 1: Hull & Drivetrain
        c1 = QFrame()
        c1.setObjectName("Card")
        g1 = QGridLayout(c1)
        t1 = QLabel("Scafo, Trasmissione & Motore 125cc 2T")
        t1.setObjectName("SectionTitle")
        g1.addWidget(t1, 0, 0, 1, 2)

        self.spn_mass = QDoubleSpinBox()
        self.spn_mass.setRange(120.0, 320.0)
        self.spn_mass.setSuffix(" kg")
        self.spn_mass.setToolTip("Peso complessivo barca attrezzata + pilota (default UIM F125 = 190 kg).")

        self.spn_gear = QDoubleSpinBox()
        self.spn_gear.setDecimals(4)
        self.spn_gear.setRange(1.0, 2.5)
        self.spn_gear.setSingleStep(0.01)
        self.spn_gear.setToolTip("Rapporto riduzione ingranaggi piede (default 14000/9000 = 1.5556:1).")

        self.spn_pwr_scale = QDoubleSpinBox()
        self.spn_pwr_scale.setDecimals(3)
        self.spn_pwr_scale.setRange(0.70, 1.40)
        self.spn_pwr_scale.setSingleStep(0.02)
        self.spn_pwr_scale.setToolTip("Moltiplicatore curva coppia/potenza albero (1.060 = ~59.9 CV calibrati su telemetria AiM).")

        self.spn_rpm_lim = QSpinBox()
        self.spn_rpm_lim.setRange(12500, 16500)
        self.spn_rpm_lim.setSingleStep(100)
        self.spn_rpm_lim.setSuffix(" rpm")
        self.spn_rpm_lim.setToolTip("Soglia taglio limitatore/anticipo (calo naturale 2T inizia già sopra ~14.350 rpm).")

        self.ed_eng_curve = QLineEdit()
        self.ed_eng_curve.setToolTip("Opzionale: coppie rpm:Nm personalizzate (es. 10000:26,13800:30.1,14300:28.1) oppure vuoto per curva F125 2T calibrata.")
        self.ed_eng_curve.setPlaceholderText("Vuoto = curva 125cc 2T calibrata (~60 CV @ 13.8k-14.1k rpm)")

        g1.addWidget(QLabel("Limitatore Motore:"), 4, 0)
        g1.addWidget(self.spn_rpm_lim, 4, 1)
        g1.addWidget(QLabel("Curva Coppia Custom (rpm:Nm):"), 5, 0)
        g1.addWidget(self.ed_eng_curve, 5, 1)
        self.lbl_eng_peak = QLabel("Potenza picco stimata: ~59.9 CV @ 14.000 rpm")
        self.lbl_eng_peak.setStyleSheet("color: #22D3EE; font-size: 12px; font-weight: 600;")
        g1.addWidget(self.lbl_eng_peak, 6, 0, 1, 2)
        grid.addWidget(c1, 0, 0)

        # Card 2: Lift Pedal, Trim & Water State
        c2 = QFrame()
        c2.setObjectName("Card")
        g2 = QGridLayout(c2)
        t2 = QLabel("Pedale Lift, Immersione & Stato Acqua")
        t2.setObjectName("SectionTitle")
        g2.addWidget(t2, 0, 0, 1, 2)

        self.spn_base_sub = QDoubleSpinBox()
        self.spn_base_sub.setRange(30.0, 75.0)
        self.spn_base_sub.setSuffix(" %")
        self.spn_base_sub.setToolTip("Immersione disco elica in assetto rettilineo (default = 50%, asse mozzo Y=0).")

        self.chk_lift = QCheckBox("Pedale Lift Attivo in Partenza / Uscita Boa")
        self.chk_lift.setToolTip("Abbassa il motore idraulicamente allo spunto e rilascia in planata per massimizzare lo 0-120.")

        self.spn_lift_mm = QDoubleSpinBox()
        self.spn_lift_mm.setRange(0.0, 70.0)
        self.spn_lift_mm.setSuffix(" mm")
        self.spn_lift_mm.setToolTip("Corsa totale verso il basso del lift idraulico (default reale = 45 mm -> ~77% immersione).")

        self.spn_lift_rel = QDoubleSpinBox()
        self.spn_lift_rel.setRange(2.0, 20.0)
        self.spn_lift_rel.setSuffix(" cm/s")
        self.spn_lift_rel.setToolTip("Velocità di rientro del lift dopo l'ingresso in planata (~52-75 km/h).")

        self.cmb_water = QComboBox()
        self.cmb_water.addItem("Acqua Liscia / Lago Calmo (Flat)", "flat")
        self.cmb_water.addItem("Acqua Mossa / Ondina (Choppy)", "choppy")

        self.spn_wave = QDoubleSpinBox()
        self.spn_wave.setRange(0.0, 0.45)
        self.spn_wave.setSingleStep(0.03)
        self.spn_wave.setSuffix(" m")
        self.spn_wave.setToolTip("Altezza media ondina in modalità Acqua Mossa.")

        self.spn_aer = QDoubleSpinBox()
        self.spn_aer.setRange(0.0, 0.30)
        self.spn_aer.setSingleStep(0.02)
        self.spn_aer.setToolTip("Perdita media spinta per ventilazione intermittente sulle onde (0.04-0.12).")

        g2.addWidget(QLabel("Immersione Base Rettilineo:"), 1, 0)
        g2.addWidget(self.spn_base_sub, 1, 1)
        g2.addWidget(self.chk_lift, 2, 0, 1, 2)
        self.lbl_lift_mm = QLabel("Corsa Lift Motore:")
        g2.addWidget(self.lbl_lift_mm, 3, 0)
        g2.addWidget(self.spn_lift_mm, 3, 1)
        self.lbl_lift_rel = QLabel("Velocità Rilascio Lift:")
        g2.addWidget(self.lbl_lift_rel, 4, 0)
        g2.addWidget(self.spn_lift_rel, 4, 1)
        g2.addWidget(QLabel("Condizione Superficie Acqua:"), 5, 0)
        g2.addWidget(self.cmb_water, 5, 1)
        self.lbl_wave = QLabel("Altezza Onda (se mossa):")
        g2.addWidget(self.lbl_wave, 6, 0)
        g2.addWidget(self.spn_wave, 6, 1)
        self.lbl_aer = QLabel("Intermittenza Ventilazione:")
        g2.addWidget(self.lbl_aer, 7, 0)
        g2.addWidget(self.spn_aer, 7, 1)
        grid.addWidget(c2, 0, 1)

        # Card 3: Track
        c3 = QFrame()
        c3.setObjectName("Card")
        g3 = QGridLayout(c3)
        t3 = QLabel("Circuito Gara UIM Hydro GP")
        t3.setObjectName("SectionTitle")
        g3.addWidget(t3, 0, 0, 1, 2)

        self.cmb_circuit = QComboBox()
        self.cmb_circuit.addItem("Giro Riferimento Reale (1171.2 m - UIM F125, 2 boe SX 1.52g)", "reference")
        self.cmb_circuit.addItem("Circuito Personalizzato (Ovale Parametrico)", "custom")
        self.spn_circ_len = QDoubleSpinBox()
        self.spn_circ_len.setRange(500.0, 3000.0)
        self.spn_circ_len.setSuffix(" m")
        self.spn_turn_r = QDoubleSpinBox()
        self.spn_turn_r.setRange(22.0, 140.0)
        self.spn_turn_r.setSuffix(" m")

        g3.addWidget(QLabel("Tipo Circuito:"), 1, 0)
        g3.addWidget(self.cmb_circuit, 1, 1)
        self.lbl_circ_len = QLabel("Lunghezza Giro Custom:")
        g3.addWidget(self.lbl_circ_len, 2, 0)
        g3.addWidget(self.spn_circ_len, 2, 1)
        self.lbl_turn_r = QLabel("Raggio Boa Custom:")
        g3.addWidget(self.lbl_turn_r, 3, 0)
        g3.addWidget(self.spn_turn_r, 3, 1)
        grid.addWidget(c3, 1, 0)

        # Card 4: CFD Hardware & Mesh Quality
        c4 = QFrame()
        c4.setObjectName("Card")
        g4 = QGridLayout(c4)
        t4 = QLabel("Solver CFD OpenFOAM v2412 & Hardware")
        t4.setObjectName("SectionTitle")
        g4.addWidget(t4, 0, 0, 1, 2)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("Modalità RAPIDA (Simulatore Calibrato / Stima)", "rapida")
        self.cmb_mode.addItem("Modalità COMPLETA (CFD OpenFOAM interFoam + Simulatore)", "completa")

        self.cmb_mesh = QComboBox()
        self.cmb_mesh.addItem("Bozza (~100k celle — test rapido)", "bozza")
        self.cmb_mesh.addItem("Standard (~200k celle — validata)", "standard")
        self.cmb_mesh.addItem("Fine (~380k celle — alta risoluzione)", "fine")

        self.spn_cores = QSpinBox()
        self.spn_cores.setRange(1, max(16, (detect_default_mpi_cores() + 1) * 2))
        self.spn_cores.setToolTip("Numero di processi MPI paralleli per OpenFOAM (default automatico = N_core - 1).")

        self.chk_cache = QCheckBox("Usa Cache CFD Locale + Validata (evita simulazioni identiche)")

        g4.addWidget(QLabel("Modalità Esecuzione Default:"), 1, 0)
        g4.addWidget(self.cmb_mode, 1, 1)
        g4.addWidget(QLabel("Qualità Mesh OpenFOAM:"), 2, 0)
        g4.addWidget(self.cmb_mesh, 2, 1)
        g4.addWidget(QLabel("Core CPU Paralleli (MPI):"), 3, 0)
        g4.addWidget(self.spn_cores, 3, 1)
        g4.addWidget(self.chk_cache, 4, 0, 1, 2)
        grid.addWidget(c4, 1, 1)

        lay.addLayout(grid)

        # Presets bar
        p_card = QFrame()
        p_card.setObjectName("Card")
        p_row = QHBoxLayout(p_card)
        btn_save_p = QPushButton("Salva Preset JSON...")
        btn_save_p.clicked.connect(self._on_save_preset)
        btn_load_p = QPushButton("Carica Preset JSON...")
        btn_load_p.clicked.connect(self._on_load_preset)
        btn_def = QPushButton("Ripristina Default UIM F125")
        btn_def.clicked.connect(self._on_reset_defaults)
        p_row.addWidget(btn_save_p)
        p_row.addWidget(btn_load_p)
        p_row.addWidget(btn_def)
        p_row.addStretch()
        lbl_live = QLabel("● Sincronizzazione automatica con Simulazione Rapida")
        lbl_live.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 600;")
        p_row.addWidget(lbl_live)
        lay.addWidget(p_card)
        lay.addStretch()

        scroll.setWidget(content)
        outer.addWidget(scroll)

        # Wire live change signals
        for w in (
            self.spn_mass, self.spn_gear, self.spn_pwr_scale, self.spn_rpm_lim,
            self.spn_base_sub, self.spn_lift_mm, self.spn_lift_rel, self.spn_wave,
            self.spn_aer, self.spn_circ_len, self.spn_turn_r, self.spn_cores,
        ):
            w.valueChanged.connect(self._emit_config)
        for cb in (self.cmb_water, self.cmb_circuit, self.cmb_mode, self.cmb_mesh):
            cb.currentIndexChanged.connect(self._emit_config)
        self.chk_lift.toggled.connect(self._emit_config)
        self.chk_cache.toggled.connect(self._emit_config)
        self.ed_eng_curve.editingFinished.connect(self._emit_config)
        self._refresh_dynamic_controls()

    def _refresh_dynamic_controls(self):
        lift_on = self.chk_lift.isChecked()
        for w in (self.lbl_lift_mm, self.spn_lift_mm, self.lbl_lift_rel, self.spn_lift_rel):
            w.setEnabled(lift_on)

        choppy = (self.cmb_water.currentData() == "choppy")
        for w in (self.lbl_wave, self.spn_wave, self.lbl_aer, self.spn_aer):
            w.setEnabled(choppy)

        custom_circ = (self.cmb_circuit.currentData() == "custom")
        for w in (self.lbl_circ_len, self.spn_circ_len, self.lbl_turn_r, self.spn_turn_r):
            w.setEnabled(custom_circ)

        cv_peak = 59.9 * (self.spn_pwr_scale.value() / 1.060)
        rpm_prop_ref = 14000.0 / max(0.5, self.spn_gear.value())
        self.lbl_eng_peak.setText(f"Picco stimato all'albero: ~{cv_peak:.1f} CV  ({rpm_prop_ref:.0f} rpm elica @ 14k)")

    def _parse_custom_curve(self) -> dict | None:
        txt = self.ed_eng_curve.text().strip()
        if not txt:
            return None
        try:
            pairs = []
            for part in txt.replace(";", ",").split(","):
                if ":" in part:
                    r, tq = part.split(":", 1)
                    pairs.append((float(r.strip()), float(tq.strip())))
            if len(pairs) >= 3:
                pairs.sort()
                return {
                    "rpm_pts": [p[0] for p in pairs],
                    "tq_crank_pts": [p[1] for p in pairs],
                }
        except Exception:
            pass
        return None

    def get_config(self) -> dict:
        cfg = copy.deepcopy(self._cfg)
        cfg.update({
            "mass_kg": round(self.spn_mass.value(), 2),
            "gear_ratio": round(self.spn_gear.value(), 6),
            "power_scale": round(self.spn_pwr_scale.value(), 4),
            "rpm_limit_eng": float(self.spn_rpm_lim.value()),
            "custom_engine_curve": self._parse_custom_curve(),
            "base_submergence_pct": round(self.spn_base_sub.value(), 1),
            "lift_active": self.chk_lift.isChecked(),
            "lift_stroke_mm": round(self.spn_lift_mm.value(), 1),
            "lift_release_cm_s": round(self.spn_lift_rel.value(), 2),
            "water_state": self.cmb_water.currentData(),
            "wave_height_m": round(self.spn_wave.value(), 3) if self.cmb_water.currentData() == "choppy" else 0.0,
            "choppy_aeration": round(self.spn_aer.value(), 3) if self.cmb_water.currentData() == "choppy" else 0.0,
            "circuit_mode": self.cmb_circuit.currentData(),
            "custom_circuit_length_m": round(self.spn_circ_len.value(), 1),
            "custom_corner_radius_m": round(self.spn_turn_r.value(), 1),
            "sim_mode": self.cmb_mode.currentData(),
            "mesh_quality": self.cmb_mesh.currentData(),
            "cpu_cores": int(self.spn_cores.value()),
            "use_cfd_cache": self.chk_cache.isChecked(),
        })
        return cfg

    def apply_config_to_widgets(self, cfg: dict):
        self._cfg = copy.deepcopy(cfg)
        self.blockSignals(True)
        self.spn_mass.setValue(float(cfg.get("mass_kg", 190.0)))
        self.spn_gear.setValue(float(cfg.get("gear_ratio", 14000.0 / 9000.0)))
        self.spn_pwr_scale.setValue(float(cfg.get("power_scale", 1.06)))
        self.spn_rpm_lim.setValue(int(cfg.get("rpm_limit_eng", 14800)))
        self.spn_base_sub.setValue(float(cfg.get("base_submergence_pct", 50.0)))
        self.chk_lift.setChecked(bool(cfg.get("lift_active", True)))
        self.spn_lift_mm.setValue(float(cfg.get("lift_stroke_mm", 45.0)))
        self.spn_lift_rel.setValue(float(cfg.get("lift_release_cm_s", 7.0)))
        idx_w = self.cmb_water.findData(cfg.get("water_state", "flat"))
        if idx_w >= 0:
            self.cmb_water.setCurrentIndex(idx_w)
        self.spn_wave.setValue(float(cfg.get("wave_height_m", 0.08 if cfg.get("water_state") == "choppy" else 0.0)))
        self.spn_aer.setValue(float(cfg.get("choppy_aeration", 0.0)))
        idx_c = self.cmb_circuit.findData(cfg.get("circuit_mode", "reference"))
        if idx_c >= 0:
            self.cmb_circuit.setCurrentIndex(idx_c)
        self.spn_circ_len.setValue(float(cfg.get("custom_circuit_length_m", 1171.2)))
        self.spn_turn_r.setValue(float(cfg.get("custom_corner_radius_m", 45.0)))
        idx_m = self.cmb_mode.findData(cfg.get("sim_mode", "rapida"))
        if idx_m >= 0:
            self.cmb_mode.setCurrentIndex(idx_m)
        idx_mq = self.cmb_mesh.findData(cfg.get("mesh_quality", "standard"))
        if idx_mq >= 0:
            self.cmb_mesh.setCurrentIndex(idx_mq)
        self.spn_cores.setValue(int(cfg.get("cpu_cores") or detect_default_mpi_cores()))
        self.chk_cache.setChecked(bool(cfg.get("use_cfd_cache", True)))
        self.blockSignals(False)
        self._refresh_dynamic_controls()

    def _emit_config(self):
        self._refresh_dynamic_controls()
        self.config_changed.emit(self.get_config())

    def _on_save_preset(self):
        fp, _ = QFileDialog.getSaveFileName(self, "Salva Preset KaioScale", "kaioscale_preset.json", "Preset JSON (*.json)")
        if fp:
            save_preset_json(fp, self.get_config())
            QMessageBox.information(self, "Preset Salvato", f"Configurazione salvata in:\n{fp}")

    def _on_load_preset(self):
        fp, _ = QFileDialog.getOpenFileName(self, "Carica Preset KaioScale", "", "Preset JSON (*.json)")
        if fp:
            try:
                cfg, mat = load_preset_json(fp)
                self.apply_config_to_widgets(cfg)
                self.preset_loaded.emit(cfg, mat)
            except Exception as e:
                QMessageBox.warning(self, "Errore Preset", str(e))

    def _on_reset_defaults(self):
        cfg = copy.deepcopy(DEFAULT_SIM_CONFIG)
        cfg["cpu_cores"] = detect_default_mpi_cores()
        self.apply_config_to_widgets(cfg)
        self.ed_eng_curve.clear()
        self._emit_config()
