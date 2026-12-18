"""Curated shortlists: each one is a plain rule, applied to every company."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import pandas as pd

from .fmt import join, pct, plural
from .fundamentals import ok
from .readings import Reading


@dataclass(frozen=True)
class Shortlist:
    key: str
    title: str
    rule: str                          # the exact rule, in words
    pick: Callable[[pd.DataFrame], pd.DataFrame]
    show: tuple[str, ...]              # extra table columns that matter for this list
    caution: str = ""


def _solid(d: pd.DataFrame) -> pd.Series:
    return d["confidence"] != "Low"


def _best(d):
    return d[d["stance"] == "Strong candidate"].sort_values("overall", ascending=False)


def _quality(d):
    hit = (d["quality"] >= 70) & (d["upside"] >= 0.10) & _solid(d) & (d["health"].fillna(50) >= 30)
    return d[hit].sort_values("quality", ascending=False)


def _deep(d):
    hit = (d["upside"] >= 0.35) & _solid(d) & (d["health"].fillna(50) >= 25) & (d["eps_norm"] > 0)
    return d[hit].sort_values("value", ascending=False)


def _garp(d):
    hit = (d["growth"] >= 70) & (d["peg"] <= 1.6) & (d["upside"] >= -0.05) & (d["quality"] >= 50)
    return d[hit].sort_values("growth", ascending=False)


def _income(d):
    covered = (d["payout"] <= 0.80) | (d["kind"] == "reit")
    hit = (d["div_yield"].between(0.03, 0.10)) & covered & (d["health"].fillna(50) >= 40) & (d["upside"] >= -0.10)
    return d[hit].sort_values("div_yield", ascending=False)


def _turning(d):
    hit = (d["upside"] >= 0.10) & _solid(d) & (d["trend_score"] >= 20) & (d["eps_revision"] > 0.01)
    return d[hit].sort_values("momentum", ascending=False)


def _wait(d):
    hit = (d["quality"] >= 72) & (d["upside"] < -0.05)
    return d[hit].sort_values("quality", ascending=False)


def _stretched(d):
    hit = (d["verdict"] == "Overvalued") & (d["quality"] < 45) & _solid(d)
    return d[hit].sort_values("upside")


SHORTLISTS: dict[str, Shortlist] = {s.key: s for s in (
    Shortlist("best", "Best overall", "Well below fair value, above-average quality, and at least medium confidence.", _best,
              ("pe_fwd", "expected_growth", "return_on_capital")),
    Shortlist("quality", "Quality at a discount", "Quality score of 70 or more and at least 10% below fair value.", _quality,
              ("return_on_capital", "operating_margin", "net_debt_ebitda")),
    Shortlist("deep", "Deep value", "Fair value at least 35% above the price, profitable, and not over-indebted.", _deep,
              ("pe_fwd", "fcf_yield", "pb"), "Shares this cheap usually have a visible problem. Read the case against first."),
    Shortlist("garp", "Growth at a fair price", "Growth score of 70 or more without paying over 1.6 times that growth "
              "(PEG), and quality of 50 or more.", _garp, ("expected_growth", "rev_next_growth", "peg")),
    Shortlist("income", "Reliable dividends", "Yield between 3% and 10%, paid from less than 80% of profit, with a sound "
              "balance sheet.", _income, ("div_yield", "payout", "net_debt_ebitda")),
    Shortlist("turning", "Cheap and rising", "At least 10% below fair value, in an uptrend, with profit forecasts being "
              "raised.", _turning, ("trend", "eps_revision", "ret_6m")),
    Shortlist("wait", "Great companies to wait for", "Quality score of 72 or more, but priced above fair value.", _wait,
              ("buy_below", "return_on_capital", "implied_growth"),
              "Nothing to do today. The buy-below price is where a 20% margin of safety would begin."),
    Shortlist("stretched", "Priced for perfection", "Well above fair value with a below-average business.", _stretched,
              ("pe_fwd", "implied_growth", "expected_growth"),
              "Expensive shares can stay expensive for years. This is a list to be careful with, not a list to bet against."),
)}


def shortlist_reading(found: pd.DataFrame, universe: int) -> Reading:
    """What the list as a whole is telling you."""
    n = len(found)
    if n == 0:
        return Reading("No company passes this rule at today's prices", ["That is information too: there is no need to act."])
    sectors = found["sector"].value_counts()
    top = [f"{s} ({c})" for s, c in sectors.head(3).items()]
    head = f"{plural(n, 'company', 'companies')} of {universe} pass, led by {join(top)}" if n > 3 else \
        f"Only {plural(n, 'company', 'companies')} of {universe} pass: {join(found['name'].tolist())}"
    points, tone = [], "neutral"
    if n >= 5 and sectors.iloc[0] / n >= 0.4:
        points.append(f"{pct(sectors.iloc[0] / n, 0)} of the list is in {sectors.index[0]}. Those shares tend to move "
                      "together, so buying several is closer to one bet than to many.")
        tone = "warn"
    up = found["upside"].median()
    if ok(up):
        points.append(f"The typical gap to fair value is {pct(up, 0, True)}.")
    falling = (found["trend_score"] <= -20).mean()
    if falling >= 0.5:
        points.append(f"{pct(falling, 0)} are still in a downtrend, so buying in steps would make more sense than all at once.")
    cuts = (found["eps_revision"] < -0.03).mean()
    if cuts >= 0.35:
        points.append(f"Analysts are cutting forecasts for {pct(cuts, 0)} of them. Check that the profit the valuation "
                      "rests on will hold.")
    return Reading(head, points, tone)
