"""
OpenFOAM v2412 Environment Detection, Prerequisite Checker (RAM / Disk / BIOS Virt / WSL2),
and Real Mini-Simulation Self-Check.
Supports BOTH:
  - WSL2 Ubuntu + OpenFOAM v2412 (target default on clean Windows PCs installed via KaioScale_Setup.exe)
  - Windows Native OpenFOAM v2412 (MinGW) if already installed locally on the workstation.
"""
import os
import glob
import time
import shutil
import ctypes

from src.core.config import (
    get_cfd_work_dir,
    get_runs_dir,
    get_examples_dir,
    _is_writable_dir,
    detect_physical_cpu_cores,
    detect_default_mpi_cores,
)
from src.core.proc_launcher import (
    SAFE_SUBPROCESS_SHIM as subprocess,
    run_external,
    sh_quote,
    windows_to_wsl_path as _translate_wsl_path,
)
from .case_generator import create_openfoam_v2412_case, parse_openfoam_forces


def windows_to_wsl_path(win_path: str, distro: str | None = None, wsl_exe: str | None = None) -> str:
    return _translate_wsl_path(win_path, distro=distro, wsl_exe=wsl_exe)


def detect_virtualization_status(wsl_ready: bool = False) -> tuple[bool | None, str]:
    """
    Reliable hardware virtualization detection across BOTH Intel and AMD CPUs.
    On Intel Windows 10/11 when Hyper-V / WSL2 / VBS Memory Integrity is active,
    WMI Win32_Processor.VirtualizationFirmwareEnabled often returns False due to
    hypervisor CPUID masking while Win32_ComputerSystem.HypervisorPresent is True.
    """
    if wsl_ready:
        return True, "WSL2 attivo (OK)"

    # 1. Instant Win32 kernel check (PF_VIRT_FIRMWARE_ENABLED = 21)
    try:
        if ctypes.windll.kernel32.IsProcessorFeaturePresent(21):
            return True, "Firmware VT-x / AMD-V attivo (OK)"
    except Exception:
        pass

    # 2. Combined CIM check: HypervisorPresent OR any CPU VirtualizationFirmwareEnabled OR bcdedit hypervisorlaunchtype
    ps_cmd = (
        "$cs = Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue; "
        "$cpus = @(Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue); "
        "$hp = ($cs -and $cs.HypervisorPresent -eq $true); "
        "$vf = [bool]($cpus | Where-Object { $_.VirtualizationFirmwareEnabled -eq $true }); "
        "Write-Output \"HP=$hp;VF=$vf\""
    )
    hp_flag = False
    vf_flag = False
    got_cim = False
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            timeout=6.0,
        ).strip()
        if "HP=" in out and "VF=" in out:
            got_cim = True
            hp_flag = "HP=True" in out
            vf_flag = "VF=True" in out
    except Exception:
        pass

    if hp_flag:
        return True, "Attiva (Hypervisor Windows / Intel VT-x rilevato)"
    if vf_flag:
        return True, "Attiva (BIOS VT-x / AMD-V)"

    # 3. Check systeminfo / WSL kernel feature fallback in case Intel BIOS hides WMI flag
    try:
        r_sys = subprocess.run(["systeminfo"], timeout=8.0)
        txt = (r_sys.stdout or "").lower()
        if "hypervisor has been detected" in txt or "rilevato un hypervisor" in txt or "virtualization enabled in firmware: yes" in txt:
            return True, "Attiva (Hypervisor rilevato da systeminfo)"
    except Exception:
        pass

    if got_cim:
        return False, "Non rilevata (verifica Intel VT-x / AMD SVM in BIOS se WSL2 fallisce)"
    return None, "Sconosciuto"


