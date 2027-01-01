"""
Pure-Python + NumPy Native AiM `.xrk` / `.xrz` Binary Telemetry Parser (MIT).

Supports AiM MyChron 5, MyChron 5S, MyChron 6, MXm, MXP, EVO5, and Race Studio 3 exports:
  - Native `.xrk` binary streams
  - Zlib-compressed `.xrz` streams (with partial-stream recovery on truncated recordings)
  - ZIP-wrapped `.xrz` / `.zip` archives containing `.xrk`/`.xrz` files
  - Full CHS/GRP/CNF/ENF channel definitions, S/G/M/c(V1/V2/V3) sample streams, float16/float32/int codecs
  - Full u-blox NAV-SOL GPS pipeline: Vermeille 2003 ECEF->WGS84 LLA, 16-bit rollover unwrap,
    no-fix NaN handling, GPS speed/heading/inline & lateral acceleration, and GPS cross-track lap fallback
  - Zero external heavy dependencies (pure stdlib + NumPy).
"""
from __future__ import annotations

from array import array
from collections import defaultdict
from dataclasses import dataclass
import math
from pathlib import Path
import struct
import uuid
import zipfile
import zlib

import numpy as np

from ..models import TelemetryChannel, TelemetryLap, TelemetrySession, classify_channel
from .base import BaseTelemetryParser, TelemetryParseError


# Known AiM logger model IDs (publicly observed hardware identifiers)
_LOGGER_MODELS: dict[int, str] = {
    649: "AiM MXP 1.3",
    669: "AiM Solo 2 / MX Series",
    793: "AiM MXm",
    822: "AiM MyChron 5S",
    823: "AiM MyChron 5S 2T",
    830: "AiM MyChron 5",
    860: "AiM MyChron 6",
    861: "AiM MyChron 6 2T",
}

_UNIT_MAP: dict[int, tuple[str, int]] = {
    0: ("", 0),
    1: ("%", 2),
    2: ("%/s", 0),
    3: ("g", 2),
    4: ("deg", 1),
    5: ("deg/s", 1),
    6: ("#", 0),
    7: ("Coord", 0),
    8: ("m", 0),
    9: ("Hz", 0),
    10: ("kg/s", 0),
    11: ("#", 0),
    12: ("mm", 0),
    13: ("kW", 0),
    14: ("bar", 2),
    15: ("rpm", 0),
    16: ("km/h", 0),
    17: ("°C", 1),
    18: ("ms", 0),
    19: ("Nm", 0),
    20: ("km/h", 0),
    21: ("mV", 1),
    22: ("l", 1),
    23: ("l*Lap", 0),
    24: ("l/s", 0),
    25: ("Date", 0),
    26: ("time", 0),
    27: ("A", 0),
    28: ("%", 2),
    29: ("rpm/s", 0),
    30: ("lambda", 2),
    31: ("gear", 0),
    32: ("V", 0),
    33: ("%", 2),
    34: ("l/100km", 0),
    35: ("km/l", 0),
    36: ("ft/s²", 0),
    37: ("mG", 0),
    38: ("krpm", 0),
    43: ("kg", 3),
}

# decoder_type -> (numpy_dtype_str, byte_size, is_float, is_gear, interpolate)
_DECODER_SPEC: dict[int, tuple[str, int, bool, bool, bool]] = {
    0: ("<i4", 4, False, False, False),
    1: ("<u2", 2, False, False, True),
    3: ("<i4", 4, False, False, False),
    4: ("<i2", 2, False, False, False),
    6: ("<f4", 4, True, False, True),
    8: ("<i4", 4, False, False, False),
    11: ("<i2", 2, False, False, False),
    12: ("<i4", 4, False, False, False),
    13: ("<u1", 1, False, False, False),
    15: ("<u2", 2, False, True, False),
    20: ("<f2", 2, True, False, True),
    22: ("<i4", 4, False, False, False),
    24: ("<i4", 4, False, False, False),
    26: ("<i4", 4, False, False, False),
    27: ("<i4", 4, False, False, False),
    31: ("<i4", 4, False, False, False),
    32: ("<i4", 4, False, False, False),
    33: ("<i4", 4, False, False, False),
    37: ("<i4", 4, False, False, False),
    38: ("<i4", 4, False, False, False),
    39: ("<i4", 4, False, False, False),
}

_STRING_TOKENS = frozenset({
    "RCR", "VEH", "CMP", "VTY", "NDV", "TMD", "TMT", "NTE",
    "DVER", "MANL", "MODL", "MAN", "MOD",
})

_GEAR_ASCII_MAP = {ord("N"): 0.0, **{ord(c): float(int(c)) for c in "123456789"}}


def _tok_str(wire_tok: int) -> str:
    b = struct.pack("<I", wire_tok)
    if b[3] == 0x20:
        b = b[:3]
    return b.decode("ascii", errors="replace").rstrip("\x00 ")


