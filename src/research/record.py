"""What the tests of the model found, in words.  Figures come from the stored results.

``data/model_validation.json`` is written by ``scripts/validate_model.py``: the
same valuation code run on the accounts that were public on each past date.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import rankings, tested
from .fmt import number, pct, plural
from .readings import Reading

WEEKS_NEEDED = 8
AHEAD = {"fwd025": "3 months", "fwd": "1 year", "fwd3": "3 years", "fwd5": "5 years"}
LIMITS = [
    "The companies are today's index members. Those that failed or dropped out are missing, which flatters every result here.",
    "Past analyst forecasts are not available for free, so the test used growth from the accounts. The live model uses forecasts.",
    "Past values use the yearly accounts only. Today's also use the latest quarters, so the two can differ for the same company.",
    "Official Spanish accounts can be replayed only since 2021, for about 35 companies. That is too little to settle anything.",
    "The choices in the model were made knowing how 2011 to 2025 turned out. That always helps a test, and it still found little.",
    "Trading costs and taxes are left out.",
]


def load() -> dict | None:
    return tested.results()


def period(v: dict) -> str:
    first, last = v["dates"][0][:4], v["dates"][-1][:4]
    return (f"{number(v['observations'], 0)} valuations of {v['companies']} US companies on {len(v['dates'])} dates, {first} to {last}, "
            "each compared with the next 12 months.")


def _strength(t: float) -> str:
    return "Too weak to tell from chance" if abs(t) < 2 else "Stands out from chance"


def overall_reading(v: dict | None, signals: dict | None) -> Reading:
    """The verdict on the whole app, decided by the figures."""
    if not v and not signals:
        return Reading("The test results are missing")
    points, works = [], False
    if v:
        works = v["ic"]["upside"]["t"] >= 2
        points.append("Fair values: " + ("cheap shares did better by more than chance explains." if works else
                                         "use them to understand what a price assumes, not as a promise that it will rise."))
        points.append(f"Growth assumptions: close to what happened. They missed by {pct(v['inputs']['miss'], 0)} a year in the typical case, against "
                      f"{pct(v['inputs']['miss_if_past_repeats'], 0)} for assuming the past repeats.")
        if abs(v["range"]["inside"] - 0.80) < 0.06:
            points.append("Price ranges: these held up. Prices landed inside them about as often as stated.")
    if signals:
        behind = signals["mean_return"] < signals["mean_hold"]
        points.append("Trading signals: " + ("following them did far worse than holding the same shares." if behind else
                                             "following them did better than holding in the test."))
        works = works or not behind
    return Reading("Some parts of this app passed their tests" if works else "No part of this app has shown that it can pick winning shares",
                   points, "neutral" if works else "warn")


def gap_reading(v: dict) -> Reading:
    q = v["quintiles"]["upside"]
    cheap, dear, test = q[-1], q[0], v["ic"]["upside"]
    ahead = cheap["excess"] - dear["excess"]
    stepped = all(a["excess"] <= b["excess"] for a, b in zip(q, q[1:]))
    weak = abs(test["t"]) < 2
    closed = v["convergence"]["1y"]["per_year"]
    points = [f"The cheapest fifth did {pct(cheap['excess'], 1, True)} against the average company over 12 months, the dearest fifth {pct(dear['excess'], 1, True)}.",
              f"{pct(cheap['beat'], 0)} of the cheapest beat the average. A coin toss gives 50%."]
    if not stepped:
        points.append("The groups between them do not line up, which is a sign of luck rather than of a rule.")
    points.append(f"Gaps closed by only about {pct(closed)} of their size in a year. Cheap shares mostly stayed cheap.")
    head = ("Looking cheap was only a weak guide to the next year" if weak and ahead > 0 else
            "Looking cheap did not help over the next year" if ahead <= 0 else "Cheap shares did better over the next year")
    return Reading(head, points, "warn" if weak or ahead <= 0 else "good")


def reach_rows(v: dict) -> list[tuple[str, float, float]]:
    """(case, how often the price got to its fair value, how often any share would have gone as far)."""
    names = {("cheap", "fwd"): "Looked cheap, within a year", ("cheap", "fwd3"): "Looked cheap, within 3 years",
             ("dear", "fwd"): "Looked dear, within a year", ("dear", "fwd3"): "Looked dear, within 3 years"}
    return [(name, v["reach"][side][label]["reached"], v["reach"][side][label]["any_share"])
            for (side, label), name in names.items() if v["reach"].get(side, {}).get(label)]


def reach_reading(v: dict) -> Reading:
    cheap, dear = v["reach"]["cheap"]["fwd3"], v["reach"]["dear"]["fwd3"]
    extra = cheap["reached"] - cheap["any_share"]
    return Reading(f"{pct(cheap['reached'], 0)} of the shares that looked cheap reached their fair value within three years", [
        f"That sounds better than it is: {pct(cheap['any_share'], 0)} of all shares rose by as much at some point in the same three years."
        + (" The fair value added a little." if 0.01 < extra < 0.08 else " The fair value added nothing." if extra <= 0.01 else " The fair value helped."),
        f"Prices rarely came down to meet a lower value: {pct(dear['reached'], 0)} of the shares that looked dear did so. Looking dear is a poor reason to sell by itself.",
        "Reaching a price once is not the same as staying there."], "good" if extra >= 0.08 else "warn")


def inputs_rows(v: dict) -> list[tuple[str, float, float]]:
    """(past sales growth in words, growth the model assumed, growth that followed)"""
    return [(f"{pct(b['past'], 0, True)} a year until then", b["assumed"], b["real"]) for b in v["inputs"]["bands"]]


def inputs_reading(v: dict) -> Reading:
    bands = v["inputs"]["bands"]
    far = max(abs(b["assumed"] - b["real"]) for b in bands)
    fast = bands[-1]
    return Reading("The growth it assumes is close to the growth that followed" if far < 0.02 else "The growth it assumes was off for some companies", [
        f"Checked on {number(v['inputs']['n'], 0)} cases: sales growth assumed, against the five years that came next.",
        f"Fast growth fades. Companies whose sales had grown {pct(fast['past'], 0)} a year then grew {pct(fast['real'], 0)}, and the model assumed {pct(fast['assumed'], 0)}.",
        f"One company can still be far from the average: the typical miss was {pct(v['inputs']['miss'], 0)} a year."], "good" if far < 0.02 else "warn")


def market_frame(v: dict) -> pd.DataFrame:
    m = v["market"]
    d = pd.DataFrame({"day": pd.to_datetime(m["days"]), "gap": m["gap"], "year": m["year"]}).astype({"gap": float, "year": float})
    return d.dropna().reset_index(drop=True)


def market_reading(v: dict) -> Reading:
    d, link = market_frame(v), v["market"]["link_1y"]
    middle = d["gap"].median()
    cheap, dear = d[d["gap"] >= middle]["year"].mean(), d[d["gap"] < middle]["year"].mean()
    return Reading("The market has usually done better after looking cheap" if 0.2 < link < 0.6 else
                   "A cheap-looking market was a useful sign" if link >= 0.6 else "Whether the whole market looked cheap told little", [
        f"After the half of the dates when shares looked cheapest, the average company returned {pct(cheap, 0, True)} in a year. After the other half, {pct(dear, 0, True)}.",
        f"There are only {len(d)} dates and their years overlap, so this rests on about {max(len(d) // 2, 1)} separate years."], "neutral")


def spain_rows(v: dict) -> list[tuple[str, float]]:
    s = (v.get("spain") or {}).get("fwd")
    names = {"cheap": "Looked cheap", "fair": "Near fair value", "dear": "Looked dear"}
    return [(names[k], g["excess"]) for k, g in s["groups"].items()] if s else []


def spain_reading(v: dict) -> Reading:
    s, g = v["spain"], v["spain"]["fwd"]["groups"]
    first, last = s["dates"][0][:4], s["dates"][-1][:4]
    worked = g["cheap"]["excess"] > 0.02 > g["dear"]["excess"]
    return Reading("In Spain the fair value ranked shares well, over a short and favourable period" if worked else "In Spain the fair value did not rank shares well", [
        f"Cheap shares did {pct(g['cheap']['excess'], 0, True)} against the average over a year and dear ones {pct(g['dear']['excess'], 0, True)}.",
        f"This is {s['companies']} companies from {first} to {last}. Almost any measure of cheapness worked in those years, led by banks, so do not expect the same again.",
        f"Prices landed inside the 12-month range {pct(s['inside'], 0)} of the time, as they should."], "neutral")


def ranking_rows(v: dict) -> list[tuple[str, str, float, float, float, str]]:
    """(ranking with its time, period tested, best 20, all companies, dates ahead, result)"""
    rows = []
    for key, r in (v.get("rankings") or {}).items():
        ranking = rankings.RANKINGS.get(key)
        if ranking:
            rows.append((ranking.name, AHEAD[r["period"]], r["top"], r["all"], r["ahead"], _strength(r["t"])))
    return sorted(rows, key=lambda x: -x[4])


def rankings_reading(v: dict) -> Reading:
    rows = ranking_rows(v)
    best, worst = rows[0], rows[-1]
    clear = [r for r in rows if r[5] == _strength(9)]
    return Reading("No ranking beat the average company by more than chance explains" if not clear else f"{plural(len(clear), 'ranking')} stood out from chance", [
        f"\"{best[0]}\" did best: its first {rankings.TOP} were ahead on {pct(best[4], 0)} of the dates.",
        f"\"{worst[0]}\" did worst, ahead on {pct(worst[4], 0)}. Dividend and low-risk lists usually lag when markets rise strongly, as they did in most of these years.",
        "Use a ranking to choose what to read about next."], "warn" if not clear else "neutral")


def stance_rows(v: dict) -> list[tuple[str, int, float, float]]:
    return [(s["name"], s["n"], s["excess"], s["beat"]) for s in v["stances"] if s["name"] != "Not enough data"]


def stance_reading(v: dict) -> Reading:
    best = max(stance_rows(v), key=lambda r: r[2])
    strong = next((r for r in stance_rows(v) if r[0] == "Strong candidate"), None)
    points = [f"Shares marked \"{best[0]}\" did best, {pct(best[2], 0, True)} against the average. Part of that is an illusion: the troubled companies that "
              "failed are missing from the data."]
    if strong:
        points.insert(0, f"\"Strong candidate\" did {pct(strong[2], 1, True)} against the average and beat it {pct(strong[3], 0)} of the time.")
    return Reading("The labels describe a company today. They did not predict which share would win", points, "warn")


def years_reading(v: dict) -> Reading:
    by = pd.Series(v["ic"]["upside"]["by_date"]).astype(float)
    worst, best = by.idxmin(), by.idxmax()
    return Reading(f"It worked on {int((by > 0).sum())} of {len(by)} dates", [
        f"Best from {pd.Timestamp(best):%B %Y}, worst from {pd.Timestamp(worst):%B %Y}. Cheapness pays in some markets and costs in others, for years at a time.",
        "The scale runs from −1 to 1. At 1 the model would rank every share in the right order, at 0 it is guessing, below 0 it is backwards."])


def score_rows(v: dict) -> list[tuple[str, float, float, str]]:
    return [(x["label"], x["mean"], x["positive"], _strength(x["t"])) for x in v["ic"].values()]


def range_reading(v: dict) -> Reading:
    r, inside = v["range"], v["range"]["inside"]
    good = abs(inside - 0.80) < 0.06
    points = [f"The forecast says 8 in 10 prices should land inside the range. {pct(inside, 0)} did.",
              f"{pct(r['above'], 0)} ended above it and {pct(r['below'], 0)} below.",
              f"The centre of the range missed by {pct(r['median_miss'], 0)} in the typical case. Treat the range as the forecast, not the centre."]
    return Reading("The 12-month ranges are honest about their width" if good else
                   "The 12-month ranges are too wide" if inside > 0.8 else "The 12-month ranges are too narrow", points, "good" if good else "warn")


def chance_reading(v: dict) -> Reading:
    c = v["calibration"]
    said, was = np.average([p["stated"] for p in c], weights=[p["n"] for p in c]), np.average([p["actual"] for p in c], weights=[p["n"] for p in c])
    return Reading(f"It said {pct(said, 0)} on average and {pct(was, 0)} of prices rose", [
        "These were mostly good years for US shares, which the model does not assume will repeat.",
        "The line should rise with the dashes. Where it falls, the model's most hopeful cases did no better than its least hopeful ones, so the "
        "stated chance says little about which share to pick."], "warn")


def live_results(journal: pd.DataFrame, closes: pd.DataFrame, today: pd.Timestamp) -> pd.DataFrame:
    """Return since each recording at least eight weeks old, cheap against dear."""
    rows = []
    for day, g in journal.groupby("day"):
        if (today - day).days < WEEKS_NEEDED * 7:
            continue
        g = g[g["ticker"].isin(closes.columns)].set_index("ticker")
        past, now = closes[g.index].loc[:day].ffill(limit=5), closes[g.index].ffill(limit=5).iloc[-1]
        if past.empty:
            continue
        change = now / past.iloc[-1] - 1
        groups = {k: change[g.index[g["verdict"].isin(names)]].dropna() for k, names in
                  (("cheap", ("Undervalued", "Slightly undervalued")), ("dear", ("Overvalued", "Slightly overvalued")))}
        rows.append({"day": day, "all": float(change.mean()), **{k: float(x.mean()) if len(x) else np.nan for k, x in groups.items()},
                     "n_cheap": len(groups["cheap"]), "n_dear": len(groups["dear"])})
    return pd.DataFrame(rows)


def live_reading(journal: pd.DataFrame, results: pd.DataFrame, today: pd.Timestamp) -> Reading:
    if journal.empty:
        return Reading("The live record has not started yet", ["It starts with the first full set of valuations."])
    start, weeks = journal["day"].min(), journal["day"].nunique()
    stamp = f"{start.day} {start:%B %Y}"
    if results.empty:
        ready = start + pd.Timedelta(weeks=WEEKS_NEEDED)
        return Reading(f"Started on {stamp}, first comparison on {ready.day} {ready:%B %Y}", [
            f"{plural(weeks, 'weekly record')} so far. Each stores every price, fair value and verdict as they were that day and is never changed.",
            "Unlike the replay of the past, nobody can know how this one will turn out."])
    last = results.iloc[0]
    ahead = last["cheap"] - last["dear"]
    return Reading(f"Since {stamp}, shares marked cheap are {pct(abs(ahead), 1)} {'ahead of' if ahead > 0 else 'behind'} those marked dear", [
        f"{weeks} weekly records. Less than three years of them cannot prove much either way."], "neutral")
