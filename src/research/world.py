"""World events: economic dates, central banks, headlines and their usual effect.

Sources, all public and free:

* economic calendar  – Nasdaq's public calendar (consensus, previous, actual);
* central banks      – the Fed's and the ECB's own meeting calendars;
* headlines          – Google News RSS, which can be searched by date;
* company filings    – the SEC's list of filings (US companies only).

Nasdaq files every event under the *following* day and gives the hour in a
fixed UTC−5 clock.  ``day_shift`` checks that against the Fed's official dates,
so the correction switches itself off if the provider ever fixes it.

Nothing here states what happened from memory: every dated fact is fetched.
"""

from __future__ import annotations

import html
import json
import logging
import re
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ..i18n import T
from .fmt import comma
from .http import SourceError, web_get

log = logging.getLogger("ibex.research.world")

MADRID = ZoneInfo("Europe/Madrid")
CALENDAR_CLOCK = timezone(timedelta(hours=-5))
AHEAD, BEHIND = 35, 7                  # days of economic calendar kept


# ══════════════════════════════════════════════════════════════════════════
#  Which events matter, and how they usually work through to prices
# ══════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class Channel:
    """A route from a number to share prices.  *factor* links to exposure.py."""
    factor: str
    higher: str
    lower: str


RATES = Channel("rates",
                "Higher than expected tends to push interest rates up. That usually weighs on property, utilities and expensive growth "
                "shares, and helps banks earn more on their loans.",
                "Lower than expected tends to pull interest rates down. That usually helps property, utilities and expensive growth "
                "shares, and squeezes what banks earn on their loans.")
GROWTH = Channel("",
                 "Better than expected points to a stronger economy. That usually helps industry, banks, travel and shops, unless it "
                 "revives the fear of higher interest rates.",
                 "Worse than expected points to a weaker economy. That usually hurts industry, banks, travel and shops, and money moves "
                 "to food, health care and utilities.")
DECISION = Channel("rates",
                   "A higher rate or a tougher tone than expected usually hurts property, utilities and growth shares and helps banks.",
                   "A lower rate or a softer tone than expected usually helps property, utilities and growth shares and hurts banks.")
OIL = Channel("oil",
              "Less supply makes oil dearer. That usually helps oil producers and hurts airlines, transport and chemicals.",
              "More supply makes oil cheaper. That usually helps airlines, transport and chemicals and hurts oil producers.")


@dataclass(frozen=True)
class Kind:
    key: str
    countries: tuple[str, ...]
    names: tuple[str, ...]             # exact names in the calendar
    title: str
    what: str
    weight: int                        # 3 moves every market, 2 usually does, 1 sometimes
    channel: Channel


US, EU, ES = ("United States",), ("Euro Zone",), ("Spain",)
KINDS = [
    Kind("fed", US, ("Fed Interest Rate Decision",), "Fed interest rate decision", "The rate that steers borrowing costs in dollars, and with them share prices worldwide.", 3, DECISION),
    Kind("ecb", EU, ("ECB Interest Rate Decision",), "ECB interest rate decision", "The rate that steers mortgages, loans and deposits in euros.", 3, DECISION),
    Kind("us_cpi", US, ("CPI",), "US inflation (CPI)", "How fast prices rise in the US. The number the Fed watches most in public.", 3, RATES),
    Kind("us_jobs", US, ("Nonfarm Payrolls",), "US jobs report", "Jobs created in a month. The quickest reading of the US economy.", 3, RATES),
    Kind("us_pce", US, ("Core PCE Price Index",), "US inflation (core PCE)", "The Fed's own preferred measure of inflation.", 2, RATES),
    Kind("ez_cpi", EU, ("CPI",), "Euro area inflation", "The number that guides the ECB.", 2, RATES),
    Kind("es_cpi", ES, ("Spanish CPI",), "Spanish inflation", "Spain reports early, so it hints at the euro area figure.", 1, RATES),
    Kind("us_gdp", US, ("GDP",), "US economic growth (GDP)", "Growth of the largest economy, at a yearly rate.", 2, GROWTH),
    Kind("ez_gdp", EU, ("GDP",), "Euro area growth (GDP)", "Growth of the euro economy.", 2, GROWTH),
    Kind("es_gdp", ES, ("Spanish GDP",), "Spanish growth (GDP)", "Growth of the Spanish economy.", 1, GROWTH),
    Kind("us_ism", US, ("ISM Manufacturing PMI",), "US factory survey (ISM)", "Above 50 means factories are growing.", 2, GROWTH),
    Kind("us_services", US, ("ISM Non-Manufacturing PMI",), "US services survey (ISM)", "Above 50 means services, most of the economy, are growing.", 2, GROWTH),
    Kind("us_retail", US, ("Retail Sales",), "US retail sales", "How much Americans are spending in shops.", 2, GROWTH),
    Kind("ez_pmi", EU, ("HCOB Eurozone Composite PMI",), "Euro area business survey", "Above 50 means activity is growing.", 1, GROWTH),
    Kind("us_mood", US, ("Michigan Consumer Sentiment",), "US consumer mood", "How households feel about spending.", 1, GROWTH),
    Kind("cn_gdp", ("China",), ("GDP", "Chinese GDP"), "Chinese growth (GDP)", "Matters for metals, luxury goods and machinery.", 2, GROWTH),
    Kind("cn_pmi", ("China",), ("Manufacturing PMI", "Chinese Manufacturing PMI"), "Chinese factory survey", "Above 50 means factories are growing. Matters for metals and machinery.", 1, GROWTH),
    Kind("boj", ("Japan",), ("BoJ Interest Rate Decision",), "Bank of Japan decision", "Japanese investors own a lot of foreign debt, so a surprise can move rates elsewhere.", 2, DECISION),
    Kind("boe", ("United Kingdom",), ("BoE Interest Rate Decision",), "Bank of England decision", "Matters for Santander and Iberdrola, which earn a good part of their profit in the UK.", 1, DECISION),
    Kind("opec", ("United States", "Kuwait", "Saudi Arabia"), ("OPEC Meeting", "OPEC+ Meeting"), "OPEC meeting", "The oil producers agree how much to pump.", 2, OIL),
]
BY_KEY = {k.key: k for k in KINDS}
_BY_NAME = {(c, n): k for k in KINDS for c in k.countries for n in k.names}


@dataclass(frozen=True)
class Theme:
    key: str
    title: str
    query: str
    words: tuple[str, ...]             # a headline must contain one of these
    factor: str                        # "" when no price series stands for it
    how: str                           # the usual mechanism, in general terms
    gains: str
    loses: str


