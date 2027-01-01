# Changelog

Tutte le modifiche rilevanti a **KaioScale** sono documentate in questo file.

## [4.0.0-beta.4] — KAIOSCALE V4 BETA — AI POWERED: Barra Delta ad Alto Contrasto, Pannelli 100% Modulabili & Ottimizzazione 60–120 FPS

### Corretto & Migliorato
- **Barra Delta (`Δ TEMPO` e `Δ METRI`) sempre visibile e ad alto contrasto:** ripristinata in primo piano con due pillole dedicate con bordo e tinta dinamica verde/rosso (più veloce / più lento, avanti / indietro in metri) sempre leggibili anche in tema Scuro e sia in modalità Distanza sia in modalità Tempo, mantenendo il grafico dedicato `Delta Tempo (Δt)` in cima allo stack.
- **Pannelli Telemetrie 100% modulabili e ridimensionabili:** rimossi i limiti di larghezza rigidi sugli splitter laterali, aggiunti splitter verticali modulabili sia a sinistra (Giri / Canali) sia a destra (Valori Live / Analisi & Settori / Circuito GPS), aggiunti pulsanti rapidi indipendenti **`Canali`** e **`Live & GPS`** nella barra superiore e salvataggio automatico delle proporzioni scelte tra un avvio e l'altro.
- **Ottimizzazione profonda fluidità UI su Windows e macOS Apple Silicon (60–120 fps):**
  - Motore grafico **Liquid Glass** ottimizzato: rimossa la riallocazione continua full-window del backdrop (cache compatta scalata al volo + pausa drift durante interazione + card sempre disegnate dalla cache statica `_shell_pm` senza ricalcoli completi sul movimento mouse).
  - **Grafici telemetrie e Mappa GPS ultra-fluidi:** superficie plot ottimizzata con `SmartViewportUpdate` + `CacheBackground`, coalescing frame degli eventi mouse/trackpad (zero coda lag a 120–240 Hz), campionamento cursore **O(1)** senza allocazioni NumPy, cache brush/pen della mappa GPS e zero `setStyleSheet`/`setText` ridondanti.
  - **Navigazione tra schede istantanea:** eliminati i blocchi offscreen `QGraphicsOpacityEffect` sulle pagine con grafici e 3D; frequenza campionamento luminanza desktop ridotta per minore carico CPU in background.

## [4.0.0-beta.3] — KAIOSCALE V4 BETA — AI POWERED: Barra Delta Superiore Reale (Δ Tempo & Δ Metri) & Massima Area Grafici

### Corretto & Migliorato
- **Fix Delta reale (`Δ TEMPO` e `Δ METRI`) spostato nella barra superiore:** rimossa la confusione con il tempo trascorso dall'inizio del giro; ora la barra superiore mostra in grande e a colpo d'occhio i veri delta giro-vs-giro (`Δt` in secondi e `Δm` in metri proiettati sul tracciato GPS con coerenza di segno 1:1 sia in modalità **Distanza** sia in modalità **Tempo**), con la posizione del cursore separata sulla destra.
- **Rimossa la barra Zoom+/−/Adatta/Auto-Y:** tutte le operazioni di zoom e scorrimento avvengono via gesture (trascina = zoom, 2 dita touchpad/Shift+rotella = scorri, doppio clic = 100%, Auto-Y sempre attivo), recuperando spazio verticale per i grafici.
- **Grafici protagonisti al centro:** ristretti ulteriormente la colonna canali a sinistra (`154–186 px`) e la colonna valori live + mappa GPS a destra (`196–234 px`) per lasciare massima larghezza e altezza ai grafici telemetrici.

## [4.0.0-beta.2] — KAIOSCALE V4 BETA — AI POWERED: Dashboard Live Delta Tempo/Metri, Slide Trackpad 2 Dita & RoxAI 2T High-Performance

### Migliorato
- **Nuova Dashboard Live al Cursore & Layout Analisi Telemetrie:**
  - **Analisi Automatica & Settori** messa in secondo piano (nascosta di default) con pulsante dedicato **`Analisi & Settori`** nella barra superiore per visualizzarla solo quando serve.
  - **Valori Live dei canali selezionati** posizionati in alto a destra (al posto della mappa) in formato ampio e leggibile a colpo d'occhio, con aggiornamento a 60 fps senza scritte piccole sopra i grafici.
  - **Doppio Delta `TEMPO (Δt)` + `METRI (Δm)` sempre calcolato e visibile** nella dashboard live sia in modalità grafico **Distanza** sia in modalità **Tempo**.
  - **Mappa Circuito GPS** spostata in basso a destra sotto i valori live.
  - **Barra laterale canali ultra-compatta:** ristretta al minimo per leggere chiaramente i nomi dei canali rimuovendo le unità di misura superflue.
