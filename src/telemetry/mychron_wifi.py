"""
AiM MyChron 5 / MyChron 5S / MyChron 6 Real Wi-Fi Protocol Client & OS Discovery (MIT).

Strict Technical Honesty & Platform Safety:
  - Uses ONLY `src/core/proc_launcher.py` (`run_external`) and Python stdlib (`socket`, `struct`).
  - Strictly READ-ONLY on the MyChron logger (HELLO, device-info, session list, session download).
    NEVER writes, modifies, or deletes device configuration or memory on the instrument.
  - Implements the real AiM MyChron Wi-Fi TCP :2000 (`STCP` / `STNC`) chunked transfer protocol
    with UDP :36002 `aim-ka` keepalive and stall detection, allowing direct listing and download
    of `.xrz` / `.xrk` recordings over Wi-Fi from MyChron 5 / 5S / 6 on macOS and Windows.
  - Handles macOS Sequoia/Sonoma SSID redaction (`<redacted>`) by inspecting active Wi-Fi
    interface IPv4 addresses (`10.0.0.x`), default gateway (`10.0.0.1`), and direct TCP :2000 /
    UDP :36002 reachability so the MyChron is detected reliably even without Location Services.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime
import io
import logging
import os
from pathlib import Path
import re
import socket
import struct
import sys
import threading
import time
from typing import Callable

from src.core.proc_launcher import run_external

log = logging.getLogger("KaioScale")

MYCHRON_SSID_RE = re.compile(r"(aim[-_\s]|mychron\s*[56]|m5s|m6|mxm|mxp|solo\s*2)", re.IGNORECASE)
DEFAULT_MYCHRON_AP_IPS: tuple[str, ...] = ("10.0.0.1", "192.168.0.1", "192.168.100.1")
MYCHRON_TCP_PORT = 2000
MYCHRON_UDP_KEEPALIVE_PORT = 36002
MYCHRON_CHUNK_MAX_DATA = 65472  # 0xFFC0

AIM_PROTOCOL_LIMITATIONS_IT = (
    "Connessione AiM MyChron 5 / 5S / 6 in KaioScale:\n"
    "• Modalità Access Point (consigliata): attiva il Wi-Fi sul MyChron (Modalità AP, IP 10.0.0.1) "
    "e collega il Mac/PC alla rete Wi-Fi dello strumento (es. MyChron5 ID xxxxx / AiM-M6-xxxxx).\n"
    "• Modalità Existing Network: inserisci l'IP locale mostrato sul display del MyChron nel campo IP.\n"
    "• Download diretto Wi-Fi (sola lettura): KaioScale comunica su porta TCP 2000 (keepalive UDP 36002) "
    "per elencare tutte le sessioni in memoria (1:/mem/*.xrz) e scaricarle direttamente nell'Archivio "
    "Telemetrie senza modificare o cancellare mai nulla sullo strumento.\n"
    "• Nota macOS 14/15+: macOS può oscurare il nome SSID (<redacted>) se i Servizi di Localizzazione "
    "non sono attivi; KaioScale rileva comunque il MyChron tramite sottorete 10.0.0.x, gateway e handshake TCP 2000.\n"
    "• Nota: chiudi Race Studio 3 durante il download (il MyChron accetta un solo socket TCP 2000 alla volta). "
    "Se il MyChron smette di rispondere, spegni e riaccendi il Wi-Fi sullo strumento."
)


class MyChronProtocolError(RuntimeError):
    """Raised when the MyChron TCP :2000 binary session encounters a transport or framing error."""


@dataclass
class WifiNetworkInfo:
    ssid: str
    signal_pct: int | None = None
    security: str = ""
    is_aim_device: bool = False
    device_hint: str = ""


@dataclass
class MyChronRemoteSession:
    """One recorded telemetry session currently stored inside a connected MyChron logger."""

    filename: str
    remote_path: str
    size_bytes: int = 0
    date_str: str = ""
    time_str: str = ""
    lap_count: int = 0
    best_lap_num: int = 0
    best_lap_str: str = ""
    driver: str = ""
    track: str = ""
    vehicle: str = ""
    championship: str = ""
    venue_type: str = ""
    raw_row: dict[str, str] = field(default_factory=dict)

    @property
    def display_title(self) -> str:
        parts = [p for p in (self.track, self.driver, self.vehicle) if p]
        return " · ".join(parts) if parts else self.filename


@dataclass
class MyChronDeviceInfo:
    """Hardware & user metadata reported by a connected MyChron over TCP :2000."""

    host: str
    port: int = MYCHRON_TCP_PORT
    hardware: str = ""
    device_name: str = ""
    driver: str = ""
    vehicle: str = ""
    championship: str = ""
    raw_fields: dict[str, str] = field(default_factory=dict)


@dataclass
class DeviceProbeResult:
    os_platform: str
    wifi_available: bool
    connected_ssid: str = ""
    connected_is_aim: bool = False
    local_ipv4: str = ""
    gateway_ipv4: str = ""
    visible_aim_networks: list[WifiNetworkInfo] = field(default_factory=list)
    all_visible_networks: list[WifiNetworkInfo] = field(default_factory=list)
    tcp_host: str = ""
    tcp_port: int = MYCHRON_TCP_PORT
    tcp_reachable: bool = False
    tcp_rtt_ms: float | None = None
    tcp_detail: str = ""
    device_info: MyChronDeviceInfo | None = None
    remote_sessions: list[MyChronRemoteSession] = field(default_factory=list)
    remote_list_error: str = ""
    rs3_folders: list[str] = field(default_factory=list)
    usb_volumes: list[str] = field(default_factory=list)
    discovered_files: list[str] = field(default_factory=list)
    status_summary_it: str = ""


def classify_aim_ssid(ssid: str) -> tuple[bool, str]:
    s = (ssid or "").strip()
    if not s or "<redacted>" in s.lower() or not MYCHRON_SSID_RE.search(s):
        return False, ""
    low = s.lower()
    if "mychron6" in low or "mychron 6" in low or "m6" in low:
        return True, "AiM MyChron 6"
    if "5s" in low:
        return True, "AiM MyChron 5S"
    if "mychron5" in low or "mychron 5" in low or "m5" in low:
        return True, "AiM MyChron 5"
    return True, "Dispositivo AiM"


# ----------------------------------------------------------------------
# Clean-room AiM MyChron TCP :2000 (STCP / STNC) Read-Only Client
# ----------------------------------------------------------------------
def pack_aim_frame(tag: bytes, payload: bytes, flag: int = 0) -> bytes:
    """Encode one AiM `<hTAG[len][flag]>PAYLOAD<TAG[cksum]>` wire frame."""
    if len(tag) != 4:
        raise ValueError(f"Tag frame AiM non valido: {tag!r}")
    cksum = sum(payload) & 0xFFFF
    header = b"<h" + tag + struct.pack("<IB", len(payload), flag & 0xFF) + b">"
    trailer = b"<" + tag + struct.pack("<H", cksum) + b">"
    return header + payload + trailer


def build_stnc_body(opcode: int, subcode: int, arg16: int = 0, path: str = "") -> bytes:
    """Build the 64-byte `STNC` command payload (`[8:10]=op`, `[10:12]=sub`, `[16:20]=arg16`, `[24]=1`, `[32:]=path`)."""
    body = bytearray(64)
    struct.pack_into("<HH", body, 8, int(opcode) & 0xFFFF, int(subcode) & 0xFFFF)
    struct.pack_into("<I", body, 16, int(arg16) & 0xFFFFFFFF)
    body[24] = 0x01
    if path:
        raw_p = path.encode("ascii", errors="ignore")[:31]
        body[32 : 32 + len(raw_p)] = raw_p
    return bytes(body)


def _build_clock_payload(now: datetime | None = None) -> bytes:
    dt = now or datetime.now()
    buf = bytearray(68)
    struct.pack_into("<IIIII", buf, 12, dt.year, dt.month, dt.day, dt.hour, dt.minute)
    struct.pack_into("<I", buf, 44, dt.year)
    return bytes(buf)


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    out = bytearray()
    while len(out) < n:
        try:
            chunk = sock.recv(n - len(out))
        except socket.timeout as exc:
            raise MyChronProtocolError("Timeout risposta dal MyChron (connessione bloccata o Wi-Fi perso).") from exc
        except OSError as exc:
            raise MyChronProtocolError(f"Errore socket durante lettura dal MyChron: {exc}") from exc
        if not chunk:
            raise MyChronProtocolError("Il MyChron ha chiuso inaspettatamente la connessione TCP.")
        out.extend(chunk)
    return bytes(out)


def recv_aim_frame(sock: socket.socket) -> tuple[bytes, bytes]:
    """Read and validate one complete AiM wire frame from `sock`, returning `(tag, payload)`."""
    # Synchronize on '<h' header delimiter (tolerates rare leading padding byte)
    hdr_prefix = _recv_exact(sock, 2)
    resync_budget = 64
    while hdr_prefix != b"<h" and resync_budget > 0:
        hdr_prefix = hdr_prefix[1:2] + _recv_exact(sock, 1)
        resync_budget -= 1
    if hdr_prefix != b"<h":
        raise MyChronProtocolError("Intestazione frame AiM '<h' non trovata nello stream.")

    hdr_rest = _recv_exact(sock, 10)
    tag = hdr_rest[0:4]
    plen, _flag = struct.unpack_from("<IB", hdr_rest, 4)
    if hdr_rest[9:10] != b">":
        raise MyChronProtocolError(f"Delimitatore header non valido per frame {tag!r}.")
    if plen > 64 * 1024 * 1024:
        raise MyChronProtocolError(f"Dimensione payload anomala ({plen} B) nel frame {tag!r}.")

    payload = _recv_exact(sock, plen) if plen > 0 else b""
    trailer = _recv_exact(sock, 8)
    if trailer[0:1] != b"<" or trailer[7:8] != b">" or trailer[1:5] != tag:
        raise MyChronProtocolError(f"Trailer frame AiM corrotto per {tag!r}.")
    rx_cksum = struct.unpack_from("<H", trailer, 5)[0]
    calc_cksum = sum(payload) & 0xFFFF
    if rx_cksum != calc_cksum:
        raise MyChronProtocolError(f"Checksum frame {tag!r} non valido (atteso 0x{calc_cksum:04x}, ricevuto 0x{rx_cksum:04x}).")
    return tag, payload


def _parse_nested_info_frames(blob: bytes) -> dict[str, bytes]:
    """Parse nested `<hTAG...>PAYLOAD<TAG..>` sub-frames from a MyChron device-info bundle."""
    out: dict[str, bytes] = {}
    pos = 0
    n = len(blob)
    while pos + 20 <= n:
        if blob[pos : pos + 2] != b"<h":
            pos += 1
            continue
        if blob[pos + 11 : pos + 12] != b">":
            pos += 1
            continue
        tag = blob[pos + 2 : pos + 6]
        plen = struct.unpack_from("<I", blob, pos + 6)[0]
        end_pos = pos + 12 + plen + 8
        if end_pos > n or blob[pos + 12 + plen : pos + 12 + plen + 1] != b"<" or blob[end_pos - 1 : end_pos] != b">":
            pos += 1
            continue
        payload = blob[pos + 12 : pos + 12 + plen]
        key = tag.decode("ascii", errors="replace").strip()
        if key:
            out[key] = payload
        pos = end_pos
    return out


def parse_session_list_csv(raw_bytes: bytes) -> list[MyChronRemoteSession]:
    """Parse the CSV payload returned by MyChron command `0x0024 / 0x0002` into remote session entries."""
    # Trim trailing NULs and decode cleanly
    text = raw_bytes.rstrip(b"\x00").decode("utf-8", errors="replace").strip()
    if not text:
        return []
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []

    rows = list(csv.reader(io.StringIO("\n".join(lines))))
    if not rows:
        return []

    # Detect whether row 0 is a header row (`name,size,date,...`)
    first_low = [c.strip().lower() for c in rows[0]]
    has_header = any(k in first_low for k in ("name", "date", "nlap", "pilota", "track_name", "size"))
    if has_header:
        headers = first_low
        data_rows = rows[1:]
    else:
        headers = [
            "name", "size", "date", "hour", "nlap", "nbest", "best",
            "pilota", "track_name", "veicolo", "campionato", "venue_type",
        ]
        data_rows = rows

    def _col(r: list[str], *names: str) -> str:
        for nm in names:
            if nm in headers:
                idx = headers.index(nm)
                if idx < len(r):
                    return r[idx].strip()
        return ""

    def _int(val: str) -> int:
        try:
            return int(float(val))
        except (TypeError, ValueError):
            return 0

    sessions: list[MyChronRemoteSession] = []
    for r in data_rows:
        if not r or not any(c.strip() for c in r):
            continue
        fname = _col(r, "name", "filename", "file")
        if not fname:
            # Fallback to first cell if it looks like an AiM session filename
            cand = r[0].strip()
            if cand.lower().endswith((".xrz", ".xrk")):
                fname = cand
            else:
                continue
        if "/" in fname or "\\" in fname:
            remote_path = fname if ":" in fname else f"1:/mem/{Path(fname).name}"
            fname_clean = Path(fname).name
        else:
            fname_clean = fname
            remote_path = f"1:/mem/{fname_clean}"

        raw_map = {headers[i]: r[i].strip() for i in range(min(len(headers), len(r)))}
        sessions.append(
            MyChronRemoteSession(
                filename=fname_clean,
                remote_path=remote_path,
                size_bytes=_int(_col(r, "size", "bytes")),
                date_str=_col(r, "date", "data"),
                time_str=_col(r, "hour", "time", "ora"),
                lap_count=_int(_col(r, "nlap", "laps", "giri")),
                best_lap_num=_int(_col(r, "nbest")),
                best_lap_str=_col(r, "best", "best_lap"),
                driver=_col(r, "pilota", "racer", "driver"),
                track=_col(r, "track_name", "track", "venue", "pista"),
                vehicle=_col(r, "veicolo", "vehicle"),
                championship=_col(r, "campionato", "championship"),
                venue_type=_col(r, "venue_type"),
                raw_row=raw_map,
            )
        )

    # Sort newest first when date/filename allows (a_0217 > a_0216)
    sessions.sort(key=lambda s: s.filename, reverse=True)
    return sessions


def probe_mychron_udp_keepalive(host: str, port: int = MYCHRON_UDP_KEEPALIVE_PORT, timeout_s: float = 0.5) -> bool:
    """Send a single read-only `aim-ka` UDP keepalive probe to verify a live MyChron logger."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as us:
            us.settimeout(float(timeout_s))
            us.sendto(b"aim-ka", (host, int(port)))
            data, _ = us.recvfrom(512)
            return len(data) >= 4
    except OSError:
        return False


