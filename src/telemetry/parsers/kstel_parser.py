"""
KaioScale Native Lossless Telemetry Export / Import Format (`.ks_tel` / `.json`).
"""
from __future__ import annotations

import json
from pathlib import Path
import uuid

import numpy as np

from ..models import TelemetryChannel, TelemetryLap, TelemetrySession, classify_channel
from .base import BaseTelemetryParser, TelemetryParseError
from .xrk_parser import _populate_lap_stats


def serialize_session_to_kstel(session: TelemetrySession) -> str:
    """Serialize a TelemetrySession into a lossless KaioScale Telemetry JSON bundle."""
    payload = {
        "schema": "kaioscale_telemetry_v1",
        "name": session.name,
        "folder": session.folder,
        "driver": session.driver,
        "date_str": session.date_str,
        "time_str": session.time_str,
        "track": session.track,
        "vehicle": session.vehicle,
        "device": session.device,
        "notes": session.notes,
        "source_format": session.source_format,
        "original_filename": session.original_filename,
        "duration_s": session.duration_s,
        "has_gps": session.has_gps,
        "start_finish_latlon": list(session.start_finish_latlon) if session.start_finish_latlon else None,
        "metadata": dict(session.metadata),
        "laps": [
            {
                "lap_number": lp.lap_number,
                "label": lp.label,
                "start_s": lp.start_s,
                "end_s": lp.end_s,
                "duration_s": lp.duration_s,
                "lap_type": lp.lap_type,
                "is_valid": lp.is_valid,
            }
            for lp in session.laps
        ],
        "channels": {
            nm: {
                "unit": ch.unit,
                "category": ch.category,
                "interpolate": ch.interpolate,
                "dec_pts": ch.dec_pts,
                "time_s": [round(float(x), 5) for x in ch.time_s],
                "values": [None if not np.isfinite(x) else round(float(x), 6) for x in ch.values],
            }
            for nm, ch in session.channels.items()
        },
    }
    return json.dumps(payload, ensure_ascii=False)


class KaioScaleTelemetryParser(BaseTelemetryParser):
    """Parser for KaioScale `.ks_tel` / `.json` telemetry archive exports."""

    format_id = "ks_tel"
    format_label = "KaioScale Telemetria (.ks_tel / .json)"
    extensions = (".ks_tel", ".json")

    def can_parse(self, path: Path, head_bytes: bytes) -> bool:
        if path.suffix.lower() not in self.extensions:
            return False
        return b"kaioscale_telemetry_v1" in head_bytes

    def parse(self, path: Path) -> TelemetrySession:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise TelemetryParseError(f"File JSON telemetria '{path.name}' non leggibile: {exc}") from exc
        if not isinstance(raw, dict) or raw.get("schema") != "kaioscale_telemetry_v1":
            raise TelemetryParseError(f"Il file '{path.name}' non è un archivio telemetrico KaioScale valido.")

        channels: dict[str, TelemetryChannel] = {}
        for nm, cdict in (raw.get("channels") or {}).items():
            ts = np.asarray(cdict.get("time_s") or [], dtype=np.float64)
            vals = np.asarray(
                [np.nan if v is None else float(v) for v in (cdict.get("values") or [])],
                dtype=np.float64,
            )
            if len(ts) == 0 or len(ts) != len(vals):
                continue
            un = str(cdict.get("unit", ""))
            channels[str(nm)] = TelemetryChannel(
                name=str(nm),
                unit=un,
                time_s=ts,
                values=vals,
                category=str(cdict.get("category") or classify_channel(str(nm), un)),
                interpolate=bool(cdict.get("interpolate", True)),
                dec_pts=int(cdict.get("dec_pts", 2)),
            )

        if not channels:
            raise TelemetryParseError(f"Nessun canale valido nell'archivio '{path.name}'.")

        laps = [
            TelemetryLap(
                lap_number=int(ld.get("lap_number", i + 1)),
                start_s=float(ld.get("start_s", 0.0)),
                end_s=float(ld.get("end_s", 0.0)),
                duration_s=float(ld.get("duration_s", 0.0)),
                label=str(ld.get("label", "")),
                lap_type=str(ld.get("lap_type", "full")),
                is_valid=bool(ld.get("is_valid", True)),
            )
            for i, ld in enumerate(raw.get("laps") or [])
        ]
        sf_raw = raw.get("start_finish_latlon")
        sf = (float(sf_raw[0]), float(sf_raw[1])) if isinstance(sf_raw, (list, tuple)) and len(sf_raw) == 2 else None

        sess = TelemetrySession(
            session_id=uuid.uuid4().hex[:16],
            name=str(raw.get("name") or path.stem),
            folder=str(raw.get("folder") or ""),
            source_format="ks_tel",
            original_filename=str(raw.get("original_filename") or path.name),
            driver=str(raw.get("driver") or ""),
            date_str=str(raw.get("date_str") or ""),
            time_str=str(raw.get("time_str") or ""),
            track=str(raw.get("track") or ""),
            vehicle=str(raw.get("vehicle") or ""),
            device=str(raw.get("device") or ""),
            notes=str(raw.get("notes") or ""),
            duration_s=float(raw.get("duration_s") or 0.0),
            has_gps=bool(raw.get("has_gps", False)),
            start_finish_latlon=sf,
            channels=channels,
            laps=laps,
            metadata={str(k): str(v) for k, v in (raw.get("metadata") or {}).items()},
        )
        _populate_lap_stats(sess)
        return sess
