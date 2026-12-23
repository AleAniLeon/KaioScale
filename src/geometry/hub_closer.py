"""
Mandatory watertight central hub-bore plugger (close_hub_bore=True ALWAYS).
Refactored from setup_openfoam_prop_case.py so every propeller simulated in OpenFOAM
has the shaft bore plugged identically to USA.stp / a mounted prop shaft & spinner,
preventing unphysical internal axial jetting through the hub bore.
"""
import os
import struct
import numpy as np


def read_stl_triangles_mm(stl_path: str) -> np.ndarray:
    """Load binary or ASCII STL triangles and automatically normalize meters -> mm if R < 1.0."""
    with open(stl_path, "rb") as f:
        hdr = f.read(80)
        count_bytes = f.read(4)
        f.seek(0, os.SEEK_END)
        fsize = f.tell()

    if len(count_bytes) == 4:
        ntri = struct.unpack("<I", count_bytes)[0]
        if fsize == 84 + ntri * 50 and ntri > 0:
            with open(stl_path, "rb") as f:
                f.seek(84)
                raw = np.frombuffer(
                    f.read(),
                    dtype=np.dtype([("n", "<3f4"), ("v", "<3f4", (3,)), ("a", "<u2")]),
                    count=ntri,
                )
            tris = raw["v"].reshape((-1, 3, 3)).astype(np.float64)
        else:
            tris = _read_ascii_stl_tris(stl_path)
    else:
        tris = _read_ascii_stl_tris(stl_path)

    if len(tris) == 0:
        raise ValueError(f"Empty STL mesh: {stl_path}")

    pts = tris.reshape((-1, 3))
    r_max = float(np.max(np.hypot(pts[:, 0], pts[:, 1])))
    if r_max < 1.0:  # Clearly in meters -> convert to mm
        tris = tris * 1000.0
    elif r_max < 20.0:  # Likely cm -> convert to mm
        tris = tris * 10.0
    return tris


