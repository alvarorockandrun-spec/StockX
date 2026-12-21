"""Plain-language summaries for the Markets section.

Each function looks at the numbers on screen and says what they show, in both languages.
None of them forecasts anything.
"""

from __future__ import annotations

import math
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from ..i18n import T, plain, spanish
from . import market_list as ml
from .fmt import number, pct
from .readings import Reading


def en(x) -> str:
    return plain(x)


def es(x) -> str:
    return spanish(x)


def _pc(r: dict) -> float:
    return r.get("pc") if r.get("pc") is not None else math.nan


def _ok(*values) -> bool:
    return all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)


def signed(x: float, digits: int = 1) -> str:
    """1.23 (already in percent) → +1.2%"""
    return pct(x / 100, digits, True)


def _list(items: list[str]) -> tuple[str, str]:
    from .fmt import join
    text = join(items)
    return en(text), es(text)


# ══════════════════════════════════════════════════════════════════════════
#  The whole world today
# ══════════════════════════════════════════════════════════════════════════
def world(rows: dict[str, dict]) -> Reading | None:
    """Shares, oil, rates and currencies in four sentences."""
    main = [s for s in ("^IBEX", "^STOXX50E", "^GDAXI", "^FCHI", "^FTSE", "FTSEMIB.MI", "^GSPC", "^NDX", "^DJI", "^RUT", "^N225", "^HSI", "000001.SS") if _ok(_pc(rows.get(s, {})))]
    if len(main) < 5:
        return None
    europe, america, asia = ([_pc(rows[s]) for s in main if ml.find(s).group == g] for g in (ml.EUROPE, ml.AMERICA, ml.ASIA))
    blocks = [(n, sum(v) / len(v)) for n, v in ((T("Europe", "Europa"), europe), (T("the US", "EE. UU."), america), (T("Asia", "Asia"), asia)) if v]
    up, down = [b for b in blocks if b[1] > 0.1], [b for b in blocks if b[1] < -0.1]
    if len(up) == len(blocks):
        head, tone = T("Shares rise all over the world", "Las bolsas suben en todo el mundo"), "good"
    elif len(down) == len(blocks):
        head, tone = T("Shares fall all over the world", "Las bolsas bajan en todo el mundo"), "bad"
    elif up and down:
        a, b = _list([n for n, _ in up]), _list([n for n, _ in down])
        head, tone = T(f"Shares rise in {a[0]} and fall in {b[0]}", f"Las bolsas suben en {a[1]} y bajan en {b[1]}"), "neutral"
    elif up:
        a = _list([n for n, _ in up])
        head, tone = T(f"Shares rise in {a[0]}; the rest hardly moves", f"Las bolsas suben en {a[1]}; el resto apenas se mueve"), "good"
    elif down:
        a = _list([n for n, _ in down])
        head, tone = T(f"Shares fall in {a[0]}; the rest hardly moves", f"Las bolsas bajan en {a[1]}; el resto apenas se mueve"), "bad"
    else:
        head, tone = T("Shares hardly move today", "Las bolsas apenas se mueven hoy"), "neutral"
    points = []
    best, worst = max(main, key=lambda s: _pc(rows[s])), min(main, key=lambda s: _pc(rows[s]))
    if _pc(rows[best]) - _pc(rows[worst]) > 0.3:
        points.append(T(f"Best of the main indices: {en(ml.find(best).name)} ({signed(_pc(rows[best]))}). Worst: {en(ml.find(worst).name)} ({signed(_pc(rows[worst]))}).",
                        f"El mejor de los grandes índices: {es(ml.find(best).name)} ({signed(_pc(rows[best]))}). El peor: {es(ml.find(worst).name)} ({signed(_pc(rows[worst]))})."))
    oil, gold = rows.get("BZ=F", {}), rows.get("XAU=", {})
    if _ok(_pc(oil)) and abs(_pc(oil)) >= 1:
        rising = _pc(oil) > 0
        points.append(T(f"Brent oil {'rises' if rising else 'falls'} {pct(abs(_pc(oil)) / 100)}, to ${number(oil['p'], 2)}. "
                        + ("It helps oil companies and hurts airlines." if rising else "It helps airlines and hurts oil companies."),
                        f"El petróleo Brent {'sube' if rising else 'baja'} un {pct(abs(_pc(oil)) / 100)}, hasta {number(oil['p'], 2)} $. "
                        + ("Favorece a las petroleras y perjudica a las aerolíneas." if rising else "Favorece a las aerolíneas y perjudica a las petroleras.")))
    if _ok(_pc(gold)) and abs(_pc(gold)) >= 1:
        points.append(T(f"Gold {'rises' if _pc(gold) > 0 else 'falls'} {pct(abs(_pc(gold)) / 100)}.", f"El oro {'sube' if _pc(gold) > 0 else 'baja'} un {pct(abs(_pc(gold)) / 100)}."))
    spain, germany = rows.get("ES10Y", {}), rows.get("DE10Y", {})
    if _ok(spain.get("p"), germany.get("p")):
        gap = (spain["p"] - germany["p"]) * 100
        points.append(T(f"Spain borrows for ten years at {number(spain['p'], 2)}%, {number(gap, 0)} basis points above Germany.",
                        f"España se financia a diez años al {number(spain['p'], 2)}%, {number(gap, 0)} puntos básicos más que Alemania."))
    fear = rows.get("^VIX", {}).get("p")
    if _ok(fear):
        points.append(T(f"The VIX, which measures fear, is at {number(fear, 1)}: " + ("calm." if fear < 16 else "normal." if fear < 21 else "nervous." if fear < 30 else "very nervous."),
                        f"El VIX, que mide el miedo, está en {number(fear, 1)}: " + ("calma." if fear < 16 else "normal." if fear < 21 else "nervios." if fear < 30 else "muchos nervios.")))
    return Reading(head, points, tone)


