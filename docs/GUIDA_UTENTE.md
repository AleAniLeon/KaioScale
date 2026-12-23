# KaioScale — Guida Rapida Utente (UIM Formula 125 Hydro GP)

1. Avvia **KaioScale** (al primo avvio accetta la licenza EULA e genera/inserisci la chiave locale).
2. Nel tab **1. Elica**, trascina un file `.stp` / `.step` / `.stl` nella finestra 3D oppure clicca una delle 3 eliche di riferimento (`F125_OPT_V2`, `USA.stp`, `B-004-2`).
3. Esplora il modello 3D ruotandolo col mouse e controlla subito diametro, `EAR`, passo a `0.7R` e rake rilevati.
4. Nel tab **2. Parametri** regola peso barca+pilota (`190 kg`), pedale lift (`45 mm`), acqua liscia o mossa e numero core CPU (`N-1`).
5. Nel tab **3. Simulazione** scegli **Modalità RAPIDA** (risultati in secondi o stima geometrica su nuove eliche) oppure **Modalità COMPLETA** (CFD OpenFOAM v2412 reale sui punti A-E selezionati).
6. In **Modalità COMPLETA** puoi mettere in Pausa (salva stato OpenFOAM) o riprendere in qualsiasi momento e monitorare residui ed ETA.
7. Nel tab **4. Risultati** leggi tabella CFD, tempo giro (`1171 m`), Vmax, parziali `0-120 km/h` con/senza lift e la diagnosi automatica sul carico elica.
8. Premi **+ Aggiungi al Confronto** (o **Carica Tutte e 3** nel tab **5. Confronto**) per paragonare fianco a fianco curve e prestazioni.
9. Nel tab **6. Export** esporta la tua `.stl` allineata, una nuova variante `.stl + .step` ottimizzata per 14.000 RPM, oppure report PDF / CSV / JSON.
10. Se usi un PC senza OpenFOAM, clicca **Ambiente CFD / Self-Check** in alto per installare/verificare automaticamente WSL2 Ubuntu + OpenFOAM v2412.
