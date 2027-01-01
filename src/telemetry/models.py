"""
Core data structures and channel classification for KaioScale Telemetry.
Only real measured channels present in imported sessions are represented.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import numpy as np


CHANNEL_CATEGORY_LABELS_IT: dict[str, str] = {
    "speed": "Velocità",
    "rpm": "Motore / RPM",
    "gps": "GPS & Posizione",
    "acceleration": "Accelerazione / IMU",
    "temperature": "Temperature",
    "pressure": "Pressioni",
    "analog": "Sensori Analogici / Voltaggi",
    "math": "Funzioni Calcolate",
    "other": "Altri Canali",
}

CHANNEL_CATEGORY_ORDER: tuple[str, ...] = (
    "speed",
    "rpm",
    "math",
    "acceleration",
    "temperature",
    "pressure",
    "analog",
    "gps",
    "other",
)


def classify_channel(name: str, unit: str = "") -> str:
    """Categorize a real telemetry channel based on its name and physical unit."""
    nm = (name or "").strip().lower()
    un = (unit or "").strip().lower()

    if any(k in nm for k in ("latitude", "longitude", "altitude", "satellit", "gps_fix", "gps_pdop", "gps_itow", "gps_week", "heading")):
        return "gps"
    if "speed" in nm or "velocit" in nm or nm in ("v", "vel", "vel_gps") or un in ("km/h", "mph", "m/s", "kn"):
        if "acc" not in nm:
            return "speed"
    if "rpm" in nm or "giri" in nm or un in ("rpm", "krpm"):
        return "rpm"
    if (
        "acc" in nm
        or "gyro" in nm
        or "yaw" in nm
        or "pitch" in nm
        or "roll" in nm
        or "grip" in nm
        or un in ("g", "m/s2", "m/s^2", "deg/s", "rad/s")
    ):
        return "acceleration"
    if (
        "temp" in nm
        or "egt" in nm
        or "cht" in nm
        or "h2o" in nm
        or "water" in nm
        or "oil" in nm
        or "exhaust" in nm
        or "ect" in nm
        or nm in ("wt", "t1", "t2", "cat1")
        or un in ("c", "°c", "f", "°f", "k")
    ):
        return "temperature"
    if "press" in nm or "brk" in nm or "brake" in nm or "baro" in nm or nm in ("map",) or un in ("bar", "psi", "kpa", "mbar", "pa"):
        return "pressure"
    if (
        "volt" in nm
        or "batt" in nm
        or "throttle" in nm
        or "tps" in nm
        or "pps" in nm
        or "steer" in nm
        or "shock" in nm
        or "pot" in nm
        or "lambda" in nm
        or "afr" in nm
        or "analog" in nm
        or "ch_" in nm
        or un in ("v", "mv", "%", "mm", "deg", "lambda", "a")
    ):
        return "analog"
    if "gps" in nm:
        return "gps"
    return "other"


def format_lap_time(seconds: float | None) -> str:
    """Format a lap duration in seconds as `M:SS.mmm` or `SS.mmm`."""
    if seconds is None or not math.isfinite(float(seconds)) or seconds < 0:
        return "—"
    total_ms = int(round(float(seconds) * 1000.0))
    mins, rem_ms = divmod(total_ms, 60_000)
    secs = rem_ms / 1000.0
    if mins > 0:
        return f"{mins}:{secs:06.3f}"
    return f"{secs:.3f} s"


def format_delta_time(delta_s: float | None) -> str:
    """Format a delta time in seconds with explicit sign (`-0.234 s` / `+0.412 s`)."""
    if delta_s is None or not math.isfinite(float(delta_s)):
        return "—"
    return f"{float(delta_s):+.3f} s"


@dataclass
class TelemetryChannel:
    """Single real telemetry channel with its native timestamp vector and physical values."""

    name: str
    unit: str
    time_s: np.ndarray
    values: np.ndarray
    category: str = ""
    sample_rate_hz: float = 0.0
    interpolate: bool = True
    dec_pts: int = 2
    source_name: str = ""

    def __post_init__(self) -> None:
        self.time_s = np.asarray(self.time_s, dtype=np.float64)
        self.values = np.asarray(self.values, dtype=np.float64)
        if not self.category:
            self.category = classify_channel(self.name, self.unit)
        if self.sample_rate_hz <= 0.0 and len(self.time_s) >= 2:
            dt = np.diff(self.time_s)
            pos = dt[dt > 1e-6]
            if len(pos) > 0:
                med = float(np.median(pos))
                if med > 0:
                    self.sample_rate_hz = round(1.0 / med, 2)

    @property
    def sample_count(self) -> int:
        return int(len(self.values))

    def finite_stats(self) -> tuple[float | None, float | None, float | None]:
        """Return `(min, max, mean)` over finite samples, or `(None, None, None)` if none."""
        if len(self.values) == 0:
            return None, None, None
        fin = self.values[np.isfinite(self.values)]
        if len(fin) == 0:
            return None, None, None
        return float(np.min(fin)), float(np.max(fin)), float(np.mean(fin))


@dataclass
class TelemetryLap:
    """Single lap within a telemetry session."""

    lap_number: int
    start_s: float
    end_s: float
    duration_s: float
    label: str = ""
    lap_type: str = "full"  # "full" | "out" | "in"
    is_valid: bool = True
    sector_times_s: list[float] = field(default_factory=list)
    max_speed_kmh: float | None = None
    avg_speed_kmh: float | None = None
    max_rpm: float | None = None

    def __post_init__(self) -> None:
        if not self.label:
            if self.lap_type == "out":
                self.label = f"Giro {self.lap_number} (Uscita)"
            elif self.lap_type == "in":
                self.label = f"Giro {self.lap_number} (Rientro)"
            else:
                self.label = f"Giro {self.lap_number}"


@dataclass
class TelemetrySession:
    """Complete telemetry recording session with metadata, laps, and native-rate channels."""

    session_id: str
    name: str
    source_format: str
    original_filename: str
    folder: str = ""
    driver: str = ""
    date_str: str = ""
    time_str: str = ""
    track: str = ""
    vehicle: str = ""
    device: str = ""
    notes: str = ""
    stored_original_path: str = ""
    duration_s: float = 0.0
    has_gps: bool = False
    start_finish_latlon: tuple[float, float] | None = None
    channels: dict[str, TelemetryChannel] = field(default_factory=dict)
    laps: list[TelemetryLap] = field(default_factory=list)
    metadata: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    created_at: str = ""

    def best_lap(self) -> TelemetryLap | None:
        full_laps = [lp for lp in self.laps if lp.lap_type == "full" and lp.is_valid and lp.duration_s > 1.0]
        candidates = full_laps or [lp for lp in self.laps if lp.is_valid and lp.duration_s > 0.5]
        if not candidates:
            return None
        return min(candidates, key=lambda lp: lp.duration_s)

    def find_speed_channel(self) -> TelemetryChannel | None:
        preferred = ("GPS Speed", "GPS Velocità", "Speed", "Velocità", "Vehicle Speed", "WheelSpeed")
        for key in preferred:
            if key in self.channels:
                return self.channels[key]
        for ch in self.channels.values():
            if ch.category == "speed":
                return ch
        return None

    def find_rpm_channel(self) -> TelemetryChannel | None:
        preferred = ("RPM", "Engine RPM", "Giri Motore")
        for key in preferred:
            if key in self.channels:
                return self.channels[key]
        for ch in self.channels.values():
            if ch.category == "rpm":
                return ch
        return None

    def find_gps_lat_lon(self) -> tuple[TelemetryChannel | None, TelemetryChannel | None]:
        lat = None
        lon = None
        for name, ch in self.channels.items():
            low = name.lower()
            if lat is None and ("latitude" in low or low in ("lat", "gps_lat", "gps lat")):
                lat = ch
            elif lon is None and ("longitude" in low or low in ("lon", "lng", "gps_lon", "gps lon")):
                lon = ch
        return lat, lon
