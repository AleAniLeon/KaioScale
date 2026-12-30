"""
Centralized External Process Launcher & Windows Console-less Stdio Guard for KaioScale.

Eliminates `[WinError 6] The handle is invalid` in windowed / Nuitka-compiled executables:
  - Repairs broken or NULL Win32 STD_INPUT_HANDLE / STD_OUTPUT_HANDLE / STD_ERROR_HANDLE
    at startup (`ensure_valid_stdio`) while preserving valid redirected pipes (e.g. CI / smoke-test).
  - Redirects Python `sys.stdin` / `sys.stdout` / `sys.stderr` safely if `None` or backed by an invalid fd.
  - Forces EVERY external process (`wsl.exe`, OpenFOAM, PowerShell/system probes) through
    `stdin=subprocess.DEVNULL`, explicit `stdout`/`stderr`, `close_fds=True`,
    `CREATE_NO_WINDOW`, and hidden `STARTUPINFO(SW_HIDE)`.
  - Decodes both UTF-8 and UTF-16-LE (`wsl.exe -l`) transparently.
  - Streams live lines on a dedicated background reader thread and guarantees clean pipe closure
    and full Windows + WSL process-tree termination (NEVER calling `wsl --shutdown`).
"""
from __future__ import annotations

import ctypes
import os
import shlex
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


_STD_HANDLE_IDS = (
    0xFFFFFFF6,  # STD_INPUT_HANDLE  (-10)
    0xFFFFFFF5,  # STD_OUTPUT_HANDLE (-11)
    0xFFFFFFF4,  # STD_ERROR_HANDLE  (-12)
)
_INVALID_HANDLE_PTRS = {0, -1, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF}
_DEVNULL_FILES: list = []

# Environment variables injected by frozen bundles (PyInstaller/Nuitka/Qt) that must NEVER
# leak into external native toolchains such as OpenFOAM v2412 / OpenMPI on macOS or Linux.
_SANITIZE_EXTERNAL_ENV_KEYS = (
    "DYLD_LIBRARY_PATH",
    "DYLD_FALLBACK_LIBRARY_PATH",
    "DYLD_FRAMEWORK_PATH",
    "DYLD_FALLBACK_FRAMEWORK_PATH",
    "DYLD_INSERT_LIBRARIES",
    "LD_LIBRARY_PATH",
    "LD_PRELOAD",
    "PYTHONHOME",
    "PYTHONPATH",
    "_MEIPASS2",
    "QT_PLUGIN_PATH",
    "QT_QPA_PLATFORM_PLUGIN_PATH",
    "QML2_IMPORT_PATH",
)

_POSIX_SIGNAL_NAMES: dict[int, tuple[str, str]] = {
    4: ("SIGILL", "Istruzione non valida / trap FPCR Apple Silicon (SIGILL)"),
    6: ("SIGABRT", "Terminazione anomala processo / abort MPI o libreria (SIGABRT)"),
    8: ("SIGFPE", "Eccezione aritmetica in virgola mobile (SIGFPE)"),
    9: ("SIGKILL", "Processo terminato dal sistema / possibile esaurimento RAM (SIGKILL)"),
    11: ("SIGSEGV", "Violazione accesso memoria / stack insufficiente (SIGSEGV)"),
    13: ("SIGPIPE", "Pipe interrotta (SIGPIPE)"),
    15: ("SIGTERM", "Terminazione richiesta al processo (SIGTERM)"),
}


def sanitize_external_env(
    extra_env: dict[str, str] | None = None,
    *,
    clean_env: bool = False,
) -> dict[str, str]:
    """
    Build child-process environment dict.
    When `clean_env=True` (used for OpenFOAM / OpenMPI / system solvers), strips frozen
    PyInstaller/Qt linker & Python vars that can conflict with OpenFOAM's own bundled dylibs.
    """
    run_env = dict(os.environ)
    run_env["WSL_UTF8"] = "1"
    if clean_env:
        for k in _SANITIZE_EXTERNAL_ENV_KEYS:
            run_env.pop(k, None)
    if extra_env:
        run_env.update(extra_env)
    return run_env


