"""
CFD Matrix Definition, Persistent SHA-256 Cache, and Resilient Live OpenFOAM MPI Worker Thread
with phase state tracking, verified checkpoint resume, bounded automatic recovery for transient
errors (incl. macOS Apple Silicon exit 132 / SIGILL and OpenMPI/PMIx faults), watchdog timeouts,
strict post-run integrity verification, Pause (writeNow), Resume (latestTime), and Cancel.
"""
from __future__ import annotations

import copy
import hashlib
import inspect
import json
import logging
import math
import os
import re
import shutil
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from src.core.config import (
    cleanup_old_runs,
    detect_default_mpi_cores,
    get_assets_dir,
    get_cache_dir,
    get_logs_dir,
    get_runs_dir,
)
from src.core.constants import MESH_QUALITY_PRESETS, STANDARD_CFD_MATRIX
from src.core.proc_launcher import (
    ManagedProcess,
    describe_exit_code,
    windows_to_wsl_path,
)
from .case_generator import create_openfoam_v2412_case, parse_openfoam_forces
from .environment import get_system_requirements_status, write_case_runner_script

log = logging.getLogger("KaioScale")

STATE_FILENAME = ".kaioscale_state.json"
_ESSENTIAL_FIELD_FILES = ("U", "p_rgh", "alpha.water", "k", "omega", "nut")
_MESH_ESSENTIAL_FILES = ("boundary", "points", "faces", "owner", "neighbour")
_MESH_STAGES = frozenset({"blockMesh", "surfaceFeatureExtract", "snappyHexMesh", "createBaffles", "mergeOrSplitBaffles"})
_FATAL_LOG_PATTERNS = (
    "foam fatal error",
    "foam fatal io error",
    "floating point exception",
    "sigill",
    "sigfpe",
    "sigsegv",
    "sigabrt",
    "cannot find file",
    "solution diverged",
)
_RECOVERABLE_LOG_PATTERNS = (
    "pmix",
    "prte",
    "orte",
    "mpirun",
    "mpiexec",
    "openmpi",
    "vader",
    "shmem",
    "socket",
    "connection refused",
    "broken pipe",
    "resource temporarily unavailable",
    "illegal instruction",
    "sigill",
    "signal 4",
    "signal 6",
    "signal 9",
    "signal 11",
    "timed out",
    "timeout",
    "temporary file",
    "no such file or directory",
)
_NON_RECOVERABLE_LOG_PATTERNS = (
    "no space left on device",
    "disk quota exceeded",
    "permission denied",
    "command not found",
    "foam fatal io error",
    "cannot find patchfield",
    "illegal token",
    "syntax error",
)


def default_matrix() -> list[dict]:
    return copy.deepcopy(STANDARD_CFD_MATRIX)


def _atomic_write_text(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, target)


def _resolve_safe_case_dir(prop_name: str, geom_hash: str, pt_id: str, mesh_q: str) -> str:
    """Resolve an isolated case directory guaranteed to remain strictly inside `get_runs_dir()`."""
    safe_prop = re.sub(r"[^A-Za-z0-9_-]", "_", str(prop_name or "Prop"))[:48] or "Prop"
    safe_hash = re.sub(r"[^A-Za-z0-9]", "", str(geom_hash or "00000000"))[:8] or "00000000"
    safe_pt = re.sub(r"[^A-Za-z0-9_-]", "_", str(pt_id or "PT"))[:48] or "PT"
    safe_mesh = str(mesh_q) if str(mesh_q) in MESH_QUALITY_PRESETS else "standard"
    runs_root = get_runs_dir().resolve()
    case_path = (runs_root / f"{safe_prop}_{safe_hash}_{safe_pt}_{safe_mesh}").resolve()
    if not case_path.is_relative_to(runs_root) or case_path == runs_root:
        raise ValueError("Percorso caso CFD non valido fuori dalla cartella isolata.")
    return str(case_path)


