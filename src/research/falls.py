"""Winners, losers and falls: how far shares moved, with whom, and what is left standing.

``data/fall_validation.json`` (written by ``scripts/validate_falls.py``) holds what
happened after past falls.  The same ``sound`` rule is used there and on the page.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from ..config import ROOT_DIR
from .fmt import join, pct, plural, price
from .fundamentals import ok
from .readings import Reading
from .why import explain

PERIODS = {"day": "Day", "week": "Week", "month": "Month", "high": "From the year's high"}
IN_WORDS = {"day": "on the day", "week": "in a week", "month": "in a month", "high": "from its high of the last year"}
# How much a share has to lose for the fall to be listed.
DEEP = {"day": -0.05, "week": -0.08, "month": -0.12, "high": -0.25}
INDEX = {"IBEX 35": "^IBEX", "S&P 500": "^GSPC", "Nasdaq-100": "^NDX"}


# ══════════════════════════════════════════════════════════════════════════
#  Moves
# ══════════════════════════════════════════════════════════════════════════
def _one(close: pd.Series, now: float, today: pd.Timestamp) -> dict[str, float]:
    """Change over a week, a month and from the high of a year, ending at *now*."""
    close = close.dropna()
    out = dict.fromkeys(("week", "month", "high"), np.nan)
    if len(close) < 30 or not ok(now) or (today - close.index[-1]).days > 10:
        return out
    for key, start in (("week", today - pd.Timedelta(days=7)), ("month", today - pd.DateOffset(months=1))):
        base = close.loc[:start]
        if len(base):
            out[key] = now / float(base.iloc[-1]) - 1
    out["high"] = now / max(float(close.iloc[-252:].max()), now) - 1
    return out


def moves(closes: pd.DataFrame, table: pd.DataFrame, today: pd.Timestamp) -> pd.DataFrame:
    """One row per share: day, week, month, high."""
    rows = {t: {"day": table.at[t, "change"] / 100 if ok(table.at[t, "change"]) else np.nan, **_one(closes[t], table.at[t, "price"], today)}
            for t in table.index if t in closes}
    return pd.DataFrame(rows, index=["day", "week", "month", "high"]).T.astype(float)


def index_moves(closes: pd.DataFrame, live, today: pd.Timestamp) -> dict[str, dict[str, float]]:
    """The same for the three indices; *live* gives (level, % change today)."""
    out = {}
    for name, symbol in INDEX.items():
        level, change = live(symbol)
        if symbol in closes:
            level = level if ok(level) else float(closes[symbol].dropna().iloc[-1])
            out[name] = {"day": change / 100 if ok(change) else np.nan, **_one(closes[symbol], level, today), "level": level}
    return out


def big_day(close: pd.Series, period: str, down: bool) -> tuple[pd.Timestamp, float] | None:
    """The session that did most of the move, to look up its headlines."""
    move = close.dropna().pct_change().iloc[-{"day": 1, "week": 5, "month": 21, "high": 252}[period]:].dropna()
    if move.empty:
        return None
    at = move.idxmin() if down else move.idxmax()
    return at, float(move[at])


def company_of(move: float, sector: float, index: float) -> str:
    """Whether a share moved by itself, with its sector or with everything."""
    if not ok(move, sector, index) or move == 0:
        return ""
    if (move - sector) / move >= 0.5:
        return "By itself"
    return "With the market" if index / move >= 0.5 else "With its industry"


def add_context(m: pd.DataFrame, table: pd.DataFrame, indices: dict, period: str) -> pd.DataFrame:
    """Join the move of one period with its sector's and its own index's."""
    d = table.join(m[[period]].rename(columns={period: "move"}), how="inner")
    d = d[d["move"].map(ok)]
    typical = pd.Series(d["move"].median(), index=d.index)
    for level in ("sector", "industry"):                     # the closest group with enough companies wins
        g = d.groupby(level)["move"]
        typical = g.transform("median").where(g.transform("size") >= 5, typical)
    home = d["in_ibex"].map(lambda x: indices.get("IBEX 35" if x else "S&P 500", {}).get(period, np.nan))
    d["sector_move"], d["index_move"] = typical, home
    d["with"] = [company_of(a, b, c) for a, b, c in zip(d["move"], typical, home)]
    return d


def board_reading(d: pd.DataFrame, period: str, scope: str, indices: dict) -> Reading:
    """Breadth, sectors and what the extremes have in common."""
    up = float((d["move"] > 0).mean())
    words = {"day": "on the day", "week": "over the last week", "month": "over the last month"}[period]
    head = (f"{pct(up, 0)} of shares {'have risen' if period != 'day' else 'are up'} {words}")
    points = []
    level = indices.get(scope, {}).get(period, np.nan)
    if ok(level):
        points.append(f"The {scope} moved {pct(level, 1, True)} and its typical share {pct(d['move'].median(), 1, True)}."
                      + (" A few large companies did most of it." if abs(level - d["move"].median()) > 0.015 else ""))
    else:
        points.append(f"The typical share moved {pct(d['move'].median(), 1, True)}.")
    s = sectors(d)
    if len(s) >= 3:
        points.append(f"Strongest sector: {s.index[0].lower()} ({pct(s.iloc[0], 1, True)}). Weakest: {s.index[-1].lower()} ({pct(s.iloc[-1], 1, True)}).")
    for side, rows in (("winners", d.nlargest(10, "move")), ("losers", d.nsmallest(10, "move"))):
        top = rows["industry"].value_counts()
        if len(top) and top.iloc[0] >= 3:
            points.append(f"{top.iloc[0]} of the 10 biggest {side} are in {top.index[0].lower()}, so the cause is likely shared.")
    points.append("A big move says nothing by itself about the next one. Check what was behind it.")
    return Reading(head, points, "good" if up >= 0.6 else "bad" if up <= 0.4 else "neutral")


def sectors(d: pd.DataFrame) -> pd.Series:
    g = d.groupby("sector")["move"]
    return g.median()[g.size() >= 3].sort_values(ascending=False)


# ══════════════════════════════════════════════════════════════════════════
#  After a fall
# ══════════════════════════════════════════════════════════════════════════
def sound(d: pd.DataFrame) -> pd.Series:
    """Business in good order and price not above value.  Also used by the test."""
    return (d["quality"] >= 50) & (d["health"] >= 40) & (d["upside"] >= 0) & (d["confidence"] != "Low")


def fallen(d: pd.DataFrame, period: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(still sound, with a visible reason), each with the best business first."""
    f = d[d["move"] <= DEEP[period]]
    cut = pd.to_numeric(f["eps_revision"], errors="coerce") < -0.05          # known today, cannot be tested on the past
    good = sound(f) & ~cut
    return f[good].sort_values("overall", ascending=False), f[~good].sort_values("move")


