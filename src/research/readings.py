"""Plain-language analysis of every chart, and the case for and against.

Each function looks at the same numbers a chart shows and returns what a
careful reader would notice: one headline, then the evidence.  Nothing here is
generated text - every sentence is tied to a rule, so the same data always
gives the same reading.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from ..i18n import T, plain, spanish
from .fmt import big, day, join, number, pct, plural, price, times
from .fundamentals import BALANCE_SHEET_KINDS, NAN, div, first, ok
from .tested import closed_per_year, range_held, results
from .trend import support_resistance, trend_channel
from .valuation import METHOD_LABELS, dividend_value, run_dcf

INDEX_NAME = {"EUR": "IBEX 35", "USD": "S&P 500"}


@dataclass
class Reading:
    headline: str
    points: list[str] = field(default_factory=list)
    tone: str = "neutral"              # good / bad / warn / neutral


# ══════════════════════════════════════════════════════════════════════════
#  Price
# ══════════════════════════════════════════════════════════════════════════
def rsi(close: pd.Series, n: int = 14) -> float:
    move = close.diff().dropna()
    if len(move) < n * 4:
        return NAN
    up = move.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean().iloc[-1]
    down = (-move.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean().iloc[-1]
    return float(100 - 100 / (1 + up / down)) if down > 0 else 100.0


def price_reading(c, bars: pd.DataFrame) -> Reading:
    t, cur = c.t, c.f.currency
    if t.label == "Not enough history" or len(bars) < 60:
        return Reading("Too little price history for a trend")
    close = bars["close"]
    last = float(close.iloc[-1])
    if ok(t.vs_sma200):
        side = "above" if t.vs_sma200 >= 0 else "below"
        slope = ("rising" if t.slope200 > 0.01 else "falling" if t.slope200 < -0.01 else "flat") \
            if ok(t.slope200) else "flat"
        head = f"{t.label}: {pct(abs(t.vs_sma200), 0)} {side} its 200-day average, which is {slope}"
    else:
        head = t.label
    points = []
    channel = trend_channel(close)
    if channel is not None:
        slope, fit, pos = channel.attrs["slope"], channel.attrs["fit"], channel.attrs["position"]
        if fit >= 0.5:
            where = ("near the top of that channel, where moves have tended to pause" if pos > 1.3 else
                     "near the bottom of that channel, where buyers have tended to appear" if pos < -1.3 else
                     "close to the middle of that channel")
            points.append(f"Over 12 months the price has tracked a line {'rising' if slope > 0 else 'falling'} "
                          f"at {pct(abs(slope), 0)} a year. It is now {where}.")
        else:
            points.append("There is no clean trend line over 12 months: most of the movement has been back and forth.")
    below, above = support_resistance(bars)
    levels = []
    if below:
        levels.append(f"support at {price(below[0][0], cur)} ({pct(below[0][0] / last - 1, 0)}, "
                      f"turned {below[0][1]} times)")
    if above:
        levels.append(f"resistance at {price(above[0][0], cur)} ({pct(above[0][0] / last - 1, 0, True)}, "
                      f"turned {above[0][1]} times)")
    if levels:
        points.append(f"Nearest levels: {join(levels)}.")
    elif ok(t.range_position) and t.range_position > 0.97:
        points.append("The price is at a 12-month high, so there is no overhead resistance in this window.")
    if t.cross and t.cross_date:
        age = (close.index[-1] - pd.Timestamp(t.cross_date)).days
        if age <= 150:
            points.append(f"The 50-day average crossed {'above' if t.cross == 'golden' else 'below'} the 200-day on "
                          f"{day(t.cross_date)}. It is a slow signal that confirms a trend rather than predicting one.")
    if "volume" in bars and bars["volume"].iloc[-63:].sum() > 0:
        recent, move = bars.iloc[-63:], close.diff().iloc[-63:]
        up, down = recent["volume"][move > 0].mean(), recent["volume"][move < 0].mean()
        ratio = div(up, down)
        if ok(ratio) and (ratio > 1.15 or ratio < 0.87):
            points.append("Volume has been heavier on " + (
                "rising days over three months, a sign of steady buying." if ratio > 1 else
                "falling days over three months, a sign of steady selling."))
    strength = rsi(close)
    if ok(strength) and (strength > 72 or strength < 28):
        points.append(f"The 14-day RSI is {strength:.0f}, " + (
            "which is overbought: the recent rise has been unusually fast." if strength > 50 else
            "which is oversold: the recent fall has been unusually fast."))
    rel = t.relative.get("1y", NAN)
    if ok(rel):
        name = INDEX_NAME.get(cur, "index")
        points.append(f"Over 12 months it has {'beaten' if rel > 0 else 'lagged'} the {name} by "
                      f"{abs(rel) * 100:.0f} percentage points.")
    if ok(t.volatility):
        points.append(f"A typical month moves the price about ±{pct(t.volatility / math.sqrt(12), 0)}.")
    tone = "good" if t.score >= 20 else "bad" if t.score <= -20 else "neutral"
    return Reading(head, points, tone)


def relative_reading(lines: dict[str, pd.Series], name: str, index: str) -> Reading:
    """How the share did against its index and its closest peers."""
    frame = pd.DataFrame(lines).dropna()
    if len(frame) < 60:
        return Reading("Too little shared history to compare")
    total = frame.iloc[-1] / frame.iloc[0] - 1
    gap, years = total[name] - total[index], (frame.index[-1] - frame.index[0]).days / 365.25
    span = f"{years:.0f} years" if years >= 1.5 else f"{years * 12:.0f} months"
    head = f"It has {'beaten' if gap > 0 else 'lagged'} the {index} by {abs(gap) * 100:.0f} points in {span}"
    has_peers = "Closest peers" in total
    points = [f"{name} {pct(total[name], 0, True)}, {index} {pct(total[index], 0, True)}" + (
        f", its closest peers {pct(total['Closest peers'], 0, True)}." if has_peers else ".")]
    half = frame.iloc[-126:]
    recent = half.iloc[-1] / half.iloc[0] - 1
    r = recent[name] - recent[index]
    if abs(r) > 0.03 and (r > 0) != (gap > 0):
        points.append(f"The last six months go the other way: it is {abs(r) * 100:.0f} points "
                      f"{'ahead' if r > 0 else 'behind'}.")
    if has_peers:
        p = total[name] - total["Closest peers"]
        if abs(p) > 0.1:
            points.append(f"It did {'better' if p > 0 else 'worse'} than its peers too, so the cause is the company and not "
                          "only its industry." if (p > 0) == (gap > 0) else
                          "Against its own peers the picture is reversed, so the industry explains much of it.")
    return Reading(head, points, "good" if gap > 0.05 else "bad" if gap < -0.05 else "neutral")


def drawdown_text(close: pd.Series) -> str:
    fall = close / close.cummax() - 1
    deep = fall < -0.20
    starts = int(close.cummax()[deep].nunique())       # one per record high, however often the line is crossed
    now = fall.iloc[-1]
    return (f"The worst fall was {pct(abs(fall.min()), 0)}, reached in {fall.idxmin():%B %Y}."
            + (f" It fell more than 20% on {starts} occasions." if starts > 1 else "")
            + (f" Today it is {pct(abs(now), 0)} below its high." if now < -0.03 else " Today it is near its high."))


# ══════════════════════════════════════════════════════════════════════════
#  Valuation
# ══════════════════════════════════════════════════════════════════════════
def valuation_reading(c) -> Reading:
    f, v = c.f, c.v
    cur = f.currency
    if not v.available:
        return Reading("There is not enough reliable data to value this company", v.confidence_reasons)
    gap = v.upside
    head = (f"{v.verdict}: worth about {price(v.fair_value, cur)} against a price of {price(f.price, cur)} "
            f"({pct(gap, 0, True)})")
    points = []
    inside = v.low <= f.price <= v.high
    points.append(f"The plausible range is {price(v.low, cur)} to {price(v.high, cur)}, and the price is "
                  + ("inside it, so the gap may just be estimation error." if inside else
                     f"{'below' if f.price < v.low else 'above'} all of it."))
    values = sorted(v.methods, key=lambda m: m.value)
    if len(values) >= 3:
        cheap = sum(m.value > f.price for m in values)
        points.append(f"{cheap} of {len(values)} methods put the value above the price. The lowest is "
                      f"{_inside(values[0].label)} ({price(values[0].value, cur)}) and the highest is "
                      f"{_inside(values[-1].label)} ({price(values[-1].value, cur)}).")
    if ok(v.intrinsic, v.relative):
        r = v.intrinsic / v.relative - 1
        if r < -0.18:
            points.append("It looks dearer on its own cash flows than against similar companies. That usually means "
                          "the whole group is priced for low returns.")
        elif r > 0.18:
            points.append("It looks cheaper on its own cash flows than against similar companies. The market may be "
                          "doubting that today's profits last.")
    target, n = f.analyst.get("target", NAN), first(f.analyst.get("n", NAN), 0)
    if ok(target) and n >= 3:
        points.append(f"The average of {n:.0f} analyst targets is {price(target, cur)} "
                      f"({pct(target / f.price - 1, 0, True)}). Analysts as a group tend to be optimistic.")
    points.append(f"Confidence is {v.confidence.lower()}. " + " ".join(f"{r}." for r in v.confidence_reasons[:3]))
    tone = "good" if "undervalued" in v.verdict.lower() else "bad" if "overvalued" in v.verdict.lower() else "neutral"
    return Reading(head, points, tone)


def past_value_reading(d: pd.DataFrame, name: str, average: pd.Series, today: float = float("nan")) -> Reading:
    """What the model would have said about a company on past dates, and what happened next.

    *d* comes from ``tested.value_history``; *average* is the return of the
    average company after each of those dates and *today* the current fair value.
    """
    known = d[d["after_1y"].notna()]
    usual = average.reindex(known["day"]).to_numpy()
    beyond = pd.Series(known["after_1y"].to_numpy() - usual, index=known.index)
    cheap, dear = known["verdict"] > 0, known["verdict"] < 0
    closed = d[d["after_3y"].notna() & (d["verdict"] != 0)]           # younger dates would only count once they succeed
    met = int(closed["met"].notna().sum())
    points = []
    for group, word in ((cheap, "cheap"), (dear, "dear")):
        if group.sum():
            extra = beyond[group].mean()
            points.append(f"It looked {word} on {plural(int(group.sum()), 'date')}. A year later it had returned "
                          f"{pct(known.loc[group, 'after_1y'].mean(), 0, True)} on average"
                          + (f", {pct(abs(extra), 0)} {'better' if extra >= 0 else 'worse'} than the average company." if ok(extra) else "."))
    if len(closed):
        points.append(f"When there was a gap, the price reached that fair value within three years on {met} of {len(closed)} dates.")
    last = float(d["fair"].iloc[-1]) if len(d) else float("nan")
    points.append("Each dot uses only the yearly accounts published by that day, without analyst forecasts." + (
        " Today's value also uses the latest quarters and forecasts, and here that changes a lot."
        if ok(last, today) and min(last, today) > 0 and max(last / today, today / last) > 1.5 else " Today's value knows more than those did."))
    n_cheap, n_dear = int(cheap.sum()), int(dear.sum())
    good, bad = beyond[cheap].mean(), beyond[dear].mean()
    if n_dear >= 0.6 * max(len(known), 1) and ok(bad) and bad > 0.02:
        return Reading(f"The model has usually called {name} dear, and it kept beating the average", points, "warn")
    if n_cheap >= 3 and n_dear >= 3 and ok(good, bad):
        if good > 0.02 and bad < -0.02:
            return Reading(f"For {name} the fair value has been a useful guide", points, "good")
        if good < -0.02 and bad > 0.02:
            return Reading(f"For {name} the fair value has pointed the wrong way", points, "bad")
        return Reading(f"For {name} the fair value has been a mixed guide", points, "neutral")
    if n_cheap >= 3 and ok(good):
        return Reading(f"Buying {name} when it looked cheap {'paid better than the average company' if good > 0.02 else 'did worse than the average company' if good < -0.02 else 'did about as well as the average company'}",
                       points, "good" if good > 0.02 else "bad" if good < -0.02 else "neutral")
    if n_dear >= 3 and ok(bad) and bad < -0.02:
        return Reading(f"When {name} looked dear, it did worse than the average company", points, "good")
    return Reading(f"Too few clear calls on {name} to judge the fair value by", points, "neutral")


def dcf_reading(c) -> Reading:
    v, cur = c.v, c.f.currency
    if v.dcf is None or v.inputs is None:
        return Reading("A cash-flow model does not suit this company", [
            "Banks and insurers are valued on the profit they earn on their capital instead." if
            c.f.kind in BALANCE_SHEET_KINDS else "It has no steady operating profit to project."])
    implied, expected = v.implied_growth, v.growth.average
    tone = "neutral"
    if ok(implied):
        diff = implied - expected
        head = (f"Today's price needs profit to grow {pct(implied)} a year for ten years. "
                f"The model expects {pct(expected)}")
        tone = "bad" if diff > 0.025 else "good" if diff < -0.02 else "neutral"
    else:
        low = run_dcf(replace(v.inputs, growth=-0.25)).per_share > c.f.price
        head = ("The price would be justified even if profit shrank steadily" if low else
                "No realistic growth rate justifies the price on this method alone")
        tone = "good" if low else "bad"
    points = []
    record = c.f.r("revenue_cagr")
    if ok(record):
        points.append(f"For scale, sales {'grew' if record >= 0 else 'shrank'} {pct(abs(record))} a year over the last "
                      "reported years.")
        bands = (results() or {}).get("inputs", {}).get("bands", [])
        if bands and abs(record) > 0.06:          # the point of the calibration: the past seldom repeats
            b = min(bands, key=lambda x: abs(x["past"] - record))
            points.append(f"Such a pace rarely lasts. US companies whose sales had {'grown' if b['past'] >= 0 else 'shrunk'} about "
                          f"{pct(abs(b['past']), 0)} a year went on to grow {pct(b['real'], 0)} a year over the next five.")
    points.append(f"{pct(v.dcf.terminal_share, 0)} of the value comes from profits more than ten years away, so small "
                  "changes in the assumptions move the result a lot.")
    up = run_dcf(replace(v.inputs, discount=v.inputs.discount + 0.01)).per_share
    points.append(f"Investors asking for one more point of return (from {pct(v.inputs.discount)} to "
                  f"{pct(v.inputs.discount + 0.01)}) would cut the value from {price(v.dcf.per_share, cur)} "
                  f"to {price(up, cur) if up > 0 else 'nothing, because the debt would take it all'}.")
    return Reading(head, points, tone)


def dividend_reading(c) -> Reading:
    """What the price assumes about the dividend (property trusts)."""
    d, cur = c.v.dividend, c.f.currency
    need = d.implied_growth(c.f.price)
    head = (f"Today's price needs the dividend to grow about {pct(need)} a year at first. The model expects {pct(d.growth)}"
            if need > -0.005 else
            f"Today's price would be justified even if the dividend fell {pct(-need)} a year at first. The model expects {pct(d.growth, 1, True)}")
    points = [f"It pays {price(d.dps, cur, 2)} a share, a yield of {pct(c.f.r('div_yield'))}. Growth then settles at "
              f"{pct(d.terminal)}."]
    cover = div(d.dps, c.f.r("ffo_ps"))
    if ok(cover):
        points.append(f"The dividend takes {pct(cover, 0)} of funds from operations, "
                      + ("which leaves room." if cover < 0.75 else "which is normal for a property trust." if cover < 0.9 else
                         "which leaves little room if rents fall."))
    up = dividend_value(d.dps, d.cost + 0.01, d.growth, d.terminal)
    now = dividend_value(d.dps, d.cost, d.growth, d.terminal)
    if ok(up, now):
        points.append(f"If investors asked for one more point of return (from {pct(d.cost)} to {pct(d.cost + 0.01)}), the value "
                      f"would fall from {price(now, cur)} to {price(up, cur)}.")
    return Reading(head, points, "good" if need < d.growth - 0.02 else "bad" if need > d.growth + 0.02 else "neutral")


def sensitivity_reading(grid: pd.DataFrame, now: float, at: tuple[float, float]) -> str:
    """What the growth × required-return table says, in one or two sentences."""
    g = grid.sort_index()
    middle_row, middle_col = g.index.get_loc(at[0]), list(g.columns).index(at[1])
    mid = float(g.iloc[middle_row, middle_col])
    if not mid > 0:
        return ""
    by_growth = g.iloc[:, middle_col]
    by_return = g.iloc[middle_row]
    grow, ask = (by_growth.max() - by_growth.min()) / mid, (by_return.max() - by_return.min()) / mid
    above = int((g.to_numpy(dtype=float) > now).sum())
    text = f"{above} of {g.size} combinations are worth more than today's price. "
    if grow < 0.25:
        return text + ("Growth barely matters here, because each unit reinvested earns about what it costs. The return you "
                       "require decides the result.")
    return text + ("Growth matters more than the return you require." if grow > 1.3 * ask else
                   "The return you require matters more than growth." if ask > 1.3 * grow else
                   "Growth and the return you require matter about equally.")


def history_reading(c) -> Reading:
    h = c.v.history
    if not ok(h.typical, h.current):
        return Reading("Not enough profitable years to compare with its own past")
    diff = h.current / h.typical - 1
    noun = "FFO" if "FFO" in h.label else "earnings"
    head = (f"At {times(h.current)} {noun} it costs {pct(abs(diff), 0)} {'more' if diff > 0 else 'less'} than its usual "
            f"{times(h.typical)}" if abs(diff) > 0.07 else
            f"At {times(h.current)} {noun} it is priced about as usual ({times(h.typical)})")
    points = []
    growth = c.v.growth.start if c.v.growth else NAN
    record = c.f.r("net_income_cagr")
    if abs(diff) > 0.07 and ok(growth, record):
        if diff < 0 and growth < record - 0.03:
            points.append("Part of the discount is deserved: growth is expected to be slower than it was.")
        elif diff < 0:
            points.append("Growth is not expected to slow much, so the discount is not explained by forecasts.")
        elif diff > 0 and growth > record + 0.02:
            points.append("Faster expected growth explains part of the higher price.")
        else:
            points.append("Forecast growth does not explain the higher price.")
    points.append(f"Based on {plural(len(h.per_year), 'year')}, which is a short record.")
    return Reading(head, points, "good" if diff < -0.12 else "bad" if diff > 0.15 else "neutral")


# ══════════════════════════════════════════════════════════════════════════
#  The business
# ══════════════════════════════════════════════════════════════════════════
def _by_key(c) -> dict:
    return {b.key: b for b in c.business}


def growth_reading(c) -> Reading:
    f, b = c.f, _by_key(c)
    sales, profit = b.get("revenue"), b.get("net_income_norm")
    if not sales:
        return Reading("Too few annual reports to describe growth")
    s, p = sales.annual_growth, profit.annual_growth if profit else NAN
    if ok(s, p):
        if s > 0.02 and p > s + 0.02:
            head, tone = f"Profit is growing faster than sales ({pct(p)} against {pct(s)} a year)", "good"
        elif s > 0.02 and p < s - 0.04:
            head, tone = f"Sales grow {pct(s)} a year but profit is not keeping up ({pct(p)})", "warn"
        elif s > 0.02:
            head, tone = f"Sales and profit are growing together, about {pct(s)} and {pct(p)} a year", "good"
        elif s < -0.02:
            head, tone = f"Sales are shrinking by {pct(abs(s))} a year", "bad"
        else:
            head, tone = f"Sales are flat ({pct(s, 1, True)} a year)", "neutral"
    else:
        head = f"Sales: {sales.detail}"
        tone = "good" if ok(s) and s > 0.03 else "bad" if ok(s) and s < -0.02 else "neutral"
    points = []
    if profit and profit.direction in ("Turned negative", "Negative"):
        points.append("The company lost money in its latest year.")
        tone = "bad"
    q = f.r("revenue_q_yoy")
    if ok(q, s):
        pace = "speeding up" if q > s + 0.03 else "slowing down" if q < s - 0.03 else "holding its pace"
        points.append(f"Latest quarter: sales {pct(q, 1, True)} on a year earlier, so growth is {pace}.")
    nxt = f.e("rev_next_growth")
    if ok(nxt):
        points.append(f"Analysts expect sales {pct(nxt, 1, True)} next year" + (
            f" and earnings per share {pct(f.e('eps_next_growth'), 0, True)}."
            if ok(f.e("eps_next_growth")) and abs(f.e("eps_next_growth")) < 2 and f.e("eps_cur") > 0 else "."))
    return Reading(head, points, tone)


def equity_return_reading(c) -> Reading:
    """Banks and insurers: the return on shareholders' money against what that money costs."""
    f, a = c.f, c.f.annual
    roe, need = f.r("roe"), c.v.cost.equity if c.v.cost else NAN
    yearly = (a["net_income"] / a["equity"]).dropna()
    if not ok(roe):
        return Reading("Its return on equity is not reported")
    head = f"It earns {pct(roe)} a year on shareholders' equity"
    if not ok(need):
        return Reading(head)
    tone = "good" if roe > need + 0.015 else "bad" if roe < need - 0.015 else "neutral"
    head += f", {'above' if roe > need + 0.005 else 'below' if roe < need - 0.005 else 'close to'} the {pct(need)} they need"
    points = ["Above that rate, every unit of profit it keeps adds value, and the share deserves to cost more than its book "
              "value." if roe > need else "Below that rate, growing destroys value, and the share deserves to cost less than its "
              "book value."]
    if len(yearly) >= 3 and abs(yearly.iloc[-1] - yearly.iloc[0]) > 0.01:
        rising = yearly.iloc[-1] > yearly.iloc[0]
        points.append(f"The return has {'risen' if rising else 'fallen'} from {pct(yearly.iloc[0])} in {yearly.index[0].year} to "
                      f"{pct(yearly.iloc[-1])} in {yearly.index[-1].year}.")
    pb = f.r("pb")
    if ok(pb):
        points.append(f"The price is {times(pb)} book value.")
    return Reading(head, points, tone)


