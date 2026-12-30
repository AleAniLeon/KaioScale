"""
KaioScale Maintainer OTA Release Pipeline:
  1. Bumps APP_VERSION / OTA_GITHUB_REPO in src/core/version.py and MyAppVersion in installer/KaioScale.iss
  2. Runs full automated test suite (tests/test_validation.py + tests/test_ota.py)
  3. Compiles native closed-source binary via Nuitka (with ccache)
  4. Compiles Inno Setup installer KaioScale_Setup.exe + compact delta patch ZIP
  5. Generates & signs canonical `latest.json` using offline Ed25519 private key
  6. ONLY when `--publish` is explicitly passed (after user confirmation in chat!), uploads
     exclusively the compiled binary assets (`latest.json`, `KaioScale_Setup.exe`, `KaioScale_Patch_vX.Y.Z.zip`)
     to GitHub Releases (never uploading any Python source files).
"""
import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.core.updater import build_signing_payload, verify_manifest_signature
from src.core.version import APP_RELEASE_NAME

VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"
ISCC_CANDIDATES = [
    Path.home() / "AppData" / "Local" / "Programs" / "Inno Setup 6" / "ISCC.exe",
    Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
]
DEFAULT_PRIV_KEY = Path.home() / ".kaioscale_signing" / "ota_ed25519_private.pem"


