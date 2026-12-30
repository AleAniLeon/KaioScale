"""
AiM MyChron 5 / MyChron 5S / MyChron 6 Real OS-Level Wi-Fi & Local Storage Discovery.

Strict Technical Honesty & Platform Safety:
  - Uses ONLY `src/core/proc_launcher.py` (`run_external`) and stdlib `socket` (zero raw subprocess imports).
  - NEVER fakes or simulates a non-existent device connection.
  - Detects real OS Wi-Fi interfaces, connected SSID, visible MyChron/AiM access points,
    local IPv4/subnet, real TCP reachability on AiM logger port 2000 (default AP 10.0.0.1 or
    custom Existing-Network LAN IP), plus local AiM Race Studio 3 data folders and mounted
    MyChron 6 USB-C removable storage volumes.
  - Transparently documents AiM's official protocol constraints: AiM does not publish an
    official open Wi-Fi download API for MyChron 5/6 (downloads over Wi-Fi use AiM's
    proprietary Race Studio 3 protocol).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import socket
import sys
import time

from src.core.proc_launcher import run_external


MYCHRON_SSID_RE = re.compile(r"(aim[-_\s]|mychron\s*[56]|m5s|mxm|mxp|solo\s*2)", re.IGNORECASE)
DEFAULT_MYCHRON_AP_IPS: tuple[str, ...] = ("10.0.0.1", "192.168.0.1", "192.168.100.1")
MYCHRON_TCP_PORT = 2000

AIM_PROTOCOL_LIMITATIONS_IT = (
    "Stato tecnico ufficiale AiM MyChron 5 / 5S / 6:\n"
    "• Modalità Wi-Fi: MyChron 5/5S e MyChron 6 supportano sia 'Access Point' (rete propria, es. "
    "MyChron5 / AiM-M5-xxxx su 10.0.0.1 o 192.168.0.x) sia 'Existing Network' (stesso router Wi-Fi del PC).\n"
    "• Limitazione protocollare AiM: AiM Tech non pubblica un'API Wi-Fi ufficiale aperta per il "
    "download diretto dei file dalla memoria interna; il trasferimento Wi-Fi utilizza il protocollo "
    "proprietario di AiM Race Studio 3 (porta TCP 2000 su MyChron 5/5S; MyChron 6 usa anche USB-C).\n"
    "• Cosa fa realmente KaioScale:\n"
    "  1. Rileva automaticamente le reti Wi-Fi AiM/MyChron visibili e la connessione attiva su Windows e macOS.\n"
    "  2. Verifica la raggiungibilità TCP reale dello strumento sull'IP AP o di rete locale.\n"
    "  3. Scansiona automaticamente la cartella dati di Race Studio 3 e i volumi USB-C MyChron 6 collegati "
    "per importare in un clic tutti i file nativi .xrk / .xrz / .csv senza perdere gli originali."
)


@dataclass
class WifiNetworkInfo:
    ssid: str
    signal_pct: int | None = None
    security: str = ""
    is_aim_device: bool = False
    device_hint: str = ""


@dataclass
class DeviceProbeResult:
    os_platform: str
    wifi_available: bool
    connected_ssid: str = ""
    connected_is_aim: bool = False
    local_ipv4: str = ""
    visible_aim_networks: list[WifiNetworkInfo] = field(default_factory=list)
    all_visible_networks: list[WifiNetworkInfo] = field(default_factory=list)
    tcp_host: str = ""
    tcp_port: int = MYCHRON_TCP_PORT
    tcp_reachable: bool = False
    tcp_rtt_ms: float | None = None
    tcp_detail: str = ""
    rs3_folders: list[str] = field(default_factory=list)
    usb_volumes: list[str] = field(default_factory=list)
    discovered_files: list[str] = field(default_factory=list)
    status_summary_it: str = ""


def classify_aim_ssid(ssid: str) -> tuple[bool, str]:
    s = (ssid or "").strip()
    if not s or not MYCHRON_SSID_RE.search(s):
        return False, ""
    low = s.lower()
    if "mychron6" in low or "mychron 6" in low or "m6" in low:
        return True, "AiM MyChron 6"
    if "5s" in low:
        return True, "AiM MyChron 5S"
    if "mychron5" in low or "mychron 5" in low or "m5" in low:
        return True, "AiM MyChron 5"
    return True, "Dispositivo AiM"


def _detect_local_ipv4() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.3)
            s.connect(("10.0.0.1", 80))
            return str(s.getsockname()[0])
    except Exception:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except Exception:
        return ""


def probe_mychron_tcp(host: str, port: int = MYCHRON_TCP_PORT, timeout_s: float = 1.2) -> tuple[bool, float | None, str]:
    """Perform a real non-blocking TCP handshake probe to verify live logger reachability."""
    clean_host = str(host or "").strip()
    if not clean_host:
        return False, None, "Nessun indirizzo IP specificato."
    t0 = time.perf_counter()
    try:
        with socket.create_connection((clean_host, int(port)), timeout=float(timeout_s)):
            rtt = round((time.perf_counter() - t0) * 1000.0, 1)
            return True, rtt, f"Porta TCP {port} aperta su {clean_host} ({rtt} ms). Chiudi Race Studio 3 se la sessione risulta occupata."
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


def _scan_wifi_macos() -> tuple[bool, str, list[WifiNetworkInfo]]:
    connected_ssid = ""
    visible: list[WifiNetworkInfo] = []
    # Find Wi-Fi hardware port (usually en0)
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

    r_cur = run_external(["networksetup", "-getairportnetwork", wifi_dev], timeout_s=4.0)
    if r_cur.returncode == 0 and ":" in r_cur.stdout:
        cand = r_cur.stdout.split(":", 1)[1].strip()
        if cand and "not associated" not in cand.lower():
            connected_ssid = cand

    r_sp = run_external(["system_profiler", "SPAirPortDataType"], timeout_s=8.0)
    if r_sp.returncode == 0:
        in_other = False
        seen: set[str] = set()
        for ln in r_sp.stdout.splitlines():
            if "Other Local Wi-Fi Networks:" in ln or "Current Network Information:" in ln:
                in_other = True
                continue
            if in_other:
                m_net = re.match(r"^\s{12}([^:\n]+):\s*$", ln)
                if m_net:
                    ssid = m_net.group(1).strip()
                    if ssid and ssid not in seen and ssid not in ("PHY Mode", "Channel", "Network Type", "Security"):
                        seen.add(ssid)
                        is_aim, hint = classify_aim_ssid(ssid)
                        visible.append(WifiNetworkInfo(ssid=ssid, is_aim_device=is_aim, device_hint=hint))
    return (r_ports.returncode == 0 or r_cur.returncode == 0), connected_ssid, visible


def connect_to_wifi_ssid(ssid: str, password: str = "") -> tuple[bool, str]:
    """Attempt real OS-native Wi-Fi join for a detected MyChron SSID (Windows netsh / macOS networksetup)."""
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
        args = ["networksetup", "-setairportnetwork", "en0", clean_ssid]
        if password:
            args.append(password)
        r = run_external(args, timeout_s=12.0)
        if r.returncode == 0 and "error" not in r.stdout.lower():
            return True, f"Connesso a '{clean_ssid}' su macOS."
        return (
            False,
            f"Impossibile associarsi automaticamente a '{clean_ssid}' ({r.stdout.strip() or 'autorizzazione macOS richiesta'}). "
            "Seleziona la rete dal menu Wi-Fi di macOS e ripeti la scansione.",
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
        # Scan removable drive letters (D:..Z:) for MyChron USB-C mass storage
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


def probe_mychron_environment(custom_host: str = "", extra_dirs: list[str | Path] | None = None) -> DeviceProbeResult:
    """
    Execute a full real-world environment probe for AiM MyChron 5 / 5S / 6:
      - OS Wi-Fi adapter & visible AiM SSIDs
      - Active Wi-Fi SSID & local IPv4
      - Real TCP socket probe (only when custom_host provided OR connected to an AiM SSID/10.0.0.x subnet)
      - Local Race Studio 3 data archive & USB-C removable volumes
    """
    if os.name == "nt":
        wifi_ok, conn_ssid, visible = _scan_wifi_windows()
    elif sys.platform == "darwin":
        wifi_ok, conn_ssid, visible = _scan_wifi_macos()
    else:
        wifi_ok, conn_ssid, visible = False, "", []

    conn_is_aim, conn_hint = classify_aim_ssid(conn_ssid)
    aim_nets = [n for n in visible if n.is_aim_device]
    local_ip = _detect_local_ipv4()

    tcp_host = str(custom_host or "").strip()
    tcp_ok = False
    tcp_rtt: float | None = None
    tcp_detail = "Nessun dispositivo AiM connesso sulla rete Wi-Fi attiva."

    if tcp_host:
        tcp_ok, tcp_rtt, tcp_detail = probe_mychron_tcp(tcp_host, MYCHRON_TCP_PORT, timeout_s=1.2)
    elif conn_is_aim or local_ip.startswith("10.0.0."):
        for cand_ip in DEFAULT_MYCHRON_AP_IPS:
            ok, rtt, det = probe_mychron_tcp(cand_ip, MYCHRON_TCP_PORT, timeout_s=0.9)
            tcp_host = cand_ip
            tcp_detail = det
            if ok:
                tcp_ok = True
                tcp_rtt = rtt
                break

    rs3_dirs, usb_vols, disc_files = discover_local_aim_sources(extra_dirs=extra_dirs)

    if tcp_ok:
        summary = f"Strumento AiM rilevato e raggiungibile su {tcp_host}:{MYCHRON_TCP_PORT} ({tcp_rtt} ms) — SSID '{conn_ssid or 'LAN'}'."
    elif conn_is_aim:
        summary = f"Connesso a Wi-Fi {conn_hint} ('{conn_ssid}'), ma porta TCP {MYCHRON_TCP_PORT} non risponde ({tcp_detail})."
    elif aim_nets:
        names = ", ".join(n.ssid for n in aim_nets[:3])
        summary = f"Rilevate {len(aim_nets)} reti Wi-Fi AiM/MyChron vicine ({names}). Collegati alla rete dello strumento o importa da file/RS3."
    elif disc_files:
        summary = f"Nessun MyChron su Wi-Fi attivo. Trovati {len(disc_files)} file telemetrici pronti in Race Studio 3 / USB-C."
    else:
        summary = "Nessun MyChron 5/6 rilevato su Wi-Fi o USB-C. Accendi il Wi-Fi sul MyChron oppure importa i file manualmente (.xrk / .xrz / .csv)."

    return DeviceProbeResult(
        os_platform=sys.platform,
        wifi_available=wifi_ok,
        connected_ssid=conn_ssid,
        connected_is_aim=conn_is_aim,
        local_ipv4=local_ip,
        visible_aim_networks=aim_nets,
        all_visible_networks=visible,
        tcp_host=tcp_host,
        tcp_port=MYCHRON_TCP_PORT,
        tcp_reachable=tcp_ok,
        tcp_rtt_ms=tcp_rtt,
        tcp_detail=tcp_detail,
        rs3_folders=rs3_dirs,
        usb_volumes=usb_vols,
        discovered_files=disc_files,
        status_summary_it=summary,
    )
