"""Interest rates of the world: central banks, the euribor and the money markets.

Free, official sources only:

* BIS: the policy rate of about 40 central banks (a few days late)
* New York Fed, ECB and Bank of England: their own rates, the same day
* Bank of Finland: the daily euribor with its three decimals, a day after it is
  fixed (the free delay EMMI allows), since 2021
* Bank of Spain: the daily euribor before 2021 (two decimals), €STR, Spanish
  Treasury bills and the money markets of the dollar, the pound and the yen
* ECB: the official monthly average of the 12-month euribor, the figure Spanish
  mortgages follow

``collect`` downloads, ``build`` turns what was downloaded into the board the
pages show, and ``board`` keeps a copy so that a failed source shows the last
good figures instead of nothing.  On working days, while the euribor of the
day before has not arrived yet, ``board`` asks the Bank of Finland's small
latest-rates file again every hour.

The euribor of the same day is fixed at 11:00 but the free sources show it a
working day later.  Until then ``board`` looks for the 12-month one on a site
that publishes it that day (CC BY 4.0: name it and link it) and asks the news for
another outlet with the same figure.  Only when two agree does it count as one
more day; until then ``press`` gives it apart, as not confirmed.  The official
figure takes its place when it arrives, and ``fixed`` says so if it was another.
The other terms wait for the official one: nobody confirms them that day.
"""

from __future__ import annotations

import csv
import io
import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from dateutil.easter import easter

from ..i18n import T
from .fmt import day, month_of, number
from .http import SourceError, web_get
from .places import AFRICA, AMERICA, ASIA, EUROPE
from .readings import Reading
from .world import search_headlines

log = logging.getLogger("ibex.research.interest")

KEEP_HOURS = 6                         # the sources publish once a day
STORE_KEY = "interest:raw"
LATEST_KEY = "interest:euribor-latest"  # the small file asked for while the newest euribor is missing
ESTR_KEY = "interest:estr-latest"       # the same for the €STR
ESTR_URL = "https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2X2A25.WT"
ASK_AGAIN_MINUTES = 60
PRESS_KEY = "interest:euribor-pair"     # the 12-month euribor of today, before the official source has it
PRESS_NAME = "Euribor.com.es"
PRESS_URL = "https://www.euribor.com.es/dia/{day}/"
PRESS_JUMP = 0.30                       # further than this from the last official figure: a misprint
FI_HISTORY = "https://reports.suomenpankki.fi/WebForms/ReportViewerPage.aspx?report=/tilastot/markkina-_ja_hallinnolliset_korot/euribor_korot_xml_short_en&output=xml"
FI_LATEST = "https://www.suomenpankki.fi/api/interestrates/euribor"
FI_XML = {"1 month": "eur1m", "3 month": "eur3m", "6 month": "eur6m", "12 month": "eur12m"}
FI_JSON = {"euribor1kk": "eur1m", "euribor3kk": "eur3m", "euribor6kk": "eur6m", "euribor12kk": "eur12m"}


# ══════════════════════════════════════════════════════════════════════════
#  What is shown
# ══════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class Bank:
    code: str                          # the BIS area code
    name: str
    country: str
    flag: str
    region: str
    meeting: str = ""                  # its key in the world calendar


def _bank(code: str, en: str, es: str, country_en: str, country_es: str, flag: str, region: str, meeting: str = "") -> Bank:
    return Bank(code, T(en, es), T(country_en, country_es), flag, region, meeting)