def reason(c, row: pd.Series, table: pd.DataFrame) -> str:
    """The main thing that argues against a fallen share."""
    if ok(row["eps_revision"]) and row["eps_revision"] < -0.05:
        return f"Analysts cut their profit forecasts {pct(-row['eps_revision'], 0)} in three months."
    if not ok(row["upside"]):
        return "Too little reliable data to value it."
    if row["upside"] < 0:
        return f"Still {pct(-row['upside'], 0)} above its estimated value, even after the fall." if row["upside"] > -0.02 else \
               f"Still dear after the fall: estimated value {price(row['fair_value'], row['currency'])}, price {price(row['price'], row['currency'])}."
    if ok(row["quality"]) and row["quality"] < 50:
        return f"Below-average business: quality score {row['quality']:.0f} of 100."
    if ok(row["health"]) and row["health"] < 40:
        return f"Weak finances: health score {row['health']:.0f} of 100."
    if not ok(row["quality"], row["health"]):
        return "Its accounts are too incomplete to score."
    if row["confidence"] == "Low":
        return f"The estimate is too uncertain. {c.v.confidence_reasons[0]}."
    failed = [test for passed, test, _ in explain(c, row, table).checks if not passed]
    return f"Does not pass the test “{failed[0]}”." if failed else "Scores or data are incomplete."


def tests_passed(c, row: pd.Series, table: pd.DataFrame) -> tuple[int, int]:
    checks = explain(c, row, table).checks
    return sum(p for p, _, _ in checks), len(checks)