def _nullterm(raw: bytes | memoryview) -> str:
    b = bytes(raw)
    z = b.find(0)
    if z >= 0:
        b = b[:z]
    return b.decode("latin-1", errors="replace").strip()


@dataclass
class _CHSDef:
    index: int
    name: str
    short_name: str
    unit_type_byte: int
    decoder_type: int
    sample_period_us: int
    data_size: int
    volts: bool
    unit: str
    dec_pts: int
    interpolate: bool


class _XrkAccum:
    """Mutable parse accumulator for one XRK binary stream."""

    def __init__(self) -> None:
        self.channels: dict[int, _CHSDef] = {}
        self.channel_sizes: dict[int, int] = {}
        self.channel_mms: dict[int, int] = {}
        self.group_members: dict[int, list[int]] = {}
        self.group_sizes: dict[int, int] = {}
        self.streams: dict[int, bytearray] = {}
        self.stream_times: dict[int, array] = defaultdict(lambda: array("i"))
        self.last_accepted: dict[tuple, int] = {}
        self.first_timecodes: dict[tuple, int] = {}
        self.exp_pending: dict[int, list] = {}
        self.gps_payloads: list[bytes] = []
        self.gnfi_payloads: list[bytes] = []
        self.laps: list[dict] = []
        self.strings: dict[str, str] = {}
        self.track_name: str = ""
        self.sf_latlon: tuple[float, float] | None = None
        self.model_id: int | None = None
        self.logger_id: int | None = None


def _decompress_xrk_bytes(raw: bytes) -> bytes:
    """Auto-decompress zlib `.xrz` streams or ZIP bundles containing `.xrk`/`.xrz`."""
    if len(raw) >= 4 and raw[:4] == b"PK\x03\x04":
        try:
            import io

            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                cand = next(
                    (n for n in zf.namelist() if n.lower().endswith((".xrk", ".xrz")) and not n.startswith("__MACOSX")),
                    None,
                )
                if cand:
                    raw = zf.read(cand)
        except Exception as exc:
            raise TelemetryParseError(f"Archivio ZIP/XRZ danneggiato: {exc}") from exc

    if len(raw) >= 2 and raw[0] == 0x78 and raw[1] in (0x01, 0x5E, 0x9C, 0xDA):
        deco = zlib.decompressobj()
        try:
            return deco.decompress(raw)
        except zlib.error:
            partial = deco.flush()
            if partial:
                return partial
            raise TelemetryParseError("Stream zlib .xrz corrotto o troncato.")
    return raw


def _parse_chs(payload: memoryview) -> _CHSDef | None:
    if len(payload) < 112:
        return None
    idx = struct.unpack_from("<H", payload, 0)[0]
    unit_byte = payload[12]
    decoder_type = payload[20]
    short_name = _nullterm(payload[24:32])
    long_name = _nullterm(payload[32:56]) or short_name or f"CH_{idx}"
    sample_period_us = struct.unpack_from("<I", payload, 64)[0]
    data_size = payload[72]
    volts = unit_byte == (0x80 | 21)
    u_str, dec_pts = ("V", 2) if volts else _UNIT_MAP.get(unit_byte & 0x7F, ("", 1))
    interp = decoder_type in (1, 6, 20)
    return _CHSDef(
        index=idx,
        name=long_name,
        short_name=short_name,
        unit_type_byte=unit_byte,
        decoder_type=decoder_type,
        sample_period_us=sample_period_us,
        data_size=data_size,
        volts=volts,
        unit=u_str,
        dec_pts=dec_pts,
        interpolate=interp,
    )


