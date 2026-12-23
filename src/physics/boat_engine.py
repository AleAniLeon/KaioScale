"""
UIM Formula 125 Hydro GP Engine (125cc 2-stroke + 14:9 lower unit) and
Tunnel Hull Hydrodynamic/Aerodynamic Resistance Models.

Calibrated against reference UIM F125 race telemetry and OpenFOAM v2412
closed-hub multi-point propeller curves.
"""
import math
import numpy as np

from src.core.constants import (
    RHO_WATER,
    RHO_AIR,
    DEFAULT_MASS_KG,
    ADDED_MASS_SURGE_FRAC,
    GEAR_RATIO,
    ETA_GEAR,
    I_PROP_KGM2,
    ENG_RPM_PTS,
    ENG_TQ_CRANK_BASE,
    DEFAULT_CALIBRATED_POWER_SCALE,
    DEFAULT_R_PLANING_BASE_N,
    DEFAULT_GROUND_UNLOAD_FRAC,
    DEFAULT_CDA_AERO_M2,
    DEFAULT_K_TURN_FIN,
    DEFAULT_R_HUMP_N,
)


class Engine125Model:
    """
    125cc 2-stroke racing outboard torque/power model with over-rev falloff
    beyond ~14,350 RPM and lower-unit gear reduction (default 14000/9000 = 1.5556:1).
    """

    def __init__(
        self,
        rpm_pts: np.ndarray | list[float] | None = None,
        tq_crank_pts: np.ndarray | list[float] | None = None,
        power_scale: float = DEFAULT_CALIBRATED_POWER_SCALE,
        gear_ratio: float = GEAR_RATIO,
        eta_gear: float = ETA_GEAR,
        rpm_limit_eng: float = 14800.0,
    ):
        self.rpm_pts = np.asarray(rpm_pts if rpm_pts is not None else ENG_RPM_PTS, dtype=np.float64)
        self.tq_crank_pts = np.asarray(
            tq_crank_pts if tq_crank_pts is not None else ENG_TQ_CRANK_BASE, dtype=np.float64
        )
        self.power_scale = float(power_scale)
        self.gear_ratio = float(gear_ratio)
        self.eta_gear = float(eta_gear)
        self.rpm_limit_eng = float(rpm_limit_eng)

        # Peak calibrated shaft power in CV (1 CV = 735.49875 W)
        omega_crank = self.rpm_pts * math.pi / 30.0
        p_shaft_kw = self.tq_crank_pts * self.power_scale * self.eta_gear * omega_crank / 1000.0
        self.peak_shaft_cv = float(np.max(p_shaft_kw) / 0.73549875)
        self.peak_rpm_eng = float(self.rpm_pts[int(np.argmax(p_shaft_kw))])

    def crank_torque_nm(self, rpm_eng: float) -> float:
        r = float(rpm_eng)
        if r <= self.rpm_pts[0]:
            tq = float(self.tq_crank_pts[0]) * max(0.35, r / self.rpm_pts[0])
        elif r >= self.rpm_pts[-1]:
            slope = max(0.0, (self.tq_crank_pts[-1] - (r - self.rpm_pts[-1]) * 0.018))
            tq = slope
        else:
            tq = float(np.interp(r, self.rpm_pts, self.tq_crank_pts))
        tq *= self.power_scale
        # Soft electronic ignition retard/limiter above configured limit
        if r > self.rpm_limit_eng:
            excess = r - self.rpm_limit_eng
            tq *= max(0.05, 1.0 - excess / 450.0)
        return max(0.0, tq)

    def prop_torque_avail_nm(self, rpm_prop: float) -> float:
        rpm_eng = float(rpm_prop) * self.gear_ratio
        return self.crank_torque_nm(rpm_eng) * self.gear_ratio * self.eta_gear

    def shaft_power_cv(self, rpm_prop: float) -> float:
        q_p = self.prop_torque_avail_nm(rpm_prop)
        omega_p = float(rpm_prop) * math.pi / 30.0
        return (q_p * omega_p) / 735.49875


def lower_unit_lift_drag(v_ms: float, lift_down_cm: float) -> float:
    """
    Extra hydrodynamic parasitic drag of the vertical gearcase/skeg strut when lowered
    below planing height (in N).
    """
    if lift_down_cm <= 0.02 or v_ms <= 0.1:
        return 0.0
    # Frontal projected strut area: width ~0.017 m * immersion drop (lift_down_cm * 0.01 m)
    # Cd_strut ~ 0.165 (streamlined racing bullet/skeg)
    h_m = float(lift_down_cm) * 0.01
    area_m2 = 0.017 * h_m
    cd_strut = 0.165
    return 0.5 * RHO_WATER * (v_ms ** 2) * area_m2 * cd_strut