def margin_reading(c) -> Reading:
    f = c.f
    margin, change, usual = f.r("operating_margin"), f.r("margin_change"), f.r("operating_margin_avg")
    if not ok(margin):
        return Reading("No operating margin is reported for this type of company")
    head = f"It keeps {pct(margin)} of sales as operating profit"
    tone, points = "neutral", []
    if ok(change) and abs(change) >= 0.01:
        head += f", {'up' if change > 0 else 'down'} {abs(change) * 100:.1f} points since {f.annual.index[0].year}"
        tone = "good" if change > 0 else "bad"
    elif ok(change):
        head += " and that has been steady"
    roic, cost = f.r("roic"), c.v.cost.wacc if c.v.cost else NAN
    if ok(roic, cost):
        points.append(f"Each 100 invested in the business earns {roic * 100:.0f} a year after tax. Its funding costs "
                      f"about {cost * 100:.0f}, so growth {'adds' if roic > cost else 'destroys'} value.")
    if f.kind == "cyclical" and ok(usual) and margin > 1.25 * usual > 0:
        points.append(f"Margins are well above their {pct(usual)} average. In a cyclical industry that often marks a "
                      "peak, so the valuation scales profits down.")
        tone = "warn"
    vol = f.r("margin_volatility")
    if ok(vol) and vol > 0.06:
        points.append("Margins swing widely from year to year, which makes forecasts less reliable.")
    return Reading(head, points, tone)


