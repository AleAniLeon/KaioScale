"""
RoxAI Deterministic Telemetry Engineering Diagnostics & Insights ("Chicche") Engine.

Extracts 100% factual, zero-hallucination engineering findings directly from real
telemetry signals (NEVER fabricates channels or numbers):
  1. Thermal Health & Lap-over-Lap Drift (H2O / EGT / CHT overheating, cold-seize load risk, thermal climb)
  2. Propeller Ventilation / Cavitation Slip Spikes (RPM surge + Speed drop/stall on water) & Pitch Load Balance
  3. Engine Powerband Health (over-rev >14.350/14.800 rpm, buoy-exit bogging/sottocoppia, sharp RPM misfire drops)
  4. Theoretical Best Lap (best-sector sum) & Exact Weakest Sector / Buoy Time Loss
  5. Stint Consistency Index & Pace Degradation
  6. Direct Comparison Delta Hotspots (top distance zones losing/gaining time vs reference lap)
  7. Sensor & Electrical Integrity (battery voltage sag, GPS dropout/freeze, flatlined/saturated probes)
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

import numpy as np

from .analysis import LapComparisonResult, build_session_summary, compare_laps
from .models import TelemetryChannel, TelemetrySession, format_delta_time, format_lap_time
from .rox_ai_guardrails import sanitize_telemetry_field


@dataclass
class RoxFinding:
    """Single factual diagnostic finding or engineering insight derived from telemetry data."""

    category: str       # "thermal" | "engine" | "propeller" | "driving" | "comparison" | "sensors"
    severity: str       # "critical" | "warning" | "insight" | "ok"
    title: str
    detail: str
    recommendation: str
    metric_badge: str = ""
    follow_up_prompt: str = ""


@dataclass
class RoxDiagnosticReport:
    """Complete structured diagnostic snapshot feeding both UI insight cards and RoxAI LLM."""

    session_id: str
    session_name: str
    vehicle_class: str  # "boat_f125" | "kart" | "generic"
    is_oval: bool
    lap_count: int
    best_lap_number: int | None
    best_lap_s: float | None
    theoretical_best_s: float | None
    recoverable_margin_s: float | None
    consistency_pct: float | None
    lap_std_s: float | None
    available_channels: list[str]
    findings: list[RoxFinding] = field(default_factory=list)
    metrics_summary: dict = field(default_factory=dict)
    quick_prompts: list[str] = field(default_factory=list)

    def critical_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "critical")

    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "warning")

    def to_prompt_context(self) -> str:
        """Compact sanitized JSON block embedded inside `<TELEMETRY_DATA>` for the LLM."""
        payload = {
            "sessione": sanitize_telemetry_field(self.session_name, 80),
            "classe_veicolo": self.vehicle_class,
            "circuito_ovale": self.is_oval,
            "numero_giri": self.lap_count,
            "miglior_giro_n": self.best_lap_number,
            "miglior_giro_s": round(self.best_lap_s, 3) if self.best_lap_s is not None else None,
            "giro_teorico_s": round(self.theoretical_best_s, 3) if self.theoretical_best_s is not None else None,
            "margine_recuperabile_s": round(self.recoverable_margin_s, 3) if self.recoverable_margin_s is not None else None,
            "consistenza_pct": round(self.consistency_pct, 1) if self.consistency_pct is not None else None,
            "canali_disponibili": [sanitize_telemetry_field(c, 40) for c in self.available_channels[:28]],
            "metriche": self.metrics_summary,
            "rilevamenti": [
                {
                    "categoria": f.category,
                    "gravita": f.severity,
                    "titolo": sanitize_telemetry_field(f.title, 90),
                    "dettaglio": sanitize_telemetry_field(f.detail, 220),
                    "azione": sanitize_telemetry_field(f.recommendation, 180),
                }
                for f in self.findings[:12]
            ],
        }
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _classify_vehicle(session: TelemetrySession, is_oval: bool, max_speed_kmh: float | None, max_rpm: float | None) -> str:
    txt = f"{session.vehicle} {session.track} {session.name} {session.notes}".lower()
    if any(k in txt for k in ("f125", "hydro", "barca", "boat", "scafo", "uim", "os125", "o125", "motonaut", "elica")):
        return "boat_f125"
    if any(k in txt for k in ("kart", "kz", "okj", "rotax", "x30", "mini", "south garda", "lonato", "adria", "franciacorta", "sarno")):
        return "kart"
    if is_oval and (max_speed_kmh or 0.0) >= 95.0:
        return "boat_f125"
    if (max_rpm or 0.0) >= 13200.0 and (max_speed_kmh or 0.0) >= 115.0:
        return "boat_f125"
    return "generic"


def _find_matching_channels(channels: dict[str, TelemetryChannel], category: str, keywords: tuple[str, ...]) -> list[TelemetryChannel]:
    out: list[TelemetryChannel] = []
    for ch in channels.values():
        low = ch.name.lower()
        if (category and ch.category == category) or any(k in low for k in keywords):
            if ch not in out and len(ch.values) >= 5:
                out.append(ch)
    return out


def _detect_temperature_findings(
    session: TelemetrySession,
    channels: dict[str, TelemetryChannel],
    vehicle_class: str,
    rpm_ch: TelemetryChannel | None,
    findings: list[RoxFinding],
    metrics: dict,
) -> None:
    temp_chs = _find_matching_channels(
        channels,
        "temperature",
        ("temp", "h2o", "water", "acqua", "egt", "cht", "exhaust", "scarico", "head", "testa"),
    )
    if not temp_chs:
        return

    temp_stats: dict[str, dict] = {}
    is_boat = vehicle_class == "boat_f125"

    for ch in temp_chs:
        vals = np.asarray(ch.values, dtype=np.float64)
        times = np.asarray(ch.time_s, dtype=np.float64)
        fin = np.isfinite(vals) & np.isfinite(times)
        if not np.any(fin):
            continue
        v_fin = vals[fin]
        t_fin = times[fin]
        t_min, t_max, t_mean = float(np.min(v_fin)), float(np.max(v_fin)), float(np.mean(v_fin))
        low = ch.name.lower()
        temp_stats[ch.name] = {
            "min": round(t_min, 1),
            "mean": round(t_mean, 1),
            "max": round(t_max, 1),
            "unit": ch.unit or "°C",
        }

        # Flatline / broken probe check
        if len(v_fin) >= 40 and (t_max - t_min) < 0.05 and (t_max <= 0.1 or t_max >= 950.0):
            findings.append(
                RoxFinding(
                    category="sensors",
                    severity="warning",
                    title=f"Sonda '{ch.name}' bloccata o scollegata",
                    detail=f"Il canale '{ch.name}' rimane fisso a {t_mean:.1f} {ch.unit or '°C'} per tutta la sessione.",
                    recommendation="Verifica cablaggio, connettore termocoppia/NTC e configurazione ingresso su MyChron.",
                    metric_badge=f"{t_mean:.0f} {ch.unit or '°C'} fisso",
                    follow_up_prompt=f"Perché la sonda {ch.name} risulta fissa a {t_mean:.1f}?",
                )
            )
            continue

        is_egt = any(k in low for k in ("egt", "exhaust", "scarico", "gas"))
        is_cht = any(k in low for k in ("cht", "head", "testa", "candela"))
        is_h2o = (not is_egt and not is_cht) or any(k in low for k in ("h2o", "water", "acqua", "cool"))

        if is_egt:
            if t_max >= 720.0:
                findings.append(
                    RoxFinding(
                        category="thermal",
                        severity="critical",
                        title=f"Picco EGT critico ({t_max:.0f} °C) — Rischio detonazione",
                        detail=f"'{ch.name}' ha raggiunto {t_max:.0f} °C (media {t_mean:.0f} °C), sopra la soglia di sicurezza 2T (~720 °C).",
                        recommendation="Ingrassa subito il getto massimo / carburazione e controlla cielo pistone e anticipo.",
                        metric_badge=f"EGT {t_max:.0f} °C",
                        follow_up_prompt="Analizza il picco EGT: in quale giro e punto del circuito sale di più?",
                    )
                )
            elif t_max >= 675.0:
                findings.append(
                    RoxFinding(
                        category="thermal",
                        severity="warning",
                        title=f"EGT elevata ({t_max:.0f} °C) — Carburazione al limite",
                        detail=f"'{ch.name}' ha toccato {t_max:.0f} °C (media {t_mean:.0f} °C). Margine termico ridotto in allungo.",
                        recommendation="Valuta 2–4 punti in più di getto massimo o verifica eventuale aspirazione d'aria.",
                        metric_badge=f"EGT {t_max:.0f} °C",
                        follow_up_prompt="Come posso riportare in sicurezza la temperatura EGT?",
                    )
                )
        elif is_cht:
            if t_max >= 215.0:
                findings.append(
                    RoxFinding(
                        category="thermal",
                        severity="critical",
                        title=f"Temperatura testata CHT critica ({t_max:.0f} °C)",
                        detail=f"'{ch.name}' ha superato 215 °C (picco {t_max:.0f} °C, media {t_mean:.0f} °C).",
                        recommendation="Riduci il carico termico: controlla raffreddamento, anticipo e miscela prima di rientrare.",
                        metric_badge=f"CHT {t_max:.0f} °C",
                        follow_up_prompt="Spiega l'anomalia CHT e come intervenire in sicurezza.",
                    )
                )
            elif t_max >= 195.0:
                findings.append(
                    RoxFinding(
                        category="thermal",
                        severity="warning",
                        title=f"Temperatura testata CHT alta ({t_max:.0f} °C)",
                        detail=f"'{ch.name}' ha raggiunto {t_max:.0f} °C (media {t_mean:.0f} °C).",
                        recommendation="Monitora il trend sui giri consecutivi e verifica carburazione / squish.",
                        metric_badge=f"CHT {t_max:.0f} °C",
                        follow_up_prompt="La temperatura testata CHT è in crescita nei giri?",
                    )
                )
        elif is_h2o:
            crit_thr = 74.0 if is_boat else 85.0
            warn_thr = 65.0 if is_boat else 72.0
            if t_max >= crit_thr:
                cause = (
                    "presa acqua scafo/piede parzialmente ostruita, portata pompa o carburazione magra"
                    if is_boat
                    else "radiatore parzializzato, bolla d'aria o carburazione magra"
                )
                findings.append(
                    RoxFinding(
                        category="thermal",
                        severity="critical",
                        title=f"Surriscaldamento acqua H2O ({t_max:.1f} °C)",
                        detail=f"'{ch.name}' ha raggiunto {t_max:.1f} °C (media {t_mean:.1f} °C), oltre la soglia critica ({crit_thr:.0f} °C).",
                        recommendation=f"Controlla immediatamente {cause}.",
                        metric_badge=f"H2O {t_max:.1f} °C",
                        follow_up_prompt="Analizza il surriscaldamento H2O: sale costantemente giro dopo giro?",
                    )
                )
            elif t_max >= warn_thr:
                findings.append(
                    RoxFinding(
                        category="thermal",
                        severity="warning",
                        title=f"Temperatura acqua H2O elevata ({t_max:.1f} °C)",
                        detail=f"'{ch.name}' ha toccato {t_max:.1f} °C (media {t_mean:.1f} °C, finestra ideale 48–62 °C).",
                        recommendation="Verifica flusso circuito di raffreddamento e valuta una carburazione leggermente più ricca.",
                        metric_badge=f"H2O {t_max:.1f} °C",
                        follow_up_prompt="Cosa indica la temperatura acqua H2O in questa sessione?",
                    )
                )

            # Cold-seize risk: high RPM while water temp is still cold (< 38 °C)
            if rpm_ch is not None and len(rpm_ch.values) >= 10:
                rpm_at_t = np.interp(t_fin, rpm_ch.time_s, rpm_ch.values)
                cold_load = (v_fin < 38.0) & (rpm_at_t > 10500.0)
                if int(np.sum(cold_load)) >= 5:
                    t_cold = float(np.min(v_fin[cold_load]))
                    rpm_cold = float(np.max(rpm_at_t[cold_load]))
                    findings.append(
                        RoxFinding(
                            category="thermal",
                            severity="warning",
                            title="Carico motore a freddo — Rischio grippaggio",
                            detail=f"Rilevati {rpm_cold:.0f} RPM con '{ch.name}' a soli {t_cold:.1f} °C (sotto 38 °C).",
                            recommendation="Completa il riscaldamento fino a almeno 42–45 °C prima di aprire al 100%.",
                            metric_badge=f"{t_cold:.0f} °C @ {rpm_cold/1000:.1f}k",
                            follow_up_prompt="In che momento il motore è stato tirato a freddo?",
                        )
                    )

        # Lap-over-lap thermal drift detection (>= 3 laps)
        if len(session.laps) >= 3:
            lap_means: list[tuple[int, float]] = []
            for lp in session.laps:
                m = (t_fin >= lp.start_s) & (t_fin <= lp.end_s)
                if int(np.sum(m)) >= 5:
                    lap_means.append((lp.lap_number, float(np.mean(v_fin[m]))))
            if len(lap_means) >= 3:
                xs = np.array([x[0] for x in lap_means], dtype=np.float64)
                ys = np.array([x[1] for x in lap_means], dtype=np.float64)
                slope = float(np.polyfit(xs, ys, 1)[0])
                delta_tot = ys[-1] - ys[0]
                drift_thr = 1.6 if is_h2o else (12.0 if is_egt else 4.0)
                if slope >= drift_thr and delta_tot >= drift_thr * 2.0:
                    findings.append(
                        RoxFinding(
                            category="thermal",
                            severity="warning",
                            title=f"Deriva termica crescente su '{ch.name}' (+{slope:.1f} °C/giro)",
                            detail=(
                                f"La media per giro di '{ch.name}' sale da {ys[0]:.1f} °C (Giro {lap_means[0][0]}) "
                                f"a {ys[-1]:.1f} °C (Giro {lap_means[-1][0]}), Δ totale +{delta_tot:.1f} °C."
                            ),
                            recommendation="La temperatura non si stabilizza: verifica portata raffreddamento e carburazione su stint lungo.",
                            metric_badge=f"+{slope:.1f} °C/giro",
                            follow_up_prompt=f"Analizza la deriva termica giro dopo giro su {ch.name}.",
                        )
                    )

    if temp_stats:
        metrics["temperature"] = temp_stats

    # --- High-Performance 2-Stroke Thermal Coupling & WOT EGT Climb Diagnostics ---
    egt_ch = next((c for c in temp_chs if any(k in c.name.lower() for k in ("egt", "exhaust", "scarico", "gas"))), None)
    h2o_ch = next(
        (c for c in temp_chs if c is not egt_ch and any(k in c.name.lower() for k in ("h2o", "water", "acqua", "cool"))),
        None,
    )
    if egt_ch is not None and h2o_ch is not None:
        e_max = temp_stats.get(egt_ch.name, {}).get("max")
        w_max = temp_stats.get(h2o_ch.name, {}).get("max")
        if e_max is not None and w_max is not None:
            w_warn = 65.0 if is_boat else 72.0
            if e_max >= 675.0 and w_max <= (w_warn - 3.0):
                findings.append(
                    RoxFinding(
                        category="thermal",
                        severity="warning",
                        title="Diagnostica 2T: EGT alta con H2O regolare (Carburazione magra)",
                        detail=(
                            f"EGT a {e_max:.0f} °C mentre l'acqua H2O resta stabile a {w_max:.1f} °C: "
                            "il raffreddamento funziona, lo stress termico nasce in camera di combustione."
                        ),
                        recommendation="Aumenta il getto massimo (+3/+5 punti), verifica spillo/livello vaschetta, anticipo accensione e possibili aspirazioni d'aria.",
                        metric_badge="Magro 2T",
                        follow_up_prompt="Perché l'EGT è alta mentre l'H2O è normale sul mio 2 tempi?",
                    )
                )
            elif w_max >= w_warn and e_max <= 635.0:
                findings.append(
                    RoxFinding(
                        category="thermal",
                        severity="warning",
                        title="Diagnostica 2T: H2O alta con EGT regolare (Portata raffreddamento)",
                        detail=(
                            f"Acqua H2O a {w_max:.1f} °C mentre EGT resta contenuta ({e_max:.0f} °C): "
                            "la combustione non è magra, il limite è lo smaltimento termico del circuito acqua."
                        ),
                        recommendation=(
                            "Controlla presa acqua sul piede/scafo, tubazioni strozzate, termostato/by-pass o girante pompa."
                            if is_boat
                            else "Controlla portata pompa acqua, spurgo aria radiatore e apertura tendina radiatore."
                        ),
                        metric_badge="Flusso H2O",
                        follow_up_prompt="Come distinguo un problema di raffreddamento H2O da carburazione magra sul 2T?",
                    )
                )

    # End-of-straight WOT EGT Climb (classic 2T lean main jet / float bowl fuel starvation detector)
    speed_ch_ref = session.find_speed_channel()
    if egt_ch is not None and speed_ch_ref is not None and len(egt_ch.values) >= 40:
        ev = np.asarray(egt_ch.values, dtype=np.float64)
        et = np.asarray(egt_ch.time_s, dtype=np.float64)
        fin_e = np.isfinite(ev) & np.isfinite(et)
        if int(np.sum(fin_e)) >= 30:
            ev, et = ev[fin_e], et[fin_e]
            sp_e = np.interp(et, speed_ch_ref.time_s, speed_ch_ref.values)
            vmax_e = float(np.nanmax(sp_e))
            wot = sp_e >= 0.90 * vmax_e
            if int(np.sum(wot)) >= 12:
                # Check sharpest continuous WOT segment EGT slope
                idx_w = np.where(wot)[0]
                splits = np.where(np.diff(idx_w) > 3)[0] + 1
                segs = np.split(idx_w, splits)
                max_climb = 0.0
                for seg in segs:
                    if len(seg) >= 8 and (et[seg[-1]] - et[seg[0]]) >= 1.8:
                        climb = float(ev[seg[-1]] - ev[seg[0]])
                        if climb > max_climb:
                            max_climb = climb
                if max_climb >= 45.0 and float(np.max(ev[wot])) >= 655.0:
                    metrics["wot_egt_climb_c"] = round(max_climb, 1)
                    findings.append(
                        RoxFinding(
                            category="thermal",
                            severity="warning",
                            title=f"Salita EGT a pieno gas (+{max_climb:.0f} °C in rettilineo)",
                            detail=(
                                f"Durante l'allungo (>90% Vmax) l'EGT sale di +{max_climb:.0f} °C fino a {float(np.max(ev[wot])):.0f} °C: "
                                "sintomo tipico di getto massimo scarso o svuotamento vaschetta/pescaggio carburante."
                            ),
                            recommendation="Controlla livello galleggiante, portata rubinetto/pompa benzina e aumenta il getto massimo.",
                            metric_badge=f"WOT +{max_climb:.0f} °C",
                            follow_up_prompt="L'EGT che sale in fondo al rettilineo indica getto massimo magro o pescaggio?",
                        )
                    )


def _detect_engine_and_prop_findings(
    session: TelemetrySession,
    speed_ch: TelemetryChannel | None,
    rpm_ch: TelemetryChannel | None,
    vehicle_class: str,
    findings: list[RoxFinding],
    metrics: dict,
) -> None:
    if rpm_ch is None or len(rpm_ch.values) < 20:
        return
    rpm_v = np.asarray(rpm_ch.values, dtype=np.float64)
    rpm_t = np.asarray(rpm_ch.time_s, dtype=np.float64)
    fin = np.isfinite(rpm_v) & np.isfinite(rpm_t) & (rpm_v > 500.0)
    if int(np.sum(fin)) < 15:
        return
    rv = rpm_v[fin]
    rt = rpm_t[fin]
    rpm_max = float(np.max(rv))
    rpm_p98 = float(np.percentile(rv, 98))
    rpm_mean = float(np.mean(rv))
    is_boat = vehicle_class == "boat_f125"

    metrics["rpm"] = {
        "max": round(rpm_max, 0),
        "p98": round(rpm_p98, 0),
        "mean": round(rpm_mean, 0),
    }

    # 0. High-Performance 2-Stroke Powerband ("On-The-Pipe") Zone Breakdown
    if is_boat:
        pipe_lo, pipe_hi = 11600.0, 14350.0
    else:
        pipe_lo = max(8500.0, rpm_p98 * 0.78)
        pipe_hi = max(pipe_lo + 1200.0, rpm_p98 * 0.985)
    active_rv = rv[rv >= 4000.0]
    if len(active_rv) >= 25:
        pct_off_pipe = float(np.mean(active_rv < pipe_lo) * 100.0)
        pct_on_pipe = float(np.mean((active_rv >= pipe_lo) & (active_rv <= pipe_hi)) * 100.0)
        pct_overrev = float(np.mean(active_rv > pipe_hi) * 100.0)
        metrics["powerband_2t"] = {
            "band_rpm": [round(pipe_lo, 0), round(pipe_hi, 0)],
            "pct_off_pipe": round(pct_off_pipe, 1),
            "pct_on_pipe": round(pct_on_pipe, 1),
            "pct_overrev": round(pct_overrev, 1),
        }
        if pct_off_pipe >= 32.0:
            findings.append(
                RoxFinding(
                    category="engine",
                    severity="insight",
                    title=f"2T fuori coppia ('off-pipe') per il {pct_off_pipe:.0f}% del giro",
                    detail=(
                        f"Il 2 tempi rimane in risonanza/coppia piena ({pipe_lo:.0f}–{pipe_hi:.0f} RPM) solo per il {pct_on_pipe:.0f}% del tempo "
                        f"e scende sotto {pipe_lo:.0f} RPM per il {pct_off_pipe:.0f}%."
                    ),
                    recommendation=(
                        "Velocità in boa troppo bassa o elica troppo carica: mantieni più scorrimento in curva, anticipa il pedale lift o valuta passo -0.25\"."
                        if is_boat
                        else "Rapporto finale troppo lungo o spillo/carburazione ai medi grassa: prova +1/+2 denti di corona e verifica ingresso curva."
                    ),
                    metric_badge=f"On-Pipe {pct_on_pipe:.0f}%",
                    follow_up_prompt="Come tengo il mio 2 tempi più a lungo in coppia (on the pipe)?",
                )
            )
        elif pct_overrev >= 14.0 and is_boat:
            findings.append(
                RoxFinding(
                    category="propeller",
                    severity="warning",
                    title=f"2T oltre il picco di espansione ({pct_overrev:.0f}% > {pipe_hi:.0f} RPM)",
                    detail=(
                        f"Per il {pct_overrev:.0f}% del giro giri oltre {pipe_hi:.0f} RPM, dove l'espansione 125 2T mura "
                        "e aumenta calore su pistone e banco senza guadagnare spinta."
                    ),
                    recommendation="Carica leggermente l'elica (+0.25\" passo o cup) oppure verifica la curva di ritardo anticipo oltre 14.000 RPM.",
                    metric_badge=f"Over-rev {pct_overrev:.0f}%",
                    follow_up_prompt="Come sfrutto la curva dell'espansione 2T senza murare in fuorigiri?",
                )
            )

    # 0b. 2-Stroke Off-Throttle High-RPM Seize Risk ("Grippaggio in Rilascio")
    if len(rv) >= 40:
        dt_r = np.diff(rt)
        drpm_s = np.diff(rv) / np.maximum(0.02, dt_r)
        # Sustained sharp RPM drop starting from >12.800 RPM (closed throttle at high piston speed -> oil starvation!)
        decel_hi = (rv[:-1] >= 12800.0) & (drpm_s <= -1800.0)
        if int(np.sum(decel_hi)) >= 8:
            metrics["high_rpm_offthrottle_events"] = int(np.sum(decel_hi))
            # Raise explicit 2T lubrication insight if EGT/H2O is also warm
            temp_m = metrics.get("temperature") or {}
            any_hot = any(
                (v.get("max", 0) >= 655.0 if "egt" in k.lower() else v.get("max", 0) >= 64.0)
                for k, v in temp_m.items()
            )
            if any_hot:
                findings.append(
                    RoxFinding(
                        category="engine",
                        severity="insight",
                        title="Attenzione lubrificazione 2T in rilascio ad alti giri",
                        detail=(
                            "Rilevati rilasci netti da >12.800 RPM con temperature motore elevate: "
                            "sul 2 tempi a gas chiuso cala l'apporto di olio/miscela con pistone ad alta velocità."
                        ),
                        recommendation="Verifica getto minimo/vite aria (mai troppo magro in chiusura), parzializza dolcemente prima della boa o dai un micro-colpetto di gas.",
                        metric_badge="Rilascio 2T",
                        follow_up_prompt="Come prevengo il grippaggio in rilascio sul motore 2 tempi ad alte prestazioni?",
                    )
                )

    # 1. Over-rev / powerband balance (UIM F125 2T peaks 13.800-14.100, drops >14.350, danger >14.800)
    if is_boat:
        if rpm_max >= 14800.0:
            findings.append(
                RoxFinding(
                    category="engine",
                    severity="critical",
                    title=f"Fuorigiri critico ({rpm_max:.0f} RPM)",
                    detail=f"Picco a {rpm_max:.0f} RPM (98° percentile {rpm_p98:.0f} RPM): oltre la soglia di sicurezza 2T 125 cc (14.800 RPM).",
                    recommendation="Elica troppo scarica o ventilazione in rettilineo: aumenta passo/cup (+0.25\"..+0.5\") o riduci altezza piede.",
                    metric_badge=f"{rpm_max:.0f} RPM",
                    follow_up_prompt="In quali giri e punti della pista il motore va in fuorigiri?",
                )
            )
        elif rpm_p98 >= 14380.0:
            findings.append(
                RoxFinding(
                    category="propeller",
                    severity="warning",
                    title=f"Motore oltre il picco di potenza ({rpm_p98:.0f} RPM)",
                    detail=f"In allungo giri stabilmente a {rpm_p98:.0f} RPM (max {rpm_max:.0f} RPM): sopra 14.350 RPM il 125 2T cala di potenza.",
                    recommendation="L'elica risulta leggermente scarica: prova un passo leggermente più lungo o maggior cup sul bordo d'uscita.",
                    metric_badge=f"P98 {rpm_p98:.0f} RPM",
                    follow_up_prompt="L'elica è scarica o carica secondo i miei giri motore e Vmax?",
                )
            )
        elif 9500.0 <= rpm_max <= 13350.0:
            findings.append(
                RoxFinding(
                    category="propeller",
                    severity="insight",
                    title=f"Regime massimo contenuto ({rpm_max:.0f} RPM) — Elica carica",
                    detail=f"Il motore raggiunge al massimo {rpm_max:.0f} RPM, sotto la finestra ottimale di potenza UIM F125 (13.800–14.100 RPM).",
                    recommendation="Elica troppo carica/passo lungo oppure motore grasso: prova passo -0.25\" o verifica altezza trim/lift.",
                    metric_badge=f"Max {rpm_max:.0f} RPM",
                    follow_up_prompt="Perché il motore non supera i 13.400 RPM? Dipende da elica o carburazione?",
                )
            )

    # 2. Sharp RPM drop / misfire check (sudden drop > 850 RPM in <= 0.35s while at high speed)
    dt = np.diff(rt)
    drpm = np.diff(rv)
    valid_step = (dt > 0.01) & (dt <= 0.35)
    misfire_idx = np.where(valid_step & (rv[:-1] > 11000.0) & (drpm < -850.0))[0]
    if speed_ch is not None and len(misfire_idx) > 0:
        sp_at_t = np.interp(rt, speed_ch.time_s, speed_ch.values)
        true_misfires = [
            int(i)
            for i in misfire_idx
            if i + 2 < len(sp_at_t) and sp_at_t[i] > 70.0 and (sp_at_t[i + 1] - sp_at_t[i]) > -2.0
        ]
        if len(true_misfires) >= 2:
            worst = true_misfires[0]
            findings.append(
                RoxFinding(
                    category="engine",
                    severity="warning",
                    title=f"Possibili buchi/misfire motore ({len(true_misfires)} eventi)",
                    detail=(
                        f"Rilevati {len(true_misfires)} cali bruschi di RPM (> 850 RPM in < 0.3 s) a pieno carico "
                        f"(es. -{abs(drpm[worst]):.0f} RPM a {sp_at_t[worst]:.1f} km/h)."
                    ),
                    recommendation="Verifica candela, bobina/massa accensione, pescaggio carburante o falso contatto sensore RPM.",
                    metric_badge=f"{len(true_misfires)} cali RPM",
                    follow_up_prompt="Analizza i cali bruschi di RPM: sono misfire o solo rilascio gas?",
                )
            )

    # 3. Propeller Ventilation / Cavitation Slip Detector (RPM jumps >= +500 while speed stagnates or drops!)
    if speed_ch is not None and len(speed_ch.values) >= 20:
        sp_at_t = np.interp(rt, speed_ch.time_s, speed_ch.values)
        dt_med = float(np.median(dt[dt > 0])) if np.any(dt > 0) else 0.05
        win = max(1, min(15, int(round(0.40 / max(0.01, dt_med)))))
        if len(rv) > win + 5:
            drpm_w = rv[win:] - rv[:-win]
            dsp_w = sp_at_t[win:] - sp_at_t[:-win]
            sp_base = sp_at_t[:-win]
            cav_mask = (sp_base > 40.0) & (rv[:-win] > 8000.0) & (drpm_w >= 500.0) & (dsp_w <= 0.4)
            cav_indices = np.where(cav_mask)[0]
            events: list[tuple[float, float, float]] = []
            last_ev_t = -99.0
            for idx in cav_indices:
                ts = float(rt[idx + win])
                if ts - last_ev_t >= 1.5:
                    events.append((ts, float(drpm_w[idx]), float(sp_base[idx])))
                    last_ev_t = ts
            if events:
                top_ev = max(events, key=lambda e: e[1])
                lap_tag = ""
                for lp in session.laps:
                    if lp.start_s <= top_ev[0] <= lp.end_s:
                        lap_tag = f" nel Giro {lp.lap_number}"
                        break
                ev_label = "ventilazione/cavitazione elica" if is_boat else "pattinamento/slittamento trazione"
                findings.append(
                    RoxFinding(
                        category="propeller",
                        severity="warning" if len(events) >= 3 else "insight",
                        title=f"Rilevati {len(events)} picchi di {ev_label}",
                        detail=(
                            f"Impennata fino a +{top_ev[1]:.0f} RPM senza aumento di velocità "
                            f"(a {top_ev[2]:.1f} km/h{lap_tag}): sintomo di scarico d'acqua / cavitazione."
                        ),
                        recommendation=(
                            "Su acqua mossa o in uscita boa anticipa/gradua il rilascio del lift o aumenta leggermente il cup dell'elica."
                            if is_boat
                            else "Controlla trazione in uscita curva, pressione gomme e progressività sul gas."
                        ),
                        metric_badge=f"{len(events)} picchi slip",
                        follow_up_prompt=f"Spiega i {len(events)} eventi di {ev_label} rilevati e come ridurli.",
                    )
                )
                metrics["slip_events"] = len(events)

        vmax = float(np.nanmax(sp_at_t))
        hi_mask = (sp_at_t >= 0.90 * vmax) & (rv >= 7000.0)
        if int(np.sum(hi_mask)) >= 5:
            ratio_kmh_krpm = float(np.median(sp_at_t[hi_mask] / (rv[hi_mask] / 1000.0)))
            metrics["kmh_per_1000rpm_top"] = round(ratio_kmh_krpm, 2)

        # Buoy-exit bogging / sottocoppia check (boat 2T < 10.200 RPM while moving 55-95 km/h)
        if is_boat:
            mid_mask = (sp_at_t >= 55.0) & (sp_at_t <= 95.0) & (rv > 5000.0)
            if int(np.sum(mid_mask)) >= 10:
                rpm_exit_p10 = float(np.percentile(rv[mid_mask], 10))
                metrics["rpm_buoy_p10"] = round(rpm_exit_p10, 0)
                if rpm_exit_p10 < 10200.0:
                    findings.append(
                        RoxFinding(
                            category="driving",
                            severity="insight",
                            title=f"Sottocoppia in uscita boa ({rpm_exit_p10:.0f} RPM)",
                            detail=f"In percorrenza/uscita boa (55–95 km/h) il motore scende fino a {rpm_exit_p10:.0f} RPM, sotto la coppia piena 2T.",
                            recommendation="Mantieni più velocità di scorrimento in boa oppure usa il pedale lift in uscita per far salire prima il regime.",
                            metric_badge=f"Boa {rpm_exit_p10:.0f} RPM",
                            follow_up_prompt="Come evito il sottocoppia in uscita boa?",
                        )
                    )


def _detect_driving_and_sector_findings(
    session: TelemetrySession,
    comparison: LapComparisonResult | None,
    findings: list[RoxFinding],
    metrics: dict,
) -> tuple[bool, float | None, float | None, float | None, float | None]:
    valid_laps = [lp for lp in session.laps if lp.is_valid and lp.duration_s > 3.0]
    if not valid_laps:
        return False, None, None, None, None

    full_laps = [lp for lp in valid_laps if lp.lap_type == "full"] or valid_laps
    durs = np.array([lp.duration_s for lp in full_laps], dtype=np.float64)
    best_lap = full_laps[int(np.argmin(durs))]
    best_s = float(best_lap.duration_s)

    clean_laps = [lp for lp in full_laps if lp.duration_s <= best_s * 1.25]
    clean_durs = np.array([lp.duration_s for lp in clean_laps], dtype=np.float64)
    lap_std: float | None = None
    consistency_pct: float | None = None
    if len(clean_durs) >= 3:
        lap_std = float(np.std(clean_durs))
        consistency_pct = max(0.0, min(100.0, 100.0 * (1.0 - lap_std / max(1.0, float(np.mean(clean_durs))) * 5.0)))
        metrics["consistency_pct"] = round(consistency_pct, 1)
        metrics["lap_std_s"] = round(lap_std, 3)

    # Use active comparison if it covers >=2 clean laps, otherwise run lightweight compare_laps for exact sectors
    eff_cmp = comparison
    if eff_cmp is None or len(eff_cmp.sector_times_by_lap) < min(2, len(clean_laps)):
        try:
            lap_nums = [lp.lap_number for lp in clean_laps[:12]]
            if lap_nums:
                eff_cmp = compare_laps(session, best_lap.lap_number, lap_nums, [], axis_mode="distance")
        except Exception:
            eff_cmp = comparison

    is_oval = bool(eff_cmp.is_oval_course) if eff_cmp is not None else False
    theo_best_s: float | None = None
    recoverable_s: float | None = None

    if eff_cmp is not None and len(eff_cmp.sector_times_by_lap) >= 2:
        sec_labels = eff_cmp.sector_labels or ["S1", "S2", "S3"]
        n_sec = len(sec_labels)
        sec_rows = [
            secs
            for secs in eff_cmp.sector_times_by_lap.values()
            if len(secs) == n_sec and all(math.isfinite(x) and x > 0.2 for x in secs)
        ]
        if len(sec_rows) >= 2:
            mat = np.array(sec_rows, dtype=np.float64)
            best_secs = np.min(mat, axis=0)
            theo_best_s = float(np.sum(best_secs))
            recoverable_s = max(0.0, best_s - theo_best_s)
            metrics["theoretical_best_s"] = round(theo_best_s, 3)
            metrics["recoverable_margin_s"] = round(recoverable_s, 3)
            metrics["best_sectors_s"] = {lbl: round(float(v), 3) for lbl, v in zip(sec_labels, best_secs)}

            mean_loss = np.mean(mat - best_secs[None, :], axis=0)
            worst_si = int(np.argmax(mean_loss))
            worst_lbl = sec_labels[worst_si]
            worst_loss_s = float(mean_loss[worst_si])
            if recoverable_s >= 0.06 or worst_loss_s >= 0.08:
                findings.append(
                    RoxFinding(
                        category="driving",
                        severity="insight",
                        title=f"Giro Teorico {format_lap_time(theo_best_s)} (margine -{recoverable_s:.2f} s)",
                        detail=(
                            f"Sommando i tuoi migliori settori ({', '.join(f'{l} {v:.2f}s' for l, v in zip(sec_labels, best_secs))}) "
                            f"vali {format_lap_time(theo_best_s)}. Il settore più incostante è **{worst_lbl}** "
                            f"(media +{worst_loss_s:.2f} s dal tuo best)."
                        ),
                        recommendation=f"Concentrati sulla ripetibilità in {worst_lbl}: hai già dimostrato di poterci andare {worst_loss_s:.2f} s più forte.",
                        metric_badge=f"-{recoverable_s:.2f} s potenz.",
                        follow_up_prompt=f"Perché perdo tempo nel settore {worst_lbl} e come posso avvicinarmi al giro teorico?",
                    )
                )

    # Comparison Delta Hotspots (when user is actively comparing 2+ laps)
    if comparison is not None and comparison.gain_loss_segments:
        ref_n = comparison.ref_lap_number
        u = comparison.x_unit
        for ln, gl in list(comparison.gain_loss_segments.items())[:2]:
            l0, l1 = gl["worst_loss_range"]
            g0, g1 = gl["best_gain_range"]
            loss_s = float(gl["worst_loss_delta_s"])
            gain_s = float(gl["best_gain_delta_s"])
            metrics[f"compare_lap_{ln}_vs_{ref_n}"] = {
                "worst_zone": f"{l0:.0f}-{l1:.0f}{u} ({format_delta_time(loss_s)})",
                "best_zone": f"{g0:.0f}-{g1:.0f}{u} ({format_delta_time(gain_s)})",
            }
            if loss_s >= 0.06:
                findings.append(
                    RoxFinding(
                        category="comparison",
                        severity="insight",
                        title=f"Giro {ln} vs Rif. G{ref_n}: zona critica {l0:.0f}–{l1:.0f} {u}",
                        detail=(
                            f"Tra {l0:.0f} e {l1:.0f} {u} il Giro {ln} perde {format_delta_time(loss_s)} "
                            f"rispetto al Giro {ref_n} (guadagno max {format_delta_time(gain_s)} tra {g0:.0f} e {g1:.0f} {u})."
                        ),
                        recommendation=f"Sposta il cursore tra {l0:.0f} e {l1:.0f} {u} per confrontare velocità minima, RPM e traiettoria.",
                        metric_badge=format_delta_time(loss_s),
                        follow_up_prompt=f"Spiega cosa succede tra {l0:.0f} e {l1:.0f} {u} tra Giro {ln} e Giro {ref_n}.",
                    )
                )

    return is_oval, theo_best_s, recoverable_s, consistency_pct, lap_std


def _detect_sensor_health_findings(
    channels: dict[str, TelemetryChannel],
    findings: list[RoxFinding],
    metrics: dict,
) -> None:
    batt_chs = _find_matching_channels(channels, "analog", ("batt", "volt", "vbatt", "v_bat", "tens"))
    for ch in batt_chs:
        vals = np.asarray(ch.values, dtype=np.float64)
        fin = vals[np.isfinite(vals)]
        if len(fin) < 5:
            continue
        vmin, vmax = float(np.min(fin)), float(np.max(fin))
        metrics["battery_v"] = {"min": round(vmin, 2), "max": round(vmax, 2)}
        if vmax > 6.5 and vmin < 11.3:
            findings.append(
                RoxFinding(
                    category="sensors",
                    severity="warning",
                    title=f"Calo tensione batteria ({vmin:.2f} V)",
                    detail=f"'{ch.name}' è sceso a {vmin:.2f} V (picco {vmax:.2f} V): rischio cali di scintilla o reset acquisizione.",
                    recommendation="Ricarica o controlla la batteria 12 V e le connessioni di massa/statore.",
                    metric_badge=f"{vmin:.1f} V min",
                    follow_up_prompt="Il calo di tensione batteria può influire su accensione o sensori?",
                )
            )
        elif 2.5 <= vmax <= 5.0 and vmin < 3.55:
            findings.append(
                RoxFinding(
                    category="sensors",
                    severity="warning",
                    title=f"Batteria MyChron scarica ({vmin:.2f} V)",
                    detail=f"Tensione interna '{ch.name}' scesa a {vmin:.2f} V.",
                    recommendation="Ricarica il MyChron prima della prossima manche per evitare interruzioni di log.",
                    metric_badge=f"{vmin:.2f} V",
                    follow_up_prompt="Quanto margine ha ancora la batteria del MyChron?",
                )
            )

    sat_chs = _find_matching_channels(channels, "gps", ("sat", "nsat", "gps_sats"))
    for ch in sat_chs:
        vals = np.asarray(ch.values, dtype=np.float64)
        fin = vals[np.isfinite(vals)]
        if len(fin) >= 10:
            s_min = float(np.min(fin))
            s_med = float(np.median(fin))
            metrics["gps_sats"] = {"min": int(round(s_min)), "median": int(round(s_med))}
            if s_min < 5:
                findings.append(
                    RoxFinding(
                        category="sensors",
                        severity="warning",
                        title=f"Segnale GPS debole ({int(round(s_min))} satelliti min)",
                        detail=f"Durante la sessione i satelliti GPS sono scesi a {int(round(s_min))} (mediana {int(round(s_med))}).",
                        recommendation="Verifica posizionamento libero dell'antenna GPS / MyChron lontano da carbonio o schermature metalliche.",
                        metric_badge=f"{int(round(s_min))} sat min",
                        follow_up_prompt="Il segnale GPS debole ha alterato la velocità o la mappa giri?",
                    )
                )


def run_rox_telemetry_diagnostics(
    session: TelemetrySession | None,
    comparison: LapComparisonResult | None = None,
    extra_channels: dict[str, TelemetryChannel] | None = None,
) -> RoxDiagnosticReport | None:
    """
    Run the full deterministic RoxAI engineering diagnostic scan on `session`.
    Pure CPU/NumPy (< 25 ms), zero network calls, zero hallucinated metrics.
    """
    if session is None:
        return None

    channels = dict(session.channels)
    if extra_channels:
        channels.update(extra_channels)

    summary = build_session_summary(session)
    speed_ch = session.find_speed_channel()
    rpm_ch = session.find_rpm_channel()

    findings: list[RoxFinding] = []
    metrics: dict = {
        "session_duration_s": round(session.duration_s, 2),
        "track": sanitize_telemetry_field(session.track, 60),
        "vehicle": sanitize_telemetry_field(session.vehicle, 60),
        "device": sanitize_telemetry_field(session.device, 48),
        "max_speed_kmh": round(summary.max_speed_kmh, 2) if summary.max_speed_kmh is not None else None,
        "avg_speed_kmh": round(summary.avg_speed_kmh, 2) if summary.avg_speed_kmh is not None else None,
        "min_corner_speed_kmh": round(summary.min_corner_speed_kmh, 2) if summary.min_corner_speed_kmh is not None else None,
        "max_rpm": round(summary.max_rpm, 0) if summary.max_rpm is not None else None,
        "max_lat_g": round(summary.max_lat_g, 2) if summary.max_lat_g is not None else None,
        "has_gps": session.has_gps,
        "laps": [
            {"n": lp.lap_number, "s": round(lp.duration_s, 3), "type": lp.lap_type}
            for lp in session.laps[:25]
        ],
    }

    is_oval, theo_s, rec_s, cons_pct, lap_std = _detect_driving_and_sector_findings(
        session, comparison, findings, metrics
    )
    vehicle_class = _classify_vehicle(session, is_oval, summary.max_speed_kmh, summary.max_rpm)
    _detect_temperature_findings(session, channels, vehicle_class, rpm_ch, findings, metrics)
    _detect_engine_and_prop_findings(session, speed_ch, rpm_ch, vehicle_class, findings, metrics)
    _detect_sensor_health_findings(channels, findings, metrics)

    sev_rank = {"critical": 0, "warning": 1, "insight": 2, "ok": 3}
    findings.sort(key=lambda f: sev_rank.get(f.severity, 9))

    if not findings:
        findings.append(
            RoxFinding(
                category="driving",
                severity="ok",
                title="Nessuna anomalia critica rilevata",
                detail=(
                    f"Sessione '{session.name}' regolare su {len(session.laps)} giri"
                    + (f" (miglior giro {format_lap_time(summary.best_lap_s)})." if summary.best_lap_s else ".")
                ),
                recommendation="Seleziona due giri a confronto e chiedi a RoxAI dove rifinire velocità minima e uscita boa.",
                metric_badge="OK",
                follow_up_prompt="Dammi comunque 3 consigli pratici per migliorare il tempo sul giro da questi dati.",
            )
        )

    quick_prompts: list[str] = ["Diagnosi completa di questa sessione"]
    for f in findings:
        if f.follow_up_prompt and f.follow_up_prompt not in quick_prompts:
            quick_prompts.append(f.follow_up_prompt)
        if len(quick_prompts) >= 4:
            break
    defaults = [
        "Come posso abbassare il tempo sul giro?",
        "Controlla temperature, RPM e salute motore",
        "Analizza regresso elica, cavitazione e uscita boa",
    ]
    for d in defaults:
        if len(quick_prompts) >= 4:
            break
        if d not in quick_prompts:
            quick_prompts.append(d)

    return RoxDiagnosticReport(
        session_id=session.session_id,
        session_name=session.name,
        vehicle_class=vehicle_class,
        is_oval=is_oval,
        lap_count=len(session.laps),
        best_lap_number=summary.best_lap_number,
        best_lap_s=summary.best_lap_s,
        theoretical_best_s=theo_s,
        recoverable_margin_s=rec_s,
        consistency_pct=cons_pct,
        lap_std_s=lap_std,
        available_channels=sorted(channels.keys()),
        findings=findings,
        metrics_summary=metrics,
        quick_prompts=quick_prompts[:4],
    )
