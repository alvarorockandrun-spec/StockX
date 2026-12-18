"""A technical summary of any price history: averages, oscillators, levels and candles.

The same functions work on one share or on a table with all of them, so the labels shown
on screen are exactly the ones whose past record ``scripts/validate_technical.py`` measured.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..config import ROOT_DIR
from ..i18n import T
from .fmt import number, pct
from .readings import Reading

TESTED_PATH = ROOT_DIR / "data" / "technical_tested.json"
AVERAGES = (10, 20, 50, 100, 200)
LABELS = {-2: T("Strong downtrend", "Bajista fuerte"), -1: T("Downtrend", "Bajista"), 0: T("No clear trend", "Sin tendencia clara"), 1: T("Uptrend", "Alcista"),
          2: T("Strong uptrend", "Alcista fuerte")}
SHORT = {-2: T("Strong down", "Bajista fuerte"), -1: T("Down", "Bajista"), 0: T("Neutral", "Neutral"), 1: T("Up", "Alcista"), 2: T("Strong up", "Alcista fuerte")}
OVER = {1: T("Overbought", "Sobrecompra"), -1: T("Oversold", "Sobreventa")}
FRAMES = ("5m", "15m", "1h", "1d", "1w", "1mo")
FRAME_NAMES = {"5m": T("5 minutes", "5 minutos"), "15m": T("15 minutes", "15 minutos"), "1h": T("1 hour", "1 hora"), "1d": T("Day", "Día"), "1w": T("Week", "Semana"), "1mo": T("Month", "Mes")}


# ══════════════════════════════════════════════════════════════════════════
#  Indicators: each takes and returns a column or a whole table
# ══════════════════════════════════════════════════════════════════════════
def _ema(x, n: int):
    return x.ewm(span=n, adjust=False, min_periods=n).mean()


def _wilder(x, n: int):
    return x.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def _largest(a, b, c):
    return pd.concat([a, b, c]).groupby(level=0).max() if isinstance(a, pd.DataFrame) else pd.concat([a, b, c], axis=1).max(axis=1)


def indicators(h, l, c) -> dict:
    move = c.diff()
    up, down = _wilder(move.clip(lower=0), 14), _wilder(-move.clip(upper=0), 14)
    rsi = 100 - 100 / (1 + up / down.replace(0, np.nan))
    rsi = rsi.mask((down == 0) & (up > 0), 100.0).mask((down == 0) & (up == 0), 50.0)
    low, high = l.rolling(14).min(), h.rolling(14).max()
    width = (high - low).replace(0, np.nan)
    macd = _ema(c, 12) - _ema(c, 26)
    true = _largest(h - l, (h - c.shift()).abs(), (l - c.shift()).abs())
    atr = _wilder(true, 14)
    rise, drop = h.diff(), -l.diff()
    plus, minus = _wilder(rise.where((rise > drop) & (rise > 0), 0.0), 14) / atr * 100, _wilder(drop.where((drop > rise) & (drop > 0), 0.0), 14) / atr * 100
    typical = (h + l + c) / 3
    middle = typical.rolling(20).mean()
    spread = (typical - middle).abs().rolling(20).mean()            # close to the mean deviation, and it works on a whole table
    return {"rsi": rsi, "stoch": ((c - low) / width * 100).rolling(3).mean(), "macd": macd - _ema(macd, 9), "plus": plus, "minus": minus,
            "adx": _wilder((plus - minus).abs() / (plus + minus).replace(0, np.nan) * 100, 14), "cci": (typical - middle) / (0.015 * spread.replace(0, np.nan)),
            "williams": (c - high) / width * 100, "roc": (c / c.shift(12) - 1) * 100, "atr": atr, "macd_line": macd}


def _side(x, middle: float, dead: float, top: float, bottom: float):
    """+1 above the middle, −1 below, 0 near it or at an extreme."""
    return ((x > middle + dead) & (x < top)).astype(int) - ((x < middle - dead) & (x > bottom)).astype(int)


def votes(h, l, c) -> tuple[dict, dict, dict]:
    """(averages, oscillators, raw indicators): what each one says, from −1 to +1."""
    i, averages = indicators(h, l, c), {}
    for n in AVERAGES:
        for name, line in ((f"sma{n}", c.rolling(n).mean()), (f"ema{n}", _ema(c, n))):
            averages[name] = np.sign(c - line).where(line.notna())
            i[name] = line
    trending = i["adx"] > 20
    oscillators = {"rsi": _side(i["rsi"], 50, 5, 70, 30), "stoch": _side(i["stoch"], 50, 5, 80, 20), "macd": np.sign(i["macd"]),
                   "adx": np.sign(i["plus"] - i["minus"]).where(trending, 0.0), "cci": _side(i["cci"], 0, 50, 200, -200), "williams": _side(i["williams"], -50, 5, -20, -80),
                   "roc": np.sign(i["roc"])}
    return averages, oscillators, i


def grade(score) -> int | pd.DataFrame | pd.Series:
    """Score from −1 to +1 → label from −2 to +2."""
    steps = [-0.5, -0.15, 0.15, 0.5]
    if isinstance(score, (pd.DataFrame, pd.Series)):
        return (score > steps[0]).astype(int) + (score > steps[1]).astype(int) + (score >= steps[2]).astype(int) + (score >= steps[3]).astype(int) - 2
    return sum((score > steps[0], score > steps[1], score >= steps[2], score >= steps[3])) - 2


def total_score(h, l, c):
    """One number per share and day: half averages, half oscillators."""
    averages, oscillators, _ = votes(h, l, c)
    mean = lambda parts: sum(p.fillna(0) for p in parts.values()) / sum(p.notna().astype(int) for p in parts.values()).replace(0, np.nan)      # noqa: E731
    return (mean(averages) + mean(oscillators)) / 2


# ══════════════════════════════════════════════════════════════════════════
#  One share, one length of bar
# ══════════════════════════════════════════════════════════════════════════
@dataclass
class Summary:
    score: float
    label: int                                   # −2 … +2
    averages: list[tuple[str, int, float, int]]  # kind, length, value, vote
    oscillators: list[tuple[str, float, int, str]]
    average_label: int
    oscillator_label: int
    rsi: float
    atr: float
    price: float


OSCILLATOR_NAMES = {"rsi": "RSI (14)", "stoch": T("Stochastic (14, 3)", "Estocástico (14, 3)"), "macd": "MACD (12, 26, 9)", "adx": T("Strength of the trend, ADX (14)", "Fuerza de la tendencia, ADX (14)"),
                    "cci": "CCI (20)", "williams": "Williams %R (14)", "roc": T("Change in 12 bars, ROC", "Cambio en 12 velas, ROC")}


def summary(bars: pd.DataFrame) -> Summary | None:
    """The label and everything behind it, at the last bar."""
    if bars is None or len(bars) < 40:
        return None
    bars = bars.tail(700)
    averages, oscillators, i = votes(bars["high"], bars["low"], bars["close"])
    at = lambda x: float(x.iloc[-1])                                                    # noqa: E731
    lines = [(k[:3], int(k[3:]), at(i[k]), int(at(v))) for k, v in averages.items() if math.isfinite(at(v))]
    said = []
    for k, v in oscillators.items():
        value = at(i[k])
        if not math.isfinite(value):
            continue
        vote = int(at(v)) if math.isfinite(at(v)) else 0
        extreme = {"rsi": (70, 30), "stoch": (80, 20), "cci": (200, -200), "williams": (-20, -80)}.get(k)
        word = OVER[1] if extreme and value >= extreme[0] else OVER[-1] if extreme and value <= extreme[1] else T("No trend", "Sin tendencia") if k == "adx" and not vote else SHORT[vote]
        said.append((k, value, vote, word))
    if not lines or not said:
        return None
    a, o = float(np.mean([x[3] for x in lines])), float(np.mean([x[2] for x in said]))
    score = (a + o) / 2
    return Summary(score, grade(score), lines, said, grade(a), grade(o), at(i["rsi"]), at(i["atr"]), at(bars["close"]))


def quick(daily: pd.DataFrame) -> dict[str, list | float]:
    """Labels for the day, the week and the month from one daily history, for long tables."""
    from .markets import together
    out: dict[str, list | float] = {}
    for key, frame in (("td", "1d"), ("tw", "1w"), ("tm", "1mo")):
        s = summary(daily if frame == "1d" else together(daily, frame))
        if s:
            out[key] = [s.label, str.__str__(SHORT[s.label]), SHORT[s.label].es]
            if frame == "1d":
                out["rsi"] = round(s.rsi, 1)
    return out


# ══════════════════════════════════════════════════════════════════════════
#  Levels and candles
# ══════════════════════════════════════════════════════════════════════════
def pivots(high: float, low: float, close: float) -> dict[str, dict[str, float]]:
    """Levels many traders watch, worked out from the last finished session."""
    p, r = (high + low + close) / 3, high - low
    return {
        T("Classic", "Clásico"): {"S3": low - 2 * (high - p), "S2": p - r, "S1": 2 * p - high, "P": p, "R1": 2 * p - low, "R2": p + r, "R3": high + 2 * (p - low)},
        "Fibonacci": {"S3": p - r, "S2": p - 0.618 * r, "S1": p - 0.382 * r, "P": p, "R1": p + 0.382 * r, "R2": p + 0.618 * r, "R3": p + r},
        "Camarilla": {"S3": close - r * 1.1 / 4, "S2": close - r * 1.1 / 6, "S1": close - r * 1.1 / 12, "P": p, "R1": close + r * 1.1 / 12, "R2": close + r * 1.1 / 6, "R3": close + r * 1.1 / 4},
    }


def candles(bars: pd.DataFrame, back: int = 30) -> list[tuple[int, str, int, str]]:
    """Recognisable candles of the last bars, newest first: (time, name, +1 or −1, what it is taken to mean)."""
    b = bars.tail(back + 12)
    o, h, l, c = (b[k].to_numpy() for k in ("open", "high", "low", "close"))
    body, size, out = np.abs(c - o), h - l, []
    usual = pd.Series(body).rolling(10).mean().to_numpy()
    for i in range(10, len(b)):
        if not size[i] > 0:
            continue
        under, over = min(o[i], c[i]) - l[i], h[i] - max(o[i], c[i])
        fell, rose = c[i - 1] < c[i - 5], c[i - 1] > c[i - 5]
        big = body[i] > 1.2 * usual[i]
        found = None
        if c[i] > o[i] and c[i - 1] < o[i - 1] and c[i] >= o[i - 1] and o[i] <= c[i - 1] and big and fell:
            found = (T("Bullish engulfing", "Envolvente alcista"), 1, T("buyers undid the whole fall of the bar before", "los compradores deshacen toda la caída de la vela anterior"))
        elif c[i] < o[i] and c[i - 1] > o[i - 1] and c[i] <= o[i - 1] and o[i] >= c[i - 1] and big and rose:
            found = (T("Bearish engulfing", "Envolvente bajista"), -1, T("sellers undid the whole rise of the bar before", "los vendedores deshacen toda la subida de la vela anterior"))
        elif under > 2 * body[i] and over < 0.35 * body[i] + 0.05 * size[i] and body[i] > 0.08 * size[i] and fell:
            found = (T("Hammer", "Martillo"), 1, T("it fell a lot within the bar and recovered almost everything", "cayó mucho dentro de la vela y recuperó casi todo"))
        elif over > 2 * body[i] and under < 0.35 * body[i] + 0.05 * size[i] and body[i] > 0.08 * size[i] and rose:
            found = (T("Shooting star", "Estrella fugaz"), -1, T("it rose a lot within the bar and gave it all back", "subió mucho dentro de la vela y lo devolvió todo"))
        elif (c[i - 2] < o[i - 2] and body[i - 2] > usual[i - 2] and body[i - 1] < 0.4 * body[i - 2] and c[i] > o[i] and c[i] > (o[i - 2] + c[i - 2]) / 2 and c[i - 2] < c[i - 6]):
            found = (T("Morning star", "Estrella de la mañana"), 1, T("a fall, a pause and a strong rise", "una caída, una pausa y una subida fuerte"))
        elif (c[i - 2] > o[i - 2] and body[i - 2] > usual[i - 2] and body[i - 1] < 0.4 * body[i - 2] and c[i] < o[i] and c[i] < (o[i - 2] + c[i - 2]) / 2 and c[i - 2] > c[i - 6]):
            found = (T("Evening star", "Estrella del atardecer"), -1, T("a rise, a pause and a strong fall", "una subida, una pausa y una caída fuerte"))
        if found:
            out.append((int(b.index[i]), *found))
    return out[::-1]


# ══════════════════════════════════════════════════════════════════════════
#  Words
# ══════════════════════════════════════════════════════════════════════════
def tested() -> dict | None:
    """What followed each label in the past, measured by scripts/validate_technical.py."""
    try:
        return json.loads(TESTED_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def reading(frames: dict[str, Summary | None], kind: str = "stock") -> Reading:
    """What the timeframes say together, and how much that has been worth."""
    day, week, month = (frames.get(k) for k in ("1d", "1w", "1mo"))
    main = day or week or month
    if main is None:
        return Reading(T("There is not enough history for a technical summary.", "No hay histórico suficiente para un resumen técnico."), [], "neutral")
    signs = [np.sign(x.label) for x in (day, week, month) if x]
    if len(signs) > 1 and all(s > 0 for s in signs):
        headline, tone = T("The trend points up on every horizon", "La tendencia es alcista en todos los plazos"), "good"
    elif len(signs) > 1 and all(s < 0 for s in signs):
        headline, tone = T("The trend points down on every horizon", "La tendencia es bajista en todos los plazos"), "bad"
    elif month and day and np.sign(month.label) > 0 > np.sign(day.label):
        headline, tone = T("A fall within a long-term rise", "Una caída dentro de una subida de fondo"), "warn"
    elif month and day and np.sign(month.label) < 0 < np.sign(day.label):
        headline, tone = T("A rebound within a long-term fall", "Un rebote dentro de una bajada de fondo"), "warn"
    else:
        headline, tone = T("The horizons do not agree", "Los plazos no coinciden"), "neutral"
    above = sum(v > 0 for *_, v in main.averages)
    n = len(main.averages)
    points = [T(f"The price is above {above} of its {n} moving averages.", f"El precio está por encima de {above} de sus {n} medias móviles.")]
    if main.rsi >= 70:
        points.append(T(f"RSI at {number(main.rsi, 0)}: it has risen very fast. That often brings a pause, but in strong trends it can last for weeks.",
                        f"RSI en {number(main.rsi, 0)}: ha subido muy deprisa. A menudo trae una pausa, pero en tendencias fuertes puede durar semanas."))
    elif main.rsi <= 30:
        points.append(T(f"RSI at {number(main.rsi, 0)}: it has fallen very fast. Rebounds are common from here, though not certain.",
                        f"RSI en {number(main.rsi, 0)}: ha caído muy deprisa. Desde aquí son habituales los rebotes, aunque no seguros."))
    if main.price and math.isfinite(main.atr):
        points.append(T(f"In a normal bar it moves about {pct(main.atr / main.price)}.", f"En una vela normal se mueve alrededor de un {pct(main.atr / main.price)}.") if main is not day
                      else T(f"On a normal day it moves about {pct(main.atr / main.price)}.", f"En un día normal se mueve alrededor de un {pct(main.atr / main.price)}."))
    found = tested()
    if found and kind in ("stock", "etf", "index"):
        points.append(evidence(found, main.label))
    return Reading(headline, points, tone)


def evidence(found: dict, label: int) -> str:
    """The past record of the label on screen, in one sentence."""
    row, base = found["month"][str(label)], found["month"]["all"]
    gap = row["mean"] - base["mean"]
    mine, usual = pct(row["mean"], 1, True), pct(base["mean"], 1, True)
    name = LABELS[label]
    if abs(gap) < 0.0035 or abs(row["t"]) < 2:
        return T(f"Do not act on this alone: in {found['years']} years of {found['companies']} shares, the month after “{str.__str__(name).lower()}” brought {mine} on average, "
                 f"much the same as any other month ({usual}).",
                 f"No actúes solo por esto: en {found['years']} años de {found['companies']} acciones, el mes siguiente a «{name.es.lower()}» dio un {mine} de media, "
                 f"casi lo mismo que cualquier otro mes ({usual}).")
    return T(f"In {found['years']} years of {found['companies']} shares, the month after “{str.__str__(name).lower()}” brought {mine} on average against {usual} in any month. "
             "It is a small lean, not a rule.",
             f"En {found['years']} años de {found['companies']} acciones, el mes siguiente a «{name.es.lower()}» dio un {mine} de media frente al {usual} de un mes cualquiera. "
             "Es una inclinación pequeña, no una regla.")
