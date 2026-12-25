# KaioScale

**Open-source desktop CAD metrology, automated OpenFOAM v2412 multiphase CFD, and race-lap simulation suite for UIM Formula 125 Hydro GP surface-piercing propellers.**

[![License: MIT](https://img.shields.io/badge/License-MIT-cyan.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![OpenFOAM v2412](https://img.shields.io/badge/CFD-OpenFOAM%20v2412%20(external%20GPLv3)-teal.svg)](https://www.openfoam.com/)

---

## What KaioScale Does

High-speed surface-piercing cleaver propellers (125–135+ km/h, ~50% disk submergence, hydraulic lift launch) are notoriously difficult to evaluate without manually chaining CAD tools, complex VOF sliding-mesh CFD setups, and separate boat-dynamics scripts.

**KaioScale** unifies the entire engineering workflow in a single Windows desktop application:

- **3D CAD Import, Alignment & Metrology (`src/geometry/`):** Reads `.stp` / `.step` / `.stl` via OpenCascade (`OCP`), automatically detects the shaft axis and canonicalizes orientation (`+Z` forward, LH rotation `ω < 0`), slices radial blade sections (`r/R = 0.22–0.98`), extracts `D`, `EAR`, entry/chord/cup pitch at `0.7R`, rake, and trailing-edge thickness, and unconditionally plugs the hub bore (`close_hub_bore=True`) prior to CFD meshing.
- **Automated OpenFOAM v2412 Multiphase CFD (`src/cfd/`):** Generates complete transient `interFoam` (VOF air/water + `kOmegaSST` + dynamically sized `cyclicAMI` rotating zone + MPI `scotch` decomposition) cases across customizable operating matrices (straight high/mid/low-J, left-buoy oblique turn `+12°`, and `-45 mm` hydraulic lift standing start) with SHA-256 caching, live residual streaming, and `writeNow` / `latestTime` pause-resume.
- **Fast Calibrated Race-Lap & Launch Simulator (`src/physics/`):** Simulates full UIM F125 oval laps (`1171.2 m`, two left buoys up to `1.52 g` or custom ovals), `0–120 km/h` and `65–120 km/h` acceleration with vs. without hydraulic lift pedal, choppy-water aeration losses, and an automatic engineering diagnosis in Italian/English. Unseen propellers without CFD runs are transparently flagged as calibrated geometric surrogate estimates (`Stima`).
- **Technical Exports (`src/geometry/stl_export.py`, `src/export/`):** Exports aligned canonical `.stl` meshes (optional closed hub for CFD), A4 PDF technical reports, CSV, and JSON datasets.
- **Guided External OpenFOAM v2412 Setup (`installer/setup_openfoam_windows.ps1` + `setup_wsl_openfoam.ps1`):** Primary 1-click installation of official ESI **OpenFOAM v2412 Native Windows (MinGW)** + **Microsoft MPI** (zero WSL2, zero Hyper-V, zero BIOS VT-x, zero Windows reboot), plus optional WSL2 + Ubuntu 24.04 LTS rootfs setup—without ever bundling GPL binaries.
- **Frosted Glassmorphism Desktop UI (`src/ui/design_tokens.py`, `src/ui/glass_engine.py`):** Native PySide6 (Qt6) interface with softly drifting blurred pastel aura backdrop (Light & Dark Glass themes + automatic Windows sync), pre-rendered frosted glass cards (60 fps, zero `QGraphicsBlurEffect`), floating pill navigation sidebar, bottom propeller selector, circular ring gauges, pastel area-filled `pyqtgraph` charts with live GPS track, GPU OpenGL shaded 3D propeller viewer (orbit/pan/cursor-zoom/touchpad), and `Riduci movimento` mode.

---

## Download Prebuilt Windows Installer

Download the latest signed Windows installer (`KaioScale_Setup.exe`) from [**GitHub Releases**](https://github.com/AleAniLeon/KaioScale/releases/latest).

> Installed builds check GitHub Releases for Ed25519 + SHA-256 signed Over-The-Air updates automatically.

---

## Run From Source

### Requirements
- Windows 10/11 (64-bit)
- Python 3.11+
- *(Optional, for Full CFD mode)* Official ESI **OpenFOAM v2412 Native Windows + MS-MPI** (recommended 1-click via `installer/setup_openfoam_windows.ps1`, no WSL2/reboot required) or **WSL2 Ubuntu + OpenFOAM v2412** (`installer/setup_wsl_openfoam.ps1`), both configurable directly from inside the app under **Ambiente CFD**.

### Quickstart
```powershell
git clone https://github.com/AleAniLeon/KaioScale.git
cd KaioScale
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m src.main
```

### Run Automated Tests
```powershell
pytest tests/ -v
```

---

## Physics & CFD Scope Notes

- **OpenFOAM `interFoam` VOF (without phase-change cavitation):** Absolute torque (`Q`) and efficiency (`η`) values at ~128 km/h are lower than full supercavitating lake operation. The physically valid engineering comparison is **relative A/B delta** between propellers under identical closed-hub domain settings.
- **OpenFOAM License Separation:** OpenFOAM is licensed under GNU GPLv3 by OpenCFD Ltd (ESI). KaioScale contains zero OpenFOAM source or binary code; OpenFOAM is installed separately from upstream repositories and invoked strictly as an external CLI solver.

---

## License

KaioScale is open-source software licensed under the [MIT License](LICENSE).
