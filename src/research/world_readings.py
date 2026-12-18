"""Readings that connect world events with share prices.

General mechanisms are worded as tendencies ("usually").  Anything with a
number is measured from prices, see exposure.py.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .exposure import FACTORS, clear
from .fmt import day, join, number, pct, plural, price
from .fundamentals import ok
from .readings import Reading, soon, when                      # noqa: F401 - the pages use world_readings.when
from .world import BY_KEY, Theme

PERIODS = {"1w": "a week", "1m": "a month", "3m": "three months", "1y": "a year"}


def _move(x: float, digits: int = 1) -> str:
    return pct(x, digits, True)


def sector_links(sectors: pd.DataFrame, factor: str) -> tuple[list[str], list[str]]:
    """Sectors that clearly gain and clearly lose when the factor rises."""
    if not factor or sectors.empty:
        return [], []
    c = clear(sectors, factor, 2.5)
    return [s for s in c.index[::-1] if c[s] > 0], [s for s in c.index if c[s] < 0]


def measured_sentence(sectors: pd.DataFrame, factor: str) -> str:
    """"In the last three years, weeks with …, the best sector was …"."""
    gain, lose = sector_links(sectors, factor)
    if not gain and not lose:
        return ""
    bits = []
    if gain:
        bits.append(f"{gain[0].lower()} did {_move(sectors.at[gain[0], factor])} better than the market".replace("+", ""))
    if lose:
        bits.append(f"{lose[0].lower()} {pct(abs(sectors.at[lose[0], factor]), 1)} worse")
    return f"Measured over three years: in a week with {FACTORS[factor].rise}, {join(bits)}."


def event_effect(event: pd.Series, sectors: pd.DataFrame) -> tuple[str, str, str]:
    """(if higher, if lower, what was measured) for one calendar event."""
    kind = BY_KEY[event["key"]]
    return kind.channel.higher, kind.channel.lower, measured_sentence(sectors, kind.channel.factor)


def outcome(event: pd.Series) -> str:
    """How a published figure compared with the forecast."""
    got, due = _value(event["actual"]), _value(event["consensus"])
    if not ok(got):
        return ""
    if not ok(due):
        return event["actual"]
    side = "as expected" if abs(got - due) < 1e-9 else "above the forecast" if got > due else "below the forecast"
    text = f"{event['actual']}, {side}" + (f" of {event['consensus']}" if side != "as expected" else "")
    return f"main refinancing rate of {text}" if event["key"] == "ecb" else text


def _value(text: str) -> float:
    try:
        return float(str(text).replace(",", "").rstrip("%KMB"))
    except ValueError:
        return math.nan


def expectation(event: pd.Series) -> str:
    due, was = event["consensus"], event["previous"]
    if due and was:
        a, b = _value(due), _value(was)
        word = "a rise" if a > b else "a fall" if a < b else "no change"
        if event["key"] == "ecb":                      # the press quotes the deposit rate, which is slightly lower
            return f"main refinancing rate of {due} expected, {word} from {was}" if a != b else f"main refinancing rate of {due} expected, the same as before"
        return f"{due} expected, {word} from {was}" if a != b else f"{due} expected, the same as before"
    return f"{was} last time" if was else "no forecast yet"


def agenda_reading(events: pd.DataFrame, later: pd.DataFrame, today: pd.Timestamp) -> Reading:
    """The weeks ahead in a few lines."""
    top = events[events["weight"] >= 2]
    if top.empty:
        return Reading("No major economic dates are known for the next weeks.")
    first = top.iloc[0]
    points = []
    big = later[later["weight"] == 3].head(3)
    if len(big):
        points.append("The dates most likely to move every market: " + join(
            [f"{r['title']} ({soon(r['day'], today)})" for _, r in big.iterrows()]) + ".")
    week = top[top["day"] <= today + pd.Timedelta(days=7)]
    points.append(f"{plural(len(week), 'important date')} in the next seven days." if len(week) else
                  "Nothing important in the next seven days.")
    points.append("Prices react to the surprise and not to the number itself. A result in line with the forecast often changes little.")
    return Reading(f"Next: {first['title']}, {soon(first['day'], today)}" + (f" at {first['time']}" if first["time"] else ""), points)


def fed_day_text(close: pd.Series, dates: list[str]) -> str:
    """How much the index really moves on Fed days against other days."""
    move = close.dropna().pct_change().abs().iloc[-1000:]
    on = move[move.index.isin(pd.to_datetime(dates))]
    if len(on) < 12:
        return ""
    usual = float(move.drop(on.index).mean())
    same = abs(float(on.mean()) - usual) < 0.001
    return (f"On the last {len(on)} decision days the S&P 500 moved {pct(float(on.mean()))} on average, up or down, "
            + ("the same as on any other day. The surprise matters, and most decisions are expected." if same else f"against {pct(usual)} on other days."))


# ── themes ───────────────────────────────────────────────────────────────
def state_text(key: str, s: dict[str, float] | None) -> str:
    """Where a factor is and where it has been going."""
    if not s:
        return ""
    if key == "rates":
        year = s["1y"]
        month = s["1m"]
        return (f"The US 10-year rate is {number(s['now'], 2)}%, {number(abs(month), 2)} points {'higher' if month > 0 else 'lower'} than a month ago and "
                f"{number(abs(year), 2)} points {'higher' if year > 0 else 'lower'} than a year ago")
    name = {"oil": f"A barrel of Brent costs {price(s['now'], 'USD')}", "china": "Large Chinese shares (the FXI fund)",
            "dollar": f"One euro buys {price(s['now'], 'USD', 3)}"}[key]
    joint = ", " if key in ("oil", "dollar") else " are "
    words = lambda x: f"{pct(abs(x), 0)} {'more' if x > 0 else 'less'}" if key in ("oil", "dollar") else f"{pct(abs(x), 0)} {'up' if x > 0 else 'down'}"   # noqa: E731
    if key in ("oil", "dollar"):
        return f"{name}{joint}{words(s['1m'])} than a month ago and {words(s['1y'])} than a year ago"
    return f"{name}{joint}{words(s['1m'])} in a month and {words(s['1y'])} in a year"


def theme_reading(theme: Theme, state: dict | None, sectors: pd.DataFrame) -> Reading:
    now = state_text(theme.factor, state) if theme.factor != "china" or theme.key == "china" else ""
    points = [theme.how, f"Usually gain: {theme.gains[:1].lower() + theme.gains[1:]}.", f"Usually lose: {theme.loses[:1].lower() + theme.loses[1:]}."]
    if theme.key not in ("trade",):
        measured = measured_sentence(sectors, theme.factor)
        if measured:
            points.append(measured)
    return Reading(now or {"trade": "Tariffs work like a tax on goods that cross a border",
                           "ai": "Spending on artificial intelligence is the largest single bet in the US market",
                           "spain": "Spanish news moves the local companies most",
                           "markets": "Big moves in one market usually spread to the others",
                           "companies": "Results and deals move single shares the most",
                           "economy": "Growth and jobs figures change what central banks do next",
                           "politics": "Governments move markets through taxes, spending and rules",
                           "commodities": "Metal and food prices feed costs and inflation",
                           "crypto": "Bitcoin moves with the appetite for risk"}.get(theme.key, theme.title), points)


def linked_companies(effects: pd.DataFrame, table: pd.DataFrame, factor: str, count: int = 6,
                     skip_industries: tuple[str, ...] = ()) -> tuple[pd.Series, pd.Series]:
    """Companies that clearly gain and clearly lose, strongest first."""
    c = clear(effects, factor)
    c = c[c.index.isin(table.index[~table["industry"].isin(skip_industries)])]
    return c[c > 0].iloc[::-1].head(count), c[c < 0].head(count)


# ── companies ────────────────────────────────────────────────────────────
def exposure_reading(name: str, effect: pd.Series, beta: float) -> Reading:
    """What the outside world does to one share."""
    found = []
    for key, f in FACTORS.items():
        if key in effect and ok(effect[key], effect[f"{key}_t"]) and abs(effect[f"{key}_t"]) >= 2.5:
            found.append((abs(effect[key]), effect[key], f))
    found.sort(key=lambda x: -x[0])
    points = []
    if ok(beta):
        points.append(f"When the whole market falls 10%, it has tended to fall about {pct(max(beta, 0) * 0.10, 0)}.")
    for _, e, f in found[:4]:
        points.append(f"In a week with {f.rise}, it did {pct(abs(e), 1)} {'better' if e > 0 else 'worse'} than its market.")
    if not found:
        points.append("None of the links with rates, oil, the dollar, chip shares or China stands out from chance.")
    points.append("These are averages of the last three years. A single week can go the other way.")
    top = found[0] if found else None
    head = (f"{name} is most sensitive to {top[2].title.lower() if top[2].key != 'dollar' else 'the dollar'}" if top else
            f"{name} mostly follows its market, whatever the news")
    return Reading(head, points)


def key_dates_reading(days: pd.DataFrame, results: pd.Series, next_results: str, today: pd.Timestamp) -> Reading:
    points = []
    if len(results) >= 4:
        usual = float(results.abs().mean())
        points.append(f"On its last {len(results)} results days it moved {pct(usual)} on average, up or down. "
                      f"The largest was {_move(float(results.loc[results.abs().idxmax()]))}.")
    upcoming = pd.Timestamp(next_results) if next_results else None
    if upcoming is not None and upcoming >= today:
        points.append(f"The next results are due {soon(upcoming, today)}.")
    if len(days):
        worst, best = days["extra"].idxmin(), days["extra"].idxmax()
        if days.at[best, "extra"] > 0:
            points.append(f"Its best day against the market was {day(best)} ({_move(days.at[best, 'move'])}).")
        if days.at[worst, "extra"] < 0:
            points.append(f"Its worst was {day(worst)} ({_move(days.at[worst, 'move'])}).")
        points.append("The headlines are what was published on those days. They are the likely reason, not a proven one.")
        ups = int((days["extra"] > 0).sum())
        head = f"{plural(len(days), 'day')} in the last year moved this share far more than its market: {ups} up, {len(days) - ups} down"
    else:
        head = "No day in the last year stands out from the market"
    return Reading(head, points)


def market_days_reading(days: pd.Series, name: str) -> Reading:
    if days.empty:
        return Reading("There is not enough price history.")
    up, down = days[days > 0], days[days < 0]
    total = float(np.prod(1 + days) - 1)
    points = [f"{len(up)} of these {len(days)} days were rises and {len(down)} were falls. Together they add up to {_move(total)}."]
    gaps = days.index.to_series().sort_values().diff().dt.days
    if (gaps <= 10).sum() >= 2:
        points.append("Several came close together. Large rises often follow large falls, so selling after a bad day tends to miss the rebound.")
    points.append("The headlines were published on the day or the day after. They show what people were talking about, which is usually but not "
                  "always the cause.")
    worst = days.idxmin()
    return Reading(f"The worst day for the {name} in the last year was {day(worst)} ({_move(float(days[worst]))})", points)


def basket_world_reading(effects: dict[str, float], beta: float) -> Reading:
    """How a portfolio would feel each example shock."""
    rows = sorted(effects.items(), key=lambda kv: -abs(kv[1]))
    points = [f"With {FACTORS[k].rise}: {_move(v)} against the market." if abs(v) >= 0.0015 else
              f"With {FACTORS[k].rise}: almost no extra effect." for k, v in rows]
    if ok(beta):
        points.insert(0, f"A 10% fall of the whole market has tended to cost them about {pct(max(beta, 0) * 0.10, 0)}.")
    points.append("Links that do not stand out from chance count as zero." if rows else
                  "Interest rates, oil, the dollar, chip shares and China have not moved them in a way that stands out from chance. Their own results and "
                  "the general market matter more.")
    key, top = rows[0] if rows else ("", 0.0)
    head = (f"Of the world factors measured here, {FACTORS[key].title.lower()} matter{'s' if key in ('oil', 'dollar') else ''} most to your shares"
            if abs(top) >= 0.0015 else "Your shares have no strong link to any of these world factors")
    return Reading(head, points)
