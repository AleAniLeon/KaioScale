"""
Race Studio-Style Math Channels ("Aggiungi Funzione") Engine for KaioScale Telemetry (MIT).

Features:
  - 100% safe AST-based vectorized NumPy evaluator (NEVER calls Python `eval()` or `exec()`).
  - Supports exact channel references (`ch("GPS Speed")` or `[GPS Speed]`), sanitized identifiers
    (`GPS_Speed`, `RPM`, `Water_Temp`), and convenient aliases (`Speed`, `RPM`, `Time`, `Dist`).
  - Rich Race Studio telemetry function library: `deriv`, `integ`, `smooth`/`movavg`, `lowpass`,
    `delay`, `delta`, `clamp`, `if`/`where`, `abs`, `sqrt`, `sin`, `cos`, `tan`, `atan2`,
    `log`, `log10`, `exp`, `min`, `max`, `mean`, `peak`.
  - Ready-to-use Hydroplane / Motonautica & Race Studio templates (Propeller Slip %, Speed/1000 RPM,
    Computed Longitudinal G, Combined G, Thrust Power Index, Moving Average Filter).
  - Strictly NaN/Inf/divide-by-zero safe with clear Italian error messages.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
import math
import re
import uuid

import numpy as np

from .models import TelemetryChannel, TelemetrySession


class MathChannelError(ValueError):
    """Raised with an intelligible Italian message when a math channel formula is invalid."""


@dataclass
class MathChannelDef:
    """User-defined Race Studio-style computed math channel."""

    channel_id: str
    name: str
    expression: str
    unit: str = ""
    color: str = "#8B5CF6"
    dec_pts: int = 2
    description: str = ""
    enabled: bool = True

    def __post_init__(self) -> None:
        if not self.channel_id:
            self.channel_id = uuid.uuid4().hex[:12]
        self.name = str(self.name or "").strip()
        self.expression = str(self.expression or "").strip()
        self.unit = str(self.unit or "").strip()
        self.color = str(self.color or "#8B5CF6").strip()
        self.dec_pts = max(0, min(5, int(self.dec_pts)))


MATH_CHANNEL_PRESETS: tuple[dict[str, str], ...] = (
    {
        "title": "Regresso / Slip Elica F125 (%)",
        "name": "Slip Elica",
        "unit": "%",
        "color": "#E11D48",
        "dec_pts": "1",
        "expression": "clamp((1 - (Speed / 3.6) / max((RPM / 1.5556 / 60) * 0.305, 0.5)) * 100, -15, 100)",
        "description": "Slip teorico elica su rapporto piede 1.5556:1 e passo 0.305 m (12\") — modifica il passo in metri per la tua elica.",
    },
    {
        "title": "Rapporto Velocità / 1000 RPM",
        "name": "Vel / 1000 RPM",
        "unit": "km/h/krpm",
        "color": "#0EA5E9",
        "dec_pts": "2",
        "expression": "if(RPM > 2000, Speed / (RPM / 1000), 0)",
        "description": "Efficienza di avanzamento (km/h per 1000 giri motore): cala in cavitazione/ventilazione in boa.",
    },
    {
        "title": "Accelerazione Longitudinale da GPS (g)",
        "name": "Acc Long (dV/dt)",
        "unit": "g",
        "color": "#10B981",
        "dec_pts": "2",
        "expression": "smooth(deriv(Speed / 3.6) / 9.80665, 9)",
        "description": "Accelerazione longitudinale derivata dalla velocità GPS filtrata (utile per valutare l'uscita boa e il lift).",
    },
    {
        "title": "G Combinato (Totale)",
        "name": "G Combinato",
        "unit": "g",
        "color": "#F59E0B",
        "dec_pts": "2",
        "expression": "sqrt([GPS InlineAcc]**2 + [GPS LateralAcc]**2)",
        "description": "Modulo dell'accelerazione totale (longitudinale + laterale in boa).",
    },
    {
        "title": "Indice Spinta Motonautica (V · a)",
        "name": "Indice Spinta",
        "unit": "W/kg",
        "color": "#8B5CF6",
        "dec_pts": "1",
        "expression": "max(0, (Speed / 3.6) * smooth(deriv(Speed / 3.6), 9))",
        "description": "Potenza specifica di accelerazione (velocità × accelerazione longitudinale) per confrontare la spinta in uscita boa.",
    },
    {
        "title": "Gradiente RPM (dRPM/dt)",
        "name": "dRPM/dt",
        "unit": "rpm/s",
        "color": "#D97706",
        "dec_pts": "0",
        "expression": "smooth(deriv(RPM), 9)",
        "description": "Rapidità di salita/calo giri motore (evidenzia ventilazione elica o perdita di presa).",
    },
    {
        "title": "Velocità Filtrata (Media Mobile)",
        "name": "Velocità Smooth",
        "unit": "km/h",
        "color": "#2563EB",
        "dec_pts": "1",
        "expression": "smooth(Speed, 11)",
        "description": "Curva velocità filtrata con media mobile centrata a 11 campioni.",
    },
    {
        "title": "RPM Filtrati (Media Mobile)",
        "name": "RPM Smooth",
        "unit": "rpm",
        "color": "#EC4899",
        "dec_pts": "0",
        "expression": "smooth(RPM, 11)",
        "description": "Curva giri motore pulita dai picchi di accensione/disturbo.",
    },
)


def sanitize_channel_identifier(name: str) -> str:
    """Convert any channel name like `GPS Speed` into a valid identifier `GPS_Speed`."""
    s = re.sub(r"[^A-Za-z0-9_]", "_", str(name or "").strip())
    s = re.sub(r"_+", "_", s).strip("_")
    if not s or s[0].isdigit():
        s = f"CH_{s}"
    return s


def _preprocess_brackets(expr: str) -> str:
    """
    Translate Race Studio syntax to valid Python AST expressions safely:
      - Bracket channel references `[GPS Speed]` -> `ch("GPS Speed")`
      - Function-style conditional `if(cond, a, b)` -> `where(cond, a, b)` (since `if` is a Python keyword)
    """
    out: list[str] = []
    i = 0
    n = len(expr)
    in_quote: str | None = None
    while i < n:
        c = expr[i]
        if in_quote:
            out.append(c)
            if c == in_quote and (i == 0 or expr[i - 1] != "\\"):
                in_quote = None
            i += 1
            continue
        if c in ("'", '"'):
            in_quote = c
            out.append(c)
            i += 1
            continue
        if c == "[":
            end = expr.find("]", i + 1)
            if end < 0:
                raise MathChannelError("Parentesi quadra '[' aperta ma non chiusa nel nome canale.")
            ch_nm = expr[i + 1 : end].strip()
            if not ch_nm:
                raise MathChannelError("Nome canale vuoto dentro '[]'.")
            esc = ch_nm.replace("\\", "\\\\").replace('"', '\\"')
            out.append(f'ch("{esc}")')
            i = end + 1
            continue
        # Function-style `if(...)` (not preceded by identifier character)
        if (
            expr[i : i + 2].lower() == "if"
            and (i == 0 or not (expr[i - 1].isalnum() or expr[i - 1] == "_"))
        ):
            j = i + 2
            while j < n and expr[j] in (" ", "\t"):
                j += 1
            if j < n and expr[j] == "(":
                out.append("where")
                i += 2
                continue
        out.append(c)
        i += 1
    return "".join(out)


def _smooth_nan_safe(arr: np.ndarray, window: int) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float64)
    w = max(1, min(251, int(round(window))))
    if w <= 1 or len(a) < 3:
        return a.copy()
    if w % 2 == 0:
        w += 1
    valid = np.isfinite(a).astype(np.float64)
    vals = np.where(np.isfinite(a), a, 0.0)
    kernel = np.ones(w, dtype=np.float64)
    num = np.convolve(vals, kernel, mode="same")
    den = np.convolve(valid, kernel, mode="same")
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(den > 0.0, num / den, np.nan)
    return out


def _lowpass_rc(arr: np.ndarray, time_s: np.ndarray, cutoff_hz: float) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float64)
    if len(a) < 4 or cutoff_hz <= 0.0:
        return a.copy()
    dts = np.diff(time_s)
    pos = dts[dts > 1e-6]
    if len(pos) == 0:
        return a.copy()
    dt = float(np.median(pos))
    rc = 1.0 / (2.0 * math.pi * float(cutoff_hz))
    alpha = max(0.001, min(1.0, dt / (rc + dt)))

    # Forward-backward 1st order filter (zero phase lag)
    def _pass(x: np.ndarray) -> np.ndarray:
        y = np.empty_like(x)
        prev = float(x[0]) if math.isfinite(float(x[0])) else 0.0
        for idx, v in enumerate(x):
            if math.isfinite(float(v)):
                prev = prev + alpha * (float(v) - prev)
                y[idx] = prev
            else:
                y[idx] = np.nan
        return y

    fwd = _pass(a)
    bwd = _pass(fwd[::-1])[::-1]
    return bwd


def _as_array(v: object, n: int) -> np.ndarray:
    if isinstance(v, np.ndarray):
        if v.ndim == 0:
            return np.full(n, float(v), dtype=np.float64)
        return v.astype(np.float64, copy=False)
    return np.full(n, float(v), dtype=np.float64)


class _SafeVectorEvaluator(ast.NodeVisitor):
    """Strictly allowlisted AST evaluator operating on NumPy float64 arrays."""

    def __init__(
        self,
        time_s: np.ndarray,
        channels_by_name: dict[str, np.ndarray],
        aliases: dict[str, np.ndarray],
    ) -> None:
        self._t = np.asarray(time_s, dtype=np.float64)
        self._n = len(self._t)
        self._ch_exact = dict(channels_by_name)
        self._ch_lower = {k.lower(): v for k, v in channels_by_name.items()}
        self._ident_map: dict[str, np.ndarray] = {}
        for k, v in channels_by_name.items():
            ident = sanitize_channel_identifier(k)
            self._ident_map.setdefault(ident, v)
            self._ident_map.setdefault(ident.lower(), v)
        for ak, av in aliases.items():
            self._ident_map[ak] = av
            self._ident_map[ak.lower()] = av

    def _lookup_channel(self, name: str) -> np.ndarray:
        if name in self._ch_exact:
            return self._ch_exact[name]
        low = name.lower()
        if low in self._ch_lower:
            return self._ch_lower[low]
        if name in self._ident_map:
            return self._ident_map[name]
        if low in self._ident_map:
            return self._ident_map[low]
        avail = ", ".join(list(self._ch_exact.keys())[:8])
        raise MathChannelError(
            f"Canale '{name}' non trovato nella sessione corrente. Canali disponibili: {avail}"
        )

    def evaluate(self, expression: str) -> np.ndarray:
        clean = _preprocess_brackets(str(expression or "").strip())
        if not clean:
            raise MathChannelError("La formula non può essere vuota.")
        if len(clean) > 1200:
            raise MathChannelError("Formula troppo lunga (max 1200 caratteri).")
        try:
            tree = ast.parse(clean, mode="eval")
        except SyntaxError as exc:
            raise MathChannelError(f"Errore di sintassi nella formula: {exc.msg}") from exc
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            res = self.visit(tree.body)
        arr = _as_array(res, self._n)
        arr = np.where(np.isfinite(arr), arr, np.nan)
        return arr

    def generic_visit(self, node):
        raise MathChannelError(f"Costrutto non consentito nella formula: {type(node).__name__}")

    def visit_Constant(self, node: ast.Constant):
        if isinstance(node.value, bool):
            return 1.0 if node.value else 0.0
        if isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node.value, str):
            return node.value
        raise MathChannelError(f"Costante non supportata: {node.value!r}")

    def visit_Name(self, node: ast.Name):
        ident = node.id
        if ident in ("pi", "PI"):
            return math.pi
        if ident in ("e", "E"):
            return math.e
        if ident in ("nan", "NaN"):
            return math.nan
        if ident in self._ident_map:
            return self._ident_map[ident]
        if ident.lower() in self._ident_map:
            return self._ident_map[ident.lower()]
        return self._lookup_channel(ident)

    def visit_UnaryOp(self, node: ast.UnaryOp):
        v = self.visit(node.operand)
        if isinstance(node.op, ast.UAdd):
            return +v
        if isinstance(node.op, ast.USub):
            return -v
        if isinstance(node.op, ast.Not):
            return np.where(_as_array(v, self._n) == 0.0, 1.0, 0.0)
        raise MathChannelError(f"Operatore unario non supportato: {type(node.op).__name__}")

    def visit_BinOp(self, node: ast.BinOp):
        a = self.visit(node.left)
        b = self.visit(node.right)
        op = node.op
        if isinstance(op, ast.Add):
            return a + b
        if isinstance(op, ast.Sub):
            return a - b
        if isinstance(op, ast.Mult):
            return a * b
        if isinstance(op, ast.Div):
            b_arr = _as_array(b, self._n) if isinstance(b, np.ndarray) else b
            if isinstance(b_arr, np.ndarray):
                return np.where(np.abs(b_arr) > 1e-12, a / b_arr, np.nan)
            return (a / b_arr) if abs(float(b_arr)) > 1e-12 else np.full(self._n, np.nan)
        if isinstance(op, ast.FloorDiv):
            b_arr = _as_array(b, self._n) if isinstance(b, np.ndarray) else b
            if isinstance(b_arr, np.ndarray):
                return np.where(np.abs(b_arr) > 1e-12, np.floor_divide(a, b_arr), np.nan)
            return np.floor_divide(a, b_arr) if abs(float(b_arr)) > 1e-12 else np.full(self._n, np.nan)
        if isinstance(op, ast.Mod):
            return np.mod(a, b)
        if isinstance(op, ast.Pow):
            return np.power(a, b)
        raise MathChannelError(f"Operatore non supportato: {type(op).__name__}")

    def visit_Compare(self, node: ast.Compare):
        if len(node.ops) != 1 or len(node.comparators) != 1:
            raise MathChannelError("Usa un singolo confronto alla volta (es. RPM > 10000).")
        a = self.visit(node.left)
        b = self.visit(node.comparators[0])
        op = node.ops[0]
        if isinstance(op, ast.Lt):
            c = a < b
        elif isinstance(op, ast.LtE):
            c = a <= b
        elif isinstance(op, ast.Gt):
            c = a > b
        elif isinstance(op, ast.GtE):
            c = a >= b
        elif isinstance(op, ast.Eq):
            c = a == b
        elif isinstance(op, ast.NotEq):
            c = a != b
        else:
            raise MathChannelError(f"Confronto non supportato: {type(op).__name__}")
        return np.where(c, 1.0, 0.0)

    def visit_BoolOp(self, node: ast.BoolOp):
        vals = [_as_array(self.visit(v), self._n) != 0.0 for v in node.values]
        if isinstance(node.op, ast.And):
            acc = vals[0]
            for v in vals[1:]:
                acc = acc & v
            return np.where(acc, 1.0, 0.0)
        if isinstance(node.op, ast.Or):
            acc = vals[0]
            for v in vals[1:]:
                acc = acc | v
            return np.where(acc, 1.0, 0.0)
        raise MathChannelError("Operatore booleano non supportato.")

    def visit_IfExp(self, node: ast.IfExp):
        cond = _as_array(self.visit(node.test), self._n) != 0.0
        t_val = _as_array(self.visit(node.body), self._n)
        f_val = _as_array(self.visit(node.orelse), self._n)
        return np.where(cond, t_val, f_val)

    def visit_Call(self, node: ast.Call):
        if not isinstance(node.func, ast.Name):
            raise MathChannelError("Chiamata a funzione non valida (nessun metodo o attributo consentito).")
        if node.keywords:
            raise MathChannelError("Argomenti con nome non supportati nelle formule.")
        fn = node.func.id.lower()

        if fn == "ch":
            if len(node.args) != 1 or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
                raise MathChannelError('ch("Nome Canale") richiede una stringa con il nome del canale.')
            return self._lookup_channel(node.args[0].value)

        args = [self.visit(a) for a in node.args]

        def _req(k: int):
            if len(args) != k:
                raise MathChannelError(f"La funzione '{fn}' richiede esattamente {k} argomenti.")

        if fn == "abs":
            _req(1)
            return np.abs(args[0])
        if fn == "sqrt":
            _req(1)
            return np.sqrt(np.maximum(0.0, args[0]))
        if fn == "sin":
            _req(1)
            return np.sin(args[0])
        if fn == "cos":
            _req(1)
            return np.cos(args[0])
        if fn == "tan":
            _req(1)
            return np.tan(args[0])
        if fn == "atan2":
            _req(2)
            return np.arctan2(args[0], args[1])
        if fn == "deg":
            _req(1)
            return np.degrees(args[0])
        if fn == "rad":
            _req(1)
            return np.radians(args[0])
        if fn == "log":
            _req(1)
            a = _as_array(args[0], self._n)
            return np.where(a > 0.0, np.log(a), np.nan)
        if fn == "log10":
            _req(1)
            a = _as_array(args[0], self._n)
            return np.where(a > 0.0, np.log10(a), np.nan)
        if fn == "exp":
            _req(1)
            return np.exp(np.clip(args[0], -50.0, 50.0))
        if fn == "pow":
            _req(2)
            return np.power(args[0], args[1])
        if fn == "min":
            if len(args) < 2:
                raise MathChannelError("min(a, b) richiede almeno 2 argomenti.")
            acc = args[0]
            for v in args[1:]:
                acc = np.minimum(acc, v)
            return acc
        if fn == "max":
            if len(args) < 2:
                raise MathChannelError("max(a, b) richiede almeno 2 argomenti.")
            acc = args[0]
            for v in args[1:]:
                acc = np.maximum(acc, v)
            return acc
        if fn == "clamp":
            _req(3)
            return np.clip(args[0], args[1], args[2])
        if fn in ("if", "where"):
            _req(3)
            cond = _as_array(args[0], self._n) != 0.0
            return np.where(cond, _as_array(args[1], self._n), _as_array(args[2], self._n))
        if fn == "deriv":
            _req(1)
            a = _as_array(args[0], self._n)
            if self._n < 2:
                return np.zeros(self._n, dtype=np.float64)
            dt = np.gradient(self._t)
            dt_safe = np.where(np.abs(dt) > 1e-6, dt, np.nan)
            return np.gradient(a) / dt_safe
        if fn == "integ":
            _req(1)
            a = np.nan_to_num(_as_array(args[0], self._n), nan=0.0)
            if self._n < 2:
                return np.zeros(self._n, dtype=np.float64)
            dt = np.diff(self._t, prepend=self._t[0])
            dt = np.maximum(0.0, dt)
            avg_seg = 0.5 * (a + np.concatenate(([a[0]], a[:-1])))
            return np.cumsum(avg_seg * dt)
        if fn in ("smooth", "movavg"):
            if len(args) == 1:
                win = 7
            elif len(args) == 2:
                win = int(round(float(np.nanmean(args[1]))))
            else:
                raise MathChannelError("smooth(x, finestra) accetta 1 o 2 argomenti.")
            return _smooth_nan_safe(_as_array(args[0], self._n), win)
        if fn == "lowpass":
            _req(2)
            hz = float(np.nanmean(args[1]))
            return _lowpass_rc(_as_array(args[0], self._n), self._t, hz)
        if fn == "delta":
            _req(1)
            a = _as_array(args[0], self._n)
            return np.diff(a, prepend=a[0]) if self._n > 0 else a
        if fn == "delay":
            _req(2)
            a = _as_array(args[0], self._n)
            shift_s = float(np.nanmean(args[1]))
            return np.interp(self._t - shift_s, self._t, a, left=np.nan, right=np.nan)
        if fn == "mean":
            _req(1)
            a = _as_array(args[0], self._n)
            fin = a[np.isfinite(a)]
            return float(np.mean(fin)) if len(fin) else math.nan
        if fn == "peak":
            _req(1)
            a = _as_array(args[0], self._n)
            fin = a[np.isfinite(a)]
            return float(np.max(fin)) if len(fin) else math.nan

        raise MathChannelError(
            f"Funzione '{fn}' non riconosciuta. Funzioni disponibili: "
            "ch, abs, sqrt, sin, cos, tan, atan2, deg, rad, log, log10, exp, pow, "
            "min, max, clamp, if, deriv, integ, smooth, lowpass, delta, delay, mean, peak."
        )


def _resample_for_math(ch: TelemetryChannel, base_t: np.ndarray) -> np.ndarray:
    if len(ch.time_s) == 0 or len(base_t) == 0:
        return np.full(len(base_t), np.nan, dtype=np.float64)
    fin = np.isfinite(ch.time_s) & np.isfinite(ch.values)
    if int(np.sum(fin)) == 0:
        return np.full(len(base_t), np.nan, dtype=np.float64)
    ts = ch.time_s[fin]
    vs = ch.values[fin]
    if len(ts) == 1:
        return np.full(len(base_t), float(vs[0]), dtype=np.float64)
    if ch.interpolate:
        return np.interp(base_t, ts, vs, left=np.nan, right=np.nan)
    idx = np.clip(np.searchsorted(ts, base_t, side="right") - 1, 0, len(vs) - 1)
    return vs[idx].astype(np.float64, copy=True)


def evaluate_math_channel_on_session(
    session: TelemetrySession,
    math_def: MathChannelDef,
    *,
    extra_channels: dict[str, TelemetryChannel] | None = None,
) -> TelemetryChannel:
    """
    Evaluate `math_def` across the entire `session` on the native speed/RPM/highest-rate time base,
    returning a computed `TelemetryChannel` (`category="math"`).
    """
    all_chs = dict(session.channels)
    if extra_channels:
        all_chs.update(extra_channels)

    # Choose the cleanest native time vector (prefer speed/RPM, else longest channel)
    base_ch = session.find_speed_channel() or session.find_rpm_channel()
    if base_ch is None and all_chs:
        base_ch = max(all_chs.values(), key=lambda c: len(c.time_s))
    if base_ch is None or len(base_ch.time_s) < 2:
        raise MathChannelError("La sessione non contiene campioni sufficienti per calcolare la funzione.")

    base_t = np.asarray(base_ch.time_s, dtype=np.float64)
    # Resample all channels onto base_t
    ch_arrays: dict[str, np.ndarray] = {}
    for nm, ch in all_chs.items():
        if len(ch.time_s) == len(base_t) and np.allclose(ch.time_s, base_t, atol=1e-6, rtol=0.0):
            ch_arrays[nm] = ch.values.astype(np.float64, copy=False)
        else:
            ch_arrays[nm] = _resample_for_math(ch, base_t)

    aliases: dict[str, np.ndarray] = {"Time": base_t, "t": base_t}
    sp_ch = session.find_speed_channel()
    if sp_ch is not None:
        sp_arr = ch_arrays[sp_ch.name]
        scale = 3.6 if sp_ch.unit.lower() == "m/s" else 1.0
        aliases["Speed"] = sp_arr * scale
        aliases["V"] = sp_arr * scale
        aliases["Velocita"] = sp_arr * scale
    rpm_ch = session.find_rpm_channel()
    if rpm_ch is not None:
        aliases["RPM"] = ch_arrays[rpm_ch.name]
        aliases["Giri"] = ch_arrays[rpm_ch.name]

    # Cumulative distance approximation for formulas referencing `Dist`
    if "Speed" in aliases:
        v_ms = np.nan_to_num(aliases["Speed"] / 3.6, nan=0.0)
        dt = np.maximum(0.0, np.diff(base_t, prepend=base_t[0]))
        aliases["Dist"] = np.cumsum(np.maximum(0.0, v_ms) * dt)

    evaluator = _SafeVectorEvaluator(base_t, ch_arrays, aliases)
    values = evaluator.evaluate(math_def.expression)

    if not bool(np.any(np.isfinite(values))):
        raise MathChannelError(
            f"La formula '{math_def.expression}' non ha prodotto valori numerici finiti su questa sessione."
        )

    return TelemetryChannel(
        name=math_def.name,
        unit=math_def.unit,
        time_s=base_t.copy(),
        values=values,
        category="math",
        interpolate=True,
        dec_pts=math_def.dec_pts,
        source_name=f"math:{math_def.expression}",
    )


def validate_math_formula(
    session: TelemetrySession | None,
    expression: str,
) -> tuple[bool, str, tuple[float, float, float] | None]:
    """
    Validate a math formula and (when a session is loaded) return `(ok, message, (min, mean, max))`
    for instant live preview inside the 'Aggiungi Funzione' dialog.
    """
    expr = str(expression or "").strip()
    if not expr:
        return False, "Inserisci una formula matematica (es. Speed / max(RPM / 1000, 0.5)).", None
    if session is None:
        try:
            clean = _preprocess_brackets(expr)
            ast.parse(clean, mode="eval")
            return True, "Sintassi valida.", None
        except (SyntaxError, MathChannelError) as exc:
            return False, str(exc), None

    try:
        tmp_def = MathChannelDef(channel_id="_preview", name="_preview", expression=expr)
        ch = evaluate_math_channel_on_session(session, tmp_def)
        mn, mx, avg = ch.finite_stats()
        if mn is None or mx is None or avg is None:
            return False, "Nessun valore finito calcolato.", None
        return True, f"Formula valida — Min: {mn:.2f} • Med: {avg:.2f} • Max: {mx:.2f}", (mn, avg, mx)
    except MathChannelError as exc:
        return False, str(exc), None
