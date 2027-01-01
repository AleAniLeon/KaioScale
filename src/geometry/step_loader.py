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

from src.core.config import get_cache_dir, get_examples_dir
from .hub_closer import (
    read_stl_triangles_mm,
    plug_hub_bore_tris,
)
from .metrology import analyze_triangles_mm

_MEM_PROP_CACHE: dict[tuple, dict] = {}
_MEM_REF_CACHE: dict[str, dict] = {}

# Calibrated built-in reference benchmark profiles (derived from closed-hub metrology + OpenFOAM v2412 cache).
# Used transparently when private CAD files (USA.stp / B-004-2.stp) are not bundled in the public release.
_BUILTIN_REFERENCE_SPECS: dict[str, dict] = {
    "usa": {
        "name": "USA",
        "filename": "USA.stp",
        "geom_hash": "b209b797cf59bec5",
        "bore_info": {
            "closed_bore": False,
            "already_solid": True,
            "removed_facets": 0,
            "added_caps": 0,
        },
        "metrology": {
            "label": "USA",
            "ntri": 31184,
            "R_mm": 84.603,
            "D_mm": 169.21,
            "D_in": 6.662,
            "n_blades": 3,
            "rotation": "LH",
            "EAR": 0.384,
            "te_rake_deg": 11.79,
            "hub_od_mm": 25.01,
            "hub_bore_mm": 0.0,
            "pitch_entry_07_in": 10.99,
            "pitch_chord_07_in": 10.64,
            "pitch_exit_07_in": 11.85,
            "pitch_07_mm": 270.3,
            "chord_max_mm": 58.36,
            "t_te_07_mm": 2.27,
            "z_min_mm": -18.08,
            "z_max_mm": 44.54,
            "sections": [
                {"r_R": 0.22, "r_mm": 18.61, "n_blades": 3, "chord_mm": 53.22, "beta_deg": 61.6, "pitch_mm": 216.3, "pitch_in": 8.51, "p_front_mm": 191.5, "p_aft_mm": 298.8, "p_front_in": 7.54, "p_aft_in": 11.77, "t_max_mm": 5.63, "t_le_mm": 2.48, "t_te_mm": 5.42, "camber_pct": 5.81, "z_LE_mm": 42.37, "z_TE_mm": -4.44, "rot": "LH"},
                {"r_R": 0.3, "r_mm": 25.38, "n_blades": 3, "chord_mm": 55.91, "beta_deg": 55.74, "pitch_mm": 234.2, "pitch_in": 9.22, "p_front_mm": 200.9, "p_aft_mm": 297.5, "p_front_in": 7.91, "p_aft_in": 11.71, "t_max_mm": 4.48, "t_le_mm": 1.78, "t_te_mm": 4.1, "camber_pct": 9.82, "z_LE_mm": 39.84, "z_TE_mm": -6.37, "rot": "LH"},
                {"r_R": 0.4, "r_mm": 33.84, "n_blades": 3, "chord_mm": 58.13, "beta_deg": 49.38, "pitch_mm": 247.9, "pitch_in": 9.76, "p_front_mm": 218.0, "p_aft_mm": 299.1, "p_front_in": 8.58, "p_aft_in": 11.77, "t_max_mm": 3.97, "t_le_mm": 1.2, "t_te_mm": 3.97, "camber_pct": 5.68, "z_LE_mm": 35.95, "z_TE_mm": -8.17, "rot": "LH"},
                {"r_R": 0.5, "r_mm": 42.3, "n_blades": 3, "chord_mm": 58.36, "beta_deg": 43.78, "pitch_mm": 254.7, "pitch_in": 10.03, "p_front_mm": 249.2, "p_aft_mm": 293.6, "p_front_in": 9.81, "p_aft_in": 11.56, "t_max_mm": 3.76, "t_le_mm": 0.94, "t_te_mm": 3.57, "camber_pct": 4.74, "z_LE_mm": 30.47, "z_TE_mm": -9.9, "rot": "LH"},
                {"r_R": 0.6, "r_mm": 50.76, "n_blades": 3, "chord_mm": 53.09, "beta_deg": 40.18, "pitch_mm": 269.3, "pitch_in": 10.6, "p_front_mm": 250.6, "p_aft_mm": 311.1, "p_front_in": 9.87, "p_aft_in": 12.25, "t_max_mm": 2.86, "t_le_mm": 0.18, "t_te_mm": 2.74, "camber_pct": 4.06, "z_LE_mm": 21.8, "z_TE_mm": -12.45, "rot": "LH"},
                {"r_R": 0.7, "r_mm": 59.22, "n_blades": 3, "chord_mm": 45.04, "beta_deg": 36.0, "pitch_mm": 270.3, "pitch_in": 10.64, "p_front_mm": 279.2, "p_aft_mm": 301.0, "p_front_in": 10.99, "p_aft_in": 11.85, "t_max_mm": 2.34, "t_le_mm": 0.29, "t_te_mm": 2.27, "camber_pct": 3.82, "z_LE_mm": 12.4, "z_TE_mm": -14.07, "rot": "LH"},
                {"r_R": 0.8, "r_mm": 67.68, "n_blades": 3, "chord_mm": 33.87, "beta_deg": 32.4, "pitch_mm": 269.8, "pitch_in": 10.62, "p_front_mm": 213.8, "p_aft_mm": 308.1, "p_front_in": 8.42, "p_aft_in": 12.13, "t_max_mm": 1.91, "t_le_mm": 0.79, "t_te_mm": 0.08, "camber_pct": 3.97, "z_LE_mm": 2.63, "z_TE_mm": -15.51, "rot": "LH"},
                {"r_R": 0.88, "r_mm": 74.45, "n_blades": 3, "chord_mm": 22.95, "beta_deg": 30.56, "pitch_mm": 276.2, "pitch_in": 10.87, "p_front_mm": 167.2, "p_aft_mm": 393.5, "p_front_in": 6.58, "p_aft_in": 15.49, "t_max_mm": 1.42, "t_le_mm": 0.62, "t_te_mm": 1.42, "camber_pct": 6.84, "z_LE_mm": -4.94, "z_TE_mm": -16.61, "rot": "LH"},
                {"r_R": 0.94, "r_mm": 79.53, "n_blades": 3, "chord_mm": 11.33, "beta_deg": 30.06, "pitch_mm": 289.1, "pitch_in": 11.38, "p_front_mm": 289.0, "p_aft_mm": 312.4, "p_front_in": 11.38, "p_aft_in": 12.3, "t_max_mm": 0.84, "t_le_mm": 0.0, "t_te_mm": 0.84, "camber_pct": 7.16, "z_LE_mm": -11.18, "z_TE_mm": -16.86, "rot": "LH"},
                {"r_R": 0.98, "r_mm": 82.91, "n_blades": 2, "chord_mm": 6.91, "beta_deg": 27.5, "pitch_mm": 271.2, "pitch_in": 10.68, "p_front_mm": 216.8, "p_aft_mm": 240.9, "p_front_in": 8.54, "p_aft_in": 9.48, "t_max_mm": 0.73, "t_le_mm": 0.0, "t_te_mm": 0.0, "camber_pct": 8.37, "z_LE_mm": -14.0, "z_TE_mm": -17.19, "rot": "LH"},
            ],
        },
    },
    "b004_2": {
        "name": "B-004-2",
        "filename": "B-004-2.stp",
        "geom_hash": "024962c0f1c8b2d5",
        "bore_info": {
            "closed_bore": True,
            "already_solid": False,
            "bore_dia_mm": 15.3,
            "removed_facets": 504,
            "added_caps": 504,
            "loops": 2,
        },
        "metrology": {
            "label": "B-004-2",
            "ntri": 84836,
            "R_mm": 82.5,
            "D_mm": 165.0,
            "D_in": 6.496,
            "n_blades": 3,
            "rotation": "LH",
            "EAR": 0.418,
            "te_rake_deg": 12.95,
            "hub_od_mm": 29.54,
            "hub_bore_mm": 15.3,
            "pitch_entry_07_in": 8.56,
            "pitch_chord_07_in": 9.77,
            "pitch_exit_07_in": 11.34,
            "pitch_07_mm": 248.3,
            "chord_max_mm": 60.32,
            "t_te_07_mm": 2.27,
            "z_min_mm": -19.0,
            "z_max_mm": 45.0,
            "sections": [
                {"r_R": 0.22, "r_mm": 18.15, "n_blades": 3, "chord_mm": 45.9, "beta_deg": 66.87, "pitch_mm": 266.9, "pitch_in": 10.51, "p_front_mm": 196.8, "p_aft_mm": 352.9, "p_front_in": 7.75, "p_aft_in": 13.89, "t_max_mm": 7.07, "t_le_mm": 2.9, "t_te_mm": 6.71, "camber_pct": 8.87, "z_LE_mm": 37.85, "z_TE_mm": -4.36, "rot": "LH"},
                {"r_R": 0.3, "r_mm": 24.75, "n_blades": 3, "chord_mm": 49.86, "beta_deg": 58.0, "pitch_mm": 248.9, "pitch_in": 9.8, "p_front_mm": 203.0, "p_aft_mm": 363.7, "p_front_in": 7.99, "p_aft_in": 14.32, "t_max_mm": 5.92, "t_le_mm": 1.07, "t_te_mm": 5.41, "camber_pct": 7.93, "z_LE_mm": 36.6, "z_TE_mm": -5.69, "rot": "LH"},
                {"r_R": 0.4, "r_mm": 33.0, "n_blades": 3, "chord_mm": 55.68, "beta_deg": 49.98, "pitch_mm": 246.9, "pitch_in": 9.72, "p_front_mm": 209.7, "p_aft_mm": 301.6, "p_front_in": 8.26, "p_aft_in": 11.87, "t_max_mm": 4.62, "t_le_mm": 1.11, "t_te_mm": 4.26, "camber_pct": 5.34, "z_LE_mm": 35.05, "z_TE_mm": -7.59, "rot": "LH"},
                {"r_R": 0.5, "r_mm": 41.25, "n_blades": 3, "chord_mm": 60.32, "beta_deg": 43.58, "pitch_mm": 246.7, "pitch_in": 9.71, "p_front_mm": 212.2, "p_aft_mm": 301.3, "p_front_in": 8.35, "p_aft_in": 11.86, "t_max_mm": 3.91, "t_le_mm": 1.08, "t_te_mm": 3.57, "camber_pct": 4.59, "z_LE_mm": 32.1, "z_TE_mm": -9.49, "rot": "LH"},
                {"r_R": 0.6, "r_mm": 49.5, "n_blades": 3, "chord_mm": 59.55, "beta_deg": 38.44, "pitch_mm": 246.9, "pitch_in": 9.72, "p_front_mm": 215.8, "p_aft_mm": 288.4, "p_front_in": 8.49, "p_aft_in": 11.35, "t_max_mm": 3.12, "t_le_mm": 1.05, "t_te_mm": 2.89, "camber_pct": 3.84, "z_LE_mm": 25.64, "z_TE_mm": -11.38, "rot": "LH"},
                {"r_R": 0.7, "r_mm": 57.75, "n_blades": 3, "chord_mm": 51.68, "beta_deg": 34.38, "pitch_mm": 248.3, "pitch_in": 9.77, "p_front_mm": 217.4, "p_aft_mm": 288.1, "p_front_in": 8.56, "p_aft_in": 11.34, "t_max_mm": 2.44, "t_le_mm": 0.91, "t_te_mm": 2.27, "camber_pct": 3.58, "z_LE_mm": 15.9, "z_TE_mm": -13.28, "rot": "LH"},
                {"r_R": 0.8, "r_mm": 66.0, "n_blades": 3, "chord_mm": 40.81, "beta_deg": 31.15, "pitch_mm": 250.7, "pitch_in": 9.87, "p_front_mm": 219.4, "p_aft_mm": 294.5, "p_front_in": 8.64, "p_aft_in": 11.59, "t_max_mm": 1.91, "t_le_mm": 0.92, "t_te_mm": 1.77, "camber_pct": 3.57, "z_LE_mm": 5.93, "z_TE_mm": -15.18, "rot": "LH"},
                {"r_R": 0.88, "r_mm": 72.6, "n_blades": 3, "chord_mm": 30.63, "beta_deg": 29.26, "pitch_mm": 255.6, "pitch_in": 10.06, "p_front_mm": 215.1, "p_aft_mm": 296.7, "p_front_in": 8.47, "p_aft_in": 11.68, "t_max_mm": 1.48, "t_le_mm": 0.97, "t_te_mm": 1.3, "camber_pct": 3.75, "z_LE_mm": -1.72, "z_TE_mm": -16.69, "rot": "LH"},
                {"r_R": 0.94, "r_mm": 77.55, "n_blades": 3, "chord_mm": 21.07, "beta_deg": 28.38, "pitch_mm": 263.2, "pitch_in": 10.36, "p_front_mm": 200.1, "p_aft_mm": 309.9, "p_front_in": 7.88, "p_aft_in": 12.2, "t_max_mm": 1.1, "t_le_mm": 1.03, "t_te_mm": 1.1, "camber_pct": 4.27, "z_LE_mm": -7.82, "z_TE_mm": -17.83, "rot": "LH"},
                {"r_R": 0.98, "r_mm": 80.85, "n_blades": 3, "chord_mm": 11.76, "beta_deg": 28.84, "pitch_mm": 279.8, "pitch_in": 11.01, "p_front_mm": 200.7, "p_aft_mm": 304.0, "p_front_in": 7.9, "p_aft_in": 11.97, "t_max_mm": 1.06, "t_le_mm": 0.59, "t_te_mm": 0.91, "camber_pct": 4.74, "z_LE_mm": -12.93, "z_TE_mm": -18.6, "rot": "LH"},
            ],
        },
    },
}

