"""
Physics & Race-Engineering Simulation Suite for UIM Formula 125 Hydro GP.
"""
from .boat_engine import Engine125Model, F125HullModel, lower_unit_lift_drag
from .prop_model import PropellerPhysicsModel, estimate_point_from_geometry, disk_submerged_fraction
from .lap_simulator import (
    build_circuit_profile,
    simulate_straight_pull,
    simulate_circuit_lap,
    run_full_physics_suite,
)
from .diagnostics import generate_diagnosis

__all__ = [
    "Engine125Model",
    "F125HullModel",
    "lower_unit_lift_drag",
    "PropellerPhysicsModel",
    "estimate_point_from_geometry",
    "disk_submerged_fraction",
    "build_circuit_profile",
    "simulate_straight_pull",
    "simulate_circuit_lap",
    "run_full_physics_suite",
    "generate_diagnosis",
]