def breadth(rows: list[dict], what: str, period: str = "", field: str = "pc") -> Reading | None:
    """How many of a list rise, and which move most.  *what*: plural noun, in both languages."""
    good = [(r["n"], x) for r in rows if _ok(x := (r.get(field) if field == "pc" else (r.get(field) or math.nan) * 100))]
    if len(good) < 3:
        return None
    up, down = sum(x > 0.004 for _, x in good), sum(x < -0.004 for _, x in good)
    share, middle = up / len(good), float(pd.Series([x for _, x in good]).median())
    when_en, when_es = (en(period), es(period)) if period else ("today", "hoy")
    if share >= 0.8:
        head = T(f"Almost all {en(what)} rise {when_en}", f"Casi todo sube {when_es}")
    elif down / len(good) >= 0.8:
        head = T(f"Almost all {en(what)} fall {when_en}", f"Casi todo baja {when_es}")
    elif share >= 0.58:
        head = T(f"Most {en(what)} rise {when_en}", f"Hay más subidas que bajadas {when_es}")
    elif down / len(good) >= 0.58:
        head = T(f"Most {en(what)} fall {when_en}", f"Hay más bajadas que subidas {when_es}")
    else:
        head = T(f"Rises and falls are even {when_en}", f"Subidas y bajadas están igualadas {when_es}")
    tone = "good" if share >= 0.58 else "bad" if down / len(good) >= 0.58 else "neutral"
    best, worst = max(good, key=lambda x: x[1]), min(good, key=lambda x: x[1])
    points = [T(f"{up} of {len(good)} {en(what)} rise and {down} fall. The one in the middle moves {signed(middle)}.",
                f"De {len(good)} {es(what)}, {up} suben y {down} bajan. El movimiento central es del {signed(middle)}."),
              T(f"Best: {en(best[0])} ({signed(best[1])}). Worst: {en(worst[0])} ({signed(worst[1])}).", f"Lo mejor: {es(best[0])} ({signed(best[1])}). Lo peor: {es(worst[0])} ({signed(worst[1])}).")]
    return Reading(head, points, tone)


def index_futures(rows: list[dict], what: str) -> Reading | None:
    """The futures of the main indices first, then how many rise."""
    note, by = breadth(rows, what), {r["s"]: r for r in rows}
    main = [(n, _pc(by[s])) for s, n in (("BME:FIE", "IBEX 35"), ("EUX:FESX", "Euro Stoxx 50"), ("ES=F", "S&P 500"), ("NQ=F", "Nasdaq-100"), ("NKD=F", "Nikkei 225")) if _ok(_pc(by.get(s, {})))]
    if not note or len(main) < 2:
        return note
    text = ", ".join(f"{n} {signed(x)}" for n, x in main)
    return Reading(note.headline, [T(f"Futures of the main indices: {text}.", f"Futuros de los índices principales: {text}."), *note.points], note.tone)