def get_system_requirements_status() -> dict:
    """Check RAM (>= 8 GB), free disk space (>= 12 GB), BIOS CPU virtualization, WSL2, OpenFOAM v2412."""
    # 1. Physical RAM via Windows GlobalMemoryStatusEx (no shell calls)
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    ms = MEMORYSTATUSEX()
    ms.dwLength = ctypes.sizeof(ms)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
    ram_gb = round(ms.ullTotalPhys / (1024 ** 3), 1)

    # 2. Disk free space on data root
    data_drive = str(get_cfd_work_dir())
    usage = shutil.disk_usage(data_drive)
    free_gb = round(usage.free / (1024 ** 3), 1)

    # 3. WSL2 + OpenFOAM v2412 check
    wsl_distro = detect_wsl_openfoam()
    win_of = detect_windows_openfoam()

    # 4. CPU Virtualization check (Intel + AMD safe)
    virt_ok, virt_detail = detect_virtualization_status(wsl_ready=bool(wsl_distro.get("available")))

    if win_of["available"]:
        backend = "windows_native"
    elif wsl_distro["available"]:
        backend = "wsl2"
    else:
        backend = "none"

    cpu_tot = os.cpu_count() or 2
    cpu_phys = detect_physical_cpu_cores()
    cpu_def = detect_default_mpi_cores()
    return {
        "ram_gb": ram_gb,
        "ram_ok": ram_gb >= 7.5,
        "free_gb": free_gb,
        "disk_free_gb": free_gb,
        "disk_ok": free_gb >= 12.0,
        "virtualization_enabled": virt_ok,
        "virtualization_bios": virt_ok,
        "virtualization_detail": virt_detail,
        "wsl_openfoam": wsl_distro,
        "wsl": wsl_distro,
        "windows_openfoam": win_of,
        "active_backend": backend,
        "cpu_threads": cpu_tot,
        "cpu_physical": cpu_phys,
        "cpu_total": cpu_tot,
        "cpu_default_mpi": cpu_def,
    }


def _find_wsl_executable() -> str | None:
    """Prefer modern Program Files WSL executable (from Microsoft MSI) over inbox System32 stub."""
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    modern = os.path.join(pf, "WSL", "wsl.exe")
    if os.path.isfile(modern):
        return modern
    return shutil.which("wsl.exe")


def detect_wsl_openfoam() -> dict:
    """Check if WSL2 Ubuntu + OpenFOAM v2412 + mpirun is installed and runnable."""
    wsl_exe = _find_wsl_executable()
    if not wsl_exe:
        return {"available": False, "ready": False, "reason": "wsl.exe non trovato"}
    try:
        r = run_external([wsl_exe, "-l", "-q"], timeout_s=6.0)
        raw = r.stdout
        distros = [
            line.strip()
            for line in raw.splitlines()
            if line.strip()
            and not line.strip().lower().startswith("docker-desktop")
            and "windows subsystem" not in line.lower()
            and "sottosistema windows" not in line.lower()
        ]
        if r.returncode != 0 or not distros:
            return {"available": False, "ready": False, "distros": [], "reason": "WSL2 / Ubuntu non installato"}

        # Prefer KaioScale-Ubuntu first, then any Ubuntu*, else first distro
        distro = next((d for d in distros if d.lower() == "kaioscale-ubuntu"), None)
        if not distro:
            distro = next((d for d in distros if "ubuntu" in d.lower()), distros[0])

        probe_cmd = (
            "for p in /usr/lib/openfoam/openfoam2412/etc/bashrc /opt/openfoam2412/etc/bashrc; "
            "do [ -f \"$p\" ] && source \"$p\" && break; done; "
            "command -v interFoam && command -v mpirun"
        )
        for wsl_user, user_args in (("root", ["-u", "root"]), ("", [])):
            p2 = run_external(
                [wsl_exe, "-d", distro, *user_args, "--", "bash", "-lc", probe_cmd],
                timeout_s=12.0,
            )
            if p2.returncode == 0 and "interFoam" in p2.stdout and "mpirun" in p2.stdout:
                return {
                    "available": True,
                    "ready": True,
                    "distro": distro,
                    "wsl_exe": wsl_exe,
                    "wsl_user": wsl_user,
                    "paths": p2.stdout.strip().splitlines(),
                }
        return {
            "available": False,
            "ready": False,
            "distro": distro,
            "distros": distros,
            "reason": "OpenFOAM v2412 non trovato dentro WSL Ubuntu",
        }
    except Exception as exc:
        return {"available": False, "ready": False, "reason": str(exc)}