THEMES = [
    Theme("markets", "Stock markets", '("stock market" OR stocks OR "Wall Street" OR "S&P 500" OR Nasdaq OR "European shares")',
          ("stock", "shares", "wall street", "s&p", "nasdaq", "dow", "stoxx", "ftse", "dax", "nikkei", "market"), "",
          "Large markets tend to move together. A sharp fall in New York usually reaches Europe and Asia in the next session.",
          "Most shares when the mood improves", "Most shares when it sours, the riskiest first"),
    Theme("companies", "Company results and deals", '(earnings OR results OR takeover OR merger OR acquisition OR IPO) (shares OR stock)',
          ("earnings", "results", "profit", "revenue", "sales", "takeover", "merger", "acqui", "deal", "bid", "guidance", "dividend",
           "buyback", "ipo", "forecast"), "",
          "A share moves most on its own news: profit against forecasts, a change in guidance, a takeover bid or a large contract. "
          "Rivals often move with it.", "The company itself, and its rivals in the same industry", "The same, when the news disappoints"),
    Theme("economy", "Economy and jobs", '(GDP OR recession OR jobs OR unemployment OR "consumer spending" OR PMI OR "retail sales") economy',
          ("gdp", "recession", "jobs", "unemployment", "payroll", "pmi", "growth", "economy", "economic", "consumer", "retail",
           "manufacturing", "factory"), "",
          "Strong growth helps profits but can keep interest rates high; weak data does the opposite. Markets react to the surprise "
          "against the forecast, not to the figure itself.", "Banks, builders, shops and industry when growth is strong",
          "The same companies when growth weakens"),
    Theme("rates", "Interest rates and inflation", '("Federal Reserve" OR ECB OR inflation) "interest rates"',
          ("rate", "inflation", "fed", "ecb", "central bank"), "rates",
          "Profit that arrives far in the future is worth less when money costs more, so high-priced growth shares suffer most. "
          "Companies with a lot of debt pay more to refinance it.",
          "Banks and insurers, up to the point where borrowers stop paying", "Property, utilities, toll roads, expensive technology"),
    Theme("oil", "Oil and energy", 'oil price (Brent OR crude OR OPEC)', ("oil", "opec", "brent", "crude", "gas", "energy"), "oil",
          "Oil is income for producers and a cost for everyone who flies, ships or makes chemicals. A lasting rise also feeds inflation, "
          "and so interest rates.", "Oil and gas producers and their suppliers", "Airlines, cruise lines, transport, chemicals"),
    Theme("trade", "Tariffs and trade", 'tariffs (trade deal OR exports OR imports)', ("tariff", "trade", "export", "import", "duties"), "china",
          "A tariff is a tax on imports. Either the seller earns less or the buyer pays more. Companies that make goods in one country and "
          "sell them in another are hit first.", "Producers that make and sell at home", "Carmakers, machinery, clothing brands, electronics"),
    Theme("conflict", "Wars and security", '(war OR ceasefire OR sanctions) (markets OR stocks OR economy)',
          ("war", "ceasefire", "sanction", "attack", "peace", "missile", "conflict", "troops", "strike"), "oil",
          "Markets react mostly through energy prices and shipping routes, and the first reaction often fades. Defence budgets change more "
          "slowly and last longer.", "Defence, energy producers, cyber security", "Airlines, travel, companies with plants or sales in the region"),
    Theme("politics", "Politics and governments",
          '(election OR government OR budget OR Trump OR "European Commission" OR tax) (markets OR investors OR stocks)',
          ("election", "government", "budget", "trump", "president", "minister", "parliament", "congress", "commission", "vote", "tax",
           "shutdown", "regulat", "policy"), "",
          "Governments move prices through taxes, spending, debt and the rules of single industries. Uncertainty before a vote often "
          "weighs more than the result.", "Industries that receive spending or lighter rules", "Industries facing new taxes or tighter rules"),
    Theme("ai", "Artificial intelligence and chips", '("artificial intelligence" OR AI OR chips) (stocks OR spending OR shares)',
          ("ai", "chip", "artificial", "nvidia", "data center", "data centre", "semiconductor"), "chips",
          "A few companies are spending very large sums on data centres. That is income today for chip, power and building companies, and it "
          "only pays off if customers pay for the services later.", "Chips, data centres, power equipment, electricity",
          "Software and services that AI could replace, and the spenders if demand disappoints"),
    Theme("china", "China", 'China economy (growth OR exports OR stimulus OR consumers)', ("china", "chinese", "beijing", "yuan"), "china",
          "China is the largest buyer of metals and a major market for luxury goods, cars and machines.",
          "Miners, steel, luxury goods, machinery when it grows", "The same companies when it slows"),
    Theme("dollar", "The euro and the dollar", '(euro OR dollar) (currency OR "exchange rate" OR forex)',
          ("dollar", "euro", "currency", "currencies", "forex", "exchange rate"), "dollar",
          "A stronger dollar makes European goods cheaper abroad and lifts the euro value of profits earned in America. For US companies it "
          "does the opposite.", "European exporters and groups with large US sales", "US companies that sell abroad, and emerging markets"),
    Theme("spain", "Spain", '("Spanish economy" OR "Ibex 35" OR "Spanish banks" OR "Spanish government")',
          ("spain", "spanish", "ibex", "madrid", "iberia"), "",
          "The large IBEX companies earn much of their profit in Latin America, Britain and the US. Local news matters most for banks, "
          "builders, property and regulated utilities.", "Depends on the measure", "Depends on the measure"),
    Theme("commodities", "Gold, metals and food", '(gold OR copper OR silver OR lithium OR "iron ore" OR wheat OR commodities) prices',
          ("gold", "copper", "silver", "metal", "lithium", "iron ore", "wheat", "commodit", "aluminium", "aluminum", "nickel"), "",
          "Metal prices follow world industry, China above all, while gold rises when investors look for safety. Food and metal prices "
          "also feed inflation.", "Miners, steel and metal makers when prices rise", "Builders, carmakers and food companies that buy them"),
    Theme("crypto", "Bitcoin and crypto", '(bitcoin OR crypto OR cryptocurrency) (price OR market OR investors)',
          ("bitcoin", "crypto", "ether", "stablecoin", "blockchain", "btc"), "",
          "Bitcoin tends to move with the appetite for risk and with technology shares, with much larger swings.",
          "Crypto exchanges, miners and firms that hold bitcoin", "Little outside crypto itself"),
]


PER_THEME = 15                         # headlines kept for each theme
COMPANY_NEWS = 10                      # and for each company


# The same themes in the Spanish press: what to search and the words a headline must contain.
THEMES_ES = {
    "markets": ('(Bolsa OR "Wall Street" OR "Ibex 35" OR "bolsas europeas" OR Nasdaq OR "S&P 500")',
                ("bolsa", "ibex", "wall street", "nasdaq", "s&p", "dow jones", "dax", "stoxx", "mercado", "índice", "acciones", "parqué")),
    "companies": ('(resultados OR beneficio OR OPA OR fusión OR adquisición OR dividendo OR "salida a bolsa") (empresa OR acciones OR cotizada)',
                  ("resultados", "beneficio", "opa", "fusión", "adquisi", "dividendo", "ventas", "ingresos", "salida a bolsa", "ampliación",
                   "compra", "contrato", "previsiones")),
    "economy": ('(PIB OR recesión OR paro OR empleo OR PMI OR "confianza del consumidor" OR "ventas minoristas") economía -México -mexicanos -Argentina',
                ("pib", "recesión", "paro", "empleo", "pmi", "crecimiento", "economía", "consumo", "industria", "afiliación", "desempleo")),
    "politics": ('(elecciones OR Gobierno OR presupuestos OR Trump OR "Comisión Europea" OR impuestos) (mercados OR inversores OR bolsa) -México -mexicanos',
                 ("elecciones", "gobierno", "presupuesto", "trump", "presidente", "ministr", "congreso", "comisión", "impuesto", "fiscal",
                  "votación", "regulación")),
    "commodities": ('(oro OR cobre OR plata OR litio OR "materias primas" OR trigo) precio',
                    ("oro", "cobre", "plata", "metal", "litio", "materias primas", "trigo", "aluminio", "níquel")),
    "crypto": ("(bitcoin OR criptomonedas OR cripto) (precio OR mercado OR inversores)", ("bitcoin", "cripto", "ether", "stablecoin", "blockchain")),
    "rates": ('(BCE OR "Reserva Federal" OR inflación) "tipos de interés"', ("tipos", "inflación", "bce", "fed", "reserva federal", "ipc")),
    "oil": ("petróleo (precio OR Brent OR OPEP)", ("petróleo", "crudo", "brent", "opep", "gas", "energía")),
    "trade": ('aranceles ("Unión Europea" OR UE OR Bruselas OR China) -México -mexicanos', ("arancel", "comercio", "comercial", "exportaci", "importaci")),
    "conflict": ('(guerra OR "alto el fuego" OR sanciones) (petróleo OR bolsas OR mercados) -México',
                 ("guerra", "alto el fuego", "sancion", "ataque", "paz", "misil", "conflicto", "tropas", "tregua")),
    "ai": ('("inteligencia artificial" OR IA OR chips) (bolsa OR inversión OR acciones)',
           ("ia", "chip", "inteligencia artificial", "nvidia", "centros de datos", "semiconductor")),
    "china": ("China economía (crecimiento OR exportaciones OR estímulos)", ("china", "chino", "pekín", "yuan")),
    "dollar": ('"euro dólar" (cambio OR divisas OR cotización) -peso -pesos', ("dólar", "euro", "divisa", "tipo de cambio")),
    "spain": ('("Ibex 35" OR "economía española" OR "banca española")', ("ibex", "españ", "bolsa", "madrid")),
}