# ══════════════════════════════════════════════════════════════════════════
#  One index and its companies
# ══════════════════════════════════════════════════════════════════════════
def pushes(members: list[dict], weights: dict[str, float], level: float) -> list[tuple[dict, float, float]]:
    """(company, share of the index, points it adds or takes today), largest effect first."""
    total, good = sum(weights.values()), [r for r in members if weights.get(r["s"]) and _ok(_pc(r))]
    if not total or not good or not _ok(level):
        return []
    before = level / (1 + sum(weights[r["s"]] / total * _pc(r) for r in good) / 100)
    return sorted(((r, w := weights[r["s"]] / total, before * w * _pc(r) / 100) for r in good), key=lambda x: -abs(x[2]))


def what_moves(index: str, moved: float, effects: list[tuple[dict, float, float]]) -> Reading | None:
    """Which companies explain the move of the day."""
    if not effects or not _ok(moved):
        return None
    total = sum(x[2] for x in effects)
    same = [x for x in effects if x[2] * (1 if moved >= 0 else -1) > 0][:3]
    against = next((x for x in effects if x[2] * (1 if moved >= 0 else -1) < 0), None)
    if abs(moved) < 0.05 or not same:
        return Reading(T(f"The {en(index)} hardly moves", f"El {es(index)} apenas se mueve"),
                       [T("Rises and falls of its companies cancel out.", "Las subidas y bajadas de sus empresas se compensan.")], "neutral")
    names = _list([x[0]["n"] for x in same])
    up = moved > 0
    weight = sum(x[2] for x in same) / total if total else 0
    points = [T(f"{names[0]} {'add' if up else 'take away'} {number(abs(sum(x[2] for x in same)), 0)} points between them.",
                f"{names[1]} {'suman' if up else 'restan'} {number(abs(sum(x[2] for x in same)), 0)} puntos entre {'todas' if len(same) > 2 else 'las dos'}." if len(same) > 1
                else f"{names[1]} {'suma' if up else 'resta'} {number(abs(same[0][2]), 0)} puntos.")]
    if 0.5 <= weight <= 1.5:
        points.append(T(f"That is {pct(min(weight, 1), 0)} of the whole move: the rest of the index matters little today.", f"Es el {pct(min(weight, 1), 0)} de todo el movimiento: el resto del índice cuenta poco hoy."))
    if against and abs(against[2]) > abs(total) * 0.1:
        points.append(T(f"The other way: {en(against[0]['n'])} ({signed(_pc(against[0]))}).", f"En contra: {es(against[0]['n'])} ({signed(_pc(against[0]))})."))
    return Reading(T(f"The {en(index)} {'rises' if up else 'falls'} {pct(abs(moved) / 100, 1)}", f"El {es(index)} {'sube' if up else 'baja'} un {pct(abs(moved) / 100, 1)}"), points, "good" if up else "bad")


# ══════════════════════════════════════════════════════════════════════════
#  Bonds
# ══════════════════════════════════════════════════════════════════════════
def curve(country: str, points: list[tuple[float, float]]) -> Reading | None:
    """What the yields of one country at each term mean together."""
    at = dict(points)
    short, long = next((at[y] for y in (2, 1, 3, 0.5) if y in at), None), at.get(10)
    if not _ok(short, long):
        return None
    gap = (long - short) * 100
    if gap > 60:
        head, tone = T(f"{en(country)}: lending for longer pays clearly more", f"{es(country)}: prestar a más plazo renta bastante más"), "good"
        text = T("That is the normal shape. Investors expect growth and want to be paid for waiting.", "Es la forma normal. Los inversores esperan crecimiento y piden cobrar por esperar.")
    elif gap > 10:
        head, tone = T(f"{en(country)}: long terms pay a little more", f"{es(country)}: los plazos largos rentan algo más"), "neutral"
        text = T("The curve is nearly flat: little reward for lending for ten years instead of two.", "La curva es casi plana: se gana poco por prestar a diez años en lugar de a dos.")
    elif gap >= -10:
        head, tone = T(f"{en(country)}: two and ten years pay the same", f"{es(country)}: dos y diez años rentan lo mismo"), "warn"
        text = T("A flat curve usually means that investors expect lower rates.", "Una curva plana suele indicar que los inversores esperan tipos más bajos.")
    else:
        head, tone = T(f"{en(country)}: short terms pay more than long ones", f"{es(country)}: los plazos cortos rentan más que los largos"), "bad"
        text = T("An inverted curve. It has come before many recessions, though not all, and often a year or more ahead.", "Curva invertida. Ha aparecido antes de muchas recesiones, aunque no de todas, y a menudo con más de un año de antelación.")
    return Reading(head, [T(f"Two years: {number(short, 2)}%. Ten years: {number(long, 2)}%. Difference: {number(gap, 0)} basis points.",
                            f"Dos años: {number(short, 2)}%. Diez años: {number(long, 2)}%. Diferencia: {number(gap, 0)} puntos básicos."), text], tone)