def detect_windows_openfoam() -> dict:
    """Check native Windows OpenFOAM v2412 installation (if already present on workstation)."""
    candidates = []
    if os.environ.get("KAIOSCALE_OF_ROOT"):
        candidates.append(os.environ["KAIOSCALE_OF_ROOT"])
    candidates.extend([
        r"C:\OpenFOAM\v2412",
        os.path.join(os.path.expanduser("~"), "OpenFOAM", "v2412"),
    ])
    candidates.extend(glob.glob(r"C:\Users\*\OpenFOAM\v2412"))

    for root in candidates:
        wm_dir = os.path.join(root, "msys64", "home", "ofuser", "OpenFOAM", "OpenFOAM-v2412")
        interfoam_exe = os.path.join(wm_dir, "platforms", "win64MingwDPInt32Opt", "bin", "interFoam.exe")
        if os.path.isfile(interfoam_exe):
            mpi_exe = r"C:\Program Files\Microsoft MPI\Bin\mpiexec.exe"
            has_mpi = os.path.isfile(mpi_exe) or (shutil.which("mpiexec") is not None)
            return {
                "available": True,
                "ready": True,
                "of_root": root,
                "wm_dir": wm_dir,
                "has_msmpi": has_mpi,
            }
    return {"available": False, "ready": False, "has_msmpi": False}