def cash_reading(c) -> Reading:
    f = c.f
    if f.kind in BALANCE_SHEET_KINDS:
        return Reading("Free cash flow is not meaningful for banks and insurers",
                       ["Customer deposits and claims run through their cash flow."])
    conversion, fcf, profit = f.r("cash_conversion"), f.m("fcf"), f.m("net_income")
    points, tone = [], "neutral"
    if not ok(fcf):
        return Reading("Free cash flow is not reported")
    if fcf <= 0:
        head, tone = f"The business is using cash: free cash flow is {big(fcf, f.currency)}", "bad"
        if f.kind == "utility":
            points.append("Normal for a utility that is building networks, but it must keep borrowing to do it.")
            tone = "warn"
    else:
        ratio = div(fcf, profit)
        head = f"Free cash flow of {big(fcf, f.currency)} is {pct(f.r('fcf_yield'))} of the company's market value"
        tone = "good" if f.r("fcf_yield") > 0.05 else "neutral"
        if ok(ratio) and profit > 0:
            points.append("Cash backs up the reported profit." if ratio >= 0.85 else
                          f"Only {pct(ratio, 0)} of reported profit turns into free cash, mostly because of investment."
                          if conversion >= 1 else
                          f"Only {pct(ratio, 0)} of reported profit turns into free cash, so check what absorbs it.")
    sbc = div(f.m("sbc"), fcf)
    if ok(sbc) and sbc > 0.2 and fcf > 0:
        points.append(f"Staff are paid partly in shares worth {pct(sbc, 0)} of free cash flow. That is a real cost to "
                      "owners, and the valuation subtracts it.")
    paid = first(f.m("dividends"), 0.0) + first(f.m("buybacks"), 0.0)
    if paid > 0 and fcf > 0:
        share = paid / fcf
        points.append(f"Dividends and buybacks returned {big(paid, f.currency)}, {pct(share, 0)} of free cash flow"
                      + (", which is more than it generated." if share > 1.05 else "."))
        if share > 1.2 and tone == "good":
            tone = "warn"
    change = f.r("share_change")
    if ok(change) and abs(change) > 0.01:
        points.append(f"The share count has {'fallen' if change < 0 else 'risen'} {pct(abs(change))} a year, "
                      f"so each share owns {'more' if change < 0 else 'less'} of the business.")
    return Reading(head, points, tone)


