"""
KaioScale Independent Telemetry Acquisition, Storage & Lap Analysis Module.

Strictly decoupled from CFD (`src/cfd/`), propeller CAD (`src/geometry/`), and F125
propeller simulation (`src/physics/`). Persists all data inside `<data_root>/telemetry/`.
"""
from .models import (
    CHANNEL_CATEGORY_LABELS_IT,
    TelemetryChannel,
    TelemetryLap,
    TelemetrySession,
    classify_channel,
    format_lap_time,
)
from .parsers import TelemetryParseError, parse_telemetry_file, supported_telemetry_extensions

__all__ = [
    "CHANNEL_CATEGORY_LABELS_IT",
    "TelemetryChannel",
    "TelemetryLap",
    "TelemetrySession",
    "TelemetryParseError",
    "classify_channel",
    "format_lap_time",
    "parse_telemetry_file",
    "supported_telemetry_extensions",
]