def write_case_runner_script(
    case_dir: str,
    backend_info: dict,
    reuse_mesh: bool = False,
    is_resuming: bool = False,
    n_procs: int = 4,
    mpi_transport: str = "default",
) -> tuple[str, list[str]]:
    """
    Create OS-specific mesh+solve runner inside case_dir and return (backend_type, popen_cmd).
    Handles fresh meshing, mesh reuse across points, clean pause/resume (latestTime without wiping
    processor* folders), single-core execution (n_procs==1), OpenMPI root execution inside WSL2,
    and stage-attributed exit logging + transport fallback.
    """
    np_int = max(1, int(n_procs))
    use_tcp_safe = str(mpi_transport or "default").lower() == "tcp_safe"

    if backend_info["active_backend"] == "wsl2":
        wsl_info = backend_info["wsl_openfoam"]
        distro = wsl_info["distro"]
        wsl_exe = wsl_info.get("wsl_exe") or _find_wsl_executable() or "wsl.exe"
        wsl_user = wsl_info.get("wsl_user", "root")
        wsl_case = windows_to_wsl_path(case_dir, distro=distro, wsl_exe=wsl_exe)
        q_wsl_case = sh_quote(wsl_case)

        stage_helper_wsl = """
_run_stage() {
    local stage_name="$1"
    shift
    echo "=== STAGE_START ${stage_name} ==="
    if "$@"; then
        echo "=== STAGE_OK ${stage_name} ==="
    else
        local rc=$?
        echo "=== STAGE_FAIL ${stage_name} RC=${rc} ===" >&2
        exit "$rc"
    fi
}
""".lstrip("\n")

        if is_resuming:
            prep_section = 'echo "=== [RESUME] Ripresa simulazione da latestTime ==="\n'
        else:
            mesh_section = "" if reuse_mesh else """
_run_stage "blockMesh" blockMesh > log.blockMesh 2>&1
_run_stage "surfaceFeatureExtract" surfaceFeatureExtract > log.surfaceFeatureExtract 2>&1
_run_stage "snappyHexMesh" snappyHexMesh -overwrite > log.snappyHexMesh 2>&1
_run_stage "createBaffles" createBaffles -overwrite > log.createBaffles 2>&1
_run_stage "mergeOrSplitBaffles" mergeOrSplitBaffles -split -overwrite > log.mergeOrSplitBaffles 2>&1
echo "=== [STAGE 5/6] checkMesh ==="
checkMesh > log.checkMesh 2>&1 || true
"""
            prep_section = (
                f"{mesh_section}\n"
                "rm -f 0/cellLevel 0/pointLevel 0/cellToRegion 0/surfaceIndex constant/polyMesh/cellLevel constant/polyMesh/pointLevel constant/polyMesh/level0Edge constant/polyMesh/surfaceIndex constant/polyMesh/refinementHistory\n"
                '_run_stage "setFields" setFields > log.setFields 2>&1\n'
            )
            if np_int > 1:
                prep_section += (
                    '_run_stage "decomposePar" decomposePar -force > log.decomposePar 2>&1\n'
                )

        if np_int > 1:
            btl_wsl = 'export OMPI_MCA_btl="self,tcp"\n' if use_tcp_safe else ""
            solve_section = (
                'echo "=== [STAGE 6/6] interFoam MPI ($NPROCS cores) ==="\n'
                f"{btl_wsl}"
                '_run_stage "interFoam" mpirun --allow-run-as-root --oversubscribe -np "$NPROCS" interFoam -parallel > log.interFoam 2>&1\n'
            )
        else:
            solve_section = (
                'echo "=== [STAGE 6/6] interFoam (1 core seriale) ==="\n'
                '_run_stage "interFoam" interFoam > log.interFoam 2>&1\n'
            )

        sh_script = f"""#!/bin/bash
set -eo pipefail
export OMPI_ALLOW_RUN_AS_ROOT=1
export OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1
export OMP_NUM_THREADS=1
KS_TMPDIR="$(mktemp -d /tmp/ks_of.XXXXXX)"
trap 'rm -rf "$KS_TMPDIR" 2>/dev/null || true' EXIT
export TMPDIR="$KS_TMPDIR"
OF_RC=""
for p in /usr/lib/openfoam/openfoam2412/etc/bashrc /opt/openfoam2412/etc/bashrc; do
  if [ -f "$p" ]; then OF_RC="$p"; break; fi
done
if [ -z "$OF_RC" ]; then
  echo "ERRORE: OpenFOAM v2412 etc/bashrc non trovato in WSL2!" >&2
  exit 10
fi
set +u
source "$OF_RC"
{stage_helper_wsl}cd {q_wsl_case}
NPROCS="${{1:-{np_int}}}"
{prep_section}
{solve_section}
echo "=== SOLVE DONE ==="
"""
        sh_path = os.path.join(case_dir, "run_wsl.sh")
        with open(sh_path, "w", newline="\n", encoding="utf-8") as f:
            f.write(sh_script.lstrip("\n"))

        user_args = ["-u", wsl_user] if wsl_user else []
        return "wsl2", [wsl_exe, "-d", distro, *user_args, "--", "bash", f"{wsl_case}/run_wsl.sh", str(np_int)]

    # Windows Native MinGW OpenFOAM v2412
    win_info = backend_info["windows_openfoam"]
    of_root = str(win_info.get("of_root") or r"C:\OpenFOAM\v2412")
    if any(ch in of_root for ch in '"\r\n\x00&|<>^%!'):
        raise ValueError(f"Percorso OpenFOAM Windows non valido (caratteri batch non ammessi): {of_root!r}")
    has_msmpi = bool(win_info.get("has_msmpi", True))
    eff_np = np_int if has_msmpi else 1
    if is_resuming:
        prep_steps = "echo === [RESUME] Ripresa simulazione da latestTime ===\n"
    else:
        mesh_steps = "" if reuse_mesh else """
echo === [STAGE 1/6] blockMesh ===
blockMesh > log.blockMesh 2>&1 || exit /b 1
echo === [STAGE 2/6] surfaceFeatureExtract ===
surfaceFeatureExtract > log.surfaceFeatureExtract 2>&1 || exit /b 1
echo === [STAGE 3/6] snappyHexMesh ===
snappyHexMesh -overwrite > log.snappyHexMesh 2>&1 || exit /b 1
echo === [STAGE 4/6] createBaffles ===
createBaffles -overwrite > log.createBaffles 2>&1 || exit /b 1
echo === [STAGE 4b/6] mergeOrSplitBaffles ===
mergeOrSplitBaffles -split -overwrite > log.mergeOrSplitBaffles 2>&1 || exit /b 1
echo === [STAGE 5/6] checkMesh ===
checkMesh > log.checkMesh 2>&1
"""
        prep_steps = (
            f"{mesh_steps}\n"
            "del /q 0\\cellLevel 0\\pointLevel 0\\cellToRegion 0\\surfaceIndex constant\\polyMesh\\cellLevel constant\\polyMesh\\pointLevel constant\\polyMesh\\level0Edge constant\\polyMesh\\surfaceIndex constant\\polyMesh\\refinementHistory 2>nul\n"
            "echo === [STAGE 5b/6] setFields ===\n"
            "setFields > log.setFields 2>&1 || exit /b 1\n"
        )
        if eff_np > 1:
            prep_steps += (
                "echo === [STAGE 5c/6] decomposePar ===\n"
                "decomposePar -force > log.decomposePar 2>&1 || exit /b 1\n"
            )

    if eff_np > 1:
        solve_steps = (
            "echo === [STAGE 6/6] interFoam MPI (%NPROCS% cores) ===\n"
            "mpiexec -n %NPROCS% interFoam -parallel > log.interFoam 2>&1\n"
        )
    else:
        note_mpi = "" if has_msmpi else "echo === [NOTE] MS-MPI non installato: esecuzione seriale 1 core ===\n"
        solve_steps = (
            f"{note_mpi}"
            "echo === [STAGE 6/6] interFoam (1 core seriale) ===\n"
            "interFoam > log.interFoam 2>&1\n"
        )

    bat_script = f"""@echo off
chcp 65001 >nul
setlocal
set "OFROOT={of_root}"
set "HOME=%OFROOT%\\msys64\\home\\ofuser\\OpenFOAM"
set "TYPE=win64MingwDPInt32Opt"
set "TYPE_THIRDPARTY=win64MingwDPInt32Opt"
set "WM_PROJECT=OpenFOAM"
set "WM_PROJECT_VERSION=v2412"
set "WM_PROJECT_DIR=%HOME%\\%WM_PROJECT%-%WM_PROJECT_VERSION%"
set "WM_THIRD_PARTY_DIR=%WM_PROJECT_DIR%\\ThirdParty-%WM_PROJECT_VERSION%"
set "FOAM_SIGFPE=1"
set "FOAM_ETC=%WM_PROJECT_DIR%\\etc"
set "PATH=%WM_PROJECT_DIR%\\platforms\\%TYPE%\\bin;%WM_PROJECT_DIR%\\platforms\\%TYPE%\\lib;%WM_PROJECT_DIR%\\platforms\\%TYPE%\\lib\\msmpi;%WM_PROJECT_DIR%\\platforms\\%TYPE%\\lib\\mpi;%WM_THIRD_PARTY_DIR%\\platforms\\%TYPE_THIRDPARTY%\\lib;%OFROOT%\\msys64\\mingw64\\bin;%OFROOT%\\msys64\\usr\\bin;C:\\Program Files\\Microsoft MPI\\Bin;%PATH%"
set "NPROCS=%~1"
if "%NPROCS%"=="" set "NPROCS={eff_np}"
cd /d "%~dp0" || exit /b 1
{prep_steps}
{solve_steps}
if not "%ERRORLEVEL%"=="0" exit /b %ERRORLEVEL%
echo === SOLVE DONE ===
exit /b 0
"""
    bat_path = os.path.join(case_dir, "run_win.bat")
    with open(bat_path, "w", newline="\r\n", encoding="utf-8") as f:
        f.write(bat_script.lstrip("\n"))
    return "windows_native", ["cmd.exe", "/c", bat_path, str(eff_np)]


