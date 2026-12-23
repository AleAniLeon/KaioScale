"""
Surface-Piercing Propeller Performance Model:
  - Interpolates open-water/surface-piercing CFD points (KT, KQ, KFx, KFy, Q_pp)
  - Blends lift pedal submergence (50% nominal -> ~77-83% at -4.5 cm)
  - Models left-turn oblique flow (+yaw, elevated waterline)
  - Models wave/choppy ventilation aeration losses
  - Provides a Geometry-Based Surrogate Estimator ("estimate") for unseen STEP/STL propellers
"""
import math
import numpy as np

from src.core.constants import RHO_WATER


def disk_submerged_fraction(waterline_y_m: float, R_m: float, hub_r_m: float = 0.0145) -> float:
    """
    Exact geometric fraction of annular propeller swept disk below waterline_y_m.
    waterline_y_m = 0 -> 50% submerged (shaft centerline on waterline).
    waterline_y_m > 0 -> motor lowered via lift pedal -> >50% submerged.
    """
    R = max(0.03, float(R_m))
    wl = float(waterline_y_m)
    if wl <= -R:
        return 0.0
    if wl >= R:
        return 1.0

    def _circle_sub_area(rad: float, h: float) -> float:
        if h <= -rad:
            return 0.0
        if h >= rad:
            return math.pi * rad * rad
        theta = math.acos(max(-1.0, min(1.0, -h / rad)))
        return rad * rad * (theta - math.sin(theta) * math.cos(theta))

    a_outer = _circle_sub_area(R, wl)
    a_hub = _circle_sub_area(min(hub_r_m, 0.5 * R), wl)
    a_tot = math.pi * (R * R - min(hub_r_m, 0.5 * R) ** 2)
    return max(0.02, min(0.99, (a_outer - a_hub) / max(1e-8, a_tot)))


