# KaioScale

**Open-source desktop CAD metrology, automated OpenFOAM v2412 multiphase CFD, and race-lap simulation suite for UIM Formula 125 Hydro GP surface-piercing propellers.**

[![License: MIT](https://img.shields.io/badge/License-MIT-2D7869.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-4B6773.svg)](https://www.python.org/)
[![OpenFOAM v2412](https://img.shields.io/badge/CFD-OpenFOAM%20v2412%20(external%20GPLv3)-357F5E.svg)](https://www.openfoam.com/)

---

## Highlights (KAIOSCALE V3 BETA — v3.0.0-beta.1)

- **Standalone `Telemetrie` Module (AiM MyChron 5 / 5S / 6):** Independent Race-Studio-style workspace in the left sidebar with native `.xrk`/`.xrz`, AiM `.csv`, `.gpx`, and `.ks_tel` parsers, Drag & Drop multi-file import, immutable original-file preservation, persistent SQLite + NPZ archive with folders/filters/rename/export, GPS-aligned multi-lap comparison, Delta-Time (`Δt`), S1/S2/S3 sector splits, synchronized 60 fps `pyqtgraph` charts, interactive GPS circuit map, and real OS Wi-Fi + Race Studio 3 / USB-C archive discovery.
- **Resilient OpenFOAM v2412 CFD Engine:** Sanitized external process environment, isolated per-run temp directories, per-point `.kaioscale_state.json` state tracking, verified-only checkpoint resume, bounded progressive-backoff recovery (`default` → `tcp_safe` → serial fallback), inactivity/total watchdogs, and strict post-run output integrity validation (blocking NaN/Inf/truncated runs).
- **Real Desktop Transparency (Windows 10/11):** Frameless translucent window (`DWMWA_SYSTEMBACKDROP_TYPE` on Windows 11 22H2+ / Acrylic on Windows 10 with drag/resize suspension), custom titlebar with Windows 11 Snap Layouts, 8-edge resize, live **Transparency / Desktop Blur / Tint** sliders, adaptive foreground contrast from exterior desktop luminance, and automatic opaque fallback when OS transparency effects are disabled or High Contrast is active.
- **Hardware-Accelerated Transparent 3D Viewport & Charts:** 4× MSAA OpenGL Offscreen-FBO propeller viewport (`alpha = 0`) and transparent `pyqtgraph` plots keeping frame times comfortably under `16.6 ms` (60 fps) even with heavy STEP meshes and 3-prop comparisons loaded.
- **Hardened OpenFOAM v2412 Runner (Fixed `[WinError 6]`):** Centralized external process launcher (`src/core/proc_launcher.py`) with safe stdio sanitization for console-less Windows GUI builds, UTF-8/UTF-16 decoding, literal WSL process-tree cleanup, strict write isolation inside `%LOCALAPPDATA%\KaioScale\runs`, interactive pre-flight checklist dialog, and non-blocking async cancel/pause.
- **Easy & Pro Modes (`Easy | Pro`):** First-launch welcome flow and a 3-step guided **Easy Mode** (*Choose Propeller → UIM F125 Scenario → Simplified Results*) alongside full **Pro Mode**, sharing the exact same calibrated physics engine while preserving custom Pro parameters.
- **Refined Liquid Glass UI & 3 Themes:** Default warm **Pietra & Salvia** plus **Oceano** and **Grafite** themes (Light & Dark, WCAG AA verified). Animated vector status glyphs on operating points A–E, uniform geometry mini-card baselines, zero clipping at `1280×720`, optical `≤ 1 px` centering across `100–200%` DPI, custom frosted dialogs throughout, and `Riduci movimento`.
- **100% Free & Offline-Ready:** Zero registration, zero local keys, zero activation locks. All exports (`.stl`, A4 `.pdf`, `.csv`, `.json`) are unlocked out of the box.

---

## Download Prebuilt Windows Installer

Download the latest Windows installer (`KaioScale_Setup.exe`) from [**GitHub Releases**](https://github.com/AleAniLeon/KaioScale/releases/latest).

> **Windows SmartScreen note:** The installer is not Authenticode EV-signed, so Windows may display *"Windows protected your PC"* on first launch (*More info → Run anyway*). Verify the published SHA-256 checksum on the release page before running. Optional OTA updates are cryptographically verified via Ed25519 + SHA-256 and never block offline startup.

---

## Run From Source

```powershell
git clone https://github.com/AleAniLeon/KaioScale.git
cd KaioScale
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m src.main
```

### Run Automated Tests (Physics, Geometry, Centering, Multi-DPI, OTA)
```powershell
pytest tests/ -v
```

---

## Physics & OpenFOAM Separation Notes

- **`interFoam` VOF (without phase-change cavitation):** Absolute torque (`Q`) and efficiency (`η`) at ~128 km/h are lower than full supercavitating lake operation; valid engineering comparisons are **relative A/B deltas** under identical closed-hub domain settings.
- **OpenFOAM GPLv3 Separation:** KaioScale bundles zero OpenFOAM source or binaries; OpenFOAM v2412 is installed separately from official ESI/OpenCFD sources on user request and invoked exclusively as an external CLI process.

---

## License

KaioScale is open-source software released under the [MIT License](LICENSE).