- **Scorrimento Orizzontale Grafici con 2 Dita sul Trackpad / Touchpad:**
  - Supporto nativo dello swipe orizzontale a due dita (touchpad di precisione, trackpad macOS e `Shift + rotella`) per scorrere il grafico zoomato senza dover fare zoom out, con Auto-Y sincronizzato.
- **Potenziamento RoxAI per Motori 2 Tempi High-Performance:**
  - Aggiunti rilevatori telemetrici dedicati ai 2T da competizione: tempo in coppia **On-The-Pipe / Off-Pipe / Muro Espansione**, diagnosi incrociata **EGT vs H2O** (carburazione magra vs portata raffreddamento), salita EGT a pieno gas in rettilineo (getto max / pescaggio vaschetta) e rischio **grippaggio in rilascio ad alti giri**.
  - Arricchita la base tecnica 2T di RoxAI su carburazione (getto massimo, spillo conico, polverizzatore, minimo/vite aria, livello vaschetta, correzione densità aria RAD), lettura EGT/CHT/H2O, risonanza espansione, squish, curva anticipo accensione digitale e accoppiamento con elica di superficie e lift.

## [4.0.0-beta.1] — KAIOSCALE V4 BETA — AI POWERED: Assistente Telemetrie RoxAI, MyChron Wi-Fi Diretto, Grafici Race Studio & Allineamento Completo

### Aggiunto
- **RoxAI — Ingegnere di Pista AI integrato nella sezione Telemetrie:**
  - Nuovo pulsante circolare Liquid Glass con logo elica AI dedicato nello slot libero in basso a sinistra dell'app (visibile solo nella sezione **Telemetrie**; si attiva esclusivamente premendo sopra, zero attività in background).
  - **Motore AI 100% gratuito e sempre funzionante:** cloud gratuito Pollinations AI senza chiavi API, supporto opzionale per Ollama locale, Google Gemini Free Tier e Groq Free Tier, più fallback deterministico **RoxAI Core Locale** offline per funzionare anche in campo gara senza connessione.
  - **Anti-jailbreak e filtro dominio multi-livello:** blocca prompt injection, jailbreak IT/EN/leetspeak, smuggling base64, indirect injection dai metadati e richieste non inerenti a telemetrie, motori, eliche e guida.
  - **Diagnostica automatica e "chicche" telemetriche reali:** surriscaldamento H2O/EGT/CHT, carico motore a freddo (rischio grippaggio), deriva termica giro dopo giro, picchi di ventilazione/cavitazione elica, bilancio elica scarica/carica e sottocoppia in boa, possibili misfire, Giro Teorico Ottimale con margine recuperabile e settore più debole, zone critiche di perdita nel confronto giri e salute batteria/sonde/GPS.
- **Download diretto Wi-Fi sessioni AiM MyChron 5 / 5S / 6 (`TCP :2000` + `UDP :36002`):** lettura elenco sessioni live e scaricamento `.xrz` direttamente dal dispositivo in archivio.
- **"Aggiungi Funzione" stile Race Studio (Math Channels):** editor grafico Liquid Glass con valutatore AST vettoriale sicuro, 8 template motonautici e persistenza SQLite.
- **Analisi Giri per Ovali Motonautici:** rilevamento ovale GPS PCA, 4 settori (`R1`, `B1`, `R2`, `B2`) e marker `Boa 1` / `Boa 2` sulla mappa GPS.

### Migliorato & Corretto
- **Motore grafici telemetrici stile Race Studio 3:** zoom X sincronizzato senza tagli/scomparse, modalità `Zoom Area` / `Sposta`, `Auto-Y` dinamico, splitter ridimensionabile e badge valori cursore live.
- **Barra inferiore e Confronto A/B estesi a 8 eliche contemporaneamente** (con avviso al limite e rimozione sincronizzata) + fallback calibrato per i riferimenti `USA` e `B-004-2`.
- **Slider `Trasparenza` & `GlassSlider` 1:1:** soglia minima traslucida sempre leggibile al 100% trasparenza e ottimizzazioni rendering 60 fps (`ProgressRing` cache, decimazione display).

## [3.0.0-beta.1] — KAIOSCALE V3 BETA: Motore CFD Resiliente & Modulo Autonomo Telemetrie