def estimate_point_from_geometry(metro: dict, pt: dict) -> dict:
    """
    Calibrated geometric surrogate model for unseen STEP/STL propellers without OpenFOAM CFD.
    Clearly marks source='estimate'. Uses D, EAR, Pitch_07 (entry/chord/exit), rake, and TE thickness.
    """
    D_m = max(0.10, float(metro.get("D_mm", 166.0)) * 1e-3)
    R_m = 0.5 * D_m
    hub_r_m = 0.5 * float(metro.get("hub_od_mm", 28.5)) * 1e-3
    ear = float(metro.get("EAR", 0.42))

    p_entry_in = float(metro.get("pitch_entry_07_in", metro.get("pitch_chord_07_in", 10.2)))
    p_chord_in = float(metro.get("pitch_chord_07_in", 10.2))
    p_exit_in = float(metro.get("pitch_exit_07_in", p_chord_in + 0.8))
    rake_deg = float(metro.get("te_rake_deg", 13.5))
    t_te_mm = float(metro.get("t_te_07_mm", 2.2))

    v_ms = float(pt["speed_kmh"]) / 3.6
    rpm_p = max(1000.0, float(pt["rpm_prop"]))
    n_rps = rpm_p / 60.0
    yaw_deg = float(pt.get("yaw_deg", 0.0))
    wl_m = float(pt.get("waterline_y_m", 0.0))

    J = v_ms / (n_rps * D_m)

    # Effective hydrodynamic pitch-to-diameter ratio calibrated across F125 cleavers
    p_hyd_in = 0.16 * p_entry_in + 0.62 * p_chord_in + 0.22 * p_exit_in
    p_hyd_m = p_hyd_in * 0.0254
    p_over_d = p_hyd_m / D_m
    p_entry_over_d = (p_entry_in * 0.0254) / D_m

    # Submergence ratio relative to baseline 50% (waterline_y = 0)
    f_sub = disk_submerged_fraction(wl_m, R_m, hub_r_m)
    sub_scale = (f_sub / 0.50) ** 0.78

    # Effective zero-thrust advance ratio at 50% submergence (surface-piercing slip + TE drag shift)
    ear_corr = 1.0 + 0.14 * (ear - 0.42)
    te_pen = max(0.0, (t_te_mm - 2.0) * 0.015)
    # High entry pitch (>10.3") adds leading-edge stall drag at 128 km/h (cf. USA P_entry=10.99")
    entry_mismatch = max(0.0, p_entry_in - 10.25) * 0.088
    J0 = 0.960 * p_over_d * ear_corr - te_pen - entry_mismatch + 0.03 * max(0.0, (wl_m / 0.045))

    # Surface-piercing KT(J) curve with smooth low-J ventilation saturation & high-J leading-edge negative incidence
    slope_kt = 0.150 * (0.82 + 0.40 * (ear / 0.42))
    j_le_stall = max(0.0, J - 0.96 * p_entry_over_d)
    kt_base = slope_kt * ((J0 - J) - 0.56 * (max(0.0, 0.96 - J) ** 1.6)) - 0.048 * j_le_stall

    # Yaw / left-turn oblique immersion augmentation (calibrated against Point D +12 deg / +8 mm)
    yaw_boost = 1.0 + 0.025 * abs(yaw_deg) * (0.85 + 0.35 * (ear / 0.42)) if abs(yaw_deg) > 0.5 else 1.0

    KT = kt_base * sub_scale * yaw_boost

    # Exact closed-hub F125 linear torque-loading law: KQ = KQ0(submergence, EAR, TE) + k_slope * max(-0.02, KT)
    kq0 = (0.0070 + 0.0026 * (t_te_mm / 2.2) + 0.0011 * (ear / 0.42)) * (0.28 + 0.72 * sub_scale)
    k_slope = 0.117 * p_over_d
    wedge_drag_kq = 0.0004 * max(0.0, (rake_deg - 12.0) / 5.0)
    KQ = (kq0 + k_slope * max(-0.02, KT) + wedge_drag_kq) * (1.0 + 0.020 * (abs(yaw_deg) / 12.0))
    KQ = max(0.009, KQ)

    # Forces & torque in SI
    rho = RHO_WATER
    Fz_N = KT * rho * (n_rps ** 2) * (D_m ** 4)
    Q_Nm = KQ * rho * (n_rps ** 2) * (D_m ** 5)

    # Secondary forces (rightward paddlewheel Fx, stern lift Fy < 0 pushes stern UP in LH aero frame)
    Fx_N = (0.62 * Fz_N + 190.0 * sub_scale) * (1.0 + 0.25 * abs(yaw_deg) / 12.0)
    Fy_N = -0.32 * Fz_N - 95.0 * sub_scale

    omega = 2.0 * math.pi * n_rps
    P_W = Q_Nm * omega
    P_CV = P_W / 735.49875
    eta_pct = (Fz_N * v_ms / max(1e-3, P_W)) * 100.0 if P_W > 1.0 else 0.0
    Q_pp_Nm = Q_Nm * (0.45 if wl_m < 0.015 else 0.16) * (1.0 + 0.3 * abs(yaw_deg - 6.0) / 12.0)

    return {
        "v_kmh": round(float(pt["speed_kmh"]), 2),
        "v_ms": round(v_ms, 4),
        "rpm_prop": round(rpm_p, 1),
        "rpm_eng": round(rpm_p * (14000.0 / 9000.0), 1),
        "yaw_deg": round(yaw_deg, 2),
        "waterline_y": round(wl_m, 4),
        "J": round(J, 4),
        "d_ref_m": round(D_m, 5),
        "Fz_N": round(Fz_N, 2),
        "Fx_N": round(Fx_N, 2),
        "Fy_N": round(Fy_N, 2),
        "Q_Nm": round(Q_Nm, 3),
        "Q_pp_Nm": round(Q_pp_Nm, 2),
        "P_CV": round(P_CV, 2),
        "eta_pct": round(eta_pct, 2),
        "KT": round(KT, 5),
        "KQ": round(KQ, 5),
        "KFx": round(Fx_N / (rho * (n_rps ** 2) * (D_m ** 4)), 5),
        "KFy": round(Fy_N / (rho * (n_rps ** 2) * (D_m ** 4)), 5),
        "source": "estimate",
        "cache_hit": "surrogate_estimate",
    }


