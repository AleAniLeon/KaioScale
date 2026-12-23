"""
Standalone Parametric Cleaver Propeller Generator (OpenCascade OCP B-Rep + Waterproof Direct Mesh Fallback).
Uses the exact F125_OPT_V2 mathematical parameterization from build_optimized_prop_fusion.py,
requiring ZERO Fusion 360 or Solid Edge installation!
Exports real CAD .step + binary .stl cleanly on any clean Windows 10/11 PC.
"""
import os
import math
import numpy as np

from .hub_closer import write_binary_stl_mm

DEFAULT_OPT_PARAMS = {
    "PROP_NAME": "F125_OPT_CUSTOM",
    "HUB_OD_MM": 28.0,
    "HUB_BORE_MM": 15.3,
    "HUB_LEN_MM": 45.0,
    "HUB_AFT_CONE_H_MM": 4.2,
    "HUB_AFT_CONE_DEG": 35.0,
    "DIAMETER_MM": 168.0,
    "NUM_BLADES": 3,
    "ROTATION_SIGN": -1,
    "PITCH_ENTRY_07_MM": 246.0,
    "PITCH_PROG_MM": 36.0,
    "PITCH_CUP_MM": 28.0,
    "TIP_UNLOAD_PCT": 5.5,
    "RAKE_DEG": 14.5,
    "PROG_RAKE_TIP_MM": 1.2,
    "MAX_CHORD_MM": 64.0,
    "TE_THICK_ROOT_MM": 4.5,
    "TE_THICK_07_MM": 2.10,
    "TE_THICK_TIP_MM": 0.85,
    "LE_THICK_07_MM": 0.42,
}


