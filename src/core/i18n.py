"""
Complete Italian (default) & English localization tables for KaioScale UI.
"""

STRINGS = {
    "it": {
        "app_title": "KaioScale — UIM Formula 125 Propeller Engineering & CFD Suite",
        "subtitle": "Analisi Idrodinamica 3D VOF · Simulatore Gara AiM · Export Parametrico",
        "tab_prop": "1. Elica",
        "tab_params": "2. Parametri",
        "tab_sim": "3. Simulazione",
        "tab_results": "4. Risultati",
        "tab_compare": "5. Confronto",
        "tab_export": "6. Export",
        "btn_env_wizard": "Ambiente WSL2 / OpenFOAM",
        "btn_lang": "EN",
        "drop_hint": "Trascina qui un file .STP / .STEP / .STL oppure clicca 'Sfoglia'",
        "btn_browse": "Sfoglia STEP / STL...",
        "examples_lbl": "Eliche di riferimento incluse:",
        "btn_load_opt": "Carica F125_OPT_V2",
        "btn_load_usa": "Carica USA.stp",
        "btn_load_b0042": "Carica B-004-2",
        "btn_build_param": "Genera Elica Ottimizzata / Parametrica",
        "geo_card_title": "Metrologia Rilevata & Controlli",
        "viewer_title": "Anteprima 3D Interattiva (trascina per ruotare, rotella = zoom)",
        "chk_waterline": "Mostra Linea d'Acqua",
        "btn_reset_cam": "Reset Vista",
        "lbl_closed_hub": "Mozzo Chiuso Obbligatorio (close_hub_bore=True sempre attivo)",
        "run_fast": "Avvia Simulazione RAPIDA (secondi)",
        "run_full": "Avvia CFD COMPLETA OpenFOAM",
        "btn_pause": "Pausa",
        "btn_resume": "Riprendi",
        "btn_cancel": "Annulla",
        "preset_load": "Carica Preset JSON...",
        "preset_save": "Salva Preset JSON...",
        "preset_reset": "Ripristina Default F125",
        "add_matrix_pt": "+ Aggiungi Punto CFD",
        "del_matrix_pt": "Rimuovi Selezionato",
        "disclaimer_interfoam": (
            "Nota OpenFOAM v2412 (interFoam VOF aria/acqua senza cambio di fase): i valori assoluti di coppia e "
            "rendimento sono leggermente inferiori alla supercavitazione reale su lago; il confronto valido è relativo A/B tra eliche. "
            "Il foro del mozzo è chiuso automaticamente in tutte le simulazioni."
        ),
        "badge_real_cfd": "FONTE DATI: CFD Reale OpenFOAM v2412 (Mozzo Chiuso)",
        "badge_estimate": "FONTE DATI: STIMA Geometrica Pre-CFD (avvia CFD Completa per dati reali)",
        "badge_mixed": "FONTE DATI: MISTO (CFD Reale su punti eseguiti + Stima sugli altri)",
        "add_to_compare": "Aggiungi al Confronto",
        "export_stl_aligned": "Esporta STL Originale Allineata",
        "export_stl_opt": "Genera & Esporta Versione Ottimizzata (.STL + .STEP)",
        "export_pdf": "Esporta Report PDF Completo",
        "export_csv": "Esporta Tabella CSV",
        "export_json": "Esporta Risultati JSON",
    },
    "en": {
        "app_title": "KaioScale — UIM Formula 125 Propeller Engineering & CFD Suite",
        "subtitle": "3D VOF Hydrodynamics · AiM Race Simulator · Parametric Export",
        "tab_prop": "1. Propeller",
        "tab_params": "2. Parameters",
        "tab_sim": "3. Simulation",
        "tab_results": "4. Results",
        "tab_compare": "5. Compare",
        "tab_export": "6. Export",
        "btn_env_wizard": "WSL2 / OpenFOAM Setup",
        "btn_lang": "IT",
        "drop_hint": "Drop a .STP / .STEP / .STL file here or click 'Browse'",
        "btn_browse": "Browse STEP / STL...",
        "examples_lbl": "Bundled reference propellers:",
        "btn_load_opt": "Load F125_OPT_V2",
        "btn_load_usa": "Load USA.stp",
        "btn_load_b0042": "Load B-004-2",
        "btn_build_param": "Build Optimized / Parametric Propeller",
        "geo_card_title": "Detected Metrology & Validation",
        "viewer_title": "Interactive 3D Preview (drag to orbit, wheel = zoom)",
        "chk_waterline": "Show Waterline",
        "btn_reset_cam": "Reset View",
        "lbl_closed_hub": "Mandatory Closed Hub Bore (close_hub_bore=True always enforced)",
        "run_fast": "Run FAST Simulation (seconds)",
        "run_full": "Run FULL OpenFOAM CFD",
        "btn_pause": "Pause",
        "btn_resume": "Resume",
        "btn_cancel": "Cancel",
        "preset_load": "Load Preset JSON...",
        "preset_save": "Save Preset JSON...",
        "preset_reset": "Reset F125 Defaults",
        "add_matrix_pt": "+ Add CFD Point",
        "del_matrix_pt": "Remove Selected",
        "disclaimer_interfoam": (
            "OpenFOAM v2412 note (two-phase VOF interFoam without vapor phase-change cavitation): absolute torque & efficiency "
            "are lower than real full lake supercavitation; primary engineering validity is A/B comparison between propellers. "
            "Hub bore is automatically plugged in every CFD simulation."
        ),
        "badge_real_cfd": "DATA SOURCE: Real OpenFOAM v2412 CFD (Closed Hub)",
        "badge_estimate": "DATA SOURCE: Geometric ESTIMATE (pre-CFD; run Full CFD for true VOF values)",
        "badge_mixed": "DATA SOURCE: MIXED (Real CFD on solved points + Geometric Estimate)",
        "add_to_compare": "Add to Comparison",
        "export_stl_aligned": "Export Aligned Original STL",
        "export_stl_opt": "Generate & Export Optimized Version (.STL + .STEP)",
        "export_pdf": "Export Full PDF Report",
        "export_csv": "Export CSV Table",
        "export_json": "Export JSON Results",
    },
}


def tr(key: str, lang: str = "it") -> str:
    table = STRINGS.get(lang, STRINGS["it"])
    return table.get(key, STRINGS["it"].get(key, key))