def describe_exit_code(rc: int) -> tuple[str, str | None, bool]:
    """
    Decode a process exit code into `(italian_summary, posix_signal_name_or_none, is_signal)`.
    Handles bash signal encoding `128 + signo` (e.g. 132 -> SIGILL) and Python negative `-signo`.
    """
    code = int(rc)
    if code == 0:
        return "Completato con successo (0)", None, False
    if code == -9:
        return "Timeout / processo bloccato terminato dal watchdog (-9)", "TIMEOUT", True
    signo: int | None = None
    if 128 < code <= 192:
        signo = code - 128
    elif code < 0:
        signo = -code
    if signo is not None and signo in _POSIX_SIGNAL_NAMES:
        sname, desc = _POSIX_SIGNAL_NAMES[signo]
        return f"Codice {code} — {desc}", sname, True
    if signo is not None:
        return f"Codice {code} — Terminato da segnale POSIX {signo}", f"SIG{signo}", True
    if code == 127:
        return "Codice 127 — Comando o eseguibile OpenFOAM non trovato", None, False
    if code == 126:
        return "Codice 126 — Permessi di esecuzione insufficienti", None, False
    return f"Codice di errore {code}", None, False


def _is_valid_win32_handle(handle_val: int | None) -> bool:
    if handle_val is None or handle_val in _INVALID_HANDLE_PTRS:
        return False
    if os.name != "nt":
        return True
    try:
        k32 = ctypes.windll.kernel32
        k32.GetFileType.argtypes = [ctypes.c_void_p]
        k32.GetFileType.restype = ctypes.c_ulong
        k32.GetLastError.argtypes = []
        k32.GetLastError.restype = ctypes.c_ulong
        k32.SetLastError.argtypes = [ctypes.c_ulong]
        k32.SetLastError(0)
        ftype = k32.GetFileType(ctypes.c_void_p(handle_val))
        # FILE_TYPE_UNKNOWN == 0 with non-zero LastError means invalid/closed HANDLE
        if ftype == 0 and k32.GetLastError() != 0:
            return False
        return True
    except Exception:
        return False


def ensure_valid_stdio() -> None:
    """
    Validate and repair both Win32 standard handles and Python sys.stdin/stdout/stderr.
    Safe to call multiple times from main thread or worker threads.
    """
    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            k32.GetStdHandle.argtypes = [ctypes.c_ulong]
            k32.GetStdHandle.restype = ctypes.c_void_p
            k32.SetStdHandle.argtypes = [ctypes.c_ulong, ctypes.c_void_p]
            k32.SetStdHandle.restype = ctypes.c_int
            k32.CreateFileW.argtypes = [
                ctypes.c_wchar_p,
                ctypes.c_ulong,
                ctypes.c_ulong,
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.c_ulong,
                ctypes.c_void_p,
            ]
            k32.CreateFileW.restype = ctypes.c_void_p

            GENERIC_READ = 0x80000000
            GENERIC_WRITE = 0x40000000
            FILE_SHARE_READ_WRITE = 0x00000001 | 0x00000002
            OPEN_EXISTING = 3

            for idx, std_id in enumerate(_STD_HANDLE_IDS):
                cur = k32.GetStdHandle(std_id)
                if not _is_valid_win32_handle(cur):
                    access = GENERIC_READ if idx == 0 else GENERIC_WRITE
                    nul_h = k32.CreateFileW(
                        "NUL",
                        access,
                        FILE_SHARE_READ_WRITE,
                        None,
                        OPEN_EXISTING,
                        0,
                        None,
                    )
                    if _is_valid_win32_handle(nul_h):
                        k32.SetStdHandle(std_id, ctypes.c_void_p(nul_h))
        except Exception:
            pass

    # Repair Python stream objects if None or backed by broken file descriptors
    for attr, mode in (("stdin", "r"), ("stdout", "w"), ("stderr", "w")):
        stream = getattr(sys, attr, None)
        broken = stream is None
        if not broken:
            try:
                if hasattr(stream, "fileno"):
                    fd = stream.fileno()
                    if fd < 0:
                        broken = True
            except Exception:
                # StringIO / pytest capture streams may raise UnsupportedOperation on fileno(), which is fine
                broken = False
        if broken:
            try:
                fh = open(os.devnull, mode, encoding="utf-8", errors="replace")
                _DEVNULL_FILES.append(fh)
                setattr(sys, attr, fh)
            except Exception:
                pass