def _handle_header(tok: str, payload: memoryview, acc: _XrkAccum, depth: int) -> None:
    if tok in ("GPS", "GPS1"):
        if len(payload) >= 56:
            acc.gps_payloads.append(bytes(payload[:56]))
    elif tok == "GNFI":
        if len(payload) >= 4:
            acc.gnfi_payloads.append(bytes(payload[:32]))
    elif tok == "CHS":
        chs = _parse_chs(payload)
        if chs is not None:
            if chs.index in acc.channels:
                # CNF re-definition updates channel name (last write wins, matching official AiM DLL)
                acc.channels[chs.index].name = chs.name
                acc.channels[chs.index].short_name = chs.short_name
            else:
                acc.channels[chs.index] = chs
                acc.channel_sizes[chs.index] = chs.data_size
                acc.channel_mms[chs.index] = chs.sample_period_us // 1000
    elif tok == "GRP":
        if len(payload) >= 4:
            gidx, cnt = struct.unpack_from("<HH", payload, 0)
            if len(payload) >= 4 + 2 * cnt:
                raw_ch = struct.unpack_from(f"<{cnt}H", payload, 4)
                members = [c for c in raw_ch if c in acc.channel_sizes]
                acc.group_members[gidx] = members
                acc.group_sizes[gidx] = sum(acc.channel_sizes[c] for c in members)
    elif tok == "LAP":
        if len(payload) >= 20:
            segment = payload[1]
            lap_num = struct.unpack_from("<H", payload, 2)[0]
            duration = struct.unpack_from("<I", payload, 4)[0]
            end_time = (
                struct.unpack_from("<I", payload, 28)[0]
                if len(payload) >= 32
                else struct.unpack_from("<I", payload, 16)[0]
            )
            acc.laps.append({
                "segment": int(segment),
                "lap_num": int(lap_num),
                "duration": int(duration),
                "end_time": int(end_time),
            })
    elif tok == "TRK":
        if len(payload) >= 44:
            acc.track_name = _nullterm(payload[:32])
            sf_lat = struct.unpack_from("<i", payload, 36)[0] / 1e7
            sf_lon = struct.unpack_from("<i", payload, 40)[0] / 1e7
            if -90.0 <= sf_lat <= 90.0 and -180.0 <= sf_lon <= 180.0 and (abs(sf_lat) > 1e-4 or abs(sf_lon) > 1e-4):
                acc.sf_latlon = (sf_lat, sf_lon)
    elif tok == "idn":
        if len(payload) >= 10:
            acc.model_id = struct.unpack_from("<H", payload, 0)[0]
            acc.logger_id = struct.unpack_from("<I", payload, 6)[0]
    elif tok in ("iSLV", "SRC"):
        if len(payload) >= 16 and bytes(payload[:3]) == b"idn" and acc.model_id is None:
            acc.model_id = struct.unpack_from("<H", payload, 6)[0]
            acc.logger_id = struct.unpack_from("<I", payload, 12)[0]
    elif tok == "CNF":
        if depth < 4:
            _scan_xrk_stream(payload, acc, depth + 1)
    elif tok == "ENF":
        # ENF carries logger identity (`idn`) and expansion metadata without overriding main CHS
        if depth < 2:
            sub = _XrkAccum()
            _scan_xrk_stream(payload, sub, depth + 1)
            if acc.model_id is None and sub.model_id is not None:
                acc.model_id = sub.model_id
            if acc.logger_id is None and sub.logger_id is not None:
                acc.logger_id = sub.logger_id
            for sk, sv in sub.strings.items():
                acc.strings.setdefault(sk, sv)
    elif tok in _STRING_TOKENS:
        s = _nullterm(payload)
        if s:
            acc.strings[tok] = s


def _emit_expansion_group(ch: int, v2_tc: int, v2_data: bytes, v3_data: bytes | None, acc: _XrkAccum) -> None:
    width = acc.channel_sizes.get(ch, 0)
    buf = v2_data + (v3_data if v3_data is not None else b"")
    if width <= 0 or (len(buf) % width) != 0:
        return
    chunks = [buf[k : k + width] for k in range(0, len(buf), width)]
    ordered = chunks[1:] + chunks[:1]
    mms = acc.channel_mms.get(ch, 0)
    key = ("c", ch)
    last_t = acc.last_accepted.get(key, -1)
    st = acc.streams.get(ch)
    if st is None:
        st = bytearray()
        acc.streams[ch] = st
    times_arr = acc.stream_times[ch]
    for j, raw_s in enumerate(ordered):
        t = v2_tc + j * mms
        if t > last_t:
            last_t = t
            acc.last_accepted[key] = t
            st.extend(raw_s)
            times_arr.append(t)
            acc.first_timecodes.setdefault(key, t)


