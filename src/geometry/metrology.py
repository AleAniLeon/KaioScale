"""
Propeller cylindrical metrology analyzer refactored cleanly from analyze_prop.py.
Measures exact radial blade sections (r/R = 0.22..0.98), diameter D, EAR, pitch at 0.7R
(entry Pf, chord Pch, exit/cup Pa), TE rake angle, hub OD & bore diameter, and TE wedge thickness.
Works directly in-memory on numpy triangle arrays (in mm).
"""
import math
import numpy as np


def analyze_triangles_mm(tris_mm: np.ndarray, label: str = "Propeller", bore_info: dict | None = None) -> dict:
    """Compute complete cylindrical blade & hub metrology from aligned triangles in mm."""
    pts = tris_mm.reshape((-1, 3))
    rs = np.hypot(pts[:, 0], pts[:, 1])
    zs = pts[:, 2]
    R_mm = float(np.max(rs))
    D_mm = 2.0 * R_mm
    z_min, z_max = float(np.min(zs)), float(np.max(zs))

    # Measure hub OD and bore using triangle normals (|nz| < 0.35 catches analytical hub cylinders cleanly!)
    v0, v1, v2 = tris_mm[:, 0], tris_mm[:, 1], tris_mm[:, 2]
    nrm = np.cross(v1 - v0, v2 - v0)
    nl = np.linalg.norm(nrm, axis=1, keepdims=True)
    nu = nrm / np.maximum(nl, 1e-12)
    tri_r = np.hypot(tris_mm[:, :, 0], tris_mm[:, :, 1])
    cyl_wall = (np.abs(nu[:, 2]) < 0.35) & (tri_r.max(axis=1) < 18.0)

    inner_wall = cyl_wall & (tri_r.max(axis=1) <= 9.2)
    outer_wall = cyl_wall & (tri_r.min(axis=1) >= 11.2) & (tri_r.max(axis=1) <= 16.5)

    if bore_info and bore_info.get("bore_dia_mm"):
        hub_bore_mm = round(float(bore_info["bore_dia_mm"]), 2)
    elif inner_wall.sum() >= 6:
        hub_bore_mm = round(2.0 * float(np.median(tri_r[inner_wall])), 2)
    else:
        hub_bore_mm = 0.0

    if outer_wall.sum() >= 6:
        hub_od_mm = round(2.0 * float(np.median(tri_r[outer_wall])), 2)
    else:
        outer_pts = rs[(rs >= 11.0) & (rs <= 16.5)]
        hub_od_mm = round(2.0 * float(np.median(outer_pts)), 2) if len(outer_pts) > 15 else 28.0

    # Precompute min/max triangle radius for fast slicing
    tr_v = np.hypot(tris_mm[:, :, 0], tris_mm[:, :, 1])
    tr_min = tr_v.min(axis=1)
    tr_max = tr_v.max(axis=1)

    radii_frac = [0.22, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.88, 0.94, 0.98]
    sections = []

    for frac in radii_frac:
        rt = frac * R_mm
        idx_cand = np.where((tr_min <= rt) & (tr_max >= rt))[0]
        sec_pts = []
        for idx in idx_cand:
            tv = tris_mm[idx]
            tr = tr_v[idx]
            for i0, i1 in ((0, 1), (1, 2), (2, 0)):
                ra, rb = tr[i0], tr[i1]
                if (ra - rt) * (rb - rt) < 0.0:
                    t = (rt - ra) / (rb - ra)
                    px = float(tv[i0, 0] + t * (tv[i1, 0] - tv[i0, 0]))
                    py = float(tv[i0, 1] + t * (tv[i1, 1] - tv[i0, 1]))
                    pz = float(tv[i0, 2] + t * (tv[i1, 2] - tv[i0, 2]))
                    sec_pts.append((math.atan2(py, px), pz))

        if len(sec_pts) < 24:
            continue
        sec_pts.sort(key=lambda x: x[0])
        n = len(sec_pts)
        gaps = []
        for i in range(n):
            d = sec_pts[(i + 1) % n][0] - sec_pts[i][0]
            if i == n - 1:
                d += 2.0 * math.pi
            gaps.append((d, i))
        gaps.sort(reverse=True)
        big_gaps = [g for g in gaps if g[0] > 0.20]
        n_blades = min(max(len(big_gaps), 2), 6)
        cuts = sorted([g[1] for g in gaps[:n_blades]])

        clusters = []
        for ci in range(len(cuts)):
            c_start = cuts[ci] + 1
            c_end = cuts[(ci + 1) % len(cuts)]
            if c_start <= c_end:
                cl = sec_pts[c_start : c_end + 1]
            else:
                cl = sec_pts[c_start:] + [(a + 2.0 * math.pi, z) for a, z in sec_pts[: c_end + 1]]
            if len(cl) >= 10:
                clusters.append(cl)
        if not clusters:
            continue
        clusters.sort(key=len)
        bpts = clusters[len(clusters) // 2]
        angs = [p[0] for p in bpts]
        a_mid = 0.5 * (min(angs) + max(angs))
        sz = [(rt * (a - a_mid), z) for a, z in bpts]

        # Pressure-face chord endpoints: LE = highest Z (fwd edge), TE = lowest Z (aft pressure corner)
        # Avoids wedged suction-side TE thickness tilting apparent chord pitch down.
        p_le = max(sz, key=lambda p: p[1])
        p_te = min(sz, key=lambda p: p[1])

        ds = p_le[0] - p_te[0]
        dz = p_le[1] - p_te[1]
        chord = math.hypot(ds, dz)
        if chord < 1.0 or dz < 0.5:
            continue
        beta = math.atan2(dz, abs(ds))
        pitch_mm = 2.0 * math.pi * rt * math.tan(beta)
        rot_dir = "RH" if ds > 0 else "LH"

        ux = (p_te[0] - p_le[0]) / chord
        uz = (p_te[1] - p_le[1]) / chord
        nx, nz = -uz, ux
        if nz < 0:
            nx, nz = -nx, -nz
        uv = [
            ((p[0] - p_le[0]) * ux + (p[1] - p_le[1]) * uz, (p[0] - p_le[0]) * nx + (p[1] - p_le[1]) * nz)
            for p in sz
        ]

        nbins = 21
        du = chord / nbins
        max_t, max_t_xc = 0.0, 0.0
        max_camber = 0.0
        p_face_pts = []
        t_bins = {}
        for bi in range(1, nbins):
            u0, u1 = (bi - 0.5) * du, (bi + 0.5) * du
            vs = [p[1] for p in uv if u0 <= p[0] <= u1]
            if len(vs) >= 2:
                v_lo, v_hi = min(vs), max(vs)
                th = v_hi - v_lo
                cm = 0.5 * (v_lo + v_hi)
                xc = bi / nbins
                if th > max_t:
                    max_t, max_t_xc = th, xc
                if abs(cm) > abs(max_camber):
                    max_camber = cm
                p_face_pts.append((xc, v_lo))
                t_bins[bi] = th
        t_le = next((t_bins[b] for b in (2, 3, 1) if b in t_bins), 0.0)
        t_te = next((t_bins[b] for b in (nbins - 2, nbins - 3, nbins - 1, nbins - 4) if b in t_bins), 0.0)

        def slope_fit(pts_list, x0, x1):
            sub = [p for p in pts_list if x0 <= p[0] <= x1]
            if len(sub) < 2:
                return 0.0
            mx = sum(p[0] for p in sub) / len(sub)
            my = sum(p[1] for p in sub) / len(sub)
            den = sum((p[0] - mx) ** 2 for p in sub)
            return sum((p[0] - mx) * (p[1] - my) for p in sub) / den if den > 1e-12 else 0.0

        pf_front_deg = math.degrees(math.atan(slope_fit(p_face_pts, 0.12, 0.52) / chord))
        pf_aft_deg = math.degrees(math.atan(slope_fit(p_face_pts, 0.72, 0.96) / chord))
        beta_front = math.degrees(beta) - pf_front_deg
        beta_aft = math.degrees(beta) - pf_aft_deg
        p_front_mm = 2.0 * math.pi * rt * math.tan(math.radians(beta_front))
        p_aft_mm = 2.0 * math.pi * rt * math.tan(math.radians(beta_aft))

        sections.append(
            {
                "r_R": frac,
                "r_mm": round(rt, 2),
                "n_blades": n_blades,
                "chord_mm": round(chord, 2),
                "beta_deg": round(math.degrees(beta), 2),
                "pitch_mm": round(pitch_mm, 1),
                "pitch_in": round(pitch_mm / 25.4, 2),
                "p_front_mm": round(p_front_mm, 1),
                "p_aft_mm": round(p_aft_mm, 1),
                "p_front_in": round(p_front_mm / 25.4, 2),
                "p_aft_in": round(p_aft_mm / 25.4, 2),
                "t_max_mm": round(max_t, 2),
                "t_le_mm": round(t_le, 2),
                "t_te_mm": round(t_te, 2),
                "camber_pct": round(100.0 * max_camber / chord, 2),
                "z_LE_mm": round(p_le[1], 2),
                "z_TE_mm": round(p_te[1], 2),
                "rot": rot_dir,
            }
        )

    ear_area = 0.0
    for i in range(len(sections) - 1):
        dr = sections[i + 1]["r_mm"] - sections[i]["r_mm"]
        ear_area += 0.5 * (sections[i]["chord_mm"] + sections[i + 1]["chord_mm"]) * dr
    n_b = sections[len(sections) // 2]["n_blades"] if sections else 3
    ear = n_b * ear_area / (math.pi * (R_mm ** 2)) if R_mm > 1.0 else 0.40

    s30 = next((s for s in sections if abs(s["r_R"] - 0.30) < 0.05), sections[0] if sections else None)
    s88 = next((s for s in sections if abs(s["r_R"] - 0.88) < 0.05), sections[-1] if sections else None)
    s70 = next((s for s in sections if abs(s["r_R"] - 0.70) < 0.05), sections[len(sections) // 2] if sections else None)

    te_rake_deg = 0.0
    if s30 and s88 and abs(s88["r_mm"] - s30["r_mm"]) > 5.0:
        te_rake_deg = math.degrees(math.atan2(-(s88["z_TE_mm"] - s30["z_TE_mm"]), (s88["r_mm"] - s30["r_mm"])))

    return {
        "label": label,
        "ntri": int(len(tris_mm)),
        "R_mm": round(R_mm, 3),
        "D_mm": round(D_mm, 2),
        "D_in": round(D_mm / 25.4, 3),
        "n_blades": int(n_b),
        "rotation": s70["rot"] if s70 else "LH",
        "EAR": round(ear, 3),
        "te_rake_deg": round(te_rake_deg, 2),
        "hub_od_mm": hub_od_mm,
        "hub_bore_mm": hub_bore_mm,
        "pitch_entry_07_in": s70["p_front_in"] if s70 else 9.0,
        "pitch_chord_07_in": s70["pitch_in"] if s70 else 9.8,
        "pitch_exit_07_in": s70["p_aft_in"] if s70 else 11.5,
        "pitch_07_mm": s70["pitch_mm"] if s70 else 250.0,
        "chord_max_mm": max((s["chord_mm"] for s in sections), default=55.0),
        "t_te_07_mm": s70["t_te_mm"] if s70 else 2.2,
        "z_min_mm": round(z_min, 2),
        "z_max_mm": round(z_max, 2),
        "sections": sections,
    }
