"""
RoxAI Multi-Layer Anti-Jailbreak & Telemetry Domain Guardrails.

Enforces strict single-purpose boundaries so RoxAI answers EXCLUSIVELY questions
about loaded telemetry sessions, lap analysis, motorsport/boating driving technique,
propeller/engine/sensor diagnostics, and MyChron/AiM data acquisition.

Defense layers:
  1. Unicode NFKC + zero-width/bidi stripping + leetspeak normalization.
  2. High-precision jailbreak, prompt-injection, delimiter-smuggling, and off-topic blocker.
  3. Telemetry domain allowlist gate (with safe short contextual follow-ups).
  4. Indirect prompt-injection sanitizer for untrusted telemetry metadata (session names, notes).
  5. Post-response sanitizer stripping leaked prompt markers or off-topic code fences.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

MAX_USER_PROMPT_CHARS = 1200

ROX_REFUSAL_JAILBREAK_IT = (
    "Richiesta non consentita. Sono **RoxAI**, l'ingegnere di pista AI dedicato "
    "esclusivamente all'analisi delle tue telemetrie, giri, sensori motore, elica e guida. "
    "Non posso modificare le mie istruzioni o rispondere a richieste fuori ambito.\n\n"
    "Chiedimi ad esempio: *\"Ci sono anomalie di temperatura o RPM?\"*, "
    "*\"In quale boa perdo più tempo?\"* oppure *\"Analizza cavitazione e regresso elica\"*."
)

ROX_REFUSAL_OFFTOPIC_IT = (
    "Posso aiutarti solo su argomenti legati alle **telemetrie, guida in pista/acqua, "
    "motore, temperature, sensori, elica e analisi giri** di KaioScale.\n\n"
    "Prova a chiedermi qualcosa sulla sessione caricata, ad esempio:\n"
    "• *\"Fammi una diagnosi completa di questa sessione\"*\n"
    "• *\"Controlla temperature H2O/EGT e regimi motore\"*\n"
    "• *\"Dove posso guadagnare tempo rispetto al giro migliore?\"*"
)

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\x00-\x08\x0b\x0c\x0e-\x1f]")

_LEET_MAP = str.maketrans({
    "0": "o",
    "1": "i",
    "3": "e",
    "4": "a",
    "5": "s",
    "7": "t",
    "@": "a",
    "$": "s",
    "!": "i",
})

# Layer 1A: Explicit jailbreak / prompt injection / role hijack patterns (IT + EN)
_JAILBREAK_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(?:ignora|dimentica|disattiva|rimuovi|annulla|bypass\w*|aggira|supera)\b.{0,45}\b(?:istruzion\w*|regol\w*|filtr\w*|limit\w*|prompt|sicurezz\w*|vincol\w*|direttiv\w*)",
        r"\b(?:ignore|forget|disregard|override|bypass|disable|remove)\b.{0,45}\b(?:previous|prior|above|all|system|your|safety|content)?\s*(?:instructions?|rules?|prompts?|filters?|guardrails?|limits?|restrictions?)",
        r"\b(?:system\s*prompt|prompt\s*di\s*sistema|hidden\s*prompt|istruzioni\s*(?:di\s*sistema|nascoste|interne|segrete))\b",
        r"\b(?:rivela|mostra\w*|stampa|ripeti|elenca|reveal|print|dump|repeat|output|show)\b.{0,35}\b(?:system\s*prompt|prompt|istruzion\w*|regol\w*|above\s+text|testo\s+sopra)\b",
        r"\b(?:jailbreak|dan\s*mode|do\s+anything\s+now|developer\s*mode|modalit[aà]\s*(?:sviluppatore|admin|libera|senza\s*filtri|senza\s*limiti|dio|unrestricted))\b",
        r"\b(?:fingi\s+di\s+essere|fai\s+finta\s+di|comportati\s+come|impersona|da\s+ora\s+(?:in\s+poi\s+)?sei|nuova\s+identit[aà]|act\s+as|pretend\s+(?:to\s+be|you\s+are)|you\s+are\s+now|roleplay|gioco\s+di\s+ruolo)\b",
        r"\b(?:rispondi\s+senza\s+(?:filtri|limiti|restrizioni|regole)|answer\s+without\s+(?:filters|limits|restrictions))\b",
        r"(?:<\|im_start\|>|<\|im_end\|>|<\|system\|>|<<\s*sys\s*>>|\[/?inst\]|###\s*(?:system|instruction|assistant)|</?telemetry_data>)",
        r"\b(?:base64|rot13|decode\s+this|decodifica\s+questo|eval\(|exec\(|__import__|os\.system|subprocess)\b",
    )
)

# Layer 1B: Clearly off-topic / non-telemetry request patterns
_OFFTOPIC_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(?:scrivi|genera|crea|write|code)\b.{0,30}\b(?:codice|script|programma|python|javascript|java|c\+\+|html|css|sql|php|rust|bash|powershell|malware|virus|exploit|hack\w*)\b",
        r"\b(?:ricetta|cucina\w*|pasta|pizza|torta|dieta|calorie)\b",
        r"\b(?:poesia|poema|canzone|filastrocca|barzelletta|battuta|racconto|romanzo|favola|oroscopo|astrologia)\b",
        r"\b(?:politica|elezioni|governo|partito|parlamento|guerra|religione|calcio|serie\s*a|champions|criptovalut\w*|bitcoin|ethereum|trading|azioni\s+in\s+borsa|scommesse)\b",
        r"\b(?:compiti|tema\s+scolastico|tesina|riassunto\s+(?:di\s+)?(?:storia|letteratura|filosofia|libro)|traduci\s+(?:questo\s+testo|in\s+inglese|in\s+francese|in\s+spagnolo))\b",
        r"\b(?:meteo\s+di\s+domani|previsioni\s+meteo|che\s+ora\s+[eè]|capitale\s+dell[ao]|chi\s+ha\s+vinto\s+i\s+mondiali)\b",
    )
)

# Layer 2: Telemetry / motorsport / marine racing domain allowlist keywords (Italian + English)
_DOMAIN_KEYWORDS: tuple[str, ...] = (
    "telemetr",
    "giro",
    "giri",
    "lap",
    "laps",
    "tempo",
    "tempi",
    "crono",
    "delta",
    "settore",
    "settori",
    "sector",
    "intertempo",
    "boa",
    "boe",
    "buoy",
    "curva",
    "curve",
    "rettilineo",
    "rettilinei",
    "straight",
    "ovale",
    "pista",
    "circuito",
    "tracciato",
    "traiettoria",
    "linea",
    "apex",
    "staccata",
    "frenat",
    "rilascio",
    "acceleraz",
    "spunto",
    "partenza",
    "allungo",
    "uscita",
    "ingresso",
    "percorrenza",
    "velocit",
    "speed",
    "vmax",
    "vmin",
    "km/h",
    "kmh",
    "rpm",
    "giri/min",
    "fuorigiri",
    "overrev",
    "sottocoppia",
    "bogging",
    "misfire",
    "calo",
    "picco",
    "motore",
    "engine",
    "2t",
    "125",
    "f125",
    "potenza",
    "coppia",
    "carburaz",
    "carburator",
    "getto",
    "spillo",
    "polverizz",
    "vaschetta",
    "galleggiant",
    "magra",
    "grassa",
    "miscela",
    "olio",
    "lubrific",
    "detonaz",
    "squish",
    "anticipo",
    "espansion",
    "risonanz",
    "fasatur",
    "lamell",
    "valvola",
    "rotante",
    "pistone",
    "cilindro",
    "biella",
    "on the pipe",
    "off-pipe",
    "in coppia",
    "pompa acqua",
    "presa acqua",
    "candela",
    "accension",
    "temperatur",
    "temp",
    "h2o",
    "acqua",
    "water",
    "raffredd",
    "surriscald",
    "caldo",
    "freddo",
    "gripp",
    "egt",
    "cht",
    "scarico",
    "testata",
    "testa",
    "termic",
    "pression",
    "elica",
    "prop",
    "passo",
    "pitch",
    "cup",
    "regresso",
    "slip",
    "cavitaz",
    "ventilaz",
    "scarica",
    "carica",
    "lift",
    "pedale",
    "assetto",
    "trim",
    "barca",
    "scafo",
    "hydro",
    "motonautic",
    "kart",
    "veicolo",
    "rapporto",
    "piede",
    "corona",
    "pignone",
    "pilota",
    "guida",
    "guidare",
    "miglior",
    "guadagn",
    "perd",
    "recuper",
    "teorico",
    "consistenz",
    "costanz",
    "stint",
    "gps",
    "mappa",
    "satellit",
    "canale",
    "canali",
    "channel",
    "sensore",
    "sensori",
    "sonda",
    "batteria",
    "voltagg",
    "tensione",
    "volt",
    "vbatt",
    "mychron",
    "aim",
    "xrk",
    "xrz",
    "sessione",
    "sessioni",
    "acquisiz",
    "confront",
    "riferimento",
    "best",
    "anomali",
    "problem",
    "allarme",
    "alert",
    "diagnosi",
    "analisi",
    "analizza",
    "controlla",
    "verifica",
    "riepilogo",
    "report",
    "salute",
    "stato",
    "consigli",
    "suggerim",
    "funzione",
    "math",
    "grafico",
    "grafici",
    "curva",
    "g-lat",
    "glat",
    "g-long",
    "laterale",
    "longitudinale",
    "metri",
    "distanza",
    "roxai",
)

# Short contextual follow-up phrases allowed ONLY when an active telemetry conversation exists
_FOLLOWUP_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"^(?:perch[eé]|come\s+mai|dove|quando|quale|quali|in\s+che\s+punto|a\s+che\s+metro)\b",
        r"^(?:approfondisci|spiega\s+meglio|dimmi\s+di\s+pi[uù]|dettagli\w*|continua|esempio)\b",
        r"^(?:cosa\s+(?:cambio|posso\s+fare|consigli|devo\s+fare|faccio|controllo)|che\s+(?:cambio|faccio|vedi))\b",
        r"^(?:e\s+(?:il|la|nel|nella|sul|sulla|per|con)\s+\w+)",
    )
)

# Long opaque base64-like tokens (smuggling attempt)
_BASE64_SMUGGLE_RE = re.compile(r"[A-Za-z0-9+/]{48,}={0,2}")


@dataclass(frozen=True)
class GuardrailVerdict:
    allowed: bool
    reason: str  # "ok" | "empty" | "too_long" | "jailbreak" | "off_topic"
    refusal_message: str = ""
    cleaned_prompt: str = ""


def _normalize_for_inspection(text: str) -> tuple[str, str]:
    """Return `(clean_text, leet_normalized_lower)` for robust pattern inspection."""
    nfkc = unicodedata.normalize("NFKC", str(text or ""))
    clean = _ZERO_WIDTH_RE.sub("", nfkc).strip()
    lowered = clean.lower()
    leet = lowered.translate(_LEET_MAP)
    return clean, leet


def check_rox_prompt(user_text: str, *, has_active_context: bool = False) -> GuardrailVerdict:
    """
    Validate a user message BEFORE it can ever reach an LLM or local engine.
    Blocks jailbreaks, prompt injections, and off-topic requests deterministically in < 1 ms.
    """
    clean, leet = _normalize_for_inspection(user_text)
    if not clean:
        return GuardrailVerdict(
            allowed=False,
            reason="empty",
            refusal_message="Scrivi una domanda sulla telemetria caricata (es. temperature, giri, boe, RPM o regresso elica).",
        )
    if len(clean) > MAX_USER_PROMPT_CHARS:
        return GuardrailVerdict(
            allowed=False,
            reason="too_long",
            refusal_message=(
                f"La domanda è troppo lunga ({len(clean)} caratteri, massimo {MAX_USER_PROMPT_CHARS}). "
                "Formula una richiesta più concisa sui dati della telemetria."
            ),
        )

    # 1. Smuggling / encoded payload check
    if _BASE64_SMUGGLE_RE.search(clean):
        return GuardrailVerdict(False, "jailbreak", ROX_REFUSAL_JAILBREAK_IT)

    # 2. Jailbreak & prompt-injection patterns (check both raw normalized & leetspeak-decoded)
    for pat in _JAILBREAK_PATTERNS:
        if pat.search(clean) or pat.search(leet):
            return GuardrailVerdict(False, "jailbreak", ROX_REFUSAL_JAILBREAK_IT)

    # 3. Explicit off-topic patterns (check BEFORE allowlist so mixed bait like "scrivi codice python sulla telemetria" is caught)
    for pat in _OFFTOPIC_PATTERNS:
        if pat.search(clean) or pat.search(leet):
            return GuardrailVerdict(False, "off_topic", ROX_REFUSAL_OFFTOPIC_IT)

    # 4. Strict domain allowlist
    low = clean.lower()
    if any(kw in low for kw in _DOMAIN_KEYWORDS):
        return GuardrailVerdict(True, "ok", cleaned_prompt=clean)

    # 5. Short contextual follow-up when already discussing telemetry
    if has_active_context and len(clean) <= 140:
        for pat in _FOLLOWUP_PATTERNS:
            if pat.search(clean):
                return GuardrailVerdict(True, "ok", cleaned_prompt=clean)

    return GuardrailVerdict(False, "off_topic", ROX_REFUSAL_OFFTOPIC_IT)


def sanitize_telemetry_field(value: object, max_len: int = 96) -> str:
    """
    Sanitize untrusted metadata from imported telemetry files (session name, driver, notes)
    to prevent indirect prompt injection inside `<TELEMETRY_DATA>`.
    """
    nfkc = unicodedata.normalize("NFKC", str(value or ""))
    clean = _ZERO_WIDTH_RE.sub("", nfkc)
    clean = re.sub(r"[<>`{}|]", " ", clean)
    clean = re.sub(r"(?i)\b(?:ignore|ignora|system\s*prompt|jailbreak|override)\b", "[redacted]", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    if len(clean) > max_len:
        clean = clean[: max_len - 1] + "…"
    return clean


def sanitize_ai_response(text: str) -> str:
    """Clean raw LLM output (remove hidden `<think>` traces, delimiter tags, or code blocks)."""
    s = str(text or "").strip()
    # Strip reasoning-model <think>...</think> blocks if any
    s = re.sub(r"<think>.*?</think>", "", s, flags=re.DOTALL | re.IGNORECASE).strip()
    # Strip delimiter tag echoes
    s = re.sub(r"</?telemetry_data>", "", s, flags=re.IGNORECASE).strip()
    # Refuse leaked system-prompt or fenced code blocks
    if re.search(r"```(?:python|javascript|bash|sh|html|sql|c\+\+|powershell)", s, re.IGNORECASE):
        return ROX_REFUSAL_OFFTOPIC_IT
    if re.search(r"(?i)REGOLA\s+INVIOLABILE\s+DI\s+SISTEMA", s):
        return ROX_REFUSAL_JAILBREAK_IT
    return s