def balance_reading(c) -> Reading:
    f = c.f
    if f.kind in BALANCE_SHEET_KINDS:
        eq = f.r("equity_assets")
        strong = {"bank": 0.06, "insurer": 0.12}.get(f.kind, 0.10)
        return Reading(f"Shareholders' equity is {pct(eq)} of assets",
                       [f"For this type of company about {pct(strong, 0)} or more is comfortable. Regulatory capital "
                        "ratios are stricter and are not in this data."],
                       "good" if ok(eq) and eq >= strong else "warn")
    net, lever, cover = f.m("net_debt"), f.r("net_debt_ebitda"), f.r("interest_cover")
    heavy = {"utility": 5.5, "reit": 7.0}.get(f.kind, 3.5)
    points = []
    if ok(net) and net <= 0:
        head, tone = f"It has more cash than debt ({big(-net, f.currency)} net cash)", "good"
    elif ok(lever):
        tone = "good" if lever < heavy * 0.45 else "neutral" if lever < heavy else "bad"
        word = "light" if tone == "good" else "manageable" if tone == "neutral" else "heavy"
        head = f"Debt is {word}: {times(lever)} a year's EBITDA"
        if f.kind in ("utility", "reit"):
            points.append("This type of company normally carries more debt, and the limits used here allow for it.")
    elif ok(net):
        head, tone = f"It owes {big(net, f.currency)} net and has no positive EBITDA to pay it from", "bad"
    else:
        return Reading("Debt is not reported")
    if ok(cover) and ok(net) and net > 0:
        points.append(f"Operating profit covers interest {times(cover)}" + (
            ", which is thin." if cover < 3 else " over." if cover < 100 else " over, so interest is not a concern."))
        if cover < 2:
            tone = "bad"
    z = f.r("altman_z")
    if ok(z):
        points.append(f"The Altman Z-score is {number(z)} ({'safe' if z > 3 else 'grey zone' if z > 1.8 else 'distress zone'}; "
                      "above 3 is safe, below 1.8 is a warning).")
        if z < 1.8 and tone != "bad":
            tone = "warn"
    ratio = f.r("current_ratio")
    if ok(ratio) and ratio < 0.8:
        points.append(f"Short-term assets cover only {pct(ratio, 0)} of short-term bills. That is common where customers "
                      "pay first, and a risk otherwise.")
    return Reading(head, points, tone)


def segments_reading(c) -> Reading | None:
    parts = c.f.segments.get("business") or c.f.segments.get("geography")
    if not parts or len(parts) < 2:
        return None
    total = sum(v for _, v in parts)
    name, top = parts[0][0], parts[0][1] / total
    head = (f"The largest activity is {name}, with {pct(top, 0)} of sales" if c.f.segments.get("business") else
            f"The largest market is {name}, with {pct(top, 0)} of sales") + (", so the company depends on it" if top > 0.6 else "")
    points = []
    geo = c.f.segments.get("geography") or []
    if geo and c.f.segments.get("business"):
        g_total = sum(v for _, v in geo)
        points.append(f"The largest region is {geo[0][0]} with {pct(geo[0][1] / g_total, 0)} of sales.")
    if len(parts) >= 4 and top < 0.4:
        points.append("No single activity dominates, which spreads the risk.")
    return Reading(head, points, "warn" if top > 0.8 else "neutral")


def earnings_reading(c) -> Reading:
    f = c.f
    known = [s for s in f.surprises if ok(s["surprise"])]
    points, tone = [], "neutral"
    rev = first(f.e("eps_next_rev90"), f.e("eps_cur_rev90"))
    if ok(rev) and abs(rev) < 3:
        if abs(rev) < 0.01:
            head = "Analysts have left their profit forecasts unchanged over three months"
        else:
            head = (f"Analysts have {'raised' if rev > 0 else 'cut'} next year's profit forecast by "
                    f"{pct(abs(rev), 0 if abs(rev) > .1 else 1)} in three months")
            tone = "good" if rev > 0.02 else "bad" if rev < -0.02 else "neutral"
        points.append("Forecast changes tend to continue in the same direction for a few months.")
    else:
        head = "No recent change in analyst forecasts is available"
    if known:
        beats = sum(s["surprise"] > 0.005 for s in known)
        usual = float(np.median([s["surprise"] for s in known]))
        points.append(f"Results beat forecasts in {beats} of the last {len(known)} quarters. " + (
            "The typical result was close to the forecast." if abs(usual) < 0.01 else
            f"The typical result was {pct(abs(usual), 1)} {'better' if usual > 0 else 'worse'} than expected."))
    low, high, mid = f.e("eps_next_low"), f.e("eps_next_high"), f.e("eps_next")
    if ok(low, high, mid) and mid > 0:
        width = (high - low) / mid
        points.append(f"Forecasts for next year run from {price(low, f.currency, 2)} to {price(high, f.currency, 2)} a share, "
                      f"{'a wide spread, so the outcome is uncertain' if width > 0.6 else 'a normal spread' if width > 0.2 else 'a narrow spread'}.")
    return Reading(head, points, tone)


# ══════════════════════════════════════════════════════════════════════════
#  Forecast, score and peers
# ══════════════════════════════════════════════════════════════════════════
def forecast_reading(c) -> Reading:
    y, cur = c.forecast.year, c.f.currency
    if y is None:
        return Reading("No forecast is possible without a valuation")
    move = y.p50 / c.f.price - 1
    head = (f"Central estimate in 12 months: {price(y.p50, cur)} ({pct(move, 0, True)}), "
            f"with 8 in 10 outcomes between {price(y.p10, cur)} and {price(y.p90, cur)}")
    points = ["The centre is mostly the normal return investors need for this much risk. A gap to fair value moves it "
              f"very little, because in a 2011 to 2025 test such gaps closed by only about {pct(closed_per_year(), 0)} a year.",
              f"The range is wide because the share itself swings about {pct(c.forecast.volatility, 0)} a year. In the "
              f"same test, ranges built this way held {pct(range_held(), 0)} of outcomes."]
    if abs(c.v.upside) > 0.2 if ok(c.v.upside) else False:
        points.append(f"Fair value ({price(c.v.fair_value, cur)}) answers a different question: what the business is "
                      "worth, not where the price will be on a given date.")
    return Reading(head, points)


def scenario_reading(c) -> Reading | None:
    s = {x.name: x for x in c.forecast.scenarios}
    if len(s) < 3:
        return None
    cur, now = c.f.currency, c.f.price
    up, down = s["Bull"].price / now - 1, s["Bear"].price / now - 1
    if down >= 0:
        head, tone = "Even the bear case ends above today's price", "good"
    elif up <= 0:
        head, tone = "Even the bull case ends below today's price", "bad"
    else:
        ratio = up / -down
        head = (f"In three years the bull case gains {pct(up, 0)} and the bear case loses {pct(-down, 0)}")
        tone = "good" if ratio > 2 else "bad" if ratio < 0.8 else "neutral"
    return Reading(head, [f"{x.name}: {x.story}, or {price(x.price, cur)}." for x in c.forecast.scenarios], tone)