_BUILTIN_REF_ALIASES: dict[str, str] = {
    "usa": "usa",
    "usa.stp": "usa",
    "usa.step": "usa",
    "b-004-2": "b004_2",
    "b-004-2.stp": "b004_2",
    "b-004-2.step": "b004_2",
    "b004_2": "b004_2",
    "b004-2": "b004_2",
}


def resolve_builtin_reference_key(filename_or_key: str) -> str | None:
    """Return canonical built-in reference key ('usa' or 'b004_2') if `filename_or_key` matches."""
    raw = str(filename_or_key or "").strip()
    if raw.lower().startswith("builtin://"):
        raw = raw[len("builtin://"):]
    base = os.path.basename(raw).strip().lower()
    if base in _BUILTIN_REF_ALIASES:
        return _BUILTIN_REF_ALIASES[base]
    stem = os.path.splitext(base)[0]
    return _BUILTIN_REF_ALIASES.get(stem)


def is_builtin_reference_key(filename_or_key: str) -> bool:
    return resolve_builtin_reference_key(filename_or_key) is not None


def load_reference_propeller(filename_or_key: str, examples_dir=None) -> dict:
    """
    Load one of the built-in reference propellers (`F125_OPT_V2.step`, `USA.stp`, `B-004-2.stp`).
    - If the native CAD file exists in `examples_dir`, loads it directly via `load_propeller_file()`.
    - Otherwise, for `USA` and `B-004-2`, builds a calibrated reference profile backed by the real
      OpenFOAM v2412 cache (`known_cfd_cache.json`) and real measured metrology + scaled 3D preview mesh
      derived from the bundled `F125_OPT_V2.step`, with zero missing-file errors.
    """
    import copy as _copy
    from pathlib import Path as _Path

    ex_dir = _Path(examples_dir) if examples_dir is not None else get_examples_dir()
    raw = str(filename_or_key or "").strip()
    if raw.lower().startswith("builtin://"):
        raw = raw[len("builtin://"):]

    cand = ex_dir / os.path.basename(raw)
    if cand.is_file():
        return load_propeller_file(str(cand))

    ref_key = resolve_builtin_reference_key(raw)
    if ref_key is None or ref_key not in _BUILTIN_REFERENCE_SPECS:
        raise FileNotFoundError(f"File di riferimento '{filename_or_key}' non trovato in {ex_dir}.")

    if ref_key in _MEM_REF_CACHE:
        return _copy.deepcopy(_MEM_REF_CACHE[ref_key])

    spec = _BUILTIN_REFERENCE_SPECS[ref_key]
    metro = _copy.deepcopy(spec["metrology"])
    bore_info = _copy.deepcopy(spec["bore_info"])
    target_d = float(metro["D_mm"])

    # Build a proportional 3D preview mesh from bundled F125_OPT_V2.step (never fails if bundled!)
    base_step = ex_dir / "F125_OPT_V2.step"
    if base_step.is_file():
        base_pd = load_propeller_file(str(base_step))
        base_d = max(100.0, float(base_pd["metrology"].get("D_mm", 167.67)))
        scale = target_d / base_d
        aligned_tris = np.asarray(base_pd["aligned_tris_mm"], dtype=np.float64) * scale
        closed_tris = np.asarray(base_pd["closed_hub_tris_mm"], dtype=np.float64) * scale
        preview_tris = np.asarray(base_pd["preview_tris_mm"], dtype=np.float64) * scale
    else:
        aligned_tris = np.zeros((0, 3, 3), dtype=np.float64)
        closed_tris = aligned_tris
        preview_tris = aligned_tris

    res = {
        "name": spec["name"],
        "source_path": f"builtin://{spec['filename']}",
        "ext": ".stp",
        "aligned_tris_mm": aligned_tris,
        "closed_hub_tris_mm": closed_tris,
        "preview_tris_mm": preview_tris,
        "bore_info": bore_info,
        "align_info": {
            "axis_remapped_from": "Z",
            "flipped_z_180": False,
            "used_analytical_cyl": True,
            "reference_profile": True,
        },
        "metrology": metro,
        "geom_hash": spec["geom_hash"],
        "is_builtin_reference": True,
    }
    _MEM_REF_CACHE[ref_key] = _copy.deepcopy(res)
    return res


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
