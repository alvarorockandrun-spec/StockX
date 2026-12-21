"""Why a share looks cheap or dear: the arithmetic, the evidence and the doubts.

Four questions, answered from the same numbers the valuation used:

1. Where does the gap come from?      ``bridge``    exact split by method
2. What facts support it?             ``evidence``  this company against a yardstick
3. Why might the market be right?     ``doubts``    the best case against the model
4. Bargain or trap?                   ``checks``    pass/fail tests with the figure

The fair value is a weighted mean of logs, so every method's push on the gap is
``weight × log(method value / price)`` and the pushes add up to the whole gap.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .fmt import join, number, pct, price, times
from .fundamentals import BALANCE_SHEET_KINDS, NAN, first, ok
from .readings import Reading, balance_reading, _by_key
from .tested import closed_per_year
from .valuation import cycle_factor


@dataclass
class Evidence:
    key: str
    label: str
    here: str
    yardstick: str
    against: str                       # what the yardstick is
    lean: float                        # > 0 points to cheap, < 0 to dear, in log-like units
    text: str                          # the same in a sentence

    @property
    def side(self) -> str:
        return "Cheap" if self.lean > 0.10 else "Dear" if self.lean < -0.10 else "Neutral"


@dataclass
class Why:
    direction: int                     # 1 cheap, −1 dear, 0 about fair
    reading: Reading
    bridge: list[tuple[str, float, float]] = field(default_factory=list)     # (method, push on the gap, weight)
    evidence: list[Evidence] = field(default_factory=list)
    doubts: list[str] = field(default_factory=list)
    checks: list[tuple[bool, str, str]] = field(default_factory=list)        # (passed, test, figure)
    closers: list[str] = field(default_factory=list)

    @property
    def title(self) -> str:
        return {1: "Why it looks underpriced", -1: "Why it looks overpriced", 0: "Why it looks fairly priced"}[self.direction]


def direction_of(verdict: str) -> int:
    low = verdict.lower()
    return 1 if "undervalued" in low else -1 if "overvalued" in low else 0


def gap_bridge(v, now: float) -> list[tuple[str, float, float]]:
    """Each method's push in percent of the price; they add up to the gap."""
    logs = [(m.label, m.weight * math.log(m.value / now), m.weight) for m in v.methods]
    total = sum(x for _, x, _ in logs)
    scale = v.upside / total if abs(total) > 1e-6 else 1.0
    return sorted([(n, x * scale, w) for n, x, w in logs], key=lambda r: -r[1])