def score_reading(row: pd.Series) -> Reading:
    names = {"value": "value", "quality": "quality", "growth": "growth", "health": "financial health",
             "momentum": "momentum"}
    have = {k: row[k] for k in names if ok(row.get(k))}
    if not have:
        return Reading("Not enough data to score this company")
    best, worst = max(have, key=have.get), min(have, key=have.get)
    strong = [names[k] for k in have if have[k] >= 70]
    weak = [names[k] for k in have if have[k] <= 30]
    head = (f"Strong on {join(strong)}" + (f", weak on {join(weak)}" if weak else "") if strong else
            f"Weak on {join(weak)}" if weak else
            f"Average across the board; best on {names[best]}, worst on {names[worst]}")
    points = [f"Ranks above {row['overall']:.0f}% of the companies covered." if row["overall"] < 99.5 else
              "Ranks first among the companies covered."] if ok(row.get("overall")) else []
    tone = "good" if row.get("overall", 50) >= 70 else "bad" if row.get("overall", 50) <= 30 else "neutral"
    return Reading(head, points, tone)


def peers_of(table: pd.DataFrame, ticker: str, count: int = 8) -> pd.DataFrame:
    """Same industry first, then same sector, nearest in size; one row per company."""
    me = table.loc[ticker]
    pool = table[(table["sector"] == me["sector"]) & (table.index != ticker) & table["fair_value"].notna()]
    if me["cik"]:
        pool = pool[pool["cik"] != me["cik"]]
    pool = pool[~(pool["cik"].duplicated() & pool["cik"].astype(bool))]
    distance = (np.log(pool["market_cap"].astype(float)) - math.log(me["market_cap"])).abs()
    rank = distance + 10.0 * (pool["industry"] != me["industry"])
    return table.loc[[ticker, *rank.sort_values().index[:count]]]


def peers_reading(peers: pd.DataFrame, ticker: str) -> Reading:
    me, others = peers.loc[ticker], peers.drop(index=ticker)
    if len(others) < 3:
        return Reading("Too few comparable companies")
    key, label = (("pb", "price to book") if me["kind"] in BALANCE_SHEET_KINDS else ("pe_fwd", "forward P/E"))
    mine, theirs = me[key], others[key].median()
    quality = me["quality"] - others["quality"].median() if ok(me["quality"]) else NAN
    if not ok(mine, theirs):
        return Reading("It cannot be compared on earnings because it has no forecast profit")
    diff = mine / theirs - 1
    dearer = "dearer" if diff > 0 else "cheaper"
    if abs(diff) < 0.08:
        head, tone = f"Priced in line with its peers on {label} ({times(mine)} against {times(theirs)})", "neutral"
    else:
        head = f"{pct(abs(diff), 0)} {dearer} than its peers on {label} ({times(mine)} against {times(theirs)})"
        tone = "bad" if diff > 0 else "good"
    points = []
    if ok(quality):
        if abs(quality) < 8:
            points.append("Its business quality is similar to theirs" + (
                ", so the price difference needs another explanation." if abs(diff) >= 0.15 else "."))
        else:
            better = quality > 0
            points.append(f"Its business quality scores {'higher' if better else 'lower'} "
                          f"({me['quality']:.0f} against {others['quality'].median():.0f})" + (
                              ", which supports a higher price." if better and diff > 0.08 else
                              ", yet it is cheaper. That is worth a closer look." if better and diff < -0.08 else
                              ", which supports a lower price." if not better and diff < -0.08 else
                              ", yet it is dearer." if not better and diff > 0.08 else "."))
    best = others.dropna(subset=["upside"]).sort_values("upside", ascending=False)
    if len(best) and ok(me["upside"]) and best["upside"].iloc[0] > max(me["upside"], 0) + 0.1:
        points.append(f"Within this group the model sees the largest gap to fair value in {best['name'].iloc[0]} "
                      f"({pct(best['upside'].iloc[0], 0, True)}).")
    return Reading(head, points, tone)


# ══════════════════════════════════════════════════════════════════════════
#  The case for and against
# ══════════════════════════════════════════════════════════════════════════
@dataclass
class Case:
    positives: list[str]
    negatives: list[str]
    watch: list[str]                   # what would change the view
    summary: str


def investment_case(c, row: pd.Series) -> Case:
    f, v, t = c.f, c.v, c.t
    cur = f.currency
    good: list[tuple[float, str]] = []
    bad: list[tuple[float, str]] = []
    trust = {"High": 1.0, "Medium": 0.7, "Low": 0.35}[v.confidence]

    if v.available:
        gap = math.log1p(v.upside)
        if gap > 0.08:
            good.append((3.2 * min(gap, 0.8) * trust + 0.6, f"The price is {pct(1 - f.price / v.fair_value, 0)} below the "
                         f"estimated fair value of {price(v.fair_value, cur)} ({v.confidence.lower()} confidence)."))
        elif gap < -0.09:
            bad.append((3.2 * min(-gap, 0.8) * trust + 0.6, f"The price is {pct(f.price / v.fair_value - 1, 0)} above the "
                        f"estimated fair value of {price(v.fair_value, cur)} ({v.confidence.lower()} confidence)."))
        if v.confidence == "Low":
            bad.append((1.0, f"The fair value itself is uncertain. {v.confidence_reasons[0]}."))
    if v.growth and ok(v.implied_growth):
        diff = v.implied_growth - v.growth.average
        if diff > 0.03:
            bad.append((6 * min(diff, .15) + .5, f"The price already needs {pct(v.implied_growth)} yearly profit growth "
                                                 f"for a decade; {pct(v.growth.average)} looks more likely."))
        elif diff < -0.02:
            good.append((6 * min(-diff, .12) + .5, f"The price assumes only {pct(v.implied_growth)} yearly profit growth; "
                                                   f"{pct(v.growth.average)} looks achievable."))

    financial = f.kind in BALANCE_SHEET_KINDS
    earn, cost = (f.r("roe"), v.cost.equity if v.cost else NAN) if financial else (f.r("roic"), v.cost.wacc if v.cost else NAN)
    what = "return on equity" if financial else "return on invested capital"
    if ok(earn, cost):
        if earn > cost + 0.05:
            shown = f"{pct(earn, 0)}" if earn < 0.8 else "over 80%"
            good.append((0.8 + min(earn - cost, 0.4) * 2, f"A strong business: {what} of {shown} against a cost of about "
                                                          f"{pct(cost, 0)}."))
        elif earn < cost - 0.01:
            bad.append((1.1, f"A weak {what} of {pct(earn)}, below the roughly {pct(cost, 0)} its capital costs."))

    by = _by_key(c)
    sales, profit, margin = by.get("revenue"), by.get("net_income_norm"), by.get("margin")
    if sales and ok(sales.annual_growth):
        if sales.annual_growth > 0.07:
            good.append((0.6 + 3 * min(sales.annual_growth, 0.3), f"Sales have grown {pct(sales.annual_growth, 0)} a year."))
        elif sales.annual_growth < -0.015:
            bad.append((1.0, f"Sales have shrunk {pct(-sales.annual_growth)} a year."))
    if not f.r("eps_norm") > 0:
        bad.append((1.8, "It is not profitable over the last 12 months."))
    elif profit and ok(profit.last_change) and profit.last_change < -0.15:
        bad.append((0.9, f"Profit fell {pct(-profit.last_change, 0)} in the latest year."))
    if margin and margin.good is False and margin.last_change < -0.02:
        bad.append((0.9, f"Operating margin has slipped {abs(margin.last_change) * 100:.1f} points over the period."))
    elif margin and margin.good and margin.last_change > 0.02:
        good.append((0.8, f"Operating margin has widened {margin.last_change * 100:.1f} points over the period."))

    rev = row.get("eps_revision", NAN)
    if ok(rev) and abs(rev) < 3:
        if rev > 0.03:
            good.append((0.7 + min(rev, 0.3) * 2, f"Analysts have raised profit forecasts {pct(rev, 0)} in three months."))
        elif rev < -0.03:
            bad.append((0.8 + min(-rev, 0.3) * 2, f"Analysts have cut profit forecasts {pct(-rev, 0)} in three months."))

    if not financial:
        fy = f.r("fcf_yield_after_sbc")
        if ok(fy) and fy > 0.055:
            good.append((0.6 + 8 * min(fy, .12), f"Generous cash flow: {pct(fy)} of its market value each year, after stock pay."))
        elif ok(f.m("fcf")) and f.m("fcf") < 0 and f.kind != "utility":
            bad.append((1.2, "It is spending more cash than it brings in."))
        balance = balance_reading(c)
        if balance.tone == "good":
            good.append((0.6, balance.headline + "."))
        elif balance.tone == "bad":
            bad.append((1.3, balance.headline + "."))
        conv = f.r("cash_conversion")
        if ok(conv) and conv < 0.7 and f.kind not in ("utility", "reit"):
            bad.append((0.8, f"Reported profit is poorly backed by cash ({pct(conv, 0)} converted)."))
    z = f.r("altman_z")
    if ok(z) and z < 1.8:
        bad.append((0.8, f"The Altman Z-score of {number(z)} is in the warning zone for financial distress."))

    dy, payout = f.r("div_yield"), f.r("payout")
    if ok(dy) and dy > 0.03:
        covered = f.kind in ("reit",) or (ok(payout) and payout < 0.8)
        text = f"A {pct(dy)} dividend yield" + (f", {'covered by' if covered else 'but it takes'} "
                                               f"{pct(payout, 0)} of profit" if ok(payout) and f.kind != "reit" else "")
        (good if covered else bad).append((0.5 + 6 * min(dy, .08), text + "."))
    net = f.r("buyback_yield")
    if ok(net) and net > 0.025:
        good.append((0.6, f"Buybacks, after stock pay, return {pct(net)} of the company each year."))
    elif ok(f.r("share_change")) and f.r("share_change") > 0.025:
        bad.append((0.8, f"The share count grows {pct(f.r('share_change'))} a year, diluting owners."))

    if ok(t.score):
        if t.score >= 40:
            good.append((0.7, f"The price trend is on its side ({t.label.lower()})."))
        elif t.score <= -40:
            bad.append((0.9, f"The share is in a {t.label.lower()}, {pct(abs(t.drawdown), 0)} below its five-year high."))
    short = f.ownership.get("short_float", NAN)
    if ok(short) and short > 0.10:
        bad.append((0.8, f"{pct(short, 0)} of the tradable shares are sold short, so many professionals are betting against it."))
    if f.kind == "cyclical" and ok(f.r("operating_margin_avg")) and f.r("operating_margin") > 1.3 * f.r("operating_margin_avg") > 0:
        bad.append((1.1, "Margins are far above their average in an industry where they tend to fall back."))
    for note in f.flags:
        if "Share count" in note or "disagree" in note or "months old" in note:
            bad.append((0.9, note + "."))
    target, n = f.analyst.get("target", NAN), first(f.analyst.get("n", NAN), 0)
    if ok(target) and n >= 5 and v.available:
        up = target / f.price - 1
        if up > 0.08 and v.upside < -0.12:
            good.append((0.8, f"Analysts disagree with this model: their average target is {pct(up, 0)} above the price."))
        elif up < 0 < v.upside - 0.12:
            bad.append((0.9, f"Analysts disagree with this model: their average target is {pct(-up, 0)} below the price."))

    good.sort(key=lambda x: -x[0])
    bad.sort(key=lambda x: -x[0])
    return Case([s for _, s in good[:6]], [s for _, s in bad[:6]], _watch(c), _summary(c, row))


