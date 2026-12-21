"""What a company has published: quarter by quarter, year by year, and what its share did that day."""

from __future__ import annotations

from datetime import datetime, time as clock, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ..i18n import T, plain
from . import world as w
from .fmt import month_of, pct, price
from .fundamentals import BALANCE_SHEET_KINDS, Fundamentals, ok
from .readings import Reading

MONEY = ("revenue", "gross_profit", "operating_income", "net_income", "eps", "fcf")
NAMES = {"revenue": T("Sales", "Ventas"), "gross_profit": T("Gross profit", "Beneficio bruto"), "operating_income": T("Operating profit", "Beneficio operativo"),
         "operating_margin": T("Operating margin", "Margen operativo"), "net_income": T("Net profit", "Beneficio neto"), "net_margin": T("Net margin", "Margen neto"),
         "eps": T("Profit per share", "Beneficio por acción"), "fcf": T("Free cash flow", "Caja libre")}
NEW_YORK, MADRID = ZoneInfo("America/New_York"), ZoneInfo("Europe/Madrid")


def periods(f: Fundamentals, yearly: bool = False) -> pd.DataFrame:
    """One row per quarter or year, oldest first: money, margins, and ``*_yoy`` against the same period a year earlier."""
    source = f.annual if yearly else f.quarterly
    if source is None or not len(source) or "revenue" not in source:
        return pd.DataFrame()
    d = pd.DataFrame(index=source.index)
    for column in ("revenue", "gross_profit", "operating_income", "net_income", "fcf"):
        d[column] = source[column] if column in source else np.nan
    if f.kind in BALANCE_SHEET_KINDS:
        d["gross_profit"] = d["operating_income"] = d["fcf"] = np.nan
    shares = source["shares"] if "shares" in source and not f.capital_mismatch else np.nan
    d["eps"] = d["net_income"] / shares
    d = d[d[["revenue", "net_income"]].notna().any(axis=1)]
    sales = d["revenue"].where(d["revenue"] > 0)
    d["operating_margin"], d["net_margin"] = d["operating_income"] / sales, d["net_income"] / sales
    for column in MONEY:
        d[f"{column}_yoy"] = [_growth(d[column], when) for when in d.index]
    return d


def _year_before(d: pd.DataFrame | pd.Series, when: pd.Timestamp):
    found = [i for i in d.index if abs((when - i).days - 365) <= 20]
    return found[0] if found else None


def _growth(s: pd.Series, when: pd.Timestamp) -> float:
    before = _year_before(s, when)
    if before is None or not ok(s[when], s[before]) or s[before] <= 0:
        return float("nan")                                          # a percentage of a loss says nothing
    return float(s[when] / s[before] - 1)


def published(f: Fundamentals, filings: list[dict], close: pd.Series, reported: dict[str, int] | None = None) -> pd.DataFrame:
    """The last results days, newest first: ``quarter, estimate, actual, surprise, move`` by the day the share could react.

    *reported*: end of the quarter → moment it was published, when it did not come with the accounts.
    *filings*: those of the US regulator, which go further back.
    """
    close = close.dropna()
    moves, rows = close.pct_change(), {}
    home = NEW_YORK if "." not in f.ticker else MADRID
    for s in f.surprises:
        at = s.get("reported") or (reported or {}).get(s["quarter"])
        day = None
        if at:
            local = datetime.fromtimestamp(at, timezone.utc).astimezone(home)
            midnight = datetime.fromtimestamp(at, timezone.utc).time() == clock(0)          # only the day is known
            if midnight:
                local = datetime.fromtimestamp(at, timezone.utc)
            day = w.reaction_day({"date": local.date().isoformat(), "after_close": not midnight and local.hour >= 16}, close.index)
        for x in filings:                                            # the regulator's clock is the better one
            if "results published" in x["what"] and 0 < (pd.Timestamp(x["date"]) - pd.Timestamp(s["quarter"])).days < 95:
                day = w.reaction_day(x, close.index) or day
        rows[s["quarter"]] = {"day": day, **{k: s[k] for k in ("quarter", "estimate", "actual", "surprise")}}
    known = {r["day"] for r in rows.values() if r["day"] is not None}
    for day in w.results_moves(filings, close).index:
        if not any(abs((day - k).days) <= 5 for k in known):
            rows[f"day {day.date()}"] = {"day": day, "quarter": "", "estimate": np.nan, "actual": np.nan, "surprise": np.nan}
    d = pd.DataFrame(list(rows.values()), columns=["day", "quarter", "estimate", "actual", "surprise"])
    d["move"] = [float(moves.get(x, np.nan)) if x is not None and pd.notna(x) else np.nan for x in d["day"]]
    order = [x if x is not None and pd.notna(x) else pd.Timestamp(q or "1970-01-01") + pd.Timedelta(days=30) for x, q in zip(d["day"], d["quarter"])]
    return d.iloc[np.argsort(np.array(order, dtype="datetime64[ns]"), kind="stable")[::-1]].head(8).reset_index(drop=True) if len(d) else d