def _read_ascii_stl_tris(stl_path: str) -> np.ndarray:
    verts = []
    with open(stl_path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if s.startswith("vertex "):
                parts = s.split()
                if len(parts) >= 4:
                    verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
    n = (len(verts) // 3) * 3
    return np.array(verts[:n], dtype=np.float64).reshape((-1, 3, 3))


def write_binary_stl_mm(tris_mm: np.ndarray, out_stl_path: str, header_text: str = "KaioScale Propeller (mm)") -> None:
    """Write standard binary STL in millimeters with fresh outward unit normals."""
    v0, v1, v2 = tris_mm[:, 0], tris_mm[:, 1], tris_mm[:, 2]
    nrm = np.cross(v1 - v0, v2 - v0)
    nl = np.linalg.norm(nrm, axis=1, keepdims=True)
    nu = nrm / np.maximum(nl, 1e-12)

    os.makedirs(os.path.dirname(os.path.abspath(out_stl_path)), exist_ok=True)
    rec = np.zeros(
        len(tris_mm),
        dtype=np.dtype([("n", "<3f4"), ("v", "<3f4", (3,)), ("a", "<u2")]),
    )
    rec["n"] = nu.astype(np.float32)
    rec["v"] = tris_mm.astype(np.float32)
    with open(out_stl_path, "wb") as f:
        hdr = header_text.encode("ascii", errors="ignore")[:80]
        f.write(hdr + b"\x00" * (80 - len(hdr)))
        f.write(struct.pack("<I", len(tris_mm)))
        f.write(rec.tobytes())


def plug_hub_bore_tris(tris_mm: np.ndarray, max_bore_r_mm: float = 9.2) -> tuple[np.ndarray, dict]:
    """
    MANDATORY close_hub_bore helper:
    Detects any central shaft bore (r <= max_bore_r_mm, near-radial normal |nz| < 0.35),
    removes inner cylindrical wall facets, and caps resulting circular boundary loops cleanly
    with watertight triangles on the shaft axis.
    """
    v0, v1, v2 = tris_mm[:, 0], tris_mm[:, 1], tris_mm[:, 2]
    nrm = np.cross(v1 - v0, v2 - v0)
    nl = np.linalg.norm(nrm, axis=1, keepdims=True)
    nu = nrm / np.maximum(nl, 1e-12)
    r_v = np.hypot(tris_mm[:, :, 0], tris_mm[:, :, 1])
    bore_mask = (r_v.max(axis=1) <= max_bore_r_mm) & (np.abs(nu[:, 2]) < 0.35)
    n_removed = int(bore_mask.sum())
    if n_removed == 0:
        return tris_mm, {"closed_bore": False, "already_solid": True, "removed_facets": 0, "added_caps": 0}

    r_bore = float(np.median(r_v[bore_mask]))
    kept = tris_mm[~bore_mask]

    def qkey(pt):
        return (
            int(round(float(pt[0]) * 1e4)),
            int(round(float(pt[1]) * 1e4)),
            int(round(float(pt[2]) * 1e4)),
        )

    edge_count = {}
    coord_map = {}
    for tri in kept:
        ks = [qkey(tri[i]) for i in range(3)]
        for k, pt in zip(ks, tri):
            coord_map[k] = pt
        for i in range(3):
            a, b = ks[i], ks[(i + 1) % 3]
            edge_count[(a, b)] = edge_count.get((a, b), 0) + 1

    boundary = [(a, b) for (a, b), c in edge_count.items() if c == 1 and edge_count.get((b, a), 0) == 0]
    if not boundary:
        return kept, {"closed_bore": True, "already_solid": False, "bore_dia_mm": round(2.0 * r_bore, 3), "removed_facets": n_removed, "added_caps": 0}

    next_map = {}
    for a, b in boundary:
        next_map.setdefault(a, []).append(b)
    unused = set(boundary)
    loops = []
    while unused:
        start_a, curr_b = next(iter(unused))
        unused.remove((start_a, curr_b))
        loop = [(start_a, curr_b)]
        curr = curr_b
        while curr != start_a:
            nxt = next((x for x in next_map.get(curr, []) if (curr, x) in unused), None)
            if nxt is None:
                break
            unused.remove((curr, nxt))
            loop.append((curr, nxt))
            curr = nxt
        loops.append(loop)

    cap_tris = []
    for lp in loops:
        pts_lp = np.array([coord_map[a] for a, _ in lp], dtype=np.float64)
        center = np.mean(pts_lp, axis=0)
        center[0] = 0.0
        center[1] = 0.0
        for a, b in lp:
            pa = coord_map[a]
            pb = coord_map[b]
            cap_tris.append(np.array([pb, pa, center], dtype=np.float64))

    out_tris = np.concatenate([kept, np.stack(cap_tris, axis=0)], axis=0) if cap_tris else kept
    return out_tris, {
        "closed_bore": True,
        "already_solid": False,
        "bore_dia_mm": round(2.0 * r_bore, 3),
        "removed_facets": n_removed,
        "added_caps": len(cap_tris),
        "loops": len(loops),
    }


def export_ascii_stl_m_closed_hub(tris_mm: np.ndarray, out_stl_m: str, solid_name: str = "propeller") -> dict:
    """
    Convert STL triangles (mm) -> watertight closed-hub ASCII STL (meters) for OpenFOAM.
    ALWAYS enforces plug_hub_bore_tris (never optional).
    """
    closed_tris_mm, bore_info = plug_hub_bore_tris(tris_mm)
    v0, v1, v2 = closed_tris_mm[:, 0], closed_tris_mm[:, 1], closed_tris_mm[:, 2]
    nrm = np.cross(v1 - v0, v2 - v0)
    nl = np.linalg.norm(nrm, axis=1, keepdims=True)
    nu = nrm / np.maximum(nl, 1e-12)

    os.makedirs(os.path.dirname(os.path.abspath(out_stl_m)), exist_ok=True)
    tris_m = closed_tris_mm * 1e-3
    xmin, ymin, zmin = tris_m.reshape((-1, 3)).min(axis=0).tolist()
    xmax, ymax, zmax = tris_m.reshape((-1, 3)).max(axis=0).tolist()

    with open(out_stl_m, "w", newline="\n", encoding="ascii") as out:
        out.write(f"solid {solid_name}\n")
        for i in range(len(tris_m)):
            nx, ny, nz = nu[i]
            p0, p1, p2 = tris_m[i, 0], tris_m[i, 1], tris_m[i, 2]
            out.write(f"  facet normal {nx:.6e} {ny:.6e} {nz:.6e}\n")
            out.write("    outer loop\n")
            out.write(f"      vertex {p0[0]:.7e} {p0[1]:.7e} {p0[2]:.7e}\n")
            out.write(f"      vertex {p1[0]:.7e} {p1[1]:.7e} {p1[2]:.7e}\n")
            out.write(f"      vertex {p2[0]:.7e} {p2[1]:.7e} {p2[2]:.7e}\n")
            out.write("    endloop\n")
            out.write("  endfacet\n")
        out.write(f"endsolid {solid_name}\n")

    return {
        "ntri": int(len(tris_m)),
        "bore_info": bore_info,
        "bbox_m": [
            [round(xmin, 5), round(ymin, 5), round(zmin, 5)],
            [round(xmax, 5), round(ymax, 5), round(zmax, 5)],
        ],
    }