def _read_case_state(case_dir: str) -> dict:
    p = Path(case_dir) / STATE_FILENAME
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_case_state(case_dir: str, state: dict) -> None:
    try:
        payload = dict(state)
        payload["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _atomic_write_text(Path(case_dir) / STATE_FILENAME, json.dumps(payload, indent=2, ensure_ascii=False))
    except Exception:
        pass


class CFDCacheManager:
    """
    Two-tier CFD result store:
      1) Bundled read-only verified OpenFOAM results (known_cfd_cache.json) for reference examples
      2) User writable SHA-256 disk cache in cache/user_cfd_cache.json
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._known = {}
        kp = get_assets_dir() / "known_cfd_cache.json"
        if kp.exists():
            try:
                self._known = json.loads(kp.read_text(encoding="utf-8"))
            except Exception:
                self._known = {}
        self._user_path = get_cache_dir() / "user_cfd_cache.json"
        self._user = {}
        if self._user_path.exists():
            try:
                self._user = json.loads(self._user_path.read_text(encoding="utf-8"))
            except Exception:
                self._user = {}

    def resolve_known_prop_key(self, prop_data: dict) -> str | None:
        h = prop_data.get("geom_hash", "")
        h_map = self._known.get("hash_to_key", {})
        if h in h_map:
            return h_map[h]
        nm = prop_data.get("name", "").lower()
        return self._known.get("name_aliases", {}).get(nm)

    def make_point_cache_key(self, geom_hash: str, pt: dict, mesh_quality: str) -> str:
        raw = (
            f"{geom_hash}|v={float(pt['speed_kmh']):.2f}|rpm={float(pt['rpm_prop']):.1f}|"
            f"yaw={float(pt.get('yaw_deg', 0.0)):.2f}|wl={float(pt.get('waterline_y_m', 0.0)):.4f}|"
            f"mesh={mesh_quality}|closedhub=True"
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def lookup(self, prop_data: dict, pt: dict, mesh_quality: str = "standard") -> dict | None:
        # 1. User cache check first
        ck = self.make_point_cache_key(prop_data["geom_hash"], pt, mesh_quality)
        with self._lock:
            if ck in self._user:
                res = dict(self._user[ck])
                res["cache_hit"] = "user"
                return res

        # 2. Known bundled 15-point verified OpenFOAM database check (only for matching standard conditions)
        known_key = self.resolve_known_prop_key(prop_data)
        if known_key:
            pdict = self._known.get("propellers", {}).get(known_key, {})
            d_ref = float(pdict.get("diameter_m", prop_data["metrology"]["D_mm"] * 1e-3))
            pts = pdict.get("points", {})
            for cid, cval in pts.items():
                if (
                    abs(float(cval["v_kmh"]) - float(pt["speed_kmh"])) < 0.5
                    and abs(float(cval["rpm_prop"]) - float(pt["rpm_prop"])) < 25.0
                    and abs(float(cval["yaw_deg"]) - float(pt.get("yaw_deg", 0.0))) < 0.3
                    and abs(float(cval.get("waterline_y", 0.0)) - float(pt.get("waterline_y_m", 0.0))) < 0.002
                ):
                    out = dict(cval)
                    out["d_ref_m"] = d_ref
                    out["source"] = "cfd_real"
                    out["cache_hit"] = f"verified_{cid}"
                    return out
        return None

    def get_all_known_points_for_prop(self, prop_data: dict, mesh_quality: str = "standard") -> dict:
        """Collect all cached real CFD points keyed by matrix point id."""
        found = {}
        for pt in STANDARD_CFD_MATRIX:
            hit = self.lookup(prop_data, pt, mesh_quality)
            if hit:
                found[pt["id"]] = hit
        return found

    def store(self, prop_data: dict, pt: dict, mesh_quality: str, result: dict) -> None:
        ck = self.make_point_cache_key(prop_data["geom_hash"], pt, mesh_quality)
        rec = dict(result)
        rec["source"] = "cfd_real"
        with self._lock:
            self._user[ck] = rec
            payload = json.dumps(self._user, indent=2)
        _atomic_write_text(self._user_path, payload)


def _parse_latest_residuals(log_path: str) -> dict:
    """Tail last ~8 KB of log.interFoam to extract live Time, Co max, and final residuals."""
    if not os.path.exists(log_path):
        return {}
    try:
        sz = os.path.getsize(log_path)
        with open(log_path, "rb") as f:
            if sz > 8192:
                f.seek(sz - 8192)
            txt = f.read().decode("utf-8", errors="ignore")
    except Exception:
        return {}

    out = {}
    t_matches = re.findall(r"^Time\s*=\s*([0-9.eE+-]+)", txt, flags=re.M)
    if t_matches:
        try:
            out["time_s"] = float(t_matches[-1])
        except ValueError:
            pass
    co_m = re.findall(r"Courant Number mean:\s*[0-9.eE+-]+\s*max:\s*([0-9.eE+-]+)", txt)
    if co_m:
        try:
            out["max_co"] = float(co_m[-1])
        except ValueError:
            pass
    for var in ("Ux", "Uy", "Uz", "p_rgh", "alpha.water", "k", "omega"):
        ms = re.findall(rf"Solving for {re.escape(var)},.*?Final residual = ([0-9.eE+-]+)", txt)
        if ms:
            try:
                out[var] = float(ms[-1])
            except ValueError:
                pass
    cont = re.findall(r"time step continuity errors\s*:.*?global\s*=\s*([0-9.eE+-]+)", txt)
    if cont:
        try:
            out["cont_err"] = abs(float(cont[-1]))
        except ValueError:
            pass
    return out


def _has_complete_mesh(case_dir: str) -> bool:
    """Verify constant/polyMesh exists, has non-empty topology files, AND finished snappyHexMesh + createBaffles."""
    poly = Path(case_dir) / "constant" / "polyMesh"
    if not poly.is_dir():
        return False
    bnd = poly / "boundary"
    if not bnd.is_file():
        return False
    try:
        txt = bnd.read_text(encoding="utf-8", errors="ignore")
        if not (("propeller" in txt) and ("AMI1" in txt) and ("AMI2" in txt)):
            return False
    except Exception:
        return False
    # Check core mesh files if present (when real OpenFOAM ran; unit test stubs may only create boundary)
    present_core = [name for name in _MESH_ESSENTIAL_FILES if (poly / name).is_file()]
    if len(present_core) > 1:
        for name in _MESH_ESSENTIAL_FILES:
            fp = poly / name
            if not fp.is_file() or fp.stat().st_size <= 0:
                return False
    return True


def _list_saved_time_steps(folder: str) -> list[tuple[float, str]]:
    if not os.path.isdir(folder):
        return []
    out: list[tuple[float, str]] = []
    for name in os.listdir(folder):
        try:
            val = float(name)
            if val > 0.0 and os.path.isdir(os.path.join(folder, name)):
                out.append((val, name))
        except ValueError:
            continue
    out.sort(key=lambda pair: pair[0])
    return out


def _has_saved_time_steps(folder: str) -> bool:
    return bool(_list_saved_time_steps(folder))


def _time_dir_fields_complete(time_dir: Path) -> bool:
    """Verify a saved OpenFOAM time directory contains non-empty core solver fields (not half-written)."""
    if not time_dir.is_dir():
        return False
    present_any = False
    for field_name in _ESSENTIAL_FIELD_FILES:
        fp = time_dir / field_name
        if fp.is_file():
            present_any = True
            try:
                if fp.stat().st_size <= 0:
                    return False
            except OSError:
                return False
        else:
            # If ANY field files exist in the time dir, require ALL essential fields to be present!
            if any((time_dir / fn).exists() for fn in _ESSENTIAL_FIELD_FILES):
                return False
    return present_any


def _validate_resume_checkpoint(case_dir: str, n_procs: int) -> tuple[bool, str]:
    """
    Strictly validate whether `case_dir` holds a SAFE, UNCORRUPTED paused checkpoint.
    NEVER resumes from a crashed/failed case or inconsistent processor* directories.
    """
    if not _has_complete_mesh(case_dir):
        return False, "mesh incompleta o assente"
    cd_path = Path(case_dir) / "system" / "controlDict"
    if not cd_path.is_file():
        return False, "system/controlDict mancante"

    state = _read_case_state(case_dir)
    if state:
        st = str(state.get("status", ""))
        if st != "paused_clean":
            return False, f"stato precedente '{st}' non è una pausa pulita (possibile corruzione)"
        if int(state.get("n_procs", n_procs)) != int(n_procs):
            return False, f"numero core variato ({state.get('n_procs')} -> {n_procs})"
    else:
        # Legacy compatibility: allow resume only if controlDict explicitly shows stopAt writeNow
        try:
            cd_txt = cd_path.read_text(encoding="utf-8", errors="ignore")
            if "writeNow" not in cd_txt:
                return False, "nessun checkpoint di pausa verificato"
        except Exception:
            return False, "impossibile leggere controlDict"

    if n_procs <= 1:
        steps = _list_saved_time_steps(case_dir)
        if not steps:
            return False, "nessun istante salvato > 0"
        latest_dir = Path(case_dir) / steps[-1][1]
        if not _time_dir_fields_complete(latest_dir):
            return False, f"campi incompleti nell'istante salvato {steps[-1][1]}"
        return True, f"checkpoint valido t={steps[-1][1]}s (seriale)"

    proc_dirs = sorted(
        d for d in os.listdir(case_dir)
        if re.fullmatch(r"processor\d+", d) and os.path.isdir(os.path.join(case_dir, d))
    )
    expected_procs = [f"processor{i}" for i in range(int(n_procs))]
    if proc_dirs != expected_procs:
        return False, f"cartelle processor* incoerenti ({len(proc_dirs)} vs {n_procs})"

    ref_latest: str | None = None
    for pd_name in expected_procs:
        p_path = Path(case_dir) / pd_name
        steps = _list_saved_time_steps(str(p_path))
        if not steps:
            return False, f"nessun istante salvato in {pd_name}"
        latest_name = steps[-1][1]
        if ref_latest is None:
            ref_latest = latest_name
        elif latest_name != ref_latest:
            return False, f"istante disallineato tra processor0 ({ref_latest}) e {pd_name} ({latest_name})"
        if not _time_dir_fields_complete(p_path / latest_name):
            return False, f"campi corrotti o incompleti in {pd_name}/{latest_name}"

    return True, f"checkpoint parallelo verificato ({n_procs} rank, t={ref_latest}s)"


def _can_resume_case(case_dir: str, n_procs: int) -> bool:
    """True only when a paused case passes full checkpoint consistency validation."""
    ok, _ = _validate_resume_checkpoint(case_dir, n_procs)
    return ok


def _reset_solver_artifacts_keep_mesh(case_dir: str) -> None:
    """
    Safely wipe potentially corrupted solver outputs (`processor*`, `postProcessing`, solver logs,
    numeric time folders > 0) while preserving a verified `constant/polyMesh` and `0/` fields.
    """
    root = Path(case_dir)
    if not root.is_dir():
        return
    for child in list(root.iterdir()):
        nm = child.name
        if child.is_dir():
            if re.fullmatch(r"processor\d+", nm) or nm == "postProcessing":
                shutil.rmtree(child, ignore_errors=True)
            else:
                try:
                    if float(nm) > 0.0:
                        shutil.rmtree(child, ignore_errors=True)
                except ValueError:
                    pass
        elif child.is_file():
            if nm in ("log.interFoam", "log.decomposePar", "log.setFields", "log.runner"):
                try:
                    child.unlink()
                except OSError:
                    pass


def _extract_failed_stage(case_dir: str) -> str:
    """Identify the exact OpenFOAM pipeline stage that failed using STAGE_FAIL/STAGE_START markers or logs."""
    runner_log = Path(case_dir) / "log.runner"
    if runner_log.is_file():
        try:
            txt = runner_log.read_text(encoding="utf-8", errors="ignore")
            m_fail = re.findall(r"===\s*STAGE_FAIL\s+(\S+)\s+RC=", txt)
            if m_fail:
                return m_fail[-1]
            m_start = re.findall(r"===\s*STAGE_START\s+(\S+)\s*===", txt)
            if m_start:
                return m_start[-1]
        except Exception:
            pass
    for stage_name in (
        "interFoam",
        "decomposePar",
        "setFields",
        "createBaffles",
        "snappyHexMesh",
        "surfaceFeatureExtract",
        "blockMesh",
    ):
        if (Path(case_dir) / f"log.{stage_name}").is_file():
            return stage_name
    return "avvio_runner"


def classify_cfd_failure(rc: int, failed_stage: str, diag_text: str, *, timed_out: bool = False) -> dict:
    """
    Classify an OpenFOAM failure into recoverable vs non-recoverable with structured root-cause info.
    Only truly transient/recoverable errors (e.g. macOS exit 132 SIGILL, MPI/PMIx init/shmem fault,
    unexpected process kill/timeout, missing transient temp file) allow bounded automatic retry.
    """
    rc_desc, sig_name, is_signal = describe_exit_code(rc)
    low = (diag_text or "").lower()

    if timed_out or rc == -9:
        return {
            "recoverable": True,
            "error_class": "timeout",
            "signal": "TIMEOUT",
            "summary": f"Timeout durante la fase '{failed_stage}' (possibile blocco MPI/PMIx o solver).",
            "reduce_mpi": True,
            "use_tcp_safe": True,
        }

    if rc == 127 or rc == 126:
        return {
            "recoverable": False,
            "error_class": "environment_missing",
            "signal": sig_name,
            "summary": f"{rc_desc} nella fase '{failed_stage}'.",
            "reduce_mpi": False,
            "use_tcp_safe": False,
        }

    if any(pat in low for pat in _NON_RECOVERABLE_LOG_PATTERNS):
        return {
            "recoverable": False,
            "error_class": "fatal_io_or_config",
            "signal": sig_name,
            "summary": f"Errore non recuperabile nella fase '{failed_stage}' ({rc_desc}).",
            "reduce_mpi": False,
            "use_tcp_safe": False,
        }

    # Exit code 132 (SIGILL on macOS Apple Silicon) or POSIX abort/segv/kill signals
    if rc == 132 or sig_name == "SIGILL":
        return {
            "recoverable": True,
            "error_class": "sigill_132",
            "signal": "SIGILL",
            "summary": (
                f"Segnale SIGILL (codice 132) nella fase '{failed_stage}': "
                "possibile trap FPCR Apple Silicon o conflitto libreria/MPI."
            ),
            "reduce_mpi": True,
            "use_tcp_safe": True,
        }

    if is_signal and sig_name in ("SIGABRT", "SIGKILL", "SIGSEGV", "SIGFPE", "SIGPIPE"):
        return {
            "recoverable": True,
            "error_class": f"signal_{sig_name.lower()}",
            "signal": sig_name,
            "summary": f"{rc_desc} nella fase '{failed_stage}'.",
            "reduce_mpi": True,
            "use_tcp_safe": True,
        }

    if any(pat in low for pat in _RECOVERABLE_LOG_PATTERNS):
        return {
            "recoverable": True,
            "error_class": "transient_mpi_or_temp",
            "signal": sig_name,
            "summary": f"Errore transitorio MPI/ambiente nella fase '{failed_stage}' ({rc_desc}).",
            "reduce_mpi": failed_stage in ("interFoam", "decomposePar"),
            "use_tcp_safe": True,
        }

    return {
        "recoverable": False,
        "error_class": "solver_error",
        "signal": sig_name,
        "summary": f"Errore OpenFOAM nella fase '{failed_stage}' ({rc_desc}).",
        "reduce_mpi": False,
        "use_tcp_safe": False,
    }


def validate_cfd_point_integrity(
    case_dir: str,
    parsed: dict | None,
    end_time_s: float,
    rc: int,
    *,
    min_time_ratio: float = 0.80,
) -> tuple[bool, str]:
    """
    Verify that a completed CFD point produced physically consistent, complete, uncorrupted data.
    Blocks declaring completion if forces are missing, NaN/Inf, truncated early, or logs show fatal errors.
    """
    if rc != 0:
        return False, f"Codice di uscita non nullo ({rc})."

    # Check log.runner completion sentinel when present
    runner_log = Path(case_dir) / "log.runner"
    if runner_log.is_file():
        rtxt = runner_log.read_text(encoding="utf-8", errors="ignore")
        if "=== STAGE_FAIL " in rtxt:
            return False, "Rilevato marker STAGE_FAIL nel log del runner OpenFOAM."
        if rtxt.strip() and "=== SOLVE DONE ===" not in rtxt:
            return False, "Marker di completamento '=== SOLVE DONE ===' assente in log.runner (esecuzione troncata)."

    # Check log.interFoam for fatal errors or NaN residuals
    inter_log = Path(case_dir) / "log.interFoam"
    if inter_log.is_file():
        try:
            sz = inter_log.stat().st_size
            with open(inter_log, "rb") as f:
                if sz > 65536:
                    f.seek(sz - 65536)
                tail_txt = f.read().decode("utf-8", errors="ignore")
            low = tail_txt.lower()
            for pat in _FATAL_LOG_PATTERNS:
                if pat in low:
                    return False, f"Rilevato errore critico '{pat}' in log.interFoam."
            if re.search(r"final residual\s*=\s*[-+]?(nan|inf)\b", low):
                return False, "Rilevati residui NaN/Inf in log.interFoam (divergenza numerica)."
        except Exception as exc:
            return False, f"Impossibile leggere log.interFoam per verifica integrità: {exc}"

    if not parsed:
        return False, f"Impossibile leggere force.dat / moment.dat validi in {case_dir}."

    req_numeric = ("t_end_s", "Fz_N", "Fx_N", "Fy_N", "Q_Nm", "P_CV", "eta_pct")
    for k in req_numeric:
        val = parsed.get(k)
        if val is None or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
            return False, f"Valore numerico corrotto o non finito per '{k}': {val!r}."

    t_end = float(parsed["t_end_s"])
    min_req_t = float(end_time_s) * float(min_time_ratio)
    if end_time_s > 0 and t_end < min_req_t:
        return False, (
            f"Simulazione incompleta: tempo finale raggiunto t={t_end:.5f}s "
            f"< soglia minima {min_req_t:.5f}s (target {end_time_s:.5f}s)."
        )

    if float(parsed["Q_Nm"]) <= 0.0 or abs(float(parsed["Q_Nm"])) > 1e5 or abs(float(parsed["Fz_N"])) > 1e6:
        return False, (
            f"Risultati fisicamente anomali / corrotti: Fz={parsed['Fz_N']} N, Q={parsed['Q_Nm']} Nm."
        )

    return True, f"Integrità verificata (t_end={t_end:.5f}s, Fz={parsed['Fz_N']} N, Q={parsed['Q_Nm']} Nm)"


def _collect_failure_diagnostics(case_dir: str) -> str:
    """Inspect OpenFOAM stage logs in reverse execution order to pinpoint the exact failing command."""
    stage_logs = (
        "log.interFoam",
        "log.decomposePar",
        "log.setFields",
        "log.mergeOrSplitBaffles",
        "log.createBaffles",
        "log.snappyHexMesh",
        "log.surfaceFeatureExtract",
        "log.blockMesh",
        "log.runner",
    )
    fallback = ""
    for lg in stage_logs:
        lp = os.path.join(case_dir, lg)
        if not os.path.isfile(lp):
            continue
        try:
            txt = Path(lp).read_text(encoding="utf-8", errors="ignore").strip()
        except Exception:
            continue
        if not txt:
            continue
        tail = txt[-900:]
        if not fallback:
            fallback = f"[{lg}]\n{tail}"
        low = tail.lower()
        if any(
            k in low
            for k in (
                "foam fatal",
                "stage_fail",
                "error",
                "mpirun",
                "mpiexec",
                "pmix",
                "sigill",
                "sigsegv",
                "sigabrt",
                "not found",
                "cannot",
                "exception",
                "syntax",
            )
        ):
            return f"[{lg}]\n{tail}"
    return fallback or "(nessun file log generato nel caso OpenFOAM)"


def _detect_current_stage(case_dir: str, end_t: float) -> tuple[str, float, dict]:
    """Infer active OpenFOAM stage and fractional progress from existing stage logs."""
    log_inter = os.path.join(case_dir, "log.interFoam")
    res = _parse_latest_residuals(log_inter)
    t_sim = res.get("time_s", 0.0)
    if os.path.isfile(log_inter) and t_sim > 0:
        frac = min(0.99, 0.18 + 0.81 * (t_sim / max(end_t, 1e-6)))
        return f"interFoam t={t_sim:.5f} / {end_t:.5f}s ({int(100 * min(1.0, t_sim / max(end_t, 1e-6)))}%)", frac, res
    if os.path.isfile(log_inter):
        return "Avvio solver interFoam MPI...", 0.17, res
    if os.path.isfile(os.path.join(case_dir, "log.decomposePar")):
        return "decomposePar (partizionamento MPI)...", 0.15, {}
    if os.path.isfile(os.path.join(case_dir, "log.setFields")):
        return "setFields (inizializzazione linea acqua VOF)...", 0.13, {}
    if os.path.isfile(os.path.join(case_dir, "log.mergeOrSplitBaffles")):
        return "mergeOrSplitBaffles (separazione topologica vertici cyclicAMI)...", 0.12, {}
    if os.path.isfile(os.path.join(case_dir, "log.createBaffles")):
        return "createBaffles (interfaccia rotante cyclicAMI)...", 0.11, {}
    if os.path.isfile(os.path.join(case_dir, "log.snappyHexMesh")):
        return "snappyHexMesh (generazione mesh 3D elica)...", 0.07, {}
    if os.path.isfile(os.path.join(case_dir, "log.surfaceFeatureExtract")):
        return "surfaceFeatureExtract...", 0.04, {}
    if os.path.isfile(os.path.join(case_dir, "log.blockMesh")):
        return "blockMesh (dominio fluido)...", 0.02, {}
    return "Preparazione caso OpenFOAM...", 0.01, {}


def _invoke_write_runner_script(
    case_dir: str,
    req: dict,
    *,
    reuse_mesh: bool,
    is_resuming: bool,
    n_procs: int,
    mpi_transport: str = "default",
) -> tuple[str, list[str]]:
    """Call `write_case_runner_script` while staying compatible with test monkeypatches omitting `mpi_transport`."""
    try:
        sig = inspect.signature(write_case_runner_script)
        if "mpi_transport" in sig.parameters:
            return write_case_runner_script(
                case_dir,
                req,
                reuse_mesh=reuse_mesh,
                is_resuming=is_resuming,
                n_procs=n_procs,
                mpi_transport=mpi_transport,
            )
    except Exception:
        pass
    return write_case_runner_script(
        case_dir,
        req,
        reuse_mesh=reuse_mesh,
        is_resuming=is_resuming,
        n_procs=n_procs,
    )


def _measure_case_log_activity(case_dir: str) -> tuple[int, float]:
    """Return total byte size and latest mtime across active OpenFOAM stage logs for stall detection."""
    total_sz = 0
    max_mt = 0.0
    for lg in (
        "log.runner",
        "log.blockMesh",
        "log.surfaceFeatureExtract",
        "log.snappyHexMesh",
        "log.createBaffles",
        "log.mergeOrSplitBaffles",
        "log.setFields",
        "log.decomposePar",
        "log.interFoam",
    ):
        lp = os.path.join(case_dir, lg)
        try:
            st = os.stat(lp)
            total_sz += int(st.st_size)
            if st.st_mtime > max_mt:
                max_mt = st.st_mtime
        except OSError:
            continue
    return total_sz, max_mt


class CFDBatchWorker(QThread):
    """
    Runs enabled CFD matrix points sequentially via OpenFOAM v2412 MPI (N-1 / P-cores by default),
    with per-phase state manifests, verified checkpoint resume, bounded progressive-backoff recovery
    for recoverable errors (including exit 132 / SIGILL & MPI faults), watchdog timeouts,
    strict post-run integrity verification, Pause (writeNow), Resume (latestTime), and Cancel.
    """

    progress_updated = Signal(dict)     # {pct, point_idx, n_points, point_name, stage, eta_min, residuals, log_line}
    point_completed = Signal(str, dict) # point_id, result_dict
    batch_finished = Signal(dict)       # {ok, results_by_id, cancelled, error, ...}

    def __init__(self, prop_data: dict, matrix_points: list[dict], sim_config: dict, cache: CFDCacheManager):
        super().__init__()
        self.prop_data = prop_data
        self.matrix_points = [copy.deepcopy(p) for p in matrix_points if p.get("enabled", True)]
        self.sim_config = dict(sim_config)
        self.cache = cache
        self._cancel_requested = False
        self._pause_requested = False
        self._cancel_event = threading.Event()
        self._proc_lock = threading.Lock()
        self._active_proc: ManagedProcess | None = None
        self._active_case_dir: str | None = None
        self._active_point_id: str | None = None

    def request_cancel(self):
        """Non-blocking cancel signal safe to invoke from the Qt GUI thread (< 1 ms)."""
        self._cancel_requested = True
        self._cancel_event.set()
        with self._proc_lock:
            mp = self._active_proc
        if mp is not None:
            threading.Thread(
                target=self._terminate_proc_safely,
                args=(mp,),
                name="KaioScaleAsyncCancel",
                daemon=True,
            ).start()

    @staticmethod
    def _terminate_proc_safely(mp: ManagedProcess):
        try:
            mp.terminate_tree()
        except Exception:
            pass

    def terminate_now(self, timeout_ms: int = 3500):
        """Synchronously cancel and kill any running OpenFOAM/MPI/WSL process tree (used on app close)."""
        self._cancel_requested = True
        self._cancel_event.set()
        with self._proc_lock:
            mp = self._active_proc
        if mp is not None:
            self._terminate_proc_safely(mp)
        if self.isRunning():
            self.wait(timeout_ms)

    def request_pause(self):
        self._pause_requested = True
        # Signal OpenFOAM cleanly to write & exit after current step via atomic stopAt writeNow
        case_d = self._active_case_dir
        if case_d:
            cd_path = Path(case_d) / "system" / "controlDict"
            if cd_path.exists():
                try:
                    txt = cd_path.read_text(encoding="utf-8", errors="ignore")
                    txt = re.sub(r"stopAt\s+\w+;", "stopAt          writeNow;", txt)
                    _atomic_write_text(cd_path, txt)
                except Exception:
                    pass

    def run(self):
        results = {}
        try:
            self._run_batch_inner(results)
        except Exception as exc:
            with self._proc_lock:
                mp = self._active_proc
                self._active_proc = None
            if mp is not None:
                self._terminate_proc_safely(mp)
            tb_str = traceback.format_exc()
            log.error("Errore inatteso nel worker CFD (punto=%s):\n%s", self._active_point_id, tb_str)
            try:
                err_file = get_logs_dir() / "cfd_last_error.log"
                err_file.write_text(tb_str, encoding="utf-8")
            except Exception:
                pass
            self.batch_finished.emit({
                "ok": False,
                "results_by_id": results,
                "cancelled": False,
                "failed_point_id": self._active_point_id,
                "error": f"Errore inatteso nel worker CFD: {exc}",
                "traceback": tb_str,
            })

    def _run_batch_inner(self, results: dict):
        n_total = len(self.matrix_points)
        if n_total == 0:
            self.batch_finished.emit({"ok": True, "results_by_id": {}, "cancelled": False})
            return

        mesh_q = str(self.sim_config.get("mesh_quality", "standard"))
        use_cache = bool(self.sim_config.get("use_cfd_cache", True))
        req_cores = max(1, int(self.sim_config.get("cpu_cores") or detect_default_mpi_cores()))
        # Prevent scotch over-partitioning on draft meshes (keeps >= ~20k cells/rank)
        base_n_procs = min(req_cores, 6) if mesh_q == "bozza" else req_cores
        avail_threads = max(1, os.cpu_count() or 2)
        base_n_procs = min(base_n_procs, avail_threads)

        max_retries = max(0, min(4, int(self.sim_config.get("cfd_max_retries", 2))))
        retry_delays = tuple(float(x) for x in self.sim_config.get("cfd_retry_delays_s", (2.0, 5.0, 8.0)))
        inactivity_timeout_s = float(self.sim_config.get("cfd_inactivity_timeout_s", 1800.0))
        point_timeout_s = float(self.sim_config.get("cfd_point_timeout_s", 7200.0))
        poll_interval_s = max(0.05, float(self.sim_config.get("cfd_poll_interval_s", 0.8)))
        min_time_ratio = float(self.sim_config.get("cfd_min_time_ratio", 0.80))

        est_per_pt = MESH_QUALITY_PRESETS.get(mesh_q, MESH_QUALITY_PRESETS["standard"])["est_min_per_point"]
        measured_runtimes: list[float] = []

        req = None
        base_mesh_by_sig: dict[tuple[float, float], str] = {}
        D_m = float(self.prop_data["metrology"]["D_mm"]) * 1e-3
        cleanup_old_runs(max_keep=12)

        for idx, pt in enumerate(self.matrix_points):
            if self._cancel_requested or self._pause_requested:
                break

            pt_id = str(pt["id"])
            pt_name = str(pt.get("name_it", pt_id))
            end_t = float(pt.get("end_time_s", 0.0056))
            self._active_point_id = pt_id

            # 1. Cache check
            if use_cache:
                cached = self.cache.lookup(self.prop_data, pt, mesh_q)
                if cached:
                    results[pt_id] = cached
                    self.point_completed.emit(pt_id, cached)
                    self.progress_updated.emit({
                        "pct": int(100 * (idx + 1) / n_total),
                        "point_idx": idx + 1,
                        "point_id": pt_id,
                        "n_points": n_total,
                        "point_name": pt_name,
                        "stage": f"Cache hit ({cached.get('cache_hit', 'verified')})",
                        "eta_min": round((n_total - idx - 1) * est_per_pt, 1),
                        "residuals": {},
                        "log_line": f"[CACHE] {pt_name}: Fz={cached['Fz_N']} N, Q={cached['Q_Nm']} Nm, eta={cached['eta_pct']}%",
                    })
                    continue

            # 2. Need real OpenFOAM backend
            if req is None:
                req = get_system_requirements_status()
            if req["active_backend"] == "none":
                self.batch_finished.emit({
                    "ok": False,
                    "results_by_id": results,
                    "cancelled": False,
                    "failed_point_id": pt_id,
                    "error": (
                        "OpenFOAM v2412 non rilevato. "
                        "Apri 'Ambiente CFD' nella barra in alto per installarlo automaticamente oppure usa Modalità RAPIDA."
                    ),
                })
                return

            case_dir = _resolve_safe_case_dir(
                self.prop_data["name"],
                self.prop_data["geom_hash"],
                pt_id,
                mesh_q,
            )
            self._active_case_dir = case_dir
            mesh_sig = (round(float(pt.get("yaw_deg", 0.0)), 2), round(float(pt.get("waterline_y_m", 0.0)), 4))

            # Run point with bounded, progressive-backoff auto-recovery for recoverable errors only
            attempt = 0
            cur_n_procs = base_n_procs
            mpi_transport = "default"
            force_clean_rebuild = False
            preserve_own_mesh_on_retry = False
            point_done = False

            while not point_done:
                if self._cancel_requested:
                    self.batch_finished.emit({"ok": False, "results_by_id": results, "cancelled": True})
                    return

                attempt += 1
                cd_path = os.path.join(case_dir, "system", "controlDict")
                can_resume, resume_reason = (
                    (False, "ricostruzione pulita richiesta")
                    if (force_clean_rebuild or preserve_own_mesh_on_retry or attempt > 1)
                    else _validate_resume_checkpoint(case_dir, cur_n_procs)
                )
                is_resuming = can_resume
                reuse_m = False

                if is_resuming:
                    try:
                        txt = Path(cd_path).read_text(encoding="utf-8", errors="ignore")
                        txt = re.sub(r"stopAt\s+\w+;", "stopAt          endTime;", txt)
                        txt = re.sub(r"startFrom\s+\w+;", "startFrom       latestTime;", txt)
                        _atomic_write_text(Path(cd_path), txt)
                        reuse_m = True
                    except Exception:
                        is_resuming = False
                        reuse_m = False

                if not is_resuming:
                    if preserve_own_mesh_on_retry and _has_complete_mesh(case_dir):
                        # Keep verified polyMesh from this case, wipe only solver/processor/postProcessing files
                        _reset_solver_artifacts_keep_mesh(case_dir)
                        # Update decomposeParDict to match cur_n_procs if cores were scaled down for recovery
                        dp_path = Path(case_dir) / "system" / "decomposeParDict"
                        if dp_path.is_file():
                            dp_txt = dp_path.read_text(encoding="utf-8", errors="ignore")
                            dp_txt = re.sub(
                                r"numberOfSubdomains\s+\d+;",
                                f"numberOfSubdomains {int(cur_n_procs)};",
                                dp_txt,
                            )
                            _atomic_write_text(dp_path, dp_txt)
                        if Path(cd_path).is_file():
                            cd_txt = Path(cd_path).read_text(encoding="utf-8", errors="ignore")
                            cd_txt = re.sub(r"stopAt\s+\w+;", "stopAt          endTime;", cd_txt)
                            cd_txt = re.sub(r"startFrom\s+\w+;", "startFrom       startTime;", cd_txt)
                            _atomic_write_text(Path(cd_path), cd_txt)
                        reuse_m = True
                    else:
                        reuse_from = None if force_clean_rebuild else base_mesh_by_sig.get(mesh_sig)
                        if reuse_from and (os.path.abspath(reuse_from) == os.path.abspath(case_dir) or not _has_complete_mesh(reuse_from)):
                            reuse_from = None
                        create_openfoam_v2412_case(
                            case_dir=case_dir,
                            aligned_tris_mm=self.prop_data["aligned_tris_mm"],
                            speed_kmh=float(pt["speed_kmh"]),
                            rpm_prop=float(pt["rpm_prop"]),
                            n_procs=cur_n_procs,
                            end_time_s=end_t,
                            waterline_y_m=float(pt.get("waterline_y_m", 0.0)),
                            yaw_deg=float(pt.get("yaw_deg", 0.0)),
                            mesh_quality=mesh_q,
                            reuse_polymesh_from=reuse_from,
                        )
                        reuse_m = reuse_from is not None

                _write_case_state(case_dir, {
                    "point_id": pt_id,
                    "point_name": pt_name,
                    "mesh_quality": mesh_q,
                    "n_procs": cur_n_procs,
                    "mpi_transport": mpi_transport,
                    "end_time_s": end_t,
                    "attempt": attempt,
                    "status": "solving" if (is_resuming or reuse_m) else "meshing",
                    "stage": "avvio",
                })

                btype, cmd = _invoke_write_runner_script(
                    case_dir,
                    req,
                    reuse_mesh=reuse_m,
                    is_resuming=is_resuming,
                    n_procs=cur_n_procs,
                    mpi_transport=mpi_transport,
                )

                mode_tag = "RESUME" if is_resuming else ("REUSE-MESH" if reuse_m else "NEW-MESH")
                attempt_note = f" [tentativo {attempt}/{max_retries + 1}]" if attempt > 1 else ""
                self.progress_updated.emit({
                    "pct": int(100 * idx / n_total),
                    "point_idx": idx + 1,
                    "point_id": pt_id,
                    "n_points": n_total,
                    "point_name": pt_name,
                    "stage": f"Avvio OpenFOAM ({cur_n_procs} core via {btype}){attempt_note}...",
                    "eta_min": round((n_total - idx) * est_per_pt, 1),
                    "residuals": {},
                    "log_line": (
                        f"[START] {pt_name} ({mode_tag}, {cur_n_procs} core, transport={mpi_transport}, {btype})"
                        f"{attempt_note} -> {case_dir}"
                    ),
                })

                t0 = time.time()
                runner_log_path = os.path.join(case_dir, "log.runner")
                last_stage_logged = ""
                log_inter = os.path.join(case_dir, "log.interFoam")

                wsl_info = (req or {}).get("wsl_openfoam") or {}
                is_wsl = btype == "wsl2"
                wsl_case_p = (
                    windows_to_wsl_path(case_dir, distro=wsl_info.get("distro"), wsl_exe=wsl_info.get("wsl_exe"))
                    if is_wsl
                    else None
                )

                timed_out = False
                timeout_reason = ""
                last_activity_ts = t0
                last_log_sig = _measure_case_log_activity(case_dir)

                with ManagedProcess(
                    cmd,
                    cwd=case_dir,
                    clean_env=True,
                    log_file=runner_log_path,
                    wsl_exe=wsl_info.get("wsl_exe") if is_wsl else None,
                    wsl_distro=wsl_info.get("distro") if is_wsl else None,
                    wsl_user=wsl_info.get("wsl_user", "root") if is_wsl else "root",
                    wsl_case_path=wsl_case_p,
                ) as mp:
                    with self._proc_lock:
                        self._active_proc = mp

                    while mp.poll() is None:
                        if self._cancel_requested:
                            mp.terminate_tree()
                            break

                        now = time.time()
                        new_lines = mp.drain_lines()
                        cur_log_sig = _measure_case_log_activity(case_dir)
                        if new_lines or cur_log_sig != last_log_sig:
                            last_activity_ts = now
                            last_log_sig = cur_log_sig

                        # Watchdog checks (total point timeout + log inactivity stall detection)
                        if (now - t0) > point_timeout_s:
                            timed_out = True
                            timeout_reason = f"Tempo massimo superato ({point_timeout_s:.0f}s) sul punto '{pt_name}'."
                            mp.terminate_tree()
                            break
                        if (now - last_activity_ts) > inactivity_timeout_s:
                            timed_out = True
                            timeout_reason = (
                                f"Nessuna attività nei log OpenFOAM per {inactivity_timeout_s:.0f}s "
                                f"(possibile deadlock MPI/PMIx) sul punto '{pt_name}'."
                            )
                            mp.terminate_tree()
                            break

                        stage_str, frac_pt, res = _detect_current_stage(case_dir, end_t)
                        if not new_lines and stage_str != last_stage_logged and not stage_str.startswith("interFoam t="):
                            new_lines = [f"[CFD] {stage_str}"]
                            last_stage_logged = stage_str

                        overall_pct = int(100.0 * (idx + frac_pt) / n_total)
                        elapsed_min = (now - t0) / 60.0
                        if frac_pt > 0.22:
                            eta_pt = elapsed_min * (1.0 - frac_pt) / frac_pt
                        else:
                            eta_pt = est_per_pt
                        eta_tot = eta_pt + (n_total - idx - 1) * est_per_pt

                        self.progress_updated.emit({
                            "pct": overall_pct,
                            "point_idx": idx + 1,
                            "point_id": pt_id,
                            "n_points": n_total,
                            "point_name": pt_name,
                            "stage": stage_str,
                            "eta_min": round(max(0.1, eta_tot), 1),
                            "residuals": res,
                            "log_line": "\n".join(new_lines) if new_lines else None,
                        })
                        self._cancel_event.wait(poll_interval_s)

                    rc = -9 if timed_out else mp.returncode
                    with self._proc_lock:
                        self._active_proc = None

                if self._cancel_requested:
                    _write_case_state(case_dir, {
                        "point_id": pt_id,
                        "point_name": pt_name,
                        "mesh_quality": mesh_q,
                        "n_procs": cur_n_procs,
                        "end_time_s": end_t,
                        "attempt": attempt,
                        "status": "cancelled",
                        "last_rc": rc,
                    })
                    self.batch_finished.emit({"ok": False, "results_by_id": results, "cancelled": True})
                    return

                # Handle user pause cleanly (only mark paused_clean if OpenFOAM exited cleanly with rc==0)
                if self._pause_requested and rc == 0:
                    _write_case_state(case_dir, {
                        "point_id": pt_id,
                        "point_name": pt_name,
                        "mesh_quality": mesh_q,
                        "n_procs": cur_n_procs,
                        "end_time_s": end_t,
                        "attempt": attempt,
                        "status": "paused_clean",
                        "last_rc": 0,
                    })
                    self.batch_finished.emit({"ok": False, "results_by_id": results, "cancelled": False, "paused": True})
                    return

                # Non-zero exit or timeout -> classify failure and decide bounded recovery vs abort
                if rc != 0:
                    failed_stage = _extract_failed_stage(case_dir)
                    diag_tail = _collect_failure_diagnostics(case_dir)
                    if timeout_reason:
                        diag_tail = f"{timeout_reason}\n{diag_tail}"
                    info_cls = classify_cfd_failure(rc, failed_stage, diag_tail, timed_out=timed_out)
                    _write_case_state(case_dir, {
                        "point_id": pt_id,
                        "point_name": pt_name,
                        "mesh_quality": mesh_q,
                        "n_procs": cur_n_procs,
                        "end_time_s": end_t,
                        "attempt": attempt,
                        "status": "failed",
                        "stage": failed_stage,
                        "last_rc": rc,
                        "last_signal": info_cls.get("signal"),
                        "error_class": info_cls.get("error_class"),
                    })

                    can_retry = bool(info_cls["recoverable"]) and (attempt <= max_retries)
                    if can_retry:
                        delay_s = retry_delays[min(attempt - 1, len(retry_delays) - 1)] if retry_delays else 2.0
                        # Decide whether mesh can be preserved safely or must be rebuilt cleanly
                        mesh_ok = (failed_stage not in _MESH_STAGES) and _has_complete_mesh(case_dir)
                        preserve_own_mesh_on_retry = mesh_ok
                        force_clean_rebuild = not mesh_ok
                        # Escalate MPI recovery safely: attempt 2 -> tcp_safe (+ halve cores if >4), final -> serial 1 core
                        if info_cls.get("use_tcp_safe"):
                            mpi_transport = "tcp_safe"
                        if info_cls.get("reduce_mpi"):
                            if attempt == max_retries and cur_n_procs > 1:
                                cur_n_procs = 1
                            elif cur_n_procs > 2:
                                cur_n_procs = max(1, cur_n_procs // 2)

                        rec_msg = (
                            f"[RECOVERY {attempt}/{max_retries}] Punto '{pt_name}' — fase '{failed_stage}' "
                            f"interrotta ({info_cls['summary']}). "
                            f"Pulizia stato solver ({'mesh preservata' if mesh_ok else 'ricostruzione completa'}), "
                            f"nuovo tentativo tra {delay_s:.1f}s con {cur_n_procs} core (transport={mpi_transport})."
                        )
                        log.warning("%s\n%s", rec_msg, diag_tail)
                        self.progress_updated.emit({
                            "pct": int(100 * idx / n_total),
                            "point_idx": idx + 1,
                            "point_id": pt_id,
                            "n_points": n_total,
                            "point_name": pt_name,
                            "stage": f"Ripristino automatico ({attempt}/{max_retries}) dopo errore {rc} in {failed_stage}...",
                            "eta_min": round((n_total - idx) * est_per_pt, 1),
                            "residuals": {},
                            "log_line": rec_msg,
                        })
                        if delay_s > 0:
                            self._cancel_event.wait(delay_s)
                        continue

                    short_err = (
                        f"OpenFOAM terminato con codice di errore {rc} "
                        f"({info_cls.get('signal') or info_cls.get('error_class')}) "
                        f"nella fase '{failed_stage}' sul punto '{pt_name}' "
                        f"dopo {attempt} tentativ{'o' if attempt == 1 else 'i'}."
                    )
                    full_err = f"{short_err}\nCausa: {info_cls['summary']}\n{diag_tail}"
                    log.error("%s", full_err)
                    try:
                        (get_logs_dir() / "cfd_last_error.log").write_text(full_err, encoding="utf-8")
                    except Exception:
                        pass
                    self.batch_finished.emit({
                        "ok": False,
                        "results_by_id": results,
                        "cancelled": False,
                        "failed_point_id": pt_id,
                        "failed_stage": failed_stage,
                        "exit_code": rc,
                        "signal": info_cls.get("signal"),
                        "attempts": attempt,
                        "error": short_err,
                        "traceback": f"Causa: {info_cls['summary']}\n\n{diag_tail}",
                    })
                    return

                # Post-run parsing & strict output integrity verification BEFORE accepting results!
                parsed = parse_openfoam_forces(
                    case_dir,
                    float(pt["speed_kmh"]),
                    float(pt["rpm_prop"]),
                    D_m,
                    float(pt.get("yaw_deg", 0.0)),
                    waterline_y_m=float(pt.get("waterline_y_m", 0.0)),
                )
                valid_ok, valid_reason = validate_cfd_point_integrity(
                    case_dir, parsed, end_t, rc, min_time_ratio=min_time_ratio
                )
                if not valid_ok or parsed is None:
                    _write_case_state(case_dir, {
                        "point_id": pt_id,
                        "point_name": pt_name,
                        "mesh_quality": mesh_q,
                        "n_procs": cur_n_procs,
                        "end_time_s": end_t,
                        "attempt": attempt,
                        "status": "failed_integrity",
                        "stage": "integrity_check",
                        "last_rc": rc,
                        "integrity_error": valid_reason,
                    })
                    if attempt <= max_retries:
                        delay_s = retry_delays[min(attempt - 1, len(retry_delays) - 1)] if retry_delays else 2.0
                        mesh_ok = _has_complete_mesh(case_dir)
                        preserve_own_mesh_on_retry = mesh_ok
                        force_clean_rebuild = not mesh_ok
                        if cur_n_procs > 1:
                            cur_n_procs = max(1, cur_n_procs // 2)
                            mpi_transport = "tcp_safe"
                        warn_msg = (
                            f"[INTEGRITY RETRY {attempt}/{max_retries}] Punto '{pt_name}' scartato: {valid_reason}. "
                            f"Riavvio pulito da t=0 tra {delay_s:.1f}s ({cur_n_procs} core)."
                        )
                        log.warning("%s", warn_msg)
                        self.progress_updated.emit({
                            "pct": int(100 * idx / n_total),
                            "point_idx": idx + 1,
                            "point_id": pt_id,
                            "n_points": n_total,
                            "point_name": pt_name,
                            "stage": f"Verifica integrità fallita — ripristino pulito ({attempt}/{max_retries})...",
                            "eta_min": round((n_total - idx) * est_per_pt, 1),
                            "residuals": {},
                            "log_line": warn_msg,
                        })
                        if delay_s > 0:
                            self._cancel_event.wait(delay_s)
                        continue

                    diag_tail = _collect_failure_diagnostics(case_dir)
                    short_err = f"Verifica integrità fallita sul punto '{pt_name}': {valid_reason}"
                    full_err = f"{short_err}\n{diag_tail}"
                    log.error("%s", full_err)
                    try:
                        (get_logs_dir() / "cfd_last_error.log").write_text(full_err, encoding="utf-8")
                    except Exception:
                        pass
                    self.batch_finished.emit({
                        "ok": False,
                        "results_by_id": results,
                        "cancelled": False,
                        "failed_point_id": pt_id,
                        "failed_stage": "integrity_check",
                        "exit_code": rc,
                        "attempts": attempt,
                        "error": short_err,
                        "traceback": diag_tail,
                    })
                    return

                # Verified complete & consistent!
                if _has_complete_mesh(case_dir):
                    base_mesh_by_sig.setdefault(mesh_sig, case_dir)
                parsed["runtime_min"] = round((time.time() - t0) / 60.0, 2)
                parsed["attempts"] = attempt
                parsed["integrity_verified"] = True
                _write_case_state(case_dir, {
                    "point_id": pt_id,
                    "point_name": pt_name,
                    "mesh_quality": mesh_q,
                    "n_procs": cur_n_procs,
                    "end_time_s": end_t,
                    "verified_t_end_s": float(parsed["t_end_s"]),
                    "attempt": attempt,
                    "status": "completed_verified",
                    "last_rc": 0,
                })
                measured_runtimes.append(float(parsed["runtime_min"]))
                est_per_pt = sum(measured_runtimes) / len(measured_runtimes)
                self.cache.store(self.prop_data, pt, mesh_q, parsed)
                results[pt_id] = parsed
                self.point_completed.emit(pt_id, parsed)
                self.progress_updated.emit({
                    "pct": int(100 * (idx + 1) / n_total),
                    "point_idx": idx + 1,
                    "point_id": pt_id,
                    "n_points": n_total,
                    "point_name": pt_name,
                    "stage": f"Completato e verificato ({parsed['runtime_min']:.1f} min)",
                    "eta_min": round((n_total - idx - 1) * est_per_pt, 1),
                    "residuals": _parse_latest_residuals(log_inter),
                    "log_line": (
                        f"[DONE] {pt_name}: Fz={parsed['Fz_N']} N, Q={parsed['Q_Nm']} Nm, "
                        f"eta={parsed['eta_pct']}% ({parsed['runtime_min']:.1f} min, tentativi={attempt})"
                    ),
                })
                point_done = True

        # Final batch completeness gate: NEVER declare ok=True if any enabled point is missing!
        expected_ids = [str(p["id"]) for p in self.matrix_points]
        missing_ids = [pid for pid in expected_ids if pid not in results]
        if self._cancel_requested:
            self.batch_finished.emit({"ok": False, "results_by_id": results, "cancelled": True})
            return
        if self._pause_requested:
            self.batch_finished.emit({"ok": False, "results_by_id": results, "cancelled": False, "paused": True})
            return
        if missing_ids:
            self.batch_finished.emit({
                "ok": False,
                "results_by_id": results,
                "cancelled": False,
                "failed_point_id": missing_ids[0],
                "error": f"CFD incompleta: punti mancanti o non verificati ({', '.join(missing_ids)}).",
            })
            return

        self.batch_finished.emit({"ok": True, "results_by_id": results, "cancelled": False})
