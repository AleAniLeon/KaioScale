"""
AiM Race Studio 3 / Race Studio 2 CSV and Generic Telemetry CSV Parser.
Automatically detects AiM metadata headers, Beacon Markers / Segment Times for laps,
channel names, physical units, delimiters (',' / ';' / '\t'), and validates numeric telemetry data.
"""
from __future__ import annotations

import csv
import io
import math
from pathlib import Path
import re
import uuid

import numpy as np

from ..models import TelemetryChannel, TelemetryLap, TelemetrySession, classify_channel
from .base import BaseTelemetryParser, TelemetryParseError
from .xrk_parser import _populate_lap_stats


def _parse_float(tok: str) -> float:
    s = tok.strip().strip('"').strip("'")
    if not s or s.lower() in ("nan", "na", "null", "-", "—"):
        return math.nan
    try:
        return float(s)
    except ValueError:
        if "," in s and "." not in s:
            try:
                return float(s.replace(",", "."))
            except ValueError:
                return math.nan
        return math.nan


def _parse_beacon_list(val: str) -> list[float]:
    out: list[float] = []
    for part in re.split(r"[\s,;]+", val.strip()):
        if not part:
            continue
        v = _parse_float(part)
        if math.isfinite(v) and v >= 0.0:
            out.append(v)
    return sorted(set(out))


def _parse_segment_times(val: str) -> list[float]:
    """Parse AiM Segment Times like `1:23.456, 1:22.100` or `42.500` into seconds."""
    out: list[float] = []
    for part in re.split(r"[\s,;]+", val.strip()):
        if not part:
            continue
        if ":" in part:
            segs = part.split(":")
            try:
                if len(segs) == 2:
                    out.append(float(segs[0]) * 60.0 + float(segs[1]))
                elif len(segs) == 3:
                    out.append(float(segs[0]) * 3600.0 + float(segs[1]) * 60.0 + float(segs[2]))
            except ValueError:
                continue
        else:
            v = _parse_float(part)
            if math.isfinite(v) and v > 0.0:
                out.append(v)
    return out