### Aggiunto
- **Nuova sezione indipendente `Telemetrie` nel menu laterale:** ambiente integrato per acquisizione, archiviazione, analisi e confronto giri completamente isolato dai moduli CFD, CAD 3D ed eliche (storage dedicato in `%LOCALAPPDATA%\KaioScale\telemetry\`).
- **Supporto AiM MyChron 5 / 5S / 6 & importazione multi-formato:**
  - Decoder nativo `.xrk` / `.xrz` (MyChron 5, 5S, 6 e Race Studio 3), parser `.csv` (AiM RS2/RS3 e CSV generico), `.gpx` e formato archivio lossless `.ks_tel`, con importazione multipla, Drag & Drop, conservazione immutabile dei file originali e messaggi espliciti per file non validi o `.drk` proprietari.
  - Rilevamento reale reti Wi-Fi MyChron 5/5S/6 (`netsh wlan`), sonda di raggiungibilità TCP, ricerca automatica archivi locali Race Studio 3 e volumi USB-C MyChron 6, con guida trasparente ai limiti protocollari ufficiali AiM.
- **Archivio telemetrico persistente (SQLite + NPZ compresso):** cartelle/gruppi personalizzati, metadati completi (pilota, pista, veicolo, dispositivo, data, note), ricerca e filtri, rinomina sessioni e giri, duplicazione, eliminazione con conferma ed export `.ks_tel`/CSV.
- **Analisi giri, grafici sincronizzati & mappa circuito GPS:**
  - Confronto multi-giro allineato spazialmente sul tracciato GPS (o su distanza/tempo in assenza di GPS, mai per indice campione), curva Delta-Time (`Δt`), tempi e delta nei settori S1/S2/S3, tratti di guadagno/perdita e diagnostica automatica basata esclusivamente sui dati misurati.
  - Grafici interattivi `pyqtgraph` a 60 fps (impilati o sovrapposti) con cursore verticale sincronizzato, lettura live dei valori puntuali, selezione intervalli, personalizzazione colore/scala Y/Solo per ogni canale reale presente e mappa circuito GPS sincronizzata al clic.
- **Auto-updater OTA con rollback automatico:** backup e ripristino automatico dei file precedenti in caso di errore durante l'applicazione delle patch delta e supporto completo SemVer pre-release (`3.0.0-beta.1` → `3.0.0`).

### Corretto & Migliorato
- **Resilienza completa del motore CFD OpenFOAM v2412 (fix definitivo errore 132 / `SIGILL` multipiattaforma):**
  - Sanitizzazione dell'ambiente nei processi esterni (`src/core/proc_launcher.py`), decodifica esplicita dei segnali POSIX (`132/SIGILL`, `134/SIGABRT`, `137/SIGKILL`, `139/SIGSEGV`), isolamento `TMPDIR` dedicato per run con pulizia `trap EXIT` e marker di fase (`STAGE_START` / `STAGE_OK` / `STAGE_FAIL`).
  - Manifest di stato per punto (`.kaioscale_state.json`), validazione rigorosa dei checkpoint prima di riprendere (impedisce di riutilizzare cartelle `processor*` corrotte dopo un crash), retry progressivo limitato solo per errori recuperabili con escalation di trasporto MPI (`default` → `tcp_safe` → fallback seriale), watchdog di inattività/durata totale e gate obbligatorio di integrità post-run (rifiuta NaN/Inf, log con `FOAM FATAL`, tempi troncati o batch incompleti).
  - Deduplicazione deterministica dei timestamp in `parse_openfoam_forces()` sulle simulazioni riprese.

## [2.1.4] — Fix Crash OpenFOAM sul Punto E (Partenza con Lift -4.5 cm)

### Corretto
- **Fix definitivo del crash sul Punto E (`E_lift45` / partenza con lift giù -4.5 cm):** proporzionata dinamicamente la suddivisione verticale `blockMesh` (`ny_bot`/`ny_top`) e il grading (`0.50`/`2.00`) attorno a `waterline_y_m` per mantenere celle uniformi attraverso `amiCylinder` (eliminando le facce `cyclicAMI` a peso nullo/eccessivo `min=0, max=3.5`), e passato `GAMG` a `smoother GaussSeidel` con `cacheAgglomeration false` per stabilità incondizionata su mesh rotanti `cyclicAMI` (verificato su run reale OpenFOAM v2412).

## [2.1.3] — Ottimizzazione Velocità CFD OpenFOAM (~10× più veloce) & Controlli Rapidi

### Migliorato
- **Accelerazione Simulazione Completa OpenFOAM (~10×):** ho sostituito il solver di pressione `PCG/DIC` con `GAMG` (`DICGaussSeidel`, `cacheAgglomeration true`, `maxIter 60`) e ottimizzato i sub-cicli MULES (`nAlphaSubCycles 2`, `nAlphaCorr 1`, `alphaApplyPrevCorr yes`) e `PIMPLE` (`nOuterCorrectors 1`), eliminando completamente le divergenze a 1000 iterazioni su `cyclicAMI` e i crolli del passo temporale `deltaT` (da ~3 ore/punto a ~15–19 minuti/punto su `Standard` e ~5–6 minuti/punto su `Veloce`).
- **Auto-rilevamento core fisici reali per MPI:** aggiunto rilevamento nativo dei core fisici (`GetLogicalProcessorInformationEx` su Windows, `sysctlbyname` su macOS) per evitare la saturazione SMT/HyperThreading e dimezzare la latenza delle barriere MPI (es. 8 core fisici invece di 15 thread logici su CPU 8c/16t).
- **Controlli rapidi nella scheda Simulazione:** aggiunti selettore diretto di qualità/velocità mesh (`Veloce ~120k`, `Standard ~205k`, `Alta Def. ~420k`) e selettore core MPI sincronizzati con la scheda Parametri, più aggiornamento mirato dei badge per `point_id` (anche eseguendo un sottoinsieme dei punti A–E) e stima ETA adattiva sul tempo reale misurato.
- **Performance UI 60 fps:** aggiunta cache pixmap statica su `ArcGaugeWidget` e cache dello sfondo sui grafici `pyqtgraph`.

## [2.1.2] — Fix Sdoppiamento Finestra & Hardening Backing Store Trasparente

### Corretto
- **Fix definitivo dello sdoppiamento della finestra interna:** ho rimosso `WA_TranslucentBackground` dai widget figli (`FrostedGlassCard`, `GlassInnerContainer`, viewer 3D), aggiunto la pulizia esplicita del backing store in `GlassBackdropWidget.paintEvent`, eliminato i `QPainter` annidati durante la rigenerazione della cache delle card, debouncizzato e messo in cache le chiamate DWM Win32 (`DwmExtendFrameIntoClientArea` / `WCA_ACCENT_POLICY`, senza applicarle ai dialoghi standard incorniciati), disconnesso i segnali di `SettingsDialog` alla chiusura e ancorato `QFileDialog` alla finestra principale.

## [2.1.1] — Fix Pale 3D, Dock Eliche, Annullamento/Chiusura CFD, Glass Live, Animazioni Anelli, Confronto 4+ Eliche & Auto-Riavvio OTA

### Corretto
- **Rilevamento pale 3D nel viewer:** ho sostituito la divisione fissa a settori angolari (`0°/120°/240°`) con una segmentazione topologica a componenti connesse 3D sulla mesh esterna delle pale (più raccordo al mozzo per prossimità 3D) e picking frontale al passaggio del mouse, eliminando il taglio visivo a metà pala su geometrie con forte skew/avvolgimento.
- **Dock inferiore eliche (`+`):** corretto il disallineamento della pillola attiva quando si aggiunge un'elica personalizzata tramite il pulsante `+`, riallineando il layout e applicando un clip rigoroso all'interno della barra.
- **Annullamento simulazione CFD & chiusura app:** premendo *Annulla* il punto attivo (es. Punto A) passa subito allo stato *Annullato* fermando l'indicatore di avanzamento; alla chiusura della finestra durante una simulazione OpenFOAM viene mostrato un avviso di conferma e tutti i processi OpenFOAM/MPI/WSL attivi vengono comunque terminati in modo pulito.
- **Controlli Trasparenza, Sfocatura desktop, Tinta ed Effetti live:** collegati in tempo reale tutti i controlli *Liquid Glass* su finestre, card e impostazioni, adottando `SetWindowCompositionAttribute` (`WCA_ACCENT_POLICY`) con alpha/sfocatura dinamici su Windows 10/11 e rendendo reattivi `Trasparenza`, `Sfocatura desktop`, `Tinta` e `Intensità effetti` su tutta l'escursione `0–100%`.
- **Scheda Confronto con 4+ eliche:** inserita una fascia orizzontale scorrevole (anche con rotella del mouse) per tutte le card elica confrontate mantenendo sempre visibile la card *Vmax (km/h)* a destra e adattando l'altezza della tabella riepilogativa per non tagliare le righe.
- **Riavvio automatico dopo aggiornamento OTA:** reso più robusto lo script di applicazione OTA (`apply_ota_update.ps1`) con rilascio garantito del PID precedente, rilancio esplicito in finestra normale (`-WindowStyle Normal`) e fallback tramite `explorer.exe` così l'app si riapre da sola aggiornata dopo aver premuto *Installa*.

### Aggiunto
- **Animazioni fluide sugli anelli (`ArcGaugeWidget`):** aggiunta animazione `OutExpo` da `920 ms` con alone luminoso dinamico, testa luminosa reattiva e conteggio numerico sincronizzato che si attiva automaticamente ogni volta che si apre la scheda *Risultati* o *Confronto*.

## [2.1.0] — Trasparenza Desktop Reale, Fix CFD `[WinError 6]` & Rifinitura Completa UI

### Corretto
- **Fix definitivo di `[WinError 6] The handle is invalid` in Simulazione Completa OpenFOAM:** ho individuato il bug nei processi GUI senza console (dove `stdin=None` con pipe `stdout`/`stderr` causava un handle Win32 invalido in `subprocess`) e ho riscritto tutta l'esecuzione dei comandi esterni in un unico launcher centralizzato (`src/core/proc_launcher.py`) con sanificazione degli handle stdio, `CREATE_NO_WINDOW`, decodifica robusta UTF-8/UTF-16 (`wsl.exe`), lettura in thread dedicato e terminazione pulita dell'albero di processi (incluso cleanup letterale in WSL sicuro con percorsi contenenti parentesi).
- **Isolamento completo delle scritture utente (`%LOCALAPPDATA%\KaioScale`):** i casi OpenFOAM, mesh, log, cache e preset non vengono più scritti nella cartella di installazione nemmeno su installazioni Nuitka in percorsi personalizzati.
- **UI & Layout:** eliminati tutti i troncamenti e le sovrapposizioni nella barra superiore anche a `1280×720`, sistemati gli overlap tra stato/ETA/barra/log nella scheda Simulazione, allineate al pixel le baseline a 3 righe sulle 8 card geometriche, eliminati i tagli su *Distribuzione Radiale* e sulla terza riga di *Confronto*, rimosse le tracce residue di arancione e sostituite tutte le `QMessageBox` native con dialoghi *Liquid Glass* coerenti col tema.

### Aggiunto
- **Trasparenza reale dell'intera finestra su Windows 10/11:** finestra frameless trasparente con barra del titolo integrata, ridimensionamento su 8 bordi, **Windows 11 Snap Layouts**, backdrop `DWMWA_SYSTEMBACKDROP_TYPE` (Win11 22H2+) / Acrylic (Win10 sospeso durante drag e resize), slider live **Trasparenza**, **Sfocatura desktop** e **Tinta**, contrasto del testo adattivo calcolato sull'alone desktop esterno in background e fallback automatico opaco se *Effetti di trasparenza* o *Alto Contrasto* sono attivi.
- **Viewer 3D OpenGL Offscreen-FBO & Grafici trasparenti a 60 fps:** il rendering 3D passa da un framebuffer MSAA 4× con canale alpha trasparente puro (`alpha = 0`), e le curve `pyqtgraph` vengono disegnate con sfondo trasparente e decimazione solo a schermo (mai nei dati salvati), mantenendo tutte le pagine ampiamente sotto i `16.6 ms`.
- **Pre-flight Ambiente CFD animato:** prima di avviare una simulazione Completa controllo automaticamente backend OpenFOAM/WSL, versione v2412, core MPI, spazio disco, permessi e traduzione `wslpath`, con azioni rapide (*Configura*, *Passa a Rapida*, *Riprova*, *Copia dettagli*).
- **Icone vettoriali animate di stato (`AnimatedStatusGlyph`)** sulle card punti A–E, barra di stato a vetro integrata e tooltip animati sulla barra laterale.
- **Golden baseline & suite di hardening:** test automatici su parità numerica Rapida/Cache/Easy==Pro, launcher console-less, trasparenza/alpha, multi-DPI (`100/125/150/200%`), sicurezza path/WSL, firme Win32 `ctypes` a 64 bit e validazione OTA.

### Sicurezza & Stabilità
- Firme `ctypes` GDI a 64 bit esplicite con rilascio garantito degli handle, contenimento path-traversal nei nomi dei casi OpenFOAM, sanitizzazione `of_root`, lock + scrittura atomica `os.replace()` per cache CFD e `controlDict`, annullamento asincrono non bloccante, `html.escape()` sui report/dialoghi e limiti stringenti di HTTPS/dimensione/filename nell'updater OTA Ed25519.
- Verifica end-to-end completata su installazione pulita silenziosa, profilo Windows isolato offline, `--smoke-test` e `--self-check` OpenFOAM v2412 MPI reale dall'eseguibile compilato senza console (`0` modifiche nella cartella di installazione).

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
