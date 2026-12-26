"""
Application paths, writable workspace resolution, rotating file logging,
CPU core detection (N-1), and JSON preset persistence.
"""
import os
import shutil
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


def detect_default_mpi_cores() -> int:
    """Detect available logical/CPU cores and return N - 1 (minimum 1)."""
    cnt = os.cpu_count() or 2
    return max(1, cnt - 1)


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