# ══════════════════════════════════════════════════════════════════════════
#  Headlines
# ══════════════════════════════════════════════════════════════════════════
TRUSTED = ("reuters", "bloomberg", "cnbc", "financial times", "wsj", "wall street journal", "bbc", "associated press", "ap news",
           "the new york times", "the guardian", "marketwatch", "barron", "the economist", "npr", "pbs", "cnn", "cbs news", "nbc news",
           "abc news", "al jazeera", "euronews", "el país", "el pais", "el mundo", "expansión", "cinco días", "politico", "axios", "fortune",
           "yahoo finance", "investing.com", "morningstar", "the washington post", "sky news", "france 24", "dw", "nikkei", "the hill",
           "oilprice.com", "usa today", "time magazine", "s&p global", "business insider", "forbes", "eleconomista", "el economista",
           "el confidencial", "el español", "invertia", "el periódico", "abc.es", "20minutos", "cope", "cadena ser", "europa press", "agencia efe", "la vanguardia", "la razón", "bolsamanía", "rtve", "swissinfo")
WEAK = ("motley fool", "seeking alpha", "zacks", "investorplace", "24/7 wall", "benzinga", "simply wall", "tipranks", "marketbeat",
        "stocktwits", "insider monkey", "tradingview", "gurufocus", "ad hoc news", "kalkine", "stock titan")
ROBOTS = ("traders union",)
# Football clubs and lotteries share names with companies: "Racing de Santander", "Lotería de Santander".
_SPORT = re.compile(r"\b(f[uú]tbol|football|soccer|laliga|la liga|jornada|partido|goles?|loter[ií]a|lottery|sorteo|scores|racing de|stats:)", re.I)                                              # price pages rewritten every day by a program
_FINANCE = re.compile(r"\b(shares?|stocks?|profits?|results?|earnings|revenues?|sales|deal|merger|takeover|bid|stake|acqui\w+|contracts?|orders?|"
                      r"guidance|forecasts?|outlook|targets?|dividend|buyback|upgrad\w+|downgrad\w+|analysts?|billion|million|bn|regulators?|lawsuit|"
                      r"probe|fine|ceo|chairman|chief|investors?|quarter\w*|plan|strike|tariffs?|rally|slump|surge\w*|plunge\w*|sink\w*|jump\w*|"
                      r"acci(ón|ones)|bolsa|benefici\w+|ganancias?|resultados|ventas|ingresos|dividendo|opa|ibex|millones|analistas|objetivo|contrato|previsiones|perspectivas|facturación|pérdidas|trimestre|inversores|cotiza\w*|fusión|adquisición|aranceles)\b|[€$£]", re.I)
_UP = re.compile(r"\b(rise|rises|rose|rising|higher|outperforms?|jumps?|rally|rallies|surges?|soars?|gains?|climbs?|rebounds?|up|highs?|advance\w*|"
                 r"suben?|subidas?|disparan?|repuntan?|avanzan?|rebotan?|al alza|máximos?|escalan?|(raises?|lifts?|hikes?)\b.{0,50}\b(targets?|forecasts?|guidance|outlook)|elevan?)\b")
_DOWN = re.compile(r"\b(falls?|fell|falling|underperforms?|drops?|lower|slumps?|plunges?|tumbles?|sinks?|slides?|dips?|sell-?off|down|retreats?|slips?|lows?|wipeout|loss\w*|"
                   r"declin\w+|rout|caen?|caídas?|bajan?|desplom\w+|hunden?|pierden?|retroceden?|ceden?|a la baja|mínimos?|cuts?\b.{0,50}\b(targets?|forecasts?|guidance|outlook)|rebajan?|recortan?)\b")
_PAGE = re.compile(r"options? chain|major holders|acciones e información|stock options|interactive (stock )?chart|stock chart|stock price, news|quotes? (&|and) (news|history)|\b(put|call) \(|"
                   r"\| quotes|share price and news|historical prices|price history|^form 4\b|stock forecasts?$|cotización e historial|precio de las acciones, noticias|when compared to competitors|stock performance compared|"
                   r"gráfico interactivo|precios? (de (la|el|los) |del )?(gasolina|gasóleo|diésel|luz|carburantes?)\b.{0,25}\bhoy\b|consult[ae] los precios|share price \w+ 20\d\d|seasonal returns|stock price and data|stock forecast (&|and)|\bfair value (lift|cut|on|estimate)|(below|above|near) fair value|cómo (comprar|cobrar)l[ao]s?\b|^¿cuándo paga dividendo|^otra información relevante$|^hechos relevantes de iic|"
                   r"\bacs (technologies|publications|nano|omega|catalysis|central science|energy letters)|predicción del precio|pronóstico del precio|price (forecast|prediction)s?\b.{0,20}20\d\d|análisis técnico de las? acci|^acciones de .{2,40} hoy:|\b(soporte|resistencia|support|resistance) (de|en|at|of) (€ ?\d|\d[\d.,]* ?€)", re.I)          # quote pages, not articles
_WEEKDAY = re.compile(r"\b((?:mon|tues|wednes|thurs|fri)day|lunes|martes|miércoles|jueves|viernes)\b")
_WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "lunes": 0, "martes": 1, "miércoles": 2, "jueves": 3, "viernes": 4}
_OPINION = re.compile(r"\?$|\b(should you|buy now|best stocks?|stocks? to (buy|watch)|prediction|predicts?|could soar|millionaire|"
                      r"smartest|here's why|stock picks?|top \d+|seasonal|current price of|meet my|price target|what to (know|expect)|opinion|fair value|how to|etfs?|funds?|we (still )?like|(top|best|undervalued|dividend|growth|value)\b.{0,25}\bstocks?|great option|value stocks|dividend stocks|"
                      r"mejores (acciones|valores|fondos)|precio objetivo|en qué invertir|deberías?|qué esperar|opinión|cómo invertir|horóscopo)\b|^\d+ ", re.I)


_INSIDER = re.compile(r"\binsiders?\b|\b(ceo|cfo|coo|director\w*|directiv\w+|consejer\w+|president\w*|officer|chairman|trust)\b.{0,60}\b(vendi?[óe]|sells?|sold|buys?|bought|compra)\b.{0,40}(\$|dólares|acciones|shares|stock)", re.I)
_FAR = re.compile(r"\b(bolivia\w*|cuban?[oa]?s?|paraguay\w*|uruguay\w*|honduras|nicaragua|guatemala|ecuador\w*|panamá|costa rica|república dominicana|el salvador)\b|bolivia", re.I)
_BROKEN = re.compile("[ÃÂ][\u0080-\u00bf\u0192\u201c\u201d\u2018-\u2022]|â€")


