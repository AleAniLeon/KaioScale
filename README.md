# KaioScale — UIM Formula 125 Hydro GP

**KaioScale** è un software desktop Windows 10/11 (64 bit) per analisi geometrica, simulazione fluidodinamica OpenFOAM VOF, telemetria giro/boato e ottimizzazione delle eliche di superficie per motonautica **UIM Formula 125 Hydro GP**.

> Questo repository ospita esclusivamente le **release binarie compilate ufficiali** e il feed di aggiornamento **Over-The-Air (OTA)** firmato con crittografia **Ed25519**.

---

## Download & Installazione

Scarica l'ultimo installer dalla sezione **[Releases](https://github.com/AleAniLeon/KaioScale/releases/latest)**:

- **`KaioScale_Setup.exe`** — Installer guidato completo per Windows 10/11 (64 bit).

### Requisiti principali
- Windows 10/11 (64 bit), `>= 8 GB` RAM, `>= 12 GB` spazio libero su disco per la suite CFD completa.
- Virtualizzazione hardware CPU abilitata nel BIOS/UEFI (`Intel VT-x` / `AMD SVM`) per l'installazione automatica di WSL2 Ubuntu + OpenFOAM v2412.

### Aggiornamenti Automatici (OTA)
- Ogni release è firmata digitalmente (`Ed25519`) e verificata con checksum `SHA-256` tramite il file `latest.json`.
- **KaioScale** verifica automaticamente la presenza di nuove versioni all'avvio (o tramite il pulsante **Aggiornamenti** nell'intestazione) e aggiorna l'app preservando licenza, cache CFD e preset.

### Nota Licenza OpenFOAM (GPLv3)
- Questo pacchetto **non include** binari OpenFOAM. Durante l'installazione guidata su PC vergine, il setup scarica ed installa ufficialmente OpenFOAM v2412 + OpenMPI da sorgente esterna dentro WSL2 Ubuntu come solver separato.