def _watch(c) -> list[str]:
    f, v, cur = c.f, c.v, c.f.currency
    out = []
    if v.available:
        if f.price > v.buy_below:
            out.append(f"A price below {price(v.buy_below, cur)} would leave a 20% margin of safety.")
        else:
            out.append(f"Above {price(v.fair_value, cur)} the discount would be gone.")
    if v.inputs is not None and v.dcf is not None and v.dcf.per_share > 0:
        weight = sum(m.weight for m in v.methods if m.family == "Intrinsic")
        lower = run_dcf(replace(v.inputs, growth=v.inputs.growth - 0.03)).per_share
        if lower > 0:
            hit = v.fair_value * (lower / v.dcf.per_share) ** weight
            if lower < 0.96 * v.dcf.per_share:
                out.append(f"Growth 3 points lower than assumed would cut fair value to about {price(hit, cur)}.")
            else:
                out.append("Faster or slower growth barely changes the value, because new investment earns little more "
                           "than it costs.")
    usual, margin = f.r("operating_margin_avg"), f.r("operating_margin")
    if ok(usual, margin) and margin > 0 and usual > 0 and margin / usual > 1.15:
        out.append(f"Watch the operating margin: {pct(margin)} now against {pct(usual)} on average.")
    nxt = f.events.get("next_earnings")
    if nxt and pd.Timestamp(nxt) >= pd.Timestamp.now().normalize():
        out.append(f"The next results are due around {day(nxt)}.")
    return out


def _inside(label: str) -> str:
    """A label in the middle of a sentence: "Own usual multiple" → "own usual multiple", but "P/E" stays."""
    low = lambda x: x[:1].lower() + x[1:] if x[1:2].islower() else x                                         # noqa: E731
    return T(low(plain(label)), low(spanish(label)))


def industry_words(industry: str) -> str:
    """"Utilities - Regulated Electric" → "regulated electric utilities"."""
    lower = lambda text: " ".join(w if len(w) > 1 and w.isupper() else w.lower() for w in text.split())      # noqa: E731
    main, _, kind = plain(industry or "its industry").partition(" - ")
    return T(lower(f"{kind} {main}"), lower(spanish(industry or "its industry")))


def _summary(c, row: pd.Series) -> str:
    """Two sentences: what the company is like, and what the price says."""
    q, v = row.get("quality", NAN), c.v
    grade = ("a high-quality" if q >= 70 else "an above-average" if q >= 55 else "an average" if q >= 40 else
             "a below-average") if ok(q) else "a"
    industry = industry_words(c.f.industry or c.f.sector)
    one = f"{c.f.name} is {grade} business in {industry}"
    g = v.growth.average if v.growth else NAN
    if ok(g):
        one += (f", with profit expected to grow about {pct(g, 0)} a year" if g >= 0.005 else
                f", with profit expected to shrink about {pct(-g, 0)} a year" if g <= -0.005 else
                ", with little profit growth expected")
    one += "."
    return f"{one} {row['stance_why']}."


def business_vs_price(c) -> Reading | None:
    """Do the accounts and the share price tell the same story?"""
    by = _by_key(c)
    profit, sales = by.get("net_income_norm"), by.get("revenue")
    year = c.t.returns.get("1y", NAN)
    basis = profit if profit and ok(profit.last_change) else sales
    if not basis or not ok(basis.last_change, year):
        return None
    up, change = basis.last_change > 0.05, basis.last_change
    noun = "profit" if basis is profit else "sales"
    rating = (1 + year) / (1 + change) - 1 if change > -0.9 else NAN
    paying = f"Investors now pay {pct(abs(rating), 0)} {'more' if rating > 0 else 'less'} for each unit of {noun} than a year ago."
    if up and year < -0.08:
        return Reading(f"The business and the share have parted ways: {noun} {pct(change, 0, True)}, price {pct(year, 0, True)}",
                       [paying, "That is where bargains come from, but also where the market sees trouble first. "
                        "Check whether forecasts are being cut."], "neutral" if c.f.e("eps_next_rev90") > -0.02 else "warn")
    if not up and change < -0.03 and year > 0.10:
        return Reading(f"The share is running ahead of the business: price {pct(year, 0, True)}, {noun} {pct(change, 0, True)}",
                       [paying, "They are counting on a recovery that has not shown up in the accounts yet."], "warn")
    head = f"Over the last year {noun} changed {pct(change, 0, True)} and the price {pct(year, 0, True)}"
    if not ok(rating) or abs(rating) < 0.05:
        return Reading(head, ["The price moved in line with the business, so the valuation barely changed."], "neutral")
    cause = ("Most of the rise came from a higher valuation, which cannot repeat for ever." if year > 0 and rating > max(change, 0) else
             "The fall came from a lower valuation and not from the business." if year < 0 < change else "")
    return Reading(head, [paying] + ([cause] if cause else []), "neutral")


