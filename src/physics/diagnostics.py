"""
Automatic Italian & English Race-Engineer Diagnostics for UIM F125 Surface Propellers.
Evaluates RPM vs ideal 13.950-14.100 window, high-speed slip/loading, entry pitch AoA,
lift-pedal gain, and trailing-edge vibration ripple (Q_pp).
"""


def generate_diagnosis(
    prop_data: dict,
    cfd_points: dict,
    sim_summary: dict,
    sim_config: dict,
    lang: str = "it",
) -> dict:
    metro = prop_data.get("metrology", {})
    lap = sim_summary.get("lap", {})
    pull_lift = sim_summary.get("pull_lift", {})
    pull_nolift = sim_summary.get("pull_nolift", {})
    src = sim_summary.get("data_source", "estimate")

    vmax = float(lap.get("vmax_kmh", pull_lift.get("vmax_kmh", 0.0)))
    rpm_v = float(pull_lift.get("rpm_eng_vmax", lap.get("rpm_eng_vmax", 0.0)))

    p_entry = float(metro.get("pitch_entry_07_in", 0.0))
    p_chord = float(metro.get("pitch_chord_07_in", 0.0))
    p_exit = float(metro.get("pitch_exit_07_in", 0.0))
    ear = float(metro.get("EAR", 0.0))
    t_te = float(metro.get("t_te_07_mm", 0.0))

    # Extract high-speed point A (128 km/h) and turn D (93 km/h) if present
    pt_a = cfd_points.get("A_highJ") or next((v for k, v in cfd_points.items() if float(v.get("v_kmh", 0)) >= 120), None)
    pt_d = cfd_points.get("D_turn")
    pt_e = cfd_points.get("E_lift45")

    fz_a = float(pt_a["Fz_N"]) if pt_a else 0.0
    q_a = float(pt_a["Q_Nm"]) if pt_a else 0.0
    eta_a = float(pt_a["eta_pct"]) if pt_a else 0.0
    qpp_a = float(pt_a.get("Q_pp_Nm", 0.0)) if pt_a else 0.0

    # Zero-slip advance pitch at 128 km/h / 9000 rpm = 35.556 / 150 = 0.237 m = 9.33 in
    zero_slip_128_in = 9.33

    # Classify prop loading vs optimal 13.950-14.100 window
    if rpm_v > 14350.0 or (pt_a and fz_a < 100.0):
        status = "SCARICA" if lang == "it" else "UNDER-PITCHED"
        badge_color = "#F59E0B"
    elif rpm_v < 13650.0 and vmax < 129.0:
        status = "TROPP0 CARICA" if lang == "it" else "OVER-PITCHED"
        badge_color = "#EF4444"
    elif 13800.0 <= rpm_v <= 14250.0 and vmax >= 133.0:
        status = "OTTIMALE" if lang == "it" else "OPTIMAL"
        badge_color = "#10B981"
    else:
        status = "BILANCIATA" if lang == "it" else "BALANCED"
        badge_color = "#00D4FF"

    bullets = []
    recs = []

    if lang == "it":
        src_note = (
            "Dati da CFD OpenFOAM VOF reale (mozzo chiuso)"
            if src == "cfd_real"
            else ("Dati misti (OpenFOAM reale + stima geometrica)" if src == "mixed" else "STIMA da modello geometrico (lanciare Modalità Completa per verifica CFD reale)")
        )
        if rpm_v > 14350.0 or fz_a < 100.0:
            headline = f"Elica SCARICA in allungo ({rpm_v:.0f} rpm -> oltre picco 13.950-14.100 rpm, Vmax {vmax:.1f} km/h)."
            bullets.append(
                f"A 128 km/h la spinta residua scende a {fz_a:.1f} N (coppia {q_a:.1f} Nm, eta {eta_a:.1f}%): il motore supera 14.350 rpm dove la potenza 2T cala."
            )
            if p_entry < 9.2:
                bullets.append(
                    f"Il passo in ingresso a 0.7R ({p_entry:.2f}\") è inferiore al passo geometrico di regresso nullo a 128 km/h ({zero_slip_128_in:.2f}\"): il bordo d'attacco entra con incidenza negativa in alta velocità."
                )
            recs.append(
                f"Aumenta passo effettivo / cup di +0.8 - 1.0 in (portando il passo corda a ~{p_chord + 0.85:.2f}\" e ingresso a ~9.8-10.0\") per riportare il motore a 13.950-14.100 rpm e sbloccare ~+8/+11 km/h."
            )
        elif rpm_v < 13650.0:
            headline = f"Elica CARICA ({rpm_v:.0f} rpm < finestra ottimale 13.950-14.100 rpm, Vmax {vmax:.1f} km/h)."
            bullets.append(
                f"Coppia assorbita elevata ({q_a:.1f} Nm a 128 km/h): il motore resta sotto la cresta di potenza massima (13.800-14.100 rpm)."
            )
            recs.append(
                f"Riduci leggermente passo (-0.4 - 0.6 in) o assottiglia il TE ({t_te:.2f} mm -> 1.85 mm) per recuperare ~350-450 rpm."
            )
        else:
            headline = f"Elica CENTRATA sulla finestra 125cc 2T ({rpm_v:.0f} rpm a fine rettilineo, Vmax {vmax:.1f} km/h)."
            bullets.append(
                f"Punto A (128 km/h): spinta {fz_a:.1f} N, coppia {q_a:.1f} Nm, rendimento VOF {eta_a:.1f}% — lavora pienamente sulla banda di potenza 13.950-14.100 rpm."
            )

        if p_entry > 10.6:
            bullets.append(
                f"Nota incidenza ingresso: con ingresso a {p_entry:.2f}\" (> {zero_slip_128_in:.2f}\") l'attacco crea resistenza extra; ridurre leggermente l'ingresso verso ~10.0\" migliora la velocità di punta."
            )
        if ear < 0.40:
            bullets.append(f"Area sviluppata contenuta (EAR {ear:.3f}): accelera pulita ma cede qualcosa in uscita boa / recupero spunto rispetto a EAR ~0.44.")
        elif ear >= 0.43:
            bullets.append(f"Buona area sviluppata (EAR {ear:.3f}): spinta sostenuta ai medi regimi e in uscita boa (Punto D: {pt_d['Fz_N']:.0f} N)." if pt_d else f"Buona area sviluppata (EAR {ear:.3f}).")

        t_l = pull_lift.get("t_0_120_s")
        t_nl = pull_nolift.get("t_0_120_s")
        if t_l and t_nl:
            bullets.append(
                f"Pedale lift (-{float(sim_config.get('lift_stroke_mm',45))/10:.1f} cm in partenza): 0-120 km/h in {t_l:.2f} s vs {t_nl:.2f} s senza lift (guadagno {t_nl - t_l:+.2f} s)."
            )
        if qpp_a > 30.0:
            recs.append(f"Vibrazioni di coppia picco-picco elevate (Qpp {qpp_a:.1f} Nm @ 128 km/h): verifica bilanciamento pale ed eventuale rake progressivo.")
        bullets.append(
            f"Nota solver: {src_note}. interFoam VOF senza cambio di fase sottostima η e Q assoluti rispetto alla supercavitazione reale: confrontare le eliche in A/B relativo."
        )
    else:
        src_note = (
            "Data from real closed-hub OpenFOAM VOF CFD"
            if src == "cfd_real"
            else ("Mixed data (OpenFOAM real + geometric surrogate)" if src == "mixed" else "ESTIMATE from geometric surrogate (run Full Mode for real CFD)")
        )
        if rpm_v > 14350.0 or fz_a < 100.0:
            headline = f"UNDER-PITCHED on straight ({rpm_v:.0f} rpm -> over-rev beyond 13,950-14,100 peak, Vmax {vmax:.1f} km/h)."
            bullets.append(
                f"At 128 km/h residual thrust drops to {fz_a:.1f} N (Q {q_a:.1f} Nm, eta {eta_a:.1f}%), pushing past 14,350 rpm power drop-off."
            )
            recs.append(
                f"Increase effective pitch / cup by +0.8 - 1.0 in (chord pitch toward ~{p_chord + 0.85:.2f}\", entry ~9.8-10.0\") to load engine back to 13,950-14,100 rpm."
            )
        elif rpm_v < 13650.0:
            headline = f"OVER-PITCHED ({rpm_v:.0f} rpm < 13,950-14,100 peak band, Vmax {vmax:.1f} km/h)."
            bullets.append(f"High torque demand ({q_a:.1f} Nm at 128 km/h) holds engine below peak power crest.")
            recs.append("Reduce pitch by -0.4 - 0.6 in or thin TE to recover 350-450 rpm.")
        else:
            headline = f"WELL-MATCHED to 125cc 2T window ({rpm_v:.0f} rpm, Vmax {vmax:.1f} km/h)."
            bullets.append(f"Point A (128 km/h): Fz {fz_a:.1f} N, Q {q_a:.1f} Nm, VOF eta {eta_a:.1f}% squarely in peak power band.")
        t_l = pull_lift.get("t_0_120_s")
        t_nl = pull_nolift.get("t_0_120_s")
        if t_l and t_nl:
            bullets.append(f"Lift pedal launch effect: 0-120 km/h in {t_l:.2f} s vs {t_nl:.2f} s fixed height ({t_nl - t_l:+.2f} s).")
        bullets.append(f"Solver note: {src_note}. interFoam VOF without phase-change cavitation underpredicts absolute efficiency/torque; use relative A/B comparison.")

    return {
        "status_code": status,
        "badge_color": badge_color,
        "headline": headline,
        "bullets": bullets,
        "recommendations": recs,
    }