def run_cfd_self_check(n_procs: int = 4, progress_cb=None) -> dict:
    """
    Execute a tiny live OpenFOAM self-check mini-simulation (draft mesh + ~30 deg short interFoam MPI run)
    to verify blockMesh, snappyHexMesh, createBaffles, MPI interFoam, and force extraction end-to-end!
    """
    req = get_system_requirements_status()
    if req["active_backend"] == "none":
        return {
            "ok": False,
            "error": "Nessun backend OpenFOAM v2412 (WSL2 Ubuntu o Windows Native) rilevato.",
            "requirements": req,
        }

    def emit(msg):
        if progress_cb:
            progress_cb(msg)

    emit("1/3 Caricamento geometria di riferimento e generazione caso OpenFOAM v2412 (mozzo chiuso)...")
    from src.geometry.step_loader import load_propeller_file
    ref_step = get_examples_dir() / "F125_OPT_V2.step"
    if not ref_step.exists():
        return {"ok": False, "error": f"File di riferimento per self-check non trovato: {ref_step}"}
    tris = load_propeller_file(str(ref_step))["aligned_tris_mm"]
    sc_dir = str(get_cfd_work_dir() / "_self_check_mini")
    cores = max(1, min(n_procs, 4))
    create_openfoam_v2412_case(
        case_dir=sc_dir,
        aligned_tris_mm=tris,
        speed_kmh=128.0,
        rpm_prop=9000.0,
        n_procs=cores,
        end_time_s=0.00035,  # ~19 deg quick MPI verification (~15-30 sec solve)
        waterline_y_m=0.0,
        yaw_deg=0.0,
        mesh_quality="bozza",
    )
    btype, cmd = write_case_runner_script(sc_dir, req, reuse_mesh=False, is_resuming=False, n_procs=cores)

    emit(f"2/3 Esecuzione mesh + interFoam MPI ({cores} core via {btype})...")
    t0 = time.time()
    proc = run_external(cmd, timeout_s=300.0, clean_env=True)
    dt_s = round(time.time() - t0, 1)
    if proc.returncode != 0:
        err_detail = (proc.stdout or "").strip()
        for lg in ("log.interFoam", "log.decomposePar", "log.setFields", "log.mergeOrSplitBaffles", "log.createBaffles", "log.snappyHexMesh", "log.blockMesh"):
            lp = os.path.join(sc_dir, lg)
            if os.path.exists(lp):
                try:
                    with open(lp, "r", encoding="utf-8", errors="ignore") as f:
                        tail = f.read()[-450:].strip()
                    if "FOAM FATAL" in tail or "error" in tail.lower() or not err_detail:
                        err_detail = f"[{lg}] {tail}"
                        break
                except Exception:
                    pass
        return {
            "ok": False,
            "backend": btype,
            "duration_s": dt_s,
            "error": f"Mini-CFD fallita (codice {proc.returncode}): {err_detail[-500:]}",
        }

    emit("3/3 Verifica forze postProcessing...")
    res = parse_openfoam_forces(sc_dir, 128.0, 9000.0, 0.168, yaw_deg=0.0, waterline_y_m=0.0)
    if not res:
        return {"ok": False, "backend": btype, "duration_s": dt_s, "error": "forces/moment.dat mancante dopo la simulazione."}

    return {
        "ok": True,
        "backend": btype,
        "cores_used": cores,
        "duration_s": dt_s,
        "t_end_s": res["t_end_s"],
        "Fz_N": res["Fz_N"],
        "Q_Nm": res["Q_Nm"],
        "eta_pct": res["eta_pct"],
        "result": res,
    }