def _scan_xrk_stream(mv: memoryview, acc: _XrkAccum, depth: int = 0) -> None:
    """Fast linear memoryview scanner over XRK header & data frames with bad-byte resync."""
    n = len(mv)
    pos = 0
    unpack_h = struct.Struct("<IIiB").unpack_from  # wire_tok, pad? No: <h(2) + tok(4) + plen(4) + ver(1) + >(1) = 12
    unpack_hdr = struct.Struct("<IiB").unpack_from
    unpack_ftr = struct.Struct("<IH").unpack_from
    unpack_sg = struct.Struct("<iH").unpack_from
    unpack_m = struct.Struct("<iHH").unpack_from

    ch_sizes = acc.channel_sizes
    ch_mms = acc.channel_mms
    grp_members = acc.group_members
    grp_sizes = acc.group_sizes
    streams = acc.streams
    stream_times = acc.stream_times
    last_acc = acc.last_accepted
    first_tc = acc.first_timecodes
    exp_pending = acc.exp_pending

    while pos + 2 <= n:
        b0 = mv[pos]
        b1 = mv[pos + 1]

        # Header frame: '<h'
        if b0 == 0x3C and b1 == 0x68 and pos + 12 <= n and mv[pos + 11] == 0x3E:
            wire_tok, plen, _ver = unpack_hdr(mv, pos + 2)
            end_frame = pos + 12 + plen + 8
            if plen >= 0 and end_frame <= n and mv[pos + 12 + plen] == 0x3C and mv[end_frame - 1] == 0x3E:
                ftok, cksum = unpack_ftr(mv, pos + 12 + plen + 1)
                if ftok == wire_tok:
                    payload = mv[pos + 12 : pos + 12 + plen]
                    # Checksum verification (fast byte sum)
                    if (sum(payload) & 0xFFFF) == cksum:
                        _handle_header(_tok_str(wire_tok), payload, acc, depth)
                        pos = end_frame
                        continue
            pos += 1
            continue

        # Data frame: '('
        if b0 == 0x28:
            # (S — single channel sample
            if b1 == 0x53 and pos + 9 <= n:
                tc, ch = unpack_sg(mv, pos + 2)
                sz = ch_sizes.get(ch)
                if sz is not None and pos + 8 + sz < n and mv[pos + 8 + sz] == 0x29:
                    key = ("S", ch)
                    if key not in first_tc:
                        first_tc[key] = tc
                    if tc > last_acc.get(key, -1):
                        last_acc[key] = tc
                        st = streams.get(ch)
                        if st is None:
                            st = bytearray()
                            streams[ch] = st
                        st.extend(mv[pos + 8 : pos + 8 + sz])
                        stream_times[ch].append(tc)
                    pos += 9 + sz
                    continue

            # (G — group sample
            if b1 == 0x47 and pos + 9 <= n:
                tc, gidx = unpack_sg(mv, pos + 2)
                gsz = grp_sizes.get(gidx)
                if gsz is not None and pos + 8 + gsz < n and mv[pos + 8 + gsz] == 0x29:
                    key_g = ("G", gidx)
                    if key_g not in first_tc:
                        first_tc[key_g] = tc
                    off = pos + 8
                    for ch in grp_members[gidx]:
                        csz = ch_sizes[ch]
                        k_m = ("G", gidx, ch)
                        if tc > last_acc.get(k_m, -1):
                            last_acc[k_m] = tc
                            st = streams.get(ch)
                            if st is None:
                                st = bytearray()
                                streams[ch] = st
                            st.extend(mv[off : off + csz])
                            stream_times[ch].append(tc)
                        off += csz
                    pos += 9 + gsz
                    continue

            # (M — multi-sample burst
            if b1 == 0x4D and pos + 11 <= n:
                tc, ch, cnt = unpack_m(mv, pos + 2)
                csz = ch_sizes.get(ch)
                if csz is not None:
                    tot = csz * cnt
                    if pos + 10 + tot < n and mv[pos + 10 + tot] == 0x29:
                        key = ("M", ch)
                        if key not in first_tc:
                            first_tc[key] = tc
                        mms = ch_mms.get(ch, 0)
                        if mms > 0 and cnt > 0:
                            last_t = last_acc.get(key, -1)
                            start_k = 0 if last_t < tc else ((last_t - tc) // mms + 1)
                            if start_k < cnt:
                                st = streams.get(ch)
                                if st is None:
                                    st = bytearray()
                                    streams[ch] = st
                                st.extend(mv[pos + 10 + start_k * csz : pos + 10 + tot])
                                t_arr = stream_times[ch]
                                for k in range(start_k, cnt):
                                    t_arr.append(tc + k * mms)
                                last_acc[key] = tc + (cnt - 1) * mms
                        pos += 11 + tot
                        continue

            # (c — expansion channel V1 / V2 / V3
            if b1 == 0x63 and pos + 10 <= n and mv[pos + 5] == 0x84:
                u1 = mv[pos + 2]
                cfield = struct.unpack_from("<H", mv, pos + 3)[0]
                u4 = mv[pos + 6]
                # V1: u1=0x00, u4=0x06, tc@7..11, data@11..11+csz, ')'
                if u1 == 0x00 and u4 == 0x06 and pos + 12 <= n:
                    ch = cfield >> 3
                    csz = ch_sizes.get(ch)
                    if csz is not None and pos + 11 + csz < n and mv[pos + 11 + csz] == 0x29:
                        tc = struct.unpack_from("<i", mv, pos + 7)[0]
                        key = ("c", ch)
                        if key not in first_tc:
                            first_tc[key] = tc
                        if tc > last_acc.get(key, -1):
                            last_acc[key] = tc
                            st = streams.get(ch)
                            if st is None:
                                st = bytearray()
                                streams[ch] = st
                            st.extend(mv[pos + 11 : pos + 11 + csz])
                            stream_times[ch].append(tc)
                        pos += 12 + csz
                        continue
                # V2: u1=0x00, u4=0x08, 16 bytes total (tc@7..11, data@11..15, ')'@15)
                if u1 == 0x00 and u4 == 0x08 and pos + 16 <= n and mv[pos + 15] == 0x29:
                    ch = (cfield & 0x0FFF) >> 3
                    if ch in ch_sizes:
                        tc = struct.unpack_from("<i", mv, pos + 7)[0]
                        pend = exp_pending.get(ch)
                        if pend is None:
                            pend = [None, None]
                            exp_pending[ch] = pend
                        if pend[0] is None:
                            pend[0] = (tc, bytes(mv[pos + 11 : pos + 15]))
                        if (cfield & 0x04) and pend[0] is not None:
                            (v2_tc, v2_d), v3_d = pend[0], pend[1]
                            pend[0] = pend[1] = None
                            _emit_expansion_group(ch, v2_tc, v2_d, v3_d, acc)
                    pos += 16
                    continue
                # V3: u1=0x01, u4=0x02, 10 bytes total (data@7..9, ')'@9)
                if u1 == 0x01 and u4 == 0x02 and pos + 10 <= n and mv[pos + 9] == 0x29:
                    ch = (cfield & 0x0FFF) >> 3
                    if ch in ch_sizes:
                        pend = exp_pending.get(ch)
                        if pend is None:
                            pend = [None, None]
                            exp_pending[ch] = pend
                        if pend[1] is None:
                            pend[1] = bytes(mv[pos + 7 : pos + 9])
                        if (cfield & 0x04) and pend[0] is not None:
                            (v2_tc, v2_d), v3_d = pend[0], pend[1]
                            pend[0] = pend[1] = None
                            _emit_expansion_group(ch, v2_tc, v2_d, v3_d, acc)
                    pos += 10
                    continue

        pos += 1


def _decode_chs_stream(raw: bytearray, chs: _CHSDef) -> np.ndarray | None:
    width = chs.data_size
    if width <= 0 or len(raw) == 0 or (len(raw) % width) != 0:
        return None
    if chs.name in ("Calculated_Gear", "PreCalcGear") and width >= 8:
        slots = np.frombuffer(raw, dtype=np.uint8).reshape(-1, width)[:, :8]
        u64 = slots.copy().view("<u8").reshape(-1)
        vals = np.where((u64 & (1 << 19)) != 0, 0.0, ((u64 >> 16) & 7).astype(np.float64))
        return vals
    spec = _DECODER_SPEC.get(chs.decoder_type)
    if spec is None:
        return None
    dt_str, fsz, is_float, is_gear, _ = spec
    if fsz > width:
        return None
    slots = np.frombuffer(raw, dtype=np.uint8).reshape(-1, width)[:, :fsz]
    arr = slots.copy().view(np.dtype(dt_str)).reshape(-1)
    vals = arr.astype(np.float64)
    if is_float:
        vals = np.where(np.isfinite(vals), vals, np.nan)
    elif is_gear:
        out = vals.copy()
        for code_i, gear_v in _GEAR_ASCII_MAP.items():
            out[arr == code_i] = gear_v
        vals = out
    if chs.volts:
        vals = vals / 1000.0
    return vals


def _ecef_to_lla_vermeille(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Closed-form WGS84 ECEF (m) -> (lat_deg, lon_deg, alt_m) via Vermeille (2003)."""
    a = 6378137.0
    e2 = 6.6943799901413165e-3
    e4 = e2 * e2
    p = (x * x + y * y) / (a * a)
    q = ((1.0 - e2) / (a * a)) * (z * z)
    r = (p + q - e4) / 6.0
    s = e4 * p * q / (4.0 * np.maximum(r * r * r, 1e-30))
    t = np.cbrt(1.0 + s + np.sqrt(np.maximum(0.0, s * (2.0 + s))))
    u = r * (1.0 + t + 1.0 / np.maximum(t, 1e-30))
    v = np.sqrt(np.maximum(0.0, u * u + e4 * q))
    w = e2 * (u + v - q) / (2.0 * np.maximum(v, 1e-30))
    k = np.sqrt(np.maximum(0.0, u + v + w * w)) - w
    d = k * np.sqrt(x * x + y * y) / np.maximum(k + e2, 1e-30)
    hyp = np.sqrt(d * d + z * z)
    lat = np.degrees(2.0 * np.arctan2(z, d + hyp))
    lon = np.degrees(np.arctan2(y, x))
    alt = ((k + e2 - 1.0) / np.maximum(k, 1e-30)) * hyp
    return lat, lon, alt


def _fix_gps_timecodes(tc: np.ndarray) -> np.ndarray:
    """Repair 16-bit rollover corruption in AiM GPS timecode streams via phase unwrap."""
    if len(tc) < 2 or bool(np.all(np.diff(tc) >= 0)):
        return tc.astype(np.int64, copy=True)
    out = np.empty(len(tc), dtype=np.int64)
    out[0] = int(tc[0])
    for i in range(1, len(tc)):
        d = int(tc[i]) - int(out[i - 1])
        folded = ((d & 0xFFFF) ^ 0x8000) - 0x8000
        out[i] = out[i - 1] + folded
    return out


def _decode_gps_channels(
    acc: _XrkAccum, time_offset_ms: int
) -> tuple[dict[str, TelemetryChannel], np.ndarray | None, np.ndarray | None, np.ndarray | None]:
    """Decode u-blox NAV-SOL GPS frames into real GPS telemetry channels."""
    if not acc.gps_payloads:
        return {}, None, None, None
    blob = b"".join(acc.gps_payloads)
    dt = np.dtype([
        ("tc", "<i4"),
        ("iTOW", "<u4"),
        ("fTOW", "<i4"),
        ("week", "<u2"),
        ("gpsFix", "<u1"),
        ("flags", "<u1"),
        ("ecefX", "<i4"),
        ("ecefY", "<i4"),
        ("ecefZ", "<i4"),
        ("pAcc", "<u4"),
        ("ecefVX", "<i4"),
        ("ecefVY", "<i4"),
        ("ecefVZ", "<i4"),
        ("sAcc", "<u4"),
        ("pDOP", "<u2"),
        ("res1", "<u1"),
        ("numSV", "<u1"),
        ("res2", "<u4"),
    ])
    recs = np.frombuffer(blob, dtype=dt)
    tc_fixed = _fix_gps_timecodes(recs["tc"])
    t_s = (tc_fixed - int(time_offset_ms)) / 1000.0

    # Keep monotonically non-decreasing unique timestamps
    if len(t_s) >= 2:
        keep = np.concatenate(([True], np.diff(t_s) > 0.0))
        recs = recs[keep]
        t_s = t_s[keep]

    ex = recs["ecefX"].astype(np.float64) / 100.0
    ey = recs["ecefY"].astype(np.float64) / 100.0
    ez = recs["ecefZ"].astype(np.float64) / 100.0
    nofix = (recs["ecefX"] == 0) & (recs["ecefY"] == 0) & (recs["ecefZ"] == 0)

    lat, lon, alt = _ecef_to_lla_vermeille(ex, ey, ez)
    lat = np.where(nofix, np.nan, lat)
    lon = np.where(nofix, np.nan, lon)
    alt = np.where(nofix, np.nan, alt)

    vx = recs["ecefVX"].astype(np.float64) / 100.0
    vy = recs["ecefVY"].astype(np.float64) / 100.0
    vz = recs["ecefVZ"].astype(np.float64) / 100.0
    speed_ms = np.sqrt(vx * vx + vy * vy + vz * vz)
    speed_kmh = speed_ms * 3.6

    # ENU velocity for heading, inline acceleration, and lateral acceleration
    lat_r = np.radians(np.nan_to_num(lat, nan=0.0))
    lon_r = np.radians(np.nan_to_num(lon, nan=0.0))
    v_east = -np.sin(lon_r) * vx + np.cos(lon_r) * vy
    v_north = -np.sin(lat_r) * np.cos(lon_r) * vx - np.sin(lat_r) * np.sin(lon_r) * vy + np.cos(lat_r) * vz
    heading_rad = np.arctan2(v_east, v_north)
    heading_unwrap = np.unwrap(heading_rad)

    inline_g = np.zeros_like(speed_ms)
    lat_g = np.zeros_like(speed_ms)
    if len(t_s) >= 2:
        dt_s = np.gradient(t_s)
        dt_safe = np.where(np.abs(dt_s) > 1e-4, dt_s, np.nan)
        inline_g = np.gradient(speed_ms) / (dt_safe * 9.80665)
        yaw_rad_s = np.gradient(heading_unwrap) / dt_safe
        lat_g = (speed_ms * yaw_rad_s) / 9.80665
        bad_pos = nofix | np.concatenate(([False], nofix[:-1]))
        lat_g = np.where(bad_pos, np.nan, lat_g)

    ch_map: dict[str, TelemetryChannel] = {
        "GPS Speed": TelemetryChannel("GPS Speed", "km/h", t_s, speed_kmh, category="speed", dec_pts=1),
        "GPS Latitude": TelemetryChannel("GPS Latitude", "deg", t_s, lat, category="gps", dec_pts=6),
        "GPS Longitude": TelemetryChannel("GPS Longitude", "deg", t_s, lon, category="gps", dec_pts=6),
        "GPS Altitude": TelemetryChannel("GPS Altitude", "m", t_s, alt, category="gps", dec_pts=1),
        "GPS InlineAcc": TelemetryChannel("GPS InlineAcc", "g", t_s, inline_g, category="acceleration", dec_pts=2),
        "GPS LateralAcc": TelemetryChannel("GPS LateralAcc", "g", t_s, lat_g, category="acceleration", dec_pts=2),
        "GPS Satellites": TelemetryChannel(
            "GPS Satellites", "#", t_s, recs["numSV"].astype(np.float64), category="gps", interpolate=False, dec_pts=0
        ),
    }
    return ch_map, t_s, lat, lon


def _detect_laps_from_gps(
    t_s: np.ndarray,
    lat: np.ndarray,
    lon: np.ndarray,
    speed_kmh: np.ndarray,
    sf_latlon: tuple[float, float] | None,
) -> list[TelemetryLap]:
    """Fallback GPS start/finish crossing lap detector when LAP markers are absent."""
    fin = np.isfinite(lat) & np.isfinite(lon)
    if int(np.sum(fin)) < 20 or sf_latlon is None:
        return []
    sf_lat, sf_lon = sf_latlon
    cos_lat = math.cos(math.radians(sf_lat))
    dx = (lon - sf_lon) * 111320.0 * cos_lat
    dy = (lat - sf_lat) * 110540.0
    dist = np.hypot(dx, dy)

    crossings: list[float] = []
    min_lap_s = 12.0
    i = 1
    n = len(t_s)
    while i < n - 1:
        if fin[i] and dist[i] < 25.0 and speed_kmh[i] > 12.0:
            # Find local minimum of distance within this crossing window
            j = i
            best_k = i
            while j < n and fin[j] and dist[j] < 30.0:
                if dist[j] < dist[best_k]:
                    best_k = j
                j += 1
            ct = float(t_s[best_k])
            if not crossings or (ct - crossings[-1]) >= min_lap_s:
                crossings.append(ct)
            i = j
        else:
            i += 1

    if len(crossings) < 2:
        return []

    laps: list[TelemetryLap] = []
    # Optional out-lap before first crossing
    if crossings[0] > 2.0:
        laps.append(TelemetryLap(1, 0.0, crossings[0], crossings[0], lap_type="out"))
    for k in range(len(crossings) - 1):
        s_t, e_t = crossings[k], crossings[k + 1]
        laps.append(TelemetryLap(len(laps) + 1, s_t, e_t, e_t - s_t, lap_type="full"))
    if float(t_s[-1]) - crossings[-1] > 2.0:
        s_t, e_t = crossings[-1], float(t_s[-1])
        laps.append(TelemetryLap(len(laps) + 1, s_t, e_t, e_t - s_t, lap_type="in"))
    return laps


def _populate_lap_stats(session: TelemetrySession) -> None:
    """Populate per-lap real Vmax, Vavg, and RPM max strictly from existing channels."""
    sp_ch = session.find_speed_channel()
    rpm_ch = session.find_rpm_channel()
    for lp in session.laps:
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


class AimXrkParser(BaseTelemetryParser):
    """Native binary parser for AiM `.xrk` and `.xrz` telemetry recordings."""

    format_id = "aim_xrk"
    format_label = "AiM MyChron / Race Studio (.xrk / .xrz)"
    extensions = (".xrk", ".xrz")

    def can_parse(self, path: Path, head_bytes: bytes) -> bool:
        ext = path.suffix.lower()
        if ext in self.extensions:
            return True
        if head_bytes.startswith(b"<h"):
            return True
        return False

    def parse(self, path: Path) -> TelemetrySession:
        raw_bytes = path.read_bytes()
        data = _decompress_xrk_bytes(raw_bytes)
        if len(data) < 24 or (b"<h" not in data[:4096]):
            raise TelemetryParseError(
                f"Il file '{path.name}' non contiene intestazioni AiM XRK valide (file danneggiato o formato errato)."
            )

        acc = _XrkAccum()
        _scan_xrk_stream(memoryview(data), acc, depth=0)

        if not acc.channels and not acc.gps_payloads:
            raise TelemetryParseError(
                f"Nessun canale o dato GPS leggibile trovato in '{path.name}'."
            )

        # Compute session time offset (minimum of first LAP start, first data stream, first GPS record)
        candidates: list[int] = []
        if acc.laps:
            candidates.append(acc.laps[0]["end_time"] - acc.laps[0]["duration"])
        candidates.extend(acc.first_timecodes.values())
        if acc.gps_payloads:
            candidates.append(struct.unpack_from("<i", acc.gps_payloads[0], 0)[0])
        time_offset_ms = min(candidates) if candidates else 0

        channels: dict[str, TelemetryChannel] = {}
        gps_chs, gps_t, gps_lat, gps_lon = _decode_gps_channels(acc, time_offset_ms)
        channels.update(gps_chs)

        # Disambiguate duplicate channel names identically to AiM DLL
        seen_names: dict[str, int] = {nm: 1 for nm in channels}
        for idx in sorted(acc.channels):
            chs = acc.channels[idx]
            base_nm = chs.name
            k = seen_names.get(base_nm, 0) + 1
            seen_names[base_nm] = k
            disp_name = base_nm if k == 1 else f"{base_nm} dup {k}"
            raw_stream = acc.streams.get(idx)
            if not raw_stream:
                continue
            vals = _decode_chs_stream(raw_stream, chs)
            if vals is None or len(vals) == 0:
                continue
            tc_raw = np.frombuffer(acc.stream_times[idx], dtype=np.int32).astype(np.int64)
            n_min = min(len(tc_raw), len(vals))
            if n_min == 0:
                continue
            t_s = (tc_raw[:n_min] - time_offset_ms) / 1000.0
            v_arr = vals[:n_min]
            # Skip channels whose every sample is non-finite (e.g. disconnected external voltage)
            if not bool(np.any(np.isfinite(v_arr))):
                continue
            channels[disp_name] = TelemetryChannel(
                name=disp_name,
                unit=chs.unit,
                time_s=t_s,
                values=v_arr,
                category=classify_channel(disp_name, chs.unit),
                interpolate=chs.interpolate,
                dec_pts=chs.dec_pts,
                source_name=chs.name,
            )

        if not channels:
            raise TelemetryParseError(f"Il file '{path.name}' non contiene campioni numerici validi.")

        # Compute total session duration
        max_t = 0.0
        for ch in channels.values():
            if len(ch.time_s) > 0:
                max_t = max(max_t, float(ch.time_s[-1]))

        # Build lap list from segment-0 LAP messages
        laps: list[TelemetryLap] = []
        seen_lap_nums: set[int] = set()
        raw_laps: list[tuple[int, float, float]] = []
        for lp in acc.laps:
            if lp["segment"] != 0:
                continue
            lnum = lp["lap_num"]
            if lnum in seen_lap_nums:
                continue
            seen_lap_nums.add(lnum)
            end_s = (lp["end_time"] - time_offset_ms) / 1000.0
            dur_s = lp["duration"] / 1000.0
            start_s = end_s - dur_s
            raw_laps.append((lnum, max(0.0, start_s), max(0.0, end_s)))

        if raw_laps:
            for idx_l, (_lnum, st_s, en_s) in enumerate(raw_laps):
                dur_s = max(0.0, en_s - st_s)
                ltype = "out" if (idx_l == 0 and st_s <= 0.05 and len(raw_laps) > 1) else "full"
                laps.append(TelemetryLap(idx_l + 1, st_s, en_s, dur_s, lap_type=ltype))
            # Classify last lap as "in" if GPS end position is >35 m from S/F
            if len(laps) > 1 and gps_t is not None and gps_lat is not None and gps_lon is not None and acc.sf_latlon:
                fin_idx = np.where(np.isfinite(gps_lat) & np.isfinite(gps_lon))[0]
                if len(fin_idx) > 0:
                    last_i = int(fin_idx[-1])
                    sf_lat, sf_lon = acc.sf_latlon
                    d_end = math.hypot(
                        (float(gps_lon[last_i]) - sf_lon) * 111320.0 * math.cos(math.radians(sf_lat)),
                        (float(gps_lat[last_i]) - sf_lat) * 110540.0,
                    )
                    if d_end > 35.0 and laps[-1].lap_type == "full":
                        laps[-1].lap_type = "in"
                        laps[-1].label = f"Giro {laps[-1].lap_number} (Rientro)"
        elif gps_t is not None and gps_lat is not None and gps_lon is not None and "GPS Speed" in channels:
            from ..analysis import detect_oval_gps_laps_from_arrays

            laps, det_sf = detect_oval_gps_laps_from_arrays(
                gps_t,
                gps_lat,
                gps_lon,
                channels["GPS Speed"].values,
                sf_latlon=acc.sf_latlon,
            )
            if det_sf is not None and acc.sf_latlon is None:
                acc.sf_latlon = det_sf
            if not laps:
                laps = _detect_laps_from_gps(gps_t, gps_lat, gps_lon, channels["GPS Speed"].values, acc.sf_latlon)

        if not laps:
            laps = [TelemetryLap(1, 0.0, max_t, max_t, label="Sessione Completa", lap_type="full")]

        has_gps = bool(
            gps_lat is not None
            and gps_lon is not None
            and int(np.sum(np.isfinite(gps_lat) & np.isfinite(gps_lon))) >= 10
        )

        # Resolve device model name
        dev_name = acc.strings.get("NDV", "")
        model_label = _LOGGER_MODELS.get(acc.model_id or -1, "")
        if model_label and dev_name and model_label.lower() not in dev_name.lower():
            device = f"{model_label} ({dev_name})"
        else:
            device = model_label or dev_name or (f"AiM Logger (ID {acc.model_id})" if acc.model_id else "AiM MyChron / Logger")

        meta = dict(acc.strings)
        if acc.model_id is not None:
            meta["Logger Model ID"] = str(acc.model_id)
        if acc.logger_id is not None:
            meta["Logger Serial"] = str(acc.logger_id)

        session = TelemetrySession(
            session_id=uuid.uuid4().hex[:16],
            name=path.stem,
            source_format="aim_xrz" if path.suffix.lower() == ".xrz" else "aim_xrk",
            original_filename=path.name,
            driver=acc.strings.get("RCR", ""),
            date_str=acc.strings.get("TMD", ""),
            time_str=acc.strings.get("TMT", ""),
            track=acc.track_name or acc.strings.get("CMP", ""),
            vehicle=acc.strings.get("VEH", ""),
            device=device,
            notes=acc.strings.get("NTE", ""),
            duration_s=round(max_t, 3),
            has_gps=has_gps,
            start_finish_latlon=acc.sf_latlon,
            channels=channels,
            laps=laps,
            metadata=meta,
        )
        _populate_lap_stats(session)
        return session