def compute_parametric_blade_sections(params: dict | None = None, n_pts_side: int = 21) -> tuple[dict, list]:
    """Exact cylindrical pressure-face & suction-face airfoil sections from F125_OPT_V2."""
    cfg = dict(DEFAULT_OPT_PARAMS)
    if params:
        cfg.update(params)

    R = float(cfg["DIAMETER_MM"]) / 2.0
    r_hub = float(cfg["HUB_OD_MM"]) / 2.0
    hub_len = float(cfg["HUB_LEN_MM"])
    rot_sign = int(cfg["ROTATION_SIGN"])
    rake_rad = math.radians(float(cfg["RAKE_DEG"]))

    r_fracs = [0.137, 0.21, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.88, 0.94, 0.975, 0.998]

    def chord_dist(r_R):
        if r_R <= 0.54:
            t = max(0.0, min(1.0, (r_R - 0.137) / (0.54 - 0.137)))
            shape = 0.66 + 0.34 * (math.sin(0.5 * math.pi * t) ** 0.88)
        else:
            t = max(0.0, min(1.0, (r_R - 0.54) / (0.998 - 0.54)))
            shape = 0.065 + 0.935 * ((1.0 - t ** 1.78) ** 0.82)
        return float(cfg["MAX_CHORD_MM"]) * shape

    def radial_pitch_factor(r_R):
        unload = float(cfg["TIP_UNLOAD_PCT"]) / 100.0
        if r_R < 0.55:
            t = max(0.0, (r_R - 0.137) / (0.55 - 0.137))
            return 0.955 + 0.045 * math.sin(0.5 * math.pi * t)
        elif r_R <= 0.78:
            return 1.000 + 0.005 * math.sin(math.pi * (r_R - 0.55) / 0.23)
        else:
            t = (r_R - 0.78) / (0.992 - 0.78)
            return 1.000 - unload * (t ** 1.6)

    def te_thick(r_R):
        t_root = float(cfg["TE_THICK_ROOT_MM"])
        t_07 = float(cfg["TE_THICK_07_MM"])
        t_tip = float(cfg["TE_THICK_TIP_MM"])
        if r_R <= 0.70:
            u = max(-0.2, min(1.0, (r_R - 0.21) / (0.70 - 0.21)))
            return t_root + (t_07 - t_root) * (max(0.0, u) ** 0.82) if u >= 0 else t_root + (t_root - t_07) * 0.25 * (-u)
        u = max(0.0, min(1.0, (r_R - 0.70) / (0.992 - 0.70)))
        return t_07 + (t_tip - t_07) * (u ** 0.95)

    def te_z(r_mm, r_R):
        z0 = -3.2 - (r_mm - r_hub) * math.tan(rake_rad)
        if r_R > 0.55:
            u = (r_R - 0.55) / (0.992 - 0.55)
            z0 -= float(cfg["PROG_RAKE_TIP_MM"]) * (u ** 2.0)
        return z0

    theta_te_base = math.radians(30.0)
    sections = []
    for r_R in r_fracs:
        r_mm = r_R * R
        c_mm = chord_dist(r_R)
        pf = radial_pitch_factor(r_R)
        P_le = float(cfg["PITCH_ENTRY_07_MM"]) * pf
        dP_prog = float(cfg["PITCH_PROG_MM"]) * pf
        cup_radial = 1.0
        if r_R < 0.30:
            cup_radial = 0.45 + 0.55 * max(0.0, (r_R - 0.137) / (0.30 - 0.137))
        elif r_R > 0.92:
            cup_radial = 1.0 - 0.35 * ((r_R - 0.92) / 0.08)
        dP_cup = float(cfg["PITCH_CUP_MM"]) * pf * cup_radial

        xis = [i / (n_pts_side - 1) for i in range(n_pts_side)]
        s_pf, z_pf, betas = [0.0], [0.0], []
        for i, xi in enumerate(xis):
            cup_term = ((xi - 0.72) / 0.28) ** 2.0 if xi > 0.72 else 0.0
            P_loc = P_le + dP_prog * (xi ** 1.6) + dP_cup * cup_term
            b_loc = math.atan2(P_loc, 2.0 * math.pi * r_mm)
            betas.append(b_loc)
            if i > 0:
                d_arc = c_mm / (n_pts_side - 1)
                b_mid = 0.5 * (betas[i - 1] + b_loc)
                s_pf.append(s_pf[-1] + (-rot_sign) * d_arc * math.cos(b_mid))
                z_pf.append(z_pf[-1] - d_arc * math.sin(b_mid))

        z_te = te_z(r_mm, r_R)
        s_shift, z_shift = s_pf[-1], z_pf[-1] - z_te
        s_pf = [v - s_shift for v in s_pf]
        z_pf = [v - z_shift for v in z_pf]

        if z_pf[0] > hub_len - 4.5 and r_R < 0.35:
            excess = z_pf[0] - (hub_len - 4.5)
            ratio = max(0.70, (z_pf[0] - z_te - excess) / max(z_pf[0] - z_te, 1.0))
            s_pf = [v * ratio for v in s_pf]
            z_pf = [z_te + (v - z_te) * ratio for v in z_pf]

        t_te = te_thick(r_R)
        t_le = float(cfg["LE_THICK_07_MM"]) * (1.35 - 0.50 * r_R)
        s_sf, z_sf = [], []
        for i, xi in enumerate(xis):
            b_loc = betas[i]
            ns = (-rot_sign) * math.sin(b_loc)
            nz = math.cos(b_loc)
            t_loc = 0.0 if i == 0 else t_le + (t_te - t_le) * (xi ** 0.72) + 0.12 * t_te * math.sin(math.pi * xi)
            s_sf.append(s_pf[i] + t_loc * ns)
            z_sf.append(z_pf[i] + t_loc * nz)

        def to_xyz(sv, zv):
            th = theta_te_base + sv / r_mm
            return np.array([r_mm * math.cos(th), r_mm * math.sin(th), zv], dtype=np.float64)

        pf_pts = np.array([to_xyz(s_pf[i], z_pf[i]) for i in range(n_pts_side)])
        sf_pts = np.array([to_xyz(s_sf[i], z_sf[i]) for i in range(n_pts_side)])
        sections.append({"r_R": r_R, "r_mm": r_mm, "pf": pf_pts, "sf": sf_pts})
    return cfg, sections