def decode_process_bytes(raw: bytes | None) -> str:
    """Robustly decode subprocess output from either UTF-8, UTF-16-LE (wsl.exe), or Windows OEM/ANSI."""
    if not raw:
        return ""
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", errors="replace").replace("\x00", "")
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace").replace("\x00", "")
    # Detect UTF-16-LE without BOM (common on wsl.exe -l -q / wsl.exe --status when WSL_UTF8 is ignored)
    if len(raw) >= 4 and raw.count(b"\x00") >= len(raw) // 3:
        try:
            even_len = len(raw) - (len(raw) % 2)
            txt16 = raw[:even_len].decode("utf-16-le", errors="replace").replace("\x00", "")
            if txt16.strip():
                return txt16
        except Exception:
            pass
    try:
        return raw.decode("utf-8").replace("\x00", "")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace").replace("\x00", "")


def _build_startupinfo(hide_window: bool = True):
    if os.name != "nt":
        return None
    si = subprocess.STARTUPINFO()
    if hide_window:
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0  # SW_HIDE
    return si


def _creation_flags(new_console: bool = False, detached_group: bool = False) -> int:
    if os.name != "nt":
        return 0
    if new_console:
        return getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    if detached_group:
        flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    return flags


def sh_quote(val: str) -> str:
    """POSIX-safe single-quote escaping for arguments embedded inside WSL bash scripts."""
    return shlex.quote(str(val))


def windows_to_wsl_path(win_path: str | Path, distro: str | None = None, wsl_exe: str | None = None) -> str:
    """
    Translate a Windows filesystem path to a canonical WSL `/mnt/<drive>/...` path.
     rejects NUL/newline control characters and supports spaces, parentheses, and Unicode safely.
    """
    s = str(win_path)
    if "\x00" in s or "\n" in s or "\r" in s:
        raise ValueError("Percorso non valido: contiene caratteri di controllo proibiti.")
    if len(s) >= 2 and s[1] == ":" and s[0].isalpha():
        abs_p = s.replace("\\", "/")
    else:
        abs_p = os.path.abspath(s).replace("\\", "/")

    if distro and wsl_exe and os.path.isfile(wsl_exe):
        res = run_external(
            [wsl_exe, "-d", distro, "--", "wslpath", "-a", "-u", abs_p],
            timeout_s=5.0,
        )
        cand = res.stdout.strip()
        if res.returncode == 0 and cand.startswith("/"):
            return cand.splitlines()[0].strip()

    if len(abs_p) >= 2 and abs_p[1] == ":":
        drive = abs_p[0].lower()
        if not drive.isalpha():
            raise ValueError(f"Lettera unità Windows non valida in '{win_path}'.")
        return f"/mnt/{drive}{abs_p[2:]}"
    return abs_p


@dataclass(frozen=True)
class ProcResult:
    returncode: int
    stdout: str
    timed_out: bool = False


def kill_windows_process_tree(pid: int | None) -> None:
    """Kill a PID and all its descendant processes cleanly (taskkill /T on Windows, killpg on macOS/POSIX)."""
    if not pid or pid <= 0:
        return
    ensure_valid_stdio()
    if os.name == "nt":
        try:
            p = subprocess.Popen(
                ["taskkill", "/F", "/T", "/PID", str(int(pid))],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                startupinfo=_build_startupinfo(hide_window=True),
                creationflags=_creation_flags(),
            )
            p.wait(timeout=5.0)
        except Exception:
            pass
    else:
        try:
            pgid = os.getpgid(int(pid))
            os.killpg(pgid, signal.SIGTERM)
            time.sleep(0.25)
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        except Exception:
            try:
                os.kill(int(pid), signal.SIGKILL)
            except Exception:
                pass


def kill_wsl_case_processes(
    wsl_exe: str | None,
    distro: str | None,
    wsl_case_path: str | None,
    wsl_user: str = "root",
) -> None:
    """
    Terminate any Linux processes working inside `wsl_case_path` (`run_wsl.sh`, `mpirun`, `interFoam`, `snappyHexMesh`)
    WITHOUT ever calling `wsl --shutdown` or stopping other WSL containers/distros.
    Uses literal `index($0, pat)` matching on positional `$1` (immune to regex metacharacters like `()`, `[]`, `+`, `$`)
    and excludes `$$` and `$PPID` so the cleanup shell never self-terminates.
    """
    if not wsl_exe or not distro or not wsl_case_path:
        return
    cleanup_sh = (
        'pids=$(ps -eo pid=,args= 2>/dev/null | '
        'awk -v pat="$1" -v me="$$" -v par="$PPID" '
        '\'$1 != me && $1 != par && index($0, pat) > 0 { print $1 }\'); '
        'if [ -n "$pids" ]; then '
        '  kill -TERM $pids 2>/dev/null || true; '
        '  sleep 0.25; '
        '  kill -KILL $pids 2>/dev/null || true; '
        'fi'
    )
    user_args = ["-u", wsl_user] if wsl_user else []
    try:
        run_external(
            [wsl_exe, "-d", distro, *user_args, "--", "bash", "-c", cleanup_sh, "kaioscale-cleanup", str(wsl_case_path)],
            timeout_s=5.0,
        )
    except Exception:
        pass


