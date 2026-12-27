"""
CFD Matrix Definition, Persistent SHA-256 Cache, and Live OpenFOAM MPI Worker Thread
with pause/resume/cancel, ETA calculation, and real-time residual streaming.
"""
import os
import re
import json
import time
import copy
import hashlib
import logging
import threading
import traceback
from pathlib import Path
from PySide6.QtCore import QThread, Signal

from src.core.constants import STANDARD_CFD_MATRIX, MESH_QUALITY_PRESETS
from src.core.config import (
    get_assets_dir,
    get_cache_dir,
    get_logs_dir,
    get_runs_dir,
    cleanup_old_runs,
    detect_default_mpi_cores,
)
from src.core.proc_launcher import ManagedProcess, windows_to_wsl_path
from .case_generator import create_openfoam_v2412_case, parse_openfoam_forces
from .environment import get_system_requirements_status, write_case_runner_script

log = logging.getLogger("KaioScale")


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
    """Tail last ~6 KB of log.interFoam to extract live Time, Co max, and final residuals."""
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
        out["time_s"] = float(t_matches[-1])
    co_m = re.findall(r"Courant Number mean:\s*[0-9.eE+-]+\s*max:\s*([0-9.eE+-]+)", txt)
    if co_m:
        out["max_co"] = float(co_m[-1])
    for var in ("Ux", "Uy", "Uz", "p_rgh", "alpha.water", "k", "omega"):
        ms = re.findall(rf"Solving for {re.escape(var)},.*?Final residual = ([0-9.eE+-]+)", txt)
        if ms:
            out[var] = float(ms[-1])
    cont = re.findall(r"time step continuity errors\s*:.*?global\s*=\s*([0-9.eE+-]+)", txt)
    if cont:
        out["cont_err"] = abs(float(cont[-1]))
    return out


def _has_complete_mesh(case_dir: str) -> bool:
    """Verify constant/polyMesh exists AND finished snappyHexMesh + createBaffles (propeller + AMI1)."""
    bnd = os.path.join(case_dir, "constant", "polyMesh", "boundary")
    if not os.path.isfile(bnd):
        return False
    try:
        txt = Path(bnd).read_text(encoding="utf-8", errors="ignore")
        return ("propeller" in txt) and ("AMI1" in txt) and ("AMI2" in txt)
    except Exception:
        return False


def _has_saved_time_steps(folder: str) -> bool:
    if not os.path.isdir(folder):
        return False
    for name in os.listdir(folder):
        try:
            if float(name) > 0.0 and os.path.isdir(os.path.join(folder, name)):
                return True
        except ValueError:
            continue
    return False


def _can_resume_case(case_dir: str, n_procs: int) -> bool:
    """True only when a paused/partial interFoam run has complete mesh + matching saved latestTime."""
    if not _has_complete_mesh(case_dir):
        return False
    if not os.path.isfile(os.path.join(case_dir, "system", "controlDict")):
        return False
    if n_procs <= 1:
        return _has_saved_time_steps(case_dir)
    proc_dirs = [d for d in os.listdir(case_dir) if re.fullmatch(r"processor\d+", d) and os.path.isdir(os.path.join(case_dir, d))]
    if len(proc_dirs) != int(n_procs):
        return False
    return _has_saved_time_steps(os.path.join(case_dir, "processor0"))