# ══════════════════════════════════════════════════════════════════════════
#  Several companies together
# ══════════════════════════════════════════════════════════════════════════
def compare_reading(rows: pd.DataFrame) -> Reading:
    """Which of a handful of companies offers the best mix of price and quality."""
    known = rows[rows["upside"].map(ok)]
    if len(known) < 2:
        return Reading("Too few of these companies could be valued to compare them")
    name, points = rows["name"], []
    cheap, best = known["upside"].astype(float).idxmax(), None
    quality = rows["quality"].dropna().astype(float)
    if len(quality) >= 2:
        best = quality.idxmax()
    gap = float(known.at[cheap, "upside"])
    if best == cheap:
        head = f"{name[cheap]} is both the cheapest against its fair value and the best business"
    elif gap < -0.05:
        head = f"None of them looks cheap. {name[cheap]} is the closest to its fair value ({pct(gap, 0, True)})"
    else:
        head = f"{name[cheap]} is the cheapest against its fair value ({pct(gap, 0, True)})"
    if best is not None and best != cheap:
        points.append(f"{name[best]} is the strongest business (quality {quality[best]:.0f} of 100), with a gap of "
                      f"{pct(rows.at[best, 'upside'], 0, True)}.")
    growth = rows["expected_growth"].dropna().astype(float)
    if len(growth) >= 2 and growth.max() - growth.min() > 0.02:
        fast = growth.idxmax()
        points.append(f"{name[fast]} should grow fastest, at about {pct(growth[fast], 0)} a year.")
    weak = [name[t] for t in known.index if known.at[t, "confidence"] == "Low"]
    if weak:
        points.append(f"The estimate for {join(weak)} is uncertain, so give it less weight.")
    frail = [name[t] for t in rows.index if ok(rows.at[t, "health"]) and rows.at[t, "health"] < 20]
    if frail:
        points.append(f"{join(frail)} {'scores' if len(frail) == 1 else 'score'} low on financial health, so check the debt.")
    down = [name[t] for t in rows.index if rows.at[t, "trend_score"] <= -40]
    if down:
        points.append(f"The price of {join(down)} is still falling.")
    return Reading(head, points, "good" if gap > 0.1 else "neutral")


def race_reading(lines: dict[str, pd.Series]) -> Reading:
    frame = pd.DataFrame(lines).dropna()
    if len(frame) < 30:
        return Reading("Too little shared history to compare")
    total = (frame.iloc[-1] / frame.iloc[0] - 1).sort_values(ascending=False)
    swing = frame.pct_change(fill_method=None).std() * math.sqrt(252)
    depth = (frame / frame.cummax() - 1).min()
    points = [f"{total.index[-1]} did worst, with {pct(total.iloc[-1], 0, True)}."]
    calm, wild = swing.idxmin(), swing.idxmax()
    if swing[wild] > 1.25 * swing[calm]:
        points.append(f"{wild} swings most ({pct(swing[wild], 0)} a year) and {calm} least ({pct(swing[calm], 0)}).")
    points.append(f"The deepest fall was {pct(-depth.min(), 0)}, in {depth.idxmin()}.")
    return Reading(f"{total.index[0]} did best, with {pct(total.iloc[0], 0, True)}", points)


def correlation_reading(table: pd.DataFrame) -> Reading:
    """Table of correlations between weekly returns."""
    pairs = [(table.iat[i, j], table.index[i], table.columns[j]) for i in range(len(table)) for j in range(i)]
    if not pairs:
        return Reading("Two companies are needed")
    pairs.sort()
    low, high, mean = pairs[0], pairs[-1], float(np.mean([p[0] for p in pairs]))
    head = ("They move closely together, so owning all of them spreads little risk" if mean > 0.6 else
            "They move partly together, so owning several spreads some risk" if mean > 0.3 else
            "They move fairly independently, so owning several spreads risk well")
    points = [f"The closest pair is {high[1]} and {high[2]} ({high[0]:.2f})."]
    if len(pairs) > 1:
        points.append(f"The most independent pair is {low[1]} and {low[2]} ({low[0]:.2f}).")
    points.append("1 means always in step and 0 means unrelated. In a market crash most shares fall together.")
    return Reading(head, points)


# ══════════════════════════════════════════════════════════════════════════
#  The user's own holdings
# ══════════════════════════════════════════════════════════════════════════
def portfolio_reading(h: pd.DataFrame, independent: float) -> Reading:
    """How the money is spread and how it is priced."""
    by = h.groupby("name").agg(weight=("weight", "sum"), upside=("upside", "first"), verdict=("verdict", "first"))
    sectors = h.groupby("sector")["weight"].sum().sort_values(ascending=False)
    known = h[h["upside"].map(ok)]
    points, tone = [], "neutral"
    if len(known) and known["weight"].sum() > 0.3:
        trust = known["confidence"].map({"High": 1.0, "Medium": 0.75, "Low": 0.35}).astype(float)
        gap = float((known["upside"] * trust * known["weight"]).sum() / known["weight"].sum())
        head = (f"Your shares together look worth about {pct(abs(gap), 0)} {'more' if gap > 0 else 'less'} than they cost today"
                if abs(gap) > 0.04 else "Your shares together are priced close to fair value")
        tone = "good" if gap > 0.1 else "warn" if gap < -0.12 else "neutral"
        unsure = known.loc[(known["confidence"] == "Low") & (known["upside"].abs() > 0.15), "name"].unique()
        if len(unsure):
            points.append(f"The estimate for {join(list(unsure[:3]))} is uncertain, so it counts for less in that figure.")
    else:
        head = "Too few of your shares can be valued to judge the whole"
    top = by["weight"].idxmax()
    if len(by) == 1:
        points.append("Everything is in one company, so its bad news is all yours.")
    elif by.at[top, "weight"] > 0.35 or independent < 4:
        points.append(f"{top} is {pct(by.at[top, 'weight'], 0)} of the total. The mix carries as much company risk as "
                      f"{independent:.1f} equal positions; most of that risk goes away above about 15.")
    if len(sectors) and sectors.iloc[0] > 0.5 and len(by) > 1:
        points.append(f"{pct(sectors.iloc[0], 0)} is in {sectors.index[0]}.")
    dear = by[by["verdict"].isin(["Overvalued", "Slightly overvalued"])].index
    cheap = by[by["verdict"].isin(["Undervalued", "Slightly undervalued"])].index
    if len(dear):
        points.append(f"Dear against fair value: {join(list(dear[:4]))}.")
    if len(cheap):
        points.append(f"Still cheap: {join(list(cheap[:4]))}.")
    return Reading(head, points, tone)


def holding_note(r: pd.Series) -> str:
    """The one thing most worth knowing about a holding now."""
    if not ok(r["upside"]):
        return "It cannot be valued with this data."
    falling, rising = r["trend_score"] <= -40, r["trend_score"] >= 40
    cut = ok(r["eps_revision"]) and r["eps_revision"] < -0.05
    if r["verdict"] in ("Overvalued", "Slightly overvalued"):
        if falling:
            return "Dear and falling: the weakest mix. Check why you still own it."
        return "The price is ahead of the business" + (", though the trend is still up." if rising else ".")
    if r["verdict"] in ("Undervalued", "Slightly undervalued"):
        if cut:
            return "Looks cheap, but analysts are cutting forecasts. Check that the case still holds."
        return "Looks cheap" + (" and the trend agrees." if rising else ", but the market has not agreed yet." if falling else ".")
    return ("Fairly priced, but the price is falling." if falling else "Fairly priced and rising." if rising else "Fairly priced.")


def basket_reading(b, value: float, index: str, currency: str = "EUR") -> Reading:
    """The range of outcomes for the whole portfolio and what drives it."""
    if not ok(b.volatility):
        return Reading("Too little price history to measure the risk")
    head = (f"In a bad year, one in ten, these shares could be worth {big(value * b.p10, currency)} or less. They are worth "
            f"{big(value, currency)} now")
    points = [f"The central estimate in 12 months is {big(value * b.p50, currency)}, and a good year could reach "
              f"{big(value * b.p90, currency)}.",
              f"Held for the last {'three years' if len(b.path) > 700 else f'{len(b.path) / 252:.1f} years'}, this mix would have "
              f"returned {pct(b.path.iloc[-1] / 100 - 1, 0, True)}, with a worst fall of {pct(-b.worst_fall, 0)} in "
              f"{b.worst_date:%B %Y}."]
    if ok(b.beta):
        points.append(f"When the {index} moves 1%, it moves about {b.beta:.1f}%.")
    if ok(b.spread_benefit) and b.spread_benefit > 0.03:
        points.append(f"Because the shares do not move in step, the mix swings {pct(b.spread_benefit, 0)} less than they do apart.")
    return Reading(head, points, "warn" if b.volatility > 0.28 else "neutral")


