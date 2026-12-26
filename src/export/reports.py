"""
CSV, JSON, and Publication-Grade PDF Technical Report Exporter (ReportLab + Matplotlib Agg).
"""
import csv
import html
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    Image,
)


def _clean_sim_for_json(sim_results: dict) -> dict:
    """Keep all KPIs, diagnosis, and CFD points while trimming overly long per-step arrays if desired."""
    out = {}
    for k, v in sim_results.items():
        if k in ("lap", "pull_lift", "pull_nolift") and isinstance(v, dict):
            sub = {}
            for sk, sv in v.items():
                if isinstance(sv, list) and len(sv) > 120:
                    # Downsample cleanly for readable JSON export
                    step = max(1, len(sv) // 80)
                    sub[sk] = sv[::step]
                else:
                    sub[sk] = sv
            out[k] = sub
        else:
            out[k] = v
    return out


def export_results_json(
    out_path: str,
    prop_data: dict,
    sim_results: dict,
    comparison_items: list[dict] | None = None,
    sim_config: dict | None = None,
) -> str:
    metro = {k: v for k, v in prop_data.get("metrology", {}).items() if k != "sections"}
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "app": "KaioScale UIM Formula 125 Hydro GP",
        "propeller": {
            "name": prop_data.get("name"),
            "source_path": prop_data.get("source_path"),
            "geom_hash": prop_data.get("geom_hash"),
            "metrology": metro,
            "sections_07": [s for s in prop_data.get("metrology", {}).get("sections", []) if abs(s.get("r_R", 0) - 0.70) < 0.05],
        },
        "sim_config": sim_config or {},
        "simulation": _clean_sim_for_json(sim_results),
        "comparison": [
            {
                "name": item.get("name"),
                "data_source": item.get("sim", {}).get("data_source"),
                "lap_time_s": item.get("sim", {}).get("lap", {}).get("lap_time_s"),
                "vmax_kmh": item.get("sim", {}).get("lap", {}).get("vmax_kmh"),
                "t_0_120_lift_s": item.get("sim", {}).get("pull_lift", {}).get("t_0_120_s"),
                "t_0_120_nolift_s": item.get("sim", {}).get("pull_nolift", {}).get("t_0_120_s"),
                "cfd_points": item.get("sim", {}).get("cfd_points", {}),
            }
            for item in (comparison_items or [])
        ],
    }
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(p)


