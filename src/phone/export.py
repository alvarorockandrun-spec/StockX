"""Everything the phone page shows, as plain data.

The phone has no Python: the computer (or a free server, see ``cloud/``) runs the
same analysis as the app and writes four files.

* ``core``        figures of every company, rankings, falls, world events
* ``text-en/es``  the written analysis of each company, one file per language
* ``charts``      prices, yearly and quarterly accounts for the drawings
* ``markets``     indices, raw materials, currencies, crypto, bonds, ETFs and futures, with their history

Texts that exist in both languages travel as ``[english, spanish]``.  Nothing here
reads the user's portfolio or watchlist, so the result can be published.
"""

from __future__ import annotations

import json
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from ..config import ROOT_DIR
from ..i18n import both, plain, polish, spanish
from ..research import falls, futures, interest, rankings, record, results
from ..research import market_list as ml
from ..research import readings as rd
from ..research import world as w
from ..research import world_readings as wr
from ..research.exposure import CHIP_INDUSTRIES, FACTORS, factor_state
from ..research.fundamentals import BALANCE_SHEET_KINDS, ok
from ..research.http import SourceError
from ..research.ideas import SHORTLISTS, shortlist_reading
from ..research.markets import from_cnbc, rows_for
from ..research.realtime import PROXIES, extended, late_by
from ..research.service import MARKET_SYMBOLS, index_summary, primary_listings
from ..research.valuation import VERDICTS
from ..research.why import explain
from . import names as cnbc

log = logging.getLogger("ibex.phone")

FORMAT = 1                                     # raised when the page can no longer read older data
SCOPES = {"all": "", "ibex": "in_ibex", "sp": "in_sp500", "ndx": "in_ndx"}
MARKETS = ("^IBEX", "^STOXX50E", "^GSPC", "^NDX", "^N225", "^VIX", "^TNX", "EURUSD=X", "BZ=F", "GC=F")
TRENDS = ("Strong uptrend", "Uptrend", "Sideways", "Downtrend", "Strong downtrend", "Not enough history")
SCORES = ("value", "quality", "growth", "health", "momentum", "overall")
PERIODS = ("day", "week", "month", "high")
WITH = ("", "By itself", "With the market", "With its industry")
LISTED = 25                                    # companies kept per ranking and market


