"""
Persistent SQLite + Compressed NPZ Telemetry Archive (`<data_root>/telemetry/`).

100% isolated from CFD (`runs/`, `cache/`) and propeller presets (`presets/`):
  - `telemetry.db`: SQLite metadata index (WAL mode, schema versioned)
  - `originals/`: immutable preserved copy of every imported source file
  - `data/<session_id>.npz`: fast compressed NumPy archive of exact raw channel arrays
"""
from __future__ import annotations

from contextlib import contextmanager
import csv
from datetime import datetime
import json
import logging
from pathlib import Path
import re
import shutil
import sqlite3
import uuid

import numpy as np

from src.core.config import get_telemetry_dir
from .math_channels import MathChannelDef
from .models import TelemetryChannel, TelemetryLap, TelemetrySession, classify_channel
from .parsers import parse_telemetry_file, serialize_session_to_kstel

log = logging.getLogger("KaioScale")

SCHEMA_VERSION = 2


def _safe_filename(name: str, max_len: int = 80) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]", "_", str(name or "session"))[:max_len]
    return clean.strip("._") or "session"


class TelemetryDatabase:
    """Persistent archive manager for imported telemetry sessions, folders, and laps."""

    def __init__(self, root_dir: Path | None = None) -> None:
        self.root_dir = Path(root_dir) if root_dir is not None else get_telemetry_dir()
        self.originals_dir = self.root_dir / "originals"
        self.data_dir = self.root_dir / "data"
        self.db_path = self.root_dir / "telemetry.db"
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.originals_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _tx(self):
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._tx() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS schema_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS folders (
                    name TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    folder TEXT NOT NULL DEFAULT '',
                    driver TEXT NOT NULL DEFAULT '',
                    date_str TEXT NOT NULL DEFAULT '',
                    time_str TEXT NOT NULL DEFAULT '',
                    track TEXT NOT NULL DEFAULT '',
                    vehicle TEXT NOT NULL DEFAULT '',
                    device TEXT NOT NULL DEFAULT '',
                    lap_count INTEGER NOT NULL DEFAULT 0,
                    duration_s REAL NOT NULL DEFAULT 0.0,
                    best_lap_s REAL,
                    has_gps INTEGER NOT NULL DEFAULT 0,
                    sf_lat REAL,
                    sf_lon REAL,
                    notes TEXT NOT NULL DEFAULT '',
                    source_format TEXT NOT NULL DEFAULT '',
                    original_filename TEXT NOT NULL DEFAULT '',
                    stored_original_path TEXT NOT NULL DEFAULT '',
                    data_npz_path TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS laps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    lap_number INTEGER NOT NULL,
                    label TEXT NOT NULL,
                    start_s REAL NOT NULL,
                    end_s REAL NOT NULL,
                    duration_s REAL NOT NULL,
                    lap_type TEXT NOT NULL DEFAULT 'full',
                    is_valid INTEGER NOT NULL DEFAULT 1,
                    max_speed_kmh REAL,
                    avg_speed_kmh REAL,
                    max_rpm REAL,
                    sectors_json TEXT NOT NULL DEFAULT '[]',
                    UNIQUE(session_id, lap_number)
                );
                CREATE TABLE IF NOT EXISTS channels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    unit TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'other',
                    sample_count INTEGER NOT NULL DEFAULT 0,
                    sample_rate_hz REAL NOT NULL DEFAULT 0.0,
                    interpolate INTEGER NOT NULL DEFAULT 1,
                    dec_pts INTEGER NOT NULL DEFAULT 2,
                    min_val REAL,
                    max_val REAL,
                    mean_val REAL,
                    UNIQUE(session_id, name)
                );
                CREATE TABLE IF NOT EXISTS math_channels (
                    channel_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    expression TEXT NOT NULL,
                    unit TEXT NOT NULL DEFAULT '',
                    color TEXT NOT NULL DEFAULT '#8B5CF6',
                    dec_pts INTEGER NOT NULL DEFAULT 2,
                    description TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_folder ON sessions(folder);
                CREATE INDEX IF NOT EXISTS idx_sessions_track ON sessions(track);
                CREATE INDEX IF NOT EXISTS idx_sessions_vehicle ON sessions(vehicle);
                """
            )
            conn.execute(
                "INSERT OR REPLACE INTO schema_meta(key, value) VALUES('version', ?)",
                (str(SCHEMA_VERSION),),
            )

    # ------------------------------------------------------------------
    # Folders / Groups
    # ------------------------------------------------------------------
    def list_folders(self) -> list[str]:
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT name FROM folders UNION SELECT DISTINCT folder FROM sessions WHERE folder != '' ORDER BY 1"
            ).fetchall()
        return [str(r[0]) for r in rows if r[0]]

    def create_folder(self, name: str) -> str:
        clean = str(name or "").strip()[:64]
        if not clean:
            raise ValueError("Il nome della cartella non può essere vuoto.")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._tx() as conn:
            conn.execute("INSERT OR IGNORE INTO folders(name, created_at) VALUES(?, ?)", (clean, now))
        return clean

    def delete_folder(self, name: str) -> None:
        clean = str(name or "").strip()
        if not clean:
            return
        with self._tx() as conn:
            conn.execute("UPDATE sessions SET folder = '' WHERE folder = ?", (clean,))
            conn.execute("DELETE FROM folders WHERE name = ?", (clean,))

    # ------------------------------------------------------------------
    # Import & Persistence (Never modifies or loses original files!)
    # ------------------------------------------------------------------
    def _save_channels_npz(self, session_id: str, channels: dict[str, TelemetryChannel]) -> Path:
        npz_path = self.data_dir / f"{session_id}.npz"
        arrays: dict[str, np.ndarray] = {}
        index_meta: list[dict] = []
        for i, (nm, ch) in enumerate(channels.items()):
            tk = f"t_{i}"
            vk = f"v_{i}"
            arrays[tk] = np.asarray(ch.time_s, dtype=np.float64)
            arrays[vk] = np.asarray(ch.values, dtype=np.float64)
            index_meta.append({
                "idx": i,
                "name": nm,
                "unit": ch.unit,
                "category": ch.category,
                "sample_rate_hz": ch.sample_rate_hz,
                "interpolate": ch.interpolate,
                "dec_pts": ch.dec_pts,
                "source_name": ch.source_name,
            })
        arrays["_index_json"] = np.frombuffer(json.dumps(index_meta).encode("utf-8"), dtype=np.uint8)
        tmp_path = self.data_dir / f".{session_id}.tmp.npz"
        np.savez_compressed(str(tmp_path), **arrays)
        tmp_path.replace(npz_path)
        return npz_path

    def save_session(self, session: TelemetrySession, source_file_to_copy: Path | None = None) -> TelemetrySession:
        """Persist a parsed TelemetrySession atomically (preserving a copy of the original file)."""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if not session.session_id:
            session.session_id = uuid.uuid4().hex[:16]
        session.created_at = session.created_at or now

        stored_orig = session.stored_original_path
        if source_file_to_copy is not None and source_file_to_copy.is_file():
            dst_orig = self.originals_dir / f"{session.session_id}_{_safe_filename(source_file_to_copy.name)}"
            shutil.copy2(source_file_to_copy, dst_orig)
            stored_orig = str(dst_orig)
            session.stored_original_path = stored_orig

        npz_path = self._save_channels_npz(session.session_id, session.channels)
        bl = session.best_lap()
        best_s = float(bl.duration_s) if bl is not None else None
        sf_lat = session.start_finish_latlon[0] if session.start_finish_latlon else None
        sf_lon = session.start_finish_latlon[1] if session.start_finish_latlon else None

        with self._tx() as conn:
            if session.folder:
                conn.execute("INSERT OR IGNORE INTO folders(name, created_at) VALUES(?, ?)", (session.folder, now))
            conn.execute(
                """
                INSERT OR REPLACE INTO sessions (
                    session_id, name, folder, driver, date_str, time_str, track, vehicle, device,
                    lap_count, duration_s, best_lap_s, has_gps, sf_lat, sf_lon, notes,
                    source_format, original_filename, stored_original_path, data_npz_path,
                    metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.session_id,
                    session.name,
                    session.folder,
                    session.driver,
                    session.date_str,
                    session.time_str,
                    session.track,
                    session.vehicle,
                    session.device,
                    len(session.laps),
                    float(session.duration_s),
                    best_s,
                    1 if session.has_gps else 0,
                    sf_lat,
                    sf_lon,
                    session.notes,
                    session.source_format,
                    session.original_filename,
                    stored_orig,
                    str(npz_path),
                    json.dumps(session.metadata, ensure_ascii=False),
                    session.created_at,
                    now,
                ),
            )
            conn.execute("DELETE FROM laps WHERE session_id = ?", (session.session_id,))
            for lp in session.laps:
                conn.execute(
                    """
                    INSERT INTO laps (
                        session_id, lap_number, label, start_s, end_s, duration_s,
                        lap_type, is_valid, max_speed_kmh, avg_speed_kmh, max_rpm, sectors_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session.session_id,
                        int(lp.lap_number),
                        lp.label,
                        float(lp.start_s),
                        float(lp.end_s),
                        float(lp.duration_s),
                        lp.lap_type,
                        1 if lp.is_valid else 0,
                        lp.max_speed_kmh,
                        lp.avg_speed_kmh,
                        lp.max_rpm,
                        json.dumps(lp.sector_times_s),
                    ),
                )
            conn.execute("DELETE FROM channels WHERE session_id = ?", (session.session_id,))
            for nm, ch in session.channels.items():
                mn, mx, avg = ch.finite_stats()
                conn.execute(
                    """
                    INSERT INTO channels (
                        session_id, name, unit, category, sample_count, sample_rate_hz,
                        interpolate, dec_pts, min_val, max_val, mean_val
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session.session_id,
                        nm,
                        ch.unit,
                        ch.category,
                        ch.sample_count,
                        float(ch.sample_rate_hz),
                        1 if ch.interpolate else 0,
                        int(ch.dec_pts),
                        mn,
                        mx,
                        avg,
                    ),
                )
        return session

    def import_file(self, filepath: str | Path, folder: str = "") -> TelemetrySession:
        src = Path(filepath)
        session = parse_telemetry_file(src)
        session.folder = str(folder or "").strip()
        return self.save_session(session, source_file_to_copy=src)

    # ------------------------------------------------------------------
    # Query, Load, Edit, Duplicate, Delete, Export
    # ------------------------------------------------------------------
    def list_sessions(
        self,
        *,
        search: str = "",
        folder: str = "",
        track: str = "",
        vehicle: str = "",
        date_filter: str = "",
    ) -> list[dict]:
        clauses: list[str] = []
        params: list[object] = []
        if folder:
            clauses.append("folder = ?")
            params.append(folder)
        if track:
            clauses.append("track = ?")
            params.append(track)
        if vehicle:
            clauses.append("vehicle = ?")
            params.append(vehicle)
        if date_filter:
            clauses.append("date_str LIKE ?")
            params.append(f"%{date_filter}%")
        if search.strip():
            q = f"%{search.strip()}%"
            clauses.append(
                "(name LIKE ? OR driver LIKE ? OR track LIKE ? OR vehicle LIKE ? OR device LIKE ? OR notes LIKE ? OR original_filename LIKE ?)"
            )
            params.extend([q] * 7)
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM sessions {where_sql} ORDER BY created_at DESC, name ASC"
        with self._tx() as conn:
            rows = conn.execute(sql, params).fetchall()
            out = [dict(r) for r in rows]
        return out

    def distinct_values(self, column: str) -> list[str]:
        if column not in ("track", "vehicle", "driver", "date_str", "device"):
            raise ValueError(f"Colonna filtro non valida: {column}")
        with self._tx() as conn:
            rows = conn.execute(
                f"SELECT DISTINCT {column} FROM sessions WHERE {column} != '' ORDER BY 1"
            ).fetchall()
        return [str(r[0]) for r in rows if r[0]]

    def load_session(self, session_id: str) -> TelemetrySession:
        with self._tx() as conn:
            srow = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            if srow is None:
                raise KeyError(f"Sessione telemetrica non trovata: {session_id}")
            lap_rows = conn.execute(
                "SELECT * FROM laps WHERE session_id = ? ORDER BY lap_number ASC", (session_id,)
            ).fetchall()

        npz_path = Path(str(srow["data_npz_path"]))
        channels: dict[str, TelemetryChannel] = {}
        if npz_path.is_file():
            with np.load(str(npz_path), allow_pickle=False) as z:
                idx_meta = json.loads(bytes(z["_index_json"].tobytes()).decode("utf-8"))
                for item in idx_meta:
                    i = int(item["idx"])
                    nm = str(item["name"])
                    un = str(item.get("unit", ""))
                    channels[nm] = TelemetryChannel(
                        name=nm,
                        unit=un,
                        time_s=np.asarray(z[f"t_{i}"], dtype=np.float64),
                        values=np.asarray(z[f"v_{i}"], dtype=np.float64),
                        category=str(item.get("category") or classify_channel(nm, un)),
                        sample_rate_hz=float(item.get("sample_rate_hz", 0.0)),
                        interpolate=bool(item.get("interpolate", True)),
                        dec_pts=int(item.get("dec_pts", 2)),
                        source_name=str(item.get("source_name", "")),
                    )

        laps = [
            TelemetryLap(
                lap_number=int(lr["lap_number"]),
                start_s=float(lr["start_s"]),
                end_s=float(lr["end_s"]),
                duration_s=float(lr["duration_s"]),
                label=str(lr["label"]),
                lap_type=str(lr["lap_type"]),
                is_valid=bool(lr["is_valid"]),
                sector_times_s=json.loads(str(lr["sectors_json"] or "[]")),
                max_speed_kmh=lr["max_speed_kmh"],
                avg_speed_kmh=lr["avg_speed_kmh"],
                max_rpm=lr["max_rpm"],
            )
            for lr in lap_rows
        ]
        sf = (
            (float(srow["sf_lat"]), float(srow["sf_lon"]))
            if srow["sf_lat"] is not None and srow["sf_lon"] is not None
            else None
        )
        return TelemetrySession(
            session_id=str(srow["session_id"]),
            name=str(srow["name"]),
            folder=str(srow["folder"]),
            driver=str(srow["driver"]),
            date_str=str(srow["date_str"]),
            time_str=str(srow["time_str"]),
            track=str(srow["track"]),
            vehicle=str(srow["vehicle"]),
            device=str(srow["device"]),
            notes=str(srow["notes"]),
            source_format=str(srow["source_format"]),
            original_filename=str(srow["original_filename"]),
            stored_original_path=str(srow["stored_original_path"]),
            duration_s=float(srow["duration_s"]),
            has_gps=bool(srow["has_gps"]),
            start_finish_latlon=sf,
            channels=channels,
            laps=laps,
            metadata=json.loads(str(srow["metadata_json"] or "{}")),
            created_at=str(srow["created_at"]),
        )

    def update_session_metadata(self, session_id: str, **fields) -> None:
        allowed = {"name", "folder", "driver", "date_str", "time_str", "track", "vehicle", "device", "notes"}
        updates = {k: str(v or "").strip() for k, v in fields.items() if k in allowed}
        if not updates:
            return
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        updates["updated_at"] = now
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [session_id]
        with self._tx() as conn:
            if updates.get("folder"):
                conn.execute("INSERT OR IGNORE INTO folders(name, created_at) VALUES(?, ?)", (updates["folder"], now))
            conn.execute(f"UPDATE sessions SET {set_clause} WHERE session_id = ?", params)

    def rename_lap(self, session_id: str, lap_number: int, new_label: str) -> None:
        clean = str(new_label or "").strip()[:64]
        if not clean:
            return
        with self._tx() as conn:
            conn.execute(
                "UPDATE laps SET label = ? WHERE session_id = ? AND lap_number = ?",
                (clean, session_id, int(lap_number)),
            )

    def replace_session_laps(self, session_id: str, laps: list[TelemetryLap]) -> None:
        """Persist updated/re-detected laps (e.g. GPS oval lap detection) for an existing session."""
        if not laps:
            return
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        full_laps = [lp for lp in laps if lp.lap_type == "full" and lp.is_valid and lp.duration_s > 1.0]
        cands = full_laps or [lp for lp in laps if lp.is_valid and lp.duration_s > 0.5]
        best_s = float(min(cands, key=lambda x: x.duration_s).duration_s) if cands else None
        with self._tx() as conn:
            conn.execute("DELETE FROM laps WHERE session_id = ?", (session_id,))
            for lp in laps:
                conn.execute(
                    """
                    INSERT INTO laps (
                        session_id, lap_number, label, start_s, end_s, duration_s,
                        lap_type, is_valid, max_speed_kmh, avg_speed_kmh, max_rpm, sectors_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        int(lp.lap_number),
                        lp.label,
                        float(lp.start_s),
                        float(lp.end_s),
                        float(lp.duration_s),
                        lp.lap_type,
                        1 if lp.is_valid else 0,
                        lp.max_speed_kmh,
                        lp.avg_speed_kmh,
                        lp.max_rpm,
                        json.dumps(lp.sector_times_s),
                    ),
                )
            conn.execute(
                "UPDATE sessions SET lap_count = ?, best_lap_s = ?, updated_at = ? WHERE session_id = ?",
                (len(laps), best_s, now, session_id),
            )

    def imported_original_filenames(self) -> set[str]:
        """Return lowercase filenames already present in the archive (used to badge MyChron sessions)."""
        with self._tx() as conn:
            rows = conn.execute("SELECT original_filename FROM sessions WHERE original_filename != ''").fetchall()
        return {str(r[0]).strip().lower() for r in rows if r[0]}

    # ------------------------------------------------------------------
    # Persistent Race Studio Math Channels ("Aggiungi Funzione")
    # ------------------------------------------------------------------
    def list_math_channels(self) -> list[MathChannelDef]:
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT channel_id, name, expression, unit, color, dec_pts, description, enabled "
                "FROM math_channels ORDER BY created_at ASC, name ASC"
            ).fetchall()
        return [
            MathChannelDef(
                channel_id=str(r["channel_id"]),
                name=str(r["name"]),
                expression=str(r["expression"]),
                unit=str(r["unit"]),
                color=str(r["color"]),
                dec_pts=int(r["dec_pts"]),
                description=str(r["description"]),
                enabled=bool(r["enabled"]),
            )
            for r in rows
        ]

    def save_math_channel(self, mdef: MathChannelDef) -> MathChannelDef:
        if not mdef.name.strip():
            raise ValueError("Il nome della funzione non può essere vuoto.")
        if not mdef.expression.strip():
            raise ValueError("La formula della funzione non può essere vuota.")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cid = mdef.channel_id or uuid.uuid4().hex[:12]
        mdef.channel_id = cid
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO math_channels (
                    channel_id, name, expression, unit, color, dec_pts, description, enabled, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                    name = excluded.name,
                    expression = excluded.expression,
                    unit = excluded.unit,
                    color = excluded.color,
                    dec_pts = excluded.dec_pts,
                    description = excluded.description,
                    enabled = excluded.enabled
                """,
                (
                    cid,
                    mdef.name.strip(),
                    mdef.expression.strip(),
                    mdef.unit.strip(),
                    mdef.color.strip() or "#8B5CF6",
                    int(mdef.dec_pts),
                    mdef.description.strip(),
                    1 if mdef.enabled else 0,
                    now,
                ),
            )
        return mdef

    def delete_math_channel(self, channel_id: str) -> None:
        with self._tx() as conn:
            conn.execute("DELETE FROM math_channels WHERE channel_id = ?", (str(channel_id),))

    def duplicate_session(self, session_id: str) -> TelemetrySession:
        sess = self.load_session(session_id)
        orig_copy_src = Path(sess.stored_original_path) if sess.stored_original_path else None
        sess.session_id = uuid.uuid4().hex[:16]
        sess.name = f"{sess.name} (Copia)"
        sess.created_at = ""
        return self.save_session(
            sess,
            source_file_to_copy=orig_copy_src if (orig_copy_src and orig_copy_src.is_file()) else None,
        )

    def delete_session(self, session_id: str) -> None:
        with self._tx() as conn:
            row = conn.execute(
                "SELECT stored_original_path, data_npz_path FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        if row is not None:
            for col in ("stored_original_path", "data_npz_path"):
                fp = str(row[col] or "")
                if fp:
                    try:
                        p = Path(fp).resolve()
                        if p.is_file() and p.is_relative_to(self.root_dir.resolve()):
                            p.unlink(missing_ok=True)
                    except Exception:
                        pass

    def export_session(self, session_id: str, dest_path: str | Path, fmt: str = "ks_tel") -> Path:
        sess = self.load_session(session_id)
        dst = Path(dest_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "csv":
            # Resample channels to a unified 20 Hz grid for clean tabular CSV export
            max_t = max((float(c.time_s[-1]) for c in sess.channels.values() if len(c.time_s) > 0), default=0.0)
            n_pts = max(2, min(200_000, int(round(max_t * 20.0)) + 1))
            t_grid = np.linspace(0.0, max_t, n_pts)
            ch_names = list(sess.channels.keys())
            with open(dst, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["Format", "KaioScale Telemetry CSV"])
                w.writerow(["Session", sess.track or sess.name])
                w.writerow(["Vehicle", sess.vehicle])
                w.writerow(["Racer", sess.driver])
                w.writerow(["Date", sess.date_str])
                w.writerow(["Time", sess.time_str])
                w.writerow(["Device", sess.device])
                w.writerow(["Beacon Markers"] + [f"{lp.end_s:.3f}" for lp in sess.laps])
                w.writerow([])
                w.writerow(["Time"] + ch_names)
                w.writerow(["s"] + [sess.channels[n].unit for n in ch_names])
                cols = []
                for nm in ch_names:
                    ch = sess.channels[nm]
                    if len(ch.time_s) >= 2:
                        cols.append(np.interp(t_grid, ch.time_s, np.nan_to_num(ch.values, nan=0.0)))
                    else:
                        cols.append(np.full(n_pts, np.nan))
                for i in range(n_pts):
                    w.writerow([f"{t_grid[i]:.4f}"] + [f"{cols[c][i]:.4f}" for c in range(len(ch_names))])
            return dst

        dst.write_text(serialize_session_to_kstel(sess), encoding="utf-8")
        return dst