def premium(rows: list[tuple[str, float, float]]) -> Reading | None:
    """Extra yield over Germany: (country, points, change today)."""
    if len(rows) < 3:
        return None
    spain = next((r for r in rows if en(r[0]) == "Spain"), None)
    most, least = max(rows, key=lambda r: r[1]), min(rows, key=lambda r: r[1])
    points = [T(f"Widest: {en(most[0])} ({number(most[1], 0)}). Narrowest: {en(least[0])} ({number(least[1], 0)}).",
                f"La más alta: {es(most[0])} ({number(most[1], 0)}). La más baja: {es(least[0])} ({number(least[1], 0)}).")]
    if not spain:
        return Reading(T("What each country pays above Germany", "Lo que paga cada país por encima de Alemania"), points, "neutral")
    gap = spain[1]
    level = (T("low", "baja"), "good") if gap < 70 else (T("moderate", "moderada"), "neutral") if gap < 130 else (T("high", "alta"), "warn") if gap < 250 else (T("very high", "muy alta"), "bad")
    points.insert(0, T("It is what investors ask for lending to Spain instead of Germany. Banks and electricity companies notice it first when it widens.",
                       "Es lo que piden los inversores por prestar a España en vez de a Alemania. Cuando sube, los bancos y las eléctricas son los primeros en notarlo."))
    return Reading(T(f"Spain's risk premium is {en(level[0])}: {number(gap, 0)} points", f"La prima de riesgo de España es {es(level[0])}: {number(gap, 0)} puntos"), points, level[1])


# ══════════════════════════════════════════════════════════════════════════
#  History of one asset
# ══════════════════════════════════════════════════════════════════════════
def past(bars: pd.DataFrame, name: str, bond: bool = False) -> Reading | None:
    """Best and worst days, how often it rises and how it has fallen before."""
    close = bars["close"]
    if len(close) < 60:
        return None
    last = close.tail(252)
    moves = last.diff().dropna() if bond else last.pct_change().dropna()
    if moves.empty or not moves.std() > 0:
        return None
    when = lambda t: datetime.fromtimestamp(int(t) + int(bars.attrs.get("offset") or 0), ZoneInfo("UTC"))                                 # noqa: E731
    show = (lambda x: f"{'+' if x > 0 else '−'}{abs(x) * 100:.0f}") if bond else (lambda x: pct(x, 1, True))
    unit = (T(" points", " puntos básicos")) if bond else ""
    up = float((moves > 0).mean())
    best, worst = moves.idxmax(), moves.idxmin()
    month = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
    day_en, day_es = lambda t: f"{when(t).day} {when(t):%b}", lambda t: f"{when(t).day} {month[when(t).month - 1]}"
    points = [T(f"In the last year it rose on {pct(up, 0)} of the days.", f"En el último año subió el {pct(up, 0)} de los días."),
              T(f"Best day: {show(moves.max())}{en(unit)} ({day_en(best)}). Worst: {show(moves.min())}{en(unit)} ({day_en(worst)}).",
                f"Mejor día: {show(moves.max())}{es(unit)} ({day_es(best)}). Peor: {show(moves.min())}{es(unit)} ({day_es(worst)}).")]
    if bond:
        return Reading(T("How this yield moves", "Cómo se mueve esta rentabilidad"), points, "neutral")
    fall = close / close.cummax() - 1
    years = (int(close.index[-1]) - int(close.index[0])) / 31557600
    typical = float(moves.std()) * math.sqrt(252)
    points.append(T(f"Its largest fall from a peak in {years:.0f} years was {pct(fall.min(), 0)}.", f"Su mayor caída desde un máximo en {years:.0f} años fue del {pct(fall.min(), 0)}.") if years >= 2
                  else T(f"Its largest fall from a peak was {pct(fall.min(), 0)}.", f"Su mayor caída desde un máximo fue del {pct(fall.min(), 0)}."))
    calm = typical < 0.16
    head = (T(f"{en(name)} moves little: {pct(typical, 0)} a year", f"{es(name)} se mueve poco: un {pct(typical, 0)} al año") if calm
            else T(f"{en(name)} moves a normal amount: {pct(typical, 0)} a year", f"{es(name)} se mueve lo normal: un {pct(typical, 0)} al año") if typical < 0.32
            else T(f"{en(name)} moves a lot: {pct(typical, 0)} a year", f"{es(name)} se mueve mucho: un {pct(typical, 0)} al año"))
    return Reading(head, points, "good" if calm else "neutral" if typical < 0.32 else "warn")


