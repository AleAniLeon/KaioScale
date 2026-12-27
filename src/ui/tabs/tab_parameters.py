"""
Page 2 - Parametri: Frosted Glass Bento Cards with Live ArcGauge Power Preview,
Indigo/White Spring Switches, Floating-Bubble Sliders, Gradient Mode Segmented Control,
and JSON Preset Persistence.
"""
from __future__ import annotations

import copy
import os
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QDoubleSpinBox,
    QSpinBox,
    QComboBox,
    QFileDialog,
    QLineEdit,
)

from src.core.constants import DEFAULT_SIM_CONFIG
from src.core.config import (
    detect_default_mpi_cores,
    detect_physical_cpu_cores,
    save_preset_json,
    load_preset_json,
)
from src.ui.widgets.glass_dialog import GlassDialog
from src.ui.components import (
    FrostedGlassCard,
    IconBadge,
    GlassSwitch,
    GlassButton,
    PillSegmentedControl,
    ArcGaugeWidget,
    AutoFadeScrollArea,
)


class TabParameters(QWidget):
    config_changed = Signal(dict)
    preset_loaded = Signal(dict, object)

    def __init__(self, sim_config: dict, parent=None, lang: str = "it"):
        super().__init__(parent)
        self.lang = lang
        self._cfg = copy.deepcopy(sim_config)
        self._build_ui()
        self.apply_config_to_widgets(self._cfg)

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = AutoFadeScrollArea()
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setSpacing(14)
        lay.setContentsMargins(2, 2, 8, 6)

        grid = QGridLayout()
        grid.setSpacing(16)

        # Card 1: Hull & Engine + Live ArcGauge CV Preview
        c1 = FrostedGlassCard(radius=24, elevated=True)
        c1_l = QVBoxLayout(c1)
        c1_l.setContentsMargins(24, 16, 24, 16)
        c1_l.setSpacing(12)

        h1 = QHBoxLayout()
        h1.setSpacing(10)
        h1.addWidget(IconBadge("gauge", accent_role="accent", size=34))
        t1 = QLabel("Scafo & Motore 125cc 2T")
        t1.setObjectName("SectionTitle")
        h1.addWidget(t1)
        h1.addStretch()
        c1_l.addLayout(h1)

        body1 = QHBoxLayout()
        body1.setSpacing(16)
        g1 = QGridLayout()
        g1.setVerticalSpacing(10)
        g1.setHorizontalSpacing(12)

        self.spn_mass = QDoubleSpinBox()
        self.spn_mass.setRange(120.0, 320.0)
        self.spn_mass.setSuffix(" kg")
        self.spn_mass.setToolTip("Peso complessivo barca + pilota (default UIM F125 = 190 kg).")

        self.spn_gear = QDoubleSpinBox()
        self.spn_gear.setDecimals(4)
        self.spn_gear.setRange(1.0, 2.5)
        self.spn_gear.setSingleStep(0.01)
        self.spn_gear.setToolTip("Rapporto riduzione piede (default 14000/9000 = 1.5556:1).")

        self.spn_pwr_scale = QDoubleSpinBox()
        self.spn_pwr_scale.setDecimals(3)
        self.spn_pwr_scale.setRange(0.70, 1.40)
        self.spn_pwr_scale.setSingleStep(0.02)

        self.spn_rpm_lim = QSpinBox()
        self.spn_rpm_lim.setRange(12500, 16500)
        self.spn_rpm_lim.setSingleStep(100)
        self.spn_rpm_lim.setSuffix(" rpm")

        self.ed_eng_curve = QLineEdit()
        self.ed_eng_curve.setPlaceholderText("Curva 125cc 2T calibrata (~60 CV @ 14k)")

        for r, (lbl, w) in enumerate([
            ("Peso Barca + Pilota", self.spn_mass),
            ("Rapporto Piede", self.spn_gear),
            ("Scala Potenza", self.spn_pwr_scale),
            ("Limitatore RPM", self.spn_rpm_lim),
            ("Curva Custom", self.ed_eng_curve),
        ]):
            lb = QLabel(lbl)
            lb.setObjectName("MutedText")
            g1.addWidget(lb, r, 0)
            g1.addWidget(w, r, 1)

        body1.addLayout(g1, 1)

        # Live ArcGauge matching reference Thermostat/Lighting rings!
        gauge_col = QVBoxLayout()
        gauge_col.setAlignment(Qt.AlignCenter)
        self.gauge_cv = ArcGaugeWidget("Potenza", unit=" CV", min_val=35.0, max_val=80.0, variant="gradient", size=124, stroke=10.5)
        self.lbl_derived = QLabel("9000 rpm @ 14k")
        self.lbl_derived.setObjectName("MutedText")
        self.lbl_derived.setAlignment(Qt.AlignCenter)
        gauge_col.addWidget(self.gauge_cv, 0, Qt.AlignCenter)
        gauge_col.addWidget(self.lbl_derived)
        body1.addLayout(gauge_col)
        c1_l.addLayout(body1)
        grid.addWidget(c1, 0, 0)

        # Card 2: Hydraulic Lift & Water Surface
        c2 = FrostedGlassCard(radius=24, elevated=True)
        g2 = QGridLayout(c2)
        g2.setContentsMargins(24, 16, 24, 16)
        g2.setVerticalSpacing(10)
        g2.setHorizontalSpacing(16)

        h2 = QHBoxLayout()
        h2.setSpacing(10)
        h2.addWidget(IconBadge("water", accent_role="indigo", size=34))
        t2 = QLabel("Pedale Lift & Superficie Acqua")
        t2.setObjectName("SectionTitle")
        h2.addWidget(t2)
        h2.addStretch()
        g2.addLayout(h2, 0, 0, 1, 2)

        self.spn_imm = QDoubleSpinBox()
        self.spn_imm.setRange(30.0, 85.0)
        self.spn_imm.setSuffix(" %")

        self.chk_lift = GlassSwitch("Pedale Lift attivo in partenza / uscita boa")

        self.spn_lift_mm = QDoubleSpinBox()
        self.spn_lift_mm.setRange(0.0, 80.0)
        self.spn_lift_mm.setSuffix(" mm")

        self.spn_lift_rel = QDoubleSpinBox()
        self.spn_lift_rel.setRange(1.0, 25.0)
        self.spn_lift_rel.setSuffix(" cm/s")

        self.cmb_water = QComboBox()
        self.cmb_water.addItem("Acqua Liscia / Lago Calmo", "smooth")
        self.cmb_water.addItem("Acqua Mossa / Choppy", "choppy")

        self.spn_wave = QDoubleSpinBox()
        self.spn_wave.setRange(0.0, 0.50)
        self.spn_wave.setSingleStep(0.02)
        self.spn_wave.setSuffix(" m")

        self.spn_aer = QDoubleSpinBox()
        self.spn_aer.setRange(0.0, 0.35)
        self.spn_aer.setSingleStep(0.02)

        g2.addWidget(self._muted("Immersione Rettilineo"), 1, 0)
        g2.addWidget(self.spn_imm, 1, 1)
        g2.addWidget(self.chk_lift, 2, 0, 1, 2)
        g2.addWidget(self._muted("Corsa Lift Motore"), 3, 0)
        g2.addWidget(self.spn_lift_mm, 3, 1)
        g2.addWidget(self._muted("Velocità Rilascio"), 4, 0)
        g2.addWidget(self.spn_lift_rel, 4, 1)
        g2.addWidget(self._muted("Stato Acqua"), 5, 0)
        g2.addWidget(self.cmb_water, 5, 1)
        g2.addWidget(self._muted("Altezza Onda / Ventilaz."), 6, 0)
        w_row = QHBoxLayout()
        w_row.setSpacing(8)
        w_row.addWidget(self.spn_wave)
        w_row.addWidget(self.spn_aer)
        g2.addLayout(w_row, 6, 1)
        grid.addWidget(c2, 0, 1)

        # Card 3: Circuit
        c3 = FrostedGlassCard(radius=24, elevated=True)
        g3 = QGridLayout(c3)
        g3.setContentsMargins(24, 16, 24, 16)
        g3.setVerticalSpacing(10)
        g3.setHorizontalSpacing(16)

        h3 = QHBoxLayout()
        h3.setSpacing(10)
        h3.addWidget(IconBadge("chart", accent_role="cyan", size=34))
        t3 = QLabel("Circuito Gara UIM Hydro GP")
        t3.setObjectName("SectionTitle")
        h3.addWidget(t3)
        h3.addStretch()
        g3.addLayout(h3, 0, 0, 1, 2)

        self.cmb_track = QComboBox()
        self.cmb_track.addItem("Giro Riferimento Reale (1171.2 m — 2 boe SX 1.52g)", "reference")
        self.cmb_track.addItem("Circuito Ovale Personalizzato", "custom")

        self.spn_track_len = QDoubleSpinBox()
        self.spn_track_len.setRange(400.0, 3000.0)
        self.spn_track_len.setSuffix(" m")

        self.spn_buoy_r = QDoubleSpinBox()
        self.spn_buoy_r.setRange(15.0, 120.0)
        self.spn_buoy_r.setSuffix(" m")

        g3.addWidget(self._muted("Tipo Circuito"), 1, 0)
        g3.addWidget(self.cmb_track, 1, 1)
        g3.addWidget(self._muted("Lunghezza Giro Custom"), 2, 0)
        g3.addWidget(self.spn_track_len, 2, 1)
        g3.addWidget(self._muted("Raggio Boa Custom"), 3, 0)
        g3.addWidget(self.spn_buoy_r, 3, 1)
        grid.addWidget(c3, 1, 0)

        # Card 4: CFD Solver & Hardware
        c4 = FrostedGlassCard(radius=24, elevated=True)
        g4 = QGridLayout(c4)
        g4.setContentsMargins(24, 16, 24, 16)
        g4.setVerticalSpacing(10)
        g4.setHorizontalSpacing(16)

        h4 = QHBoxLayout()
        h4.setSpacing(10)
        h4.addWidget(IconBadge("cpu", accent_role="accent", size=34))
        t4 = QLabel("Solver CFD OpenFOAM v2412")
        t4.setObjectName("SectionTitle")
        h4.addWidget(t4)
        h4.addStretch()
        g4.addLayout(h4, 0, 0, 1, 2)

        self.seg_mode = PillSegmentedControl(
            [("Rapida", "bolt"), ("Completa CFD", "cpu")],
            pill_style="gradient",
            height=38,
        )

        self.cmb_mesh = QComboBox()
        self.cmb_mesh.addItem("Veloce / Bozza (~120k celle — rapida)", "bozza")
        self.cmb_mesh.addItem("Standard (~205k celle — validata)", "standard")
        self.cmb_mesh.addItem("Alta Def. / Fine (~420k celle — alta ris.)", "fine")

        phys_c = detect_physical_cpu_cores()
        def_c = detect_default_mpi_cores()
        max_c = max(1, os.cpu_count() or 2)
        self.spn_cores = QSpinBox()
        self.spn_cores.setRange(1, max_c)
        self.spn_cores.setToolTip(
            f"Consigliato: {def_c} core ({phys_c} core fisici rilevati su {max_c} thread — evita contesa SMT su MPI)."
        )

        self.chk_cache = GlassSwitch("Usa Cache CFD (evita ricalcoli identici)")

        g4.addWidget(self._muted("Modalità Default"), 1, 0)
        g4.addWidget(self.seg_mode, 1, 1)
        g4.addWidget(self._muted("Qualità Mesh OpenFOAM"), 2, 0)
        g4.addWidget(self.cmb_mesh, 2, 1)
        g4.addWidget(self._muted("Core CPU Paralleli (MPI)"), 3, 0)
        g4.addWidget(self.spn_cores, 3, 1)
        g4.addWidget(self.chk_cache, 4, 0, 1, 2)
        grid.addWidget(c4, 1, 1)

        lay.addLayout(grid)

        # Preset Pill Footer Card
        bar_card = FrostedGlassCard(radius=24, elevated=True)
        bl = QHBoxLayout(bar_card)
        bl.setContentsMargins(18, 12, 18, 12)
        bl.setSpacing(10)
        btn_save = GlassButton("Salva Preset JSON…")
        btn_save.clicked.connect(self._on_save_preset)
        btn_load = GlassButton("Carica Preset JSON…")
        btn_load.clicked.connect(self._on_load_preset)
        btn_reset = GlassButton("Ripristina Default F125")
        btn_reset.setObjectName("GhostBtn")
        btn_reset.clicked.connect(self._on_reset)
        bl.addWidget(btn_save)
        bl.addWidget(btn_load)
        bl.addWidget(btn_reset)
        bl.addStretch()
        lbl_sync = QLabel("● Sincronizzazione live con simulazione rapida")
        lbl_sync.setObjectName("MutedText")
        bl.addWidget(lbl_sync)
        lay.addWidget(bar_card)
        lay.addStretch()

        scroll.setWidget(content)
        outer.addWidget(scroll)

        for w in (
            self.spn_mass, self.spn_gear, self.spn_pwr_scale, self.spn_rpm_lim,
            self.spn_imm, self.spn_lift_mm, self.spn_lift_rel, self.spn_wave,
            self.spn_aer, self.spn_track_len, self.spn_buoy_r, self.spn_cores,
        ):
            w.valueChanged.connect(self._emit_config)
        self.ed_eng_curve.editingFinished.connect(self._emit_config)
        for c in (self.cmb_water, self.cmb_track, self.cmb_mesh):
            c.currentIndexChanged.connect(self._emit_config)
        self.seg_mode.currentChanged.connect(self._emit_config)
        self.chk_lift.toggled.connect(self._emit_config)
        self.chk_cache.toggled.connect(self._emit_config)

    @staticmethod
    def _muted(text: str) -> QLabel:
        lb = QLabel(text)
        lb.setObjectName("MutedText")
        return lb

    def _update_context_states(self):
        lift_on = self.chk_lift.isChecked()
        self.spn_lift_mm.setEnabled(lift_on)
        self.spn_lift_rel.setEnabled(lift_on)
        choppy = (self.cmb_water.currentData() == "choppy")
        self.spn_wave.setEnabled(choppy)
        self.spn_aer.setEnabled(choppy)
        custom = (self.cmb_track.currentData() == "custom")
        self.spn_track_len.setEnabled(custom)
        self.spn_buoy_r.setEnabled(custom)

        cv_peak = 56.5 * self.spn_pwr_scale.value()
        rpm_p = 14000.0 / max(0.5, self.spn_gear.value())
        self.gauge_cv.set_value(cv_peak, "{:.1f}", " CV", subtext="Picco Albero")
        self.lbl_derived.setText(f"{rpm_p:.0f} rpm elica @ 14k")

    def apply_config_to_widgets(self, cfg: dict):
        self.blockSignals(True)
        self.spn_mass.setValue(float(cfg.get("mass_kg", 190.0)))
        self.spn_gear.setValue(float(cfg.get("gear_ratio", 14000.0 / 9000.0)))
        self.spn_pwr_scale.setValue(float(cfg.get("engine_power_scale", 1.06)))
        self.spn_rpm_lim.setValue(int(cfg.get("rpm_limiter", 14800)))
        self.ed_eng_curve.setText(str(cfg.get("engine_curve_custom", "")))
        self.spn_imm.setValue(float(cfg.get("base_immersion_pct", 50.0)))
        self.chk_lift.setChecked(bool(cfg.get("lift_enabled", True)))
        self.spn_lift_mm.setValue(float(cfg.get("lift_travel_mm", 45.0)))
        self.spn_lift_rel.setValue(float(cfg.get("lift_release_rate_cm_s", 7.0)))
        self._set_combo(self.cmb_water, cfg.get("water_state", "smooth"))
        self.spn_wave.setValue(float(cfg.get("wave_height_m", 0.0)))
        self.spn_aer.setValue(float(cfg.get("choppy_aeration", 0.0)))
        self._set_combo(self.cmb_track, cfg.get("circuit_mode", "reference"))
        self.spn_track_len.setValue(float(cfg.get("custom_circuit_length_m", 1171.2)))
        self.spn_buoy_r.setValue(float(cfg.get("custom_buoy_radius_m", 45.0)))
        self.seg_mode.set_current_index(1 if cfg.get("sim_mode") == "completa" else 0, animate=False, emit_signal=False)
        self._set_combo(self.cmb_mesh, cfg.get("mesh_quality", "standard"))
        self.spn_cores.setValue(int(cfg.get("cpu_cores", detect_default_mpi_cores())))
        self.chk_cache.setChecked(bool(cfg.get("use_cfd_cache", True)))
        self.blockSignals(False)
        self._update_context_states()

    @staticmethod
    def _set_combo(cmb: QComboBox, data_val):
        idx = cmb.findData(data_val)
        if idx >= 0:
            cmb.setCurrentIndex(idx)

    def get_config(self) -> dict:
        return {
            "mass_kg": self.spn_mass.value(),
            "gear_ratio": self.spn_gear.value(),
            "engine_power_scale": self.spn_pwr_scale.value(),
            "rpm_limiter": self.spn_rpm_lim.value(),
            "engine_curve_custom": self.ed_eng_curve.text().strip(),
            "base_immersion_pct": self.spn_imm.value(),
            "lift_enabled": self.chk_lift.isChecked(),
            "lift_travel_mm": self.spn_lift_mm.value(),
            "lift_release_rate_cm_s": self.spn_lift_rel.value(),
            "water_state": self.cmb_water.currentData(),
            "wave_height_m": self.spn_wave.value(),
            "choppy_aeration": self.spn_aer.value(),
            "circuit_mode": self.cmb_track.currentData(),
            "custom_circuit_length_m": self.spn_track_len.value(),
            "custom_buoy_radius_m": self.spn_buoy_r.value(),
            "sim_mode": "completa" if self.seg_mode.current_index() == 1 else "rapida",
            "mesh_quality": self.cmb_mesh.currentData(),
            "cpu_cores": self.spn_cores.value(),
            "use_cfd_cache": self.chk_cache.isChecked(),
        }

    def _emit_config(self):
        self._update_context_states()
        self.config_changed.emit(self.get_config())

    def _on_save_preset(self):
        fp, _ = QFileDialog.getSaveFileName(self, "Salva Preset JSON", "preset_f125.json", "JSON (*.json)")
        if fp:
            save_preset_json(fp, self.get_config())
            GlassDialog.show_info(self, "Preset Salvato", f"Preset salvato correttamente in:\n{fp}")

    def _on_load_preset(self):
        fp, _ = QFileDialog.getOpenFileName(self, "Carica Preset JSON", "", "JSON (*.json)")
        if fp:
            try:
                cfg, mat = load_preset_json(fp)
                self.apply_config_to_widgets(cfg)
                self.preset_loaded.emit(cfg, mat)
            except Exception as e:
                GlassDialog.show_error(self, "Errore Preset", "Impossibile leggere il file preset JSON.", details=str(e))

    def _on_reset(self):
        cfg = copy.deepcopy(DEFAULT_SIM_CONFIG)
        cfg["cpu_cores"] = detect_default_mpi_cores()
        self.apply_config_to_widgets(cfg)
        self._emit_config()