def evidence_for(c, table: pd.DataFrame | None = None) -> list[Evidence]:
    """The yardsticks that apply to this kind of company."""
    f, v, cur = c.f, c.v, c.f.currency
    out: list[Evidence] = []
    if not v.available:
        return out
    cycle = cycle_factor(f)

    eps = f.r("eps_fwd_adj") * cycle
    if ok(eps) and eps > 0 and ok(v.warranted.get("pe", NAN)) and f.kind != "reit":
        here, fair = f.price / eps, v.warranted["pe"]
        year = "a normal year's profit" if abs(cycle - 1) > 0.1 else "next year's profit"
        out.append(Evidence("pe", "Price for each unit of profit", times(here), times(fair), "similar companies", math.log(fair / here),
                            f"It costs {number(here)} times {year}. Companies with similar growth, quality and size cost about {number(fair)}."))
    if f.kind == "reit" and ok(f.r("ffo_ps")) and f.r("ffo_ps") > 0 and ok(v.warranted.get("p_ffo", NAN)):
        here, fair = f.price / f.r("ffo_ps"), v.warranted["p_ffo"]
        out.append(Evidence("p_ffo", "Price for each unit of rental cash flow", times(here), times(fair), "similar property companies",
                            math.log(fair / here), f"It costs {number(here)} times its rental cash flow. Similar property companies cost about {number(fair)}."))
    if f.kind in BALANCE_SHEET_KINDS and ok(f.r("pb"), v.warranted.get("pb", NAN)) and f.r("pb") > 0:
        here, fair = f.r("pb"), v.warranted["pb"]
        roe = f.r("roe")
        out.append(Evidence("pb", "Price for each unit of shareholders' capital", times(here, 2), times(fair, 2), "banks and insurers with similar returns",
                            math.log(fair / here), f"It costs {number(here, 2)} times its book value" + (f" and earns {pct(roe, 0)} on it" if ok(roe) else "")
                            + f". Others with similar returns cost about {number(fair, 2)} times."))
    if v.growth and ok(v.implied_growth):
        need, see = v.implied_growth, v.growth.average
        shown = f"grow {pct(need)} a year" if need > 0.0005 else f"shrink {pct(-need)} a year" if need < -0.0005 else "stay flat"
        out.append(Evidence("growth", "Yearly profit growth the price needs", pct(need), pct(see), "what the model expects", float(np.clip((see - need) * 7, -1, 1)),
                            f"At this price its profit {'only has to ' if see > need and need > 0 else 'could ' if see > need else 'must '}{shown} for ten years. "
                            f"The model expects {pct(see) if see >= 0 else f'a fall of {pct(-see)}'}."))
    elif v.dividend is not None:
        need, see = v.dividend.implied_growth(f.price), v.dividend.growth
        if ok(need):
            out.append(Evidence("growth", "Yearly dividend growth the price needs", pct(need), pct(see), "what the model expects",
                                float(np.clip((see - need) * 9, -1, 1)), f"The price needs its dividend to grow {pct(need)} a year at first. The model expects {pct(see)}."))
    h = v.history
    if ok(h.current, h.typical):
        unit = "cash flow" if f.kind == "reit" else "profit"
        out.append(Evidence("history", f"Price for each unit of past {unit}", times(h.current), times(h.typical), "its own usual level", math.log(h.typical / h.current),
                            f"Investors usually paid {number(h.typical)} times {unit} for it. Today they pay {number(h.current)}."))
    cash = f.r("fcf_yield_after_sbc")
    if f.kind not in (*BALANCE_SHEET_KINDS, "reit") and ok(cash):
        if table is not None:
            usual = float(pd.to_numeric(table["fcf_yield"], errors="coerce").median())
            out.append(Evidence("cash", "Cash produced per 100 of market value", number(cash * 100), number(usual * 100), "the typical company covered here",
                                float(np.clip((cash - usual) * 9, -1, 1)), f"It produces {pct(cash)} of its market value in cash each year, after paying staff in shares. "
                                f"The typical company here produces {pct(usual)}."))
        elif cash > 0.06:
            out.append(Evidence("cash", "", pct(cash), "", "", min(cash * 5, 0.6), f"It produces {pct(cash)} of its market value in cash each year."))
    target, n = f.analyst.get("target", NAN), first(f.analyst.get("n", NAN), 0)
    if ok(target) and n >= 4 and table is not None:
        out.append(Evidence("analysts", "Price against the analysts' average target", price(f.price, cur), price(target, cur), f"{n:.0f} analysts",
                            math.log(target / f.price) - 0.08, f"The average of {n:.0f} analysts' targets is {price(target, cur)}."))
    return out


def short_reason(c) -> str:
    """One or two sentences for cards and tables."""
    d = direction_of(c.v.verdict)
    if not c.v.available:
        return "Too little reliable data to value it."
    items = evidence_for(c)
    if d:
        items = sorted([e for e in items if e.lean * d > 0.04], key=lambda e: -abs(e.lean))
        if not items:
            top = max(c.v.methods, key=lambda m: d * m.weight * math.log(m.value / c.f.price))
            return f"Mostly because of one method: {top.label[:1].lower() + top.label[1:]}."
    else:
        items = sorted(items, key=lambda e: abs(e.lean))
        return "The price is close to what the methods give" + (f". {items[0].text}" if items else ".")
    return " ".join(e.text for e in items[:2])


# ══════════════════════════════════════════════════════════════════════════
#  The other side
# ══════════════════════════════════════════════════════════════════════════
def _sector_gap(row: pd.Series, table: pd.DataFrame) -> float:
    group = table[(table["sector"] == row["sector"]) & table["upside"].map(ok)]
    return float(group["upside"].median()) if len(group) >= 8 else NAN


