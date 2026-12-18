"""Companies ranked by goal: long term, short term, dividends, real growth and more.

Every ranking is a short recipe over columns of the main table, so the same code
ranks today's companies in the app and past ones in ``scripts/validate_model.py``.
Each has a time: how long the idea needs, and the period over which it is tested.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from . import tested
from .fmt import join, number, pct, plural
from .fundamentals import ok
from .readings import Reading

TOP = 20                               # how many of the best are tested on each past date


@dataclass(frozen=True)
class Ranking:
    key: str
    title: str
    time: str                          # shown in brackets after the title
    group: str
    rule: str                          # what it looks for, in words
    filter: Callable[[pd.DataFrame], pd.Series]
    recipe: tuple[tuple[str, float, bool], ...]      # (column, weight, higher is better)
    show: tuple[str, ...]              # table columns that matter for this ranking
    why: Callable[[pd.Series], str]    # one line per company
    test: str = "fwd3"                 # outcome it is judged by: fwd025, fwd, fwd3 or fwd5
    caution: str = ""

    @property
    def name(self) -> str:
        return f"{self.title} ({self.time})"


def _sound(d: pd.DataFrame) -> pd.Series:
    return (d["health"].fillna(50) >= 30) & (d["eps_norm"] > 0)


def _col(d: pd.DataFrame, name: str, missing: float = np.nan) -> pd.Series:
    return pd.to_numeric(d[name], errors="coerce").fillna(missing) if name in d else pd.Series(missing, index=d.index)


def _long(d):
    return _sound(d) & (d["confidence"] != "Low") & (d["upside"] > -0.15) & (d["quality"] >= 50)


def _medium(d):
    return _sound(d) & (d["confidence"] != "Low") & (d["upside"] > 0.10)


def _short(d):
    return (d["trend_score"] >= 20) & (d["ret_3m"] > 0) & (_col(d, "eps_revision", 0.0) > -0.02) & (d["ret_1m"] < 0.25)


def _dividend(d):
    covered = (d["payout"] <= 0.80) | (d["kind"] == "reit")
    return d["div_yield"].between(0.025, 0.12) & covered & _sound(d) & (_col(d, "dps_growth", 0.0) > -0.01)


def _dividend_growth(d):
    return (d["div_yield"] >= 0.01) & (_col(d, "dps_growth") > 0.03) & (d["payout"] <= 0.75) & _sound(d)


def _real_rise(d):
    return (d["ret_3y"] > 0.15) & (_col(d, "eps_growth_3y") > 0.03)


def _steady(d):
    return (d["ret_5y"] > 0.25) & (d["ret_3y"] > 0.10) & (d["ret_1y"] > 0) & (d["trend_score"] > 0) & (d["volatility"] < 0.40)


def _growing(d):
    return (d["revenue_cagr"] > 0.06) & (d["eps_norm"] > 0) & (_col(d, "share_change", 0.0) < 0.04)


def _calm(d):
    return _sound(d) & (d["volatility"] < 0.24) & (d["quality"].fillna(0) >= 40)


def _buybacks(d):
    return (d["share_change"] < -0.015) & _sound(d) & (d["upside"] > -0.25)


def _yearly(total: float, years: float) -> float:
    return (1 + total) ** (1 / years) - 1 if ok(total) and total > -1 else float("nan")


def _forecasts(r) -> str:
    """How analysts have moved their profit forecasts; empty when nobody follows the company."""
    x = r.get("eps_revision")
    return "" if not ok(x) else "forecasts unchanged in three months" if abs(x) < 0.005 else f"forecasts {pct(x, 0, True)} in three months"


def _price_gap(r) -> str:
    u = r["upside"]
    return ("no fair value" if not ok(u) else "priced at its fair value" if abs(u) < 0.02 else
            f"worth {pct(abs(u), 0)} {'more' if u > 0 else 'less'} than it costs")


RANKINGS: dict[str, Ranking] = {r.key: r for r in (
    Ranking("long", "Best for the long term", "5 years or more", "By time",
            "Good businesses with sound accounts and shrinking share counts, at a price that does not ask for too much.", _long,
            (("quality", 0.35, True), ("value", 0.30, True), ("growth", 0.15, True), ("health", 0.20, True)),
            ("quality", "value", "health", "return_on_capital"),
            lambda r: f"Quality {number(r['quality'], 0)} of 100, {_price_gap(r)}", "fwd5"),
    Ranking("medium", "Best for the medium term", "1 to 3 years", "By time",
            "Shares well below fair value, with profits and forecasts holding up while you wait for the gap to close.", _medium,
            (("value", 0.50, True), ("quality", 0.20, True), ("eps_revision", 0.15, True), ("analyst_upside", 0.15, True)),
            ("value", "quality", "eps_revision", "analyst_upside"),
            lambda r: ", ".join(x for x in (_price_gap(r).capitalize(), _forecasts(r)) if x),
            "fwd3"),
    Ranking("short", "Best for the short term", "1 to 3 months", "By time",
            "Shares already rising, ahead of their market, with profit forecasts going up and no recent spike.", _short,
            (("momentum", 0.45, True), ("eps_revision", 0.30, True), ("trend_score", 0.15, True), ("relative_1y", 0.10, True)),
            ("trend", "ret_3m", "ret_6m", "eps_revision"),
            lambda r: ", ".join(x for x in (f"Price {pct(r['ret_3m'], 0, True)}", _forecasts(r)) if x),
            "fwd025", "Short-term moves are mostly chance. Decide in advance at what price you would sell."),
    Ranking("dividends", "Best dividends", "paid every year", "Dividends",
            "A yield of 2.5% or more, paid from less than 80% of profit, not cut in recent years, by a company with sound accounts.", _dividend,
            (("div_yield", 0.40, True), ("payout", 0.20, False), ("health", 0.20, True), ("dps_growth", 0.20, True)),
            ("div_yield", "payout", "dps_growth", "health"),
            lambda r: f"Pays {pct(r['div_yield'])} a year" + (f" from {pct(r['payout'], 0)} of its profit" if ok(r.get("payout")) else ""),
            caution="A one-off special dividend can inflate a yield. The company page shows what was paid each year."),
    Ranking("dividend_growth", "Fastest-growing dividends", "last 3 years", "Dividends",
            "Dividends per share that rose at least 3% a year and still take less than 75% of profit.", _dividend_growth,
            (("dps_growth", 0.50, True), ("payout", 0.20, False), ("div_yield", 0.15, True), ("quality", 0.15, True)),
            ("dps_growth", "div_yield", "payout", "quality"),
            lambda r: f"Dividend {pct(r['dps_growth'], 0, True)} a year, now yielding {pct(r['div_yield'])}"),
    Ranking("real_rise", "Biggest rises backed by profits", "last 3 years", "Rises",
            "The share went up and profit per share went up with it. Ranked by the smaller of the two, so hype alone does not count.", _real_rise,
            (("real_rise", 1.0, True),), ("ret_3y", "eps_growth_3y", "pe_fwd", "upside"),
            lambda r: f"Price {pct(_yearly(r['ret_3y'], 3), 0, True)} a year, profit per share {pct(r['eps_growth_3y'], 0, True)} a year", "fwd"),
    Ranking("steady", "Steadiest risers", "last 5 years", "Rises",
            "The most return for the least swing: up over five years, three years and one year.", _steady,
            (("smooth_rise", 0.70, True), ("drawdown", 0.30, True)), ("ret_5y", "ret_1y", "volatility", "drawdown"),
            lambda r: f"{pct(_yearly(r['ret_5y'], 5), 0, True)} a year with swings of {pct(r['volatility'], 0)}", "fwd"),
    Ranking("growing", "Fastest-growing businesses", "last 3 years and next 2", "Business",
            "Sales growing over 6% a year without printing shares, with forecasts that point the same way.", _growing,
            (("revenue_cagr", 0.35, True), ("rev_next_growth", 0.35, True), ("eps_growth_3y", 0.30, True)),
            ("revenue_cagr", "rev_next_growth", "eps_growth_3y", "upside"),
            lambda r: f"Sales {pct(r['revenue_cagr'], 0, True)} a year" + (f", {pct(r['rev_next_growth'], 0, True)} expected next year" if ok(r.get("rev_next_growth")) else ""),
            "fwd3", "Fast growth fades quickly: in past data only about a quarter of it lasted five years."),
    Ranking("buybacks", "Buying back the most shares", "last 3 years", "Business",
            "The number of shares fell at least 1.5% a year, so each one left owns more of the company, and the price is not far above fair value.", _buybacks,
            (("share_change", 0.70, False), ("value", 0.30, True)), ("share_change", "buyback_yield", "upside", "quality"),
            lambda r: f"{pct(abs(r['share_change']))} fewer shares a year"),
    Ranking("calm", "Calmest and safest", "any time", "Business",
            "Small price swings, little debt and steady profits.", _calm,
            (("volatility", 0.35, False), ("health", 0.25, True), ("beta", 0.15, False), ("quality", 0.25, True)),
            ("volatility", "beta", "health", "quality"),
            lambda r: f"Swings of {pct(r['volatility'], 0)} a year, financial health {number(r['health'], 0)} of 100" if ok(r.get("health")) else f"Swings of {pct(r['volatility'], 0)} a year"),
)}


def prepare(table: pd.DataFrame) -> pd.DataFrame:
    """Columns that only the rankings need."""
    d = table.copy()
    yearly = (1 + _col(d, "ret_3y").clip(lower=-0.99)) ** (1 / 3) - 1
    d["real_rise"] = np.minimum(yearly, _col(d, "eps_growth_3y"))
    d["smooth_rise"] = np.log1p(_col(d, "ret_5y").clip(lower=-0.99)) / 5 / _col(d, "volatility").clip(lower=0.10)
    return d


def score(d: pd.DataFrame, ranking: Ranking) -> pd.Series:
    """0-100 for every company that passes the filter; a missing figure counts as average."""
    d = prepare(d) if "real_rise" not in d else d
    kept = d[ranking.filter(d).fillna(False).astype(bool)]
    if kept.empty:
        return pd.Series(dtype=float)
    total = pd.Series(0.0, index=kept.index)
    for column, weight, higher in ranking.recipe:
        rank = _col(kept, column).rank(pct=True, ascending=higher) if column in kept else pd.Series(np.nan, index=kept.index)
        total += weight * rank.fillna(0.5)
    points = 100 * total / sum(w for _, w, _ in ranking.recipe)
    return points.sort_values(ascending=False)


def ranked(table: pd.DataFrame, ranking: Ranking, count: int | None = None) -> pd.DataFrame:
    """The companies in order, with their place, score and the reason in one line."""
    d = prepare(table)
    points = score(d, ranking)
    out = d.loc[points.index[:count]].copy()
    out["place"], out["points"] = np.arange(1, len(out) + 1), points.iloc[:count]
    out["because"] = [ranking.why(r) for _, r in out.iterrows()]
    return out


# ══════════════════════════════════════════════════════════════════════════
#  What the past says about each ranking
# ══════════════════════════════════════════════════════════════════════════
PERIODS = {"fwd025": ("three months", 0.25), "fwd": ("year", 1), "fwd3": ("three years", 3), "fwd5": ("five years", 5)}


def tested_line(ranking: Ranking) -> tuple[str, str]:
    """(sentence, tone) on how the best of this ranking did on past dates."""
    r = ((tested.results() or {}).get("rankings") or {}).get(ranking.key)
    if not r:
        return "This ranking has not been tested on the past.", "neutral"
    period, _ = PERIODS[ranking.test]
    ahead = r["top"] - r["all"]
    line = (f"Tested on {plural(r['dates'], 'past date')} with US companies: over the next {period}, the {TOP} best returned {pct(r['top'], 0, True)} "
            f"on average and all companies {pct(r['all'], 0, True)}. They were ahead on {pct(r['ahead'], 0)} of the dates.")
    clear = abs(r["t"]) >= 2
    if not clear and r["ahead"] >= 0.6 and r["ahead"] == max(x["ahead"] for x in tested.results()["rankings"].values()):
        return line + " No other list here was ahead as often, though it could still be chance.", "neutral"
    if clear and ahead > 0:
        return line + " That is more than chance usually explains.", "good"
    if clear:
        return line + " Following it would have cost you.", "bad"
    return line + " That difference is small enough to be chance.", "neutral"


def ranking_reading(found: pd.DataFrame, ranking: Ranking, universe: int) -> Reading:
    if found.empty:
        return Reading("No company passes this filter today", [ranking.rule])
    best = found.iloc[0]
    second = found["name"].iloc[1:3].tolist()
    head = f"{best['name']} comes first" + (f", ahead of {join(second)}" if second else "")
    points = [f"{len(found)} of {universe} companies pass the filter."]
    sectors = found.head(10)["sector"].value_counts()
    if len(found) >= 8 and sectors.iloc[0] >= 5:
        points.append(f"{sectors.iloc[0]} of the first ten are in {sectors.index[0]}, so buying several is closer to one bet than to many.")
    dear = int(found.head(10)["verdict"].isin(["Overvalued", "Slightly overvalued"]).sum())
    if dear >= 4:
        points.append(f"{dear} of the first ten cost more than their fair value.")
    line, tone = tested_line(ranking)
    points.append(line)
    if ranking.caution:
        points.append(ranking.caution)
    return Reading(head, points, "warn" if tone == "bad" else "neutral")
