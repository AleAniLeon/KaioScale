"""
Fixed and default physical constants, standard 5-point CFD matrix,
and UIM Formula 125 Hydro GP reference validation targets.
"""
import numpy as np

# Fluid properties — Fresh lake water at 20 °C & Air at 20 °C
RHO_WATER = 998.2       # kg/m^3
NU_WATER = 1.004e-6     # m^2/s
RHO_AIR = 1.205         # kg/m^3
NU_AIR = 1.51e-5        # m^2/s
SIGMA_WA = 0.0728       # N/m

# Fixed boat / propulsion drivetrain parameters (defaults, user-editable where allowed)
DEFAULT_MASS_KG = 190.0            # Boat + pilot total mass (kg)
ADDED_MASS_SURGE_FRAC = 0.05       # +5% longitudinal added water mass
GEAR_RATIO = 14000.0 / 9000.0      # 1.555556:1 (fixed lower-unit bevel reduction)
ETA_GEAR = 0.96                    # Lower-unit gear mechanical efficiency
I_PROP_KGM2 = 0.014                # Reflected rotational inertia at prop shaft (kg*m^2)
ROTATION_SIGN = -1                 # -1 = Left-Hand (LH), boat advances +Z, omega < 0 around +Z

# Default lift & wave settings
DEFAULT_LIFT_ACTIVE = True
DEFAULT_LIFT_STROKE_MM = 45.0      # 4.5 cm downward travel (~77% submergence at full stroke)
DEFAULT_LIFT_RELEASE_RATE_CM_S = 7.0
DEFAULT_BASE_SUBMERGENCE_PCT = 50.0  # Waterline Y = 0 mm (hub centerline)
DEFAULT_WAVE_HEIGHT_M = 0.0        # 0.0 = flat lake, >0 = choppy aeration/ventilation

# Reference UIM Formula 125 rotary-valve 2-stroke engine crankshaft torque curve
ENG_RPM_PTS = np.array(
    [6000, 8500, 9500, 10500, 11500, 12500, 13200, 13700, 14000, 14300, 14650, 15000, 15600],
    dtype=float,
)
ENG_TQ_CRANK_BASE = np.array(
    [12.0, 18.0, 22.0, 26.8, 29.5, 30.6, 30.5, 30.1, 29.5, 28.1, 24.5, 19.5, 10.0],
    dtype=float,
)
DEFAULT_CALIBRATED_POWER_SCALE = 1.06      # ~59.92 CV peak at prop shaft (~62.4 CV crank)
DEFAULT_R_PLANING_BASE_N = 195.0
DEFAULT_GROUND_UNLOAD_FRAC = 0.407
DEFAULT_CDA_AERO_M2 = 0.2008
DEFAULT_K_TURN_FIN = 0.3939                # Turn-fin L/D ~ 2.54
DEFAULT_R_HUMP_N = 40.0

# Reference circuit metadata (UIM F125 oval benchmark, 1171.2 m, 2 left buoys)
REFERENCE_LAP_LENGTH_M = 1171.2
REFERENCE_LAP_TIME_S = 39.20
REFERENCE_MAX_LATG = 1.52

# Standard 5-point closed-hub OpenFOAM CFD matrix (A..E)
STANDARD_CFD_MATRIX = [
    {
        "id": "A_highJ",
        "code": "A",
        "name_it": "A) Velocità Max (Rettilineo)",
        "name_en": "A) Top Speed (Straight)",
        "speed_kmh": 128.0,
        "rpm_prop": 9000.0,
        "yaw_deg": 0.0,
        "submergence_pct": 50.0,
        "waterline_y_m": 0.000,
        "end_time_s": 0.00670,
        "enabled": True,
    },
    {
        "id": "B_midJ",
        "code": "B",
        "name_it": "B) Allungo Intermedio",
        "name_en": "B) Mid-Range Acceleration",
        "speed_kmh": 105.0,
        "rpm_prop": 8400.0,
        "yaw_deg": 0.0,
        "submergence_pct": 50.0,
        "waterline_y_m": 0.000,
        "end_time_s": 0.00500,
        "enabled": True,
    },
    {
        "id": "C_lowJ",
        "code": "C",
        "name_it": "C) Uscita Boa / Bassa Vel.",
        "name_en": "C) Buoy Exit / Low Speed",
        "speed_kmh": 80.0,
        "rpm_prop": 7500.0,
        "yaw_deg": 0.0,
        "submergence_pct": 50.0,
        "waterline_y_m": 0.000,
        "end_time_s": 0.00560,
        "enabled": True,
    },
    {
        "id": "D_turn",
        "code": "D",
        "name_it": "D) Curva SX Flusso Obliquo",
        "name_en": "D) Left Turn Oblique Flow",
        "speed_kmh": 93.0,
        "rpm_prop": 8330.0,
        "yaw_deg": 12.0,
        "submergence_pct": 55.0,
        "waterline_y_m": 0.008,
        "end_time_s": 0.00500,
        "enabled": True,
    },
    {
        "id": "E_lift45",
        "code": "E",
        "name_it": "E) Partenza Lift Giù (-4.5 cm)",
        "name_en": "E) Launch Lift Down (-4.5 cm)",
        "speed_kmh": 45.0,
        "rpm_prop": 6700.0,
        "yaw_deg": 0.0,
        "submergence_pct": 77.0,
        "waterline_y_m": 0.045,
        "end_time_s": 0.00630,
        "enabled": True,
    },
]

