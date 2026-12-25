"""
Application paths, writable workspace resolution, rotating file logging,
CPU core detection (N-1), and JSON preset persistence.
"""
import os
import sys
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .constants import DEFAULT_SIM_CONFIG


def get_app_root() -> Path:
    """Return read-only application bundle directory (works in Python & Nuitka frozen exe)."""
    if getattr(sys, "frozen", False):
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


def get_data_root() -> Path:
    r"""
    Return writable directory for logs, CFD runs, cache, settings, and presets.
    Uses ENV override -> D:\KaioScale (dev) -> %LOCALAPPDATA%\KaioScale (Program Files).
    """
    env_dir = os.environ.get("KAIOSCALE_DATA_DIR")
    if env_dir:
        p = Path(env_dir)
        if _is_writable_dir(p):
            return p

    app_root = get_app_root()
    # If running in Program Files, never try to write into Program Files
    prog_files = [
        os.environ.get("ProgramFiles", r"C:\Program Files").lower(),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)").lower(),
    ]
    in_pf = any(str(app_root).lower().startswith(pf) for pf in prog_files if pf)
    if not in_pf and _is_writable_dir(app_root / "logs"):
        return app_root

    local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "KaioScale"
    local_app.mkdir(parents=True, exist_ok=True)
    return local_app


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


def get_cfd_work_dir() -> Path:
    d = get_data_root() / "cfd_cases"
    d.mkdir(parents=True, exist_ok=True)
    return d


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
    logger = logging.getLogger("KaioScale")
    if logger.handlers:
        return logger
    logger.setLevel(level)
    log_file = get_logs_dir() / "kaioscale.log"
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    fh = RotatingFileHandler(str(log_file), maxBytes=2_000_000, backupCount=4, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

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
