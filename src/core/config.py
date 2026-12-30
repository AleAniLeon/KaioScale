"""
Application paths, writable workspace resolution, rotating file logging,
CPU core detection (N-1), and JSON preset persistence.
"""
import ctypes
import os
import shutil
import struct
import sys
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .constants import DEFAULT_SIM_CONFIG
from .proc_launcher import ensure_valid_stdio


def is_compiled_app() -> bool:
    """Detect frozen/compiled Windows bundle (both PyInstaller `sys.frozen` and Nuitka `--standalone`)."""
    if getattr(sys, "frozen", False) or ("__compiled__" in globals()) or ("NUITKA_ONEFILE_PARENT" in os.environ):
        return True
    exe_stem = Path(sys.executable).stem.lower()
    return exe_stem == "kaioscale"


def get_app_root() -> Path:
    """Return read-only application bundle directory (works in Python & Nuitka standalone exe)."""
    if is_compiled_app():
        return Path(sys.executable).resolve().parent
    # D:\KaioScale\src\core\config.py -> D:\KaioScale
    return Path(__file__).resolve().parents[2]


def _is_writable_dir(p: Path) -> bool:
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def _local_appdata_kaioscale() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "KaioScale"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _is_install_directory(app_root: Path) -> bool:
    if is_compiled_app():
        return True
    low = str(app_root).replace("/", "\\").rstrip("\\").lower()
    if "\\appdata\\local\\programs\\" in (low + "\\") or low.endswith("\\appdata\\local\\programs"):
        return True
    prog_files = [
        os.environ.get("ProgramFiles", r"C:\Program Files").replace("/", "\\").rstrip("\\").lower(),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)").replace("/", "\\").rstrip("\\").lower(),
        os.environ.get("ProgramW6432", r"C:\Program Files").replace("/", "\\").rstrip("\\").lower(),
    ]
    return any((low == pf or low.startswith(pf + "\\")) for pf in prog_files if pf)


def get_data_root() -> Path:
    r"""
    Return writable user directory for logs, CFD runs, cache, settings, and presets.
    NEVER returns an installation directory (neither Program Files nor %LOCALAPPDATA%\Programs\KaioScale).
    """
    env_dir = os.environ.get("KAIOSCALE_DATA_DIR")
    if env_dir:
        p = Path(env_dir)
        if _is_writable_dir(p):
            return p

    app_root = get_app_root()
    if _is_install_directory(app_root):
        return _local_appdata_kaioscale()

    if _is_writable_dir(app_root / "logs"):
        return app_root

    return _local_appdata_kaioscale()


def get_assets_dir() -> Path:
    return get_app_root() / "assets"


def get_examples_dir() -> Path:
    return get_assets_dir() / "examples"


def get_logs_dir() -> Path:
    d = get_data_root() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_cache_dir() -> Path:
    d = get_data_root() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_runs_dir() -> Path:
    r"""
    Return dedicated user directory for OpenFOAM cases, meshes, and run logs:
    `%LOCALAPPDATA%\KaioScale\runs` (or `<KAIOSCALE_DATA_DIR>\runs` when overridden in tests).
    NEVER inside the installation folder or repository tree.
    """
    env_dir = os.environ.get("KAIOSCALE_DATA_DIR")
    base = Path(env_dir) if (env_dir and _is_writable_dir(Path(env_dir))) else _local_appdata_kaioscale()
    d = base / "runs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_cfd_work_dir() -> Path:
    return get_runs_dir()


def cleanup_old_runs(max_keep: int = 12) -> int:
    """
    Remove oldest completed/stale CFD run directories in `%LOCALAPPDATA%\\KaioScale\\runs`,
    preserving `_self_check_mini` and any paused case waiting to resume.
    """
    runs = get_runs_dir()
    candidates: list[tuple[float, Path]] = []
    for child in runs.iterdir():
        if not child.is_dir() or child.name.startswith("_"):
            continue
        cd = child / "system" / "controlDict"
        if cd.exists():
            try:
                txt = cd.read_text(encoding="utf-8", errors="ignore")
                if "writeNow" in txt:
                    continue
            except Exception:
                pass
        try:
            candidates.append((child.stat().st_mtime, child))
        except Exception:
            pass
    candidates.sort(key=lambda t: t[0], reverse=True)
    removed = 0
    for _, old_dir in candidates[max(1, int(max_keep)):]:
        try:
            shutil.rmtree(old_dir, ignore_errors=True)
            removed += 1
        except Exception:
            pass
    return removed