def _build_direct_watertight_tris(cfg: dict, sections: list) -> np.ndarray:
    """Build watertight triangle soup directly from cylindrical airfoil section grid + patterned hub."""
    n_blades = int(cfg["NUM_BLADES"])
    n_sec = len(sections)
    n_pts = len(sections[0]["pf"])
    tris = []

    def add_quad(p00, p01, p11, p10):
        tris.append([p00, p01, p11])
        tris.append([p00, p11, p10])

    # Build 1 closed blade mesh
    blade_tris_local = []
    # 1. Pressure face (pf) and Suction face (sf) quads
    for i in range(n_sec - 1):
        pf0, pf1 = sections[i]["pf"], sections[i + 1]["pf"]
        sf0, sf1 = sections[i]["sf"], sections[i + 1]["sf"]
        for j in range(n_pts - 1):
            # Pressure face normal pointing -Z
            blade_tris_local.append([pf0[j], pf1[j], pf1[j + 1]])
            blade_tris_local.append([pf0[j], pf1[j + 1], pf0[j + 1]])
            # Suction face normal pointing +Z
            blade_tris_local.append([sf0[j], sf1[j + 1], sf1[j]])
            blade_tris_local.append([sf0[j], sf0[j + 1], sf1[j + 1]])
        # Trailing edge flat cap quad
        blade_tris_local.append([pf0[-1], pf1[-1], sf1[-1]])
        blade_tris_local.append([pf0[-1], sf1[-1], sf0[-1]])

    # Root & Tip caps
    for sec, flip in ((sections[0], True), (sections[-1], False)):
        pf, sf = sec["pf"], sec["sf"]
        for j in range(1, n_pts - 1):
            if flip:
                blade_tris_local.append([pf[0], pf[j], pf[j + 1]])
                blade_tris_local.append([pf[0], pf[j + 1], sf[j + 1]])
                blade_tris_local.append([pf[0], sf[j + 1], sf[j]])
            else:
                blade_tris_local.append([pf[0], pf[j + 1], pf[j]])
                blade_tris_local.append([pf[0], sf[j + 1], pf[j + 1]])
                blade_tris_local.append([pf[0], sf[j], sf[j + 1]])
        if flip:
            blade_tris_local.append([pf[0], pf[-1], sf[-1]])
        else:
            blade_tris_local.append([pf[0], sf[-1], pf[-1]])

    blade_arr = np.array(blade_tris_local, dtype=np.float64)
    for b in range(n_blades):
        ang = 2.0 * math.pi * b / n_blades
        ca, sa = math.cos(ang), math.sin(ang)
        Rmat = np.array([[ca, sa, 0.0], [-sa, ca, 0.0], [0.0, 0.0, 1.0]])
        rot_blade = blade_arr @ Rmat
        tris.append(rot_blade)

    # Hub solid cylinder / annulus with optional central bore
    r_od = float(cfg["HUB_OD_MM"]) / 2.0
    r_in = max(0.0, float(cfg["HUB_BORE_MM"]) / 2.0)
    z0, z1 = 0.0, float(cfg["HUB_LEN_MM"])
    n_seg = 64
    hub_tris = []
    for k in range(n_seg):
        a0 = 2.0 * math.pi * k / n_seg
        a1 = 2.0 * math.pi * (k + 1) / n_seg
        c0, s0 = math.cos(a0), math.sin(a0)
        c1, s1 = math.cos(a1), math.sin(a1)
        po0_a, po1_a = [r_od * c0, r_od * s0, z0], [r_od * c1, r_od * s1, z0]
        po0_f, po1_f = [r_od * c0, r_od * s0, z1], [r_od * c1, r_od * s1, z1]
        # Outer cyl
        hub_tris.append([po0_a, po0_f, po1_f])
        hub_tris.append([po0_a, po1_f, po1_a])
        if r_in > 0.5:
            pi0_a, pi1_a = [r_in * c0, r_in * s0, z0], [r_in * c1, r_in * s1, z0]
            pi0_f, pi1_f = [r_in * c0, r_in * s0, z1], [r_in * c1, r_in * s1, z1]
            # Inner bore cyl
            hub_tris.append([pi0_a, pi1_f, pi0_f])
            hub_tris.append([pi0_a, pi1_a, pi1_f])
            # Aft annular ring (z=z0, -Z normal)
            hub_tris.append([pi0_a, po1_a, po0_a])
            hub_tris.append([pi0_a, pi1_a, po1_a])
            # Fwd annular ring (z=z1, +Z normal)
            hub_tris.append([pi0_f, po0_f, po1_f])
            hub_tris.append([pi0_f, po1_f, pi1_f])
        else:
            hub_tris.append([[0.0, 0.0, z0], po1_a, po0_a])
            hub_tris.append([[0.0, 0.0, z1], po0_f, po1_f])

    tris.append(np.array(hub_tris, dtype=np.float64))
    return np.concatenate(tris, axis=0)


