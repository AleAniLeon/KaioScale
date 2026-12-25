"""
STEP (.stp/.step) & STL loader using OpenCascade (OCP) with automatic unit normalization,
axis auto-alignment (+Z forward, raked tips aft toward -Z), SHA-256 hashing,
and metrology extraction. Zero dependency on external commercial CAD apps.
"""
import os
import json
import math
import hashlib
import numpy as np

from src.core.config import get_cache_dir
from .hub_closer import (
    read_stl_triangles_mm,
    plug_hub_bore_tris,
)
from .metrology import analyze_triangles_mm

_MEM_PROP_CACHE: dict[tuple, dict] = {}


def _tessellate_step_with_ocp(
    step_path: str, linear_deflection_mm: float = 0.012, angular_deflection_rad: float = 0.05
) -> tuple[np.ndarray, dict]:
    """
    Read STEP shape via OpenCascade (OCP), inspect analytical cylinder hub faces if present,
    and tessellate directly into triangle array (mm).
    """
    from OCP.STEPControl import STEPControl_Reader
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.Interface import Interface_Static
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.GProp import GProp_GProps
    from OCP.BRepGProp import BRepGProp

    try:
        Interface_Static.SetCVal_s("xstep.cascade.unit", "MM")
    except Exception:
        pass

    reader = STEPControl_Reader()
    status = reader.ReadFile(os.path.abspath(step_path))
    if status != IFSelect_RetDone:
        raise RuntimeError(f"Impossibile leggere il file STEP: {step_path} (status={status})")
    n_roots = reader.TransferRoots()
    if n_roots < 1:
        raise RuntimeError(f"Nessuna geometria valida trovata nel file STEP: {step_path}")
    shape = reader.OneShape()

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    span = max(xmax - xmin, ymax - ymin, zmax - zmin, 1e-6)
    unit_scale = 1000.0 if span < 2.0 else (10.0 if span < 20.0 else 1.0)
    defl = linear_deflection_mm / unit_scale

    # Detect analytical hub/bore cylindrical surfaces (exact CAD axis!)
    best_cyl = None
    best_area = 0.0
    exp_c = TopExp_Explorer(shape, TopAbs_FACE)
    while exp_c.More():
        face = TopoDS.Face_s(exp_c.Current())
        surf = BRepAdaptor_Surface(face)
        if surf.GetType() == GeomAbs_Cylinder:
            gp = GProp_GProps()
            BRepGProp.SurfaceProperties_s(face, gp)
            area = float(gp.Mass()) * (unit_scale ** 2)
            cyl = surf.Cylinder()
            rad = float(cyl.Radius()) * unit_scale
            if 5.0 <= rad <= 20.0 and area > best_area:
                loc = cyl.Location()
                ax = cyl.Axis().Direction()
                best_area = area
                best_cyl = {
                    "radius_mm": rad,
                    "loc_mm": [loc.X() * unit_scale, loc.Y() * unit_scale, loc.Z() * unit_scale],
                    "dir": [ax.X(), ax.Y(), ax.Z()],
                }
        exp_c.Next()

    BRepMesh_IncrementalMesh(shape, defl, False, angular_deflection_rad, True)

    tris = []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face_s(exp.Current())
        loc = TopLoc_Location()
        triangulation = BRep_Tool.Triangulation_s(face, loc)
        if triangulation is not None:
            trsf = loc.Transformation()
            is_rev = face.Orientation() == 1
            n_tri = triangulation.NbTriangles()
            for i in range(1, n_tri + 1):
                t = triangulation.Triangle(i)
                n1, n2, n3 = t.Get()
                p1 = triangulation.Node(n1).Transformed(trsf)
                p2 = triangulation.Node(n2).Transformed(trsf)
                p3 = triangulation.Node(n3).Transformed(trsf)
                if is_rev:
                    tris.append(((p1.X(), p1.Y(), p1.Z()), (p3.X(), p3.Y(), p3.Z()), (p2.X(), p2.Y(), p2.Z())))
                else:
                    tris.append(((p1.X(), p1.Y(), p1.Z()), (p2.X(), p2.Y(), p2.Z()), (p3.X(), p3.Y(), p3.Z())))
        exp.Next()

    if not tris:
        raise RuntimeError(f"Nessuna triangolazione estratta dal file STEP: {step_path}")

    arr = np.array(tris, dtype=np.float64) * unit_scale
    return arr, {"analytical_hub_cyl": best_cyl}


def _score_axis_alignment(pts: np.ndarray, axis_idx: int) -> float:
    other = [i for i in (0, 1, 2) if i != axis_idx]
    u, v, w = pts[:, other[0]], pts[:, other[1]], pts[:, axis_idx]
    hub_mask = np.hypot(u, v) < 18.0
    uc = float(np.median(u[hub_mask])) if hub_mask.sum() > 20 else 0.0
    vc = float(np.median(v[hub_mask])) if hub_mask.sum() > 20 else 0.0
    r = np.hypot(u - uc, v - vc)
    span_r = float(np.percentile(r, 99.5))
    span_w = float(np.percentile(w, 99) - np.percentile(w, 1))
    ratio_score = (2.0 * span_r) / max(span_w, 10.0)
    outer = r > 0.85 * span_r
    ang_std = 0.0
    if outer.sum() > 20:
        angs = np.arctan2(v[outer] - vc, u[outer] - uc)
        ang_std = float(np.std(np.sin(angs)) + np.std(np.cos(angs)))
    return ratio_score + 0.5 * ang_std