def is_article(title: str) -> bool:
    """False for the quote and option pages that news searches also return."""
    return bool(title) and not _PAGE.search(title)


def names_company(title: str, words: tuple[str, ...]) -> bool:
    """Does the headline name the company?  With a capital letter: an "historia colonial" is not about Colonial."""
    flat = fold(title)
    for word in map(fold, words):
        for hit in re.finditer(rf"\b{re.escape(word)}", flat):
            if word in _SMALL_LETTERS or len(flat) != len(title) or not title[hit.start()].islower():
                if word not in _ALSO_WORDS or (hit.start() == 0 and word != "ventas") or _AS_COMPANY.match(flat[hit.end():]) or _OF_COMPANY.search(flat[:hit.start()]):
                    return True
    return False


def is_business(title: str) -> bool:
    return bool(_FINANCE.search(title))


def mend(text: str) -> str:
    """Some papers publish accents decoded twice: "exigiÃ³" is "exigió"."""
    if _BROKEN.search(text):
        for code in ("cp1252", "latin-1"):
            try:
                return text.encode(code).decode("utf-8")
            except UnicodeError:
                continue
    return text


def search_headlines(query: str, start: date | None = None, end: date | None = None, recent_days: int | None = None,
                     spanish: bool = False) -> list[dict]:
    """Headlines for a search, optionally inside a range of dates (both included)."""
    if start:
        query += f" after:{start.isoformat()} before:{(end or start).isoformat()}"
    elif recent_days:
        query += f" when:{recent_days}d"
    text = web_get("https://news.google.com/rss/search", params={
        "q": query, **({"hl": "es", "gl": "ES", "ceid": "ES:es"} if spanish else {"hl": "en-US", "gl": "US", "ceid": "US:en"})}).text
    if "<!DOCTYPE" in text[:500] or "<!ENTITY" in text:           # a feed never needs these; refuse anything odd
        raise SourceError("news.google.com sent an unexpected document")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise SourceError(f"news.google.com sent an unreadable feed ({exc})") from exc
    out = []
    for item in root.iter("item"):
        title, link = mend((item.findtext("title") or "").strip()), (item.findtext("link") or "").strip()
        source = (item.findtext("source") or "").strip()
        if source and title.endswith(f" - {source}"):
            title = title[: -len(source) - 3].strip()
        try:
            when = parsedate_to_datetime(item.findtext("pubDate") or "").timestamp()
        except (TypeError, ValueError):
            continue
        if title and link.startswith("https://"):
            out.append({"title": title, "link": link, "source": source, "time": when})
    return out


def fold(text: str) -> str:
    """Lower case without accents: "Telefónica" and "Telefonica" are the same company."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def _tokens(title: str) -> set[str]:
    return {w for w in re.findall(r"\w+", title.lower()) if len(w) > 3}


def same_story(one: str, other: str) -> bool:
    """Half of the long words of the shorter headline are in the other."""
    a, b = _tokens(one), _tokens(other)
    return len(a & b) >= 0.5 * max(min(len(a), len(b)), 1)


def pick_headlines(items: list[dict], words: tuple[str, ...] = (), count: int = 3, finance: bool = False,
                   day: date | None = None, move: float = 0.0) -> list[dict]:
    """The most reliable, on-topic and distinct headlines, best first.

    *finance* also demands a business word, so that a search for Santander does
    not return its football matches.  With *day* and *move*, headlines of that
    day come first and those that describe the opposite move are dropped.
    """
    scored = []
    for position, item in enumerate(items):
        low, source, flat = item["title"].lower(), item["source"].lower(), fold(item["title"])
        if any(r in source for r in ROBOTS):
            continue
        hit = not words or (names_company(item["title"], words) if finance else any(re.search(rf"\b{re.escape(fold(w))}", flat) for w in words))
        if not hit or not is_article(low) or (finance and (not is_business(item["title"]) or _SPORT.search(low))):
            continue
        if move and _INSIDER.search(low):
            continue                                   # a director's sale is rarely why a price jumped
        if move and (_UP if move < 0 else _DOWN).search(low) and not (_DOWN if move < 0 else _UP).search(low):
            continue
        named = _WEEKDAY.search(low)
        if day and named and day.weekday() != _WEEKDAYS[named.group(1)]:
            continue                                   # about the session before or after
        score = -1.0 if day and datetime.fromtimestamp(item["time"], MADRID).date() > day else 0.0
        score += (3 if any(s in source for s in TRUSTED) else 0) - (3 if any(s in source for s in WEAK) else 0)
        score -= (3.5 if _OPINION.search(item["title"]) else 0) + (3 if _FAR.search(f"{low} {source}") else 0) + position * 0.02
        scored.append((score, position, item))
    chosen: list[dict] = []
    for score, _, item in sorted(scored, key=lambda x: (-x[0], x[1])):
        if score > -2.5 and not any(same_story(item["title"], c["title"]) for c in chosen):
            chosen.append(item)
        if len(chosen) == count:
            break
    return chosen


# ══════════════════════════════════════════════════════════════════════════
#  Central banks and the economic calendar
# ══════════════════════════════════════════════════════════════════════════
def fed_dates() -> list[str]:
    """Decision days (the second day of each scheduled meeting), past and future."""
    from bs4 import BeautifulSoup
    page = BeautifulSoup(web_get("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm").text, "html.parser")
    out = []
    for panel in page.select(".panel"):
        year = re.search(r"(20\d\d)\s+FOMC Meetings", panel.get_text(" ", strip=True)[:60])
        if not year:
            continue
        for row in panel.select(".fomc-meeting"):
            month, days = row.select_one(".fomc-meeting__month"), row.select_one(".fomc-meeting__date")
            if not month or not days or "(" in days.get_text():       # "(notation vote)", "(cancelled)"
                continue
            last = re.findall(r"\d+", days.get_text())
            name = month.get_text(strip=True).split("/")[-1][:3]
            try:
                out.append(datetime.strptime(f"{year[1]} {name} {last[-1]}", "%Y %b %d").date().isoformat())
            except (ValueError, IndexError):
                continue
    if not out:
        raise SourceError("the Fed's calendar has changed its layout")
    return sorted(out)


def ecb_dates() -> list[str]:
    """Days of the ECB's rate decisions still to come."""
    from bs4 import BeautifulSoup
    page = BeautifulSoup(web_get("https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html").text, "html.parser")
    out = []
    for dt in page.select("dt"):
        text = dt.find_next_sibling("dd")
        if text and "monetary policy meeting" in text.get_text() and "non-monetary" not in text.get_text() and "Day 2" in text.get_text():
            try:
                out.append(datetime.strptime(dt.get_text(strip=True), "%d/%m/%Y").date().isoformat())
            except ValueError:
                continue
    if not out:
        raise SourceError("the ECB's calendar has changed its layout")
    return sorted(out)


def _raw_day(day: date) -> list[dict]:
    data = web_get("https://api.nasdaq.com/api/calendar/economicevents", params={"date": day.isoformat()}, accept="application/json").json()
    return ((data or {}).get("data") or {}).get("rows") or []


def day_shift(fed: list[str], today: date) -> tuple[int, bool]:
    """How many days late the calendar files its events, and whether that was verified."""
    past = [date.fromisoformat(d) for d in fed if date.fromisoformat(d) < today]
    for official in past[-1:]:
        for shift in (1, 0):
            if any(r.get("eventName") == "Fed Interest Rate Decision" for r in _raw_day(official + timedelta(days=shift))):
                return shift, True
    return 1, False