class AimCsvParser(BaseTelemetryParser):
    """Parser for AiM Race Studio 2/3 CSV exports and standard tabular telemetry CSV files."""

    format_id = "aim_csv"
    format_label = "AiM Race Studio CSV / CSV Telemetria (.csv)"
    extensions = (".csv", ".txt")

    def can_parse(self, path: Path, head_bytes: bytes) -> bool:
        if path.suffix.lower() not in self.extensions:
            return False
        # Reject obvious binary files
        if b"\x00" in head_bytes[:512]:
            return False
        return True

    def parse(self, path: Path) -> TelemetrySession:
        raw_bytes = path.read_bytes()
        if b"\x00" in raw_bytes[:2048]:
            raise TelemetryParseError(f"Il file '{path.name}' contiene byte binari e non è un CSV valido.")

        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1", errors="replace")

        lines = text.splitlines()
        if len(lines) < 3:
            raise TelemetryParseError(f"Il file CSV '{path.name}' contiene troppe poche righe per una telemetria valida.")

        # Detect delimiter from the most populated line among the first 40 lines
        sample_lines = [ln for ln in lines[:40] if ln.strip()]
        best_line = max(sample_lines, key=len, default="")
        delim = ","
        for cand in (",", ";", "\t"):
            if best_line.count(cand) > best_line.count(delim):
                delim = cand

        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
        metadata: dict[str, str] = {}
        beacons: list[float] = []
        seg_times: list[float] = []
        header_idx: int | None = None
        unit_idx: int | None = None

        # Locate metadata block (AiM RS2/RS3 header) and channel header row
        for idx, row in enumerate(rows[:60]):
            cells = [c.strip() for c in row]
            non_empty = [c for c in cells if c]
            if not non_empty:
                continue
            first_low = cells[0].lower()

            # AiM metadata key-value rows
            if first_low in (
                "format", "session", "vehicle", "racer", "driver", "championship",
                "comment", "date", "time", "sample rate", "duration", "segment",
                "beacon markers", "segment times", "venue", "track", "device", "logger",
            ):
                # Distinguish header row `"Time","GPS Speed",...` from metadata `"Time","15:50:07"`
                if first_low == "time" and len(non_empty) >= 3 and not re.match(r"^\d{1,2}:\d{2}", cells[1]):
                    header_idx = idx
                    if idx + 1 < len(rows):
                        r_u = [c.strip() for c in rows[idx + 1]]
                        if any(r_u) and not math.isfinite(_parse_float(r_u[0])):
                            unit_idx = idx + 1
                    break
                val = " ".join(c for c in cells[1:] if c)
                metadata[cells[0]] = val
                if first_low == "beacon markers":
                    beacons = _parse_beacon_list(val)
                elif first_low == "segment times":
                    seg_times = _parse_segment_times(val)
                continue

            # Header row detection: >= 2 columns, first column looks like time or distance/sample, and next row(s) contain numbers
            if len(non_empty) >= 2 and any(
                k in first_low for k in ("time", "tempo", "sec", "elapsed", "timestamp", "t_s", "s")
            ):
                # Verify numeric data within the next 3 rows (allowing optional units row + blank row)
                for probe in range(idx + 1, min(len(rows), idx + 5)):
                    p_cells = [c.strip() for c in rows[probe]]
                    if len(p_cells) >= 2 and math.isfinite(_parse_float(p_cells[0])) and math.isfinite(_parse_float(p_cells[1])):
                        header_idx = idx
                        if probe == idx + 2 and any(c.strip() for c in rows[idx + 1]):
                            unit_idx = idx + 1
                        elif probe > idx + 1 and any(c.strip() for c in rows[idx + 1]):
                            # Check if row idx+1 is a units row (non-numeric strings)
                            r_u = [c.strip() for c in rows[idx + 1]]
                            if not math.isfinite(_parse_float(r_u[0])):
                                unit_idx = idx + 1
                        break
                if header_idx is not None:
                    break

        # Generic CSV fallback: first row with >= 2 text columns followed by numeric row
        if header_idx is None:
            for idx in range(min(25, len(rows) - 1)):
                r0 = [c.strip() for c in rows[idx]]
                r1 = [c.strip() for c in rows[idx + 1]]
                if len(r0) >= 2 and len(r1) >= 2 and not math.isfinite(_parse_float(r0[0])):
                    num_ok = sum(1 for c in r1[: min(6, len(r1))] if math.isfinite(_parse_float(c)))
                    if num_ok >= 2:
                        header_idx = idx
                        break

        if header_idx is None:
            raise TelemetryParseError(
                f"Intestazione colonne non riconosciuta nel file CSV '{path.name}'. "
                "Verifica che sia un export CSV Race Studio 2/3 o un CSV telemetrico con colonna Tempo."
            )

        raw_headers = [c.strip() for c in rows[header_idx]]
        # Trim trailing empty headers
        while raw_headers and not raw_headers[-1]:
            raw_headers.pop()
        n_cols = len(raw_headers)
        if n_cols < 2:
            raise TelemetryParseError(f"Numero di colonne insufficiente ({n_cols}) nel file '{path.name}'.")

        raw_units = [""] * n_cols
        if unit_idx is not None and unit_idx < len(rows):
            u_row = [c.strip() for c in rows[unit_idx]]
            for ci in range(min(n_cols, len(u_row))):
                raw_units[ci] = u_row[ci]

        # Extract inline units like "Speed (km/h)" or "RPM [rpm]" if unit row empty
        col_names: list[str] = []
        col_units: list[str] = []
        seen_cn: dict[str, int] = {}
        for ci, h in enumerate(raw_headers):
            nm = h or f"Canale_{ci}"
            un = raw_units[ci]
            if not un:
                m = re.match(r"^(.*?)\s*[\(\[]([^)\]]+)[\)\]]\s*$", nm)
                if m:
                    nm = m.group(1).strip()
                    un = m.group(2).strip()
            k = seen_cn.get(nm, 0) + 1
            seen_cn[nm] = k
            col_names.append(nm if k == 1 else f"{nm} ({k})")
            col_units.append(un)

        # Find time column index
        time_col = 0
        for ci, nm in enumerate(col_names):
            low = nm.lower()
            if low in ("time", "tempo", "time_s", "t", "elapsed time", "sec", "seconds"):
                time_col = ci
                break
        time_unit = col_units[time_col].lower()
        time_scale = 0.001 if time_unit in ("ms", "msec", "millisecond", "milliseconds") else 1.0

        data_start = (unit_idx + 1) if unit_idx is not None else (header_idx + 1)
        data_rows: list[list[float]] = []
        for row in rows[data_start:]:
            if not row or not any(c.strip() for c in row):
                continue
            if len(row) < 2:
                continue
            tv = _parse_float(row[time_col]) if time_col < len(row) else math.nan
            if not math.isfinite(tv):
                continue
            vals = [_parse_float(row[ci]) if ci < len(row) else math.nan for ci in range(n_cols)]
            data_rows.append(vals)

        if len(data_rows) < 3:
            raise TelemetryParseError(f"Il file CSV '{path.name}' contiene meno di 3 campioni numerici validi.")

        mat = np.asarray(data_rows, dtype=np.float64)
        t_s = mat[:, time_col] * time_scale
        if len(t_s) >= 2 and float(t_s[0]) > 0.0 and float(t_s[-1]) > float(t_s[0]):
            # Normalize time to start at 0 only if first sample is significantly offset and no beacons conflict
            if not beacons or beacons[0] < float(t_s[0]):
                t_s = t_s - float(t_s[0])
        # Sort chronologically if slightly unordered
        if len(t_s) >= 2 and not bool(np.all(np.diff(t_s) >= 0)):
            order = np.argsort(t_s, kind="mergesort")
            mat = mat[order]
            t_s = t_s[order]

        channels: dict[str, TelemetryChannel] = {}
        lap_col_arr: np.ndarray | None = None
        for ci in range(n_cols):
            if ci == time_col:
                continue
            nm = col_names[ci]
            un = col_units[ci]
            vals = mat[:, ci]
            if not bool(np.any(np.isfinite(vals))):
                continue
            if nm.lower() in ("lap", "lap_number", "giro", "n_giro"):
                lap_col_arr = vals
                continue
            # Convert GPS Speed in m/s to km/h only if explicitly marked m/s? Keep exact original unit & values!
            channels[nm] = TelemetryChannel(
                name=nm,
                unit=un,
                time_s=t_s.copy(),
                values=vals.copy(),
                category=classify_channel(nm, un),
            )

        if not channels:
            raise TelemetryParseError(f"Nessun canale sensore valido trovato nel CSV '{path.name}'.")

        max_t = float(t_s[-1]) if len(t_s) > 0 else 0.0
        laps: list[TelemetryLap] = []
        if beacons:
            # AiM CSV Beacon Markers give cumulative lap end timestamps in seconds
            bounds = [0.0] + [b for b in beacons if 0.5 < b <= max_t + 1.0]
            if max_t - bounds[-1] > 1.0:
                bounds.append(max_t)
            for k in range(len(bounds) - 1):
                st_s, en_s = bounds[k], bounds[k + 1]
                dur_s = max(0.0, en_s - st_s)
                if dur_s < 0.5:
                    continue
                ltype = "out" if (k == 0 and len(bounds) > 3) else ("in" if (k == len(bounds) - 2 and len(bounds) > 3) else "full")
                laps.append(TelemetryLap(len(laps) + 1, st_s, en_s, dur_s, lap_type=ltype))
        elif seg_times:
            cur = 0.0
            for k, dur_s in enumerate(seg_times):
                en_s = min(max_t, cur + dur_s) if max_t > 0 else (cur + dur_s)
                ltype = "out" if (k == 0 and len(seg_times) > 2) else ("in" if (k == len(seg_times) - 1 and len(seg_times) > 2) else "full")
                laps.append(TelemetryLap(k + 1, cur, en_s, max(0.0, en_s - cur), lap_type=ltype))
                cur = en_s
        elif lap_col_arr is not None:
            fin_l = np.where(np.isfinite(lap_col_arr))[0]
            if len(fin_l) > 0:
                unique_laps = []
                for lv in lap_col_arr[fin_l]:
                    li = int(round(lv))
                    if li not in unique_laps:
                        unique_laps.append(li)
                for lv in unique_laps:
                    idxs = np.where(np.round(lap_col_arr) == lv)[0]
                    if len(idxs) >= 2:
                        st_s = float(t_s[idxs[0]])
                        en_s = float(t_s[idxs[-1]])
                        laps.append(TelemetryLap(len(laps) + 1, st_s, en_s, max(0.0, en_s - st_s), lap_type="full"))

        # Detect GPS presence
        lat_ch = next((c for n, c in channels.items() if "latitude" in n.lower() or n.lower() in ("lat", "gps_lat")), None)
        lon_ch = next((c for n, c in channels.items() if "longitude" in n.lower() or n.lower() in ("lon", "lng", "gps_lon")), None)
        has_gps = bool(
            lat_ch is not None
            and lon_ch is not None
            and int(np.sum(np.isfinite(lat_ch.values) & np.isfinite(lon_ch.values))) >= 10
        )

        det_sf: tuple[float, float] | None = None
        if not laps and has_gps and lat_ch is not None and lon_ch is not None:
            from ..analysis import detect_oval_gps_laps_from_arrays

            sp_ch = next((c for c in channels.values() if c.category == "speed"), None)
            sp_vals = sp_ch.values * (3.6 if (sp_ch and sp_ch.unit.lower() == "m/s") else 1.0) if sp_ch is not None else None
            laps, det_sf = detect_oval_gps_laps_from_arrays(
                lat_ch.time_s,
                lat_ch.values,
                lon_ch.values,
                sp_vals,
            )

        if not laps:
            laps = [TelemetryLap(1, float(t_s[0]), max_t, max(0.0, max_t - float(t_s[0])), label="Sessione Completa", lap_type="full")]

        fmt_meta = metadata.get("Format", "")
        is_aim = "aim" in fmt_meta.lower() or "race studio" in fmt_meta.lower() or bool(beacons)
        session = TelemetrySession(
            session_id=uuid.uuid4().hex[:16],
            name=path.stem,
            source_format="aim_csv" if is_aim else "csv",
            original_filename=path.name,
            driver=metadata.get("Racer") or metadata.get("Driver") or "",
            date_str=metadata.get("Date", ""),
            time_str=metadata.get("Time", ""),
            track=metadata.get("Session") or metadata.get("Venue") or metadata.get("Track") or "",
            vehicle=metadata.get("Vehicle", ""),
            device=metadata.get("Device") or metadata.get("Logger") or ("AiM Race Studio CSV" if is_aim else "CSV Esterno"),
            notes=metadata.get("Comment", ""),
            duration_s=round(max_t, 3),
            has_gps=has_gps,
            start_finish_latlon=det_sf,
            channels=channels,
            laps=laps,
            metadata=metadata,
        )
        _populate_lap_stats(session)
        return session