def _fit_circle_2d(xs: np.ndarray, ys: np.ndarray) -> tuple[float, float, float]:
    """Kasa algebraic circle fit for hub center detection on 3D scan meshes."""
    if len(xs) < 8:
        return 0.0, 0.0, 0.0
    A = np.column_stack([2.0 * xs, 2.0 * ys, np.ones_like(xs)])
    b = xs ** 2 + ys ** 2
    try:
        sol, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
        cx, cy = float(sol[0]), float(sol[1])
        r = math.sqrt(max(0.0, float(sol[2]) + cx * cx + cy * cy))
        return cx, cy, r
    except Exception:
        return 0.0, 0.0, 0.0


def align_propeller_tris_mm(tris_mm: np.ndarray, cad_meta: dict | None = None) -> tuple[np.ndarray, dict]:
    """
    Align arbitrary CAD propeller triangles into KaioScale canonical frame:
      - Shaft along +Z (boat moves +Z)
      - Exact hub axis on X=0, Y=0 (preserving analytical CAD origin if already centered!)
      - Raked tips point toward -Z, hub sits forward (+Z).
    """
    pts = tris_mm.reshape((-1, 3)).copy()
    cyl = (cad_meta or {}).get("analytical_hub_cyl")
    remapped = "Z"

    if cyl is not None:
        dx, dy, dz = cyl["dir"]
        axis_idx = int(np.argmax([abs(dx), abs(dy), abs(dz)]))
    else:
        scores = [_score_axis_alignment(pts, i) for i in (0, 1, 2)]
        axis_idx = int(np.argmax(scores))

    remapped = ["X", "Y", "Z"][axis_idx]
    if axis_idx == 0:
        # X->Z, Y->X, Z->Y : det = +1
        tris_mm = tris_mm[:, :, [1, 2, 0]].copy()
        if cyl is not None:
            lx, ly, lz = cyl["loc_mm"]
            cyl["loc_mm"] = [ly, lz, lx]
    elif axis_idx == 1:
        # Y->Z, Z->X, X->Y : det = +1
        tris_mm = tris_mm[:, :, [2, 0, 1]].copy()
        if cyl is not None:
            lx, ly, lz = cyl["loc_mm"]
            cyl["loc_mm"] = [lz, lx, ly]
    else:
        tris_mm = tris_mm.copy()

    pts = tris_mm.reshape((-1, 3))
    r_xy = np.hypot(pts[:, 0], pts[:, 1])
    r_max = float(np.max(r_xy))

    if cyl is not None:
        cx, cy = float(cyl["loc_mm"][0]), float(cyl["loc_mm"][1])
        if math.hypot(cx, cy) > 0.05:
            tris_mm[:, :, 0] -= cx
            tris_mm[:, :, 1] -= cy
            pts = tris_mm.reshape((-1, 3))
            r_xy = np.hypot(pts[:, 0], pts[:, 1])
    else:
        # Scan / STL fallback: fit exact circle to forward/clean hub band free of blades
        z_hi = float(np.percentile(pts[:, 2], 95))
        hub_band = (pts[:, 2] > z_hi - 16.0) & (pts[:, 2] < z_hi - 2.0) & (r_xy > 5.0) & (r_xy < 16.5)
        if hub_band.sum() >= 25:
            cx, cy, r_fit = _fit_circle_2d(pts[hub_band, 0], pts[hub_band, 1])
            if 10.0 <= r_fit <= 18.0 and 0.25 < math.hypot(cx, cy) < 8.0:
                tris_mm[:, :, 0] -= cx
                tris_mm[:, :, 1] -= cy
                pts = tris_mm.reshape((-1, 3))
                r_xy = np.hypot(pts[:, 0], pts[:, 1])

    # Check Z orientation: blades sweep aft toward -Z, hub forward toward +Z
    hub_pts_z = pts[r_xy < 17.5, 2]
    tip_pts_z = pts[r_xy > 0.70 * r_max, 2]
    flipped_z = False
    if len(hub_pts_z) > 20 and len(tip_pts_z) > 20:
        if float(np.median(tip_pts_z)) > float(np.median(hub_pts_z)) + 2.0:
            tris_mm[:, :, 1] = -tris_mm[:, :, 1]
            tris_mm[:, :, 2] = -tris_mm[:, :, 2]
            flipped_z = True
            pts = tris_mm.reshape((-1, 3))
            r_xy = np.hypot(pts[:, 0], pts[:, 1])

    # Shift Z only if hub nose is significantly away from standard 44-45 mm (e.g. scan/off-origin CAD)
    hub_z = pts[r_xy < 16.5, 2]
    if len(hub_z) > 20:
        hz_max = float(np.percentile(hub_z, 99))
        if abs(hz_max - 44.5) > 2.0:
            tris_mm[:, :, 2] += (44.5 - hz_max)

    info = {
        "axis_remapped_from": remapped,
        "flipped_z_180": flipped_z,
        "used_analytical_cyl": cyl is not None,
    }
    return tris_mm, info