BANKS = [
    _bank("XM", "European Central Bank", "Banco Central Europeo", "Euro area", "Zona euro", "eu", EUROPE, "ecb"),
    _bank("GB", "Bank of England", "Banco de Inglaterra", "United Kingdom", "Reino Unido", "gb", EUROPE, "boe"),
    _bank("CH", "Swiss National Bank", "Banco Nacional Suizo", "Switzerland", "Suiza", "ch", EUROPE),
    _bank("SE", "Riksbank", "Riksbank", "Sweden", "Suecia", "se", EUROPE),
    _bank("NO", "Norges Bank", "Norges Bank", "Norway", "Noruega", "no", EUROPE),
    _bank("DK", "Danmarks Nationalbank", "Danmarks Nationalbank", "Denmark", "Dinamarca", "dk", EUROPE),
    _bank("PL", "National Bank of Poland", "Banco Nacional de Polonia", "Poland", "Polonia", "pl", EUROPE),
    _bank("CZ", "Czech National Bank", "Banco Nacional Checo", "Czechia", "Chequia", "cz", EUROPE),
    _bank("HU", "Magyar Nemzeti Bank", "Banco Nacional de Hungría", "Hungary", "Hungría", "hu", EUROPE),
    _bank("RO", "National Bank of Romania", "Banco Nacional de Rumanía", "Romania", "Rumanía", "ro", EUROPE),
    _bank("IS", "Central Bank of Iceland", "Banco Central de Islandia", "Iceland", "Islandia", "", EUROPE),
    _bank("RS", "National Bank of Serbia", "Banco Nacional de Serbia", "Serbia", "Serbia", "", EUROPE),
    _bank("MK", "National Bank of North Macedonia", "Banco Nacional de Macedonia del Norte", "North Macedonia", "Macedonia del Norte", "", EUROPE),
    _bank("TR", "Central Bank of Türkiye", "Banco Central de Turquía", "Türkiye", "Turquía", "tr", EUROPE),
    _bank("RU", "Bank of Russia", "Banco de Rusia", "Russia", "Rusia", "", EUROPE),
    _bank("US", "Federal Reserve", "Reserva Federal", "United States", "Estados Unidos", "us", AMERICA, "fed"),
    _bank("CA", "Bank of Canada", "Banco de Canadá", "Canada", "Canadá", "ca", AMERICA),
    _bank("MX", "Bank of Mexico", "Banco de México", "Mexico", "México", "mx", AMERICA),
    _bank("BR", "Central Bank of Brazil", "Banco Central de Brasil", "Brazil", "Brasil", "br", AMERICA),
    _bank("CL", "Central Bank of Chile", "Banco Central de Chile", "Chile", "Chile", "cl", AMERICA),
    _bank("CO", "Bank of the Republic (Colombia)", "Banco de la República (Colombia)", "Colombia", "Colombia", "co", AMERICA),
    _bank("PE", "Central Reserve Bank of Peru", "Banco Central de Reserva del Perú", "Peru", "Perú", "pe", AMERICA),
    _bank("AR", "Central Bank of Argentina", "Banco Central de la República Argentina", "Argentina", "Argentina", "ar", AMERICA),
    _bank("JP", "Bank of Japan", "Banco de Japón", "Japan", "Japón", "jp", ASIA, "boj"),
    _bank("CN", "People's Bank of China", "Banco Popular de China", "China", "China", "cn", ASIA),
    _bank("IN", "Reserve Bank of India", "Banco de la Reserva de la India", "India", "India", "in", ASIA),
    _bank("KR", "Bank of Korea", "Banco de Corea", "South Korea", "Corea del Sur", "kr", ASIA),
    _bank("AU", "Reserve Bank of Australia", "Banco de la Reserva de Australia", "Australia", "Australia", "au", ASIA),
    _bank("NZ", "Reserve Bank of New Zealand", "Banco de la Reserva de Nueva Zelanda", "New Zealand", "Nueva Zelanda", "nz", ASIA),
    _bank("HK", "Hong Kong Monetary Authority", "Autoridad Monetaria de Hong Kong", "Hong Kong", "Hong Kong", "hk", ASIA),
    _bank("ID", "Bank Indonesia", "Bank Indonesia", "Indonesia", "Indonesia", "id", ASIA),
    _bank("MY", "Bank Negara Malaysia", "Bank Negara Malaysia", "Malaysia", "Malasia", "my", ASIA),
    _bank("TH", "Bank of Thailand", "Banco de Tailandia", "Thailand", "Tailandia", "th", ASIA),
    _bank("PH", "Bangko Sentral ng Pilipinas", "Banco Central de Filipinas", "Philippines", "Filipinas", "ph", ASIA),
    _bank("IL", "Bank of Israel", "Banco de Israel", "Israel", "Israel", "il", AFRICA),
    _bank("SA", "Saudi Central Bank", "Banco Central de Arabia Saudí", "Saudi Arabia", "Arabia Saudí", "sa", AFRICA),
    _bank("KW", "Central Bank of Kuwait", "Banco Central de Kuwait", "Kuwait", "Kuwait", "", AFRICA),
    _bank("MA", "Bank Al-Maghrib", "Bank Al-Maghrib", "Morocco", "Marruecos", "ma", AFRICA),
    _bank("ZA", "South African Reserve Bank", "Banco de la Reserva de Sudáfrica", "South Africa", "Sudáfrica", "za", AFRICA),
]
BANK = {b.code: b for b in BANKS}
MAIN_BANKS = ("XM", "US", "GB", "JP")

EURO, DOLLAR, POUND, YEN = T("Euro", "Euro"), T("Dollar", "Dólar"), T("Pound", "Libra"), T("Yen", "Yen")


@dataclass(frozen=True)
class Money:
    key: str
    name: str
    group: str
    source: str                        # where in what was downloaded
    about: str = ""


MONEY = [
    Money("eur1m", T("Euribor 1 month", "Euríbor a 1 mes"), EURO, "bde:D_DNBAC172"),
    Money("eur3m", T("Euribor 3 months", "Euríbor a 3 meses"), EURO, "bde:D_DNBAD172"),
    Money("eur6m", T("Euribor 6 months", "Euríbor a 6 meses"), EURO, "bde:D_DNBAE172"),
    Money("eur12m", T("Euribor 12 months", "Euríbor a 12 meses"), EURO, "bde:D_DNBAF172",
          T("The one most Spanish mortgages follow.", "El que siguen la mayoría de las hipotecas en España.")),
    Money("estr", T("€STR (one day)", "€STR (a un día)"), EURO, "ecb:estr",
          T("What banks pay to borrow euros for one day. It replaced the EONIA.", "Lo que pagan los bancos por pedir euros prestados un día. Sustituyó al EONIA.")),
    Money("bills", T("Spanish Treasury bills, 1 year", "Letras del Tesoro a 1 año"), EURO, "bde:D_DTES00U7",
          T("Yield in the secondary market.", "Rentabilidad en el mercado secundario.")),
    Money("sofr", T("SOFR (one day)", "SOFR (a un día)"), DOLLAR, "nyfed:sofr",
          T("What it costs to borrow dollars for one day against US Treasury bonds.", "Lo que cuesta pedir dólares un día dejando bonos del Tesoro de EE. UU. como garantía.")),
    Money("effr", T("Fed funds, effective", "Fondos federales, efectivo"), DOLLAR, "nyfed:effr",
          T("The rate the Fed steers with its target range.", "El tipo que la Fed guía con su rango objetivo.")),
    Money("usd3m", T("Dollar 3 months", "Dólar a 3 meses"), DOLLAR, "bde:D_DNBAD301"),
    Money("usd12m", T("Dollar 12 months", "Dólar a 12 meses"), DOLLAR, "bde:D_DNBAF301"),
    Money("sonia", T("SONIA (one day)", "SONIA (a un día)"), POUND, "boe:IUDSOIA"),
    Money("gbp3m", T("Pound 3 months", "Libra a 3 meses"), POUND, "bde:D_DNBAD304"),
    Money("gbp12m", T("Pound 12 months", "Libra a 12 meses"), POUND, "bde:D_DNBAF304"),
    Money("jpy1d", T("Yen one day", "Yen a un día"), YEN, "bde:D_DNBAA317"),
    Money("jpy3m", T("Yen 3 months", "Yen a 3 meses"), YEN, "bde:D_DNBAD317"),
    Money("jpy12m", T("Yen 12 months", "Yen a 12 meses"), YEN, "bde:D_DNBAF317"),
]
EURIBOR = ("eur1m", "eur3m", "eur6m", "eur12m")         # the terms shown; EMMI stopped the 2-week, 2-month and 9-month ones in December 2018
TERM_NAMES = {"eur1m": T("1 month", "1 mes"), "eur3m": T("3 months", "3 meses"), "eur6m": T("6 months", "6 meses"),
              "eur12m": T("12 months", "12 meses")}
