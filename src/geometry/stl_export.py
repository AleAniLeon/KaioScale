"""STL export helper for KaioScale (aligned canonical +Z LH mesh)."""
from .hub_closer import write_binary_stl_mm


def export_aligned_stl(prop_data: dict, out_stl_path: str, close_hub: bool = False) -> str:
    """Export aligned propeller STL in mm (optionally closed-hub for CFD inspection)."""
    tris = prop_data["closed_hub_tris_mm"] if close_hub else prop_data["aligned_tris_mm"]
    name = prop_data.get("name", "Propeller")
    write_binary_stl_mm(tris, out_stl_path, header_text=f"KaioScale Aligned {name} (mm)")
    return out_stl_path