def export_results_csv(
    out_path: str,
    prop_data: dict,
    sim_results: dict,
    matrix_points: list[dict] | None = None,
    sim_config: dict | None = None,
) -> str:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    metro = prop_data.get("metrology", {})
    lap = sim_results.get("lap", {})
    pl = sim_results.get("pull_lift", {})
    pnl = sim_results.get("pull_nolift", {})
    cfd = sim_results.get("cfd_points", {})

    with open(p, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["KaioScale - UIM Formula 125 Hydro GP Technical Report"])
        w.writerow(["Generated", datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
        w.writerow(["Propeller", prop_data.get("name", ""), "SHA-256", prop_data.get("geom_hash", ""), "Data Source", sim_results.get("data_source", "")])
        w.writerow([])

        w.writerow(["METROLOGIA / GEOMETRY"])
        w.writerow(["D_mm", "D_in", "Blades", "Rotation", "EAR", "Pitch_Entry_07_in", "Pitch_Chord_07_in", "Pitch_Exit_07_in", "Rake_deg", "t_TE_07_mm", "Hub_OD_mm", "Hub_Bore_mm"])
        w.writerow([
            metro.get("D_mm"), metro.get("D_in"), metro.get("n_blades"), metro.get("rotation"),
            metro.get("EAR"), metro.get("pitch_entry_07_in"), metro.get("pitch_chord_07_in"),
            metro.get("pitch_exit_07_in"), metro.get("te_rake_deg"), metro.get("t_te_07_mm"),
            metro.get("hub_od_mm"), metro.get("hub_bore_mm"),
        ])
        w.writerow([])

        w.writerow(["PUNTI MATRICE CFD / VOF"])
        w.writerow(["Point_ID", "Origine", "V_kmh", "RPM_Prop", "RPM_Eng", "Yaw_deg", "Waterline_m", "J", "Fz_N", "Fx_N", "Fy_N", "Q_Nm", "P_CV", "Eta_pct", "Q_pp_Nm"])
        for pid, pv in cfd.items():
            src_label = "CFD Reale OpenFOAM" if pv.get("source") == "cfd_real" else "Stima Geometrica"
            w.writerow([
                pid, src_label, pv.get("v_kmh"), pv.get("rpm_prop"), pv.get("rpm_eng"),
                pv.get("yaw_deg"), pv.get("waterline_y"), pv.get("J"), pv.get("Fz_N"),
                pv.get("Fx_N"), pv.get("Fy_N"), pv.get("Q_Nm"), pv.get("P_CV"),
                pv.get("eta_pct"), pv.get("Q_pp_Nm"),
            ])
        w.writerow([])

        w.writerow(["PRESTAZIONI DINAMICHE SIMULATE"])
        w.writerow(["Lap_Time_s", "Buoy1_s", "Buoy2_s", "Vmax_kmh", "RPM_Eng_Vmax", "0_100_Lift_s", "0_120_Lift_s", "0_120_Lift_m", "65_120_Lift_s", "0_120_NoLift_s", "Lift_Gain_s"])
        w.writerow([
            lap.get("lap_time_s"), lap.get("buoy1_time_s"), lap.get("buoy2_time_s"),
            lap.get("vmax_kmh"), pl.get("rpm_eng_vmax"),
            pl.get("t_0_100_s"), pl.get("t_0_120_s"), pl.get("s_0_120_m"), pl.get("t_65_120_s"),
            pnl.get("t_0_120_s"), sim_results.get("lift_gain_0_120_s"),
        ])
        w.writerow([])
        diag = sim_results.get("diagnosis_it", {})
        w.writerow(["DIAGNOSI AUTOMATICA", diag.get("status_code", ""), diag.get("headline", "")])
        for b in diag.get("bullets", []):
            w.writerow(["Nota", b])
        for r in diag.get("recommendations", []):
            w.writerow(["Consiglio", r])

    return str(p)


def _render_pdf_charts(tmp_dir: str, prop_data: dict, sim_results: dict, comparison_items: list[dict], lang: str) -> list[str]:
    paths = []
    lap = sim_results.get("lap", {})
    pl = sim_results.get("pull_lift", {})
    pnl = sim_results.get("pull_nolift", {})
    cfd = sim_results.get("cfd_points", {})

    # Chart 1: Lap Velocity vs AiM Reference + 0-120 Lift Pedal Acceleration
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.5, 3.8), dpi=160)
    fig.patch.set_facecolor("#FFFFFF")

    if lap.get("s") and lap.get("v_kmh"):
        ax1.plot(lap["s"], lap["v_kmh"], color="#0284C7", lw=2.2, label=prop_data.get("name", "Elica"))
        if lap.get("aim_v_kmh") and len(lap["aim_v_kmh"]) == len(lap["s"]):
            ax1.plot(lap["s"], lap["aim_v_kmh"], color="#64748B", lw=1.2, ls="--", label="Ref Telemetry")
    ax1.set_title("Profilo Velocità Giro (1171 m)" if lang == "it" else "Lap Speed Trace (1171 m)", fontsize=10, fontweight="bold")
    ax1.set_xlabel("Distanza s (m)" if lang == "it" else "Distance s (m)")
    ax1.set_ylabel("Velocità (km/h)" if lang == "it" else "Speed (km/h)")
    ax1.grid(True, alpha=0.25)
    ax1.legend(fontsize=8)

    if pl.get("t") and pl.get("v_kmh"):
        ax2.plot(pl["t"], pl["v_kmh"], color="#059669", lw=2.2, label="Con Lift Ottimale" if lang == "it" else "With Optimal Lift")
    if pnl.get("t") and pnl.get("v_kmh"):
        ax2.plot(pnl["t"], pnl["v_kmh"], color="#D97706", lw=1.6, ls="--", label="Lift Fisso 0 cm" if lang == "it" else "Fixed Lift 0 cm")
    ax2.axhline(120.0, color="#94A3B8", ls=":", lw=1.0)
    ax2.set_title("Partenza 0-120 km/h & Pedale Lift" if lang == "it" else "0-120 km/h Standing Launch & Lift", fontsize=10, fontweight="bold")
    ax2.set_xlabel("Tempo (s)" if lang == "it" else "Time (s)")
    ax2.set_ylabel("Velocità (km/h)" if lang == "it" else "Speed (km/h)")
    ax2.set_xlim(0, 22)
    ax2.grid(True, alpha=0.25)
    ax2.legend(fontsize=8)

    plt.tight_layout()
    p1 = os.path.join(tmp_dir, "chart_lap_launch.png")
    fig.savefig(p1, dpi=160)
    plt.close(fig)
    paths.append(p1)

    # Chart 2: CFD Points Thrust & Torque/Efficiency OR Multi-Prop Comparison
    if comparison_items and len(comparison_items) >= 2:
        fig2, (bx1, bx2) = plt.subplots(1, 2, figsize=(10.5, 3.6), dpi=160)
        names = [c.get("name", "?")[:14] for c in comparison_items]
        laps = [float(c.get("sim", {}).get("lap", {}).get("lap_time_s") or 0.0) for c in comparison_items]
        vmaxs = [float(c.get("sim", {}).get("lap", {}).get("vmax_kmh") or 0.0) for c in comparison_items]
        pal = ["#0284C7", "#059669", "#D97706", "#7C3AED", "#DC2626"]
        cols = [pal[i % len(pal)] for i in range(len(names))]
        bx1.bar(names, laps, color=cols, width=0.55)
        bx1.set_ylim(max(30.0, min([x for x in laps if x > 0] or [36]) - 1.5), max(laps or [41]) + 0.8)
        bx1.set_title("Confronto Tempo Giro (s)" if lang == "it" else "Lap Time Comparison (s)", fontsize=10, fontweight="bold")
        bx1.grid(True, axis="y", alpha=0.25)
        bx2.bar(names, vmaxs, color=cols, width=0.55)
        bx2.set_ylim(max(100.0, min([x for x in vmaxs if x > 0] or [120]) - 6.0), max(vmaxs or [138]) + 4.0)
        bx2.set_title("Confronto Vmax Rettilineo (km/h)" if lang == "it" else "Top Speed Vmax (km/h)", fontsize=10, fontweight="bold")
        bx2.grid(True, axis="y", alpha=0.25)
        plt.tight_layout()
        p2 = os.path.join(tmp_dir, "chart_comp.png")
        fig2.savefig(p2, dpi=160)
        plt.close(fig2)
        paths.append(p2)
    elif cfd:
        fig2, (bx1, bx2) = plt.subplots(1, 2, figsize=(10.5, 3.5), dpi=160)
        pids = list(cfd.keys())
        short_ids = [k.split("_")[0] + f"({int(cfd[k].get('v_kmh',0))})" for k in pids]
        fzs = [float(cfd[k].get("Fz_N", 0.0)) for k in pids]
        etas = [float(cfd[k].get("eta_pct", 0.0)) for k in pids]
        bx1.bar(short_ids, fzs, color="#0284C7", width=0.52)
        bx1.set_title("Spinta Fz (N) per Punto CFD" if lang == "it" else "CFD Thrust Fz (N)", fontsize=10, fontweight="bold")
        bx1.grid(True, axis="y", alpha=0.25)
        bx2.bar(short_ids, etas, color="#059669", width=0.52)
        bx2.set_title("Rendimento VOF eta (%)" if lang == "it" else "VOF Efficiency eta (%)", fontsize=10, fontweight="bold")
        bx2.grid(True, axis="y", alpha=0.25)
        plt.tight_layout()
        p2 = os.path.join(tmp_dir, "chart_cfd.png")
        fig2.savefig(p2, dpi=160)
        plt.close(fig2)
        paths.append(p2)

    return paths