def _facts(c, row: pd.Series) -> dict[str, float]:
    f, by = c.f, _by_key(c)
    sales, margin = by.get("revenue"), by.get("margin")
    financial = f.kind in BALANCE_SHEET_KINDS
    return {
        "sales": sales.annual_growth if sales else NAN, "quarter": f.r("revenue_q_yoy"),
        "revision": row.get("eps_revision", NAN),
        "earns": f.r("roe") if financial else f.r("roic"),
        "costs": (c.v.cost.equity if financial else c.v.cost.wacc) if c.v.cost else NAN,
        "margin": f.r("operating_margin"), "usual": f.r("operating_margin_avg"),
        "margin_change": margin.last_change if margin else NAN,
        "cash": f.r("cash_conversion"), "payout": f.r("payout"),
        "trend": c.t.score, "relative": c.t.relative.get("1y", NAN),
    }


def _doubts_if_cheap(c, row, table, x) -> list[str]:
    f, out = c.f, []
    if ok(x["revision"]) and x["revision"] < -0.02:
        out.append(f"Analysts have cut their profit forecasts {pct(-x['revision'], 0)} in three months. The price may be ahead of further cuts.")
    if ok(x["margin"], x["usual"]) and 0 < x["usual"] * 1.2 < x["margin"]:
        out.append(f"Profit may be at a peak: it keeps {pct(x['margin'], 0)} of sales, against {pct(x['usual'], 0)} on average.")
    if ok(x["sales"]) and x["sales"] < -0.01:
        out.append(f"The business is shrinking: sales have fallen {pct(-x['sales'])} a year.")
    if f.kind != "reit" and ok(x["earns"], x["costs"]) and x["earns"] < x["costs"]:
        out.append(f"It earns {pct(x['earns'])} on its capital, which costs about {pct(x['costs'])}. Growth at that return adds no value.")
    if balance_reading(c).tone == "bad":
        out.append("The debt is heavy, so shareholders carry more risk than the valuation methods show.")
    if ok(x["relative"]) and x["relative"] < -0.15:
        out.append(f"It did {pct(-x['relative'], 0)} worse than its index over the last year. Markets often sense trouble before the accounts show it.")
    group = _sector_gap(row, table)
    if ok(group) and group > 0.10:
        out.append(f"The typical company in its sector ({row['sector'].lower()}) also looks cheap here, by {pct(group, 0)}, so part of the gap is about the industry "
                   "and not this company.")
    short = f.ownership.get("short_float", NAN)
    if ok(short) and short > 0.08:
        out.append(f"{pct(short, 0)} of its shares are sold short by investors who expect a fall.")
    if f.kind == "cyclical":
        out.append("Its profit follows the economic cycle. Such shares often look cheapest just before profit falls.")
    target, n = f.analyst.get("target", NAN), first(f.analyst.get("n", NAN), 0)
    if ok(target) and n >= 5 and target < f.price * 1.05:
        out.append("Analysts who follow it closely see little or no upside.")
    if c.v.confidence == "Low":
        out.append(f"The estimate itself is weak. {c.v.confidence_reasons[0]}.")
    if len(out) < 2 or not any("sales" in o or "forecasts" in o or "debt" in o or "capital" in o for o in out):
        out.append("The accounts do not explain the low price, so investors may fear something that is not in them yet. Check new rivals or technology, lawsuits, regulation and lost customers.")
    return out