def run_external(
    cmd: list[str],
    *,
    timeout_s: float = 30.0,
    cwd: str | Path | None = None,
    env: dict[str, str] | None = None,
    clean_env: bool = False,
) -> ProcResult:
    """
    Execute a short/medium external command synchronously with zero handle inheritance,
    explicit `stdin=DEVNULL`, hidden window, timeout protection, and UTF-8/UTF-16 decoding.
    """
    ensure_valid_stdio()
    run_env = sanitize_external_env(env, clean_env=clean_env)

    proc: subprocess.Popen | None = None
    try:
        popen_kwargs: dict = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "close_fds": True,
            "cwd": str(cwd) if cwd is not None else None,
            "env": run_env,
        }
        if os.name == "nt":
            popen_kwargs["startupinfo"] = _build_startupinfo(hide_window=True)
            popen_kwargs["creationflags"] = _creation_flags()
        else:
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen([str(x) for x in cmd], **popen_kwargs)
        raw_out, _ = proc.communicate(timeout=timeout_s)
        return ProcResult(
            returncode=int(proc.returncode or 0),
            stdout=decode_process_bytes(raw_out),
            timed_out=False,
        )
    except subprocess.TimeoutExpired as exc:
        if proc is not None:
            kill_windows_process_tree(proc.pid)
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except Exception:
                pass
        partial = exc.stdout if isinstance(exc.stdout, bytes) else b""
        return ProcResult(returncode=-9, stdout=decode_process_bytes(partial), timed_out=True)
    finally:
        if proc is not None and proc.stdout is not None:
            try:
                proc.stdout.close()
            except Exception:
                pass