# ══════════════════════════════════════════════════════════════════════════
#  Opening hours
# ══════════════════════════════════════════════════════════════════════════
SESSIONS = [                                                                  # flag, city, time zone, open, close, lunch, index whose state tells holidays
    ("es", "Madrid", "Europe/Madrid", (9, 0), (17, 35), None, "^IBEX"), ("de", T("Frankfurt", "Fráncfort"), "Europe/Berlin", (9, 0), (17, 35), None, "^GDAXI"),
    ("gb", T("London", "Londres"), "Europe/London", (8, 0), (16, 35), None, "^FTSE"), ("us", T("New York", "Nueva York"), "America/New_York", (9, 30), (16, 0), None, "^GSPC"),
    ("br", "São Paulo", "America/Sao_Paulo", (10, 0), (17, 0), None, "^BVSP"), ("jp", T("Tokyo", "Tokio"), "Asia/Tokyo", (9, 0), (15, 30), ((11, 30), (12, 30)), "^N225"),
    ("cn", T("Shanghai", "Shanghái"), "Asia/Shanghai", (9, 30), (15, 0), ((11, 30), (13, 0)), "000001.SS"), ("hk", "Hong Kong", "Asia/Hong_Kong", (9, 30), (16, 0), ((12, 0), (13, 0)), "^HSI"),
    ("au", T("Sydney", "Sídney"), "Australia/Sydney", (10, 0), (16, 0), None, "^AXJO"), ("in", "Bombay", "Asia/Kolkata", (9, 15), (15, 30), None, "^NSEI"),
]


def session(zone: str, opens: tuple, closes: tuple, lunch, now: datetime | None = None, traded: datetime | None = None) -> tuple[str, int]:
    """(open, lunch, closed or holiday; minutes until that changes).  *traded*: last price of its index."""
    now = now or datetime.now(ZoneInfo(zone))
    minute = now.hour * 60 + now.minute
    at = lambda t: t[0] * 60 + t[1]                                                                                                         # noqa: E731
    if now.weekday() < 5 and at(opens) <= minute < at(closes):
        if traded and traded.astimezone(ZoneInfo(zone)).date() < now.date() and minute - at(opens) > 45:
            return "holiday", 0
        if lunch and at(lunch[0]) <= minute < at(lunch[1]):
            return "lunch", at(lunch[1]) - minute
        return "open", (at(lunch[0]) if lunch and minute < at(lunch[0]) else at(closes)) - minute
    days = 0 if now.weekday() < 5 and minute < at(opens) else 1
    while (now.weekday() + days) % 7 > 4:
        days += 1
    return "closed", days * 1440 + at(opens) - minute


def wait(minutes: int) -> str:
    """95 → 1 h 35 min"""
    d, h, m = minutes // 1440, minutes % 1440 // 60, minutes % 60
    if d:
        return T(f"{d} d {h} h", f"{d} d {h} h")
    return f"{h} h {m} min" if h and m else f"{h} h" if h else f"{m} min"
