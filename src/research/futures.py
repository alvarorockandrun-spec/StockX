"""Futures on indices and on single companies.

Those of Chicago come from Yahoo like any other quote.  The rest come from the exchange
where they trade, each read by one small function below that returns Yahoo's field names.
:class:`Board` asks each exchange seldom, waits longer after every refusal, and keeps the
last answer on disk, so that a source that stops answering only means an older price.

A contract that its exchange publishes once a day (Eurex, Hong Kong, Taipei) is moved by
what its index has done since, and labelled as a calculation.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..config import ROOT_DIR
from ..i18n import T
from ..utils.persistence import atomic_write_json
from .http import SourceError, web_get
from .places import AMERICA, ASIA, EUROPE

log = logging.getLogger("ibex.research.futures")

KEPT = ROOT_DIR / "cache" / "futures.json"
LISTED = ROOT_DIR / "data" / "eurex_futures.json"
MONTHS = "FGHJKMNQUVXZ"                                              # the letter each exchange gives to January … December


@dataclass(frozen=True)
class Contract:
    symbol: str
    of: str                        # the index or share it follows, '' when the app does not have it
    name: T
    flag: str
    group: T
    venue: str
    size: T | str = ""             # what one contract moves
    source: str = "yahoo"          # yahoo, cnbc, or one of the readers of Board
    code: str = ""                 # how that source calls it


def _index(symbol: str, of: str, name: str, flag: str, group: T, venue: str, size, source: str = "yahoo", code: str = "") -> Contract:
    return Contract(symbol, of, T(f"{name} future", f"Futuro del {name}"), flag, group, venue, size, source, code)


def _point(en: str, es: str) -> T:
    return T(f"{en} per point", f"{es} por punto")


ON_INDICES = [
    _index("BME:FIE", "^IBEX", "IBEX 35", "es", EUROPE, "MEFF", _point("€10", "10 €"), "bme", "FIE"),
    _index("BME:FIEM", "^IBEX", "Mini IBEX 35", "es", EUROPE, "MEFF", _point("€1", "1 €"), "bme", "FIEM"),
    _index("EUX:FESX", "^STOXX50E", "Euro Stoxx 50", "eu", EUROPE, "Eurex", _point("€10", "10 €"), "eurex", "FESX"),
    _index("EUX:FXXP", "^STOXX", "Stoxx Europe 600", "eu", EUROPE, "Eurex", _point("€50", "50 €"), "eurex", "FXXP"),
    _index("EUX:FDAX", "^GDAXI", "DAX", "de", EUROPE, "Eurex", _point("€25", "25 €"), "eurex", "FDAX"),
    _index("EUX:FSMX", "^MDAXI", "MDAX", "de", EUROPE, "Eurex", _point("€1", "1 €"), "eurex", "FSMX"),
    _index("EUX:FTDX", "^TECDAX", "TecDAX", "de", EUROPE, "Eurex", _point("€10", "10 €"), "eurex", "FTDX"),
    _index("@FCE.1", "^FCHI", "CAC 40", "fr", EUROPE, "Euronext", _point("€10", "10 €"), "cnbc"),
    _index("EUX:FTUK", "^FTSE", "FTSE 100", "gb", EUROPE, "Eurex", _point("£10", "10 £"), "eurex", "FTUK"),
    _index("EUX:FSMI", "^SSMI", "SMI", "ch", EUROPE, "Eurex", _point("CHF 10", "10 CHF"), "eurex", "FSMI"),
    _index("EUX:FFOX", "^OMXH25", "OMX Helsinki 25", "fi", EUROPE, "Eurex", _point("€10", "10 €"), "eurex", "FFOX"),
    _index("ES=F", "^GSPC", "S&P 500", "us", AMERICA, "CME", _point("$50 (micro: $5)", "50 $ (micro: 5 $)")),
    _index("NQ=F", "^NDX", "Nasdaq-100", "us", AMERICA, "CME", _point("$20 (micro: $2)", "20 $ (micro: 2 $)")),
    _index("YM=F", "^DJI", "Dow Jones", "us", AMERICA, "CBOT", _point("$5 (micro: $0.50)", "5 $ (micro: 0,50 $)")),
    _index("RTY=F", "^RUT", "Russell 2000", "us", AMERICA, "CME", _point("$50 (micro: $5)", "50 $ (micro: 5 $)")),
    _index("EMD=F", "^SP400", "S&P MidCap 400", "us", AMERICA, "CME", _point("$100", "100 $")),
    _index("SOX=F", "^SOX", "PHLX Semiconductor", "us", AMERICA, "CME", ""),
    _index("@VX.1", "^VIX", "VIX", "us", AMERICA, "Cboe", _point("$1,000", "1.000 $"), "cnbc"),
    _index("MX:SXF", "", "S&P/TSX 60", "ca", AMERICA, "Montréal", _point("CAD 200", "200 CAD"), "montreal", "SXF"),
    _index("B3:IND", "^BVSP", "Bovespa", "br", AMERICA, "B3", _point("BRL 1", "1 BRL"), "b3", "IND"),
    Contract("NKD=F", "^N225", T("Nikkei 225 future (dollars)", "Futuro del Nikkei 225 (dólares)"), "jp", ASIA, "CME", _point("$5", "5 $")),
    Contract("NIY=F", "^N225", T("Nikkei 225 future (yen)", "Futuro del Nikkei 225 (yenes)"), "jp", ASIA, "CME", _point("¥500", "500 ¥")),
    Contract("@JNI.1", "^N225", T("Nikkei 225 future (Osaka)", "Futuro del Nikkei 225 (Osaka)"), "jp", ASIA, "Osaka", _point("¥1,000", "1.000 ¥"), "cnbc"),
    _index("TPY=F", "", "TOPIX", "jp", ASIA, "CME", _point("¥5,000", "5.000 ¥")),
    _index("HKX:HSI", "^HSI", "Hang Seng", "hk", ASIA, "HKEX", _point("HK$50", "50 HK$"), "hongkong", "hsif"),
    _index("SGX:CN", "", "FTSE China A50", "cn", ASIA, "SGX", _point("$1", "1 $"), "singapore", "CN"),
    _index("NSE:NIFTY", "^NSEI", "Nifty 50", "in", ASIA, "NSE", "", "india", "nse50_fut"),
    _index("@YAP.1", "^AXJO", "S&P/ASX 200", "au", ASIA, "ASX", _point("AUD 25", "25 AUD"), "cnbc"),
    _index("TFX:TX", "^TWII", "Taiwan Weighted", "tw", ASIA, "TAIFEX", _point("TWD 200", "200 TWD"), "taipei", "TX"),
    _index("SGX:SGP", "", "MSCI Singapore", "sg", ASIA, "SGX", _point("SGD 100", "100 SGD"), "singapore", "SGP"),
]

# Its future does not go up and down with it one for one, so nothing can be worked out from the other.
OWN_WAY = ("^VIX",)
# Indices whose future exists but whose price nobody gives away.
NOT_FREE = [("FTSE MIB", "Borsa Italiana"), ("AEX, BEL 20, PSI, OBX", "Euronext"), ("OMX Stockholm 30, OMX Copenhagen 25", "Nasdaq Nordic"), ("ATX, MSCI World", "Eurex"), ("WIG20", "GPW"), ("BIST 30", "Borsa Istanbul"), ("FTSE/ATHEX", "ATHEX"),
            ("KOSPI 200", "KRX"), ("FTSE Bursa Malaysia", "Bursa Malaysia"), ("SET50", "TFEX"), ("TA-35", "TASE"), ("JSE Top 40", "JSE"), ("S&P/BMV IPC", "MexDer")]

# Share → (code of its future in Chicago, name).  Listed there since 27 July 2026; one contract is 100 shares, settled in cash.
CHICAGO = {
    "AAPL": ("SAAPL", "Apple"), "ABBV": ("SABBV", "AbbVie"), "ADBE": ("SADBE", "Adobe"), "AMAT": ("SAMAT", "Applied Materials"), "AMD": ("SAMD0", "AMD"), "AMGN": ("SAMGN", "Amgen"),
    "AMZN": ("SAMZN", "Amazon"), "AVGO": ("SAVGO", "Broadcom"), "BA": ("SBA00", "Boeing"), "BAC": ("SBAC0", "Bank of America"), "BKNG": ("SBKNG", "Booking"), "BRK-B": ("SBRKB", "Berkshire Hathaway"),
    "CAT": ("SCAT0", "Caterpillar"), "CMCSA": ("SCMCS", "Comcast"), "COP": ("SCOP0", "ConocoPhillips"), "COST": ("SCOST", "Costco"), "CRM": ("SCRM0", "Salesforce"), "CSCO": ("SCSCO", "Cisco"),
    "CVX": ("SCVX0", "Chevron"), "DIS": ("SDIS0", "Disney"), "GOOGL": ("SGOOG", "Alphabet"), "HD": ("SHD00", "Home Depot"), "IBM": ("SIBM0", "IBM"), "INTC": ("SINTC", "Intel"),
    "JNJ": ("SJNJ0", "Johnson & Johnson"), "JPM": ("SJPM0", "JPMorgan Chase"), "KO": ("SKO00", "Coca-Cola"), "LLY": ("SLLY0", "Eli Lilly"), "LMT": ("SLMT0", "Lockheed Martin"), "MA": ("SMA00", "Mastercard"),
    "MCD": ("SMCD0", "McDonald's"), "META": ("SMETA", "Meta"), "MRK": ("SMRK0", "Merck"), "MSFT": ("SMSFT", "Microsoft"), "MU": ("SMU00", "Micron"), "NEM": ("SNEM0", "Newmont"),
    "NFLX": ("SNFLX", "Netflix"), "NVDA": ("SNVDA", "Nvidia"), "ORCL": ("SORCL", "Oracle"), "PANW": ("SPANW", "Palo Alto Networks"), "PEP": ("SPEP0", "PepsiCo"), "PFE": ("SPFE0", "Pfizer"),
    "PG": ("SPG00", "Procter & Gamble"), "PLD": ("SPLD0", "Prologis"), "PLTR": ("SPLTR", "Palantir"), "QCOM": ("SQCOM", "Qualcomm"), "SBUX": ("SSBUX", "Starbucks"), "SPCX": ("SSPCX", "SpaceX"),
    "TSLA": ("STSLA", "Tesla"), "TXN": ("STXN0", "Texas Instruments"), "UNH": ("SUNH0", "UnitedHealth"), "V": ("SV000", "Visa"), "VZ": ("SVZ00", "Verizon"), "WMT": ("SWMT0", "Walmart"), "XOM": ("SXOM0", "Exxon Mobil")}
MICRO = frozenset("AAPL AMD AMZN AVGO BA BAC CSCO GOOGL INTC JPM META MSFT MU NEM NFLX NVDA PFE PLTR SPCX TSLA WMT".split())        # these also have one of 10 shares

# Spanish shares on which MEFF lists futures: ticker → (its code there, name).
MADRID = {f"{code}.MC": (code, name) for code, name in {
    "ANA": "Acciona", "ANE": "Acciona Energía", "ACX": "Acerinox", "ACS": "ACS", "AENA": "Aena", "ALM": "Almirall", "AMS": "Amadeus", "MTS": "ArcelorMittal", "A3M": "Atresmedia", "SAB": "Banco Sabadell",
    "SAN": "Santander", "BKT": "Bankinter", "BBVA": "BBVA", "CABK": "CaixaBank", "CLNX": "Cellnex", "CIE": "CIE Automotive", "COL": "Colonial", "EBRO": "Ebro Foods", "ENG": "Enagás", "ENC": "Ence",
    "ELE": "Endesa", "FCC": "FCC", "FER": "Ferrovial", "FDR": "Fluidra", "GRF": "Grifols", "HBX": "HBX", "IAG": "IAG", "IBE": "Iberdrola", "ITX": "Inditex", "IDR": "Indra", "MAP": "Mapfre", "MEL": "Meliá",
    "MRL": "Merlin Properties", "NTGY": "Naturgy", "OHLA": "OHLA", "PHM": "PharmaMar", "PUIG": "Puig", "RED": "Redeia", "REP": "Repsol", "ROVI": "Rovi", "SCYR": "Sacyr", "SLR": "Solaria",
    "TRE": "Técnicas Reunidas", "TEF": "Telefónica", "UNI": "Unicaja", "VID": "Vidrala", "VIS": "Viscofan"}.items()}

SHARES_US, SHARES_ES = T("Shares of the United States", "Acciones de Estados Unidos"), T("Shares of Spain", "Acciones de España")
_HUNDRED = T("100 shares", "100 acciones")


def on_share(ticker: str, name: str = "") -> Contract | None:
    """The future of a company, if the app can give its price."""
    if ticker in CHICAGO:
        code, known = CHICAGO[ticker]
        name = name or known
        return Contract(f"{code}=F", ticker, T(f"{name} future", f"Futuro de {name}"), "us", SHARES_US, "CME", T("100 shares (micro: 10)", "100 acciones (micro: 10)") if ticker in MICRO else _HUNDRED)
    if ticker in MADRID:
        code, known = MADRID[ticker]
        name = name or known
        return Contract(f"BME:{code}", ticker, T(f"{name} future", f"Futuro de {name}"), "es", SHARES_ES, "MEFF", _HUNDRED, "bme", code)
    return None


ALL: dict[str, Contract] = {c.symbol: c for c in (*ON_INDICES, *(on_share(t) for t in (*CHICAGO, *MADRID)))}
BY_ASSET: dict[str, list[Contract]] = {}
for _c in ALL.values():
    if _c.of:
        BY_ASSET.setdefault(_c.of, []).append(_c)


def of(symbol: str) -> list[Contract]:
    """Every future that follows an index or a share."""
    return BY_ASSET.get(symbol, [])


def ours(symbol: str) -> bool:
    """Read from the exchange itself, not from Yahoo or CNBC."""
    return symbol in ALL and ALL[symbol].source not in ("yahoo", "cnbc")


_eurex: dict[str, dict] | None = None


def at_eurex(ticker: str) -> dict:
    """{"code", "size", "cash"} of the future of a European or US share in Frankfurt, which has no free live price."""
    global _eurex
    if _eurex is None:
        try:
            _eurex = json.loads(LISTED.read_text(encoding="utf-8"))["shares"]
        except (OSError, ValueError, KeyError):
            _eurex = {}
    return _eurex.get(ticker) or {}


# ══════════════════════════════════════════════════════════════════════════
#  Expiries
# ══════════════════════════════════════════════════════════════════════════
def third_friday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(4 - first.weekday()) % 7 + 14)


def expiry_of(q: dict) -> str:
    """Month a quote expires in, as 2027-03, from its code or its date."""
    if q.get("expiry"):
        return str(q["expiry"])[:7]
    found = re.search(rf"([{MONTHS}])(\d\d)(?:\.|$)", str(q.get("underlyingSymbol") or ""))
    if found:
        return f"20{found[2]}-{MONTHS.index(found[1]) + 1:02d}"
    return str(q.get("expireIsoDate") or "")[:7]


def next_quarters(today: date, count: int) -> list[tuple[str, int, int]]:
    """(letter, year, month) of the next March, June, September and December contracts."""
    out, year, month = [], today.year, today.month
    while len(out) < count:
        if month % 3 == 0 and third_friday(year, month) >= today:
            out.append((MONTHS[month - 1], year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def chain_symbols(contract: Contract, q: dict, today: date | None = None) -> list[str]:
    """The next expiries of a contract of Chicago, as Yahoo calls them."""
    place = str(q.get("underlyingSymbol") or "").rpartition(".")[2]
    root = contract.symbol.removesuffix("=F")
    return [f"{root}{letter}{year % 100:02d}.{place}" for letter, year, _ in next_quarters(today or date.today(), 5)] if place and contract.source == "yahoo" else []


# ══════════════════════════════════════════════════════════════════════════
#  One reader per exchange: what it answers → quotes
# ══════════════════════════════════════════════════════════════════════════
def _quote(contract: Contract, price: float, before: float, at: float, zone: str, late: int, currency: str, *, open_for: float = 1800, **more) -> dict:
    local = datetime.fromtimestamp(at, ZoneInfo(zone))
    out = {"symbol": contract.symbol, "quoteType": "FUTURE", "regularMarketPrice": price, "regularMarketTime": int(at), "currency": currency, "fullExchangeName": contract.venue,
           "exchangeDataDelayedBy": late, "quoteSourceName": "Delayed Quote" if late else "Real Time", "gmtOffSetMilliseconds": int(local.utcoffset().total_seconds() * 1000),
           "marketState": "REGULAR" if time.time() - at < open_for else "CLOSED", "shortName": str.__str__(contract.name)}
    if before:
        out |= {"regularMarketPreviousClose": before, "regularMarketChange": price - before, "regularMarketChangePercent": (price / before - 1) * 100}
    names = {"open": "regularMarketOpen", "high": "regularMarketDayHigh", "low": "regularMarketDayLow", "volume": "regularMarketVolume", "interest": "openInterest"}
    for name, value in more.items():
        if value not in (None, 0, ""):
            out[names.get(name, name)] = value
    return out


def _at(day: str, clock: str, zone: str) -> float:
    return datetime.strptime(f"{day} {clock}", "%Y%m%d %H%M%S").replace(tzinfo=ZoneInfo(zone)).timestamp()


def _iso(day: str) -> str:
    return f"{day[:4]}-{day[4:6]}-{day[6:8]}"


def _bme_time(contract: Contract, day: str, clock: str) -> float:
    """MEFF stamps every share with the end of its session, so only the day of the last trade is known: it counts as its first minute."""
    return _at(day, clock.zfill(6) if contract.of.startswith("^") else "090000", "Europe/Madrid")


def read_bme(reply: dict) -> dict[str, dict]:
    """The session of MEFF: the IBEX contracts and the shares that traded most."""
    out, day = {}, str(reply.get("sessionDate") or "")
    for row in reply.get("data") or []:
        contract, last, move, clock = ALL.get(f"BME:{row.get('ticker')}"), row.get("futureLast"), row.get("futureDiff"), str(row.get("futureLastTime") or "")
        if contract and last and move is not None and clock.isdigit():
            out[contract.symbol] = _quote(contract, float(last), last / (1 + move), _bme_time(contract, day, clock), "Europe/Madrid", 15, "EUR", open_for=40 * 60,
                                          volume=row.get("futuresTotalVolume"), expiry=_iso(str(row.get("futureExpiration") or "")))
    return out


def read_bme_chain(ticker: str, reply: dict) -> tuple[dict | None, list[dict]]:
    """Every expiry of one contract of MEFF, and the quote of the one that trades most."""
    names, rows = reply.get("columnNames") or [], []
    for line in reply.get("data") or []:
        x = dict(zip(names, line))
        if x.get("Group") == "Future" and x.get("Last"):
            rows.append({"expiry": _iso(str(x["Expiration"])), "last": float(x["Last"]), "before": float(x.get("Previous") or 0), "bid": x.get("BidPrice") or None, "ask": x.get("AskPrice") or None,
                         "volume": x.get("Volume") or 0, "high": x.get("High"), "low": x.get("Low"), "open": x.get("Open"), "cash": x.get("Subgroup") == "Cash"})
    rows.sort(key=lambda r: r["expiry"])
    contract, day, clock = ALL.get(f"BME:{ticker}"), str(reply.get("date") or ""), str(reply.get("time") or "")
    if not contract or not rows or not day.isdigit() or not clock.isdigit():
        return None, rows
    top = max(rows, key=lambda r: r["volume"])
    return _quote(contract, top["last"], top["before"], _bme_time(contract, day, clock), "Europe/Madrid", 15, "EUR", open_for=40 * 60, open=top["open"], high=top["high"], low=top["low"],
                  volume=top["volume"], expiry=top["expiry"]), rows


def read_eurex(contract: Contract, reply: dict) -> tuple[dict | None, list[dict]]:
    """The official close of a contract of Eurex, and of every expiry."""
    head = reply.get("header") or {}
    days = head.get("tradingDates") or []
    rows = [{"expiry": _iso(str(r["date"])), "last": r["dSettle"], "open": r.get("open") or None, "high": r.get("high") or None, "low": r.get("low") or None, "volume": r.get("volume") or 0, "interest": r.get("openInt") or 0}
            for r in reply.get("dataRows") or [] if r.get("dSettle") and r.get("contractType", "M") == "M"]
    rows.sort(key=lambda r: r["expiry"])
    if not rows or not days:
        return None, rows
    day = datetime.strptime(str(reply.get("asked") or days[0])[:10], "%d-%m-%Y")
    top, alive = max(rows, key=lambda r: (r["volume"], r["interest"])), [r for r in rows if r["expiry"] > day.strftime("%Y-%m-%d")]
    if alive and top not in alive:
        top = max(alive, key=lambda r: (r["volume"], r["interest"]))
    at = day.replace(hour=17, minute=30, tzinfo=ZoneInfo("Europe/Berlin")).timestamp()
    currency = {"FSMI": "CHF", "FTUK": "GBP"}.get(contract.code, "EUR")
    q = _quote(contract, float(top["last"]), 0, at, "Europe/Berlin", 15, currency, open_for=0, open=top["open"], high=top["high"], low=top["low"], volume=top["volume"], interest=top["interest"], expiry=top["expiry"])
    if spot := head.get("underlyingClosingPrice"):
        q["spotClose"] = spot
    return q, rows


def read_b3(contract: Contract, reply: dict) -> dict[str, dict]:
    """São Paulo, a quarter of an hour late."""
    rows = [(r, r.get("SctyQtn") or {}, (r.get("asset") or {}).get("AsstSummry") or {}) for r in reply.get("Scty") or [] if (r.get("mkt") or {}).get("cd") == "FUT"]
    rows = [x for x in rows if x[1].get("curPrc") and x[1].get("prvsDayAdjstmntPric")]
    if not rows:
        return {}
    _, p, s = max(rows, key=lambda x: x[2].get("traddCtrctsQty") or 0)
    zone = ZoneInfo("America/Sao_Paulo")
    at = datetime.strptime(reply["Msg"]["dtTm"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=zone) - timedelta(minutes=15)
    at = min(at, at.replace(hour=18, minute=25, second=0))
    return {contract.symbol: _quote(contract, p["curPrc"], p["prvsDayAdjstmntPric"], at.timestamp(), "America/Sao_Paulo", 15, "BRL", open=p.get("opngPric"), high=p.get("maxPric"), low=p.get("minPric"),
                                    volume=s.get("traddCtrctsQty"), interest=s.get("opnCtrcts"), expiry=s.get("mtrtyCode"))}


def read_singapore(contract: Contract, reply: dict) -> dict[str, dict]:
    rows = [r for r in reply.get("data") or [] if r.get("last-traded-price-adj") and r.get("category") == "futures" and str(r.get("last-trading-date") or "") >= date.today().isoformat()]
    if not rows:
        return {}
    r = max(rows, key=lambda r: r.get("total-volume") or 0)
    now, move = r["last-traded-price-adj"], r.get("change-adj") or r.get("change-abs") or 0
    at = datetime.strptime(r["last-update-time"][:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo("Asia/Singapore")).timestamp()
    return {contract.symbol: _quote(contract, now, now - move, at, "Asia/Singapore", 10, "SGD" if contract.code == "SGP" else "USD", open=r.get("session-open-adj"), high=r.get("session-traded-high-adj"),
                                    low=r.get("session-traded-low-adj"), volume=r.get("total-volume"), interest=r.get("open-interest"), expiry=r["last-trading-date"])}


def read_india(contract: Contract, reply: dict) -> dict[str, dict]:
    rows = [r for r in reply.get("data") or [] if r.get("lastPrice")]
    if not rows:
        return {}
    r = max(rows, key=lambda r: r.get("volume") or 0)
    at = datetime.strptime(reply["timestamp"], "%d-%b-%Y %H:%M:%S").replace(tzinfo=ZoneInfo("Asia/Kolkata")).timestamp()
    return {contract.symbol: _quote(contract, r["lastPrice"], r["lastPrice"] - r["change"], at, "Asia/Kolkata", 3, "INR", open=r.get("openPrice"), high=r.get("highPrice"), low=r.get("lowPrice"),
                                    volume=r.get("volume"), interest=r.get("openInterest"), expiry=datetime.strptime(r["expiryDate"], "%d-%b-%Y").strftime("%Y-%m-%d"))}


def read_montreal(contract: Contract, page: str) -> dict[str, dict]:
    from html import unescape
    rows = [json.loads(unescape(x)) for x in re.findall(r"data-row='([^']+)'", page)]
    rows = [r for r in rows if r.get("last_price") and r.get("last_close_price")]
    stamp = re.search(r"Last update: <b>([^<]+)</b>", page)
    if not rows or not stamp:
        return {}
    r = max(rows, key=lambda r: r.get("volume") or 0)
    words = re.sub(r"\s+", " ", unescape(stamp[1])).replace("p.m.", "PM").replace("a.m.", "AM")
    at = datetime.strptime(words, "%B %d, %Y at %I:%M %p").replace(tzinfo=ZoneInfo("America/Toronto")).timestamp()
    return {contract.symbol: _quote(contract, r["last_price"], r["last_close_price"], at, "America/Toronto", 0, "CAD", open=r.get("open_price"), high=r.get("high_price"), low=r.get("low_price"),
                                    volume=r.get("volume"), interest=r.get("open_interest"), expiry=r["expiry_date"])}


def read_hongkong(contract: Contract, page: str) -> dict[str, dict]:
    """The report of the day: every expiry on one line, the night session on the left and the day on the right."""
    when = re.findall(r"(\d{1,2} [A-Z]{3} \d{4}), [A-Z]+DAY", page)
    rows = []
    for line in re.findall(r"^([A-Z]{3}-\d\d\s.*\|.*\|.*)$", page, re.M):
        parts = [[float(x.replace(",", "")) for x in re.findall(r"(?<![\w-])[+-]?[\d,]+(?:\.\d+)?(?!\w)", p)] for p in line[6:].split("|")]
        if len(parts) == 3 and len(parts[1]) == 6 and len(parts[2]) == 5:
            rows.append((line[:6], parts[1], parts[2]))
    if not when or not rows:
        return {}
    month, (first, high, low, _, settle, change), (_, _, volume, interest, _) = max(rows, key=lambda r: r[2][2])
    at = datetime.strptime(when[-1], "%d %b %Y").replace(hour=16, minute=30, tzinfo=ZoneInfo("Asia/Hong_Kong")).timestamp()
    return {contract.symbol: _quote(contract, settle, settle - change, at, "Asia/Hong_Kong", 15, "HKD", open_for=0, open=first, high=high, low=low, volume=volume, interest=interest,
                                    expiry=datetime.strptime(month, "%b-%y").strftime("%Y-%m"))}


def read_taipei(contract: Contract, reply: list[dict]) -> dict[str, dict]:
    def number(x) -> float:
        try:
            return float(str(x).replace(",", ""))
        except ValueError:
            return 0.0
    rows = [r for r in reply if r.get("Contract") == contract.code and r.get("TradingSession") == "一般" and re.fullmatch(r"\d{6}", r.get("ContractMonth(Week)") or "") and number(r.get("Last"))]
    if not rows:
        return {}
    r = max(rows, key=lambda r: number(r.get("Volume")))
    last, close = number(r["Last"]), number(r.get("SettlementPrice")) or number(r["Last"])
    at = _at(r["Date"], "134500", "Asia/Taipei")
    return {contract.symbol: _quote(contract, close, last - number(r.get("Change")), at, "Asia/Taipei", 15, "TWD", open_for=0, open=number(r.get("Open")), high=number(r.get("High")), low=number(r.get("Low")),
                                    volume=number(r.get("Volume")), interest=number(r.get("OpenInterest")), expiry=f"{r['ContractMonth(Week)'][:4]}-{r['ContractMonth(Week)'][4:6]}")}


# ══════════════════════════════════════════════════════════════════════════
#  The board
# ══════════════════════════════════════════════════════════════════════════
_BME = "https://apiweb.bolsasymercados.es/Market/v1/DV/"
_EUREX = "https://www.eurex.com/api/v1/overallstatistics/"
# Eurex's own number for each product.
EUREX_ID = {"FDAX": "34642", "FESX": "34652", "FSMX": "2750984", "FTDX": "70138", "FXXP": "41978", "FTUK": "2593794", "FFOX": "70104", "FSMI": "34674"}


class Board:
    """The latest quote of every contract that is not on Yahoo, asked for sparingly."""

    EVERY = {"bme": 90, "b3": 90, "singapore": 180, "india": 90, "montreal": 90, "hongkong": 3 * 3600, "taipei": 6 * 3600, "eurex": 3 * 3600}
    GAP = {"eurex": 31, "bme": 20, "singapore": 5}                   # seconds between two requests to the same place; Eurex asks for thirty in its robots.txt

    def __init__(self, offline: bool = False, path=KEPT) -> None:
        self.offline, self.path = offline, path
        self.quotes: dict[str, dict] = {}
        self.chains: dict[str, list[dict]] = {}
        self._due: dict[str, float] = {}                             # reader or contract → not before
        self._fails: dict[str, int] = {}
        self._last: dict[str, float] = {}                            # place → time of the last request
        self._busy: set[str] = set()
        self._lock = threading.RLock()
        self._pools: dict[str, ThreadPoolExecutor] = {}              # one line of work per place: the waits of one do not hold the others
        try:
            kept = json.loads(path.read_text(encoding="utf-8"))
            self.quotes, self.chains = {s: q for s, q in kept["quotes"].items() if s in ALL}, kept.get("chains") or {}
            self._due = {k: v for k, v in (kept.get("due") or {}).items() if v > time.time()}              # also remembers who asked to wait
        except (OSError, ValueError, KeyError):
            pass

    # ── what others ask ──────────────────────────────────────────────────
    def ask(self, symbols: list[str], *, wait: float = 0) -> dict[str, dict]:
        """What is known of these contracts; whatever is old is asked for in the background."""
        jobs = []
        if not self.offline:
            for s in symbols:
                contract = ALL.get(s)
                if not contract or not ours(s):
                    continue
                single = contract.source == "bme" and contract.code not in ("FIE", "FIEM")
                key = f"{contract.source}:{contract.code}" if contract.source != "bme" or single else "bme"
                if not (single and s not in self.quotes):            # a share that is not on screen by itself is not asked for one by one
                    jobs.append(self._start("bme" if contract.source == "bme" else key, contract))
        if wait:
            end = time.time() + wait
            for job in [j for j in jobs if j]:
                try:
                    job.result(max(0.05, end - time.time()))
                except Exception:  # noqa: BLE001 - it goes on in the background
                    break
        return {s: self.quotes[s] for s in symbols if s in self.quotes}

    def ask_closely(self, symbol: str) -> None:
        """The asset a page is about: also every expiry."""
        contract = ALL.get(symbol)
        if contract and contract.source == "bme" and not self.offline:
            self._start(f"chain:{contract.code}", contract)

    def resting(self, source: str) -> bool:
        """Whether that exchange has refused and is being left alone."""
        return time.time() < self._due.get(source, 0)

    def finish(self, seconds: float) -> None:
        """Waits until every exchange has answered.  For the phone page, which is made once and cannot come back later."""
        end = time.time() + seconds
        while self._busy and time.time() < end:
            time.sleep(0.5)

    # ── asking ───────────────────────────────────────────────────────────
    def _start(self, key: str, contract: Contract):
        with self._lock:
            if key in self._busy or time.time() < self._due.get(key, 0) or time.time() < self._due.get(contract.source, 0):
                return None
            self._busy.add(key)
            if contract.source not in self._pools:
                self._pools[contract.source] = ThreadPoolExecutor(1, thread_name_prefix=f"futures-{contract.source}")
            return self._pools[contract.source].submit(self._run, key, contract)

    def _run(self, key: str, contract: Contract) -> None:
        place = contract.source
        try:
            with self._lock:                                         # one at a time and not too close together
                slot = max(time.time(), self._last.get(place, 0) + self.GAP.get(place, 0))
                self._last[place] = slot
            time.sleep(max(0, slot - time.time()))
            self._read(key, contract)
            with self._lock:
                self._fails.pop(place, None)
                self._due[key] = time.time() + (600 if key.startswith("chain:") else self.EVERY[place])
        except Exception as exc:  # noqa: BLE001 - a page that changed its form must not stop the others
            refused = "403" in str(exc) or "429" in str(exc)
            with self._lock:
                n = self._fails[place] = self._fails.get(place, 0) + 1
                self._due[place if refused else key] = time.time() + (6 * 3600 if refused else min(6 * 3600, 300 * 4 ** (n - 1)))
            (log.warning if n == 1 else log.info)("Futures from %s: %s", place, exc)
        finally:
            with self._lock:
                self._busy.discard(key)
            self._save()

    def _read(self, key: str, c: Contract) -> None:
        found: dict[str, dict] = {}
        if key == "bme":
            found = read_bme(web_get(_BME + "DVSessionPrices", attempts=1).json())
        elif key.startswith("chain:"):
            q, rows = read_bme_chain(c.code, web_get(_BME + "DVFinancialUnderlyingDetails", params={"Ticker": c.code}, attempts=1).json())
            self.chains[c.symbol] = rows
            found = {c.symbol: q} if q else {}
        elif c.source == "eurex":
            found = self._eurex(c)
        elif c.source == "b3":
            found = read_b3(c, web_get(f"https://cotacao.b3.com.br/mds/api/v1/DerivativeQuotation/{c.code}", attempts=1).json())
        elif c.source == "singapore":
            found = read_singapore(c, web_get(f"https://api.sgx.com/derivatives/v1.0/contract-code/{c.code}", attempts=1, timeout=40).json())
        elif c.source == "india":
            found = read_india(c, web_get("https://www.nseindia.com/api/liveEquity-derivatives", params={"index": c.code}, attempts=1).json())
        elif c.source == "montreal":
            found = read_montreal(c, web_get("https://www.m-x.ca/en/trading/data/quotes", params={"symbol": f"{c.code}*"}, attempts=1).text)
        elif c.source == "taipei":
            found = read_taipei(c, web_get("https://openapi.taifex.com.tw/v1/DailyMarketReportFut", attempts=1, timeout=90).json())
        elif c.source == "hongkong":
            found = self._hongkong(c)
        with self._lock:
            for s, q in found.items():
                if q["regularMarketTime"] >= (self.quotes.get(s) or {}).get("regularMarketTime", 0):
                    self.quotes[s] = q

    def _hongkong(self, c: Contract) -> dict[str, dict]:
        day = datetime.now(ZoneInfo("Asia/Hong_Kong")) - timedelta(hours=18)                  # the report comes out in the evening
        for _ in range(6):
            if day.weekday() < 5:
                try:
                    page = web_get(f"https://www.hkex.com.hk/eng/stat/dmstat/dayrpt/{c.code}{day:%y%m%d}.htm", attempts=1).text
                    if found := read_hongkong(c, page):
                        return found
                except SourceError as exc:
                    if "404" not in str(exc):
                        raise
                time.sleep(2)
            day -= timedelta(days=1)
        return {}

    def _eurex(self, c: Contract) -> dict[str, dict]:
        """The last day that is complete.  The day itself only arrives at night."""
        number = EUREX_ID.get(c.code)
        if not number:
            return {}
        known, day = self.quotes.get(c.symbol) or {}, datetime.now(ZoneInfo("Europe/Berlin"))
        if day.hour < 22:
            day -= timedelta(days=1)
        while day.weekday() > 4:
            day -= timedelta(days=1)
        before = day - timedelta(days=3 if day.weekday() == 0 else 1)
        if known and datetime.fromtimestamp(known["regularMarketTime"], timezone.utc).date() >= day.date():
            return {}
        last = None
        for d in (day, before):
            reply = web_get(f"{_EUREX}{number}", params={"busdate": f"{d:%Y%m%d}", "filtertype": "overview"}, attempts=1).json()
            q, rows = read_eurex(c, reply | {"asked": f"{d:%d-%m-%Y}"})
            if q and last:                                           # the second answer is the day before the first
                before_row = next((r for r in rows if r["expiry"] == last["expiry"]), None)
                if before_row:
                    last |= _quote_move(last["regularMarketPrice"], before_row["last"])
                return {c.symbol: last}
            if q:
                last, self.chains[c.symbol] = q, rows
                if known.get("expiry") == q["expiry"] and datetime.fromtimestamp(known["regularMarketTime"], timezone.utc).date() == before.date():
                    return {c.symbol: q | _quote_move(q["regularMarketPrice"], known["regularMarketPrice"])}
            time.sleep(self.GAP["eurex"])
            self._last["eurex"] = time.time()
        return {c.symbol: last} if last else {}

    def _save(self) -> None:
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_json(self.path, {"quotes": self.quotes, "chains": self.chains, "due": {k: v for k, v in self._due.items() if v > time.time() + 1800}})
            except OSError as exc:
                log.info("Futures not kept: %s", exc)


def _quote_move(now: float, before: float) -> dict:
    return {"regularMarketPreviousClose": before, "regularMarketChange": now - before, "regularMarketChangePercent": (now / before - 1) * 100} if before else {}


def from_basis(future: dict, spot: dict) -> dict:
    """A future whose exchange gives one price a day, or that has not traded for a while, moved by what its index or share has done since.

    What a future costs over its asset (interest less dividends) changes slowly, so the same distance is kept.
    """
    price, at, ends = future.get("regularMarketPrice"), future.get("regularMarketTime") or 0, str(future.get("expiry") or "")
    now, when, close = spot.get("regularMarketPrice"), spot.get("regularMarketTime") or 0, spot.get("regularMarketPreviousClose")
    if not price or not now or not close or when < at + 1200 or ends and ends < date.today().isoformat()[:len(ends)]:
        return future
    ahead = (spot.get("gmtOffSetMilliseconds") or 0) / 1000
    then, today = (datetime.fromtimestamp(t + ahead, timezone.utc).date() for t in (at, when))
    sessions = sum((then + timedelta(days=n)).weekday() < 5 for n in range(1, (today - then).days + 1))
    if sessions > 1:
        return future                                                # what the asset was worth that day is no longer known here
    before = price if sessions else future.get("regularMarketPreviousClose")
    cost = price / future["spotClose"] if future.get("spotClose") else before / close if before else 0
    if not 0.93 < cost < 1.07 or not 0.75 < now / close < 1.3:
        return future
    out = {**future, "regularMarketPrice": now * cost, "regularMarketTime": int(when), "how": "basis", "officialPrice": price, "officialTime": at,
           "marketState": "REGULAR" if time.time() - when < 900 else spot.get("marketState") or "CLOSED"}
    if sessions:                                                     # the figures of another day
        for gone in ("regularMarketOpen", "regularMarketDayHigh", "regularMarketDayLow", "regularMarketVolume"):
            out.pop(gone, None)
    for name, pick in (("regularMarketDayHigh", max), ("regularMarketDayLow", min)):
        if out.get(name):
            out[name] = pick(out[name], out["regularMarketPrice"])
    return out | _quote_move(out["regularMarketPrice"], before or 0)