BDE_CODES = tuple(m.source[4:] for m in MONEY if m.source.startswith("bde:"))
ECB_RATES = {"dfr": "FM/B.U2.EUR.4F.KR.DFR.LEV", "mro": "FM/B.U2.EUR.4F.KR.MRR_FR.LEV", "mlf": "FM/B.U2.EUR.4F.KR.MLFR.LEV"}
SOURCES = T("Central banks: BIS, New York Fed, ECB and Bank of England. Daily euribor: Bank of Finland (Bank of Spain before 2021). "
            "€STR and monthly euribor: ECB. Other money markets: Bank of Spain.",
            "Bancos centrales: BIS, Fed de Nueva York, BCE y Banco de Inglaterra. Euríbor diario: Banco de Finlandia (Banco de España antes de 2021). "
            "€STR y Euríbor mensual: BCE. Resto del mercado interbancario: Banco de España.")


# ══════════════════════════════════════════════════════════════════════════
#  Reading the sources
# ══════════════════════════════════════════════════════════════════════════
_MONTHS_ES = {m: i + 1 for i, m in enumerate(("ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC"))}
_MONTHS_EN = {m: i + 1 for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"))}


def _float(text: str) -> float | None:
    try:
        x = float(text)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def parse_sdmx(text: str) -> dict[str, list[list]]:
    """BIS or ECB CSV → area (or series key) → [[date, value], …] in order."""
    rows = csv.DictReader(io.StringIO(text))
    out: dict[str, list[list]] = {}
    for r in rows:
        v = _float(r.get("OBS_VALUE"))
        if v is not None and r.get("TIME_PERIOD"):
            out.setdefault(r.get("REF_AREA") or r.get("KEY") or "", []).append([r["TIME_PERIOD"], v])
    for points in out.values():
        points.sort(key=lambda p: p[0])
    return out


def parse_bde(text: str, codes=BDE_CODES, since: str = "1999-01-01") -> dict[str, list[list]]:
    """The Bank of Spain's daily file: a row of series codes, five rows about them, then one row per day."""
    rows = csv.reader(io.StringIO(text))
    head = next(rows)
    wanted = {i: c for i, c in enumerate(head) if c in codes}
    out: dict[str, list[list]] = {c: [] for c in wanted.values()}
    for row in rows:
        if not row or len(row[0].split()) != 3:
            continue
        d, m, y = row[0].split()
        if m not in _MONTHS_ES or not (d.isdigit() and y.isdigit()):
            continue
        when = f"{y}-{_MONTHS_ES[m]:02d}-{int(d):02d}"
        if when < since:
            continue
        for i, code in wanted.items():
            v = _float(row[i]) if i < len(row) else None
            if v is not None:
                out[code].append([when, v])
    return out


def parse_boe(text: str) -> dict[str, list[list]]:
    """Bank of England CSV: DATE, then one column per series ("02 Nov 2026")."""
    rows = csv.reader(io.StringIO(text))
    head = next(rows)
    out: dict[str, list[list]] = {c: [] for c in head[1:]}
    for row in rows:
        try:
            d, m, y = row[0].split()
            when = f"{y}-{_MONTHS_EN[m]:02d}-{int(d):02d}"
        except (ValueError, KeyError, IndexError):
            continue
        for code, cell in zip(head[1:], row[1:]):
            if (v := _float(cell)) is not None:
                out[code].append([when, v])
    return out


def parse_fi_xml(text: str) -> dict[str, list[list]]:
    """The Bank of Finland's euribor report: a <period> for each day, a <rate> for each term, three decimals."""
    out: dict[str, list[list]] = {}
    for when, body in re.findall(r'<period value="(\d{4}-\d\d-\d\d)">(.*?)</period>', text, flags=re.S):
        for name, cell in re.findall(r'<rate name="([^"(]+?)\s*\(act/360\)"><intr value="([^"]*)"', body):
            key, v = FI_XML.get(name.strip()), _float(cell)
            if key and v is not None:
                out.setdefault(key, []).append([when, v])
    for points in out.values():
        points.sort(key=lambda p: p[0])
    return out


def parse_fi_json(body: dict) -> dict[str, list[list]]:
    """The Bank of Finland's latest euribor: about the last month of each term."""
    out: dict[str, list[list]] = {}
    for name, key in FI_JSON.items():
        points = [[r["date"], v] for r in body.get(name) or [] if isinstance(r, dict) and r.get("date") and (v := _float(r.get("value"))) is not None]
        if points:
            out[key] = sorted(points)
    return out


def parse_nyfed(body: dict) -> list[dict]:
    """New York Fed reference rates, oldest first."""
    rows = [{"d": r["effectiveDate"], "v": r["percentRate"], "lo": r.get("targetRateFrom"), "hi": r.get("targetRateTo")}
            for r in body.get("refRates") or [] if r.get("effectiveDate") and r.get("percentRate") is not None]
    return sorted(rows, key=lambda r: r["d"])


def _get(url: str, **params) -> str:
    return web_get(url, params=params or None, timeout=40, attempts=2).text


def collect(today: date | None = None) -> dict:
    """Every source at once.  A part that fails is None; ``board`` keeps the last good copy of it."""
    today = today or date.today()
    recent = f"{today.year - 2}-01-01"
    boe_from = (today - timedelta(days=760)).strftime("%d/%b/%Y")
    jobs = {
        "bis_m": lambda: parse_sdmx(_get("https://stats.bis.org/api/v1/data/WS_CBPOL/M..", startPeriod="2000-01", format="csv", detail="dataonly")),
        "bis_d": lambda: parse_sdmx(_get("https://stats.bis.org/api/v1/data/WS_CBPOL/D..", startPeriod=recent, format="csv", detail="dataonly")),
        "bde": lambda: parse_bde(web_get("https://www.bde.es/webbe/es/estadisticas/compartido/datos/csv/ead002.csv", timeout=60, attempts=2).content.decode("latin-1")),
        "estr": lambda: next(iter(parse_sdmx(_get(ESTR_URL, startPeriod="2019-10-01",
                                                  format="csvdata", detail="dataonly")).values()), []),
        "fi": lambda: parse_fi_xml(web_get(FI_HISTORY, timeout=60, attempts=2).content.decode("utf-8-sig")),
        "months": lambda: next(iter(parse_sdmx(_get("https://data-api.ecb.europa.eu/service/data/FM/M.U2.EUR.RT.MM.EURIBOR1YD_.HSTA",
                                                    startPeriod="1999-01", format="csvdata", detail="dataonly")).values()), []),
        "effr": lambda: parse_nyfed(web_get("https://markets.newyorkfed.org/api/rates/unsecured/effr/last/420.json", timeout=40).json()),
        "sofr": lambda: parse_nyfed(web_get("https://markets.newyorkfed.org/api/rates/secured/sofr/last/420.json", timeout=40).json()),
        "boe": lambda: parse_boe(_get("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp", **{
            "csv.x": "yes", "Datefrom": boe_from, "Dateto": "now", "SeriesCodes": "IUDBEDR,IUDSOIA", "CSVF": "TN", "UsingCodes": "Y", "VPD": "Y", "VFD": "N"})),
        **{f"ecb_{k}": (lambda key=key: next(iter(parse_sdmx(_get(f"https://data-api.ecb.europa.eu/service/data/{key}", format="csvdata", detail="dataonly")).values()), []))
           for k, key in ECB_RATES.items()},
    }

    def run(name):
        try:
            got = jobs[name]()
            return name, got if got else None
        except (SourceError, ValueError, KeyError, StopIteration, UnicodeDecodeError) as exc:
            log.warning("Interest rates: %s failed (%s)", name, exc)
            return name, None
    with ThreadPoolExecutor(6) as pool:
        return dict(pool.map(run, jobs))


def board(store, *, max_age_hours: float = KEEP_HOURS, today: date | None = None, offline: bool = False) -> dict:
    """The rates, downloaded at most every few hours and kept between sessions."""
    item = store.get(STORE_KEY) if store else None
    raw, at = (item[0], item[1]) if item else ({}, 0.0)
    if not offline and (time.time() - at > max_age_hours * 3600 or not {"fi", "estr"} <= raw.keys()):     # a copy from before these sources were read
        fresh = collect(today)
        if any(v is not None for v in fresh.values()):
            raw = {k: v if v is not None else raw.get(k) for k, v in fresh.items()}
            at = time.time()
            if store:
                store.put(STORE_KEY, raw)
    item = store.get(LATEST_KEY) if store else None
    latest, asked = (item[0], item[1]) if item else ({}, 0.0)
    if not offline and time.time() - asked > ASK_AGAIN_MINUTES * 60 and behind(raw | {"fi_new": latest}):
        latest = latest_euribor() or latest
        if store:
            store.put(LATEST_KEY, latest)              # also when it failed: the next try is in an hour
    item = store.get(ESTR_KEY) if store else None
    days, asked = (item[0], item[1]) if item else ([], 0.0)
    if not offline and time.time() - asked > ASK_AGAIN_MINUTES * 60 and estr_behind(joined_estr(raw.get("estr"), days)):
        days = latest_estr() or days
        if store:
            store.put(ESTR_KEY, days)
    raw = raw | {"estr": joined_estr(raw.get("estr"), days)}
    item = store.get(PRESS_KEY) if store else None
    quote, asked = (item[0], item[1]) if item else ({}, 0.0)
    raw |= {"fi_new": latest}
    known, now = (euribor_days(raw).get("eur12m") or ([], 2))[0], _madrid()
    if not offline and known and press_due(quote, known[-1][0], now, (time.time() - asked) / 60):
        quote = press_look(quote, known, now)
        if store:
            store.put(PRESS_KEY, quote)
    press = press_state(quote, known)
    out = build(raw | {"press": {"eur12m": [press["on"], press["v"]]} if press and press["by"] else {}}, today or date.today(), at)
    return out | {"press": press, "fixed": press_fixed(quote, known)}


def parse_press(html: str) -> list | None:
    """[day, value] from the heading "Euríbor 21 de diciembre de 2026: 3,368%"."""
    found = re.search(r"<title>\s*Eur[ií]bor (\d{1,2}) de ([a-z]+) de (\d{4}):\s*(-?\d{1,2},\d{3})\s*%", html, re.I)
    month = _MONTHS_ES.get(found[2][:3].upper()) if found else None
    return [f"{found[3]}-{month:02d}-{int(found[1]):02d}", float(found[4].replace(",", "."))] if month else None


def press_euribor(day_: date) -> float | None:
    """That day's figure, or None while the page still shows an earlier day (it sends the reader to the last one it has)."""
    try:
        got = parse_press(web_get(PRESS_URL.format(day=day_.isoformat()), timeout=15, attempts=1).text)
    except SourceError as exc:
        log.warning("Interest rates: today's euribor failed (%s)", exc)
        return None
    return got[1] if got and got[0] == day_.isoformat() else None


def confirmed_by(value: float, on: str, known: list[list]) -> str:
    """Another outlet with an article of that day about the euribor that gives this same figure; "" when there is none.

    An article also mentions the days before, so a figure equal to a recent one only counts in the headline itself.
    """
    text, start = f"{value:.3f}".replace(".", ","), date.fromisoformat(on)
    try:
        found = search_headlines(f'euríbor "{text}%"', start, start + timedelta(days=1), spanish=True)
    except SourceError as exc:
        log.warning("Interest rates: today's euribor could not be compared (%s)", exc)
        return ""
    recent = any(abs(v - value) < 5e-4 for _, v in known[-25:])
    for r in found:
        title, source = r["title"].lower().replace("í", "i"), r["source"]
        same_day = datetime.fromtimestamp(r["time"], timezone.utc).astimezone(_madrid().tzinfo).date() == start
        if source and PRESS_NAME.lower() not in source.lower() and "euribor" in title and same_day and (text in title or not recent):
            return source
    return ""


def _press_time(now: datetime) -> bool:
    return now.weekday() < 5 and now.hour >= 11


def press_due(quote: dict, official: str, now: datetime, minutes: float) -> bool:
    """Whether to look: for today's figure from 11:00 on working days, then for a second outlet until there is one."""
    today, have = now.date().isoformat(), quote.get("on", "")
    if _press_time(now) and max(have, official) < today:
        return minutes > (3 if now.hour < 13 else 30)
    return have > official and not quote.get("by") and minutes > (10 if have == today else 60)


def press_look(quote: dict, known: list[list], now: datetime) -> dict:
    """The newest figure, read again while nobody confirms it: the site may have put a misprint right."""
    day_ = now.date() if _press_time(now) else date.fromisoformat(quote["on"])
    value = press_euribor(day_)
    new = {"on": day_.isoformat(), "v": value} if value is not None else {k: quote[k] for k in ("on", "v")} if quote else {}
    if not new or quote.get("by") and (quote["on"], quote["v"]) == (new["on"], new["v"]):
        return quote
    return new | {"by": confirmed_by(new["v"], new["on"], known)}


def press_state(quote: dict, known: list[list]) -> dict | None:
    """The figure while the official one is not out, with the outlet that confirms it; None when it is not believable."""
    if not quote or not known or quote["on"] <= known[-1][0] or abs(quote["v"] - known[-1][1]) > PRESS_JUMP:
        return None
    return quote | {"d": round(quote["v"] - known[-1][1], 4), "from": known[-1][0], "src": PRESS_NAME, "url": PRESS_URL.format(day=quote["on"]),
                    "due": official_day(quote["on"]).isoformat()}


def press_fixed(quote: dict, known: list[list]) -> dict | None:
    """What to correct: the figure given that day was not the official one."""
    official = next((v for d, v in reversed(known) if quote and d == quote["on"]), None)
    return {"on": quote["on"], "was": quote["v"], "v": official} if official is not None and abs(official - quote["v"]) > 5e-4 else None


def official_day(on: str) -> date:
    """When the official euribor of a day may be shown: the next working day of the euro's payment system."""
    d = date.fromisoformat(on) + timedelta(days=1)
    sunday = easter(d.year)
    shut = {sunday - timedelta(days=2), sunday + timedelta(days=1)}
    while d.weekday() >= 5 or d in shut or (d.month, d.day) in {(1, 1), (5, 1), (12, 25), (12, 26)}:
        d += timedelta(days=1)
    return d


def latest_euribor() -> dict[str, list[list]]:
    try:
        return parse_fi_json(web_get(FI_LATEST, timeout=30).json())
    except (SourceError, ValueError, KeyError, TypeError) as exc:
        log.warning("Interest rates: latest euribor failed (%s)", exc)
        return {}


def latest_estr() -> list[list]:
    try:
        return next(iter(parse_sdmx(_get(ESTR_URL, lastNObservations=10, format="csvdata", detail="dataonly")).values()), [])
    except (SourceError, ValueError, KeyError) as exc:
        log.warning("Interest rates: latest €STR failed (%s)", exc)
        return []


def joined_estr(known: list[list] | None, newer: list[list] | None) -> list[list]:
    """The whole series with the newest days added; the ECB's last word on a day counts, whichever copy is fresher on the rest."""
    known = known or []
    last = known[-1][0] if known else ""
    return known + [p for p in newer or [] if p[0] > last]


def estr_behind(points: list[list], now: datetime | None = None) -> bool:
    """True when a newer €STR should be out: the ECB publishes each working day, at 8:00, the rate of the working day before."""
    now = now or _madrid()
    if now.weekday() >= 5:
        return False
    d = now.date() - timedelta(days=1 if (now.hour, now.minute) >= (8, 5) else 2)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return not points or points[-1][0] < d.isoformat()


def _madrid() -> datetime:
    try:
        return datetime.now(ZoneInfo("Europe/Madrid"))
    except Exception:  # noqa: BLE001 - no time zone data: Madrid is about an hour ahead of UTC
        return datetime.now(timezone.utc) + timedelta(hours=1)


def expected_day(now: datetime | None = None) -> str | None:
    """The newest euribor day the free sources should show by now; None at weekends, when the Bank of Finland does not update.

    Each day's euribor is fixed at 11:00 in Brussels and may be shown free a day later; the Bank of Finland has it by about 10:00 Madrid time.
    """
    now = now or _madrid()
    if now.weekday() >= 5:
        return None
    d = now.date() - timedelta(days=1 if now.hour >= 10 else 2)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


def behind(raw: dict, now: datetime | None = None) -> bool:
    """True when the newest daily 12-month euribor is older than it should be."""
    want = expected_day(now)
    have = (euribor_days(raw).get("eur12m") or ([], 2))[0]
    return bool(want) and (not have or have[-1][0] < want)


# ══════════════════════════════════════════════════════════════════════════
#  From the sources to the board
# ══════════════════════════════════════════════════════════════════════════
def changes(points: list[list]) -> list[list]:
    """Only the days the rate moved (and the first one)."""
    out: list[list] = []
    for d, v in points:
        if not out or abs(v - out[-1][1]) > 1e-9:
            out.append([d, round(v, 4)])
    return out


def _joined(monthly: list[list], daily: list[list], newer: list[list] | None = None) -> list[list]:
    """Months before the daily figures start, then the days; a same-day source replaces the end."""
    start = daily[0][0][:7] if daily else "9999"
    points = [p for p in monthly if p[0] < start] + list(daily)
    if newer:
        points = [p for p in points if p[0] < newer[0][0]] + list(newer)
    return points


def _ago(points: list[list], when: str) -> list | None:
    """The last point on or before a day."""
    found = None
    for p in points:
        if p[0] > when:
            break
        found = p
    return found


def _shift(iso: str, days: int) -> str:
    return (date.fromisoformat(iso[:10]) - timedelta(days=days)).isoformat()


def _banks(raw: dict, today: date) -> list[dict]:
    monthly, daily = raw.get("bis_m") or {}, raw.get("bis_d") or {}
    now, out = today.isoformat(), []
    for b in BANKS:
        newer = None
        if b.code == "US" and raw.get("effr"):
            newer = [[r["d"], (r["lo"] + r["hi"]) / 2] for r in raw["effr"] if r.get("lo") is not None and r.get("hi") is not None]
        if b.code == "GB" and (raw.get("boe") or {}).get("IUDBEDR"):
            newer = raw["boe"]["IUDBEDR"]
        points = _joined(monthly.get(b.code, []), daily.get(b.code, []), newer)
        if b.code == "XM" and raw.get("ecb_dfr"):
            points = raw["ecb_dfr"]                    # the ECB lists each change on the day it applies, even ahead
        if not points:
            continue
        past = [p for p in points if p[0][:10] <= now]
        last_day = (past or points)[-1][0]
        if last_day[:7] < _shift(now, 400)[:7]:        # no longer published (it joined the euro, for instance)
            continue
        events = changes(past)
        coming = [p for p in changes(points) if p[0][:10] > now]
        row = {"k": b.code, "r": events[-1][1], "since": events[-1][0], "was": events[-2][1] if len(events) > 1 else None,
               "on": last_day if b.code != "XM" else now, "ev": [e for e in events if e[0] >= "2000"], "next": coming[0] if coming else None}
        if b.code == "US" and raw.get("effr"):
            last = raw["effr"][-1]
            row |= {"lo": last.get("lo"), "hi": last.get("hi")}
        out.append(row)
    return out


def euribor_days(raw: dict) -> dict[str, tuple[list[list], int]]:
    """Each euribor term day by day, with its decimals: the Bank of Finland's three where it has them, the Bank of Spain's two before.

    If the Bank of Finland's figures stop more than three days before the Bank of Spain's, the Bank of Spain's are used alone.
    """
    finland: dict[str, dict[str, float]] = {}
    for part in (raw.get("fi") or {}, raw.get("fi_new") or {}):
        for key, points in part.items():
            finland.setdefault(key, {}).update({d: v for d, v in points})
    out = {}
    for m in MONEY:
        if m.key not in EURIBOR:
            continue
        spain = (raw.get("bde") or {}).get(m.source[4:]) or []
        three = sorted([d, v] for d, v in (finland.get(m.key) or {}).items())
        if three and (new := (raw.get("press") or {}).get(m.key)):                # today's, not official yet
            three.append(new)
        if three and (not spain or three[-1][0] >= _shift(spain[-1][0], 3)):
            out[m.key] = ([p for p in spain if p[0] < three[0][0]] + three, 3)
        elif spain:
            out[m.key] = (spain, 2)
    return out


def euribor_by_day(money: list[dict], since: str = "") -> list[list]:
    """[day, 1 week, 1 month, 3 months, 6 months, 12 months, change of the 12 months against the day before], oldest first.

    None where a term has no figure that day.  *money* is the board's list, whose euribor items carry their whole history.
    """
    history = {m["k"]: dict(m["h"]) for m in money if m["k"] in EURIBOR}
    twelve = sorted((history.get("eur12m") or {}).items())
    change = {twelve[i][0]: twelve[i][1] - twelve[i - 1][1] for i in range(1, len(twelve))}
    days = sorted({d for h in history.values() for d in h if d >= since})
    return [[d, *[history.get(k, {}).get(d) for k in EURIBOR], change.get(d)] for d in days]


def estr_by_day(money: list[dict], since: str = "") -> list[list]:
    """[day, €STR, change against the day before], oldest first."""
    points = next((m["h"] for m in money if m["k"] == "estr"), [])
    return [[d, v, v - points[i - 1][1] if i else None] for i, (d, v) in enumerate(points) if d >= since]


def _decimals(v: float) -> int:
    return 3 if abs(v * 100 - round(v * 100)) > 1e-6 else 2


def _money(raw: dict) -> list[dict]:
    out, euribor = [], euribor_days(raw)
    for m in MONEY:
        kind, _, code = m.source.partition(":")
        digits = None
        if m.key in euribor:
            points, digits = euribor[m.key]
        elif kind == "bde":
            points = (raw.get("bde") or {}).get(code) or []
        elif kind == "ecb":
            points, digits = raw.get(code) or [], 3
        elif kind == "nyfed":
            points = [[r["d"], r["v"]] for r in raw.get(code) or []]
        else:
            points = (raw.get("boe") or {}).get(code) or []
        if not points:
            continue
        last = points[-1]
        before = points[-2] if len(points) > 1 else None
        month, year = _ago(points, _shift(last[0], 30)), _ago(points, _shift(last[0], 365))
        out.append({"k": m.key, "v": last[1], "on": last[0], "d": last[1] - before[1] if before else None,
                    "m": last[1] - month[1] if month else None, "y": last[1] - year[1] if year else None, "h": points,
                    "p": digits or _decimals(last[1])})
    return out


def _months(raw: dict, today: date) -> list[list]:
    """[month, average, provisional] of the 12-month euribor; this month so far, from the daily figures."""
    official = [[p[0][:7], round(p[1], 3), False] for p in raw.get("months") or []]
    daily = (euribor_days(raw).get("eur12m") or ([], 2))[0]
    have = {m for m, _, _ in official}
    by_month: dict[str, list[float]] = {}
    for d, v in daily:
        by_month.setdefault(d[:7], []).append(v)
    for m in sorted(by_month):
        if m not in have and m >= "1999-01" and (not official or m > official[-1][0]):
            values = by_month[m]
            official.append([m, round(sum(values) / len(values), 3), m >= today.isoformat()[:7]])
    return official


def build(raw: dict, today: date, at: float = 0.0) -> dict:
    money = _money(raw)
    months = _months(raw, today)
    current = next((r for r in months if r[2]), None)
    days = len([1 for d, _ in (euribor_days(raw).get("eur12m") or ([], 2))[0] if current and d.startswith(current[0])])
    ecb = {k: raw.get(f"ecb_{k}") or [] for k in ECB_RATES}
    now = today.isoformat()
    ecb_now = {k: ([p for p in v if p[0] <= now] or [None])[-1] for k, v in ecb.items()}
    ecb_next = {k: next((p for p in v if p[0] > now), None) for k, v in ecb.items()}
    return {"at": at, "banks": _banks(raw, today), "money": money, "months": months, "days": days,
            "ecb": {k: (p[1] if p else None) for k, p in ecb_now.items()}, "ecb_next": {k: p for k, p in ecb_next.items() if p}}


# ══════════════════════════════════════════════════════════════════════════
#  Mortgages
# ══════════════════════════════════════════════════════════════════════════
EXAMPLE = (150_000, 25, 0.8)           # amount, years, margin over the euribor


def payment(amount: float, years: float, rate: float) -> float:
    """Monthly payment of a loan repaid in equal instalments (the French system).  *rate* is a yearly percent."""
    n, i = round(years * 12), rate / 1200
    if n <= 0:
        return math.nan
    return amount / n if abs(i) < 1e-12 else amount * i / (1 - (1 + i) ** -n)


def schedule(amount: float, years: float, rate: float) -> list[dict]:
    """Year by year: interest paid, capital repaid and what is still owed."""
    pay, i, owed, out = payment(amount, years, rate), rate / 1200, amount, []
    for year in range(1, math.ceil(years) + 1):
        interest = repaid = 0.0
        for _ in range(12):
            if owed <= 0.005:
                break
            due = owed * i
            part = min(pay - due, owed)
            interest, repaid, owed = interest + due, repaid + part, owed - part
        out.append({"year": year, "interest": interest, "capital": repaid, "owed": max(owed, 0.0)})
        if owed <= 0.005:
            break
    return out


def month_value(months: list[list], month: str) -> float | None:
    return next((v for m, v, _ in months if m == month), None)


def months_back(month: str, n: int) -> str:
    y, m = int(month[:4]), int(month[5:7]) - n
    while m <= 0:
        y, m = y - 1, m + 12
    return f"{y}-{m:02d}"


def mortgage_effect(months: list[list], example=EXAMPLE) -> dict | None:
    """What the latest monthly euribor means for a typical mortgage at its yearly and half-yearly review."""
    if not months:
        return None
    month, now, provisional = months[-1]
    amount, years, margin = example
    out = {"month": month, "v": now, "provisional": provisional, "pay": payment(amount, years, now + margin)}
    for key, back in (("year", 12), ("half", 6), ("prev", 1)):
        then = month_value(months, months_back(month, back))
        if then is not None:
            out[key] = {"month": months_back(month, back), "v": then, "pay": payment(amount, years, then + margin)}
    return out


# ══════════════════════════════════════════════════════════════════════════
#  Readings
# ══════════════════════════════════════════════════════════════════════════
def _month_name(ym: str) -> T:
    return month_of(date(int(ym[:4]), int(ym[5:7]), 1))


def points_text(x: float, digits: int = 2) -> str:
    return f"{'+' if x > 0 else '−' if x < 0 else ''}{number(abs(x), digits)}"


def euribor_reading(b: dict, example=EXAMPLE) -> Reading | None:
    e = mortgage_effect(b.get("months") or [], example)
    if not e:
        return None
    name, v = _month_name(e["month"]), e["v"]
    head = (T(f"The euribor of {name} is running at {number(v, 3)}% so far", f"El Euríbor de {name.es} va por el {number(v, 3)}%") if e["provisional"]
            else T(f"The euribor of {name} was {number(v, 3)}%", f"El Euríbor de {name.es} fue del {number(v, 3)}%"))
    points = []
    if e["provisional"]:
        points.append(T(f"Provisional: the average of the {b.get('days') or 0} days published so far this month. It is final when the month ends.",
                        f"Provisional: la media de los {b.get('days') or 0} días publicados este mes. Será definitivo cuando acabe el mes."))
    for key, en_, es_ in (("prev", "the month before", "el mes anterior"), ("year", "a year earlier", "un año antes")):
        if key in e:
            d = v - e[key]["v"]
            m = _month_name(e[key]["month"])
            points.append(T(f"{points_text(d, 3)} points against {en_} ({m}: {number(e[key]['v'], 3)}%).",
                            f"{points_text(d, 3)} puntos frente a {es_} ({m.es}: {number(e[key]['v'], 3)}%)."))
    amount, years, margin = example
    lines = [T(f"Example: a {number(amount, 0)} € mortgage over {years} years at euribor + {number(margin, 2)} would pay {number(e['pay'], 0)} € a month.",
               f"Ejemplo: una hipoteca de {number(amount, 0)} € a {years} años con Euríbor + {number(margin, 2)} pagaría {number(e['pay'], 0)} € al mes.")]
    for key, en_, es_ in (("year", "reviewed once a year", "Si se revisa cada año"), ("half", "reviewed every six months", "Si se revisa cada seis meses")):
        if key in e:
            d = e["pay"] - e[key]["pay"]
            way_en, way_es = ("rises", "sube") if d > 0.5 else ("falls", "baja") if d < -0.5 else ("stays", "se queda")
            amount_text = f" {number(abs(d), 0)} €" if abs(d) > 0.5 else ""
            lines.append(T(f"If it is {en_}, the payment {way_en}{amount_text}{' a month' if amount_text else ' the same'}.",
                           f"{es_}, la cuota {way_es}{amount_text or ' igual'}{' al mes' if amount_text else ''}."))
    year = e.get("year")
    tone = "neutral" if not year or abs(v - year["v"]) < 0.15 else "bad" if v > year["v"] else "good"
    return Reading(head, points + lines, tone)


def world_reading(b: dict, today: date) -> Reading | None:
    banks = b.get("banks") or []
    if len(banks) < 5:
        return None
    since = _shift(today.isoformat(), 92)
    up = [r for r in banks if r["since"] >= since and r["was"] is not None and r["r"] > r["was"]]
    down = [r for r in banks if r["since"] >= since and r["was"] is not None and r["r"] < r["was"]]
    if len(up) > len(down) + 2:
        head = T("More central banks are raising rates than cutting them", "Más bancos centrales suben los tipos que los bajan")
    elif len(down) > len(up) + 2:
        head = T("More central banks are cutting rates than raising them", "Más bancos centrales bajan los tipos que los suben")
    else:
        head = T("Central banks are not all moving the same way", "Los bancos centrales no van todos en la misma dirección")
    points = [T(f"In the last three months {len(up)} of {len(banks)} raised rates and {len(down)} cut them.",
                f"En los últimos tres meses, {len(up)} de {len(banks)} subieron los tipos y {len(down)} los bajaron.")]
    ecb, nxt = (b.get("ecb") or {}).get("dfr"), (b.get("ecb_next") or {}).get("dfr")
    if ecb is not None and nxt:
        way = ("raise", "sube") if nxt[1] > ecb else ("cut", "baja")
        when = day(nxt[0])
        points.append(T(f"The ECB has decided to {way[0]} its deposit rate from {number(ecb, 2)}% to {number(nxt[1], 2)}%, from {when}.",
                        f"El BCE ya ha decidido: {way[1]} la facilidad de depósito del {number(ecb, 2)}% al {number(nxt[1], 2)}% a partir del {when}."))
    eur12 = next((m for m in b.get("money") or [] if m["k"] == "eur12m"), None)
    ref = nxt[1] if nxt else ecb
    if eur12 and ref is not None:
        gap = eur12["v"] - ref
        if gap > 0.4:
            points.append(T(f"The 12-month euribor ({number(eur12['v'], eur12['p'])}%) is {number(gap, 2)} points above the ECB's rate: lenders expect it to keep rising.",
                            f"El Euríbor a 12 meses ({number(eur12['v'], eur12['p'])}%) está {number(gap, 2)} puntos por encima del tipo del BCE: los bancos esperan más subidas."))
        elif gap < -0.05:
            points.append(T(f"The 12-month euribor ({number(eur12['v'], eur12['p'])}%) is below the ECB's rate: lenders expect cuts.",
                            f"El Euríbor a 12 meses ({number(eur12['v'], eur12['p'])}%) está por debajo del tipo del BCE: los bancos esperan bajadas."))
        else:
            points.append(T(f"The 12-month euribor ({number(eur12['v'], eur12['p'])}%) is close to the ECB's rate: lenders expect few changes.",
                            f"El Euríbor a 12 meses ({number(eur12['v'], eur12['p'])}%) está cerca del tipo del BCE: los bancos esperan pocos cambios."))
    tone = "warn" if len(up) > len(down) + 2 else "good" if len(down) > len(up) + 2 else "neutral"
    return Reading(head, points, tone)


__all__ = ["BANKS", "BANK", "MAIN_BANKS", "MONEY", "EURIBOR", "TERM_NAMES", "SOURCES", "EXAMPLE", "collect", "board", "build", "changes",
           "euribor_days", "euribor_by_day", "estr_by_day", "latest_euribor", "expected_day", "behind", "latest_estr", "joined_estr", "estr_behind", "parse_fi_xml", "parse_fi_json",
           "payment", "schedule", "mortgage_effect", "month_value", "months_back", "euribor_reading", "world_reading", "points_text",
           "parse_sdmx", "parse_bde", "parse_boe", "parse_nyfed"]