class MyChronWifiClient:
    """
    Read-only AiM MyChron 5 / 5S / 6 TCP :2000 Wi-Fi session client.
    Supports HELLO handshake, device-info query, full session list CSV download,
    multi-chunk `.xrz`/`.xrk` file download with running-offset ACKs, and UDP `aim-ka` keepalive.
    """

    def __init__(
        self,
        host: str = "10.0.0.1",
        port: int = MYCHRON_TCP_PORT,
        *,
        timeout_s: float = 6.0,
        enable_keepalive: bool = True,
    ) -> None:
        self.host = str(host or "10.0.0.1").strip()
        self.port = int(port)
        self.timeout_s = float(timeout_s)
        self.enable_keepalive = bool(enable_keepalive)
        self._sock: socket.socket | None = None
        self._ka_stop = threading.Event()
        self._ka_thread: threading.Thread | None = None
        self._last_ka_ok: float = 0.0

    def __enter__(self) -> "MyChronWifiClient":
        self.connect()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def connect(self) -> None:
        self.close()
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout_s)
            sock.settimeout(self.timeout_s)
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
        except OSError as exc:
            raise MyChronProtocolError(f"Impossibile aprire TCP {self.host}:{self.port} ({exc}).") from exc

        self._sock = sock
        try:
            # HELLO: STCP payload 00 00 00 00 06 08 00 00 (opcode 0x0806)
            hello_payload = struct.pack("<II", 0, 0x0806)
            sock.sendall(pack_aim_frame(b"STCP", hello_payload))
            tag, reply = recv_aim_frame(sock)
            if tag != b"STCP" or len(reply) < 8:
                raise MyChronProtocolError(f"Risposta HELLO non valida dal MyChron (tag={tag!r}, len={len(reply)}).")
        except Exception:
            self.close()
            raise

        if self.enable_keepalive:
            self._start_keepalive()

    def _start_keepalive(self) -> None:
        self._ka_stop.clear()
        self._last_ka_ok = time.monotonic()

        def _ka_loop():
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as us:
                    us.settimeout(0.8)
                    while not self._ka_stop.is_set():
                        try:
                            us.sendto(b"aim-ka", (self.host, MYCHRON_UDP_KEEPALIVE_PORT))
                            data, _ = us.recvfrom(512)
                            if len(data) >= 4:
                                self._last_ka_ok = time.monotonic()
                        except OSError:
                            pass
                        self._ka_stop.wait(1.1)
            except OSError:
                pass

        self._ka_thread = threading.Thread(target=_ka_loop, name="KaioScaleMyChronKA", daemon=True)
        self._ka_thread.start()

    def close(self) -> None:
        self._ka_stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _read_chunked_transfer(
        self,
        cmd_body: bytes,
        *,
        send_clock_handshake: bool = False,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> bytes:
        """Execute the universal AiM READ transfer: STNC -> hdr#1 -> [clock] -> hdr#2 -> ACK/chunk loop."""
        if self._sock is None:
            raise MyChronProtocolError("Client MyChron non connesso.")
        sock = self._sock
        sock.sendall(pack_aim_frame(b"STNC", cmd_body))

        # Header frame #1 (64 B echo)
        _tag1, hdr1 = recv_aim_frame(sock)
        if len(hdr1) < 20:
            raise MyChronProtocolError(f"Header #1 troppo corto ({len(hdr1)} B).")

        if send_clock_handshake:
            sock.sendall(pack_aim_frame(b"STCP", _build_clock_payload()))
            _tag_ck, _ack_ck = recv_aim_frame(sock)

        # Header frame #2 (64 B with total payload length at offset 16, u32 LE)
        _tag2, hdr2 = recv_aim_frame(sock)
        if len(hdr2) < 20:
            raise MyChronProtocolError(f"Header #2 troppo corto ({len(hdr2)} B).")
        total_size = struct.unpack_from("<I", hdr2, 16)[0]
        if total_size == 0:
            return b""
        if total_size > 128 * 1024 * 1024:
            raise MyChronProtocolError(f"Dimensione trasferimento non valida ({total_size} B).")

        data = bytearray()
        if progress_cb:
            progress_cb(0, total_size)

        # Full multi-chunk ACK loop: ACK = running data byte offset received so far
        max_chunks = max(16, (total_size // 1024) + 128)
        for _ in range(max_chunks):
            if len(data) >= total_size:
                break
            offset = len(data)
            sock.sendall(pack_aim_frame(b"STCP", struct.pack("<I", offset)))
            tag_c, chunk_body = recv_aim_frame(sock)
            if tag_c != b"STCP" or len(chunk_body) < 4:
                raise MyChronProtocolError(f"Chunk dati non valido all'offset {offset} (tag={tag_c!r}, len={len(chunk_body)}).")
            chunk_off = struct.unpack_from("<I", chunk_body, 0)[0]
            payload_part = chunk_body[4:]
            if not payload_part:
                break
            if chunk_off == offset:
                data.extend(payload_part)
            elif chunk_off < offset:
                # Overlapping retransmit: overwrite/append tail cleanly
                end_at = chunk_off + len(payload_part)
                if end_at > len(data):
                    data.extend(payload_part[len(data) - chunk_off :])
            else:
                raise MyChronProtocolError(f"Offset chunk fuori sequenza (atteso {offset}, ricevuto {chunk_off}).")
            if progress_cb:
                progress_cb(min(len(data), total_size), total_size)

        if len(data) < total_size:
            raise MyChronProtocolError(
                f"Trasferimento incompleto dal MyChron ({len(data)}/{total_size} byte ricevuti)."
            )
        return bytes(data[:total_size])

    def read_device_info(self) -> MyChronDeviceInfo:
        """Read hardware & user info bundle (`0x0010 / 0x0001`, arg16=0x40)."""
        raw = self._read_chunked_transfer(
            build_stnc_body(0x0010, 0x0001, arg16=0x40),
            send_clock_handshake=True,
        )
        sub = _parse_nested_info_frames(raw)
        hw_str = sub.get("iHW", b"").rstrip(b"\x00").decode("latin-1", errors="replace").strip()
        usr_raw = sub.get("iUSR", b"").rstrip(b"\x00").decode("latin-1", errors="replace").strip()
        fields: dict[str, str] = {}
        for part in re.split(r"[\r\n|]+", usr_raw):
            if "=" in part:
                k, v = part.split("=", 1)
                fields[k.strip().lower()] = v.strip()
        return MyChronDeviceInfo(
            host=self.host,
            port=self.port,
            hardware=hw_str,
            device_name=fields.get("device", ""),
            driver=fields.get("pilota", ""),
            vehicle=fields.get("veicolo", ""),
            championship=fields.get("campionato", ""),
            raw_fields=fields,
        )

    def list_sessions(self) -> list[MyChronRemoteSession]:
        """Fetch the live CSV catalog of all recorded sessions on the MyChron (`0x0024 / 0x0002`)."""
        raw = self._read_chunked_transfer(build_stnc_body(0x0024, 0x0002))
        return parse_session_list_csv(raw)

    def read_file(
        self,
        remote_path: str,
        *,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> bytes:
        """Download a file from MyChron storage (e.g. `1:/mem/a_0042.xrz`) via chunked `0x0002 / 0x0004`."""
        return self._read_chunked_transfer(
            build_stnc_body(0x0002, 0x0004, path=remote_path),
            progress_cb=progress_cb,
        )


def fetch_mychron_sessions(
    host: str,
    port: int = MYCHRON_TCP_PORT,
    timeout_s: float = 6.0,
) -> tuple[bool, MyChronDeviceInfo | None, list[MyChronRemoteSession], str]:
    """Connect to a MyChron over TCP :2000, read optional device info, and list all stored sessions."""
    dev_info: MyChronDeviceInfo | None = None
    try:
        with MyChronWifiClient(host, port=port, timeout_s=timeout_s, enable_keepalive=True) as cli:
            try:
                dev_info = cli.read_device_info()
            except Exception as exc:
                # Some firmware/MyChron 6 builds may skip clock handshake; reconnect cleanly and list directly
                log.debug("MyChron device_info non disponibile su %s (%s); proseguo con lista sessioni.", host, exc)
                cli.connect()
            sessions = cli.list_sessions()
        if sessions:
            return True, dev_info, sessions, f"Trovate {len(sessions)} sessioni nella memoria del MyChron ({host})."
        return True, dev_info, [], f"MyChron connesso ({host}), ma nessuna sessione trovata in memoria."
    except Exception as exc:
        return False, dev_info, [], str(exc)


def download_mychron_session(
    host: str,
    remote_session: MyChronRemoteSession,
    dest_dir: str | Path,
    *,
    port: int = MYCHRON_TCP_PORT,
    timeout_s: float = 8.0,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """
    Download one recorded session from the MyChron over Wi-Fi with 1 automatic reconnect retry
    on silent MyChron stall, saving atomically to `dest_dir/<filename>`.
    """
    out_dir = Path(dest_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", remote_session.filename) or "mychron_session.xrz"
    if not safe_name.lower().endswith((".xrz", ".xrk")):
        safe_name += ".xrz"
    dst = out_dir / safe_name

    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            with MyChronWifiClient(host, port=port, timeout_s=timeout_s, enable_keepalive=True) as cli:
                raw = cli.read_file(remote_session.remote_path, progress_cb=progress_cb)
            if len(raw) < 16:
                raise MyChronProtocolError(f"File scaricato '{safe_name}' troppo corto ({len(raw)} B).")
            tmp = dst.with_suffix(dst.suffix + ".part")
            tmp.write_bytes(raw)
            tmp.replace(dst)
            return dst
        except Exception as exc:
            last_exc = exc
            log.warning("Download MyChron '%s' tentativo %d/2 fallito: %s", safe_name, attempt + 1, exc)
            time.sleep(0.4)
    raise MyChronProtocolError(f"Download di '{safe_name}' fallito dopo 2 tentativi: {last_exc}")


# ----------------------------------------------------------------------
# OS-Level Wi-Fi, Gateway, Interface IP & Local Storage Discovery
# ----------------------------------------------------------------------
def _get_macos_wifi_device() -> str:
    wifi_dev = "en0"
    r_ports = run_external(["networksetup", "-listallhardwareports"], timeout_s=4.0)
    if r_ports.returncode == 0:
        lines = r_ports.stdout.splitlines()
        for i, ln in enumerate(lines):
            if "wi-fi" in ln.lower() or "airport" in ln.lower():
                if i + 1 < len(lines):
                    m_d = re.search(r"Device:\s*(\S+)", lines[i + 1])
                    if m_d:
                        wifi_dev = m_d.group(1)
                        break
    return wifi_dev


def _detect_local_ipv4_and_gateway(wifi_dev: str = "en0") -> tuple[str, str]:
    local_ip = ""
    gw_ip = ""
    if sys.platform == "darwin":
        r_ip = run_external(["ipconfig", "getifaddr", wifi_dev], timeout_s=3.0)
        if r_ip.returncode == 0:
            cand = r_ip.stdout.strip()
            if re.match(r"^\d+\.\d+\.\d+\.\d+$", cand):
                local_ip = cand
        r_rt = run_external(["route", "-n", "get", "default"], timeout_s=3.0)
        if r_rt.returncode == 0:
            m_gw = re.search(r"gateway:\s*(\d+\.\d+\.\d+\.\d+)", r_rt.stdout)
            if m_gw:
                gw_ip = m_gw.group(1)
        if not gw_ip:
            r_rt10 = run_external(["route", "-n", "get", "10.0.0.1"], timeout_s=2.5)
            if r_rt10.returncode == 0 and wifi_dev in r_rt10.stdout:
                gw_ip = "10.0.0.1"

    if not local_ip:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(0.3)
                s.connect(("10.0.0.1", 80))
                local_ip = str(s.getsockname()[0])
        except Exception:
            pass
    if not local_ip:
        try:
            local_ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            local_ip = ""
    return local_ip, gw_ip


def probe_mychron_tcp(host: str, port: int = MYCHRON_TCP_PORT, timeout_s: float = 1.2) -> tuple[bool, float | None, str]:
    """Perform a real non-blocking TCP handshake probe to verify live logger reachability."""
    clean_host = str(host or "").strip()
    if not clean_host:
        return False, None, "Nessun indirizzo IP specificato."
    t0 = time.perf_counter()
    try:
        with socket.create_connection((clean_host, int(port)), timeout=float(timeout_s)):
            rtt = round((time.perf_counter() - t0) * 1000.0, 1)
            return True, rtt, f"Porta TCP {port} aperta su {clean_host} ({rtt} ms)."
    except socket.timeout:
        return False, None, f"Timeout connessione verso {clean_host}:{port} (dispositivo spento o su sottorete diversa)."
    except ConnectionRefusedError:
        return False, None, f"Connessione rifiutata da {clean_host}:{port} (porta occupata da Race Studio 3 o servizio inattivo)."
    except OSError as exc:
        return False, None, f"{clean_host}:{port} non raggiungibile ({exc})."


def _scan_wifi_windows() -> tuple[bool, str, list[WifiNetworkInfo]]:
    connected_ssid = ""
    visible: list[WifiNetworkInfo] = []
    r_if = run_external(["netsh", "wlan", "show", "interfaces"], timeout_s=5.0)
    if r_if.returncode != 0:
        return False, "", []
    for line in r_if.stdout.splitlines():
        m = re.match(r"^\s*SSID\s*:\s*(.+)$", line)
        if m:
            cand = m.group(1).strip()
            if cand:
                connected_ssid = cand
                break

    r_net = run_external(["netsh", "wlan", "show", "networks", "mode=bssid"], timeout_s=6.0)
    if r_net.returncode == 0:
        cur_ssid = ""
        cur_sec = ""
        cur_sig: int | None = None
        seen: dict[str, WifiNetworkInfo] = {}

        def _flush():
            if not cur_ssid:
                return
            is_aim, hint = classify_aim_ssid(cur_ssid)
            prev = seen.get(cur_ssid)
            if prev is None or ((cur_sig or 0) > (prev.signal_pct or 0)):
                seen[cur_ssid] = WifiNetworkInfo(
                    ssid=cur_ssid,
                    signal_pct=cur_sig,
                    security=cur_sec,
                    is_aim_device=is_aim,
                    device_hint=hint,
                )

        for line in r_net.stdout.splitlines():
            m_s = re.match(r"^\s*SSID\s+\d+\s*:\s*(.*)$", line)
            if m_s:
                _flush()
                cur_ssid = m_s.group(1).strip()
                cur_sec = ""
                cur_sig = None
                continue
            m_auth = re.match(r"^\s*(?:Authentication|Autenticazione)\s*:\s*(.+)$", line, re.IGNORECASE)
            if m_auth:
                cur_sec = m_auth.group(1).strip()
                continue
            m_sig = re.match(r"^\s*(?:Signal|Segnale)\s*:\s*(\d+)%", line, re.IGNORECASE)
            if m_sig:
                cur_sig = int(m_sig.group(1))
        _flush()
        visible = list(seen.values())
    return True, connected_ssid, visible


def _scan_wifi_macos() -> tuple[bool, str, list[WifiNetworkInfo], str]:
    wifi_dev = _get_macos_wifi_device()
    connected_ssid = ""
    visible: list[WifiNetworkInfo] = []

    r_cur = run_external(["networksetup", "-getairportnetwork", wifi_dev], timeout_s=4.0)
    if r_cur.returncode == 0 and ":" in r_cur.stdout:
        cand = r_cur.stdout.split(":", 1)[1].strip()
        if cand and "not associated" not in cand.lower() and "<redacted>" not in cand.lower():
            connected_ssid = cand

    # macOS 14/15+ fallback via ipconfig getsummary (often shows SSID even when networksetup redacts)
    if not connected_ssid:
        r_sum = run_external(["ipconfig", "getsummary", wifi_dev], timeout_s=3.5)
        if r_sum.returncode == 0:
            m_s = re.search(r"^\s*SSID\s*:\s*(.+)$", r_sum.stdout, re.MULTILINE)
            if m_s:
                cand = m_s.group(1).strip()
                if cand and "<redacted>" not in cand.lower():
                    connected_ssid = cand

    r_sp = run_external(["system_profiler", "SPAirPortDataType"], timeout_s=8.0)
    if r_sp.returncode == 0:
        in_nets = False
        seen: set[str] = set()
        for ln in r_sp.stdout.splitlines():
            if "Other Local Wi-Fi Networks:" in ln or "Current Network Information:" in ln:
                in_nets = True
                continue
            if in_nets:
                m_net = re.match(r"^\s{12}([^:\n]+):\s*$", ln)
                if m_net:
                    ssid = m_net.group(1).strip()
                    if (
                        ssid
                        and ssid not in seen
                        and "<redacted>" not in ssid.lower()
                        and ssid not in ("PHY Mode", "Channel", "Network Type", "Security", "Country Code", "Signal / Noise")
                    ):
                        seen.add(ssid)
                        is_aim, hint = classify_aim_ssid(ssid)
                        visible.append(WifiNetworkInfo(ssid=ssid, is_aim_device=is_aim, device_hint=hint))

    if connected_ssid and not any(v.ssid == connected_ssid for v in visible):
        is_aim, hint = classify_aim_ssid(connected_ssid)
        visible.insert(0, WifiNetworkInfo(ssid=connected_ssid, is_aim_device=is_aim, device_hint=hint))

    return True, connected_ssid, visible, wifi_dev


def connect_to_wifi_ssid(ssid: str, password: str = "") -> tuple[bool, str]:
    """Attempt real OS-native Wi-Fi join for a detected MyChron SSID and wait briefly for DHCP."""
    clean_ssid = str(ssid or "").strip()
    if not clean_ssid or any(ch in clean_ssid for ch in "\r\n\x00"):
        return False, "Nome rete Wi-Fi (SSID) non valido."

    if os.name == "nt":
        r = run_external(["netsh", "wlan", "connect", f"name={clean_ssid}", f"ssid={clean_ssid}"], timeout_s=10.0)
        if r.returncode == 0:
            return True, f"Richiesta connessione Wi-Fi Windows inviata a '{clean_ssid}'."
        return (
            False,
            f"Profilo Wi-Fi '{clean_ssid}' non ancora salvato in Windows. "
            "Collegati prima dalla barra Wi-Fi di Windows (con eventuale password WPA2 dello strumento), poi ripeti la scansione.",
        )

    if sys.platform == "darwin":
        wifi_dev = _get_macos_wifi_device()
        args = ["networksetup", "-setairportnetwork", wifi_dev, clean_ssid]
        if password:
            args.append(password)
        r = run_external(args, timeout_s=14.0)
        if r.returncode == 0 and "error" not in r.stdout.lower() and "could not find" not in r.stdout.lower():
            # Wait up to 4.5 s for DHCP lease (10.0.0.x) before scanning MyChron TCP :2000
            deadline = time.monotonic() + 4.5
            while time.monotonic() < deadline:
                lip, _ = _detect_local_ipv4_and_gateway(wifi_dev)
                if lip.startswith("10.0.0.") or probe_mychron_tcp("10.0.0.1", MYCHRON_TCP_PORT, timeout_s=0.4)[0]:
                    break
                time.sleep(0.45)
            return True, f"Connesso alla rete '{clean_ssid}' su macOS ({wifi_dev})."
        return (
            False,
            f"Impossibile associarsi automaticamente a '{clean_ssid}' ({r.stdout.strip() or 'autorizzazione macOS richiesta'}). "
            "Seleziona la rete dal menu Wi-Fi di macOS e clicca 'Scansiona Dispositivi'.",
        )

    return False, "Connessione Wi-Fi automatica supportata su Windows e macOS."


def discover_local_aim_sources(extra_dirs: list[str | Path] | None = None) -> tuple[list[str], list[str], list[str]]:
    """
    Scan real local AiM Race Studio 3 data folders and mounted MyChron 6 USB-C removable volumes.
    Returns `(rs3_folders, usb_volumes, telemetry_file_paths)`.
    """
    rs3_candidates: list[Path] = []
    usb_candidates: list[Path] = []
    home = Path.home()

    if os.name == "nt":
        rs3_candidates.extend([
            Path(r"C:\AIM_SPORT\RaceStudio3\user\data"),
            Path(r"C:\AIM_SPORT\RaceStudio3\data"),
            home / "Documents" / "AIM_SPORT" / "RaceStudio3" / "user" / "data",
            home / "Documents" / "AiM",
        ])
        for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
            drv = Path(f"{letter}:\\")
            try:
                if drv.exists():
                    for marker in ("mem", "MYCHRON", "AIM", "DATA"):
                        sub = drv / marker
                        if sub.is_dir() and any(sub.glob("*.xr*")):
                            usb_candidates.append(sub)
                            break
            except OSError:
                continue
    elif sys.platform == "darwin":
        rs3_candidates.extend([
            home / "Documents" / "AIM_SPORT" / "RaceStudio3" / "user" / "data",
            home / "Documents" / "AiM",
            home / "AIM_SPORT" / "RaceStudio3" / "user" / "data",
        ])
        vols = Path("/Volumes")
        if vols.is_dir():
            for child in vols.iterdir():
                if child.is_dir() and MYCHRON_SSID_RE.search(child.name):
                    usb_candidates.append(child)

    if extra_dirs:
        for ed in extra_dirs:
            p = Path(ed)
            if p.is_dir():
                rs3_candidates.append(p)

    rs3_found = [str(p) for p in dict.fromkeys(rs3_candidates) if p.is_dir()]
    usb_found = [str(p) for p in dict.fromkeys(usb_candidates) if p.is_dir()]

    found_files: list[str] = []
    seen_files: set[str] = set()
    exts = {".xrk", ".xrz", ".csv", ".gpx"}
    for folder_str in rs3_found + usb_found:
        fdir = Path(folder_str)
        try:
            for fp in sorted(fdir.rglob("*"), key=lambda x: x.stat().st_mtime if x.is_file() else 0, reverse=True):
                if fp.is_file() and fp.suffix.lower() in exts:
                    s_fp = str(fp)
                    if s_fp not in seen_files:
                        seen_files.add(s_fp)
                        found_files.append(s_fp)
                        if len(found_files) >= 100:
                            break
        except OSError:
            continue

    return rs3_found, usb_found, found_files


def probe_mychron_environment(
    custom_host: str = "",
    extra_dirs: list[str | Path] | None = None,
    *,
    fetch_sessions: bool = True,
) -> DeviceProbeResult:
    """
    Execute a full real-world environment probe for AiM MyChron 5 / 5S / 6:
      - OS Wi-Fi adapter, visible AiM SSIDs, local IPv4 & default gateway
      - Direct TCP :2000 probe (works even when macOS Sequoia/Sonoma redacts SSID!)
      - If reachable & `fetch_sessions=True`, automatically queries device info and lists all
        recorded sessions stored inside the MyChron (`1:/mem/*.xrz`) via TCP :2000!
      - Local Race Studio 3 data archive & USB-C removable volumes
    """
    wifi_dev = "en0"
    if os.name == "nt":
        wifi_ok, conn_ssid, visible = _scan_wifi_windows()
    elif sys.platform == "darwin":
        wifi_ok, conn_ssid, visible, wifi_dev = _scan_wifi_macos()
    else:
        wifi_ok, conn_ssid, visible = False, "", []

    conn_is_aim, conn_hint = classify_aim_ssid(conn_ssid)
    aim_nets = [n for n in visible if n.is_aim_device]
    local_ip, gw_ip = _detect_local_ipv4_and_gateway(wifi_dev)

    # Build prioritized candidate IP list (handles macOS SSID redaction seamlessly!)
    cand_ips: list[str] = []
    clean_custom = str(custom_host or "").strip()
    if clean_custom:
        cand_ips.append(clean_custom)
    else:
        if gw_ip and gw_ip in DEFAULT_MYCHRON_AP_IPS:
            cand_ips.append(gw_ip)
        if conn_is_aim or local_ip.startswith("10.0.0."):
            for ip in DEFAULT_MYCHRON_AP_IPS:
                if ip not in cand_ips:
                    cand_ips.append(ip)
        elif gw_ip and gw_ip.startswith(("10.0.0.", "192.168.")):
            # Fast check on active gateway + 10.0.0.1 in case macOS redacted the MyChron SSID
            cand_ips.append("10.0.0.1")
            if gw_ip not in cand_ips:
                cand_ips.append(gw_ip)
        else:
            cand_ips.append("10.0.0.1")

    tcp_host = ""
    tcp_ok = False
    tcp_rtt: float | None = None
    tcp_detail = "Nessun dispositivo AiM connesso sulla rete Wi-Fi attiva."

    for idx_ip, cand_ip in enumerate(cand_ips):
        # Quick timeout on speculative probes so scan stays snappy (< 1s when disconnected)
        t_out = 1.2 if (clean_custom or conn_is_aim or local_ip.startswith("10.0.0.")) else (0.55 if idx_ip == 0 else 0.4)
        ok, rtt, det = probe_mychron_tcp(cand_ip, MYCHRON_TCP_PORT, timeout_s=t_out)
        if ok:
            tcp_host = cand_ip
            tcp_ok = True
            tcp_rtt = rtt
            tcp_detail = det
            if not conn_is_aim:
                conn_is_aim = True
                conn_hint = "AiM MyChron (Wi-Fi AP)"
            break
        if idx_ip == 0:
            tcp_host = cand_ip
            tcp_detail = det

    dev_info: MyChronDeviceInfo | None = None
    remote_sessions: list[MyChronRemoteSession] = []
    remote_err = ""
    if tcp_ok and fetch_sessions:
        ok_ls, dev_info, remote_sessions, msg_ls = fetch_mychron_sessions(tcp_host, MYCHRON_TCP_PORT, timeout_s=6.0)
        if not ok_ls:
            remote_err = msg_ls

    rs3_dirs, usb_vols, disc_files = discover_local_aim_sources(extra_dirs=extra_dirs)

    if tcp_ok:
        hw_bit = f" ({dev_info.hardware})" if (dev_info and dev_info.hardware) else ""
        if remote_sessions:
            summary = (
                f"MyChron connesso su {tcp_host}:{MYCHRON_TCP_PORT} ({tcp_rtt} ms){hw_bit} — "
                f"{len(remote_sessions)} sessioni pronte per il download diretto Wi-Fi."
            )
        elif remote_err:
            summary = (
                f"MyChron raggiungibile su {tcp_host}:{MYCHRON_TCP_PORT} ({tcp_rtt} ms), "
                f"ma lettura elenco sessioni non riuscita: {remote_err}"
            )
        else:
            summary = f"MyChron connesso su {tcp_host}:{MYCHRON_TCP_PORT} ({tcp_rtt} ms){hw_bit} — nessuna sessione in memoria."
    elif conn_is_aim:
        summary = f"Connesso a Wi-Fi {conn_hint} ('{conn_ssid}'), ma porta TCP {MYCHRON_TCP_PORT} non risponde ({tcp_detail})."
    elif aim_nets:
        names = ", ".join(n.ssid for n in aim_nets[:3])
        summary = f"Rilevate {len(aim_nets)} reti Wi-Fi AiM/MyChron vicine ({names}). Collegati alla rete dello strumento per elencare le sessioni."
    elif disc_files:
        summary = f"Nessun MyChron su Wi-Fi attivo. Trovati {len(disc_files)} file telemetrici pronti in Race Studio 3 / USB-C."
    else:
        summary = (
            "Nessun MyChron 5/6 rilevato su Wi-Fi (10.0.0.1:2000) o USB-C. "
            "Collegati alla rete Wi-Fi del MyChron dalle impostazioni macOS e clicca 'Scansiona Dispositivi', oppure importa i file manualmente."
        )

    return DeviceProbeResult(
        os_platform=sys.platform,
        wifi_available=wifi_ok,
        connected_ssid=conn_ssid,
        connected_is_aim=conn_is_aim,
        local_ipv4=local_ip,
        gateway_ipv4=gw_ip,
        visible_aim_networks=aim_nets,
        all_visible_networks=visible,
        tcp_host=tcp_host,
        tcp_port=MYCHRON_TCP_PORT,
        tcp_reachable=tcp_ok,
        tcp_rtt_ms=tcp_rtt,
        tcp_detail=tcp_detail,
        device_info=dev_info,
        remote_sessions=remote_sessions,
        remote_list_error=remote_err,
        rs3_folders=rs3_dirs,
        usb_volumes=usb_vols,
        discovered_files=disc_files,
        status_summary_it=summary,
    )