def newer_than_accounts(f: Fundamentals, quarters: pd.DataFrame) -> dict:
    """A quarter whose profit per share is known before its full accounts have arrived."""
    last = f.surprises[-1] if f.surprises else {}
    if not last.get("quarter") or not ok(last.get("actual")):
        return {}
    return last if not len(quarters) or (pd.Timestamp(last["quarter"]) - quarters.index[-1]).days > 45 else {}


# ══════════════════════════════════════════════════════════════════════════
#  In words
# ══════════════════════════════════════════════════════════════════════════
def _way(x: float, up: tuple[str, str], down: tuple[str, str], flat: tuple[str, str]) -> T:
    """“Sales grew 4.2%”, in both languages."""
    if abs(x) < 0.005:
        return T(*flat)
    word = up if x > 0 else down
    return T(f"{word[0]} {pct(abs(x))}", f"{word[1]} un {pct(abs(x))}")


def latest(f: Fundamentals, d: pd.DataFrame, days: pd.DataFrame, yearly: bool = False) -> Reading | None:
    """The last period published, against the same one a year earlier."""
    if not len(d):
        return None
    when, r = d.index[-1], d.iloc[-1]
    period = T(f"{'the year' if yearly else 'the quarter'} to {plain(month_of(when))}", f"{'el año' if yearly else 'el trimestre'} hasta {month_of(when).es}")
    sales, net, lost = r["revenue_yoy"], r["net_income_yoy"], r["net_income"] < 0
    before = _year_before(d, when)
    was_lost = before is not None and d["net_income"][before] < 0
    tone = "neutral"
    if lost:
        head, tone = T("It lost money", "Perdió dinero"), "bad"
    elif was_lost:
        head, tone = T("Back in profit", "Vuelve a ganar dinero"), "good"
    elif ok(sales, net):
        if sales > 0.005 and net > 0.005:
            head, tone = T("Sales and profit grow", "Crecen las ventas y el beneficio"), "good"
        elif sales < -0.005 and net < -0.005:
            head, tone = T("Sales and profit fall", "Caen las ventas y el beneficio"), "bad"
        elif net < -0.005:
            head, tone = T("Profit falls even though sales do not", "Gana menos aunque no vende menos"), "warn"
        elif net > 0.005:
            head, tone = T("It earns more without selling more", "Gana más sin vender más"), "good"
        else:
            head = T("Profit barely changes", "El beneficio apenas cambia")
    elif ok(net):
        head, tone = (T("Profit grows", "Crece el beneficio"), "good") if net > 0.005 else (T("Profit falls", "Cae el beneficio"), "bad") if net < -0.005 else (T("Profit barely changes", "El beneficio apenas cambia"), "neutral")
    elif ok(sales):
        head, tone = (T("Sales grow", "Crecen las ventas"), "good") if sales > 0.005 else (T("Sales fall", "Caen las ventas"), "bad") if sales < -0.005 else (T("Sales barely change", "Las ventas apenas cambian"), "neutral")
    else:
        head = T(f"Figures for {plain(period)}", f"Cifras: {period.es}")
    points = []
    if ok(sales) or ok(net):
        bits = [_way(sales, ("sales grew", "las ventas crecieron"), ("sales fell", "las ventas cayeron"), ("sales did not change", "las ventas no cambiaron"))] if ok(sales) else []
        if ok(net) and not lost:
            bits.append(_way(net, ("net profit grew", "el beneficio neto creció"), ("net profit fell", "el beneficio neto cayó"), ("net profit did not change", "el beneficio neto no cambió")))
        points.append(T(f"In {plain(period)}, " + " and ".join(plain(b) for b in bits) + " against a year earlier.", f"En {period.es}, " + " y ".join(b.es for b in bits) + " frente a un año antes."))
    margin = "operating_margin" if ok(r["operating_margin"]) else "net_margin"
    if ok(r[margin]) and abs(r[margin]) < 1.5:
        name = T("operating profit", "beneficio operativo") if margin == "operating_margin" else T("net profit", "beneficio neto")
        kept, then = r[margin] * 100, d[margin][before] * 100 if before is not None and ok(d[margin][before]) else None
        more = "" if then is None else ", the same as a year earlier" if abs(kept - then) < 0.3 else f", {'up' if kept > then else 'down'} from {then:.1f} a year earlier"
        mas = "" if then is None else ", lo mismo que un año antes" if abs(kept - then) < 0.3 else f", {'más' if kept > then else 'menos'} que los {then:.1f} de un año antes"
        points.append(T(f"Of every 100 it sold, {kept:.1f} were {plain(name)}{more}.", f"De cada 100 que vendió, {kept:.1f} fueron {name.es}{mas}."))
    row = days[days["quarter"].ne("")].head(1) if len(days) else days
    said = [x for x in (_surprise(row.iloc[0], f.currency), _reaction(row.iloc[0])) if x] if len(row) else []
    if said and newer_than_accounts(f, periods(f)):
        end = month_of(pd.Timestamp(row["quarter"].iloc[0]))
        points.append(T(f"Since then it has published the quarter to {plain(end)}, whose full accounts are not available yet. " + " ".join(plain(x) for x in said),
                        f"Después ha publicado el trimestre hasta {end.es}, cuyas cuentas completas aún no están disponibles. " + " ".join(x.es for x in said)))
    elif said and not yearly and abs((pd.Timestamp(row["quarter"].iloc[0]) - when).days) < 45:
        points += said
    return Reading(head, points, tone)