def generate_parametric_propeller(params: dict, out_dir: str, basename: str = "F125_OPT_CUSTOM") -> dict:
    """
    Generate both STEP (via OpenCascade B-Rep if sewing succeeds) and high-res binary STL
    for a parametric F125 surface-piercing cleaver propeller, without needing Fusion 360.
    """
    cfg, sections = compute_parametric_blade_sections(params)
    os.makedirs(out_dir, exist_ok=True)
    stl_path = os.path.join(out_dir, f"{basename}.stl")
    step_path = os.path.join(out_dir, f"{basename}.step")

    tris_mm = _build_direct_watertight_tris(cfg, sections)
    write_binary_stl_mm(tris_mm, stl_path, header_text=f"KaioScale Parametric {basename} (mm)")

    step_ok = False
    try:
        from OCP.gp import gp_Pnt, gp_Ax1, gp_Dir, gp_Trsf
        from OCP.TColgp import TColgp_Array2OfPnt
        from OCP.GeomAPI import GeomAPI_PointsToBSplineSurface
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Sewing, BRepBuilderAPI_Transform
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse, BRepAlgoAPI_Cut
        from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
        from OCP.TopoDS import TopoDS_Compound
        from OCP.BRep import BRep_Builder

        n_sec = len(sections)
        n_pts = len(sections[0]["pf"])

        def make_bspline_face(key_name):
            arr = TColgp_Array2OfPnt(1, n_sec, 1, n_pts)
            for i in range(n_sec):
                pts_i = sections[i][key_name]
                for j in range(n_pts):
                    p = pts_i[j]
                    arr.SetValue(i + 1, j + 1, gp_Pnt(float(p[0]), float(p[1]), float(p[2])))
            surf = GeomAPI_PointsToBSplineSurface(arr, 3, 5).Surface()
            return BRepBuilderAPI_MakeFace(surf, 1e-3).Face()

        f_pf = make_bspline_face("pf")
        f_sf = make_bspline_face("sf")

        # Trailing edge ruled strip
        arr_te = TColgp_Array2OfPnt(1, n_sec, 1, 2)
        for i in range(n_sec):
            p0, p1 = sections[i]["pf"][-1], sections[i]["sf"][-1]
            arr_te.SetValue(i + 1, 1, gp_Pnt(float(p0[0]), float(p0[1]), float(p0[2])))
            arr_te.SetValue(i + 1, 2, gp_Pnt(float(p1[0]), float(p1[1]), float(p1[2])))
        f_te = BRepBuilderAPI_MakeFace(GeomAPI_PointsToBSplineSurface(arr_te, 1, 3).Surface(), 1e-3).Face()

        sew = BRepBuilderAPI_Sewing(0.15)
        sew.Add(f_pf)
        sew.Add(f_sf)
        sew.Add(f_te)
        sew.Perform()
        blade_shell = sew.SewedShape()

        r_od = float(cfg["HUB_OD_MM"]) / 2.0
        r_in = float(cfg["HUB_BORE_MM"]) / 2.0
        hub_len = float(cfg["HUB_LEN_MM"])
        hub = BRepPrimAPI_MakeCylinder(r_od, hub_len).Shape()
        if r_in > 0.5:
            bore = BRepPrimAPI_MakeCylinder(r_in, hub_len + 20.0).Shape()
            t_b = gp_Trsf()
            t_b.SetTranslation(gp_Pnt(0, 0, 0), gp_Pnt(0, 0, -10.0))
            bore = BRepBuilderAPI_Transform(bore, t_b, True).Shape()
            hub = BRepAlgoAPI_Cut(hub, bore).Shape()

        comp = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(comp)
        builder.Add(comp, hub)

        n_b = int(cfg["NUM_BLADES"])
        ax_z = gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1))
        for b in range(n_b):
            trsf = gp_Trsf()
            trsf.SetRotation(ax_z, 2.0 * math.pi * b / n_b)
            b_inst = BRepBuilderAPI_Transform(blade_shell, trsf, True).Shape()
            builder.Add(comp, b_inst)

        writer = STEPControl_Writer()
        writer.Transfer(comp, STEPControl_AsIs)
        writer.Write(step_path)
        step_ok = os.path.exists(step_path)
    except Exception:
        step_ok = False

    return {
        "stl_path": stl_path,
        "step_path": step_path if step_ok else None,
        "params": cfg,
        "ntri": int(len(tris_mm)),
    }