# ══════════════════════════════════════════════════════════════════════════
#  What happened after past falls
# ══════════════════════════════════════════════════════════════════════════
def load() -> dict | None:
    try:
        return json.loads((ROOT_DIR / "data" / "fall_validation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def episodes(close: pd.Series, depth: float = 0.10) -> list[dict]:
    """Every fall of at least *depth* from a record high, until the record was beaten."""
    c = close.dropna()
    v, highs, out, i = c.to_numpy(), c.cummax().to_numpy(), [], 0
    below = v < highs
    while i < len(v):
        if not below[i]:
            i += 1
            continue
        j = i
        while j < len(v) and below[j]:
            j += 1
        low = i + int(np.argmin(v[i:j]))
        fall = v[low] / highs[i] - 1
        if fall <= -depth:
            crossed = i + int(np.argmax(v[i:j] / highs[i] - 1 <= -depth))
            year = crossed + 252
            out.append({"peak": c.index[i - 1].date().isoformat(), "crossed": c.index[crossed].date().isoformat(), "low": c.index[low].date().isoformat(),
                        "back": c.index[j].date().isoformat() if j < len(v) else "", "fall": float(fall),
                        "after": float(v[year] / v[crossed] - 1) if year < len(v) else None,
                        "more": float(v[low] / v[crossed] - 1)})
        i = j
    return out


def index_reading(name: str, now: dict, past: dict) -> Reading:
    """Where the index is now and what followed earlier falls of 10%."""
    rows = past["episodes"]
    done = [e for e in rows if e["after"] is not None]
    if not done:
        return Reading(f"The {name} is {pct(-now['high'], 0)} below its high of the last year")
    mean, rose = float(np.mean([e["after"] for e in done])), float(np.mean([e["after"] > 0 for e in done]))
    back = [(pd.Timestamp(e["back"]) - pd.Timestamp(e["crossed"])).days / 30.4 for e in rows if e["back"]]
    better = mean > past["any_mean"] + 0.01
    points = [f"Since {past['since']} it fell 10% or more from a record {plural(len(rows), 'time')}. Buying on the day it crossed 10% returned {pct(mean, 0, True)} over the next "
              f"year on average, and {pct(rose, 0)} of those years were positive.",
              f"Buying on any day at all returned {pct(past['any_mean'], 0, True)}, with {pct(past['any_rose'], 0)} positive. "
              + ("The fall helped a little." if better else "So waiting for a fall was no better than just being invested."),
              f"After the first 10% it typically lost a further {pct(-float(np.median([e['more'] for e in rows])), 0)} before the bottom."]
    if back:
        points.append(f"Half of the time the old record was back within {np.median(back):.0f} months. The slowest took {max(back) / 12:.0f} years.")
    if len(done) < 10:
        points.append(f"{len(done)} cases are too few to call this a pattern.")
    return Reading(f"The {name} is {pct(-now['high'], 0)} below its high of the last year", points,
                   "warn" if now["high"] <= -0.10 else "neutral")


def evidence_reading(v: dict) -> Reading:
    g = {r["key"]: r for r in v["groups"]}
    every, good, rest = g["fallen"], g["sound"], g["other"]
    safer = good["lost20"] < rest["lost20"] - 0.02
    points = [f"Shares 20% or more below their high beat the average share {pct(every['beat'], 0)} of the time over the next year. A coin toss gives 50%.",
              f"Their average return was {pct(every['mean'], 1, True)} against the average share, but the typical one did {pct(every['median'], 1, True)}. "
              "A few spectacular recoveries made the difference, and nobody knew which.",
              f"Those that passed this page's rule beat it {pct(good['beat'], 0)} of the time, the others {pct(rest['beat'], 0)}."]
    points.append(f"Outcomes spread wide: {pct(every['gained50'], 0)} of the fallen rose 50% or more in the next year, against {pct(g['steady']['gained50'], 0)} of shares near "
                  "their high. Only buy with money that can wait, and in several shares.")
    points.append(f"What the rule did do is avoid disasters: {pct(good['lost20'], 0)} of those that passed lost 20% or more in the next year, against "
                  f"{pct(rest['lost20'], 0)} of the rest." if safer else
                  f"Nor did it avoid disasters: {pct(good['lost20'], 0)} of those that passed lost 20% or more in the next year, against {pct(rest['lost20'], 0)} of the rest.")
    edge = good["beat"] > max(rest["beat"], 0.5) + 0.03
    head = ("Buying sound companies after a fall has worked better than chance" if edge else
            "A fall alone was a coin toss. Checking the business lowered the risk, not the luck needed" if safer else
            "A fall has not been a reason to buy, with or without a sound business")
    return Reading(head, points, "good" if edge else "warn")


def past_line(v: dict) -> str:
    """One sentence of evidence to stand next to the list."""
    g = {r["key"]: r for r in v["groups"]}
    return (f"This is a reading list. In the past, shares that passed this rule after a 20% fall beat the average share {pct(g['sound']['beat'], 0)} of the "
            "time, about the same as a coin toss.")


def summary_line(period: str, scope: str, found: int, left: int) -> str:
    total = found + left
    if not total:
        return f"No share fell {pct(-DEEP[period], 0)} or more {IN_WORDS[period].replace('its', 'the')}. Try a longer period."
    rule = "quality of 50 or more, sound finances, a price below the estimated value, and no large cut in profit forecasts"
    many, fell = plural(total, "share"), pct(-DEEP[period], 0)
    if found == 0:
        return f"{many} fell {fell} or more. None still pass the rule: {rule}."
    if found == 1:
        return f"{many} fell {fell} or more. One still passes the rule: {rule}."
    return f"{many} fell {fell} or more. {found} still pass the rule: {rule}."


def names_in(rows: pd.DataFrame, count: int = 3) -> str:
    return join(list(rows["name"].head(count)))