MESH_QUALITY_PRESETS = {
    "bozza": {
        "label_it": "Veloce / Bozza (~120k celle, rapida)",
        "label_en": "Fast / Draft (~120k cells, fast)",
        "block_nx": 24,
        "block_ny": 12,
        "block_nz": 32,
        "prop_level": (2, 3),
        "feature_level": 2,
        "ami_level": 2,
        "max_co": 2.0,
        "est_min_per_point": 6.0,
    },
    "standard": {
        "label_it": "Standard (~205k celle, validata)",
        "label_en": "Standard (~205k cells, validated)",
        "block_nx": 32,
        "block_ny": 16,
        "block_nz": 44,
        "prop_level": (3, 4),
        "feature_level": 3,
        "ami_level": 2,
        "max_co": 2.0,
        "est_min_per_point": 15.0,
    },
    "fine": {
        "label_it": "Alta Def. / Fine (~420k celle, alta definizione)",
        "label_en": "Fine (~420k cells, high resolution)",
        "block_nx": 40,
        "block_ny": 20,
        "block_nz": 56,
        "prop_level": (4, 5),
        "feature_level": 4,
        "ami_level": 2,
        "max_co": 1.5,
        "est_min_per_point": 32.0,
    },
}

# Exact validation targets from OpenFOAM v2412 & AiM calibration (used in self-tests & reference badges)
VALIDATION_TARGETS = {
    "opt_v2": {
        "label": "F125_OPT_V2",
        "A_Fz_N": 412.69, "A_Q_Nm": 45.81, "A_eta_pct": 33.98,
        "B_Fz_N": 784.60, "C_Fz_N": 1027.47, "D_Fz_N": 1712.32, "E_Fz_N": 2123.28, "E_Q_Nm": 92.69,
        "lap_s": 38.63, "vmax_kmh": 135.9, "t_0_120_lift_s": 13.24,
    },
    "usa": {
        "label": "USA.stp",
        "A_Fz_N": 279.44, "A_Q_Nm": 42.42, "A_eta_pct": 24.85,
        "B_Fz_N": 885.27, "C_Fz_N": 1053.65, "D_Fz_N": 1687.54, "E_Fz_N": 1988.61, "E_Q_Nm": 88.53,
        "lap_s": 39.20, "vmax_kmh": 131.2, "t_0_120_lift_s": 13.84,
    },
    "b004_2": {
        "label": "B-004-2",
        "A_Fz_N": -34.98, "A_Q_Nm": 32.70, "A_eta_pct": -4.04,
        "B_Fz_N": 496.69, "C_Fz_N": 823.32, "D_Fz_N": 1317.25, "E_Fz_N": 1794.67, "E_Q_Nm": 78.54,
        "lap_s": 39.70, "vmax_kmh": 124.5, "t_0_120_lift_s": 13.35,
    },
}

DEFAULT_SIM_CONFIG = {
    "language": "it",
    "mass_kg": DEFAULT_MASS_KG,
    "gear_ratio": round(GEAR_RATIO, 6),
    "rpm_limit_eng": 14800.0,
    "power_scale": DEFAULT_CALIBRATED_POWER_SCALE,
    "base_submergence_pct": DEFAULT_BASE_SUBMERGENCE_PCT,
    "lift_active": True,
    "lift_stroke_mm": DEFAULT_LIFT_STROKE_MM,
    "lift_release_cm_s": DEFAULT_LIFT_RELEASE_RATE_CM_S,
    "water_state": "flat",          # 'flat' or 'choppy'
    "wave_height_m": 0.0,
    "choppy_aeration": 0.0,         # 0..1 manual/wave-derived aeration factor
    "circuit_mode": "reference",    # 'reference' or 'custom'
    "custom_circuit_length_m": 1171.2,
    "custom_corner_radius_m": 45.0,
    "custom_num_buoys": 2,
    "cpu_cores": None,              # None -> auto-detect N-1
    "mesh_quality": "standard",
    "sim_mode": "rapida",           # 'rapida' or 'completa'
    "use_cfd_cache": True,
}
