# KaioScale

**Open-source desktop CAD metrology, automated OpenFOAM v2412 multiphase CFD, and race-lap simulation suite for UIM Formula 125 Hydro GP surface-piercing propellers.**

[![License: MIT](https://img.shields.io/badge/License-MIT-2D7869.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-4B6773.svg)](https://www.python.org/)
[![OpenFOAM v2412](https://img.shields.io/badge/CFD-OpenFOAM%20v2412%20(external%20GPLv3)-357F5E.svg)](https://www.openfoam.com/)

---

## Highlights (v2.0.1)

- **Easy & Pro Modes (`Easy | Pro`):** First-launch welcome flow and a 3-step guided **Easy Mode** (*Choose Propeller → UIM F125 Scenario → Simplified Results*) alongside full **Pro Mode**, sharing the exact same calibrated physics engine while preserving custom Pro parameters.
- **Liquid Glass UI & 3 Curated Themes (`src/ui/design_tokens.py`, `src/ui/glass_engine.py`):** Default warm **Pietra & Salvia** (stone + sea-glass sage) plus **Oceano** and **Grafite** themes (Light & Dark, WCAG AA verified). Live top-bar **Liquid Glass** popover with Transparency (`0–100%`), Blur, Effects Intensity, Auto-60fps Quality governor, adaptive high-transparency contrast, optical `≤ 1 px` centering across `100–200%` DPI, and `Riduci movimento`.
- **3D CAD Import, GPU Viewport & Metrology (`src/geometry/`, `src/ui/widgets/prop_3d_viewer.py`):** Reads `.stp` / `.step` / `.stl` via OpenCascade (`OCP`), canonicalizes orientation (`+Z` forward, LH `ω < 0`), extracts `D`, `EAR`, `0.7R` entry/chord/cup pitch, rake, TE thickness, and unconditionally plugs the hub bore (`close_hub_bore=True`) before CFD meshing. Native Windows OpenGL viewport with orbit inertia, pan, cursor-centered zoom, touchpad gestures, and mouse-reactive ambient lighting.
- **Automated OpenFOAM v2412 Multiphase CFD (`src/cfd/`):** Transient `interFoam` VOF air/water + `kOmegaSST` + dynamically sized `cyclicAMI` + MPI `scotch` across customizable A–E operating matrices with SHA-256 cache, live residuals, and pause/resume.
- **Calibrated Race-Lap & Hydraulic Lift Simulator (`src/physics/`):** Full UIM F125 `1171.2 m` oval lap (two left buoys up to `1.52 g` or custom ovals), `0–120 km/h` and `65–120 km/h` launch with vs. without `-45 mm` hydraulic lift, choppy-water aeration losses, and automatic engineering diagnosis.
- **100% Free & Offline-Ready:** Zero registration, zero local keys, zero activation locks. All exports (`.stl`, A4 `.pdf`, `.csv`, `.json`) are unlocked out of the box.

---

## Download Prebuilt Windows Installer

Download the latest signed Windows installer (`KaioScale_Setup.exe`) from [**GitHub Releases**](https://github.com/AleAniLeon/KaioScale/releases/latest).

> Optional OTA updates are cryptographically verified via Ed25519 + SHA-256 and never block offline startup.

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