def _collect_failure_diagnostics(case_dir: str) -> str:
    """Inspect OpenFOAM stage logs in reverse execution order to pinpoint the exact failing command."""
    stage_logs = (
        "log.interFoam",
        "log.decomposePar",
        "log.setFields",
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
        tail = txt[-700:]
        if not fallback:
            fallback = f"[{lg}]\n{tail}"
        low = tail.lower()
        if any(k in low for k in ("foam fatal", "error", "mpirun", "mpiexec", "not found", "cannot", "exception", "syntax")):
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
    if os.path.isfile(os.path.join(case_dir, "log.createBaffles")):
        return "createBaffles (interfaccia rotante cyclicAMI)...", 0.11, {}
    if os.path.isfile(os.path.join(case_dir, "log.snappyHexMesh")):
        return "snappyHexMesh (generazione mesh 3D elica)...", 0.07, {}
    if os.path.isfile(os.path.join(case_dir, "log.surfaceFeatureExtract")):
        return "surfaceFeatureExtract...", 0.04, {}
    if os.path.isfile(os.path.join(case_dir, "log.blockMesh")):
        return "blockMesh (dominio fluido)...", 0.02, {}
    return "Preparazione caso OpenFOAM...", 0.01, {}


class CFDBatchWorker(QThread):
    """
    Runs enabled CFD matrix points sequentially via OpenFOAM v2412 MPI (N-1 cores by default),
    supporting cache reuse, Pause (via OpenFOAM writeNow), Resume (latestTime), and Cancel.
    """
    progress_updated = Signal(dict)     # {pct, point_idx, n_points, point_name, stage, eta_min, residuals, log_line}
    point_completed = Signal(str, dict) # point_id, result_dict
    batch_finished = Signal(dict)       # {ok, results_by_id, cancelled, error}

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
            self._active_proc = None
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

        mesh_q = self.sim_config.get("mesh_quality", "standard")
        use_cache = bool(self.sim_config.get("use_cfd_cache", True))
        req_cores = max(1, int(self.sim_config.get("cpu_cores") or detect_default_mpi_cores()))
        # Prevent scotch over-partitioning on draft meshes (keeps >= ~20k cells/rank)
        n_procs = min(req_cores, 6) if mesh_q == "bozza" else req_cores
        est_per_pt = MESH_QUALITY_PRESETS.get(mesh_q, MESH_QUALITY_PRESETS["standard"])["est_min_per_point"]
        measured_runtimes: list[float] = []

        req = None
        base_mesh_by_sig = {}
        D_m = float(self.prop_data["metrology"]["D_mm"]) * 1e-3
        avail_threads = max(1, os.cpu_count() or 2)
        n_procs = min(n_procs, avail_threads)
        cleanup_old_runs(max_keep=12)

        for idx, pt in enumerate(self.matrix_points):
            if self._cancel_requested or self._pause_requested:
                break

            pt_id = pt["id"]
            pt_name = pt.get("name_it", pt_id)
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
                    "error": (
                        "OpenFOAM v2412 non rilevato (né WSL2 Ubuntu né Windows Native). "
                        "Apri 'Ambiente CFD / WSL2' nella barra in alto per installarlo automaticamente oppure usa Modalità RAPIDA."
                    ),
                })
                return

            case_dir = _resolve_safe_case_dir(
                self.prop_data["name"],
                self.prop_data["geom_hash"],
                str(pt_id),
                str(mesh_q),
            )
            self._active_case_dir = case_dir

            cd_path = os.path.join(case_dir, "system", "controlDict")
            mesh_sig = (round(float(pt.get("yaw_deg", 0.0)), 2), round(float(pt.get("waterline_y_m", 0.0)), 4))
            is_resuming = _can_resume_case(case_dir, n_procs)

            if is_resuming:
                # Resume paused case cleanly from saved latestTime without wiping processor* dirs!
                try:
                    txt = Path(cd_path).read_text(encoding="utf-8", errors="ignore")
                    txt = re.sub(r"stopAt\s+\w+;", "stopAt          endTime;", txt)
                    txt = re.sub(r"startFrom\s+\w+;", "startFrom       latestTime;", txt)
                    Path(cd_path).write_text(txt, encoding="utf-8")
                    reuse_m = True
                except Exception:
                    is_resuming = False
                    reuse_m = False
            else:
                reuse_from = base_mesh_by_sig.get(mesh_sig)
                if reuse_from and not _has_complete_mesh(reuse_from):
                    reuse_from = None
                create_openfoam_v2412_case(
                    case_dir=case_dir,
                    aligned_tris_mm=self.prop_data["aligned_tris_mm"],
                    speed_kmh=float(pt["speed_kmh"]),
                    rpm_prop=float(pt["rpm_prop"]),
                    n_procs=n_procs,
                    end_time_s=float(pt.get("end_time_s", 0.0056)),
                    waterline_y_m=float(pt.get("waterline_y_m", 0.0)),
                    yaw_deg=float(pt.get("yaw_deg", 0.0)),
                    mesh_quality=mesh_q,
                    reuse_polymesh_from=reuse_from,
                )
                reuse_m = reuse_from is not None

            btype, cmd = write_case_runner_script(
                case_dir, req, reuse_mesh=reuse_m, is_resuming=is_resuming, n_procs=n_procs
            )

            self.progress_updated.emit({
                "pct": int(100 * idx / n_total),
                "point_idx": idx + 1,
                "point_id": pt_id,
                "n_points": n_total,
                "point_name": pt_name,
                "stage": f"Avvio OpenFOAM ({n_procs} core via {btype})...",
                "eta_min": round((n_total - idx) * est_per_pt, 1),
                "residuals": {},
                "log_line": f"[START] {pt_name} ({'RESUME' if is_resuming else ('REUSE-MESH' if reuse_m else 'NEW-MESH')}, {n_procs} core, {btype}) -> {case_dir}",
            })

            t0 = time.time()
            runner_log_path = os.path.join(case_dir, "log.runner")
            last_stage_logged = ""
            end_t = float(pt.get("end_time_s", 0.0056))
            log_inter = os.path.join(case_dir, "log.interFoam")

            wsl_info = (req or {}).get("wsl_openfoam") or {}
            is_wsl = btype == "wsl2"
            wsl_case_p = (
                windows_to_wsl_path(case_dir, distro=wsl_info.get("distro"), wsl_exe=wsl_info.get("wsl_exe"))
                if is_wsl
                else None
            )

            if self._cancel_requested:
                break

            with ManagedProcess(
                cmd,
                cwd=case_dir,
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

                    new_lines = mp.drain_lines()
                    stage_str, frac_pt, res = _detect_current_stage(case_dir, end_t)
                    if not new_lines and stage_str != last_stage_logged and not stage_str.startswith("interFoam t="):
                        new_lines = [f"[CFD] {stage_str}"]
                        last_stage_logged = stage_str

                    overall_pct = int(100.0 * (idx + frac_pt) / n_total)
                    elapsed_min = (time.time() - t0) / 60.0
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
                    self._cancel_event.wait(0.8)

                rc = mp.returncode
                with self._proc_lock:
                    self._active_proc = None

            if self._cancel_requested:
                self.batch_finished.emit({"ok": False, "results_by_id": results, "cancelled": True})
                return

            if rc != 0:
                diag_tail = _collect_failure_diagnostics(case_dir)
                short_err = f"OpenFOAM terminato con codice di errore {rc} sul punto '{pt_name}'."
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
                    "error": short_err,
                    "traceback": diag_tail,
                })
                return

            if self._pause_requested:
                self.batch_finished.emit({"ok": False, "results_by_id": results, "cancelled": False, "paused": True})
                return

            if _has_complete_mesh(case_dir):
                base_mesh_by_sig.setdefault(mesh_sig, case_dir)
            parsed = parse_openfoam_forces(
                case_dir,
                float(pt["speed_kmh"]),
                float(pt["rpm_prop"]),
                D_m,
                float(pt.get("yaw_deg", 0.0)),
                waterline_y_m=float(pt.get("waterline_y_m", 0.0)),
            )
            if not parsed:
                self.batch_finished.emit({
                    "ok": False, "results_by_id": results, "cancelled": False,
                    "error": f"Impossibile leggere forces/moment.dat in {case_dir}",
                })
                return

            parsed["runtime_min"] = round((time.time() - t0) / 60.0, 2)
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
                "stage": f"Completato ({parsed['runtime_min']:.1f} min)",
                "eta_min": round((n_total - idx - 1) * est_per_pt, 1),
                "residuals": _parse_latest_residuals(log_inter),
                "log_line": f"[DONE] {pt_name}: Fz={parsed['Fz_N']} N, Q={parsed['Q_Nm']} Nm, eta={parsed['eta_pct']}% ({parsed['runtime_min']:.1f} min)",
            })

        self.batch_finished.emit({"ok": True, "results_by_id": results, "cancelled": False})