def compute_geometry_hash(tris_mm: np.ndarray) -> str:
    """Deterministic SHA-256 hash of quantized geometry (0.05 mm grid + bbox) for CFD caching."""
    q = np.round(tris_mm * 20.0).astype(np.int32)
    h = hashlib.sha256()
    h.update(np.array(q.shape, dtype=np.int64).tobytes())
    h.update(q.min(axis=(0, 1)).tobytes())
    h.update(q.max(axis=(0, 1)).tobytes())
    step = max(1, len(q) // 20000)
    h.update(q[::step].tobytes())
    return h.hexdigest()[:16]


def load_propeller_file(file_path: str, linear_deflection_mm: float = 0.012) -> dict:
    """
    Universal loader for .stp, .step, and .stl propellers.
    Uses fast in-memory + compressed disk cache keyed by (abspath, size, mtime_ns, deflection)
    so repeated loads of known STEP/STL files complete in milliseconds.
    """
    abs_p = os.path.abspath(file_path)
    st = os.stat(abs_p)
    cache_sig = (abs_p, int(st.st_size), int(st.st_mtime_ns), round(float(linear_deflection_mm), 4))
    if cache_sig in _MEM_PROP_CACHE:
        return dict(_MEM_PROP_CACHE[cache_sig])

    ext = os.path.splitext(abs_p)[1].lower()
    name = os.path.splitext(os.path.basename(abs_p))[0]

    sig_str = f"{abs_p}|{st.st_size}|{st.st_mtime_ns}|{linear_deflection_mm:.4f}"
    sig_hex = hashlib.sha256(sig_str.encode("utf-8")).hexdigest()[:20]
    gdir = get_cache_dir() / "geom_cache"
    gdir.mkdir(parents=True, exist_ok=True)
    npz_p = gdir / f"{sig_hex}.npz"
    meta_p = gdir / f"{sig_hex}.json"

    if npz_p.exists() and meta_p.exists():
        try:
            meta_j = json.loads(meta_p.read_text(encoding="utf-8"))
            arrs = np.load(str(npz_p))
            res = {
                "name": name,
                "source_path": abs_p,
                "ext": ext,
                "aligned_tris_mm": arrs["aligned"],
                "closed_hub_tris_mm": arrs["closed"],
                "preview_tris_mm": arrs["preview"],
                "bore_info": meta_j["bore_info"],
                "align_info": meta_j["align_info"],
                "metrology": meta_j["metrology"],
                "geom_hash": meta_j["geom_hash"],
            }
            if len(_MEM_PROP_CACHE) >= 8:
                _MEM_PROP_CACHE.pop(next(iter(_MEM_PROP_CACHE)))
            _MEM_PROP_CACHE[cache_sig] = res
            return dict(res)
        except Exception:
            pass

    cad_meta = None
    if ext in (".stp", ".step"):
        raw_tris, cad_meta = _tessellate_step_with_ocp(abs_p, linear_deflection_mm=linear_deflection_mm)
    elif ext == ".stl":
        raw_tris = read_stl_triangles_mm(abs_p)
    else:
        raise ValueError(f"Formato file non supportato '{ext}'. Usa .stp, .step o .stl.")

    aligned_tris, align_info = align_propeller_tris_mm(raw_tris, cad_meta=cad_meta)
    closed_tris, bore_info = plug_hub_bore_tris(aligned_tris)
    metro = analyze_triangles_mm(aligned_tris, label=name, bore_info=bore_info)
    geom_hash = compute_geometry_hash(closed_tris)

    if len(aligned_tris) > 14000:
        stride = max(1, len(aligned_tris) // 10000)
        preview_tris = aligned_tris[::stride].copy()
    else:
        preview_tris = aligned_tris

    res = {
        "name": name,
        "source_path": abs_p,
        "ext": ext,
        "aligned_tris_mm": aligned_tris,
        "closed_hub_tris_mm": closed_tris,
        "preview_tris_mm": preview_tris,
        "bore_info": bore_info,
        "align_info": align_info,
        "metrology": metro,
        "geom_hash": geom_hash,
    }
    if len(_MEM_PROP_CACHE) >= 8:
        _MEM_PROP_CACHE.pop(next(iter(_MEM_PROP_CACHE)))
    _MEM_PROP_CACHE[cache_sig] = res
    try:
        np.savez(str(npz_p), aligned=aligned_tris, closed=closed_tris, preview=preview_tris)
        meta_p.write_text(
            json.dumps(
                {
                    "bore_info": bore_info,
                    "align_info": align_info,
                    "metrology": metro,
                    "geom_hash": geom_hash,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass
    return dict(res)