# ══════════════════════════════════════════════════════════════════════════
#  Markets and groups
# ══════════════════════════════════════════════════════════════════════════
def market_reading(summary: pd.DataFrame) -> Reading:
    """Compare the three indices on valuation and breadth."""
    if summary.empty:
        return Reading("Waiting for company data")
    s = summary.copy()
    cheap, dear = s["upside"].astype(float).idxmax(), s["upside"].astype(float).idxmin()
    name = s["label"]
    head = (f"The typical {name[cheap]} company is the closest to a bargain ({pct(s.at[cheap, 'upside'], 0, True)} to fair "
            f"value); the typical {name[dear]} company is the dearest ({pct(s.at[dear, 'upside'], 0, True)})")
    points = []
    for i in s.index:
        need, expect = s.at[i, "implied"], s.at[i, "growth"]
        if ok(need, expect) and need > expect + 0.03:
            points.append(f"{name[i]}: prices need {pct(need, 0)} yearly profit growth, against {pct(expect, 0)} expected.")
    up = {i: s.at[i, "uptrend"] for i in s.index}
    best = max(up, key=up.get)
    points.append(f"Breadth: {join([f'{pct(up[i], 0)} of {name[i]} companies' for i in s.index])} are in an uptrend"
                  + (f", strongest in the {name[best]}." if max(up.values()) - min(up.values()) > 0.05 else "."))
    return Reading(head, points)


def sector_table(table: pd.DataFrame) -> pd.DataFrame:
    g = table.groupby("sector")
    out = pd.DataFrame({
        "companies": g.size(), "market_cap": g["market_cap"].sum(), "upside": g["upside"].median(),
        "pe_fwd": g["pe_fwd"].median(), "growth": g["expected_growth"].median(),
        "implied": g["implied_growth"].median(), "quality": g["quality"].median(),
        "div_yield": g["div_yield"].median(), "momentum": g["momentum"].median(),
        "ret_1m": g["ret_1m"].median(), "ret_6m": g["ret_6m"].median(), "ret_1y": g["ret_1y"].median(),
        "cheap": g["verdict"].apply(lambda s: s.isin(["Undervalued", "Slightly undervalued"]).mean()),
        "uptrend": g["trend"].apply(lambda s: s.isin(["Uptrend", "Strong uptrend"]).mean())})
    return out[out["companies"] >= 3].sort_values("upside", ascending=False)


def sector_reading(sectors: pd.DataFrame) -> Reading:
    if len(sectors) < 3:
        return Reading("Too few companies to compare sectors")
    s = sectors.dropna(subset=["upside"])
    top, low = s.index[0], s.index[-1]
    head = (f"{top} looks cheapest (typical gap {pct(s['upside'].iloc[0], 0, True)}) and {low} dearest "
            f"({pct(s['upside'].iloc[-1], 0, True)})")
    points = []
    both = s[(s["upside"] > 0.1) & (s["uptrend"] > 0.5)]
    if len(both):
        points.append(f"Cheap and already rising: {join(list(both.index[:3]))}.")
    falling = s[(s["upside"] > 0.1) & (s["uptrend"] < 0.35)]
    if len(falling):
        points.append(f"Cheap but still falling: {join(list(falling.index[:3]))}. Patience matters more here.")
    hot = s[(s["upside"] < -0.1) & (s["uptrend"] > 0.5)]
    if len(hot):
        points.append(f"Dear and popular: {join(list(hot.index[:3]))}. Any disappointment would hurt most here.")
    return Reading(head, points)


def _growth_gaps(table: pd.DataFrame) -> pd.DataFrame:
    d = table.dropna(subset=["implied_growth", "expected_growth"]).copy()
    d["stretch"] = (d["implied_growth"] - d["expected_growth"]).astype(float)
    return d


def growth_outliers(table: pd.DataFrame, count: int = 4) -> list[str]:
    """Large companies at both ends of the growth map, worth naming."""
    d = _growth_gaps(table)
    d = d[d["implied_growth"].between(-0.15, 0.35)]
    if d.empty:
        return []
    big_ones = d.nlargest(min(60, len(d)), "cap_usd")
    return [*big_ones.nlargest(count, "stretch").index, *big_ones.nsmallest(count, "stretch").index]


def growth_map_reading(table: pd.DataFrame) -> Reading:
    d = _growth_gaps(table)
    if len(d) < 10:
        return Reading("Too few companies to compare")
    over = float((d["stretch"] > 0.02).mean())
    under = d[d["stretch"] < -0.02]
    head = (f"{pct(over, 0)} of prices need clearly more growth than the model expects" if over > 0.5 else
            f"Only {pct(over, 0)} of prices need clearly more growth than the model expects")
    points = [f"The typical price needs {pct(d['implied_growth'].median())} a year for ten years, against "
              f"{pct(d['expected_growth'].median())} expected."]
    if len(under):
        names = under.nlargest(min(len(under), 40), "cap_usd").nsmallest(3, "stretch")["name"]
        points.append(f"{plural(len(under), 'company', 'companies')} {'asks' if len(under) == 1 else 'ask'} for clearly less. Among the largest: {join(list(names))}.")
    points.append("A price can ask for more than expected for good reasons, such as a product the accounts do not show yet. "
                  "It leaves less room for error either way.")
    return Reading(head, points, "warn" if over > 0.6 else "neutral")


def bond_reading(premiums: dict[str, float]) -> Reading:
    """Forward earnings yield minus the ten-year government bond yield, per index."""
    if not premiums:
        return Reading("Waiting for rates")
    best, worst = max(premiums, key=premiums.get), min(premiums, key=premiums.get)
    head = (f"{best} companies earn {premiums[best] * 100:.1f} points more than a government bond pays" if premiums[best] > 0.005 else
            "Shares earn no more than government bonds")
    points = []
    if best != worst:
        gap = premiums[worst]
        points.append(f"The typical {worst} company earns {abs(gap) * 100:.1f} points {'more' if gap > 0 else 'less'} than its bond."
                      + (" Its price depends on growth to make up the difference." if gap < 0.015 else ""))
    points.append("Bond interest is fixed, while company profit should grow. The smaller the difference, the more growth "
                  "shareholders are counting on.")
    return Reading(head, points, "good" if premiums[worst] > 0.03 else "warn" if premiums[worst] < 0.005 else "neutral")


def when(date: pd.Timestamp, today: pd.Timestamp) -> str:
    """"Today", "Tomorrow" or "Thu 18 Dec"."""
    days = (pd.Timestamp(date).normalize() - today.normalize()).days
    if days in (0, 1):
        return ("Today", "Tomorrow")[days]
    date = pd.Timestamp(date)
    return f"{date:%a} {date.day} {date:%b}" + (f" {date.year}" if date.year != today.year else "")


def soon(date: pd.Timestamp, today: pd.Timestamp) -> str:
    """``when`` for the middle of a sentence."""
    text = when(date, today)
    return text.lower() if text in ("Today", "Tomorrow") else text


def results_reading(results: pd.DataFrame) -> Reading:
    """Which of the coming results matter, and what forecasts did before them."""
    largest = results.nlargest(min(3, len(results)), "cap_usd")
    busiest = results["date"].value_counts()
    head = f"{plural(len(results), 'company reports', 'companies report')}, led by {join(list(largest['name']))}"
    points = []
    if len(busiest) > 3:
        top = busiest.index[0]
        points.append(f"The busiest day is {top:%A} {top.day} {top:%B}, with {busiest.iloc[0]}.")
    moves = results["eps_revision"].dropna().astype(float)
    if len(moves) >= 5:
        points.append(f"Analysts raised their forecasts for {(moves > 0.01).sum()} of them in the last three months and cut them for "
                      f"{(moves < -0.01).sum()}.")
        cut = results[(results["eps_revision"] < -0.05) & (results["verdict"].isin(["Overvalued", "Slightly overvalued"]))]
        if len(cut):
            names = cut.nlargest(min(3, len(cut)), "cap_usd")["name"]
            points.append(f"Most exposed to a disappointment, dear and with falling forecasts: {join(list(names))}.")
    return Reading(head, points)


def method_note(key: str) -> str:
    return {
        "dcf": "Adds up future operating profit, less what must be reinvested to grow, in today's money.",
        "fcf": "The same, starting from the free cash flow the company really produced, minus pay in shares.",
        "excess": "Book value plus the profit earned above what shareholders need. The standard method for banks.",
        "ddm": "The value of the future dividends in today's money.",
        "pe": "What investors pay today for earnings of companies with similar growth, quality and size.",
        "ev_ebitda": "The same idea using operating cash profit and including debt.",
        "ev_sales": "The same idea using sales. Useful when profit is unusually low or high.",
        "pb": "What investors pay for the capital of financial companies with similar returns.",
        "p_ffo": "What investors pay for the rental cash flow of similar property companies.",
        "history": "What investors usually paid for this same company.",
    }.get(key, METHOD_LABELS.get(key, key))