class ManagedProcess:
    """
    Context-managed long-running external process launcher with dedicated line-streaming thread,
    optional log file teeing, and guaranteed Windows + WSL process-tree cleanup.
    """

    def __init__(
        self,
        cmd: list[str],
        *,
        cwd: str | Path | None = None,
        env: dict[str, str] | None = None,
        clean_env: bool = False,
        log_file: str | Path | None = None,
        on_line: Callable[[str], None] | None = None,
        new_console: bool = False,
        wsl_exe: str | None = None,
        wsl_distro: str | None = None,
        wsl_user: str = "root",
        wsl_case_path: str | None = None,
    ):
        self.cmd = [str(x) for x in cmd]
        self.cwd = str(cwd) if cwd is not None else None
        self.env = env
        self.clean_env = bool(clean_env)
        self.log_file = Path(log_file) if log_file is not None else None
        self.on_line = on_line
        self.new_console = new_console
        self.wsl_exe = wsl_exe
        self.wsl_distro = wsl_distro
        self.wsl_user = wsl_user
        self.wsl_case_path = wsl_case_path

        self._proc: subprocess.Popen | None = None
        self._reader_thread: threading.Thread | None = None
        self._log_fh = None
        self._lines: list[str] = []
        self._lock = threading.Lock()
        self._terminated = False

    def __enter__(self) -> "ManagedProcess":
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def start(self) -> None:
        ensure_valid_stdio()
        run_env = sanitize_external_env(self.env, clean_env=self.clean_env)

        if self.log_file is not None:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            self._log_fh = open(self.log_file, "w", encoding="utf-8", errors="replace")

        popen_kwargs: dict = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE if not self.new_console else subprocess.DEVNULL,
            "stderr": subprocess.STDOUT if not self.new_console else subprocess.DEVNULL,
            "close_fds": True,
            "cwd": self.cwd,
            "env": run_env,
        }
        if os.name == "nt":
            popen_kwargs["startupinfo"] = _build_startupinfo(hide_window=not self.new_console)
            popen_kwargs["creationflags"] = _creation_flags(new_console=self.new_console)
        else:
            popen_kwargs["start_new_session"] = True

        self._proc = subprocess.Popen(self.cmd, **popen_kwargs)

        if not self.new_console and self._proc.stdout is not None:
            self._reader_thread = threading.Thread(
                target=self._reader_loop,
                name="KaioScaleProcReader",
                daemon=True,
            )
            self._reader_thread.start()

    def _reader_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        pipe = self._proc.stdout
        try:
            while True:
                raw_line = pipe.readline()
                if not raw_line:
                    break
                text = decode_process_bytes(raw_line).rstrip("\r\n")
                with self._lock:
                    fh = self._log_fh
                    if fh is not None:
                        try:
                            fh.write(text + "\n")
                            fh.flush()
                        except Exception:
                            pass
                    if text.strip():
                        self._lines.append(text.strip())
                if text.strip() and self.on_line is not None:
                    try:
                        self.on_line(text.strip())
                    except Exception:
                        pass
        except Exception:
            pass

    def drain_lines(self) -> list[str]:
        """Atomically pop all newly buffered output lines collected by the reader thread."""
        with self._lock:
            out = list(self._lines)
            self._lines.clear()
            return out

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    def poll(self) -> int | None:
        return self._proc.poll() if self._proc is not None else 0

    @property
    def returncode(self) -> int:
        if self._proc is None:
            return -1
        rc = self._proc.poll()
        return int(rc) if rc is not None else -1

    def wait(self, timeout_s: float | None = None) -> int:
        if self._proc is None:
            return -1
        rc = self._proc.wait(timeout=timeout_s)
        if self._reader_thread is not None:
            self._reader_thread.join(timeout=1.5)
        return int(rc)

    def terminate_tree(self) -> None:
        """Stop the entire process tree (both inside WSL for the active case and on Windows)."""
        with self._lock:
            if self._terminated:
                return
            self._terminated = True
        if self.wsl_distro and self.wsl_case_path:
            kill_wsl_case_processes(self.wsl_exe, self.wsl_distro, self.wsl_case_path, wsl_user=self.wsl_user)
        if self._proc is not None and self._proc.poll() is None:
            kill_windows_process_tree(self._proc.pid)
            try:
                self._proc.kill()
            except Exception:
                pass
            try:
                self._proc.wait(timeout=3.0)
            except Exception:
                pass

    def close(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self.terminate_tree()
        if self._reader_thread is not None and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=1.5)
        if self._proc is not None and self._proc.stdout is not None:
            try:
                self._proc.stdout.close()
            except Exception:
                pass
        with self._lock:
            fh = self._log_fh
            self._log_fh = None
        if fh is not None:
            try:
                fh.flush()
                fh.close()
            except Exception:
                pass


def spawn_detached_powershell(ps_script: Path) -> None:
    """
    Spawn a detached hidden PowerShell updater process safely with zero handle inheritance.
    """
    ensure_valid_stdio()
    creation = _creation_flags(detached_group=True)
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-WindowStyle",
            "Hidden",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ps_script),
        ],
        creationflags=creation,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=str(ps_script.parent),
        close_fds=True,
    )


def spawn_detached_shell_script(sh_script: Path) -> None:
    """
    Spawn a detached POSIX shell updater process cleanly on macOS/Linux (`start_new_session=True`).
    """
    ensure_valid_stdio()
    subprocess.Popen(
        ["/bin/bash", str(sh_script)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=str(sh_script.parent),
        close_fds=True,
        start_new_session=True,
    )


class _SafeSubprocessShim:
    """
    Drop-in adapter routing `.check_output()` and `.run()` strictly through `run_external()`
    (never stdlib `subprocess` directly), preserving backward compatibility with existing unit test monkeypatches.
    """

    CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    DEVNULL = subprocess.DEVNULL

    @staticmethod
    def check_output(cmd, *, timeout: float = 15.0, **_kwargs) -> str:
        res = run_external(list(cmd), timeout_s=float(timeout))
        if res.returncode != 0:
            raise subprocess.CalledProcessError(res.returncode, cmd, output=res.stdout)
        return res.stdout

    @staticmethod
    def run(cmd, *, timeout: float = 30.0, **_kwargs) -> ProcResult:
        return run_external(list(cmd), timeout_s=float(timeout))


SAFE_SUBPROCESS_SHIM = _SafeSubprocessShim()