def _doubts_if_dear(c, row, table, x) -> list[str]:
    f, out = c.f, []
    ahead = f.e("rev_next_growth")
    if ok(ahead) and ahead > 0.10:
        out.append(f"It is growing fast: sales should rise {pct(ahead, 0)} next year. If that lasts longer than the model assumes, the price can be right.")
    if ok(x["earns"], x["costs"]) and x["earns"] > x["costs"] + 0.12:
        out.append(f"It is a very good business: it earns {pct(x['earns'], 0) if x['earns'] < 0.8 else 'over 80%'} on its capital. Such companies rarely look cheap.")
    if ok(x["revision"]) and x["revision"] > 0.02:
        out.append(f"Analysts have raised their profit forecasts {pct(x['revision'], 0)} in three months, and the accounts may catch up with the price.")
    if ok(x["margin"], x["usual"]) and 0 < x["margin"] < x["usual"] * 0.85:
        out.append(f"Profit may be unusually low: it keeps {pct(x['margin'], 0)} of sales, against {pct(x['usual'], 0)} on average. A recovery would help.")
    group = _sector_gap(row, table)
    if ok(group) and group < -0.08:
        out.append(f"The typical company in its sector ({row['sector'].lower()}) also looks dear here, by {pct(-group, 0)}, so part of it is about the industry.")
    if ok(x["trend"]) and x["trend"] >= 40:
        out.append("The trend is up, and expensive shares can stay expensive for years.")
    target, n = f.analyst.get("target", NAN), first(f.analyst.get("n", NAN), 0)
    if ok(target) and n >= 5 and target > f.price * 1.10:
        out.append(f"{n:.0f} analysts see it {pct(target / f.price - 1, 0)} higher in a year. They may know of products or contracts the accounts do not show yet.")
    if c.v.confidence == "Low":
        out.append(f"The estimate itself is weak. {c.v.confidence_reasons[0]}.")
    if not out:
        out.append("Nothing in the accounts supports paying this much. The price relies on good news that has not arrived.")
    return out


def _checks_if_cheap(c, x) -> list[tuple[bool, str, str]]:
    f, out = c.f, []
    pace = x["quarter"] if ok(x["quarter"]) else x["sales"]
    if ok(pace):
        out.append((pace > 0, "Sales are growing", f"{pct(pace, 1, True)}" + (" in the latest quarter" if ok(x["quarter"]) else " a year")))
    if ok(x["revision"]):
        out.append((x["revision"] > -0.02, "Profit forecasts are holding", f"{pct(x['revision'], 0, True)} in three months"))
    if f.kind != "reit" and ok(x["earns"], x["costs"]):      # property depreciation hides what a REIT earns
        out.append((x["earns"] > x["costs"], "It earns more than its capital costs", f"{pct(x['earns'])} against {pct(x['costs'])}"))
    balance = balance_reading(c)
    out.append((balance.tone != "bad", "The balance sheet is sound", balance.headline))
    if f.kind in (*BALANCE_SHEET_KINDS, "utility", "reit"):
        if ok(x["payout"]) and f.kind != "reit" and x["payout"] > 0:
            out.append((x["payout"] < 0.85, "Profit covers the dividend", f"{pct(x['payout'], 0)} paid out"))
    elif ok(x["cash"]):
        out.append((x["cash"] >= 0.75, "Profit arrives as cash", f"{pct(x['cash'], 0)} of it"))
    if ok(x["margin"], x["usual"]) and x["usual"] > 0:
        out.append((x["margin"] <= x["usual"] * 1.2, "Profit is not at a peak", f"margin {pct(x['margin'])} against {pct(x['usual'])} on average"))
    if ok(x["trend"]):
        out.append((x["trend"] > -40, "The price is not in free fall", c.t.label.lower()))
    return out


def _checks_if_dear(c, x) -> list[tuple[bool, str, str]]:
    f, v, out = c.f, c.v, []
    ahead = f.e("rev_next_growth")
    if ok(ahead):
        out.append((ahead > 0.08, "Sales should grow fast", f"{pct(ahead, 0, True)} next year"))
    if ok(x["revision"]):
        out.append((x["revision"] > 0.01, "Profit forecasts are rising", f"{pct(x['revision'], 0, True)} in three months"))
    if ok(x["earns"], x["costs"]):
        out.append((x["earns"] > x["costs"] + 0.08, "It earns far more than its capital costs", f"{pct(x['earns'])} against {pct(x['costs'])}"))
    if ok(x["margin_change"]):
        out.append((x["margin_change"] > 0.005, "Margins are widening", f"{x['margin_change'] * 100:+.1f} points".replace("-", "−")))
    if v.growth and ok(v.implied_growth):
        need, see = v.implied_growth, v.growth.average
        out.append((need < max(see * 1.6, see + 0.02), "The growth it needs is within reach", f"{pct(need)} needed, {pct(see)} expected"))
    return out


