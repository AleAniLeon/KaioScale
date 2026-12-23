"""STL & CAD export helpers."""
import os
import re
import shutil
import numpy as np

from .hub_closer import write_binary_stl_mm, plug_hub_bore_tris
from .parametric_builder import generate_parametric_propeller, DEFAULT_OPT_PARAMS


def canonical_opt_stem(name: str) -> str:
    """Return canonical non-compounding optimization stem (never '..._OPT_OPT')."""
    clean = re.sub(r"(?:_F125|_OPT)+$", "", str(name or "Prop").strip(), flags=re.IGNORECASE)
    clean = re.sub(r"\s+", "_", clean) or "Prop"
    return f"{clean}_OPT"


def export_aligned_stl(prop_data: dict, out_stl_path: str, close_hub: bool = False) -> str:
    """Export aligned propeller STL in mm (optionally closed-hub for CFD inspection)."""
    tris = prop_data["closed_hub_tris_mm"] if close_hub else prop_data["aligned_tris_mm"]
    name = prop_data.get("name", "Propeller")
    write_binary_stl_mm(tris, out_stl_path, header_text=f"KaioScale Aligned {name} (mm)")
    return out_stl_path


def build_optimized_params_from_metrology(metro: dict, target_rpm_eng: float = 14000.0, actual_rpm_eng: float | None = None) -> dict:
    """
    Compute bounded, non-compounding parametric adjustments based on measured metrology and engine behavior.
    Matches the validated F125_OPT_V2 target geometry & pitch/cup tuning recommendations.
    """
    p = dict(DEFAULT_OPT_PARAMS)
    p["PROP_NAME"] = canonical_opt_stem(str(metro.get("label", "Prop")))
    # Preserve user's hub bore & diameter if close to racing F125 spec (clamped to valid hydro envelope)
    hub_bore = float(metro.get("hub_bore_mm", 0.0) or 0.0)
    if 10.0 < hub_bore < 24.0:
        p["HUB_BORE_MM"] = round(hub_bore, 2)
    diam = float(metro.get("D_mm", 0.0) or 0.0)
    if 155.0 <= diam <= 178.0:
        p["DIAMETER_MM"] = round(max(166.5, min(170.0, diam)), 1)

    # Bounded pitch/cup adjustment around calibrated F125_OPT_V2 baseline so repeated runs cannot diverge
    if actual_rpm_eng is not None and actual_rpm_eng > 10000:
        if actual_rpm_eng > 14250:
            over = min(0.14, (actual_rpm_eng - 14000.0) / 3600.0)
            p["PITCH_ENTRY_07_MM"] = round(max(236.0, min(266.0, 246.0 * (1.0 + 0.5 * over))), 1)
            p["PITCH_CUP_MM"] = round(max(20.0, min(38.0, 28.0 + 90.0 * over)), 1)
        elif actual_rpm_eng < 13650:
            under = min(0.10, (14000.0 - actual_rpm_eng) / 4000.0)
            p["PITCH_ENTRY_07_MM"] = round(max(236.0, min(266.0, 246.0 * (1.0 - 0.35 * under))), 1)
            p["PITCH_CUP_MM"] = round(max(20.0, min(38.0, 28.0 - 65.0 * under)), 1)
    return p
