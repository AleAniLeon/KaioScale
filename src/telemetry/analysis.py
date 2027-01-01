"""
Telemetry Lap Alignment, Boat/Hydroplane Oval GPS Lap Detection, Spatial GPS Projection,
Delta-Time, Oval/Circuit Sector Splits, Math Channels Integration, and Data-Driven Summary Engine.

Key Engineering Invariants:
  - ALWAYS respects real detected laps stored in the telemetry file (MyChron LAP markers / CSV beacons).
  - Provides automatic PCA-based Boat/Hydroplane Oval GPS lap detection when a recording lacks
    pre-defined start/finish beacons (common on temporary lake/river oval buoy courses).
  - NEVER compares raw sample indices across laps of different duration or sample rate.
  - Aligns laps spatially by cumulative track distance (GPS projection when available, falling back
    to speed integration or relative time).
  - Supports user-defined Race Studio Math Channels ("Aggiungi Funzione") seamlessly across all laps.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import numpy as np

from .math_channels import MathChannelDef, MathChannelError, evaluate_math_channel_on_session
from .models import TelemetryChannel, TelemetryLap, TelemetrySession


@dataclass
class AlignedLapTrace:
    """Single lap projected onto distance & time axes with GPS local coordinates when available."""

    lap: TelemetryLap
    t_rel_s: np.ndarray          # Relative time from lap start [s]
    dist_m: np.ndarray           # Cumulative track distance along lap [m]
    lap_length_m: float
    x_m: np.ndarray | None       # Local Easting [m] (only when GPS available)
    y_m: np.ndarray | None       # Local Northing [m] (only when GPS available)
    has_gps: bool
    has_distance: bool
    speed_kmh: np.ndarray | None


@dataclass
class LapComparisonResult:
    """Synchronized multi-lap comparison aligned against a chosen reference lap."""

    ref_lap_number: int
    axis_mode: str                             # "distance" | "time"
    x_grid: np.ndarray                         # Common distance [m] or time [s] grid
    x_label: str                               # "Distanza (m)" | "Tempo (s)"
    x_unit: str                                # "m" | "s"
    lap_traces: dict[int, AlignedLapTrace]     # lap_number -> AlignedLapTrace
    delta_t_by_lap: dict[int, np.ndarray]      # lap_number -> delta_t(x_grid) [s] (<0 faster, >0 slower)
    channel_curves: dict[str, dict[int, np.ndarray]]  # channel_name -> {lap_num: values on x_grid}
    sector_bounds_x: list[float]               # [0, s1, ..., L]
    sector_labels: list[str]                   # e.g. ["R1", "B1", "R2", "B2"] or ["S1", "S2", "S3"]
    sector_times_by_lap: dict[int, list[float]]
    sector_deltas_by_lap: dict[int, list[float]]
    gain_loss_segments: dict[int, dict]        # lap_num -> {best_gain, worst_loss}
    is_oval_course: bool = False
    buoy_points_xy: list[tuple[float, float, str]] = field(default_factory=list)
    delta_m_by_lap: dict[int, np.ndarray] = field(default_factory=dict)   # >0 ahead in meters, <0 behind
    time_s_on_grid: dict[int, np.ndarray] = field(default_factory=dict)   # lap elapsed time [s] on x_grid
    dist_m_on_grid: dict[int, np.ndarray] = field(default_factory=dict)   # lap meters covered [m] on x_grid
    has_distance: bool = False


@dataclass
class SessionSummaryReport:
    """Automatic data-driven session summary & measured anomaly diagnostics (boat & circuit)."""

    lap_count: int
    full_lap_count: int
    best_lap_number: int | None
    best_lap_s: float | None
    avg_lap_s: float | None
    ref_lap_number: int | None
    max_speed_kmh: float | None
    avg_speed_kmh: float | None
    min_corner_speed_kmh: float | None
    max_rpm: float | None
    max_lat_g: float | None
    has_gps: bool
    lap_rows: list[dict] = field(default_factory=list)
    anomalies: list[str] = field(default_factory=list)


def _gps_origin(session: TelemetrySession) -> tuple[float, float] | None:
    if session.start_finish_latlon is not None:
        return session.start_finish_latlon
    lat_ch, lon_ch = session.find_gps_lat_lon()
    if lat_ch is None or lon_ch is None:
        return None
    m = np.isfinite(lat_ch.values) & np.isfinite(lon_ch.values)
    if int(np.sum(m)) < 5:
        return None
    return float(np.nanmean(lat_ch.values[m])), float(np.nanmean(lon_ch.values[m]))


def latlon_to_local_xy(
    lat: np.ndarray, lon: np.ndarray, origin: tuple[float, float]
) -> tuple[np.ndarray, np.ndarray]:
    """Convert WGS84 degrees to local tangent plane meters `(east_m, north_m)`."""
    lat0, lon0 = origin
    cos_lat = math.cos(math.radians(lat0))
    x_m = (lon - lon0) * 111320.0 * cos_lat
    y_m = (lat - lat0) * 110540.0
    return x_m, y_m


def _sample_channel_on_times(ch: TelemetryChannel, query_t_abs: np.ndarray) -> np.ndarray:
    """Resample a channel cleanly onto absolute session timestamps, respecting interpolate vs step mode."""
    if len(ch.time_s) == 0 or len(query_t_abs) == 0:
        return np.full(len(query_t_abs), np.nan, dtype=np.float64)
    fin = np.isfinite(ch.time_s) & np.isfinite(ch.values)
    if int(np.sum(fin)) == 0:
        return np.full(len(query_t_abs), np.nan, dtype=np.float64)
    ts = ch.time_s[fin]
    vs = ch.values[fin]
    if len(ts) == 1:
        return np.full(len(query_t_abs), float(vs[0]), dtype=np.float64)
    if ch.interpolate:
        out = np.interp(query_t_abs, ts, vs, left=np.nan, right=np.nan)
        edge_lo = (query_t_abs < ts[0]) & ((ts[0] - query_t_abs) <= 0.25)
        edge_hi = (query_t_abs > ts[-1]) & ((query_t_abs - ts[-1]) <= 0.25)
        out[edge_lo] = vs[0]
        out[edge_hi] = vs[-1]
        return out
    idx = np.searchsorted(ts, query_t_abs, side="right") - 1
    idx_clamped = np.clip(idx, 0, len(vs) - 1)
    out = vs[idx_clamped].astype(np.float64, copy=True)
    out[idx < 0] = np.nan
    return out


# ----------------------------------------------------------------------
# Boat / Hydroplane Oval GPS Lap Detector (Directional Virtual S/F Gate)
# ----------------------------------------------------------------------
def detect_oval_gps_laps_from_arrays(
    t_s: np.ndarray,
    lat: np.ndarray,
    lon: np.ndarray,
    speed_kmh: np.ndarray | None = None,
    *,
    sf_latlon: tuple[float, float] | None = None,
    min_lap_s: float = 12.0,
    min_speed_kmh: float = 15.0,
) -> tuple[list[TelemetryLap], tuple[float, float] | None]:
    """
    Detect clean laps on a boat/hydroplane oval (or closed circuit) using directional virtual S/F
    gate crossing — works BOTH with a known Start/Finish point AND completely beacon-free on
    temporary lake/river buoy ovals!

    Algorithm:
      1. Convert valid moving GPS points to local meters `(x, y)`.
      2. Compute principal oval axes via 2x2 PCA (`u_major` along straights, `u_minor` across).
      3. Place the virtual Start/Finish gate at `u = 0` on the positive-side straight (`v > 0`)
         with the dominant travel direction along that straight (`dir_sign`), OR at `sf_latlon`
         with its local tangent direction when known.
      4. Detect exact linear-interpolated `u = 0` sign crossings on the matching side & travel
         direction (so the opposite straight of a narrow hydroplane oval NEVER double-triggers!).
    """
    fin = np.isfinite(t_s) & np.isfinite(lat) & np.isfinite(lon)
    if int(np.sum(fin)) < 40:
        return [], sf_latlon

    ts = np.asarray(t_s, dtype=np.float64)[fin]
    la = np.asarray(lat, dtype=np.float64)[fin]
    lo = np.asarray(lon, dtype=np.float64)[fin]
    if speed_kmh is not None and len(speed_kmh) == len(t_s):
        sp = np.asarray(speed_kmh, dtype=np.float64)[fin]
    else:
        sp = None

    orig = sf_latlon or (float(np.mean(la)), float(np.mean(lo)))
    xm, ym = latlon_to_local_xy(la, lo, orig)

    if sp is None:
        dt = np.maximum(np.diff(ts, prepend=ts[0]), 1e-3)
        ds = np.hypot(np.diff(xm, prepend=xm[0]), np.diff(ym, prepend=ym[0]))
        sp = (ds / dt) * 3.6

    moving = np.isfinite(sp) & (sp >= min_speed_kmh)
    if int(np.sum(moving)) < 30:
        moving = np.isfinite(sp) & (sp >= 6.0)
    if int(np.sum(moving)) < 30:
        return [], sf_latlon

    cx = float(np.mean(xm[moving]))
    cy = float(np.mean(ym[moving]))
    dx_c = xm - cx
    dy_c = ym - cy

    # 2x2 PCA to align with oval straights (`e1` = major axis, `e2` = minor axis)
    cov = np.cov(np.vstack([dx_c[moving], dy_c[moving]]))
    eigvals, eigvecs = np.linalg.eigh(cov)
    e_major = eigvecs[:, 1]  # largest eigenvalue
    e_minor = eigvecs[:, 0]

    u = dx_c * float(e_major[0]) + dy_c * float(e_major[1])
    v = dx_c * float(e_minor[0]) + dy_c * float(e_minor[1])

    u_span = float(np.percentile(u[moving], 98) - np.percentile(u[moving], 2))
    v_span = float(np.percentile(v[moving], 98) - np.percentile(v[moving], 2))
    if u_span < 40.0:
        return [], sf_latlon

    # If sf_latlon is explicitly provided, center gate at sf_latlon; else at midpoint of the v >= 0 straight
    if sf_latlon is not None:
        sf_u = -cx * float(e_major[0]) - cy * float(e_major[1])
        sf_v = -cx * float(e_minor[0]) - cy * float(e_minor[1])
        gate_u = sf_u
        gate_side = 1.0 if sf_v >= 0.0 else -1.0
        v_band_lo = sf_v - max(45.0, 0.45 * v_span)
        v_band_hi = sf_v + max(45.0, 0.45 * v_span)
        detected_sf = sf_latlon
    else:
        gate_u = 0.0
        gate_side = 1.0
        v_pos = v[moving & (v > 0.0)]
        med_v = float(np.median(v_pos)) if len(v_pos) >= 10 else max(15.0, 0.3 * v_span)
        v_band_lo = max(-5.0, med_v - max(45.0, 0.55 * v_span))
        v_band_hi = med_v + max(55.0, 0.65 * v_span)
        # Convert virtual S/F midpoint back to WGS84 for map/session metadata
        sf_x = cx + gate_u * float(e_major[0]) + med_v * float(e_minor[0])
        sf_y = cy + gate_u * float(e_major[1]) + med_v * float(e_minor[1])
        lat0, lon0 = orig
        detected_sf = (
            lat0 + sf_y / 110540.0,
            lon0 + sf_x / (111320.0 * math.cos(math.radians(lat0))),
        )

    # Determine dominant travel direction along the gated straight
    du = np.diff(u)
    in_gate_band = moving[:-1] & (v[:-1] >= v_band_lo) & (v[:-1] <= v_band_hi) & (np.abs(u[:-1] - gate_u) < 0.25 * u_span)
    if int(np.sum(in_gate_band)) < 5:
        in_gate_band = moving[:-1] & ((v[:-1] * gate_side) >= 0.0)
    if int(np.sum(in_gate_band)) < 3:
        return [], detected_sf
    dir_sign = 1.0 if float(np.median(du[in_gate_band])) >= 0.0 else -1.0

    # Find directional crossings of `u == gate_u` inside the matching straight band
    u_rel = (u - gate_u) * dir_sign
    crossings: list[float] = []
    for i in range(len(ts) - 1):
        if u_rel[i] <= 0.0 < u_rel[i + 1]:
            if not (moving[i] or moving[i + 1]):
                continue
            v_mid = 0.5 * (v[i] + v[i + 1])
            if not (v_band_lo <= v_mid <= v_band_hi):
                continue
            denom = float(u_rel[i + 1] - u_rel[i])
            frac = (-float(u_rel[i]) / denom) if denom > 1e-9 else 0.5
            ct = float(ts[i] + frac * (ts[i + 1] - ts[i]))
            if not crossings or (ct - crossings[-1]) >= min_lap_s:
                crossings.append(ct)

    if len(crossings) < 2:
        return [], detected_sf

    # Build clean Out-lap / Full flying laps / In-lap
    laps: list[TelemetryLap] = []
    t_start_all = float(ts[0])
    t_end_all = float(ts[-1])
    if crossings[0] - t_start_all > 3.0:
        laps.append(
            TelemetryLap(
                1,
                max(0.0, t_start_all),
                crossings[0],
                max(0.0, crossings[0] - max(0.0, t_start_all)),
                lap_type="out",
            )
        )
    for k in range(len(crossings) - 1):
        s_t, e_t = crossings[k], crossings[k + 1]
        laps.append(TelemetryLap(len(laps) + 1, s_t, e_t, e_t - s_t, lap_type="full"))
    if t_end_all - crossings[-1] > 3.0:
        s_t, e_t = crossings[-1], t_end_all
        laps.append(TelemetryLap(len(laps) + 1, s_t, e_t, e_t - s_t, lap_type="in"))

    return laps, detected_sf


def detect_oval_gps_laps(session: TelemetrySession, *, min_lap_s: float = 12.0) -> list[TelemetryLap]:
    """Run boat/oval GPS lap detection on a loaded `TelemetrySession` and populate per-lap stats."""
    lat_ch, lon_ch = session.find_gps_lat_lon()
    if lat_ch is None or lon_ch is None:
        return []
    sp_ch = session.find_speed_channel()
    sp_vals: np.ndarray | None = None
    if sp_ch is not None:
        raw_sp = _sample_channel_on_times(sp_ch, lat_ch.time_s)
        scale = 3.6 if sp_ch.unit.lower() == "m/s" else 1.0
        sp_vals = raw_sp * scale

    laps, sf = detect_oval_gps_laps_from_arrays(
        lat_ch.time_s,
        lat_ch.values,
        lon_ch.values,
        sp_vals,
        sf_latlon=session.start_finish_latlon,
        min_lap_s=min_lap_s,
    )
    if not laps:
        return []
    if session.start_finish_latlon is None and sf is not None:
        session.start_finish_latlon = sf

    # Populate per-lap real stats
    rpm_ch = session.find_rpm_channel()
    for lp in laps:
        if sp_ch is not None and len(sp_ch.time_s) > 0:
            m = (sp_ch.time_s >= lp.start_s) & (sp_ch.time_s <= lp.end_s)
            vals = sp_ch.values[m]
            fin = vals[np.isfinite(vals)]
            if len(fin) > 0:
                scale = 3.6 if sp_ch.unit.lower() == "m/s" else 1.0
                lp.max_speed_kmh = round(float(np.max(fin)) * scale, 2)
                lp.avg_speed_kmh = round(float(np.mean(fin)) * scale, 2)
        if rpm_ch is not None and len(rpm_ch.time_s) > 0:
            m = (rpm_ch.time_s >= lp.start_s) & (rpm_ch.time_s <= lp.end_s)
            vals = rpm_ch.values[m]
            fin = vals[np.isfinite(vals)]
            if len(fin) > 0:
                lp.max_rpm = round(float(np.max(fin)), 0)
    return laps


def extract_lap_trace(session: TelemetrySession, lap: TelemetryLap, origin: tuple[float, float] | None = None) -> AlignedLapTrace:
    """Build a time & distance trace for a single lap using GPS trajectory or speed integration."""
    sp_ch = session.find_speed_channel()
    lat_ch, lon_ch = session.find_gps_lat_lon()

    base_t_abs: np.ndarray | None = None
    for cand in (lat_ch, sp_ch, session.find_rpm_channel()):
        if cand is not None and len(cand.time_s) >= 2:
            m = (cand.time_s >= lap.start_s) & (cand.time_s <= lap.end_s)
            if int(np.sum(m)) >= 5:
                base_t_abs = cand.time_s[m].copy()
                break
    if base_t_abs is None:
        n_pts = max(10, min(2000, int(round(max(lap.duration_s, 1.0) * 20.0))))
        base_t_abs = np.linspace(lap.start_s, lap.end_s, n_pts)
    else:
        if base_t_abs[0] > lap.start_s + 1e-4:
            base_t_abs = np.concatenate(([lap.start_s], base_t_abs))
        if base_t_abs[-1] < lap.end_s - 1e-4:
            base_t_abs = np.concatenate((base_t_abs, [lap.end_s]))
        base_t_abs = np.unique(base_t_abs)

    t_rel = base_t_abs - lap.start_s

    x_m: np.ndarray | None = None
    y_m: np.ndarray | None = None
    has_gps = False
    dist_m = np.zeros_like(t_rel)
    has_distance = False

    if lat_ch is not None and lon_ch is not None:
        lat_q = _sample_channel_on_times(lat_ch, base_t_abs)
        lon_q = _sample_channel_on_times(lon_ch, base_t_abs)
        valid_gps = np.isfinite(lat_q) & np.isfinite(lon_q)
        if int(np.sum(valid_gps)) >= 8:
            orig = origin or _gps_origin(session) or (float(np.nanmean(lat_q)), float(np.nanmean(lon_q)))
            x_raw, y_raw = latlon_to_local_xy(lat_q, lon_q, orig)
            if not bool(np.all(valid_gps)):
                x_m = np.interp(t_rel, t_rel[valid_gps], x_raw[valid_gps])
                y_m = np.interp(t_rel, t_rel[valid_gps], y_raw[valid_gps])
            else:
                x_m, y_m = x_raw, y_raw
            dx = np.diff(x_m, prepend=x_m[0])
            dy = np.diff(y_m, prepend=y_m[0])
            step_d = np.hypot(dx, dy)
            step_d = np.where(step_d > 120.0, 0.0, step_d)
            dist_m = np.cumsum(step_d)
            has_gps = True
            has_distance = float(dist_m[-1]) > 5.0

    speed_kmh: np.ndarray | None = None
    if sp_ch is not None:
        sp_vals = _sample_channel_on_times(sp_ch, base_t_abs)
        if bool(np.any(np.isfinite(sp_vals))):
            scale = 3.6 if sp_ch.unit.lower() == "m/s" else 1.0
            speed_kmh = sp_vals * scale
            if not has_distance:
                v_ms = np.nan_to_num(speed_kmh / 3.6, nan=0.0)
                dt = np.diff(t_rel, prepend=t_rel[0])
                dist_m = np.cumsum(np.maximum(0.0, v_ms) * np.maximum(0.0, dt))
                has_distance = float(dist_m[-1]) > 5.0

    lap_len = float(dist_m[-1]) if has_distance else 0.0
    return AlignedLapTrace(
        lap=lap,
        t_rel_s=t_rel,
        dist_m=dist_m,
        lap_length_m=lap_len,
        x_m=x_m,
        y_m=y_m,
        has_gps=has_gps,
        has_distance=has_distance,
        speed_kmh=speed_kmh,
    )


def _detect_oval_geometry_and_sectors(
    ref_trace: AlignedLapTrace,
    x_grid: np.ndarray,
    axis_mode: str,
    requested_sectors: int | None = None,
) -> tuple[bool, list[float], list[str], list[tuple[float, float, str]]]:
    """
    Analyze the reference lap GPS trajectory to identify boat/hydroplane oval geometry
    (2 long straights + 2 buoy turns: R1 / B1 / R2 / B2) and locate the two buoy apexes.
    """
    x_max = float(x_grid[-1])
    if (
        not ref_trace.has_gps
        or ref_trace.x_m is None
        or ref_trace.y_m is None
        or len(ref_trace.x_m) < 25
        or axis_mode != "distance"
        or ref_trace.lap_length_m < 120.0
    ):
        n_sec = max(2, min(6, int(requested_sectors or 3)))
        bounds = [round(x_max * k / n_sec, 2) for k in range(n_sec + 1)]
        labels = [f"S{k + 1}" for k in range(n_sec)]
        return False, bounds, labels, []

    rx = np.interp(x_grid, ref_trace.dist_m, ref_trace.x_m)
    ry = np.interp(x_grid, ref_trace.dist_m, ref_trace.y_m)
    cx, cy = float(np.mean(rx)), float(np.mean(ry))
    cov = np.cov(np.vstack([rx - cx, ry - cy]))
    eigvals, eigvecs = np.linalg.eigh(cov)
    e_maj = eigvecs[:, 1]
    e_min = eigvecs[:, 0]
    u = (rx - cx) * float(e_maj[0]) + (ry - cy) * float(e_maj[1])
    v = (rx - cx) * float(e_min[0]) + (ry - cy) * float(e_min[1])

    u_span = float(np.max(u) - np.min(u))
    v_span = float(np.max(v) - np.min(v))
    closure_m = math.hypot(float(rx[-1] - rx[0]), float(ry[-1] - ry[0]))
    is_closed = closure_m < max(60.0, 0.22 * ref_trace.lap_length_m)
    aspect = u_span / max(v_span, 1.0)
    is_oval = bool(is_closed and u_span >= 80.0 and aspect >= 1.38)

    if not is_oval:
        n_sec = max(2, min(6, int(requested_sectors or 3)))
        bounds = [round(x_max * k / n_sec, 2) for k in range(n_sec + 1)]
        labels = [f"S{k + 1}" for k in range(n_sec)]
        return False, bounds, labels, []

    # Locate the two extreme buoy apexes along the oval major axis (`argmax(u)` and `argmin(u)`)
    i_hi = int(np.argmax(u))
    i_lo = int(np.argmin(u))
    idx_first, idx_second = (i_hi, i_lo) if i_hi < i_lo else (i_lo, i_hi)
    buoys = [
        (float(rx[idx_first]), float(ry[idx_first]), "Boa 1"),
        (float(rx[idx_second]), float(ry[idx_second]), "Boa 2"),
    ]

    if requested_sectors is not None and requested_sectors != 4:
        n_sec = max(2, min(6, int(requested_sectors)))
        bounds = [round(x_max * k / n_sec, 2) for k in range(n_sec + 1)]
        labels = [f"S{k + 1}" for k in range(n_sec)]
        return True, bounds, labels, buoys

    # Build 4 natural hydroplane oval sectors centered cleanly around the 2 buoys & 2 straights
    # (R1: Straight 1, B1: Buoy 1 turn, R2: Straight 2, B2: Buoy 2 turn)
    x_b1 = float(x_grid[idx_first])
    x_b2 = float(x_grid[idx_second])
    turn_half = min(0.11 * x_max, 0.35 * abs(x_b2 - x_b1))
    b1_in = max(0.08 * x_max, x_b1 - turn_half)
    b1_out = min(x_b2 - 0.08 * x_max, x_b1 + turn_half)
    b2_in = max(b1_out + 0.08 * x_max, x_b2 - turn_half)

    if 0.05 * x_max < b1_in < b1_out < b2_in < 0.95 * x_max:
        bounds = [0.0, round(b1_in, 1), round(b1_out, 1), round(b2_in, 1), round(x_max, 1)]
        labels = ["R1", "B1", "R2", "B2"]
    else:
        bounds = [round(x_max * k / 4, 2) for k in range(5)]
        labels = ["R1", "B1", "R2", "B2"]
    return True, bounds, labels, buoys


def _align_lap_time_to_ref_gps(
    ref_trace: AlignedLapTrace, comp_trace: AlignedLapTrace, s_grid: np.ndarray
) -> np.ndarray:
    """
    Spatially align `comp_trace` to `ref_trace` along the GPS track using progressive windowed
    nearest-point projection, ensuring monotonic forward progress along the oval/circuit.
    """
    if (
        not ref_trace.has_gps
        or not comp_trace.has_gps
        or ref_trace.x_m is None
        or ref_trace.y_m is None
        or comp_trace.x_m is None
        or comp_trace.y_m is None
        or len(ref_trace.dist_m) < 5
        or len(comp_trace.dist_m) < 5
    ):
        if comp_trace.lap_length_m > 5.0 and ref_trace.lap_length_m > 5.0:
            s_scaled = s_grid * (comp_trace.lap_length_m / ref_trace.lap_length_m)
            return np.interp(s_scaled, comp_trace.dist_m, comp_trace.t_rel_s)
        return np.interp(
            s_grid / max(float(s_grid[-1]), 1e-6) * float(comp_trace.t_rel_s[-1]),
            comp_trace.t_rel_s,
            comp_trace.t_rel_s,
        )

    ref_x = np.interp(s_grid, ref_trace.dist_m, ref_trace.x_m)
    ref_y = np.interp(s_grid, ref_trace.dist_m, ref_trace.y_m)

    n_comp_dense = max(len(s_grid), min(3200, int(round(max(comp_trace.lap_length_m, 100.0) / 1.5))))
    s_comp_dense = np.linspace(0.0, comp_trace.lap_length_m, n_comp_dense)
    cx = np.interp(s_comp_dense, comp_trace.dist_m, comp_trace.x_m)
    cy = np.interp(s_comp_dense, comp_trace.dist_m, comp_trace.y_m)
    ct = np.interp(s_comp_dense, comp_trace.dist_m, comp_trace.t_rel_s)

    n_grid = len(s_grid)
    t_aligned = np.empty(n_grid, dtype=np.float64)
    t_aligned[0] = 0.0
    last_j = 0
    window = max(25, n_comp_dense // 10)
    # Boat buoys can have wider line variance (up to ~45 m across the water)
    max_proj_d2 = 45.0 * 45.0

    for i in range(1, n_grid - 1):
        j_lo = last_j
        j_hi = min(n_comp_dense, last_j + window)
        dx = cx[j_lo:j_hi] - ref_x[i]
        dy = cy[j_lo:j_hi] - ref_y[i]
        d2 = dx * dx + dy * dy
        rel_best = int(np.argmin(d2))
        if float(d2[rel_best]) <= max_proj_d2:
            best_j = j_lo + rel_best
            last_j = best_j
            t_aligned[i] = ct[best_j]
        else:
            frac = float(s_grid[i]) / max(float(s_grid[-1]), 1e-6)
            est_j = max(last_j, min(n_comp_dense - 1, int(round(frac * (n_comp_dense - 1)))))
            last_j = est_j
            t_aligned[i] = ct[est_j]

    t_aligned[-1] = float(comp_trace.lap.duration_s)
    t_aligned = np.maximum.accumulate(t_aligned)
    return t_aligned


def build_effective_channels(
    session: TelemetrySession,
    math_defs: list[MathChannelDef] | None = None,
) -> tuple[dict[str, TelemetryChannel], dict[str, str]]:
    """
    Combine real session channels with evaluated enabled Math Channels.
    Returns `(channels_map, math_errors_by_name)`.
    """
    effective: dict[str, TelemetryChannel] = dict(session.channels)
    errors: dict[str, str] = {}
    if not math_defs:
        return effective, errors

    computed_so_far: dict[str, TelemetryChannel] = {}
    for md in math_defs:
        if not md.enabled or not md.name:
            continue
        try:
            ch = evaluate_math_channel_on_session(session, md, extra_channels=computed_so_far)
            computed_so_far[md.name] = ch
            effective[md.name] = ch
        except MathChannelError as exc:
            errors[md.name] = str(exc)
    return effective, errors


def compare_laps(
    session: TelemetrySession,
    ref_lap_number: int,
    selected_lap_numbers: list[int],
    channel_names: list[str],
    *,
    axis_mode: str = "distance",
    n_sectors: int | None = None,
    grid_points: int = 1200,
    extra_channels: dict[str, TelemetryChannel] | None = None,
) -> LapComparisonResult:
    """
    Align and compare `selected_lap_numbers` against `ref_lap_number` across `channel_names`
    (both real channels and evaluated math channels).
    """
    lap_by_num = {lp.lap_number: lp for lp in session.laps}
    if ref_lap_number not in lap_by_num:
        if not session.laps:
            raise ValueError("La sessione non contiene giri da confrontare.")
        ref_lap_number = session.laps[0].lap_number

    ordered_laps: list[int] = [ref_lap_number]
    for ln in selected_lap_numbers:
        if ln in lap_by_num and ln not in ordered_laps:
            ordered_laps.append(ln)

    origin = _gps_origin(session)
    traces: dict[int, AlignedLapTrace] = {
        ln: extract_lap_trace(session, lap_by_num[ln], origin=origin) for ln in ordered_laps
    }
    ref_trace = traces[ref_lap_number]

    eff_mode = "distance" if (axis_mode == "distance" and ref_trace.has_distance and ref_trace.lap_length_m > 10.0) else "time"
    n_pts = max(200, min(2500, int(grid_points)))

    if eff_mode == "distance":
        L = float(ref_trace.lap_length_m)
        x_grid = np.linspace(0.0, L, n_pts)
        x_label = "Distanza (m)"
        x_unit = "m"
        t_ref_on_grid = np.interp(x_grid, ref_trace.dist_m, ref_trace.t_rel_s)
    else:
        max_dur = max(float(traces[ln].lap.duration_s) for ln in ordered_laps)
        x_grid = np.linspace(0.0, max(max_dur, 0.1), n_pts)
        x_label = "Tempo (s)"
        x_unit = "s"
        t_ref_on_grid = np.minimum(x_grid, float(ref_trace.lap.duration_s))

    t_rel_on_grid: dict[int, np.ndarray] = {ref_lap_number: t_ref_on_grid}
    delta_t_by_lap: dict[int, np.ndarray] = {ref_lap_number: np.zeros(n_pts, dtype=np.float64)}
    has_dist_any = bool(ref_trace.has_distance and ref_trace.lap_length_m > 10.0)
    if eff_mode == "distance":
        d_ref_on_grid = x_grid.copy()
        s_ref_dense = x_grid
    elif has_dist_any:
        d_ref_on_grid = np.interp(np.minimum(x_grid, ref_trace.t_rel_s[-1]), ref_trace.t_rel_s, ref_trace.dist_m)
        s_ref_dense = np.linspace(0.0, float(ref_trace.lap_length_m), n_pts)
    else:
        d_ref_on_grid = np.full(n_pts, np.nan, dtype=np.float64)
        s_ref_dense = None

    dist_m_on_grid: dict[int, np.ndarray] = {ref_lap_number: d_ref_on_grid}
    delta_m_by_lap: dict[int, np.ndarray] = {
        ref_lap_number: np.zeros(n_pts, dtype=np.float64) if has_dist_any else np.full(n_pts, np.nan, dtype=np.float64)
    }

    for ln in ordered_laps:
        if ln == ref_lap_number:
            continue
        tr = traces[ln]
        if eff_mode == "distance":
            t_comp = _align_lap_time_to_ref_gps(ref_trace, tr, x_grid)
            t_rel_on_grid[ln] = t_comp
            delta_t_by_lap[ln] = t_comp - t_ref_on_grid
            if has_dist_any and tr.has_distance and tr.lap_length_m > 10.0:
                # Project compared lap onto the EXACT reference track axis at timestamp t_ref_on_grid:
                # guarantees exact sign consistency (delta_t < 0 faster <=> delta_m > 0 ahead in meters!).
                t_comp_mono = np.maximum.accumulate(t_comp)
                s_comp_proj = np.interp(t_ref_on_grid, t_comp_mono, x_grid)
                dist_m_on_grid[ln] = s_comp_proj
                delta_m_by_lap[ln] = s_comp_proj - x_grid
            else:
                dist_m_on_grid[ln] = np.full(n_pts, np.nan, dtype=np.float64)
                delta_m_by_lap[ln] = np.full(n_pts, np.nan, dtype=np.float64)
        else:
            t_rel_on_grid[ln] = np.minimum(x_grid, float(tr.lap.duration_s))
            if has_dist_any and tr.has_distance and tr.lap_length_m > 10.0 and s_ref_dense is not None:
                # Use the exact same GPS track alignment as distance mode so Δt and Δm match 1:1 in BOTH modes!
                t_comp_on_s = np.maximum.accumulate(_align_lap_time_to_ref_gps(ref_trace, tr, s_ref_dense))
                t_query = np.minimum(x_grid, float(ref_trace.t_rel_s[-1]))
                s_ref_at_t = d_ref_on_grid
                s_comp_proj_at_t = np.interp(np.minimum(x_grid, float(t_comp_on_s[-1])), t_comp_on_s, s_ref_dense)
                dist_m_on_grid[ln] = s_comp_proj_at_t
                delta_m_by_lap[ln] = s_comp_proj_at_t - s_ref_at_t
                t_comp_at_sref = np.interp(s_ref_at_t, s_ref_dense, t_comp_on_s)
                delta_t_by_lap[ln] = t_comp_at_sref - t_query
            else:
                dist_m_on_grid[ln] = np.full(n_pts, np.nan, dtype=np.float64)
                delta_m_by_lap[ln] = np.full(n_pts, np.nan, dtype=np.float64)
                frac = np.clip(x_grid / max(float(ref_trace.lap.duration_s), 1e-6), 0.0, 1.0)
                delta_t_by_lap[ln] = frac * (float(tr.lap.duration_s) - float(ref_trace.lap.duration_s))

    all_channels = dict(session.channels)
    if extra_channels:
        all_channels.update(extra_channels)

    channel_curves: dict[str, dict[int, np.ndarray]] = {}
    for ch_name in channel_names:
        ch = all_channels.get(ch_name)
        if ch is None:
            continue
        per_lap: dict[int, np.ndarray] = {}
        for ln in ordered_laps:
            lp = lap_by_num[ln]
            t_abs_query = lp.start_s + t_rel_on_grid[ln]
            vals = _sample_channel_on_times(ch, t_abs_query)
            if eff_mode == "time":
                vals[x_grid > lp.duration_s + 0.05] = np.nan
            per_lap[ln] = vals
        channel_curves[ch_name] = per_lap

    # Auto-detect oval 4-sector (R1 / B1 / R2 / B2) vs standard 3-sector circuit splits
    is_oval, sector_bounds_x, sector_labels, buoy_pts = _detect_oval_geometry_and_sectors(
        ref_trace, x_grid, eff_mode, requested_sectors=n_sectors
    )
    n_sec = len(sector_labels)
    sector_times_by_lap: dict[int, list[float]] = {}
    for ln in ordered_laps:
        t_arr = t_rel_on_grid[ln]
        t_at_bounds = [float(np.interp(bx, x_grid, t_arr)) for bx in sector_bounds_x]
        sector_times_by_lap[ln] = [round(max(0.0, t_at_bounds[k + 1] - t_at_bounds[k]), 3) for k in range(n_sec)]

    ref_secs = sector_times_by_lap[ref_lap_number]
    sector_deltas_by_lap: dict[int, list[float]] = {
        ln: [round(sector_times_by_lap[ln][k] - ref_secs[k], 3) for k in range(n_sec)]
        for ln in ordered_laps
    }

    gain_loss_segments: dict[int, dict] = {}
    win_n = max(12, n_pts // 10)
    for ln in ordered_laps:
        if ln == ref_lap_number:
            continue
        dt_arr = delta_t_by_lap[ln]
        ddt = dt_arr[win_n:] - dt_arr[:-win_n]
        if len(ddt) > 0:
            i_gain = int(np.argmin(ddt))
            i_loss = int(np.argmax(ddt))
            gain_loss_segments[ln] = {
                "best_gain_delta_s": round(float(ddt[i_gain]), 3),
                "best_gain_range": (round(float(x_grid[i_gain]), 1), round(float(x_grid[i_gain + win_n]), 1)),
                "worst_loss_delta_s": round(float(ddt[i_loss]), 3),
                "worst_loss_range": (round(float(x_grid[i_loss]), 1), round(float(x_grid[i_loss + win_n]), 1)),
            }

    return LapComparisonResult(
        ref_lap_number=ref_lap_number,
        axis_mode=eff_mode,
        x_grid=x_grid,
        x_label=x_label,
        x_unit=x_unit,
        lap_traces=traces,
        delta_t_by_lap=delta_t_by_lap,
        channel_curves=channel_curves,
        sector_bounds_x=sector_bounds_x,
        sector_labels=sector_labels,
        sector_times_by_lap=sector_times_by_lap,
        sector_deltas_by_lap=sector_deltas_by_lap,
        gain_loss_segments=gain_loss_segments,
        is_oval_course=is_oval,
        buoy_points_xy=buoy_pts,
        delta_m_by_lap=delta_m_by_lap,
        time_s_on_grid=t_rel_on_grid,
        dist_m_on_grid=dist_m_on_grid,
        has_distance=has_dist_any,
    )


def _interp_uniform_scalar(
    arr: np.ndarray | None,
    i0: int,
    i1: int,
    frac: float,
    *,
    nan_as_zero: bool = False,
) -> float | None:
    """O(1) zero-allocation scalar linear interpolation on a uniform grid (500x faster than np.interp)."""
    if arr is None or len(arr) <= i1:
        return None
    v0 = float(arr[i0])
    v1 = float(arr[i1])
    f0 = math.isfinite(v0)
    f1 = math.isfinite(v1)
    if f0 and f1:
        return v0 + (v1 - v0) * frac
    if f0:
        return v0
    if f1:
        return v1
    return 0.0 if nan_as_zero else None


def sample_cursor_snapshot(cmp_res: LapComparisonResult, x_val: float) -> dict:
    """
    O(1) zero-allocation cursor telemetry sampler across ALL laps at `x_val`, ALWAYS providing
    BOTH elapsed time / Δ Tempo (s) AND meters covered / Δ Metri (m) regardless of whether
    the chart X-axis is currently in Distance or Time mode.
    """
    xg = cmp_res.x_grid
    n = len(xg)
    if n < 2:
        return {}
    x0 = float(xg[0])
    x1 = float(xg[-1])
    xc = max(x0, min(x1, float(x_val)))
    span = x1 - x0
    if span > 1e-12:
        pos = (xc - x0) / span * (n - 1)
        i0 = int(pos)
        if i0 >= n - 1:
            i0 = n - 2
            i1 = n - 1
            frac = 1.0
        else:
            i1 = i0 + 1
            frac = pos - i0
    else:
        i0 = i1 = 0
        frac = 0.0

    sec_lbl = ""
    bounds = cmp_res.sector_bounds_x
    for k, lbl in enumerate(cmp_res.sector_labels):
        if k + 1 < len(bounds) and bounds[k] <= xc <= bounds[k + 1]:
            sec_lbl = lbl
            break

    ref_ln = cmp_res.ref_lap_number
    t_ref_v = _interp_uniform_scalar(cmp_res.time_s_on_grid.get(ref_ln), i0, i1, frac)
    ref_time_s = t_ref_v if t_ref_v is not None else (xc if cmp_res.axis_mode == "time" else 0.0)
    ref_dist_m: float | None = None
    if cmp_res.has_distance:
        ref_dist_m = _interp_uniform_scalar(cmp_res.dist_m_on_grid.get(ref_ln), i0, i1, frac)

    lap_deltas: dict[int, dict[str, float | None]] = {}
    for ln in cmp_res.lap_traces.keys():
        t_ln = _interp_uniform_scalar(cmp_res.time_s_on_grid.get(ln), i0, i1, frac)
        dt_ln = _interp_uniform_scalar(cmp_res.delta_t_by_lap.get(ln), i0, i1, frac, nan_as_zero=True)
        d_ln = _interp_uniform_scalar(cmp_res.dist_m_on_grid.get(ln), i0, i1, frac) if cmp_res.has_distance else None
        dm_ln = _interp_uniform_scalar(cmp_res.delta_m_by_lap.get(ln), i0, i1, frac) if cmp_res.has_distance else None
        lap_deltas[ln] = {
            "time_s": t_ln if t_ln is not None else ref_time_s,
            "dist_m": d_ln,
            "delta_t_s": dt_ln if dt_ln is not None else 0.0,
            "delta_m": dm_ln,
        }

    ch_vals: dict[str, dict[int, float]] = {}
    for ch_nm, per_lap in cmp_res.channel_curves.items():
        row: dict[int, float] = {}
        for ln, arr in per_lap.items():
            v = _interp_uniform_scalar(arr, i0, i1, frac)
            if v is not None:
                row[ln] = v
        ch_vals[ch_nm] = row

    return {
        "x_val": xc,
        "axis_mode": cmp_res.axis_mode,
        "x_unit": cmp_res.x_unit,
        "sector_label": sec_lbl,
        "ref_lap_number": ref_ln,
        "ref_time_s": ref_time_s,
        "ref_dist_m": ref_dist_m,
        "has_distance": cmp_res.has_distance,
        "lap_deltas": lap_deltas,
        "channels": ch_vals,
    }


def build_session_summary(session: TelemetrySession, ref_lap_number: int | None = None) -> SessionSummaryReport:
    """Compute strictly data-driven session statistics and measurable sensor/GPS anomalies."""
    best_lp = session.best_lap()
    full_laps = [lp for lp in session.laps if lp.lap_type == "full" and lp.is_valid and lp.duration_s > 1.0]
    avg_lap = round(float(np.mean([lp.duration_s for lp in full_laps])), 3) if full_laps else None

    if ref_lap_number is None and best_lp is not None:
        ref_lap_number = best_lp.lap_number
    elif ref_lap_number is None and session.laps:
        ref_lap_number = session.laps[0].lap_number

    ref_lp = next((lp for lp in session.laps if lp.lap_number == ref_lap_number), None)
    ref_dur = ref_lp.duration_s if ref_lp is not None else None

    sp_ch = session.find_speed_channel()
    rpm_ch = session.find_rpm_channel()
    latg_ch = next(
        (c for n, c in session.channels.items() if "lat" in n.lower() and c.category == "acceleration"),
        None,
    )

    max_speed: float | None = None
    avg_speed: float | None = None
    min_corner_speed: float | None = None
    if sp_ch is not None:
        fin = sp_ch.values[np.isfinite(sp_ch.values)]
        if len(fin) > 0:
            scale = 3.6 if sp_ch.unit.lower() == "m/s" else 1.0
            sp_k = fin * scale
            max_speed = round(float(np.max(sp_k)), 2)
            moving = sp_k[sp_k > 10.0]
            avg_speed = round(float(np.mean(moving if len(moving) > 0 else sp_k)), 2)
            if ref_lp is not None:
                m_ref = (sp_ch.time_s >= ref_lp.start_s) & (sp_ch.time_s <= ref_lp.end_s)
                ref_sp = sp_ch.values[m_ref] * scale
                ref_sp = ref_sp[np.isfinite(ref_sp) & (ref_sp > 15.0)]
                if len(ref_sp) > 5:
                    min_corner_speed = round(float(np.min(ref_sp)), 1)

    max_rpm: float | None = None
    if rpm_ch is not None:
        fin = rpm_ch.values[np.isfinite(rpm_ch.values)]
        if len(fin) > 0:
            max_rpm = round(float(np.max(fin)), 0)

    max_lat_g: float | None = None
    if latg_ch is not None:
        fin = latg_ch.values[np.isfinite(latg_ch.values)]
        if len(fin) > 0:
            # Cap obvious GPS glitch spikes when computing summary max lat G (99.5th percentile)
            abs_g = np.abs(fin)
            max_lat_g = round(float(np.percentile(abs_g, 99.5)), 2)

    lap_rows: list[dict] = []
    for lp in session.laps:
        delta = round(lp.duration_s - ref_dur, 3) if ref_dur is not None else None
        lap_rows.append({
            "lap_number": lp.lap_number,
            "label": lp.label,
            "lap_type": lp.lap_type,
            "duration_s": round(lp.duration_s, 3),
            "delta_ref_s": delta,
            "max_speed_kmh": lp.max_speed_kmh,
            "avg_speed_kmh": lp.avg_speed_kmh,
            "max_rpm": lp.max_rpm,
            "is_best": bool(best_lp is not None and lp.lap_number == best_lp.lap_number),
            "is_ref": bool(ref_lap_number is not None and lp.lap_number == ref_lap_number),
        })

    anomalies: list[str] = []
    if not session.has_gps:
        anomalies.append("Dati GPS assenti o insufficienti: mappa circuito e allineamento spaziale GPS disattivati.")
    else:
        lat_ch, lon_ch = session.find_gps_lat_lon()
        if lat_ch is not None and lon_ch is not None:
            nan_cnt = int(np.sum(~(np.isfinite(lat_ch.values) & np.isfinite(lon_ch.values))))
            if nan_cnt > 0:
                pct = 100.0 * nan_cnt / max(1, len(lat_ch.values))
                anomalies.append(f"GPS: rilevati {nan_cnt} campioni senza fix ({pct:.1f}% della sessione).")
            if len(lat_ch.time_s) >= 10:
                dts = np.diff(lat_ch.time_s)
                med_dt = float(np.median(dts[dts > 0])) if np.any(dts > 0) else 0.0
                if med_dt > 0:
                    gaps = int(np.sum(dts > max(0.5, med_dt * 4.0)))
                    if gaps > 0:
                        anomalies.append(f"GPS: campionamento non uniforme con {gaps} interruzioni > {max(0.5, med_dt * 4.0):.2f} s.")
        sat_ch = next((c for n, c in session.channels.items() if "satellit" in n.lower() or "nsat" in n.lower()), None)
        if sat_ch is not None:
            fin_s = sat_ch.values[np.isfinite(sat_ch.values)]
            if len(fin_s) > 0 and float(np.min(fin_s)) < 4.0:
                low_cnt = int(np.sum(fin_s < 4.0))
                anomalies.append(f"GPS: segnale satellitare basso (< 4 satelliti) in {low_cnt} campioni.")

    dropout_chs: list[str] = []
    for nm, ch in session.channels.items():
        if ch.category in ("gps", "other", "math"):
            continue
        nan_c = int(np.sum(~np.isfinite(ch.values)))
        if nan_c > 0:
            dropout_chs.append(f"{nm} ({nan_c} NaN)")
    if dropout_chs:
        anomalies.append("Drop-out sensori rilevati: " + ", ".join(dropout_chs[:5]) + ("…" if len(dropout_chs) > 5 else "."))

    if best_lp is not None and len(full_laps) >= 2:
        slow_laps = [lp.lap_number for lp in full_laps if lp.duration_s > best_lp.duration_s * 1.25]
        if slow_laps:
            anomalies.append(
                f"Giri anomali (> +25% rispetto al miglior giro): {', '.join(f'G{n}' for n in slow_laps)}."
            )

    return SessionSummaryReport(
        lap_count=len(session.laps),
        full_lap_count=len(full_laps),
        best_lap_number=best_lp.lap_number if best_lp else None,
        best_lap_s=round(best_lp.duration_s, 3) if best_lp else None,
        avg_lap_s=avg_lap,
        ref_lap_number=ref_lap_number,
        max_speed_kmh=max_speed,
        avg_speed_kmh=avg_speed,
        min_corner_speed_kmh=min_corner_speed,
        max_rpm=max_rpm,
        max_lat_g=max_lat_g,
        has_gps=session.has_gps,
        lap_rows=lap_rows,
        anomalies=anomalies,
    )