def _surprise(r: pd.Series, currency: str) -> T | None:
    if not ok(r["actual"], r["estimate"]):
        return None
    actual, expected = price(r["actual"], currency, 2), price(r["estimate"], currency, 2)
    x = r["surprise"] if ok(r["surprise"]) else r["actual"] / r["estimate"] - 1 if r["estimate"] > 0 else float("nan")
    if not ok(x) or abs(x) < 0.005:
        return T(f"Profit per share was {actual}, as analysts expected.", f"El beneficio por acción fue de {actual}, lo que esperaban los analistas.")
    return T(f"Profit per share was {actual}, {pct(abs(x))} {'more' if x > 0 else 'less'} than analysts expected ({expected}).",
             f"El beneficio por acción fue de {actual}, un {pct(abs(x))} {'más' if x > 0 else 'menos'} de lo que esperaban los analistas ({expected}).")


def _reaction(r: pd.Series) -> T | None:
    if r["day"] is None or pd.isna(r["day"]) or not ok(r["move"]):
        return None
    day = pd.Timestamp(r["day"])
    on = T(f"{day.day} {day:%b}", f"{day.day} de {month_of(day).es.split(' de ')[0]}")
    if abs(r["move"]) < 0.003:
        return T(f"The share barely moved on {on}.", f"La acción apenas se movió el {on.es}.")
    return T(f"The share {'rose' if r['move'] > 0 else 'fell'} {pct(abs(r['move']))} on {on}, its first day of trading with the results out.",
             f"La acción {'subió' if r['move'] > 0 else 'bajó'} un {pct(abs(r['move']))} el {on.es}, su primera sesión con los resultados ya publicados.")


def reactions(days: pd.DataFrame) -> Reading | None:
    """What results days usually do to the share."""
    moves = days["move"].dropna() if len(days) else pd.Series(dtype=float)
    if len(moves) < 2:
        return None
    usual, ups = float(moves.abs().mean()), int((moves > 0).sum())
    head = T(f"Results days move it {pct(usual)} on average", f"Sus resultados la mueven un {pct(usual)} de media")
    points = [T(f"It rose on {ups} of the last {len(moves)} and fell on {len(moves) - ups}.", f"Subió en {ups} de los {len(moves)} últimos y bajó en {len(moves) - ups}.")]
    both = days[["surprise", "move"]].dropna()
    beat = both[both["surprise"] > 0.005]
    if len(beat) >= 2 and (beat["move"] < 0).any():
        n = int((beat["move"] < 0).sum())
        points.append(T(f"Beating forecasts was not enough {'once' if n == 1 else f'{n} times'}: the share fell anyway. What counts is also what the company says about the months ahead.",
                        f"Superar lo previsto no bastó {'una vez' if n == 1 else f'{n} veces'}: la acción bajó igual. También cuenta lo que la empresa dice de los meses siguientes."))
    return Reading(head, points, "neutral")


def ahead(f: Fundamentals, days: pd.DataFrame, today: pd.Timestamp) -> tuple[pd.Timestamp | None, Reading | None]:
    """The next results: when, and what is expected."""
    at = pd.to_datetime(f.events.get("next_earnings") or None, errors="coerce")
    if pd.isna(at) or at < today:
        return None, None
    left = (at.normalize() - today.normalize()).days
    head = T("They come out today" if left == 0 else "They come out tomorrow" if left == 1 else f"They come out in {left} days", "Salen hoy" if left == 0 else "Salen mañana" if left == 1 else f"Salen en {left} días")
    points = [T("The date is an estimate from past years; the company has not confirmed it.", "La fecha es una estimación por otros años; la empresa no la ha confirmado.") if f.events.get("earnings_estimated")
              else T("The company has confirmed the date.", "La empresa ha confirmado la fecha.")]
    growth, rev = f.e("eps_q0_growth"), f.e("eps_q0_rev90")
    if ok(growth) and abs(growth) < 5:
        points.append(T("Analysts expect the same profit per share as a year earlier." if abs(growth) < 0.005 else f"Analysts expect {pct(abs(growth))} {'more' if growth > 0 else 'less'} profit per share than a year earlier.",
                        "Los analistas esperan el mismo beneficio por acción que un año antes." if abs(growth) < 0.005 else f"Los analistas esperan un {pct(abs(growth))} {'más' if growth > 0 else 'menos'} de beneficio por acción que un año antes."))
    if ok(rev) and 0.01 < abs(rev) < 3:
        points.append(T(f"They have {'raised' if rev > 0 else 'cut'} that forecast {pct(abs(rev))} in three months.", f"Han {'subido' if rev > 0 else 'recortado'} esa previsión un {pct(abs(rev))} en tres meses."))
    return at, Reading(head, points, "neutral")


__all__ = ["periods", "published", "newer_than_accounts", "latest", "reactions", "ahead", "NAMES"]
