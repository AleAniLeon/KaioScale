"""
Automated Loopback HTTP + Ed25519 Cryptographic OTA Updater Test Suite.
Tests SemVer comparison, valid Ed25519 manifest signature verification,
tampered manifest/binary rejection, real HTTP download, SHA-256 verification,
and Windows PowerShell self-apply script generation cleanly without network calls.
"""
import base64
import functools
import hashlib
import http.server
import json
import os
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.core.version import is_newer_version, is_ota_configured, get_ota_manifest_url
from src.core.updater import (
    build_signing_payload,
    verify_manifest_signature,
    fetch_update_manifest,
    download_and_verify_package,
    build_apply_update_script,
)


def _gen_ephemeral_keys():
    sk = Ed25519PrivateKey.generate()
    pk_pem = sk.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return sk, pk_pem


def test_semver_comparisons():
    assert is_ota_configured() is True
    assert get_ota_manifest_url() == "https://github.com/AleAniLeon/KaioScale/releases/latest/download/latest.json"
    assert is_newer_version("1.0.1", "1.0.0") is True
    assert is_newer_version("1.1.0", "1.0.9") is True
    assert is_newer_version("2.0.0", "1.9.9") is True
    assert is_newer_version("3.0.0-beta.1", "2.1.4") is True
    assert is_newer_version("3.0.0-beta.2", "3.0.0-beta.1") is True
    assert is_newer_version("3.0.0", "3.0.0-beta.1") is True
    assert is_newer_version("3.0.0-beta.1", "3.0.0-beta.1") is False
    assert is_newer_version("3.0.0-beta.1", "3.0.0") is False
    assert is_newer_version("1.0.0", "1.0.0") is False
    assert is_newer_version("0.9.9", "1.0.0") is False


