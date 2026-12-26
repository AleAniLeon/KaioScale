"""
Standalone Native Windows Compiler Build Script for KaioScale (Nuitka --standalone).
Produces a lean, fast self-contained Windows bundle with zero unused heavy dependencies.
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"


def build(dist_base: Path | None = None):
    dist_dir = dist_base or (ROOT / "dist")
    output_main = dist_dir / "main.dist"
    if output_main.exists():
        shutil.rmtree(output_main, ignore_errors=True)

    cmd = [
        str(VENV_PY),
        "-m",
        "nuitka",
        "--standalone",
        "--mingw64",
        f"--output-dir={dist_dir}",
        "--output-filename=KaioScale.exe",
        "--assume-yes-for-downloads",
        "--windows-console-mode=disable",
        "--enable-plugin=pyside6",
        f"--windows-icon-from-ico={ROOT / 'assets' / 'icon.ico'}",
        f"--include-data-dir={ROOT / 'assets'}=assets",
        f"--include-data-dir={ROOT / 'docs'}=docs",
        "--include-package=src",
        "--include-package=OCP",
        "--include-package=reportlab",
        "--include-package=cryptography",
        "--include-package=pyqtgraph",
        "--include-package=PySide6.QtSvg",
        "--include-package=PySide6.QtOpenGLWidgets",
        "--include-package=PySide6.QtOpenGL",
        "--include-qt-plugins=iconengines,imageformats",
        # Exclude unused heavy Qt/VTK/PyOpenGL/trimesh/scipy/numba backends to keep installer & OTA lean!
        "--nofollow-import-to=trimesh",
        "--nofollow-import-to=scipy",
        "--nofollow-import-to=numba",
        "--nofollow-import-to=llvmlite",
        "--nofollow-import-to=OpenGL",
        "--nofollow-import-to=glfw",
        "--nofollow-import-to=vtk",
        "--nofollow-import-to=vtkmodules",
        "--nofollow-import-to=trame",
        "--nofollow-import-to=casadi",
        "--nofollow-import-to=PySide6.QtWebEngineCore",
        "--nofollow-import-to=PySide6.QtWebEngineWidgets",
        "--nofollow-import-to=PySide6.QtWebEngineQuick",
        "--nofollow-import-to=PySide6.QtQuick",
        "--nofollow-import-to=PySide6.QtQml",
        "--nofollow-import-to=PySide6.Qt3DCore",
        "--nofollow-import-to=PySide6.Qt3DRender",
        "--nofollow-import-to=pytest",
        "--nofollow-import-to=IPython",
        str(ROOT / "src" / "main.py"),
    ]

    print("[NUITKA] Avvio compilazione nativa closed-source:", " ".join(cmd))
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    rc = subprocess.run(cmd, cwd=str(ROOT), env=env).returncode
    if rc != 0:
        raise SystemExit(f"Nuitka failed with exit code {rc}")

    # Copy vtk.libs required at runtime by cadquery-ocp (OCP/__init__.py calls os.add_dll_directory('vtk.libs'))
    vtk_libs_src = ROOT / ".venv" / "Lib" / "site-packages" / "vtk.libs"
    vtk_libs_dst = output_main / "vtk.libs"
    if vtk_libs_src.exists():
        if vtk_libs_dst.exists():
            shutil.rmtree(vtk_libs_dst, ignore_errors=True)
        shutil.copytree(vtk_libs_src, vtk_libs_dst)
        print(f"[OK] Copiato runtime OpenCascade VTK DLLs in {vtk_libs_dst}")

    # Assert strict closed-source invariant (no .py files shipped inside main.dist!)
    leaked_py = [str(p) for p in output_main.rglob("*.py")]
    if leaked_py:
        print(f"[CLEAN] Rimozione {len(leaked_py)} file .py residui da pacchetto compilato...")
        for lp in leaked_py:
            os.remove(lp)

    exe_path = output_main / "KaioScale.exe"
    assert exe_path.exists(), f"Missing built binary: {exe_path}"
    print(f"[OK] Compilazione Nuitka completata: {exe_path} ({exe_path.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist-dir", default=None, help="Output dist directory (default: D:/KaioScale/dist)")
    args = ap.parse_args()
    build(Path(args.dist_dir) if args.dist_dir else None)