def _clean(value) -> str:
    text = html.unescape(str(value or "")).replace("\xa0", " ").strip()
    return "" if text in ("", "-") else text


def _size(text: str) -> float:
    found = re.search(r"-?[\d.]+", text.replace(",", ""))
    return abs(float(found[0])) if found and found[0] not in (".", "-") else 0.0


def economic_day(day: date, shift: int) -> list[dict] | None:
    """The events of one day that matter for shares, in Madrid time; None when the calendar has nothing at all."""
    best: dict[str, dict] = {}
    rows = _raw_day(day + timedelta(days=shift))
    if not rows:
        return None
    for r in rows:
        kind = _BY_NAME.get((r.get("country"), r.get("eventName")))
        if kind is None:
            continue
        hour = re.match(r"(\d\d):(\d\d)$", str(r.get("gmt") or ""))
        moment = (datetime(day.year, day.month, day.day, int(hour[1]), int(hour[2]), tzinfo=CALENDAR_CLOCK).astimezone(MADRID)
                  if hour else None)
        event = {"key": kind.key, "date": (moment.date() if moment else day).isoformat(), "time": f"{moment:%H:%M}" if moment else "",
                 "actual": _clean(r.get("actual")), "consensus": _clean(r.get("consensus")), "previous": _clean(r.get("previous"))}
        # Some figures come twice, for the month and for the year.  Keep the one analysts forecast;
        # if both have a forecast (inflation), the yearly figure is the larger.
        old = best.get(kind.key)
        rank = lambda e: (bool(e["consensus"]), max(_size(e["previous"]), _size(e["consensus"])))      # noqa: E731
        if old is None or rank(event) > rank(old):
            best[kind.key] = event
    return list(best.values())


# ══════════════════════════════════════════════════════════════════════════
#  Days that moved prices
# ══════════════════════════════════════════════════════════════════════════
def big_days(close: pd.Series, count: int = 8, days: int = 252) -> pd.Series:
    """The largest daily moves of the last year, as {date: move}, newest first."""
    move = close.dropna().pct_change().iloc[-days:].dropna()
    if len(move) < 60:
        return pd.Series(dtype=float)
    return move[move.abs().nlargest(count).index].sort_index(ascending=False)


def sector_moves(closes: pd.DataFrame, pool: pd.DataFrame, day: pd.Timestamp) -> pd.Series:
    """Median move of each sector on one day, worst first."""
    names = [t for t in pool.index if t in closes]
    recent = closes[names].loc[:day].iloc[-8:].ffill()
    if len(recent) < 2 or recent.index[-1] != day:
        return pd.Series(dtype=float)
    move = (recent.iloc[-1] / recent.iloc[-2] - 1).dropna()
    grouped = move.groupby(pool["sector"].reindex(move.index))
    return grouped.median()[grouped.size() >= 3].sort_values()


def unusual_days(close: pd.Series, index: pd.Series, count: int = 8, days: int = 252) -> pd.DataFrame:
    """Days when a share moved far more than its market explains.

    Columns: move, market, extra.  *extra* removes beta × the index move; a day
    counts when *extra* is at least 2.5 times its usual size.
    """
    r = pd.concat([close, index], axis=1, keys=["share", "index"]).dropna().pct_change().dropna().iloc[-2 * days:]
    if len(r) < 120 or r["index"].var() == 0:
        return pd.DataFrame(columns=["move", "market", "extra"])
    beta = float(np.clip(r["share"].cov(r["index"]) / r["index"].var(), -0.5, 3))
    extra = r["share"] - beta * r["index"]
    usual = float(1.4826 * (extra - extra.median()).abs().median())
    out = pd.DataFrame({"move": r["share"], "market": r["index"], "extra": extra}).iloc[-days:]
    out = out[out["extra"].abs() >= max(2.5 * usual, 0.02)]
    return out.loc[out["extra"].abs().nlargest(count).index].sort_index(ascending=False)


# ══════════════════════════════════════════════════════════════════════════
#  US company filings
# ══════════════════════════════════════════════════════════════════════════
FILING_ITEMS = {"2.02": "results published", "1.01": "major contract signed", "1.02": "major contract ended", "2.01": "purchase or sale completed",
                "2.05": "restructuring announced", "2.06": "large write-down", "4.02": "past accounts corrected", "5.02": "change of directors or executives",
                "1.05": "cyber attack disclosed", "3.01": "stock exchange notice", "5.01": "change of control"}