# ══════════════════════════════════════════════════════════════════════════
#  Small helpers
# ══════════════════════════════════════════════════════════════════════════
def num(x, digits: int = 4):
    """A number with few significant digits; None when it is missing."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x):
        return None
    if x == 0:
        return 0
    x = round(x, digits - 1 - math.floor(math.log10(abs(x))))
    return int(x) if x == int(x) and abs(x) < 1e15 else x


def day(x) -> str:
    """"2026-12-17", or "" when there is no date."""
    at = pd.to_datetime(x or None, errors="coerce")
    return "" if pd.isna(at) else at.date().isoformat()


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=plain)


def reading(r: rd.Reading | None) -> dict | None:
    return None if r is None else {"h": both(r.headline), "p": [both(p) for p in r.points], "t": plain(r.tone)}


def headlines(items: list[dict], count: int = 2) -> list[list]:
    return [[plain(n["title"]), plain(n["link"]), plain(n["source"]).split(" - ")[0], int(n.get("time") or 0)] for n in items[:count]]


# ══════════════════════════════════════════════════════════════════════════
#  Figures of every company
# ══════════════════════════════════════════════════════════════════════════
def _companies(svc, table: pd.DataFrame, context: dict[str, pd.Series], effects: pd.DataFrame, today: pd.Timestamp) -> list[dict]:
    sectors = list(dict.fromkeys(table["sector"]))
    out = []
    for t, r in table.iterrows():
        close = svc.prices.series(t)
        before = {k: close.loc[:d] for k, d in (("w", today - pd.Timedelta(days=7)), ("m", today - pd.DateOffset(months=1)))}
        row = {
            "t": t, "n": plain(r["name"]), "s": sectors.index(r["sector"]), "i": both(r["industry"]),
            "x": int(r["in_ibex"]) + 2 * int(r["in_sp500"]) + 4 * int(r["in_ndx"]), "cur": plain(r["currency"]), "kind": plain(r["kind"]),
            "p": num(r["price"], 6), "c": num(r["change"], 3), "cap": num(r["cap_usd"], 4),
            "fv": num(r["fair_value"], 6), "lo": num(r["low"], 6), "hi": num(r["high"], 6), "sp": num(r["spread"], 4), "bb": num(r["buy_below"], 6),
            "cf": plain(r["confidence"])[:1], "y": [num(r[k], 6) for k in ("low_12m", "target_12m", "high_12m")], "pu": num(r["prob_up"], 2),
            "at": num(r["analyst_target"], 6), "an": num(r["analysts"], 3),
            "tr": TRENDS.index(r["trend"]) if r["trend"] in TRENDS else len(TRENDS) - 1, "sc": [num(r.get(k), 2) for k in SCORES],
            "dy": num(r["div_yield"], 3), "pe": num(r["pe_fwd"], 3), "rc": num(r["return_on_capital"], 3), "eg": num(r["expected_growth"], 3),
            "nd": num(r["net_debt_ebitda"], 2), "rv": num(r["eps_revision"], 2), "vol": num(r["volatility"], 2),
            "ret": [num(r[f"ret_{k}"], 3) for k in ("1m", "6m", "1y", "3y", "5y")],
            "ne": day(r["next_earnings"]), "xd": day(r["ex_dividend"]), "why": both(r["reason"]),
            "wk": num(before["w"].iloc[-1], 6) if len(before["w"]) else None, "mo": num(before["m"].iloc[-1], 6) if len(before["m"]) else None,
            "yh": num(close.iloc[-252:].max(), 6) if len(close) else None,
            "cx": "".join(str(WITH.index(plain(context[k].get(t, "")))) for k in PERIODS),
        }
        if t in effects.index:
            row["fx"] = [num(effects.at[t, k], 2) if abs(effects.at[t, f"{k}_t"] or 0) >= 2.5 else None for k in FACTORS if k in effects]
        out.append({k: v for k, v in row.items() if v not in (None, "", [])})
    return out, [both(s) for s in sectors]


# ══════════════════════════════════════════════════════════════════════════
#  Lists
# ══════════════════════════════════════════════════════════════════════════
def _pool(table: pd.DataFrame, scope: str) -> pd.DataFrame:
    return table[table[SCOPES[scope]].astype(bool)] if SCOPES[scope] else table


def _rankings(table: pd.DataFrame) -> list[dict]:
    out = []
    for key, ranking in rankings.RANKINGS.items():
        lists, why, notes = {}, {}, {}
        for scope in SCOPES:
            pool = primary_listings(_pool(table, scope))
            found = rankings.ranked(pool, ranking)
            lists[scope] = [[t, num(r["points"], 3)] for t, r in found.head(LISTED).iterrows()]
            why |= {t: both(r["because"]) for t, r in found.head(LISTED).iterrows()}
            notes[scope] = reading(rankings.ranking_reading(found, ranking, len(pool)))
        out.append({"k": key, "title": both(ranking.title), "time": both(ranking.time), "rule": both(ranking.rule), "lists": lists, "why": why, "note": notes})
    return out


def _shortlists(table: pd.DataFrame) -> list[dict]:
    out = []
    for key, s in SHORTLISTS.items():
        found = s.pick(table)
        out.append({"k": key, "title": both(s.title), "rule": both(s.rule), "caution": both(s.caution), "list": list(found.index[:60]),
                    "note": {scope: reading(shortlist_reading(s.pick(_pool(table, scope)), len(_pool(table, scope)))) for scope in SCOPES}})
    return out


def _falls(svc, table: pd.DataFrame, contexts: dict[str, pd.DataFrame], indices: dict) -> tuple[dict, dict[str, pd.DataFrame]]:
    v, out, first = falls.load(), {}, {}
    for period in PERIODS:
        good, rest = falls.fallen(contexts[period], period)
        first[period] = good.head(8)
        out[period] = {
            "good": [[t, *falls.tests_passed(svc.company(t), r, table)] for t, r in good.iterrows()],
            "rest": [[t, both(falls.reason(svc.company(t), r, table))] for t, r in rest.head(40).iterrows()],
            "more": max(len(rest) - 40, 0),
            "line": both(falls.summary_line(period, "", len(good), len(rest)))}
    facts = {"past": both(falls.past_line(v)), "proof": reading(falls.evidence_reading(v)),
             "index": {name: reading(falls.index_reading(name, indices[name], v["indices"][name])) for name in falls.INDEX
                       if name in indices and name in v["indices"]}} if v else {}
    return {"lists": out, **facts}, first


def _movers(contexts: dict[str, pd.DataFrame], indices: dict) -> dict:
    scopes = {"all": "All", "ibex": "IBEX 35", "sp": "S&P 500", "ndx": "Nasdaq-100"}
    out = {}
    for period in PERIODS[:3]:
        d = contexts[period]
        out[period] = {scope: reading(falls.board_reading(part, period, name, indices)) for scope, name in scopes.items() if len(part := _pool(d, scope)) >= 6}
    return out


def _causes(svc, contexts: dict[str, pd.DataFrame], fallen: dict[str, pd.DataFrame]) -> dict:
    """Headlines of the day that did most of each large move: period → ticker → [day, move, english, spanish]."""
    asked: dict[tuple, tuple] = {}
    for period in PERIODS:
        d = contexts[period]
        wanted: set[str] = set(fallen[period].index)
        if period != "high":
            for scope, count in (("all", 10), ("ibex", 5), ("sp", 0), ("ndx", 5)):
                part = _pool(d, scope)
                wanted |= set(part.nlargest(count, "move").index) | set(part.nsmallest(count, "move").index)
        for t in wanted:
            move = float(d.at[t, "move"])
            big = (svc.quote_day(t), move) if period == "day" else falls.big_day(svc.prices.series(t), period, move < 0)
            if big:
                asked[period, t] = big
    out: dict[str, dict] = {p: {} for p in PERIODS}
    moves = [(contexts[p].at[t, "name"], at.date(), move, t.endswith(".MC")) for (p, t), (at, move) in asked.items()]
    english, local = svc.world.headlines_for(moves), svc.world.headlines_for(moves, spanish=True)
    for (key, (at, move)), en, es in zip(asked.items(), english, local):
        out[key[0]][key[1]] = [day(at), num(move, 3), headlines(en), headlines(es)]
    return out


# ══════════════════════════════════════════════════════════════════════════
#  The wider world
# ══════════════════════════════════════════════════════════════════════════
def _world(svc, table: pd.DataFrame, effects: pd.DataFrame, sectors: pd.DataFrame, today: pd.Timestamp) -> dict:
    ahead = svc.world.events(today.date(), (today + pd.Timedelta(days=200)).date())
    ahead = ahead[ahead["actual"] == ""]
    past = svc.world.events((today - pd.Timedelta(days=7)).date(), today.date())
    past = past[past["actual"] != ""].iloc[::-1]
    kinds = {}
    for key in dict.fromkeys([*ahead["key"], *past["key"]]):
        up, down, measured = wr.event_effect({"key": key}, sectors)
        kinds[key] = {"title": both(w.BY_KEY[key].title), "what": both(w.BY_KEY[key].what), "w": w.BY_KEY[key].weight, "up": both(up), "down": both(down),
                      "seen": both(measured), "rate": w.BY_KEY[key].channel is w.DECISION}
        if key == "fed":
            kinds[key]["more"] = both(wr.fed_day_text(svc.prices.series("^GSPC"), svc.world.get("fed_dates", [])))
    themes = []
    for theme in w.THEMES:
        level = factor_state(svc.prices.closes, theme.factor) if theme.factor else None
        item = {"k": theme.key, "title": both(theme.title), "note": reading(wr.theme_reading(theme, level, sectors)),
                "en": headlines(svc.world.theme_news(theme.key), w.PER_THEME), "es": headlines(svc.world.theme_news(theme.key, True), w.PER_THEME)}
        if theme.factor and theme.key != "trade":
            gain, lose = wr.linked_companies(effects, table, theme.factor, 6, CHIP_INDUSTRIES if theme.factor == "chips" else ())
            item |= {"with": both(FACTORS[theme.factor].rise), "gain": [[t, num(x, 2)] for t, x in gain.items()], "lose": [[t, num(x, 2)] for t, x in lose.items()]}
        themes.append(item)
    days = {}
    for symbol in ("^IBEX", "^GSPC", "^NDX"):
        close = svc.prices.series(symbol)
        big = [(d.date(), float(x)) for d, x in w.big_days(close, 6).items()] if len(close) else []
        english, local = svc.world.market_headlines(symbol, big), svc.world.market_headlines(symbol, big, spanish=True)
        days[symbol] = [[d.isoformat(), num(x, 3), headlines(en), headlines(es)] for (d, x), en, es in zip(big, english, local)]
    return {
        "kinds": kinds, "themes": themes, "days": days,
        "ahead": [[day(e["day"]), plain(e["time"]), e["key"], both(wr.expectation(e))] for _, e in ahead.iterrows()],
        "past": [[day(e["day"]), e["key"], both(wr.outcome(e)), both(e["previous"])] for _, e in past.iterrows()],
        "top": {"en": headlines(svc.world.top_stories(count=10), 10), "es": headlines(svc.world.top_stories(True, 10), 10)},
        "factors": [both(f.rise) for f in FACTORS.values()], "fk": list(FACTORS)}


def _record(svc, today: pd.Timestamp) -> dict:
    v = record.load()
    try:
        signals = json.loads((ROOT_DIR / "data" / "signal_validation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        signals = None
    if v is None:
        return {}
    out = {"all": reading(record.overall_reading(v, signals)), "gap": reading(record.gap_reading(v)), "reach": reading(record.reach_reading(v)),
           "range": reading(record.range_reading(v)), "inputs": reading(record.inputs_reading(v)), "ranks": reading(record.rankings_reading(v)),
           "rows": [[both(name), both(period), num(top, 3), num(everyone, 3), num(ahead, 2), both(result)] for name, period, top, everyone, ahead, result in record.ranking_rows(v)],
           "fifths": [num(b["excess"], 3) for b in v["quintiles"]["upside"]], "limits": [both(x) for x in record.LIMITS]}
    if record.spain_rows(v):
        out |= {"spain": reading(record.spain_reading(v)), "spain_rows": [[both(a), num(b, 3)] for a, b in record.spain_rows(v)]}
    return out


# ══════════════════════════════════════════════════════════════════════════
#  The written analysis
# ══════════════════════════════════════════════════════════════════════════
def _analysis(svc, t: str, c, row: pd.Series, table: pd.DataFrame, effects: pd.DataFrame) -> dict:
    """All the sentences of one company, still in both languages."""
    case, y = rd.investment_case(c, row), explain(c, row, table)
    financial = c.f.kind in BALANCE_SHEET_KINDS
    notes = {}
    if not c.f.annual.empty:
        notes["growth"] = rd.growth_reading(c)
        notes["margin"] = rd.equity_return_reading(c) if financial else rd.margin_reading(c)
        if not financial and c.f.annual["fcf"].notna().sum() >= 2:
            notes["cash"] = rd.cash_reading(c)
        notes["debt"] = rd.balance_reading(c)
    if c.v.dividend is not None:
        notes["dividend"] = rd.dividend_reading(c)
    effect = effects.loc[t] if t in effects.index else None
    return {
        "lead": case.summary, "for": case.positives, "against": case.negatives, "watch": case.watch,
        "why": {"title": y.title, "note": y.reading, "bridge": [[label, num(push, 3)] for label, push, _ in y.bridge], "doubts": y.doubts,
                "checks": [[int(p), test, shown] for p, test, shown in y.checks], "closers": y.closers,
                "proof": [[e.label, e.here, e.yardstick, e.against, plain(e.side)[0]] for e in y.evidence]},
        "value": {"note": rd.valuation_reading(c), "methods": [[m.label, num(m.value, 6), num(m.weight, 2), rd.method_note(m.key)] for m in c.v.methods]}
        if c.v.available else None,
        "price": rd.price_reading(c, svc.prices.ohlcv(t)), "score": rd.score_reading(row), "notes": notes,
        "ahead": rd.forecast_reading(c) if c.forecast.available else None, "scenes": rd.scenario_reading(c),
        "steps": [[h.label, num(h.p10, 6), num(h.p50, 6), num(h.p90, 6), num(h.total_return, 3)] for h in c.forecast.horizons],
        "cases": [[s.name, num(s.price, 6), num(s.annual_return, 3), num(s.growth, 3), num(s.multiple, 3)] for s in c.forecast.scenarios],
        "trends": [[b.label, b.direction, b.good, b.detail] for b in c.business],
        "world": wr.exposure_reading(c.f.name, effect, row["beta"]) if effect is not None else None,
        "peers": [x for x in rd.peers_of(table, t, 6).index if x != t],
    }


def _say(x, language: str):
    """The same structure with every text in one language."""
    if isinstance(x, str):
        return polish(spanish(x)) if language == "es" else plain(x)
    if isinstance(x, rd.Reading):
        return {"h": _say(x.headline, language), "p": [_say(p, language) for p in x.points], "t": plain(x.tone)}
    if isinstance(x, dict):
        return {plain(k): _say(v, language) for k, v in x.items() if v is not None}
    if isinstance(x, (list, tuple)):
        return [_say(v, language) for v in x]
    return x


def _about(svc, t: str, c, language: str) -> dict:
    if language == "es":
        page = w._collected().get(c.f.name) or (svc.world.get(f"about-es:{c.f.name}", {}) or {})
        if page.get("text"):
            return {"text": plain(page["text"])}
    return {"text": w.shorten(plain(c.f.description), 700)} if c.f.description else {}


# ══════════════════════════════════════════════════════════════════════════
#  Drawings
# ══════════════════════════════════════════════════════════════════════════
SERIES = (("sales", "revenue"), ("gross", "gross_profit"), ("op", "operating_income"), ("profit", "net_income"), ("eps", "eps"), ("cash", "fcf"))


def _periods(f, yearly: bool, count: int) -> dict:
    """The last quarters or years published: the day each one ended and one list per figure."""
    d = results.periods(f, yearly).iloc[-count:]
    if not len(d):
        return {}
    return {"e": [day(when) for when in d.index]} | {name: [num(x, 4) for x in d[column]] for name, column in SERIES if d[column].notna().any()}


def _results(svc, t: str, c, today: pd.Timestamp) -> tuple[dict, dict]:
    """(figures, texts) of the “Results” part.  Only dates that are already here: nothing is asked for."""
    f, quarters, years = c.f, results.periods(c.f), results.periods(c.f, yearly=True)
    filings = svc.world.get(f"filings2:{int(c.listing.cik)}", []) if c.listing.cik else []
    days = results.published(f, filings or [], svc.prices.series(t))
    figures = {"cur": plain(f.currency), "q": _periods(f, False, 9), "y": _periods(f, True, 6),
               "d": [[day(r["day"]), r["quarter"], num(r["estimate"], 4), num(r["actual"], 4), num(r["surprise"], 3), num(r["move"], 3)] for _, r in days.iterrows()],
               "n": {k: num(f.e(name), 4) for k, name in (("eps", "eps_q0"), ("lo", "eps_q0_low"), ("hi", "eps_q0_high"), ("rev", "rev_q0"), ("grow", "rev_q0_growth")) if ok(f.e(name))}}
    yearly = not len(quarters) or len(years) and years.index[-1] > quarters.index[-1]
    texts = {"latest": results.latest(f, years if yearly else quarters, days, yearly), "ahead": results.ahead(f, days, today)[1], "moves": results.reactions(days)}
    return {k: v for k, v in figures.items() if v}, texts


def _long(svc, items: list[dict]) -> dict:
    """Monthly closes since Yahoo's history begins, for the assets CNBC does not draw: symbol → [first month, divisor, closes…].

    The phone draws the rest with CNBC's own history, which goes back to the start.
    """
    out = {}
    for s, close in svc.markets.spark([x["t"] for x in items if not x.get("cs")], "max", "1mo").items():
        if len(close) < 3:
            continue
        months = pd.to_datetime(close.index + 43200, unit="s").to_period("M")         # Yahoo starts a month at the exchange's midnight
        line = pd.Series(close.to_numpy(), index=months)
        line = line[~line.index.duplicated(keep="last")]
        line = line.reindex(pd.period_range(line.index[0], line.index[-1], freq="M"))
        out[s] = [str(line.index[0]), *_line(line)]
    return out


def _drawings(svc, tickers: list[str], today: pd.Timestamp) -> tuple[dict, dict]:
    """Weekly closes of five years, daily ones of six months, the yearly accounts and the results; and the sentences about these."""
    said = {}
    closes = svc.prices.closes
    daily = closes.iloc[-130:]
    weekly = closes.ffill(limit=5).resample("W-FRI").last().iloc[-262:]
    out = {"week": [d.date().isoformat() for d in weekly.index], "day": [d.date().isoformat() for d in daily.index], "of": {}}
    out["week"][-1] = out["day"][-1]                       # the running week ends at the last session
    for t in tickers:
        if t not in closes:
            continue
        item = {"w": _line(weekly[t]), "d": _line(daily[t])}
        c = svc.company(t)
        if c is not None and not c.f.annual.empty:
            a = c.f.annual.iloc[-8:]
            item["a"] = {"y": [d.year for d in a.index], "cur": plain(c.f.currency)}
            for name, column in (("sales", "revenue"), ("profit", "net_income"), ("cash", "fcf"), ("equity", "equity"), ("debt", "net_debt")):
                if column in a and a[column].notna().sum() >= 2 and not (column in ("fcf", "net_debt") and c.f.kind in BALANCE_SHEET_KINDS):
                    item["a"][name] = [num(x, 6) for x in a[column]]
        if c is not None:
            try:
                item["r"], said[t] = _results(svc, t, c, today)
            except (KeyError, ValueError, TypeError, IndexError) as exc:          # odd accounts of one company
                log.warning("No results for %s: %s", t, exc)
        out["of"][t] = item
    return out, said


def _line(values: pd.Series) -> list:
    """Prices as whole numbers: first the divisor, then one figure per date, None where it did not trade."""
    top = float(np.nanmax(values.to_numpy(dtype=float))) if values.notna().any() else 0.0
    if not top > 0:
        return []
    scale = 10 ** (4 - math.floor(math.log10(top)))        # five significant digits
    return [scale, *(None if x != x else round(x * scale) for x in values.to_numpy(dtype=float))]


# ══════════════════════════════════════════════════════════════════════════
#  Markets
# ══════════════════════════════════════════════════════════════════════════
BONDS = ("2Y", "5Y", "10Y", "30Y")
MEMBERS = 40                                   # companies shown of each index, the largest first
PARTS = 60                                     # companies from which the phone works out the level of an index


def _markets(svc) -> dict:
    """The catalogue of the Markets section with its last prices.  The phone keeps them moving by itself."""
    m = svc.markets
    if m.offline:
        return {"items": [], "members": {}, "parts": {}, "via": {}, "week": [], "day": []}
    items = [i for i in (*ml.INDICES, *ml.COMMODITIES, *ml.FX, *ml.CRYPTO, *ml.ETFS, *ml.FUTURES, *ml.INDEX_FUTURES, *ml.SHARE_FUTURES) if i.symbol in ml.ALL] + [b for b in ml.BONDS if b.symbol[2:] in BONDS]
    rows = {r["s"]: r for r in rows_for(m, [i.symbol for i in items])}
    of_shares = {i.symbol for i in ml.SHARE_FUTURES}                                # these are drawn with the chart of their share
    symbols = [i.symbol for i in items if i.symbol not in of_shares]
    moved, daily, weekly = m.returns(symbols), m.spark(symbols, "1y", "1d"), m.spark(symbols, "5y", "1wk")
    today = pd.Timestamp.now().normalize()
    days, weeks = pd.bdate_range(end=today, periods=130), pd.date_range(end=today, periods=262, freq="7D")

    def on(axis: pd.DatetimeIndex, closes: pd.Series | None, offset: float) -> list:
        if closes is None or len(closes) < 3:
            return []
        own = closes.set_axis(pd.to_datetime(closes.index + int(offset), unit="s").normalize())
        own = own[~own.index.duplicated(keep="last")].sort_index()
        return _line(own.reindex(own.index.union(axis)).ffill(limit=8).reindex(axis))

    out = {"week": [d.date().isoformat() for d in weeks], "day": [d.date().isoformat() for d in days], "items": [], "members": {}, "parts": {}}
    for i in items:
        r, q = rows.get(i.symbol), m.hub.raw.get(i.symbol) or {}
        if not r or not ok(r.get("p")):
            continue
        offset, back = (q.get("gmtOffSetMilliseconds") or 0) / 1000, moved.get(i.symbol) or {}
        item = {"t": i.symbol, "n": both(i.name), "k": i.kind, "g": both(i.group), "f": ml.flags_of(i), "cur": r["cur"], "d": r["d"], "at": r.get("t"), "lt": late_by(q), "cn": int(from_cnbc(i.symbol)),
                **{k: num(r.get(k), 7) for k in ("p", "b", "h", "l", "yh", "yl")}, "c": num((r["p"] - r["b"]) * 100 if i.kind == "bond" and r.get("b") else r.get("pc"), 4),
                "r": [num(back.get(k), 3) for k in ("w1", "m1", "m3", "m6", "ytd", "y1", "y3", "y5")], "D": on(days, daily.get(i.symbol), offset), "W": on(weeks, weekly.get(i.symbol), offset)}
        if name := i.symbol if i.symbol in cnbc.SAME or item["cn"] else cnbc.CNBC.get(i.symbol):
            item |= {"cs": name} | ({"dy1": 1} if i.symbol in cnbc.DAILY else {})
        if i.kind == "future":
            item |= _future(m, i.symbol, r, q)
        if i.about or len(plain(i.unit or "")) > 1:
            item["a"] = both(i.about or i.unit)
        out["items"].append(item)
    # Futures arrive 10 minutes late.  The phone moves them with a fund or a spot price that is live, as the app does.
    there = {x["t"]: x.get("cs") for x in out["items"]}
    out["via"] = {s: cnbc.CNBC.get(other, other) for s, other in PROXIES.items() if s in there and s not in m.hub.poor and not (s in futures.ALL and futures.ALL[s].of == other)}
    out["nofree"] = [[plain(name), place] for name, place in futures.NOT_FREE]
    out["mute"] = {c.of: [plain(c.venue), both(c.size)] for c in futures.ALL.values() if c.symbol not in there and c.group in (futures.SHARES_US, futures.SHARES_ES)}
    out["eurex"] = {t: [x["code"], x["size"], int(bool(x.get("cash")))] for t in svc.universe.tickers if (x := futures.at_eurex(t))}
    names = {}
    for index in (i.symbol for i in ml.INDICES):
        names[index] = m.members(index)[:MEMBERS]
        if (weights := m.hub.weights.get(index)) and index not in m.hub.poor and (parts := _parts(weights)):
            out["parts"][index] = parts
    quotes = {r["s"]: r for r in rows_for(m, list(dict.fromkeys(s for members in names.values() for s in members)))}
    for index, members in names.items():
        if members:
            out["members"][index] = [[s, quotes[s]["n"], num(quotes[s].get("p"), 6), num(quotes[s].get("pc"), 3), quotes[s]["cur"]] for s in members if s in quotes]
    return out


def _future(m, symbol: str, r: dict, q: dict) -> dict:
    """What only a future has.  ``gp`` is what it costs over its index or share, as a factor: with it the phone moves its price by what that one does."""
    c = futures.ALL.get(symbol)
    out = {"ex": r.get("ex") or "", "oi": q.get("openInterest")}
    if c:
        out |= {"of": c.of, "fk": "s" if c.group in (futures.SHARES_US, futures.SHARES_ES) else "i", "own": int(futures.ours(symbol)), "vn": plain(c.venue), "sz": both(c.size) if c.size else None}
        moved, spot = m.hub.recipe([symbol])["proxies"].get(symbol) or {}, m.hub.get(c.of) if c.of else {}
        now, at = extended(spot) if spot else (None, 0)
        if moved and moved["of"] == c.of:
            ratio = moved["base"][0] / moved["then"]
        elif now and abs((r.get("t") or 0) - at) < 1800:
            ratio = r["p"] / now
        else:                                          # one of the two is shut: their closes, of whichever day they share
            ratio = min((r["b"] / x for x in (spot.get("regularMarketPreviousClose"), spot.get("regularMarketPrice")) if x and r.get("b")), key=lambda x: abs(x - 1), default=0)
        if 0.95 < ratio < 1.05 and c.of not in futures.OWN_WAY and abs((r.get("t") or 0) - at) < 20 * 3600:             # else they are prices of different days
            out["gp"] = num(ratio, 6)
    return {k: v for k, v in out.items() if v}


def _strip(svc) -> list[dict]:
    """The markets at the top of the Today page.  Those the analysis does not follow come from the Markets section."""
    others = [s for s in MARKETS if not ok(svc.live(s)[0])]
    board = {}
    if others and not svc.markets.offline:
        try:
            board = {r["s"]: r for r in rows_for(svc.markets, others)}
        except (SourceError, OSError, KeyError, ValueError) as exc:
            log.warning("Markets strip: %s", exc)
    out = []
    for s in MARKETS:
        p, c = svc.live(s)
        if not ok(p) and s in board:
            p, c = board[s].get("p"), board[s].get("pc")
        if ok(p):
            name = MARKET_SYMBOLS.get(s) or (ml.find(s).name if ml.find(s) else s)
            out.append({"t": s, "n": both(name), "p": num(p, 7), "c": num(c, 3)})
    return out


def _rates(svc, today: pd.Timestamp) -> tuple[dict, dict]:
    """Interest rates: the main ones for the Today page, and everything for their tab in Markets."""
    try:
        b = interest.board(svc.raw, offline=svc.markets.offline, today=today.date())
    except Exception as exc:  # noqa: BLE001 - the page goes online also without rates
        log.warning("No interest rates: %s", exc)
        return {}, {}
    if not b.get("money") and not b.get("banks"):
        return {}, {}
    try:
        found = svc.world.events(today.date(), (today + pd.Timedelta(days=200)).date())
        meetings: dict[str, str] = {}
        for k, d in zip(found["key"], found["date"]):          # in order of date: the first is the next one
            meetings.setdefault(k, d)
    except Exception:  # noqa: BLE001 - the dates are an extra
        meetings = {}
    banks = []
    for r in b["banks"]:
        bank = interest.BANK[r["k"]]
        banks.append({"k": r["k"], "n": both(bank.name), "c": both(bank.country), "f": bank.flag, "g": both(bank.region), "r": num(r["r"], 4),
                      "lo": r.get("lo"), "hi": r.get("hi"), "s": r["since"], "w": r["was"], "nx": r.get("next"), "mt": meetings.get(bank.meeting) if bank.meeting else None,
                      "e": [[d, num(v, 4)] for d, v in r["ev"] if d >= "2005"]})
    info = {m.key: m for m in interest.MONEY}
    money = [{"k": m["k"], "n": both(info[m["k"]].name), "g": both(info[m["k"]].group), "a": both(info[m["k"]].about) if info[m["k"]].about else "",
              "v": num(m["v"], 4), "on": m["on"], "d": num(m["d"], 4), "m": num(m["m"], 4), "y": num(m["y"], 4), "p": m.get("p", 2)} for m in b["money"]]
    months = [[m, v, int(p)] for m, v, p in b["months"]]
    since = (today - pd.DateOffset(years=1)).date().isoformat()
    daily = [[d, v] for d, v in next((m["h"] for m in b["money"] if m["k"] == "eur12m"), []) if d >= since]
    main = [x for x in banks if x["k"] in interest.MAIN_BANKS]
    head = {"e12": next(([m["v"], m["d"], m["on"], m["p"]] for m in money if m["k"] == "eur12m"), None), "months": months[-13:], "days": b["days"],
            "mo": [r for r in daily if daily and r[0][:7] == daily[-1][0][:7]], "press": b.get("press"), "fixed": b.get("fixed"),      # this month's days, for the averages the phone keeps up to date itself
            "banks": [{k: v for k, v in x.items() if k != "e"} for x in main], "ex": list(interest.EXAMPLE)}
    first = (today - pd.DateOffset(months=12)).strftime("%Y-%m-01")
    by_day = [[r[0], *[num(v, 4) for v in r[1:1 + len(interest.EURIBOR)]]] for r in interest.euribor_by_day(b["money"], first)]      # every euribor of the last 13 months
    estr = [[r[0], num(r[1], 4)] for r in interest.estr_by_day(b["money"], first)]
    full = {"banks": banks, "money": money, "months": months, "daily": daily, "dd": by_day, "es": estr, "press": b.get("press"), "ecb": b["ecb"], "days": b["days"], "ex": list(interest.EXAMPLE),
            "note": reading(interest.euribor_reading(b)), "world": reading(interest.world_reading(b, today.date())), "src": both(interest.SOURCES)}
    return head, full


def _parts(weights: dict[str, float]) -> list[list]:
    """[ticker, weight in thousandths] of its largest companies, when these are most of the index; else nothing."""
    total, largest = sum(weights.values()), sorted(weights.items(), key=lambda x: -x[1])[:PARTS]
    return [[t, round(w / total * 1000, 1)] for t, w in largest] if total and sum(w for _, w in largest) / total >= 0.8 else []


# ══════════════════════════════════════════════════════════════════════════
#  All together
# ══════════════════════════════════════════════════════════════════════════
def collect(svc, extras: bool = False) -> dict[str, dict]:
    """File name → content.  Companies the user added are left out unless *extras*: they say something about the user."""
    table, today = svc.live_table(), pd.Timestamp.now().normalize()
    if not extras:
        table = table[(table["in_ibex"] | table["in_sp500"] | table["in_ndx"]).astype(bool)]
    effects, sector_effects = svc.exposures()
    m, indices = falls.moves(svc.prices.closes, table, today), falls.index_moves(svc.prices.closes, svc.live, today)
    contexts = {p: falls.add_context(m, table, indices, p) for p in PERIODS}
    companies, sectors = _companies(svc, table, {p: contexts[p]["with"] for p in PERIODS}, effects, today)
    fall_lists, first = _falls(svc, table, contexts, indices)
    summary = index_summary(table)
    core = {
        "format": FORMAT, "built": int(time.time()), "day": today.date().isoformat(), "last": {c: svc.quote_day(s).date().isoformat() for c, s in (("EUR", "^IBEX"), ("USD", "AAPL"))}, "verdicts": [both(v) for v in VERDICTS], "trends": [both(t) for t in TRENDS],
        "sectors": sectors, "with": [both(x) for x in WITH],
        "markets": _strip(svc),
        "index": [{"k": k, "n": plain(r["label"]), "cheap": num(r["cheap"], 3), "fair": num(r["fair"], 3), "dear": num(r["dear"], 3), "gap": num(r["upside"], 2),
                   "pe": num(r["pe_fwd"], 3), "dy": num(r["div_yield"], 2)} for k, r in summary.iterrows()],
        "market": reading(rd.market_reading(summary)), "sector": reading(rd.sector_reading(rd.sector_table(table))),
        "companies": companies, "rankings": _rankings(table), "lists": _shortlists(table), "falls": fall_lists, "movers": _movers(contexts, indices),
        "causes": _causes(svc, contexts, first), "world": _world(svc, table, effects, sector_effects, today), "record": _record(svc, today)}
    charts, results_said = _drawings(svc, [*table.index, *falls.INDEX.values()], today)
    files = {"core": core, "charts": charts, "markets": {}, "text-en": {}, "text-es": {}}
    try:
        files["markets"] = _markets(svc)
    except (SourceError, OSError, KeyError, ValueError) as exc:            # the analysis goes online also without this section
        log.warning("No markets section: %s", exc)
        files["markets"] = {"items": [], "members": {}, "parts": {}, "via": {}, "week": [], "day": []}
    core["ir"], files["markets"]["rates"] = _rates(svc, today)
    try:
        files["long"] = _long(svc, files["markets"]["items"])
    except (SourceError, OSError, KeyError, ValueError) as exc:
        log.warning("No long histories: %s", exc)
        files["long"] = {}
    for t, items in _company_news(svc, table).items():          # in small files by first letter: a phone loads only the one it needs
        files.setdefault(f"news-{news_shard(t)}", {})[t] = items
    for t, row in table.iterrows():
        c = svc.company(t)
        try:
            texts = _analysis(svc, t, c, row, table, effects) | {"res": results_said.get(t) or {}}
        except Exception as exc:  # noqa: BLE001 - one odd company must not stop the rest
            log.warning("No written analysis for %s: %s", t, exc)
            continue
        for language in ("en", "es"):
            files[f"text-{language}"][t] = _say(texts, language) | {"about": _about(svc, t, c, language)}
    return files


def news_shard(ticker: str) -> str:
    """The file a company's headlines go in: its first letter (the same rule as in app.js)."""
    first = (ticker[:1] or "_").upper()
    return first if first.isascii() and first.isalnum() else "_"


def _company_news(svc, table: pd.DataFrame) -> dict:
    """ticker → [english, spanish] headlines about the company.  The Spanish press also for the 80 largest foreign ones."""
    big = set(table[~table.index.str.endswith(".MC")]["cap_usd"].astype(float).nlargest(80).index) if "cap_usd" in table else set()

    def one(t: str) -> tuple[str, dict]:
        try:
            return t, svc.world.company_news(t, table.at[t, "name"], t.endswith(".MC"), t in big)
        except Exception as exc:  # noqa: BLE001 - one company without news must not stop the rest
            log.info("No news for %s: %s", t, exc)
            return t, {}
    with ThreadPoolExecutor(8) as pool:
        found = dict(pool.map(one, table.index))
    return {t: [headlines(n.get("en", []), 10), headlines(n.get("es", []), 10)] for t, n in found.items() if n.get("en") or n.get("es")}


def wait_for_world(svc, seconds: float = 180.0) -> None:
    """Dates and headlines, without which the page would be half empty."""
    end = time.time() + seconds
    while time.time() < end:
        try:
            svc.world.collect()
            return
        except Exception as exc:  # noqa: BLE001 - what did arrive is stored, the rest is asked again
            log.warning("World data incomplete: %s", exc)
            time.sleep(15)