class PropellerPhysicsModel:
    """
    Continuous surface-piercing propeller evaluator across speed, RPM, yaw angle,
    submergence (base % + lift pedal cm), and choppy-lake ventilation.
    """

    def __init__(
        self,
        label: str,
        D_m: float,
        points_by_id: dict[str, dict],
        data_source: str,
        metro: dict | None = None,
    ):
        self.label = str(label)
        self.D_m = float(D_m)
        self.points_by_id = dict(points_by_id)
        self.data_source = str(data_source)  # "cfd_real", "mixed", or "estimate"
        self.metro = dict(metro or {})

        # Separate straight-line 50% submergence points from lift & turn points
        straight_pts = []
        turn_pt = None
        lift_pt = None
        for pid, pval in self.points_by_id.items():
            yaw = abs(float(pval.get("yaw_deg", 0.0)))
            wl = float(pval.get("waterline_y", 0.0))
            if wl >= 0.025 or "lift" in pid.lower():
                lift_pt = pval
            elif yaw >= 5.0 or "turn" in pid.lower():
                turn_pt = pval
            else:
                straight_pts.append(pval)

        # Ensure at least 3 baseline straight-line J samples using surrogate fallback if sparse
        if len(straight_pts) < 2 and self.metro:
            for sp, rp in ((80.0, 7500.0), (105.0, 8400.0), (128.0, 9000.0)):
                straight_pts.append(
                    estimate_point_from_geometry(
                        self.metro,
                        {"speed_kmh": sp, "rpm_prop": rp, "yaw_deg": 0.0, "waterline_y_m": 0.0},
                    )
                )

        # Anchor D_m to exact d_ref_m of the CFD run so KT/KQ reconstruct Fz_N and Q_Nm exactly!
        d_refs = [float(p.get("d_ref_m", self.D_m)) for p in straight_pts if p.get("d_ref_m")]
        if d_refs:
            self.D_m = float(np.median(d_refs))

        straight_pts.sort(key=lambda x: float(x["J"]))
        self.J_arr = np.array([float(p["J"]) for p in straight_pts], dtype=np.float64)
        self.KT_arr = np.array([float(p["KT"]) for p in straight_pts], dtype=np.float64)
        self.KQ_arr = np.array([float(p["KQ"]) for p in straight_pts], dtype=np.float64)
        self.Qpp_ratio_arr = np.array(
            [float(p.get("Q_pp_Nm", p["Q_Nm"] * 0.45)) / max(1e-3, float(p["Q_Nm"])) for p in straight_pts],
            dtype=np.float64,
        )

        # Turn point boost ratios relative to interpolated straight-line KT/KQ at turn J
        if turn_pt is not None:
            j_t = float(turn_pt["J"])
            kt_s, kq_s = self._interp_straight(j_t)
            self.turn_kt_mult = max(0.85, min(2.2, float(turn_pt["KT"]) / max(1e-4, kt_s)))
            self.turn_kq_mult = max(0.85, min(2.0, float(turn_pt["KQ"]) / max(1e-4, kq_s)))
            self.turn_yaw_ref = max(4.0, abs(float(turn_pt.get("yaw_deg", 12.0))))
        else:
            self.turn_kt_mult = 1.48
            self.turn_kq_mult = 1.38
            self.turn_yaw_ref = 12.0

        # Lift point ratios (-4.5 cm down)
        self.lift_pt = lift_pt
        if lift_pt is not None:
            self.lift_j = float(lift_pt["J"])
            self.lift_kt = float(lift_pt["KT"])
            self.lift_kq = float(lift_pt["KQ"])
            self.lift_wl_ref = max(0.015, float(lift_pt.get("waterline_y", 0.045)))
        else:
            self.lift_j = 0.67
            self.lift_kt = float(self.KT_arr[0]) * 2.1
            self.lift_kq = float(self.KQ_arr[0]) * 1.9
            self.lift_wl_ref = 0.045

        # Pre-fit quadratic/linear high-J extension so Vmax extrapolation stays physically monotonic
        if len(self.J_arr) >= 2:
            self.high_j_kt_slope = (self.KT_arr[-1] - self.KT_arr[-2]) / max(1e-4, self.J_arr[-1] - self.J_arr[-2])
            self.high_j_kq_slope = (self.KQ_arr[-1] - self.KQ_arr[-2]) / max(1e-4, self.J_arr[-1] - self.J_arr[-2])
            self.low_j_kt_slope = (self.KT_arr[1] - self.KT_arr[0]) / max(1e-4, self.J_arr[1] - self.J_arr[0])
            self.low_j_kq_slope = (self.KQ_arr[1] - self.KQ_arr[0]) / max(1e-4, self.J_arr[1] - self.J_arr[0])
        else:
            self.high_j_kt_slope = -0.22
            self.high_j_kq_slope = -0.025
            self.low_j_kt_slope = -0.20
            self.low_j_kq_slope = -0.025

    @classmethod
    def from_prop_and_results(
        cls,
        prop_data: dict,
        cfd_results_by_id: dict[str, dict] | None,
        matrix_points: list[dict],
    ) -> "PropellerPhysicsModel":
        """
        Build model combining real OpenFOAM results (if present) and geometric surrogate
        estimates for any missing points, tracking exact provenance ("cfd_real", "mixed", "estimate").
        """
        metro = prop_data.get("metrology", {})
        D_m = float(metro.get("D_mm", 166.0)) * 1e-3
        cfd_map = dict(cfd_results_by_id or {})

        combined = {}
        n_cfd = 0
        n_est = 0
        for pt in matrix_points:
            if not pt.get("enabled", True):
                continue
            pid = pt["id"]
            if pid in cfd_map and cfd_map[pid] is not None:
                entry = dict(cfd_map[pid])
                entry.setdefault("source", "cfd_real")
                combined[pid] = entry
                if entry["source"] == "cfd_real":
                    n_cfd += 1
                else:
                    n_est += 1
            else:
                est = estimate_point_from_geometry(metro, pt)
                combined[pid] = est
                n_est += 1

        if n_cfd > 0 and n_est == 0:
            src = "cfd_real"
        elif n_cfd > 0:
            src = "mixed"
        else:
            src = "estimate"

        return cls(
            label=prop_data.get("name", "Propeller"),
            D_m=D_m,
            points_by_id=combined,
            data_source=src,
            metro=metro,
        )

    def _interp_straight(self, J: float) -> tuple[float, float]:
        j_val = float(J)
        if j_val <= self.J_arr[0]:
            dj = j_val - self.J_arr[0]
            kt = self.KT_arr[0] + self.low_j_kt_slope * dj * 0.65
            kq = self.KQ_arr[0] + self.low_j_kq_slope * dj * 0.65
        elif j_val >= self.J_arr[-1]:
            dj = j_val - self.J_arr[-1]
            kt = self.KT_arr[-1] + self.high_j_kt_slope * dj
            kq = self.KQ_arr[-1] + self.high_j_kq_slope * dj
        else:
            kt = float(np.interp(j_val, self.J_arr, self.KT_arr))
            kq = float(np.interp(j_val, self.J_arr, self.KQ_arr))
        return float(kt), max(0.0035, float(kq))

    def evaluate(
        self,
        v_ms: float,
        rpm_prop: float,
        lat_g: float = 0.0,
        base_submergence_pct: float = 50.0,
        lift_down_cm: float = 0.0,
        choppy_aeration: float = 0.0,
        launch_blend: bool = False,
    ) -> dict:
        """
        Evaluate thrust Fz (N), shaft torque Q (Nm), efficiency (%), and advance ratio J.
        """
        v = max(0.0, float(v_ms))
        n_rps = max(5.0, float(rpm_prop) / 60.0)
        D = self.D_m
        R = 0.5 * D
        J = v / (n_rps * D)

        kt_50, kq_50 = self._interp_straight(J)

        # Base submergence scaling around nominal 50% (waterline_y = 0)
        base_sub_frac = max(0.25, min(0.85, float(base_submergence_pct) / 100.0))
        base_scale = (base_sub_frac / 0.50) ** 0.72
        kt_base = kt_50 * base_scale
        kq_base = kq_50 * (0.35 + 0.65 * base_scale)

        # Lift pedal / jackplate drop blending towards real OpenFOAM lift45 point
        lift_m = max(0.0, float(lift_down_cm) * 0.01)
        if lift_m > 1e-4 or launch_blend:
            f_sub_lift = disk_submerged_fraction(lift_m, R)
            alpha_l = min(1.30, lift_m / max(0.020, self.lift_wl_ref))
            if self.lift_pt is not None:
                kt_at_lift = max(kt_base, self.lift_kt * (0.95 if J < 0.70 else max(0.35, 1.0 - 0.65 * max(0.0, J - self.lift_j))))
                kq_at_lift = max(kq_base, self.lift_kq * (0.95 if J < 0.70 else max(0.38, 1.0 - 0.55 * max(0.0, J - self.lift_j))))
            else:
                gain = (f_sub_lift / 0.50) ** 0.78
                kt_at_lift = kt_base * gain
                kq_at_lift = kq_base * (0.25 + 0.75 * gain)

            KT = kt_base * (1.0 - min(1.0, alpha_l)) + kt_at_lift * alpha_l
            KQ = kq_base * (1.0 - min(1.0, alpha_l)) + kq_at_lift * alpha_l

            # Real launch ventilation/cavitation physics for standing starts (J < 1.15):
            # - With lift down (~77% submerged): partial exhaust/vapor ventilation relieves torque from
            #   solid-water interFoam (Q~85-93 Nm -> ~43-47 Nm at 10,400 eng rpm), while deep blade
            #   bite maintains ~58% of CFD thrust, giving crisp acceleration over the planing hump.
            # - Without lift (~50% height at standstill): free-surface air ingestion causes severe blade
            #   blowout below planing (J < 0.85), spinning high RPM with poor low-speed thrust bite!
            if launch_blend and J < 0.96:
                u_j = min(1.0, max(0.0, (J - 0.08) / 0.88))
                if lift_m >= 0.008:
                    # Submerged ventilated launch calibrated to AiM 0-40-65-120 km/h hole-shot:
                    # Completes aeration-to-planing transition by J ~ 0.96 (~70 km/h lift retraction).
                    k_vent_t = 0.190 + 0.810 * (u_j ** 1.48)
                    k_vent_q = 0.145 + 0.855 * (u_j ** 1.56)
                    KT *= k_vent_t
                    KQ *= k_vent_q
                else:
                    # Fixed 50% height blowout at low speed (J < 0.92) -> engine spins high with low bite
                    blowout = 0.28 + 0.72 * (min(1.0, J / 0.92) ** 1.75)
                    KT *= blowout * (0.42 + 0.58 * u_j)
                    KQ *= (0.36 + 0.64 * blowout) * (0.55 + 0.45 * u_j)
        else:
            KT, KQ = kt_base, kq_base

        # Oblique flow / left turn immersion & loading (smoothly scaled by |lat_g| -> ~12 deg at 1.45 g)
        if abs(lat_g) > 0.05:
            equiv_yaw = min(14.0, abs(float(lat_g)) * (12.0 / 1.45))
            w_t = min(1.15, equiv_yaw / self.turn_yaw_ref)
            KT *= (1.0 + w_t * (self.turn_kt_mult - 1.0))
            KQ *= (1.0 + w_t * (self.turn_kq_mult - 1.0))

        # Choppy water intermittent blade ventilation (affects mean thrust/torque)
        if choppy_aeration > 0.0:
            aer = min(0.35, float(choppy_aeration))
            KT *= (1.0 - 0.85 * aer)
            KQ *= (1.0 - 0.55 * aer)

        dyn = RHO_WATER * (n_rps ** 2) * (D ** 4)
        Fz_N = KT * dyn
        Q_Nm = max(0.5, KQ * dyn * D)
        omega = 2.0 * math.pi * n_rps
        P_W = Q_Nm * omega
        eta_pct = (Fz_N * v / P_W) * 100.0 if P_W > 1.0 else 0.0

        return {
            "J": J,
            "KT": KT,
            "KQ": KQ,
            "Fz_N": Fz_N,
            "Q_Nm": Q_Nm,
            "eta_pct": eta_pct,
        }
