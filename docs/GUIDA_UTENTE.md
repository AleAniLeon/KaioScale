# KaioScale — Guida Rapida Utente (UIM Formula 125 Hydro GP)

1. Avvia **KaioScale**: tutte le funzioni sono sbloccate da subito e utilizzabili anche offline senza registrazione. Al primo avvio puoi scegliere **Modalità Easy** (3 passi guidati) o **Modalità Pro** (completa).
2. In **Modalità Easy**: scegli una delle 3 eliche di riferimento (`F125_OPT_V2`, `USA`, `B-004-2`) o carica un file `.stp` / `.step` / `.stl`, seleziona lo scenario UIM F125, premi **Simula** e leggi subito KPI, verdetto e grafico. Premi **Mostra dettagli (Pro)** per approfondire sulla stessa elica.
3. In **Modalità Pro — 1. Elica**: ruota il modello 3D col tasto sinistro, fai pan col tasto destro/centrale, zooma con la rotella verso il cursore e fai doppio clic per ricentrare. Verifica diametro `D`, `EAR`, passo a `0.7R` e distribuzione radiale.
4. In **2. Parametri**: regola peso barca+pilota (`190 kg`), pedale lift (`45 mm`), stato acqua, circuito e core CPU (`N-1`), oppure salva/carica preset JSON.
5. In **3. Simulazione**: scegli **Rapida** (risultati immediati da cache CFD o stima geometrica) oppure **Completa OpenFOAM v2412** (CFD reale VOF `interFoam` con mozzo chiuso, pausa/ripresa e residui live).
6. In **4. Risultati**: consulta i KPI, gli indicatori ad arco (`η`, `RPM`), la diagnosi automatica sul carico elica e i grafici sincronizzati giro / 0–120 / GPS.
7. In **5. Confronto**: paragona fianco a fianco più eliche con card dedicate, barre `Vmax` e tabella completa.
8. In **6. Export**: esporta la mesh `.stl` allineata, il report PDF A4, i dati CSV (Excel) o l'archivio JSON.
9. Personalizza l'aspetto dal vivo: scegli tra i 3 temi colore (**Pietra & Salvia**, **Oceano**, **Grafite**) in **Impostazioni** e regola **Trasparenza**, **Sfocatura** ed effetti **Liquid Glass** direttamente dal pulsante goccia nella barra superiore.
10. Per eseguire simulazioni CFD complete su un PC nuovo, clicca **CFD** in alto per installare/verificare automaticamente OpenFOAM v2412 (Windows Nativo + MS-MPI o WSL2 Ubuntu).