def test_ota_ed25519_loopback_flow(tmp_path):
    sk, pk_pem = _gen_ephemeral_keys()
    srv_dir = tmp_path / "server"
    srv_dir.mkdir()

    # Build a sample patch ZIP and sample installer file
    patch_zip = srv_dir / "KaioScale_Patch_v99.0.0.zip"
    with zipfile.ZipFile(patch_zip, "w") as zf:
        zf.writestr("assets/ota_test_marker.txt", "KaioScale OTA v99.0.0 verified")
    setup_bin = srv_dir / "KaioScale_Setup.exe"
    setup_bin.write_bytes(b"FAKE_SETUP_BINARY_BYTES_" * 200)

    def _sha(p: Path):
        data = p.read_bytes()
        return hashlib.sha256(data).hexdigest(), len(data)

    s_sha, s_sz = _sha(setup_bin)
    p_sha, p_sz = _sha(patch_zip)

    # Start loopback HTTP server on random ephemeral port
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(srv_dir))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    thr = threading.Thread(target=httpd.serve_forever, daemon=True)
    thr.start()

    try:
        base_url = f"http://127.0.0.1:{port}"
        manifest = {
            "app": "KaioScale",
            "version": "99.0.0",
            "released_at": "2026-12-15",
            "notes_it": "Test OTA automatico v99.0.0",
            "setup": {"filename": "KaioScale_Setup.exe", "url": f"{base_url}/KaioScale_Setup.exe", "sha256": s_sha, "size": s_sz},
            "patch": {"filename": patch_zip.name, "url": f"{base_url}/{patch_zip.name}", "sha256": p_sha, "size": p_sz},
        }
        sig = sk.sign(build_signing_payload(manifest))
        manifest["signature_ed25519"] = base64.b64encode(sig).decode("ascii")
        (srv_dir / "latest.json").write_text(json.dumps(manifest), encoding="utf-8")

        # 1. Fetch & verify valid manifest
        chk = fetch_update_manifest(f"{base_url}/latest.json", pub_pem_bytes=pk_pem)
        assert chk["ok"] is True
        assert chk["update_available"] is True
        assert chk["remote_version"] == "99.0.0"

        # 2. Tamper check: altering sha256 or version in manifest MUST fail Ed25519 signature!
        bad_manifest = dict(manifest)
        bad_manifest["version"] = "9.9.9"
        assert verify_manifest_signature(bad_manifest, pub_pem_bytes=pk_pem) is False

        # 3. Download & SHA-256 verify valid delta patch ZIP
        dl_dir = tmp_path / "client_dl"
        dl_patch = download_and_verify_package(manifest["patch"], dest_dir=dl_dir)
        assert dl_patch.exists() and dl_patch.read_bytes() == patch_zip.read_bytes()

        # 4. Tamper binary file on server -> SHA-256 check MUST reject corrupted download!
        bad_pkg = dict(manifest["patch"])
        bad_pkg["sha256"] = "0" * 64
        failed = False
        try:
            download_and_verify_package(bad_pkg, dest_dir=tmp_path / "client_bad")
        except ValueError:
            failed = True
        assert failed is True

        # 5. Build self-updater PowerShell script for both setup_exe and delta_zip
        install_dir = tmp_path / "AppInstall"
        install_dir.mkdir()
        ps1 = build_apply_update_script(
            "setup_exe", dl_patch, install_dir, wait_pid=os.getpid(), log_path=tmp_path / "ota1.log"
        )
        ps1_txt = ps1.read_text(encoding="utf-8")
        assert "/VERYSILENT" in ps1_txt and "/TASKS=" in ps1_txt and "/DIR=" in ps1_txt
        ps2 = build_apply_update_script(
            "delta_zip", dl_patch, install_dir, wait_pid=os.getpid(), log_path=tmp_path / "ota2.log"
        )
        ps2_txt = ps2.read_text(encoding="utf-8")
        assert "Expand-Archive" in ps2_txt
        assert "ROLLBACK COMPLETED" in ps2_txt

        # Verify PowerShell parser finds zero syntax errors in both generated scripts
        ast_chk = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                (
                    "$e1=$null;$e2=$null;"
                    f"[void][System.Management.Automation.Language.Parser]::ParseFile('{str(ps1)}',[ref]$null,[ref]$e1);"
                    f"[void][System.Management.Automation.Language.Parser]::ParseFile('{str(ps2)}',[ref]$null,[ref]$e2);"
                    "if ($e1.Count -gt 0 -or $e2.Count -gt 0) { exit 1 }"
                ),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert ast_chk.returncode == 0, ast_chk.stderr
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_ota_real_detached_self_update_and_relaunch(tmp_path):
    """
    End-to-end live Windows test of launch_detached_updater + apply_ota_update.ps1:
      - Spawns a mock parent app process holding an active process PID & exiting via os._exit(0)
      - Verifies detached PowerShell survives parent exit (NO DETACHED_PROCESS bug!)
      - Verifies delta ZIP extracts cleanly, rotates old binary, overwrites assets + binary,
        writes ota_apply.log, and relaunches the updated target automatically.
    """
    app_dir = tmp_path / "KaioScale App With Spaces"
    app_dir.mkdir()
    (app_dir / "assets").mkdir()
    mock_exe = app_dir / "KaioScale.exe"
    mock_exe.write_bytes(b"OLD_BINARY_V102")
    (app_dir / "assets" / "ota_test_marker.txt").write_text("OLD_V102", encoding="utf-8")

    # Updated payload inside verified ZIP
    patch_zip = tmp_path / "KaioScale_Patch_v1.0.4.zip"
    relaunch_marker = tmp_path / "relaunch_ok.txt"
    relaunch_cmd = app_dir / "relaunch_verify.cmd"
    # Placeholder cmd before update; overwritten by ZIP
    relaunch_cmd.write_text("@echo off\necho OLD\n", encoding="utf-8")

    with zipfile.ZipFile(patch_zip, "w") as zf:
        zf.writestr("KaioScale.exe", b"NEW_BINARY_V104_UPDATED")
        zf.writestr("assets/ota_test_marker.txt", "NEW_V104_APPLIED")
        zf.writestr(
            "relaunch_verify.cmd",
            f'@echo off\r\necho RELAUNCHED_V104> "{relaunch_marker}"\r\n',
        )

    log_file = tmp_path / "logs" / "ota_apply.log"

    # Spawn a mock KaioScale child process that schedules launch_detached_updater then calls os._exit(0)
    child_code = (
        "import os, sys; from pathlib import Path; "
        f"sys.path.insert(0, {repr(str(ROOT))}); "
        "from src.core.updater import build_apply_update_script, launch_detached_updater; "
        f"ps = build_apply_update_script('delta_zip', Path({repr(str(patch_zip))}), Path({repr(str(app_dir))}), "
        f"os.getpid(), relaunch_exe=Path({repr(str(relaunch_cmd))}), log_path=Path({repr(str(log_file))})); "
        "launch_detached_updater(ps); "
        "os._exit(0)"
    )
    res = subprocess.run([sys.executable, "-c", child_code], capture_output=True, text=True, timeout=15)
    assert res.returncode == 0, res.stderr

    # Poll up to 12s for detached PowerShell to finish updating & relaunching
    deadline = time.time() + 12.0
    while time.time() < deadline:
        if relaunch_marker.exists() and (app_dir / "assets" / "ota_test_marker.txt").read_text(encoding="utf-8") == "NEW_V104_APPLIED":
            break
        time.sleep(0.2)

    assert log_file.exists(), "Detached updater never ran (ota_apply.log missing!)"
    log_txt = log_file.read_text(encoding="utf-8")
    assert "OTA update finished cleanly." in log_txt, log_txt
    assert mock_exe.read_bytes() == b"NEW_BINARY_V104_UPDATED"
    assert (app_dir / "assets" / "ota_test_marker.txt").read_text(encoding="utf-8") == "NEW_V104_APPLIED"
    assert relaunch_marker.exists() and "RELAUNCHED_V104" in relaunch_marker.read_text(encoding="utf-8")
