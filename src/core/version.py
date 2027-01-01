"""
KaioScale Application Semantic Version & OTA GitHub Releases Feed Coordinates.
"""
import os
import re

APP_VERSION = "4.0.0-beta.3"
APP_RELEASE_NAME = "KAIOSCALE V4 BETA — AI POWERED"
APP_VERSION_SHORT = "v4.0b"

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
    """
    Parse SemVer strings including pre-release tags (e.g. `3.0.0-beta.1`):
      - Final releases (`3.0.0`) sort ABOVE pre-releases (`3.0.0-beta.1`).
      - Pre-releases sort by stage (`alpha` < `beta` < `rc`) then numeric suffix.
      - Compatible with older clients whose numeric parser treats `3.0.0-beta.1` as `(3, 0, 0, 1) > (2, 1, 4)`.
    """
    s = str(ver or "0.0.0").strip().lstrip("vV")
    core, sep, pre = s.partition("-")
    core_nums = [int(n) for n in re.findall(r"\d+", core)[:3]]
    while len(core_nums) < 3:
        core_nums.append(0)
    if not sep or not pre:
        return (core_nums[0], core_nums[1], core_nums[2], 1, 0, 0)
    pre_low = pre.lower()
    stage = 0
    if "rc" in pre_low:
        stage = 3
    elif "beta" in pre_low or "b" in pre_low:
        stage = 2
    elif "alpha" in pre_low or "a" in pre_low:
        stage = 1
    pre_nums = [int(n) for n in re.findall(r"\d+", pre_low)[:1]]
    pre_num = pre_nums[0] if pre_nums else 0
    return (core_nums[0], core_nums[1], core_nums[2], 0, stage, pre_num)


def is_newer_version(remote_ver: str, current_ver: str = APP_VERSION) -> bool:
    return parse_semver(remote_ver) > parse_semver(current_ver)