def _closers(c, row, d: int) -> list[str]:
    """What could close the gap, with dates where they are known."""
    f, out = c.f, []
    nxt = pd.to_datetime(row.get("next_earnings") or None, errors="coerce")
    if pd.notna(nxt) and nxt >= pd.Timestamp.now().normalize():
        stamp = f"{nxt.day} {nxt:%B}"
        out.append(f"Results around {stamp}. " + ("Figures above forecasts would make the low price hard to defend." if d > 0 else
                                                 "At this price, figures merely in line may not be enough."))
    back, pay = f.r("buyback_yield"), f.r("div_yield")
    if d > 0:
        given = max(first(back, 0.0), 0.0) + max(first(pay, 0.0), 0.0)
        if given > 0.03:
            out.append(f"It returns {pct(given)} of its value to shareholders each year through dividends and buybacks, which pays you to wait.")
        if ok(row.get("eps_revision", NAN)) and row["eps_revision"] > 0.02:
            out.append("Analysts are raising their forecasts, which is often what makes a low price move.")
    else:
        out.append("Higher interest rates or one weak quarter usually hurt expensive shares most.")
    out.append(f"There may be no trigger. In past data, gaps like this closed slowly or not at all, only about {pct(closed_per_year(), 0)} of the way each year.")
    return out


def explain(c, row: pd.Series, table: pd.DataFrame) -> Why:
    """The full justification for one company."""
    v, f = c.v, c.f
    if not v.available:
        return Why(0, Reading("There is not enough reliable data to say", v.confidence_reasons))
    d, x = direction_of(v.verdict), _facts(c, row)
    items = evidence_for(c, table)
    bridge = gap_bridge(v, f.price)
    same = [e for e in items if d and e.lean * d > 0.10]
    other = [e for e in items if d and e.lean * d < -0.10]
    if d:
        doubts = (_doubts_if_cheap if d > 0 else _doubts_if_dear)(c, row, table, x)
        checks = [(bool(p), test, shown) for p, test, shown in (_checks_if_cheap if d > 0 else _checks_if_dear)(c, x)]
        passed, n = sum(p for p, _, _ in checks), len(checks)
        share = passed / n if n else 0.5
        head = f"Its estimated value is {pct(abs(v.upside), 0)} {'above' if d > 0 else 'below'} the price, and "
        if d > 0:
            end, tone = (("the accounts give little reason for such a difference", "good") if share >= 0.8 else
                         ("part of the difference has a reason", "neutral") if share >= 0.55 else ("the low price has good reasons", "warn"))
        else:
            end, tone = (("strong growth explains much of the difference", "neutral") if share >= 0.75 else
                         ("its growth explains only part of the difference", "warn") if share >= 0.45 else ("its results do not justify paying more", "bad"))
        if v.confidence == "Low":
            end, tone = "that estimate is too uncertain to rely on", "warn"
        points = [e.text for e in sorted(same, key=lambda e: -abs(e.lean))[:3]]
        if other:
            points.append(f"Not everything agrees: {join([e.label[:1].lower() + e.label[1:] for e in other[:2]])} point{'s' if len(other[:2]) == 1 else ''} the other way.")
        return Why(d, Reading(head + end, points, tone), bridge, items, doubts[:5], checks, _closers(c, row, d))
    cheap, dear = [e for e in items if e.lean > 0.10], [e for e in items if e.lean < -0.10]
    points = [e.text for e in (cheap[:1] + dear[:1])] or [e.text for e in items[:2]]
    points.append("Signs of a low price and of a high one cancel out." if cheap and dear else "The yardsticks give much the same answer as the market.")
    return Why(0, Reading(f"The price is within the normal error of the estimate ({pct(v.upside, 0, True)})", points), bridge, items, [], [], [])