def run_cfd_preflight_checks(requested_cores: int = 4) -> dict:
    """
    Structured pre-flight health check before starting a "Completa OpenFOAM v2412" batch:
      - WSL2 runtime / distro OR Windows Native runtime
      - OpenFOAM v2412 (`interFoam` + MPI)
      - Available vs requested CPU cores
      - Free disk space on `%LOCALAPPDATA%\\KaioScale\\runs`
      - Write/delete permissions in `%LOCALAPPDATA%\\KaioScale\\runs`
      - WSL / POSIX path translation sanity check
    Never raises an unhandled exception.
    """
    st = get_system_requirements_status()
    backend = st.get("active_backend", "none")
    wsl = st.get("wsl_openfoam", {})
    win_of = st.get("windows_openfoam", {})
    runs_dir = get_runs_dir()

    # 1. Runtime (WSL2 or Windows Native)
    wsl_exe = _find_wsl_executable()
    if backend == "windows_native":
        chk_runtime = {
            "id": "wsl_runtime",
            "ok": True,
            "severity": "info",
            "status_text": "Windows Nativo",
            "detail": f"Runtime MSYS2/MinGW rilevato in {win_of.get('of_root', 'C:/OpenFOAM/v2412')}",
        }
    elif wsl.get("available"):
        chk_runtime = {
            "id": "wsl_runtime",
            "ok": True,
            "severity": "info",
            "status_text": f"WSL2 ({wsl.get('distro')})",
            "detail": f"Distro attiva '{wsl.get('distro')}' ({wsl_exe})",
        }
    else:
        distros = wsl.get("distros") or []
        chk_runtime = {
            "id": "wsl_runtime",
            "ok": bool(wsl_exe and distros),
            "severity": "info" if (wsl_exe and distros) else "error",
            "status_text": f"WSL ({distros[0]})" if distros else "Mancante",
            "detail": wsl.get("reason", "WSL2 o distribuzione Ubuntu non rilevata."),
        }

    # 2. OpenFOAM v2412 Solver + MPI
    if backend == "windows_native":
        has_mpi = bool(win_of.get("has_msmpi", False))
        chk_solver = {
            "id": "solver_backend",
            "ok": True,
            "severity": "info" if has_mpi else "warning",
            "status_text": "OpenFOAM v2412 + MS-MPI" if has_mpi else "OpenFOAM v2412 (1 core)",
            "detail": "interFoam.exe verificato." + ("" if has_mpi else " MS-MPI assente: esecuzione seriale."),
        }
    elif backend == "wsl2":
        chk_solver = {
            "id": "solver_backend",
            "ok": True,
            "severity": "info",
            "status_text": "OpenFOAM v2412 + OpenMPI",
            "detail": f"interFoam e mpirun pronti in WSL2 ({wsl.get('distro')}).",
        }
    else:
        chk_solver = {
            "id": "solver_backend",
            "ok": False,
            "severity": "error",
            "status_text": "Non installato",
            "detail": "OpenFOAM v2412 non rilevato. Clicca 'Configura OpenFOAM / WSL' o passa a Modalità Rapida.",
        }

    # 3. CPU cores
    avail_cores = max(1, int(st.get("cpu_total") or (os.cpu_count() or 2)))
    req_c = max(1, int(requested_cores))
    cores_warn = req_c > avail_cores
    chk_cores = {
        "id": "cpu_cores",
        "ok": True,
        "severity": "warning" if cores_warn else "info",
        "status_text": f"{min(req_c, avail_cores)} / {avail_cores} core",
        "detail": (
            f"Richiesti {req_c} core su {avail_cores} thread logici disponibili."
            if not cores_warn
            else f"Richiesti {req_c} core ma rilevati {avail_cores}: verrà limitato automaticamente a {avail_cores}."
        ),
    }

    # 4. Free disk space (>= 2.0 GB blocking minimum, >= 8.0 GB recommended)
    free_gb = float(st.get("disk_free_gb") or 0.0)
    disk_ok = free_gb >= 2.0
    chk_disk = {
        "id": "disk_space",
        "ok": disk_ok,
        "severity": "info" if free_gb >= 8.0 else ("warning" if disk_ok else "error"),
        "status_text": f"{free_gb:.1f} GB liberi",
        "detail": f"Volume utente {runs_dir.anchor}: {free_gb:.1f} GB disponibili (minimo 2 GB per mesh/VOF).",
    }

    # 5. Permissions on %LOCALAPPDATA%\KaioScale\runs
    perm_ok = _is_writable_dir(runs_dir)
    chk_perm = {
        "id": "runs_permissions",
        "ok": perm_ok,
        "severity": "info" if perm_ok else "error",
        "status_text": "Scrivibile" if perm_ok else "Accesso negato",
        "detail": f"Cartella casi isolata: {runs_dir}",
    }

    # 6. Path translation check
    try:
        translated = windows_to_wsl_path(
            str(runs_dir),
            distro=wsl.get("distro") if backend == "wsl2" else None,
            wsl_exe=wsl.get("wsl_exe") if backend == "wsl2" else None,
        )
        tr_ok = bool(translated and translated.startswith("/"))
        chk_path = {
            "id": "path_translation",
            "ok": tr_ok,
            "severity": "info" if tr_ok else "error",
            "status_text": "OK",
            "detail": f"{runs_dir} -> {translated}",
        }
    except Exception as exc:
        chk_path = {
            "id": "path_translation",
            "ok": False,
            "severity": "error",
            "status_text": "Errore path",
            "detail": str(exc),
        }

    checks = [chk_runtime, chk_solver, chk_cores, chk_disk, chk_perm, chk_path]
    ready = bool(chk_runtime["ok"] and chk_solver["ok"] and chk_disk["ok"] and chk_perm["ok"] and chk_path["ok"])
    if ready:
        summary = f"Ambiente CFD pronto ({backend.upper()}) — avvio simulazione in {runs_dir}"
    else:
        missing = [c["status_text"] for c in checks if not c["ok"]]
        summary = "Impossibile avviare la Completa OpenFOAM: configura OpenFOAM/WSL oppure passa alla Modalità Rapida. (" + ", ".join(missing) + ")"

    return {
        "ready": ready,
        "active_backend": backend,
        "runs_dir": str(runs_dir),
        "checks": checks,
        "summary_it": summary,
    }
