"""
KaioScale Application Semantic Version & OTA GitHub Releases Feed Coordinates.
"""
import os
import re

APP_VERSION = "2.0.1"

# Dedicated GitHub repository hosting ONLY compiled binary Releases + latest.json (zero Python sources).
# Replaced automatically by release/release_ota.py when configured, or overridden via KAIOSCALE_OTA_REPO.
OTA_GITHUB_REPO = "AleAniLeon/KaioScale"


def get_ota_manifest_url() -> str:
    env_url = os.environ.get("KAIOSCALE_UPDATE_URL", "").strip()
    if env_url:
        return env_url
    repo = os.environ.get("KAIOSCALE_OTA_REPO", OTA_GITHUB_REPO).strip()
    return f"https://github.com/{repo}/releases/latest/download/latest.json"


def is_ota_configured() -> bool:
    url = get_ota_manifest_url()
    return bool(url) and "PENDING_GITHUB_OWNER" not in url


def parse_semver(ver: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", str(ver or "0.0.0"))
    parts = [int(n) for n in nums[:4]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer_version(remote_ver: str, current_ver: str = APP_VERSION) -> bool:
    return parse_semver(remote_ver) > parse_semver(current_ver)
