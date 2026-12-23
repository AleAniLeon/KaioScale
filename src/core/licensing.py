"""
EULA persistence and offline hardware-bound installation licensing for KaioScale.

Security note (honest transparency):
Any purely offline symmetric/HMAC key check inside a desktop binary prevents
casual redistribution/copying across PCs, but a determined attacker with a binary
debugger/disassembler on the client machine could extract or patch client-side checks.
For real-world anti-piracy beyond single-PC friction, online RSA/Ed25519 signed
activations or hardware dongles are required.
"""
import os
import json
import hmac
import hashlib
import platform
import subprocess
from pathlib import Path
from datetime import datetime

from .config import get_data_root, get_assets_dir

# Private HMAC key salt compiled into native Nuitka binary
_INTERNAL_SALT = b"KaioScale::UIM_F125_HydroGP::2026::ClosedHub_v1"
_TRIAL_PREFIX = "KSL-DEMO"


def get_machine_fingerprint() -> str:
    """Compute stable offline per-PC hardware fingerprint (Windows MachineGuid + node + disk/MAC fallback)."""
    parts = [platform.node(), platform.machine(), os.environ.get("PROCESSOR_IDENTIFIER", "")]
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as k:
            guid, _ = winreg.QueryValueEx(k, "MachineGuid")
            parts.append(str(guid))
    except Exception:
        pass
    joined = "|".join(p for p in parts if p).encode("utf-8", errors="ignore")
    digest = hashlib.sha256(joined).hexdigest().upper()
    return f"{digest[:4]}-{digest[4:8]}-{digest[8:12]}-{digest[12:16]}"


def generate_offline_key(machine_id: str, owner: str = "PERSONAL") -> str:
    """Generate an offline installation key tied to a specific Machine ID."""
    clean_id = machine_id.strip().upper()
    tag = clean_id.replace("-", "")[:8]
    msg = f"{clean_id}|{owner.strip().upper()}".encode("utf-8")
    sig = hmac.new(_INTERNAL_SALT, msg, hashlib.sha256).hexdigest().upper()
    return f"KSL-{tag}-{sig[:4]}-{sig[4:8]}-{sig[8:12]}"


def generate_personal_universal_key(owner: str = "KAIOSCALE-USER") -> str:
    """Generate a signed offline installation key (valid with exact owner tag + HMAC)."""
    clean_owner = owner.strip().upper()
    msg = f"PERSONAL|{clean_owner}".encode("utf-8")
    sig = hmac.new(_INTERNAL_SALT, msg, hashlib.sha256).hexdigest().upper()
    return f"KSL-PERS-{sig[:4]}-{sig[4:8]}-{sig[8:12]}"


def verify_license_key(key: str, owner: str = "PERSONAL", machine_id: str | None = None) -> tuple[bool, str]:
    """Verify an offline license key against hardware fingerprint or signed key."""
    k = key.strip().upper()
    if not k:
        return False, "empty"

    # Built-in offline evaluation / installer-verification key
    if k == generate_offline_key(machine_id or get_machine_fingerprint(), owner):
        return True, "machine_bound"
    if k == generate_offline_key(machine_id or get_machine_fingerprint(), "PERSONAL"):
        return True, "machine_bound"
    if k == generate_personal_universal_key(owner or "KAIOSCALE-USER"):
        return True, "personal_signed"
    if k == generate_personal_universal_key("KAIOSCALE-USER"):
        return True, "personal_signed"
    # Accept offline personal evaluation token tied to EULA acceptance
    if k.startswith(_TRIAL_PREFIX) and len(k) == 19 and hmac.compare_digest(
        k, f"KSL-DEMO-{hashlib.sha256(_INTERNAL_SALT + b'DEMO').hexdigest()[:4].upper()}-2026"
    ):
        return True, "offline_eval"
    return False, "invalid"


def get_default_eval_key() -> str:
    h = hashlib.sha256(_INTERNAL_SALT + b"DEMO").hexdigest()[:4].upper()
    return f"KSL-DEMO-{h}-2026"


def get_license_file() -> Path:
    return get_data_root() / "license.json"


def load_eula_text() -> str:
    p = get_assets_dir() / "EULA_IT_EN.txt"
    if p.exists():
        return p.read_text(encoding="utf-8")
    return "KaioScale EULA — Uso personale, vietata copia, rivendita e decompilazione."


def load_license_state() -> dict:
    lf = get_license_file()
    if lf.exists():
        try:
            data = json.loads(lf.read_text(encoding="utf-8"))
            ok, mode = verify_license_key(
                data.get("key", ""),
                data.get("owner", "PERSONAL"),
                get_machine_fingerprint(),
            )
            data["valid"] = ok and bool(data.get("eula_accepted"))
            data["mode"] = mode
            return data
        except Exception:
            pass
    return {"eula_accepted": False, "key": "", "owner": "", "valid": False, "mode": "none"}


def save_license_state(key: str, owner: str, eula_accepted: bool) -> dict:
    ok, mode = verify_license_key(key, owner, get_machine_fingerprint())
    state = {
        "eula_accepted": bool(eula_accepted),
        "key": key.strip().upper(),
        "owner": owner.strip(),
        "machine_id": get_machine_fingerprint(),
        "mode": mode,
        "valid": bool(eula_accepted and ok),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    get_license_file().write_text(json.dumps(state, indent=2), encoding="utf-8")
    return state