class F125HullModel:
    """
    Hydroplane tunnel-hull + aerodynamic drag + turn-fin induced cornering drag.
    Reference calibration weights: 190 kg (boat + driver).
    """

    def __init__(
        self,
        mass_kg: float = DEFAULT_MASS_KG,
        r_planing_base_N: float = DEFAULT_R_PLANING_BASE_N,
        ground_unload_frac: float = DEFAULT_GROUND_UNLOAD_FRAC,
        cda_aero_m2: float = DEFAULT_CDA_AERO_M2,
        k_turn_fin: float = DEFAULT_K_TURN_FIN,
        r_hump_N: float = DEFAULT_R_HUMP_N,
        water_state: str = "flat",
        wave_height_m: float = 0.0,
    ):
        self.mass_kg = float(mass_kg)
        self.m_eff = self.mass_kg * (1.0 + ADDED_MASS_SURGE_FRAC)
        self.r_planing_base_N = float(r_planing_base_N)
        self.ground_unload_frac = float(ground_unload_frac)
        self.cda_aero_m2 = float(cda_aero_m2)
        self.k_turn_fin = float(k_turn_fin)
        self.r_hump_N = float(r_hump_N)
        self.water_state = str(water_state)
        self.wave_height_m = float(wave_height_m)

    def drag_straight_N(self, v_ms: float, launch_mode: bool = False) -> float:
        """
        Total straight-line hull + aero resistance in N at speed v_ms.
        Wait/speed calibration:
          - At 80 km/h (22.22 m/s): ~243.9 N
          - At 128 km/h (35.56 m/s): ~278.8 N
        """
        v = max(0.0, float(v_ms))
        mass_scale = (self.mass_kg / DEFAULT_MASS_KG) ** 0.72

        # Aerodynamic pressure drag
        r_aero = 0.5 * RHO_AIR * (v ** 2) * self.cda_aero_m2

        # Ground-effect tunnel aerodynamic lift reduces hydro wetted sponson load
        v_ref = 35.5556  # 128 km/h calibration reference
        unload_factor = max(0.28, 1.0 - self.ground_unload_frac * ((v / v_ref) ** 2))
        r_hydro = self.r_planing_base_N * mass_scale * unload_factor

        # Planing transition factor (smoothly rises from displacement at v=0 to planing)
        if launch_mode:
            v_kmh = v * 3.6
            if v_kmh < 10.0:
                w_disp = 0.22 + 0.78 * (v_kmh / 10.0)
                r_plan = r_hydro * w_disp
            else:
                r_plan = r_hydro
            # Hump wave-making resistance peak around 32-44 km/h
            hump_bell = math.exp(-0.5 * ((v_kmh - 36.0) / 16.5) ** 2)
            r_hump = self.r_hump_N * 5.6 * mass_scale * hump_bell
            r_resid = 16.0 * math.exp(-((v - 22.2222) / 16.0) ** 2) if v > 15.0 else 0.0
            r_cal = 3.2 * ((v / v_ref) ** 1.4)
            r_tot = r_aero + r_plan + r_hump + r_resid + r_cal
        else:
            # Racing lap mode (boat already on plane above ~65 km/h)
            r_hump = self.r_hump_N * mass_scale * math.exp(-0.5 * ((v - 18.0) / 8.5) ** 2)
            r_cal = 2.8 * ((v / v_ref) ** 1.4)
            r_tot = r_aero + r_hydro + r_hump + r_cal

        # Choppy / rough lake slamming & spray drag
        if self.water_state == "choppy" and self.wave_height_m > 0.0:
            r_wave = 1.65 * self.mass_kg * min(0.50, self.wave_height_m) * (v / 28.0)
            r_tot += r_wave

        return max(0.0, r_tot)

    def drag_turn_N(self, v_ms: float, lat_g: float) -> float:
        """Additional turn-fin lateral lift / induced drag during cornering."""
        if abs(lat_g) < 0.05 or v_ms < 2.0:
            return 0.0
        # Lateral force = mass * 9.81 * |lat_g| -> induced drag via k_turn_fin (= 1 / L/D ~ 0.3939)
        f_lat = self.mass_kg * 9.81 * abs(float(lat_g))
        return self.k_turn_fin * f_lat * (0.45 if v_ms > 20.0 else 0.35)

    def total_drag_N(
        self,
        v_ms: float,
        lat_g: float = 0.0,
        lift_down_cm: float = 0.0,
        launch_mode: bool = False,
    ) -> float:
        return (
            self.drag_straight_N(v_ms, launch_mode=launch_mode)
            + self.drag_turn_N(v_ms, lat_g)
            + lower_unit_lift_drag(v_ms, lift_down_cm)
        )