def us_filings(cik: str | int) -> list[dict]:
    """8-K filings with a meaning: {date, after_close, what, link}."""
    data = web_get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json").json()
    r = (data.get("filings") or {}).get("recent") or {}
    out = []
    for form, filed, accepted, items, number, page in zip(*(r.get(k, []) for k in (
            "form", "filingDate", "acceptanceDateTime", "items", "accessionNumber", "primaryDocument"))):
        if form != "8-K":
            continue
        what = [FILING_ITEMS[i] for i in str(items).split(",") if i in FILING_ITEMS]
        if what:
            moment = datetime.fromisoformat(str(accepted).replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York"))
            out.append({"date": moment.date().isoformat() if moment else filed, "after_close": moment.hour >= 16, "what": what,
                        "link": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{number.replace('-', '')}/{page}"})
    return out


def reaction_day(filing: dict, sessions: pd.DatetimeIndex) -> pd.Timestamp | None:
    """The first session that could react to a filing."""
    day = pd.Timestamp(filing["date"])
    at = sessions.searchsorted(day, side="right" if filing["after_close"] else "left")
    return sessions[at] if at < len(sessions) else None


def results_moves(filings: list[dict], close: pd.Series, count: int = 8) -> pd.Series:
    """Price move on each of the last results days, newest first."""
    move, out = close.dropna().pct_change(), {}
    for f in filings:
        if "results published" in f["what"]:
            day = reaction_day(f, move.index)
            if day is not None and np.isfinite(move[day]):
                out[day] = float(move[day])
    return pd.Series(out, dtype=float).sort_index(ascending=False).iloc[:count]


# ══════════════════════════════════════════════════════════════════════════
#  Background collector
# ══════════════════════════════════════════════════════════════════════════
class WorldData:
    """Keeps the world data fresh in its own thread; readers never wait."""

    def __init__(self, store, status):
        self.store, self.status = store, status
        self._lock = threading.Lock()
        self.loaded_at = self._wiki_rest = 0.0

    # ── reading ──────────────────────────────────────────────────────────
    def get(self, key: str, default):
        item = self.store.get(f"world:{key}")
        return item[0] if item else default

    def events(self, start: date, end: date) -> pd.DataFrame:
        """Economic events between two dates, plus later central-bank meetings."""
        rows = [e for body, _ in self.store.load_prefix("world:day:").values() for e in body]
        have = {(e["key"], e["date"]) for e in rows}
        for key in ("fed", "ecb"):
            for day in self.get(f"{key}_dates", []):
                if (key, day) not in have:
                    rows.append({"key": key, "date": day, "time": "20:00" if key == "fed" else "14:15", "actual": "", "consensus": "", "previous": ""})
        d = pd.DataFrame(rows, columns=["key", "date", "time", "actual", "consensus", "previous"]).drop_duplicates(["key", "date"])
        d = d[d["key"].isin(BY_KEY)]
        for c in ("actual", "consensus", "previous"):
            d[c] = [T(x, comma(x)) if x else "" for x in d[c]]                  # "3.7%" reads "3,7%" in Spanish
        d["day"] = pd.to_datetime(d["date"])
        d["title"], d["weight"] = d["key"].map(lambda k: BY_KEY[k].title), d["key"].map(lambda k: BY_KEY[k].weight)
        return d[d["day"].between(pd.Timestamp(start), pd.Timestamp(end))].sort_values(["day", "time"], ignore_index=True)

    def theme_news(self, key: str, spanish: bool = False) -> list[dict]:
        return (self.get(f"theme-es:{key}", []) if spanish else []) or self.get(f"theme:{key}", [])

    def top_stories(self, spanish: bool = False, count: int = 5) -> list[dict]:
        """One headline per theme, the newest from a well-known source, newest first."""
        picks = []
        for theme in THEMES:
            news = self.theme_news(theme.key, spanish)
            known = [n for n in news if any(s in n["source"].lower() for s in TRUSTED)]
            picks += [n for n in (known or news)[:1] if n["link"] not in {p["link"] for p in picks}]
        return sorted(picks, key=lambda n: -n["time"])[:count]

    # ── collecting ───────────────────────────────────────────────────────
    def _stale(self, key: str, hours: float) -> bool:
        item = self.store.get(f"world:{key}")
        return item is None or time.time() - item[1] > hours * 3600

    def refresh(self) -> None:
        """Start a background pass unless one is running."""
        if self._lock.acquire(blocking=False):
            threading.Thread(target=self._pass, name="world-data", daemon=True).start()

    def _pass(self) -> None:
        try:
            self.collect()
            self.status.errors.pop("events", None)
        except Exception as exc:  # noqa: BLE001 - shown in the data status
            log.warning("World data refresh failed: %s", exc)
            self.status.errors["events"] = str(exc)[:200]
        finally:
            self.loaded_at = time.time()
            self._lock.release()

    def collect(self) -> None:
        today, problems = datetime.now(MADRID).date(), []

        def attempt(key: str, hours: float, fetch) -> None:
            if self._stale(key, hours):
                try:
                    self.store.put(f"world:{key}", fetch())
                except (SourceError, ValueError, KeyError) as exc:
                    problems.append(f"{key}: {exc}")

        attempt("fed_dates", 72, fed_dates)
        attempt("ecb_dates", 72, ecb_dates)
        attempt("shift", 24 * 7, lambda: list(day_shift(self.get("fed_dates", []), today)))
        shift = int(self.get("shift", [1, False])[0])
        jobs = []
        for offset in range(-BEHIND, AHEAD + 1):
            day = today + timedelta(days=offset)
            if day.weekday() < 5:
                hours = 24 * 365 if offset < -2 else 1 / 6 if offset == 0 else 1 if offset < 0 else 8 if offset <= 7 else 24
                key = f"day:{day.isoformat()}"
                known = self.get(key, [])              # the calendar sometimes empties a day for a while: keep what it said
                if not known and offset <= 7:
                    hours = min(hours, 3)
                jobs.append((key, hours, lambda d=day, k=known: k if (found := economic_day(d, shift)) is None else found))
        for theme in THEMES:
            jobs.append((f"theme:{theme.key}", 0.5, lambda t=theme: sorted(
                pick_headlines(search_headlines(t.query, recent_days=10), t.words, PER_THEME), key=lambda x: -x["time"])))
            jobs.append((f"theme-es:{theme.key}", 0.5, lambda q=THEMES_ES[theme.key]: sorted(
                pick_headlines(search_headlines(q[0], recent_days=10, spanish=True), q[1], PER_THEME), key=lambda x: -x["time"])))
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda job: attempt(*job), jobs))
        if problems:
            raise SourceError("; ".join(problems[:3]))

    # ── dated headlines, fetched when a page asks ────────────────────────
    def headlines_on(self, searches: list[tuple[str, tuple[str, ...], bool]], day: date, count: int = 3, finance: bool = False,
                     move: float = 0.0) -> list[dict]:
        """Headlines of a past day and the next one.  Old days are kept for good.

        *searches* are tried in turn until one finds something: (query, words, in the Spanish press?).
        """
        key = f"news11:{'|'.join(('es ' if spanish else '') + q for q, _, spanish in searches)}:{day.isoformat()}"        # the same name is searched in both presses
        old = self.store.get(f"world:{key}")
        settled = (datetime.now(MADRID).date() - day).days > 5
        if old and (settled or time.time() - old[1] < (0.5 if day == datetime.now(MADRID).date() else 3) * 3600):
            return old[0]
        try:
            found: list[dict] = []
            for query, words, spanish in searches:
                found = pick_headlines(search_headlines(query, day, day + timedelta(days=1), spanish=spanish), words, count, finance, day, move)
                if found:
                    break
        except SourceError:
            return old[0] if old else []
        self.store.put(f"world:{key}", found)
        return found

    def company_headlines(self, name: str, days: list[tuple[date, float]], local: bool = False, spanish: bool = False) -> list[list[dict]]:
        return self.headlines_for([(name, d, move, local) for d, move in days], spanish)

    def headlines_for(self, moves: list[tuple[str, date, float, bool]], spanish: bool = False) -> list[list[dict]]:
        """Headlines for (company, day, move, is it Spanish?), each on its own day.

        The reader's language comes first.  A Spanish company gets both presses, another one
        the Spanish press only when the reader wants Spanish.
        """
        def one(item: tuple[str, date, float, bool]) -> list[dict]:
            name, day, move, local = item
            searches = [(*company_query(name), False)]
            if local or spanish:
                searches.insert(0 if spanish else 1, (*company_query(name, True), True))
            return self.headlines_on(searches, day, 2, True, move)
        with ThreadPoolExecutor(8) as pool:
            return list(pool.map(one, moves))

    def recent_headlines(self, name: str) -> list[dict]:
        """The last month of one company in the Spanish press, newest first."""
        query, words = company_query(name, True)
        return sorted(pick_headlines(search_headlines(query, recent_days=30, spanish=True), words, 12, True), key=lambda x: -x["time"])

    def company_news(self, ticker: str, name: str, local: bool = False, spanish: bool = False, hours: float = 3) -> dict:
        """The last two weeks of one company, newest first: {"en": [...], "es": [...]}.

        US shares come from Yahoo's news for the ticker, Spanish ones from Google News (Yahoo hardly
        knows them).  *spanish* adds the Spanish press for a foreign company.  Kept *hours* hours.
        """
        key = f"cnews:{ticker}"
        old = self.store.get(f"world:{key}")
        if old and time.time() - old[1] < hours * 3600:
            return old[0]
        query, words = company_query(name)
        out, failed = {"en": [], "es": []}, False
        found: list[dict] = []
        if not local:                                      # Yahoo's own news for the ticker first: it knows US shares well
            try:
                from .yahoo import yahoo_json
                data = yahoo_json("https://query2.finance.yahoo.com/v1/finance/search", {"q": ticker, "quotesCount": 0, "newsCount": 25, "enableFuzzyQuery": "false"})
                found = [{"title": n.get("title") or "", "link": n.get("link") or "", "source": n.get("publisher") or "", "time": int(n.get("providerPublishTime") or 0)}
                         for n in data.get("news") or [] if str(n.get("link", "")).startswith("http")]
            except (SourceError, ValueError, KeyError) as exc:
                log.info("No Yahoo news for %s: %s", ticker, exc)
                failed = True
        try:
            found += search_headlines(query, recent_days=21)
        except SourceError as exc:
            log.info("No news for %s: %s", ticker, exc)
            failed = True
        out["en"] = pick_headlines(found, words, COMPANY_NEWS, True)
        if local or spanish:
            try:
                query, local_words = company_query(name, True)
                out["es"] = pick_headlines(search_headlines(query, recent_days=21, spanish=True), local_words, COMPANY_NEWS, True)
            except SourceError as exc:
                log.info("No Spanish news for %s: %s", ticker, exc)
                failed = True
        out = {k: sorted(v or (old[0].get(k, []) if old else []), key=lambda n: -n["time"]) for k, v in out.items()}
        if not failed:                                     # after a refusal the next build asks again
            self.store.put(f"world:{key}", out)
        return out

    def about(self, name: str, local: bool = False) -> dict:
        """What the company does, in Spanish, from Wikipedia; {} when no article is clearly about it."""
        if name in _collected():
            return _collected()[name]                     # "own": our summary of the company's description
        key = f"about-es:{name}"
        old = self.store.get(f"world:{key}")
        if old and time.time() - old[1] < (90 if old[0] else 20) * 86400 or time.time() < self._wiki_rest:
            return old[0] if old else {}
        try:
            found = spanish_article(name, local)
        except (SourceError, ValueError) as exc:
            log.info("Wikipedia had no answer for %s: %s", name, exc)
            self._wiki_rest = time.time() + 300                    # it limits searches per minute: leave it alone for a while
            return old[0] if old else {}
        self.store.put(f"world:{key}", found)
        return found

    def market_headlines(self, symbol: str, days: list[tuple[date, float]], spanish: bool = False) -> list[list[dict]]:
        """Why a market moved; a wider search fills in when the first finds little."""
        def one(item: tuple[date, float]) -> list[dict]:
            d, move = item
            found: list[dict] = []
            for query, words in (MARKET_QUERY_ES[symbol] if spanish else []) + MARKET_QUERY[symbol]:
                local = (query, words) in MARKET_QUERY_ES[symbol]
                found += [n for n in self.headlines_on([(query, words, local)], d, 3, False, move) if n["link"] not in {f["link"] for f in found}]
                if len(found) >= 2:
                    break
            return found[:3]
        with ThreadPoolExecutor(6) as pool:
            return list(pool.map(one, days))

    def filings(self, cik) -> list[dict]:
        key = f"filings2:{int(cik)}"
        if self._stale(key, 12):
            try:
                self.store.put(f"world:{key}", us_filings(cik))
            except (SourceError, ValueError, KeyError) as exc:
                log.info("Filings for %s unavailable: %s", cik, exc)
        return self.get(key, [])


_US_WORDS = ("stock", "wall street", "dow", "s&p", "nasdaq")
MARKET_QUERY = {"^IBEX": [('"Ibex 35"', ("ibex", "spain stocks", "spanish", "european", "stoxx")),
                          ('(European shares OR European stocks OR STOXX)', ("european", "europe", "stoxx", "stocks", "markets"))],
                "^GSPC": [('(stocks OR "Wall Street") (S&P OR Dow)', _US_WORDS)],
                "^NDX": [('(stocks OR "Wall Street") (Nasdaq OR tech)', (*_US_WORDS, "tech"))]}
MARKET_QUERY_ES = {"^IBEX": [('"Ibex 35"', ("ibex", "bolsa española", "bolsas europeas"))],
                   "^GSPC": [('"Wall Street" (bolsa OR cierre OR S&P)', ("wall street", "s&p", "dow", "bolsa de nueva york"))],
                   "^NDX": [('("Wall Street" OR Nasdaq) (tecnológicas OR Nasdaq)', ("wall street", "nasdaq", "tecnológicas"))]}


# What the press calls a company when it is not the start of its name.
_KNOWN_AS = {
    "international airlines group": ("IAG",), "inmobiliaria colonial": ("Colonial",), "redeia": ("Red Eléctrica",), "acs": ("ACS",),
    "advanced micro devices": ("AMD",), "bank of america": ("BofA",), "general motors": ("GM",), "united parcel service": ("UPS",),
    "johnson & johnson": ("J&J",), "procter & gamble": ("P&G",), "space exploration technologies": ("SpaceX",), "at&t": ("AT&T",),
    "berkshire hathaway": ("Berkshire",), "international business machines": ("IBM",), "goldman sachs": ("Goldman",), "walt disney": ("Disney",),
    "eli lilly": ("Lilly",), "wells fargo": ("Wells Fargo",), "estée lauder": ("Estee Lauder",), "american international group": ("AIG",),
    "truist financial": ("Truist",), "public service enterprise": ("PSEG",), "american electric power": ("AEP",), "cvs health": ("CVS",),
    "ge aerospace": ("GE Aerospace",), "ge healthcare": ("GE HealthCare",), "ge vernova": ("GE Vernova",), "te connectivity": ("TE Connectivity",),
    "on semiconductor": ("onsemi",), "fidelity national information services": ("FIS",), "news": ("News Corp",), "meliá hotels": ("Meliá",),
    "amadeus it": ("Amadeus",), "cellnex telecom": ("Cellnex",), "laboratorios rovi": ("Rovi",), "banco sabadell": ("Sabadell",), "puig brands": ("Puig",)}
# Names that are also words, people or towns: "Land Strategy Hit Earnings" is not about Strategy.
_ALSO_WORDS = {"alexandria", "apollo", "arch", "archer", "arthur", "ball", "block", "bloom", "cadence", "camden", "cardinal", "carnival", "carrier", "coherent", "corning",
               "dominion", "dover", "duke", "eaton", "edison", "edwards", "emerson", "everest", "expand", "ferguson", "flex", "ford", "fox", "franklin", "globe", "hartford",
               "hilton", "horton", "hunt", "intercontinental", "intuitive", "jacobs", "marathon", "marsh", "mosaic", "oracle", "otis", "parker", "phillips", "pinnacle",
               "progressive", "prudential", "quest", "ralph", "raymond", "regency", "regions", "republic", "robinson", "rockwell", "rollins", "roper", "ross", "smith",
               "southern", "strategy", "target", "thomson", "tractor", "travelers", "tyler", "tyson", "ventas", "visa", "vulcan", "waste", "waters", "willis", "wynn"}
_AS_COMPANY = re.compile(r"(['’]s?)?(\s*\([^)]*\))?,?\s+(stocks?|shares?|inc|corp|plc|co|group|earnings|profits?|results?|revenues?|ceo|reports?|posts?|beats?|miss(es)?|raises?|cuts?|"
                         r"lifts?|warns?|says?|to|unveils?|sees?|wins?|plans?|agrees?|buys?|sells?|acquires?|rises?|jumps?|soars?|surges?|gains?|climbs?|falls?|drops?|sinks?|"
                         r"plunges?|tumbles?|slides?|slumps?|sube|cae|baja|gana|pierde|presenta|anuncia|compra|vende|repunta|se (dispara|hunde|desploma))\b")
_OF_COMPANY = re.compile(r"\b(acciones|accion|titulos|resultados|beneficios?|cotizacion) de $")
SURNAMES = {"puig", "colonial", "ford", "dell", "hershey", "morgan stanley"}                 # also people, towns or sports clubs
_SMALL_LETTERS = {"lululemon", "onsemi", "ebay"}                         # they write their own name like this
_PREFIX = {"the", "banco", "grupo", "laboratorios", "inmobiliaria"}
# First words that say little alone: "American" needs "Express" after it.
_COMMON = {"advanced", "air", "align", "american", "analog", "applied", "automatic", "bank", "best", "boston", "brown", "capital", "charles", "charter", "church",
           "citizens", "comfort", "consolidated", "constellation", "cooper", "crown", "delta", "digital", "dollar", "extra", "fair", "federal", "fidelity",
           "fifth", "first", "gen", "general", "genuine", "global", "henry", "home", "host", "huntington", "illinois", "interactive", "international",
           "invitation", "iron", "jack", "johnson", "las", "live", "martin", "monster", "morgan", "new", "news", "norfolk", "northern", "old", "packaging",
           "palo", "philip", "principal", "public", "realty", "rocket", "royal", "simon", "smith", "southwest", "space", "state", "steel", "stanley",
           "texas", "union", "united", "universal", "wells", "west", "western", "williams", "ge", "te", "on", "s&p"}


def company_query(name: str, spanish: bool = False) -> tuple[str, tuple[str, ...]]:
    """A search for one company, and the names of which a headline must contain one."""
    plain = re.sub(r"\s*\([^)]*\)", "", name).strip()                                      # "Alphabet (Class A)"
    known = _KNOWN_AS.get(plain.lower())
    if not known:
        plain = re.sub(r",?\s+(Inc|Corp|Corporation|Corporación|Company|Co|Plc|Ltd|S\.?A\.?|N\.?V\.?|AG|PBC)\s*\.?$", "", plain, flags=re.I).strip() or plain
        short = re.sub(r"\s+(Companies|Holdings?|Group|International)$", "", plain, flags=re.I)
        plain = short if " " in short else plain                                           # "Edison" alone would find too much
        known = _KNOWN_AS.get(plain.lower(), ())
    words = plain.lower().replace(",", "").split()
    while len(words) > 1 and (words[0] in _PREFIX or re.fullmatch(r"(\w\.)+", words[0])):         # "T. Rowe Price"
        words = words[1:]
    taken = 1
    if words[0].rstrip(".") in _COMMON and len(words) > 1:
        taken = next((i + 1 for i, w in enumerate(words) if i and w not in ("of", "the", "&")), len(words))
    phrase = " ".join(words[:taken])
    if phrase in _COMMON and known:                                                         # "News" alone finds everything
        plain, phrase = known[0], known[0].lower()
    names = [plain, *(k for k in known if k.lower() != plain.lower())]
    search = f'"{plain}"' if len(names) == 1 else "(" + " OR ".join(f'"{n}"' for n in names) + ")"
    return (f"{search} " + ("(acciones OR bolsa OR resultados)" if spanish else "(shares OR stock OR results)"),
            tuple(dict.fromkeys([phrase, *(k.lower() for k in known)])))


# ══════════════════════════════════════════════════════════════════════════
#  What a company does, in Spanish
# ══════════════════════════════════════════════════════════════════════════
WIKIPEDIA = "https://es.wikipedia.org/w/api.php"
WIKIPEDIA_AGENT = "equity-research-tool/1.0 python-requests"          # it slows down scripts that call themselves a browser
ABOUT_FILE = Path(__file__).resolve().parents[2] / "data" / "about_es.json"          # written by scripts/collect_descriptions.py
_LEGAL = {"the", "inc", "corp", "corporation", "company", "co", "plc", "group", "grupo", "holdings", "holding", "sa", "ag", "nv", "ltd", "and", "y", "de",
          "del", "la", "el", "se", "class", "a", "b", "c", "cia", "compania", "empresa", "incorporated", "limited", "trust", "reit", "banco", "com"}
_ADDED = {"systems", "companies", "energy", "foods", "motors", "technologies", "stores", "brands", "financial", "international", "enterprises",
          "industries", "communications", "pharmaceuticals", "laboratories", "entertainment", "wholesale"}      # words an article may add to the name
_KINDS = (r"(empresas?|compañías?|banco|grupo|multinacional|corporación|sociedad|fabricante|productor|aseguradora|cadena|aerolínea|operador|"
          r"proveedor|distribuidor|constructora|inmobiliaria|farmacéutica|conglomerado|firma|fideicomiso|holding|gestora|plataforma|marca|"
          r"desarrolladora|institución|entidad|diseñador|fondo|socimi)")
_IS_BUSINESS = re.compile(rf"\b(es|son|fue)\b[^.]{{0,70}}?\b{_KINDS}", re.I)
_PERSON = re.compile(r"\bnacid[oa]\b|\bde \d{4}\s*[-–]|\bempresari[oa] (estadounidense|español)|\bfue un[a]? (químic|empresari|diseñador|industrial)", re.I)
_SPANISH_FIRM = re.compile(rf"\b{_KINDS}\b[^.]{{0,70}}\bespañol", re.I)


@lru_cache(maxsize=1)
def _collected() -> dict[str, dict]:
    """The descriptions that come with the app."""
    try:
        return json.loads(ABOUT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _name_words(text: str) -> set[str]:
    flat = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    flat = re.sub(r"(?<=\b\w)\.(?=\w\b)", "", flat).replace("'", "")
    return {w for w in re.findall(r"[a-z0-9]+", flat) if w not in _LEGAL}


def article_titles(name: str) -> list[str]:
    """Titles the article may have, the likeliest first."""
    plain = company_query(name)[0].split('"')[1]
    short = re.sub(r"(,? (Inc|Corporation|Corp|Company|Co|Companies|Group|Holdings?|Trust|S\.A|SOCIMI)\.?)+$", "", plain, flags=re.I).strip(" ,.")
    return list(dict.fromkeys([short, f"{short} (empresa)", plain, name.strip(), f"{short} Corporation", f"{short} Inc.", f"{short} Company",
                               f"{short} (compañía)", f"Grupo {short}"]))


def spanish_article(name: str, local: bool = False) -> dict:
    """The opening of the Spanish Wikipedia article whose title is this company's name."""
    for request in ({"titles": "|".join(article_titles(name)), "redirects": 1},
                    {"generator": "search", "gsrsearch": f"{name} empresa", "gsrlimit": 4}):
        data = web_get(WIKIPEDIA, params={
            "action": "query", "format": "json", "prop": "extracts|info|pageprops", "ppprop": "disambiguation", "exintro": 1, "explaintext": 1,
            "exlimit": 9, "inprop": "url", **request}, accept="application/json", attempts=1, agent=WIKIPEDIA_AGENT).json()
        pages = ((data.get("query") or {}).get("pages") or {}).values()
        for page in sorted(pages, key=lambda p: (p.get("index", 99), len(str(p.get("title"))))):
            found = about_company(page, name, local)
            if found:
                return found
    return {}


def about_company(page: dict, name: str, local: bool = False) -> dict:
    """The article, if its title is the company's name and it opens by describing a business.

    *local* is True for Spanish companies; another one must not match a Spanish firm of the same name.
    """
    title, text = str(page.get("title") or ""), str(page.get("extract") or "").strip()
    mine, theirs = _name_words(name), _name_words(re.sub(r"\(.*?\)", "", title))
    same = theirs and (theirs <= mine or mine and mine <= theirs and theirs - mine <= _ADDED)
    link = str(page.get("fullurl") or "")
    if (not same or "pageprops" in page or len(text) < 120 or not link.startswith("https://es.wikipedia.org/") or not _IS_BUSINESS.search(text[:500])
            or _PERSON.search(text[:250]) or not local and _SPANISH_FIRM.search(text[:300])):
        return {}
    return {"title": title, "text": shorten(text), "link": link}


def shorten(text: str, limit: int = 900) -> str:
    """Whole sentences, up to about *limit* characters, without the pronunciation notes."""
    text = re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\]|\u200b|^miniatura\w*|Archivado el [^.)]*?Wayback Machine\.?", "", text)).replace(" ,", ",").replace("( ", "(").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    at = max(cut.rfind(". "), cut.rfind(".\n"))
    return cut[: at + 1] if at > 200 else cut.rsplit(" ", 1)[0] + "…"