def export_results_pdf(
    out_path: str,
    prop_data: dict,
    sim_results: dict,
    comparison_items: list[dict] | None = None,
    sim_config: dict | None = None,
    lang: str = "it",
) -> str:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    comp = list(comparison_items or [])
    cfg = dict(sim_config or {})

    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("KTitle", parent=styles["Heading1"], fontSize=18, textColor=colors.HexColor("#0C4A6E"), spaceAfter=4)
    sub_st = ParagraphStyle("KSub", parent=styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#475569"), spaceAfter=10)
    sec_st = ParagraphStyle("KSec", parent=styles["Heading2"], fontSize=12, textColor=colors.HexColor("#0369A1"), spaceBefore=10, spaceAfter=5)
    body_st = ParagraphStyle("KBody", parent=styles["Normal"], fontSize=9, leading=13, textColor=colors.HexColor("#0F172A"))
    warn_st = ParagraphStyle("KWarn", parent=styles["Normal"], fontSize=8.5, leading=12, textColor=colors.HexColor("#92400E"))

    doc = SimpleDocTemplate(
        str(p),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"KaioScale Report - {prop_data.get('name', 'Propeller')}",
    )

    story = []
    src_code = sim_results.get("data_source", "estimate")
    src_badge = (
        "CFD REALE OpenFOAM v2412 (Mozzo Chiuso)"
        if src_code == "cfd_real"
        else ("MISTO (OpenFOAM Reale + Stima)" if src_code == "mixed" else "STIMA GEOMETRICA (Surrogato Calibrato)")
    )

    esc_name = html.escape(str(prop_data.get("name", "")), quote=True)
    esc_hash = html.escape(str(prop_data.get("geom_hash", ""))[:12], quote=True)
    story.append(Paragraph("KaioScale — Report Tecnico Elica UIM Formula 125 Hydro GP", title_st))
    story.append(Paragraph(
        f"Elica: <b>{esc_name}</b> &nbsp;|&nbsp; Hash: {esc_hash} &nbsp;|&nbsp; "
        f"Origine Dati: <b>{src_badge}</b> &nbsp;|&nbsp; Data: {datetime.now().strftime('%d/%m/%Y %H:%M')}",
        sub_st,
    ))

    # 1. Metrology Table
    m = prop_data.get("metrology", {})
    story.append(Paragraph("1. Geometria e Metrologia Rilevata (Sezione 0.7R)" if lang == "it" else "1. Detected Propeller Metrology", sec_st))
    m_rows = [
        ["Diametro D", "Pale / Senso", "EAR", "Passo Ingresso", "Passo Corda 0.7R", "Passo Uscita", "Rake TE", "TE / Mozzo"],
        [
            f"{m.get('D_mm', 0):.2f} mm ({m.get('D_in', 0):.3f}\")",
            f"{m.get('n_blades', 3)} {m.get('rotation', 'LH')}",
            f"{m.get('EAR', 0):.3f}",
            f"{m.get('pitch_entry_07_in', 0):.2f}\"",
            f"{m.get('pitch_chord_07_in', 0):.2f}\"",
            f"{m.get('pitch_exit_07_in', 0):.2f}\"",
            f"{m.get('te_rake_deg', 0):.2f}°",
            f"TE {m.get('t_te_07_mm', 0):.2f} / OD {m.get('hub_od_mm', 0):.1f}",
        ],
    ]
    t_m = Table(m_rows, hAlign="LEFT", colWidths=[28*mm, 20*mm, 14*mm, 21*mm, 25*mm, 21*mm, 17*mm, 30*mm])
    t_m.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0C4A6E")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7.8),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_m)

    # 2. CFD Points Table
    story.append(Paragraph("2. Matrice Punti CFD / Idrodinamica" if lang == "it" else "2. CFD / Hydrodynamic Matrix Points", sec_st))
    cfd_rows = [["Punto", "Origine", "V (km/h)", "RPM Elica", "Deriva", "J", "Fz (N)", "Q (Nm)", "eta VOF", "Qpp (Nm)"]]
    for pid, pv in sim_results.get("cfd_points", {}).items():
        tag = "CFD Reale" if pv.get("source") == "cfd_real" else "Stima"
        cfd_rows.append([
            pid[:10],
            tag,
            f"{pv.get('v_kmh', 0):.0f}",
            f"{pv.get('rpm_prop', 0):.0f}",
            f"{pv.get('yaw_deg', 0):.0f}°",
            f"{pv.get('J', 0):.3f}",
            f"{pv.get('Fz_N', 0):+.1f}",
            f"{pv.get('Q_Nm', 0):.2f}",
            f"{pv.get('eta_pct', 0):.1f}%",
            f"{pv.get('Q_pp_Nm', 0):.1f}",
        ])
    t_c = Table(cfd_rows, hAlign="LEFT", colWidths=[20*mm, 18*mm, 16*mm, 18*mm, 14*mm, 14*mm, 18*mm, 18*mm, 18*mm, 18*mm])
    t_c.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0369A1")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7.8),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(t_c)

    # 3. Dynamic Lap & 0-120 Summary
    lap = sim_results.get("lap", {})
    pl = sim_results.get("pull_lift", {})
    pnl = sim_results.get("pull_nolift", {})
    story.append(Paragraph("3. Simulazione Dinamica Giro (1171.2 m) & Partenza 0-120 km/h" if lang == "it" else "3. Lap & Standing Launch Simulation", sec_st))
    k_rows = [
        ["Tempo Giro", "Boa 1 / Boa 2", "Vmax Rettilineo", "RPM @ Vmax", "0-100 (Lift)", "0-120 (Lift)", "65-120 (Lift)", "0-120 (No Lift)", "Peso / Acqua"],
        [
            f"{lap.get('lap_time_s', 0):.2f} s",
            f"{lap.get('buoy1_time_s', 0):.2f} / {lap.get('buoy2_time_s', 0):.2f} s",
            f"{lap.get('vmax_kmh', 0):.1f} km/h",
            f"{pl.get('rpm_eng_vmax', 0):.0f}",
            f"{pl.get('t_0_100_s', '-') or '-'} s",
            f"{pl.get('t_0_120_s', '-') or '-'} s ({pl.get('s_0_120_m', '-') or '-'} m)",
            f"{pl.get('t_65_120_s', '-') or '-'} s",
            f"{pnl.get('t_0_120_s', '-') or '-'} s",
            f"{cfg.get('mass_kg', 190):.0f} kg / {cfg.get('water_state', 'flat')}",
        ],
    ]
    t_k = Table(k_rows, hAlign="LEFT", colWidths=[18*mm, 24*mm, 22*mm, 19*mm, 18*mm, 26*mm, 18*mm, 21*mm, 22*mm])
    t_k.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_k)
    story.append(Spacer(1, 5))

    # 4. Diagnosis
    diag = sim_results.get("diagnosis_it" if lang == "it" else "diagnosis_en", {})
    esc_st = html.escape(str(diag.get("status_code", "")), quote=True)
    esc_hl = html.escape(str(diag.get("headline", "")), quote=True)
    story.append(Paragraph(f"4. Diagnosi Ingegneristica: [{esc_st}] {esc_hl}", sec_st))
    for b in diag.get("bullets", []):
        story.append(Paragraph(f"• {html.escape(str(b), quote=True)}", body_st))
    for r in diag.get("recommendations", []):
        story.append(Paragraph(f"→ <b>Consiglio setup:</b> {html.escape(str(r), quote=True)}", body_st))

    story.append(Spacer(1, 4))
    story.append(Paragraph(
        "<b>Nota metodologica interFoam:</b> Il solver OpenFOAM VOF aria/acqua senza modello di cavitazione a cambio di fase "
        "produce valori assoluti di coppia e rendimento inferiori rispetto alla supercavitazione reale su lago. "
        "La validità tecnica del test è nel confronto relativo A/B a parità di dominio e mozzo chiuso (close_hub_bore=True).",
        warn_st,
    ))

    with tempfile.TemporaryDirectory() as td:
        img_paths = _render_pdf_charts(td, prop_data, sim_results, comp, lang)
        story.append(Spacer(1, 6))
        for ip in img_paths:
            story.append(Image(ip, width=176 * mm, height=62 * mm))
            story.append(Spacer(1, 4))

        doc.build(story)

    return str(p)
