# Changelog

Tutte le modifiche rilevanti a **KaioScale** sono documentate in questo file.

## [2.0.1] — Liquid Glass Polish, Pietra & Salvia, Easy/Pro Mode & Zero-License Edition

### Aggiunto
- **Nuova palette predefinita "Pietra & Salvia"** (neutri pietra caldi, grafite morbido, accento sea-glass salvia; tema scuro grafite blu-grigio) + **3 temi colore selezionabili con anteprima live** in Impostazioni: *Pietra & Salvia*, *Oceano*, *Grafite*.
- **Motore Liquid Glass configurabile dal vivo**: slider **Trasparenza (0–100%)**, **Sfocatura**, **Intensità effetti**, **Qualità (Auto/Alta/Media/Bassa)** e **Ripristina** sia in Impostazioni che nel nuovo popover rapido dalla barra superiore, con contrasto del testo adattivo automatico anche al 100% di trasparenza e governor 60 fps.
- **Animazioni 60 fps raffinate**: luce speculare sui bordi che segue il cursore, inclinazione 3D leggera (≤ 3°) sulle card, pillole liquide squash & stretch su navigazione e segmented control, pulsanti effetto gel con onda radiale dal punto di clic, cometa luminosa sui grafici, checkmark disegnato con esplosione particellare sobria, luce ambiente 3D reattiva al mouse.
- **Modalità Easy & Modalità Pro**: selettore liquido `Easy | Pro` nella barra superiore, schermata di benvenuto al primo avvio, percorso guidato Easy in 3 passi (*1. Scegli Elica → 2. Scenario → 3. Risultati semplificati* con pulsante *Mostra dettagli Pro*) che garantisce parità numerica esatta e non sovrascrive mai i parametri Pro personalizzati.
- **Dialogo "Informazioni"** (versione, crediti, cartella log, link GitHub, nota informativa MIT / OpenFOAM GPLv3).
- **Test automatici di centratura ottica (`≤ 1.0 px`) e multi-DPI (`100/125/150/200%`)** in `tests/test_ui_geometry.py`, più test di contrasto WCAG AA su tutti e 3 i temi.

### Modificato
- **Audit visivo & rifinitura geometrica**: centratura ottica sub-pixel basata su `tightBoundingRect`, elisione automatica + tooltip su testi lunghi, hairline reali da 1 pixel fisico allineati al DPI, raggi concentrici (`r_in = r_out − padding`), ombre mai tagliate, griglia 8 pt uniforme.
- **Logo ricolorato** (stesso simbolo astratto 3 pale in squircle) adattato dinamicamente al tema attivo e asset `.ico`/`.svg`/`.png` rigenerati.
- **Debloat e ottimizzazione pacchetto**: rimosse dipendenze inutilizzate (`trimesh`, `scipy`, `numba`, `llvmlite`) da `requirements.txt`, build Nuitka e patch OTA, con forte riduzione della dimensione dell'installer e della patch delta.

### Rimosso
- **Rimossa completamente la licenza con chiave locale ed EULA bloccante**: tutte le funzioni sono libere e utilizzabili subito anche offline (eventuali vecchi file locali vengono rimossi silenziosamente all'avvio).

## [2.0.0] — Frosted Glass Redesign, GPU 3D Viewer & Bulletproof Async Loading

### Aggiunto
- Redesign Frosted Glass 60 fps (`GlassBackdropWidget`, `FrostedGlassCard`, sidebar flottante, selettore eliche in basso, `ArcGaugeWidget`, `PillBarChart`, grafici `pyqtgraph` con GPS live).
- Nuovo logo vettoriale 3 pale + splash animato.
- Installer guidato OpenFOAM v2412 Nativo Windows + MS-MPI (zero WSL2/riavvio) e fallback WSL2 Ubuntu.

### Corretto
- **Bug A1**: viewer 3D OpenGL nativo (`opengl32.dll`, zero `PyOpenGL`) con orbit inerziale, pan DX/centrale, zoom verso cursore, doppio clic ricentra e supporto touchpad.
- **Bug A2**: caricamento asincrono eliche con watchdog timeout, pulizia garantita `finally`, dialogo Riprova e log accessibile.
- **Parte B**: rimossa la funzione *Genera Variante Ottimizzata*.
