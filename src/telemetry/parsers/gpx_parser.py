"""
Standard GPX XML track telemetry parser (`.gpx`) using stdlib `xml.etree.ElementTree`.
"""
from __future__ import annotations

from datetime import datetime
import math
from pathlib import Path
import uuid
import xml.etree.ElementTree as ET

import numpy as np

from ..models import TelemetryChannel, TelemetryLap, TelemetrySession
from .base import BaseTelemetryParser, TelemetryParseError
from .xrk_parser import _detect_laps_from_gps, _populate_lap_stats


def _parse_iso_time(txt: str) -> float | None:
    s = (txt or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


class GpxParser(BaseTelemetryParser):
    """Modular parser for standard GPX 1.0/1.1 GPS telemetry logs."""

    format_id = "gpx"
    format_label = "Traccia GPS GPX (.gpx)"
    extensions = (".gpx",)

    def can_parse(self, path: Path, head_bytes: bytes) -> bool:
        return path.suffix.lower() == ".gpx"

    def parse(self, path: Path) -> TelemetrySession:
        try:
            tree = ET.parse(path)
            root = tree.getroot()
        except Exception as exc:
            raise TelemetryParseError(f"File GPX '{path.name}' corrotto o XML non valido: {exc}") from exc

        lats, lons, eles, times = [], [], [], []
        trk_name = ""
        for elem in root.iter():
            tag = elem.tag.split("}")[-1].lower()
            if tag == "name" and not trk_name and elem.text:
                trk_name = elem.text.strip()
            elif tag == "trkpt":
                try:
                    lat = float(elem.attrib["lat"])
                    lon = float(elem.attrib["lon"])
                except (KeyError, ValueError):
                    continue
                ele_val = math.nan
                t_val: float | None = None
                for child in elem:
                    ctag = child.tag.split("}")[-1].lower()
                    if ctag == "ele" and child.text:
                        try:
                            ele_val = float(child.text.strip())
                        except ValueError:
                            pass
                    elif ctag == "time" and child.text:
                        t_val = _parse_iso_time(child.text)
                if t_val is not None:
                    lats.append(lat)
                    lons.append(lon)
                    eles.append(ele_val)
                    times.append(t_val)

        if len(times) < 5:
            raise TelemetryParseError(f"Il file GPX '{path.name}' non contiene abbastanza punti GPS con timestamp.")

        t_arr = np.asarray(times, dtype=np.float64)
        t_s = t_arr - float(t_arr[0])
        lat_arr = np.asarray(lats, dtype=np.float64)
        lon_arr = np.asarray(lons, dtype=np.float64)
        ele_arr = np.asarray(eles, dtype=np.float64)

        cos_lat = math.cos(math.radians(float(np.nanmean(lat_arr))))
        dx = np.diff(lon_arr, prepend=lon_arr[0]) * 111320.0 * cos_lat
        dy = np.diff(lat_arr, prepend=lat_arr[0]) * 110540.0
        ds = np.hypot(dx, dy)
        dt = np.diff(t_s, prepend=t_s[0])
        speed_ms = np.where(dt > 1e-3, ds / np.maximum(dt, 1e-3), 0.0)
        speed_kmh = speed_ms * 3.6

        channels: dict[str, TelemetryChannel] = {
            "GPS Speed": TelemetryChannel("GPS Speed", "km/h", t_s, speed_kmh, category="speed", dec_pts=1),
            "GPS Latitude": TelemetryChannel("GPS Latitude", "deg", t_s, lat_arr, category="gps", dec_pts=6),
            "GPS Longitude": TelemetryChannel("GPS Longitude", "deg", t_s, lon_arr, category="gps", dec_pts=6),
        }
        if bool(np.any(np.isfinite(ele_arr))):
            channels["GPS Altitude"] = TelemetryChannel("GPS Altitude", "m", t_s, ele_arr, category="gps", dec_pts=1)

        sf = (float(lat_arr[0]), float(lon_arr[0]))
        laps = _detect_laps_from_gps(t_s, lat_arr, lon_arr, speed_kmh, sf)
        if not laps:
            laps = [TelemetryLap(1, 0.0, float(t_s[-1]), float(t_s[-1]), label="Sessione GPX", lap_type="full")]

        session = TelemetrySession(
            session_id=uuid.uuid4().hex[:16],
            name=trk_name or path.stem,
            source_format="gpx",
            original_filename=path.name,
            track=trk_name,
            device="Ricevitore GPS (GPX)",
            duration_s=round(float(t_s[-1]), 3),
            has_gps=True,
            start_finish_latlon=sf,
            channels=channels,
            laps=laps,
        )
        _populate_lap_stats(session)
        return session
