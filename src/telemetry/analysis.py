"""
Telemetry Lap Alignment, Spatial GPS Projection, Delta-Time, Sector Splits, and
Data-Driven Summary & Anomaly Analysis Engine.

Key Engineering Invariants:
  - NEVER compares raw sample indices across laps of different duration or sample rate.
  - Aligns laps spatially by cumulative track distance (from GPS trajectory when present,
    falling back to integrated speed*dt, or synchronized relative time when neither exists).
  - Handles missing GPS, NaN sensor dropouts, and non-uniform sampling cleanly.
  - NEVER fabricates channels or invented conclusions: every metric and anomaly is strictly
    computed from real measured data in the session.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import numpy as np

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
    sector_bounds_x: list[float]               # [0, s1, s2, L]
    sector_times_by_lap: dict[int, list[float]]
    sector_deltas_by_lap: dict[int, list[float]]
    gain_loss_segments: dict[int, dict]        # lap_num -> {best_gain, worst_loss}


@dataclass
class SessionSummaryReport:
    """Automatic data-driven session summary & measured anomaly diagnostics."""

    lap_count: int
    full_lap_count: int
    best_lap_number: int | None
    best_lap_s: float | None
    avg_lap_s: float | None
    ref_lap_number: int | None
    max_speed_kmh: float | None
    avg_speed_kmh: float | None
    max_rpm: float | None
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
        # Fill tiny boundary edge gaps within 0.25s of endpoints
        edge_lo = (query_t_abs < ts[0]) & ((ts[0] - query_t_abs) <= 0.25)
        edge_hi = (query_t_abs > ts[-1]) & ((query_t_abs - ts[-1]) <= 0.25)
        out[edge_lo] = vs[0]
        out[edge_hi] = vs[-1]
        return out
    # Step/hold channel (e.g. Gear, status flags): previous-sample hold
    idx = np.searchsorted(ts, query_t_abs, side="right") - 1
    idx_clamped = np.clip(idx, 0, len(vs) - 1)
    out = vs[idx_clamped].astype(np.float64, copy=True)
    out[idx < 0] = np.nan
    return out


def extract_lap_trace(session: TelemetrySession, lap: TelemetryLap, origin: tuple[float, float] | None = None) -> AlignedLapTrace:
    """Build a time & distance trace for a single lap using GPS trajectory or speed integration."""
    sp_ch = session.find_speed_channel()
    lat_ch, lon_ch = session.find_gps_lat_lon()

    # Build a clean high-resolution base timestamp vector for this lap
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
        # Ensure exact lap start and end anchors are included
        if base_t_abs[0] > lap.start_s + 1e-4:
            base_t_abs = np.concatenate(([lap.start_s], base_t_abs))
        if base_t_abs[-1] < lap.end_s - 1e-4:
            base_t_abs = np.concatenate((base_t_abs, [lap.end_s]))
        base_t_abs = np.unique(base_t_abs)

    t_rel = base_t_abs - lap.start_s

    # GPS local XY & cumulative distance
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
            # Interpolate brief GPS dropouts linearly along time for smooth distance integration
            if not bool(np.all(valid_gps)):
                x_m = np.interp(t_rel, t_rel[valid_gps], x_raw[valid_gps])
                y_m = np.interp(t_rel, t_rel[valid_gps], y_raw[valid_gps])
            else:
                x_m, y_m = x_raw, y_raw
            dx = np.diff(x_m, prepend=x_m[0])
            dy = np.diff(y_m, prepend=y_m[0])
            step_d = np.hypot(dx, dy)
            # Suppress single-sample GPS outlier spikes (> 120 m in one tick)
            step_d = np.where(step_d > 120.0, 0.0, step_d)
            dist_m = np.cumsum(step_d)
            has_gps = True
            has_distance = float(dist_m[-1]) > 5.0

    # Speed array (in km/h)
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


def _align_lap_time_to_ref_gps(
    ref_trace: AlignedLapTrace, comp_trace: AlignedLapTrace, s_grid: np.ndarray
) -> np.ndarray:
    """
    Spatially align `comp_trace` to `ref_trace` along the GPS track so differences in cornering
    trajectory length don't accumulate drift in delta-time!
    Uses progressive windowed nearest-point projection on the local `(x, y)` track plane,
    ensuring monotonic forward progress along the lap.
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
        # Fallback: proportional distance mapping
        if comp_trace.lap_length_m > 5.0 and ref_trace.lap_length_m > 5.0:
            s_scaled = s_grid * (comp_trace.lap_length_m / ref_trace.lap_length_m)
            return np.interp(s_scaled, comp_trace.dist_m, comp_trace.t_rel_s)
        return np.interp(
            s_grid / max(float(s_grid[-1]), 1e-6) * float(comp_trace.t_rel_s[-1]),
            comp_trace.t_rel_s,
            comp_trace.t_rel_s,
        )

    # Interpolate ref track XY onto s_grid
    ref_x = np.interp(s_grid, ref_trace.dist_m, ref_trace.x_m)
    ref_y = np.interp(s_grid, ref_trace.dist_m, ref_trace.y_m)

    # Dense resampled comp track (2 m spacing) for fast progressive nearest-neighbor search
    n_comp_dense = max(len(s_grid), min(3000, int(round(max(comp_trace.lap_length_m, 100.0) / 1.5))))
    s_comp_dense = np.linspace(0.0, comp_trace.lap_length_m, n_comp_dense)
    cx = np.interp(s_comp_dense, comp_trace.dist_m, comp_trace.x_m)
    cy = np.interp(s_comp_dense, comp_trace.dist_m, comp_trace.y_m)
    ct = np.interp(s_comp_dense, comp_trace.dist_m, comp_trace.t_rel_s)

    n_grid = len(s_grid)
    t_aligned = np.empty(n_grid, dtype=np.float64)
    t_aligned[0] = 0.0
    last_j = 0
    window = max(25, n_comp_dense // 10)

    for i in range(1, n_grid - 1):
        j_lo = last_j
        j_hi = min(n_comp_dense, last_j + window)
        dx = cx[j_lo:j_hi] - ref_x[i]
        dy = cy[j_lo:j_hi] - ref_y[i]
        d2 = dx * dx + dy * dy
        rel_best = int(np.argmin(d2))
        # Only accept GPS projection if within 35 m of reference line; else smoothly follow normalized distance
        if float(d2[rel_best]) <= (35.0 * 35.0):
            best_j = j_lo + rel_best
            last_j = best_j
            t_aligned[i] = ct[best_j]
        else:
            frac = float(s_grid[i]) / max(float(s_grid[-1]), 1e-6)
            est_j = max(last_j, min(n_comp_dense - 1, int(round(frac * (n_comp_dense - 1)))))
            last_j = est_j
            t_aligned[i] = ct[est_j]

    t_aligned[-1] = float(comp_trace.lap.duration_s)
    # Enforce non-decreasing monotonic aligned timestamps
    t_aligned = np.maximum.accumulate(t_aligned)
    return t_aligned


def compare_laps(
    session: TelemetrySession,
    ref_lap_number: int,
    selected_lap_numbers: list[int],
    channel_names: list[str],
    *,
    axis_mode: str = "distance",
    n_sectors: int = 3,
    grid_points: int = 800,
) -> LapComparisonResult:
    """
    Align and compare `selected_lap_numbers` against `ref_lap_number` across `channel_names`.
    Computes synchronized channel curves, exact delta-time `dt(s)`, sector splits, and best gain/loss segments.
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
    n_pts = max(120, min(2000, int(grid_points)))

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

    # Map every selected lap's relative time onto `x_grid`
    t_rel_on_grid: dict[int, np.ndarray] = {ref_lap_number: t_ref_on_grid}
    delta_t_by_lap: dict[int, np.ndarray] = {ref_lap_number: np.zeros(n_pts, dtype=np.float64)}

    for ln in ordered_laps:
        if ln == ref_lap_number:
            continue
        tr = traces[ln]
        if eff_mode == "distance":
            t_comp = _align_lap_time_to_ref_gps(ref_trace, tr, x_grid)
            t_rel_on_grid[ln] = t_comp
            delta_t_by_lap[ln] = t_comp - t_ref_on_grid
        else:
            t_rel_on_grid[ln] = np.minimum(x_grid, float(tr.lap.duration_s))
            # In time mode, compute cumulative distance-based delta if distance exists, else linear pace delta
            if ref_trace.has_distance and tr.has_distance and ref_trace.lap_length_m > 10.0:
                s_ref_at_t = np.interp(np.minimum(x_grid, ref_trace.t_rel_s[-1]), ref_trace.t_rel_s, ref_trace.dist_m)
                t_comp_at_s = np.interp(
                    s_ref_at_t * (tr.lap_length_m / ref_trace.lap_length_m),
                    tr.dist_m,
                    tr.t_rel_s,
                )
                delta_t_by_lap[ln] = t_comp_at_s - np.minimum(x_grid, ref_trace.t_rel_s[-1])
            else:
                frac = np.clip(x_grid / max(float(ref_trace.lap.duration_s), 1e-6), 0.0, 1.0)
                delta_t_by_lap[ln] = frac * (float(tr.lap.duration_s) - float(ref_trace.lap.duration_s))

    # Resample requested real channels onto `x_grid` for every selected lap
    channel_curves: dict[str, dict[int, np.ndarray]] = {}
    for ch_name in channel_names:
        ch = session.channels.get(ch_name)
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

    # Compute N equal-distance (or equal-time) sector splits and sector deltas
    n_sec = max(2, min(6, int(n_sectors)))
    x_max = float(x_grid[-1])
    sector_bounds_x = [round(x_max * k / n_sec, 2) for k in range(n_sec + 1)]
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

    # Identify strongest gain and biggest loss sub-segments (using 10% track windows)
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
        sector_times_by_lap=sector_times_by_lap,
        sector_deltas_by_lap=sector_deltas_by_lap,
        gain_loss_segments=gain_loss_segments,
    )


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

    max_speed: float | None = None
    avg_speed: float | None = None
    if sp_ch is not None:
        fin = sp_ch.values[np.isfinite(sp_ch.values)]
        if len(fin) > 0:
            scale = 3.6 if sp_ch.unit.lower() == "m/s" else 1.0
            max_speed = round(float(np.max(fin)) * scale, 2)
            moving = fin[fin * scale > 5.0]
            avg_speed = round(float(np.mean(moving if len(moving) > 0 else fin)) * scale, 2)

    max_rpm: float | None = None
    if rpm_ch is not None:
        fin = rpm_ch.values[np.isfinite(rpm_ch.values)]
        if len(fin) > 0:
            max_rpm = round(float(np.max(fin)), 0)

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

    # Strictly measured anomalies (zero invented/speculative conclusions!)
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

    # Check sensor dropouts (NaN) or constant flatline on active sensor channels
    dropout_chs: list[str] = []
    for nm, ch in session.channels.items():
        if ch.category in ("gps", "other"):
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
        max_rpm=max_rpm,
        has_gps=session.has_gps,
        lap_rows=lap_rows,
        anomalies=anomalies,
    )