def sha256_file(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest().lower(), size


def update_version_and_repo(new_version: str, repo_slug: str | None = None) -> None:
    ver_file = ROOT / "src" / "core" / "version.py"
    txt = ver_file.read_text(encoding="utf-8")
    txt = re.sub(r'APP_VERSION\s*=\s*"[^"]+"', f'APP_VERSION = "{new_version}"', txt)
    if repo_slug:
        txt = re.sub(r'OTA_GITHUB_REPO\s*=\s*"[^"]+"', f'OTA_GITHUB_REPO = "{repo_slug}"', txt)
    ver_file.write_text(txt, encoding="utf-8")

    iss_file = ROOT / "installer" / "KaioScale.iss"
    itxt = iss_file.read_text(encoding="utf-8")
    itxt = re.sub(r'#define\s+MyAppVersion\s+"[^"]+"', f'#define MyAppVersion "{new_version}"', itxt)
    iss_file.write_text(itxt, encoding="utf-8")


def create_delta_patch_zip(dist_dir: Path, out_zip: Path) -> Path:
    """
    Create complete OTA patch containing updated KaioScale.exe, assets (incl. Inter font),
    docs, installer scripts, and new v2.0 runtime libraries (pyqtgraph, Qt6Svg/OpenGL, PySide6 plugins)
    while excluding static 264 MB OpenCascade/VTK DLLs already installed on client PCs.
    """
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        exe_p = dist_dir / "KaioScale.exe"
        zf.write(exe_p, "KaioScale.exe")
        # Include new/updated root Qt6 + SQLite runtime binaries for delta upgrades from v2.x
        for dll_name in (
            "qt6svg.dll",
            "qt6opengl.dll",
            "qt6openglwidgets.dll",
            "qt6pdf.dll",
            "qt6test.dll",
            "sqlite3.dll",
            "_sqlite3.pyd",
        ):
            dp = dist_dir / dll_name
            if dp.exists():
                zf.write(dp, dll_name)
        for sub in ("assets", "docs", "cryptography", "pyqtgraph", "PySide6", "sqlite3"):
            base = dist_dir / sub
            if base.exists():
                for fp in base.rglob("*"):
                    if fp.is_file() and not fp.name.endswith(".py"):
                        zf.write(fp, str(Path(sub) / fp.relative_to(base)))
        for ps_name in ("setup_openfoam_windows.ps1", "setup_wsl_openfoam.ps1"):
            ps_setup = ROOT / "installer" / ps_name
            if ps_setup.exists():
                zf.write(ps_setup, f"installer/{ps_name}")
    return out_zip


def sign_manifest(manifest: dict, priv_key_path: Path) -> dict:
    sk = serialization.load_pem_private_key(priv_key_path.read_bytes(), password=None)
    if not isinstance(sk, Ed25519PrivateKey):
        raise ValueError("Private signing key must be Ed25519")
    payload = build_signing_payload(manifest)
    sig = sk.sign(payload)
    out = dict(manifest)
    out["signature_ed25519"] = base64.b64encode(sig).decode("ascii")
    pub_bytes = (ROOT / "assets" / "ota_public_key.pem").read_bytes()
    if not verify_manifest_signature(out, pub_pem_bytes=pub_bytes):
        raise RuntimeError("Self-check signature verification failed!")
    return out


def main():
    ap = argparse.ArgumentParser(description="KaioScale Signed OTA Release Pipeline")
    ap.add_argument("--version", required=True, help="Target version e.g. 1.0.1")
    ap.add_argument("--repo", required=True, help="GitHub OWNER/REPO e.g. owner/KaioScale")
    ap.add_argument("--notes", default="Aggiornamento e miglioramenti stabilità KaioScale.", help="Italian changelog notes")
    ap.add_argument("--skip-build", action="store_true", help="Reuse current dist/main.dist without Nuitka rebuild")
    ap.add_argument("--publish", action="store_true", help="Actually upload release assets to GitHub Releases via gh")
    args = ap.parse_args()

    update_version_and_repo(args.version, args.repo)
    print(f"[1/6] Versione impostata a v{args.version} (repo: {args.repo})")

    # Step 2: Run full test suite
    rc = subprocess.run([str(VENV_PY), "-m", "pytest", "tests/", "-v"], cwd=str(ROOT)).returncode
    if rc != 0:
        raise SystemExit("[ERRORE] Test falliti! Rilascio interrotto.")

    # Step 3: Nuitka build into isolated dist_release so open dist/main.dist/KaioScale.exe never blocks build!
    rel_dist_base = ROOT / "dist_release"
    dist_main = rel_dist_base / "main.dist"
    if not args.skip_build:
        rc = subprocess.run([str(VENV_PY), "build/build_nuitka.py", "--dist-dir", str(rel_dist_base)], cwd=str(ROOT)).returncode
        if rc != 0:
            raise SystemExit("[ERRORE] Compilazione Nuitka fallita.")

    assert (dist_main / "KaioScale.exe").exists(), "Missing compiled KaioScale.exe"
    assert len(list(dist_main.rglob("*.py"))) == 0, "Closed-source violation: .py files inside main.dist!"

    # Clean transient files & stray Windows Resource Editor .tmp files before packaging
    for rem in ("ui_settings.json", "logs", "exports", "cache", "cfd_cases", "updates"):
        p = dist_main / rem
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.is_file():
            p.unlink(missing_ok=True)
    for tmpf in dist_main.glob("*.tmp"):
        tmpf.unlink(missing_ok=True)

    # Step 4: Inno Setup Installer + Delta Patch ZIP
    iscc = next((p for p in ISCC_CANDIDATES if p.exists()), None)
    if not iscc:
        w_iscc = shutil.which("ISCC") or shutil.which("iscc")
        if w_iscc:
            iscc = Path(w_iscc)
    if not iscc:
        raise SystemExit("ISCC.exe non trovato!")
    rc = subprocess.run([str(iscc), f"/DDistDir={dist_main}", str(ROOT / "installer" / "KaioScale.iss")], cwd=str(ROOT)).returncode
    if rc != 0:
        raise SystemExit("Inno Setup compilazione fallita.")

    stage = ROOT / "Output" / f"ota_release_v{args.version}"
    stage.mkdir(parents=True, exist_ok=True)

    setup_src = ROOT / "Output" / "KaioScale_Setup.exe"
    setup_dst = stage / "KaioScale_Setup.exe"
    shutil.copy2(setup_src, setup_dst)

    patch_name = f"KaioScale_Patch_v{args.version}.zip"
    patch_dst = create_delta_patch_zip(dist_main, stage / patch_name)

    setup_sha, setup_sz = sha256_file(setup_dst)
    patch_sha, patch_sz = sha256_file(patch_dst)

    tag = f"v{args.version}"
    dl_base = f"https://github.com/{args.repo}/releases/download/{tag}"

    manifest = {
        "app": "KaioScale",
        "release_name": APP_RELEASE_NAME,
        "version": args.version,
        "tag": tag,
        "released_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "notes_it": args.notes,
        "setup": {
            "filename": "KaioScale_Setup.exe",
            "url": f"{dl_base}/KaioScale_Setup.exe",
            "sha256": setup_sha,
            "size": setup_sz,
        },
        "patch": {
            "filename": patch_name,
            "url": f"{dl_base}/{patch_name}",
            "sha256": patch_sha,
            "size": patch_sz,
        },
    }
    signed = sign_manifest(manifest, DEFAULT_PRIV_KEY)
    manifest_path = stage / "latest.json"
    manifest_path.write_text(json.dumps(signed, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[5/6] Pacchetto OTA firmato pronto in: {stage}")

    if not args.publish:
        print("[HOLD] --publish non passato: in attesa della conferma esplicita dell'utente prima di pubblicare.")
        return

    gh = shutil.which("gh")
    if not gh and Path(r"C:\Program Files\GitHub CLI\gh.exe").exists():
        gh = r"C:\Program Files\GitHub CLI\gh.exe"
    if not gh:
        raise SystemExit("GitHub CLI ('gh') non installata! Installala con winget e autentica con 'gh auth login'.")

    # Upload strictly compiled binaries + latest.json (zero source code pushed!)
    subprocess.run([gh, "release", "delete", tag, "--repo", args.repo, "--yes"], check=False)
    subprocess.run(
        [
            gh, "release", "create", tag,
            str(manifest_path), str(setup_dst), str(patch_dst),
            "--repo", args.repo,
            "--title", f"{APP_RELEASE_NAME} ({tag})",
            "--notes", args.notes,
            "--latest",
        ],
        check=True,
    )
    print(f"[6/6] RILASCIATO OTA LIVE su GitHub Releases: https://github.com/{args.repo}/releases/tag/{tag}")


if __name__ == "__main__":
    main()
