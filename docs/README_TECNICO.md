# KaioScale — Documentazione Tecnica Architettura & Modelli

## 1. Panoramica & Stack
**KaioScale v2.1.0** è un'applicazione desktop open-source (MIT) per Windows 10/11 (64 bit) sviluppata in **PySide6 (Qt6 Widgets + pyqtgraph 60 fps + GPU OpenGL Offscreen-FBO 3D Viewport + OpenCascade OCP)**, pacchettizzabile in eseguibile nativo tramite **Nuitka** (`KaioScale.exe`) e **Inno Setup 6** (`KaioScale_Setup.exe`).

**Scelta stack UI:** PySide6 con design system centralizzato **Liquid Glass** (`src/ui/design_tokens.py` + `src/ui/glass_engine.py`, 3 temi colore *Pietra & Salvia*, *Oceano*, *Grafite*, slider Trasparenza/Sfocatura/Effetti con contrasto adattivo e governor 60 fps senza `QGraphicsBlurEffect`), Modalità **Easy** (3 passi guidati) e **Pro** (completa), grafici `pyqtgraph` con cometa e GPS live, viewport 3D `QOpenGLWidget` (`opengl32.dll` puro + HUD overlay separato, 140+ fps), centratura ottica verificata `≤ 1 px` su DPI `100–200%` e `Riduci movimento`.

---

## 2. Architettura Modulare
- `src/core/`:
  - `constants.py`: Costanti fisiche UIM F125 (`190 kg`, `125cc 2T ~60 CV @ 13.8k-14.1k rpm`, rapporto piede `14:9 = 1.5556:1`, fluido lago `998.2 kg/m3`, matrice standard A..E, preset mesh).
  - `config.py`: Gestione cartelle portabili/AppData (`Program Files` -> fallback `%LOCALAPPDATA%\KaioScale`), autorilevamento core CPU (`N-1`), logger rotativo su file (`kaioscale.log`), save/load preset JSON.
  - `updater.py`: Auto-updater OTA con verifica crittografica Ed25519 + SHA-256 sui binari di GitHub Releases.
  - `i18n.py`: Dizionario Italiano (default) / Inglese.
- `src/geometry/`:
  - `step_loader.py`: Lettore STEP/STL via OpenCascade `OCP` (`STEPControl_Reader` + tessellazione `BRepMesh_IncrementalMesh`), rilevamento analitico asse cilindro mozzo (`GeomAbs_Cylinder`) o fit circolare Kåsa 2D, allineamento canonico asse `+Z` / rotazione `LH`.
  - `hub_closer.py`: **Invariante di dominio CFD** — tappa sempre assialmente e radialmente il foro albero interno (`r <= 9.2 mm`) tramite `plug_hub_bore_tris()` prima di qualsiasi simulazione OpenFOAM (`close_hub_bore=True`).
  - `metrology.py`: Affettamento cilindrico radiale `r/R = 0.22..0.98`, calcolo EAR, diametro, passo geometrico ingresso/corda/uscita cup a `0.7R`, rake bordo d'uscita e spessore TE.
  - `stl_export.py`: Esportazione STL binaria allineata (+Z, LH) con opzione mozzo chiuso per verifica CFD.
- `src/cfd/`:
  - `case_generator.py`: Generatore completo di casi OpenFOAM v2412 `interFoam` VOF aria/acqua, turbolenza `kOmegaSST`, mesh rotante `cyclicAMI` dimensionata dinamicamente, partizionamento MPI `scotch` su `N-1` core, parser robusto di `force.dat`/`moment.dat` sull'ultimo terzo di giro.
  - `environment.py`: Rilevamento automatico doppio backend (**OpenFOAM v2412 Nativo Windows MinGW + MS-MPI** primario senza WSL2/riavvio + **WSL2 Ubuntu OpenFOAM v2412** secondario), check RAM/Spazio/Virtualizzazione BIOS, fallback seriale automatico se MS-MPI manca, esecuzione self-check mini-CFD.
  - `runner.py`: Worker `QThread` con cache SHA-256 locale + dataset CFD validati (`known_cfd_cache.json`), Pausa sicura OpenFOAM (`stopAt writeNow` -> ripresa `latestTime`), streaming log e residui in tempo reale ed ETA.
- `src/physics/`:
  - `prop_model.py`: Curva `KT(J), KQ(J)` con blending immersione lift (`50% -> ~77%`), deriva curva SX (+12°), ventilazione allo spunto da fermo e **Surrogato Geometrico Calibrato (`estimate`)** per eliche nuove prive di CFD.
  - `boat_engine.py`: Coppia motore 2T con limitatore/calo oltre `14.350 rpm`, scarico aerodinamico effetto suolo tunnel (`ground_unload_frac=0.407`), drag onda/mossa e resistenza appendice piede col lift abbassato.
  - `lap_simulator.py`: Integrazione giro circuito (`1171.2 m` di riferimento o ovale custom) e spunto accoppiato traslazione/inerzia rotazionale `0-120 km/h` con confronto lift ottimale vs fisso.
  - `diagnostics.py`: Diagnosi automatica in italiano/inglese (finestra 13.950-14.100 rpm, suggerimenti passo/cup/ingresso).
- `src/export/reports.py`: Esportazione PDF A4 (ReportLab + Matplotlib), CSV Excel-ready e JSON.

---

## 3. Separazione Licenze OpenFOAM (GPLv3) vs KaioScale (MIT)
- **OpenFOAM è GPLv3:** Nessun binario o libreria OpenFOAM è incluso nel repository né nei pacchetti binari.
- Lo script consigliato `installer/setup_openfoam_windows.ps1` scarica direttamente dai repository ufficiali ESI (`https://dl.openfoam.com/source/v2412/OpenFOAM-v2412-windows-mingw.exe`) e Microsoft (`Microsoft-MPI v10.1.1`), senza richiedere WSL2, Hyper-V o riavvii.
- In alternativa, `installer/setup_wsl_openfoam.ps1` configura WSL2 + Ubuntu 24.04 LTS + OpenFOAM v2412 Linux. In entrambi i casi OpenFOAM viene invocato unicamente come processo CLI esterno.

---

## 4. Limiti Tecnici Noti
1. **`interFoam` VOF senza cambio di fase:** Non modella la formazione fisica di sacche di vapore supercavitanti ad alta velocità; i valori assoluti di coppia `Q` e rendimento `η` risultano più bassi della realtà su lago. Il confronto affidabile è il **delta relativo A/B** a parità di dominio e mozzo chiuso.
2. **Stima Geometrica (Modalità Rapida su STEP nuovi):** Basata su regressione da `D`, `EAR`, passo ingresso/corda/uscita a `0.7R`, rake e spessore TE. Utile per screening iniziale; confermare sempre con almeno 1 giro in **Modalità Completa CFD**.