def get_presets_dir() -> Path:
    d = get_data_root() / "presets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_exports_dir() -> Path:
    d = get_data_root() / "exports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_updates_dir() -> Path:
    d = get_data_root() / "updates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_telemetry_dir() -> Path:
    """Isolated writable directory for the independent Telemetry module (SQLite DB, NPZ, originals)."""
    d = get_data_root() / "telemetry"
    d.mkdir(parents=True, exist_ok=True)
    return d


def detect_physical_cpu_cores() -> int:
    """
    Detect true physical CPU cores (excluding SMT/HyperThreading logical siblings).
    Critical for OpenFOAM MPI performance: 1 MPI rank per physical core avoids FPU/L2
    thrashing and halves collective MPI_Allreduce barrier latency.
    """
    logical = max(1, os.cpu_count() or 2)
    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            k32.GetLogicalProcessorInformationEx.argtypes = [
                ctypes.c_int,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_ulong),
            ]
            k32.GetLogicalProcessorInformationEx.restype = ctypes.c_int
            buf_len = ctypes.c_ulong(0)
            k32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(buf_len))
            if buf_len.value > 0:
                buf = ctypes.create_string_buffer(buf_len.value)
                if k32.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(buf_len)):
                    raw = buf.raw
                    off = 0
                    phys = 0
                    while off + 8 <= buf_len.value:
                        rel, sz = struct.unpack_from("<II", raw, off)
                        if sz < 8:
                            break
                        if rel == 0:
                            phys += 1
                        off += sz
                    if 1 <= phys <= logical:
                        return phys
        except Exception:
            pass
    elif sys.platform == "darwin":
        try:
            libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
            libc.sysctlbyname.argtypes = [
                ctypes.c_char_p,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_size_t),
                ctypes.c_void_p,
                ctypes.c_size_t,
            ]
            libc.sysctlbyname.restype = ctypes.c_int
            val = ctypes.c_int(0)
            sz = ctypes.c_size_t(ctypes.sizeof(val))
            if libc.sysctlbyname(b"hw.physicalcpu", ctypes.byref(val), ctypes.byref(sz), None, 0) == 0 and val.value >= 1:
                return int(val.value)
        except Exception:
            pass
    else:
        try:
            seen = set()
            base = Path("/sys/devices/system/cpu")
            for p in base.glob("cpu[0-9]*/topology"):
                cid = (p / "core_id").read_text(encoding="utf-8").strip()
                pid = (p / "physical_package_id").read_text(encoding="utf-8").strip()
                seen.add((pid, cid))
            if seen:
                return len(seen)
        except Exception:
            pass
    return max(1, logical // 2) if logical >= 4 else logical


def detect_default_mpi_cores() -> int:
    """
    Return optimal MPI rank count for ~120k–420k cell OpenFOAM meshes:
      - 1 rank per physical core when SMT siblings exist (leaves SMT headroom for UI/OS
        while avoiding FPU/cache thrashing and MPI_Allreduce contention)
      - N_phys - 1 when no SMT exists (e.g. Apple Silicon) so 1 core stays free for OS/UI
      - Soft cap at 12 ranks so ~205k cell meshes keep >= ~17k cells/rank
    """
    logical = max(1, os.cpu_count() or 2)
    phys = detect_physical_cpu_cores()
    if logical > phys:
        return max(1, min(phys, 12))
    return max(1, min(phys - 1, 12))


def setup_logging(level=logging.INFO) -> logging.Logger:
    ensure_valid_stdio()
    logger = logging.getLogger("KaioScale")
    if logger.handlers:
        return logger
    logger.setLevel(level)
    log_file = get_logs_dir() / "kaioscale.log"
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    fh = RotatingFileHandler(str(log_file), maxBytes=2_000_000, backupCount=4, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    if sys.stdout is not None and hasattr(sys.stdout, "write"):
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        logger.addHandler(sh)
    return logger


def save_preset_json(path: str, sim_config: dict, matrix: list | None = None) -> None:
    payload = {
        "schema": "kaioscale_preset_v1",
        "sim_config": sim_config,
        "cfd_matrix": matrix,
    }
    Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def load_preset_json(path: str) -> tuple[dict, list | None]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    cfg = dict(DEFAULT_SIM_CONFIG)
    cfg.update(raw.get("sim_config", {}))
    matrix = raw.get("cfd_matrix")
    return cfg, matrix
