"""Background research service: keeps ~560 companies loaded, valued and scored.

The web pages only ever read :attr:`ResearchService.snapshot`, an immutable
result that is swapped in one step.  Nothing on screen waits for the network:
a restart shows the last saved snapshot at once and refreshes it behind the
scenes.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import pickle
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from ..config import ROOT_DIR, ConfigNode, load_config
from . import yahoo
from .alerts import Announcer
from ..i18n import protect
from .build import run_in_subprocess
from .exposure import measure
from .forecast import Forecast, build_forecast
from .fundamentals import NAN, Fundamentals, div, first, num, ok, parse_company
from .http import SourceError
from .journal import Journal
from .live import LiveFeed
from .markets import Markets
from .rates import FX_SYMBOLS, MarketRates, load_rates
from .scores import SCORE_LABELS, add_scores
from .store import CACHE_DIR, PriceStore, RawStore
from .trend import BusinessTrend, PriceTrend, business_trends, price_trend
from .universe import INDICES, Listing, Universe, load_universe, refresh_universe
from .userdata import UserData
from .valuation import Valuation, WarrantedModel, fit_warranted, growth_view, market_beta, value_company, verdict_for
from .why import short_reason
from .world import WorldData

log = logging.getLogger("ibex.research.service")

SNAPSHOT_PATH = CACHE_DIR / "research_snapshot.pkl"
MARKET_SYMBOLS = {"^IBEX": "IBEX 35", "^GSPC": "S&P 500", "^NDX": "Nasdaq-100",
                  "^STOXX50E": "Euro Stoxx 50", "^VIX": "VIX", "^TNX": "US 10-year yield",
                  "EURUSD=X": "EUR/USD", "BZ=F": "Brent oil", "GC=F": "Gold", "FXI": "Chinese shares"}
CONFIG_PATH = ROOT_DIR / "config.yaml"
INDEX_FOR = {"EUR": "^IBEX", "USD": "^GSPC"}
BUSY = "AAPL"            # trades before the open and after the close, which the indices do not


@dataclass
class Company:
    f: Fundamentals
    v: Valuation
    t: PriceTrend
    forecast: Forecast
    business: list[BusinessTrend]
    listing: Listing


@dataclass
class Snapshot:
    companies: dict[str, Company]
    table: pd.DataFrame
    rates: MarketRates
    models: dict[str, WarrantedModel]
    built: float
    errors: dict[str, str] = field(default_factory=dict)      # companies that could not be analysed

    @property
    def age_minutes(self) -> float:
        return (time.time() - self.built) / 60.0


@dataclass
class Status:
    stage: str = "Starting"
    done: int = 0
    total: int = 0
    running: bool = False
    errors: dict[str, str] = field(default_factory=dict)      # ticker/source → last problem
    notes: list[str] = field(default_factory=list)
    quotes_at: float = 0.0

    @property
    def fraction(self) -> float:
        return min(self.done / self.total, 1.0) if self.total else 0.0


def _code_version() -> str:
    """Saved snapshots are only reused by the exact code and settings that wrote them."""
    digest = hashlib.sha1(CONFIG_PATH.read_bytes() if CONFIG_PATH.exists() else b"")
    for name in ("fundamentals", "valuation", "trend", "forecast", "scores", "rates", "service", "why"):
        digest.update((Path(__file__).parent / f"{name}.py").read_bytes())
    for text in ("i18n.py", "locale/es.py"):                       # saved sentences carry their translation
        digest.update((Path(__file__).parents[1] / text).read_bytes())
    return digest.hexdigest()[:12]


class ResearchService:
    def __init__(self, cfg: ConfigNode | None = None, *, user: UserData | None = None,
                 extra_tickers: list[str] | None = None, load_snapshot: bool = True):
        self.cfg = cfg or load_config()
        self.rc = self.cfg.research
        self.user = user or UserData()
        self.universe: Universe = load_universe()
        self.raw, self.prices, self.journal = RawStore(), PriceStore(), Journal()
        self.quotes: dict[str, dict] = {}
        self.status = Status()
        self.world = WorldData(self.raw, self.status)
        self._exposures: tuple | None = None
        self._portfolio_extras = list(extra_tickers or [])
        self._build_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._force = False
        self._thread: threading.Thread | None = None
        self.markets = Markets(self._name_for)
        self.feed = LiveFeed(self, [*MARKET_SYMBOLS, *FX_SYMBOLS, BUSY])
        self.alerts = Announcer(self, bool(self.cfg.alerts.get("price_alerts", True)))
        self._viewed: set[str] = set()                   # companies on screen: their accounts are kept fresher
        self._live: dict[str, tuple] = {}
        self._version = _code_version()
        self.snapshot: Snapshot | None = self._load_snapshot() if load_snapshot else None
        self._protect_names()

    def _protect_names(self) -> None:
        """Company names and tickers that are also words (Target, Block, LOW) are never translated."""
        protect([*self.universe.listings, *(x.name for x in self.universe.listings.values())])
        if self.snapshot:
            protect(c.f.name for c in self.snapshot.companies.values())

    def _name_for(self, ticker: str) -> str:
        c = self.snapshot.companies.get(ticker) if self.snapshot else None
        return c.f.name if c else self.listing(ticker).name

    # ── what to cover ────────────────────────────────────────────────────
    @property
    def extras(self) -> list[str]:
        wanted = [*self._portfolio_extras, *(t for t, w in list(self.user.watches.items()) if not w.kind), *self.user.extras]
        return [t for t in dict.fromkeys(wanted) if t not in self.universe.listings]

    @property
    def tickers(self) -> list[str]:
        return [*self.universe.tickers, *self.extras]

    def listing(self, ticker: str) -> Listing:
        return self.universe.listings.get(ticker) or Listing(ticker, "", [])

    # ── lifecycle ────────────────────────────────────────────────────────
    def start(self) -> "ResearchService":
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="research-service", daemon=True)
            self._thread.start()
            self.feed.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self.feed.stop()
        self.markets.stop()
        self._wake.set()

    def refresh(self) -> None:
        """Ask the background worker for a full refresh now."""
        self._force = True
        self._wake.set()

    def _run(self) -> None:
        try:
            if not self.prices.wide:
                self.prices.load()
        except Exception as exc:  # noqa: BLE001
            log.warning("Price cache load failed: %s", exc)
        while not self._stop.is_set():
            force, self._force = self._force, False
            try:
                self.cycle(force=force)
                self.status.errors.pop("service", None)
            except Exception as exc:  # noqa: BLE001 - the loop must survive anything
                log.exception("Research cycle failed")
                self.status.errors["service"] = str(exc)
            self.status.running = False
            self.world.refresh()
            wait = self.rc.quotes_open_seconds if self.market_open else self.rc.quotes_closed_seconds
            self._wake.wait(float(wait))
            self._wake.clear()

    @property
    def market_open(self) -> bool:
        return any(self.is_open(currency) for currency in INDEX_FOR)

    def is_open(self, currency: str) -> bool:
        return self.market_state(currency) == "REGULAR"

    def market_state(self, currency: str) -> str:
        """REGULAR, PRE, POST or CLOSED for the home market of a currency."""
        state = (self.quotes.get(INDEX_FOR.get(currency, "^GSPC")) or {}).get("marketState") or ""
        if state != "REGULAR" and currency == "USD":
            state = (self.quotes.get(BUSY) or {}).get("marketState") or state
        return state if state in ("REGULAR", "PRE", "POST") else "CLOSED"

    @property
    def extended_hours(self) -> bool:
        return self.market_state("USD") in ("PRE", "POST")

    def cycle(self, *, force: bool = False) -> None:
        """One pass: quotes, then whatever else has gone stale."""
        self.status.running = True
        self._refresh_membership(force)
        self._refresh_quotes()
        changed = self._refresh_prices(force)
        changed |= self._refresh_statements(force)
        snap = self.snapshot
        missing = set(self.tickers) - set(snap.table.index) - set(self.status.errors) if snap else {"all"}
        if changed or force or missing or snap is None or snap.age_minutes > (20 if self.market_open else 360):
            self.rebuild()
        self._progress("Up to date")

    # ── refresh steps ────────────────────────────────────────────────────
    def _refresh_membership(self, force: bool) -> None:
        last = self.raw.get("universe:checked")
        days = (time.time() - last[1]) / 86400 if last else self.universe.age_days
        if days < float(self.rc.universe_max_age_days) and not force:
            return
        self._progress("Checking index membership")
        try:
            self.universe, notes = refresh_universe(self.universe)
            self.status.notes = notes
            self.raw.put("universe:checked", {"notes": notes})
        except Exception as exc:  # noqa: BLE001 - the bundled list keeps working
            log.warning("Universe refresh failed: %s", exc)

    def _refresh_quotes(self) -> None:
        self._progress("Updating quotes")
        try:
            self.feed.merge(yahoo.fetch_quotes([*MARKET_SYMBOLS, *FX_SYMBOLS, *self.tickers]))
            self.raw.put("quotes:last", dict(self.quotes))
            self.status.errors.pop("quotes", None)
        except SourceError as exc:
            self.status.errors["quotes"] = str(exc)

    def _refresh_prices(self, force: bool) -> bool:
        wanted = [*MARKET_SYMBOLS, *self.tickers]
        have = set(self.prices.closes.columns)
        missing = [t for t in wanted if t not in have and t not in self.status.errors]
        changed = False
        if missing:
            self._progress("Downloading five years of prices", 0, len(missing))
            changed |= self._download_prices(missing)
            if not have:
                return changed
        if force or self.prices.age_hours > float(self.rc.prices_max_age_hours):
            gap = (pd.Timestamp.now().normalize() - self.prices.closes.index[-1]).days
            period = "1mo" if gap <= 20 else "3mo" if gap <= 80 else "1y" if gap <= 350 else "5y"
            self._progress("Topping up daily prices")
            try:
                rebased = self.prices.merge(yahoo.fetch_prices(wanted, period))
                if rebased:
                    self._progress("Re-basing prices after splits and dividends", 0, len(rebased))
                    self.prices.replace(rebased, yahoo.fetch_prices(rebased, "5y"))
                self.prices.save()
                self.status.errors.pop("prices", None)
                changed = True
            except SourceError as exc:
                self.status.errors["prices"] = str(exc)
        return changed

    def _download_prices(self, tickers: list[str]) -> bool:
        done = False
        for i in range(0, len(tickers), 100):
            batch = tickers[i:i + 100]
            try:
                self.prices.replace(batch, yahoo.fetch_prices(batch, "5y"))
                done = True
                self.status.errors.pop("prices", None)
            except SourceError as exc:
                self.status.errors[batch[0] if len(batch) == 1 else "prices"] = f"No price history ({exc})"
            self.status.done = min(i + 100, len(tickers))
        if done:
            self.prices.save()
        return done

    def _refresh_statements(self, force: bool) -> bool:
        ages = self.raw.ages("company:")
        limit = 12.0 if force else float(self.rc.fundamentals_max_age_hours)
        hot = self._just_reported()               # new accounts appear within days: check these several times a day
        watched = self._viewed | set(self.user.watches) | set(self._portfolio_extras)
        due = [t for t in self.tickers if ages.get(t, 1e9) > (6.0 if t in hot or t in watched else limit)]
        if not due:
            return False
        self._progress("Downloading company accounts", 0, len(due))
        got = 0

        def land(ticker: str, payload: dict | None, error: str) -> None:
            nonlocal got
            self.status.done += 1
            if payload:
                self.raw.put(f"company:{ticker}", payload)
                self.status.errors.pop(ticker, None)
                got += 1
            else:
                self.status.errors[ticker] = error

        yahoo.fetch_companies(due, land, int(self.rc.fetch_workers), self._stop.is_set)
        return got > 0

    def _just_reported(self) -> set[str]:
        if not self.snapshot:
            return set()
        now, out = datetime.now().date(), set()
        for t, c in self.snapshot.companies.items():
            when = c.f.events.get("next_earnings")
            if when and 0 <= (now - datetime.fromisoformat(when).date()).days <= 6:
                out.add(t)
        return out

    def _progress(self, stage: str, done: int = 0, total: int = 0) -> None:
        self.status.stage, self.status.done, self.status.total = stage, done, total

    # ── analysis ─────────────────────────────────────────────────────────
    def rebuild(self) -> Snapshot | None:
        """Re-value everything, preferably in a separate process."""
        with self._build_lock:
            progress = lambda done, total: self._progress("Valuing companies", done, total)   # noqa: E731
            progress(0, 1)
            snap = None
            self.raw.put("quotes:last", dict(self.quotes))        # the child process reads them from disk
            if run_in_subprocess(self.extras, progress):
                snap = self._load_snapshot(with_quotes=False)
            if snap is None:
                snap = self.analyse(progress)
                if snap is None:
                    return self.snapshot
                self.save_snapshot(snap)
            self.snapshot = snap
            self._protect_names()
            self.status.errors = {k: v for k, v in self.status.errors.items()
                                  if not k.endswith(":analysis")} | snap.errors
            try:
                self.journal.record(snap.table)
            except Exception as exc:  # noqa: BLE001
                log.warning("Journal write failed: %s", exc)
            return snap

    def analyse(self, progress) -> Snapshot | None:
        """The pure computation, using whatever is stored locally."""
        wanted = set(self.tickers) & set(self.quotes)
        payloads = {t: p for t, p in self.raw.load_prefix("company:").items() if t in wanted}
        if not payloads:
            return None
        return build_snapshot(payloads, dict(self.quotes), self.prices, self.listing,
                              load_rates(self.cfg, self.quotes, self.raw), self.rc, progress=progress)

    def save_snapshot(self, snap: Snapshot) -> bool:
        tmp = SNAPSHOT_PATH.with_suffix(f".{os.getpid()}.tmp")
        try:
            with open(tmp, "wb") as fh:
                pickle.dump({"version": self._version, "snapshot": snap, "quotes": dict(self.quotes)}, fh,
                            protocol=pickle.HIGHEST_PROTOCOL)
            os.replace(tmp, SNAPSHOT_PATH)
            return True
        except OSError as exc:
            log.warning("Could not save snapshot: %s", exc)
            return False
        finally:
            tmp.unlink(missing_ok=True)

    def _load_snapshot(self, with_quotes: bool = True) -> Snapshot | None:
        """Our own local file only; anything unreadable is simply rebuilt."""
        try:
            with open(SNAPSHOT_PATH, "rb") as fh:
                data = pickle.load(fh)
            if data.get("version") != self._version:
                return None
            if with_quotes:
                self.quotes = data.get("quotes", {})
            return data["snapshot"]
        except Exception:  # noqa: BLE001
            return None

    # ── queries for the UI ───────────────────────────────────────────────
    def company(self, ticker: str) -> Company | None:
        return self.snapshot.companies.get(ticker) if self.snapshot else None

    def live_company(self, ticker: str) -> Company | None:
        """One company valued again at the price of this moment."""
        snap, c = self.snapshot, self.company(ticker)
        if c is None:
            return None
        self._viewed.add(ticker)
        now, _ = self.live(ticker)
        if not ok(now) or abs(now / c.f.price - 1) < 0.0005:
            return c
        old = self._live.get(ticker)
        if old and old[0] == (snap.built, now):
            return old[1]
        try:
            raw, fetched = self.raw.get(f"company:{ticker}")
            f = parse_company(ticker, raw, self.quotes[ticker], name=c.listing.name, fx=snap.rates.fx, fetched=fetched)
            f.beta, closes = c.f.beta, self.prices.series(ticker)
            v = value_company(f, growth_view(f, snap.rates, self.rc.valuation), snap.models, closes, snap.rates, self.rc.valuation)
            t = price_trend(closes, self.prices.series(INDEX_FOR.get(f.currency, "^GSPC")))
            c = Company(f, v, t, build_forecast(f, v, t, self.rc.forecast), business_trends(f), c.listing)
        except Exception as exc:  # noqa: BLE001 - the last full valuation still stands
            log.warning("Live valuation of %s failed: %s", ticker, exc)
        self._live[ticker] = ((snap.built, now), c)
        return c

    def live_row(self, c: Company, row: pd.Series) -> pd.Series:
        """The company's line of the master table at the same moment as *c*; rankings stay as they were."""
        row = row.copy()
        for k, value in _row(c, self.quotes.get(c.f.ticker, {})).items():
            if k not in SCORE_LABELS:                        # "momentum" is a raw figure there and a 0 to 100 score in the table
                row[k] = value
        return row

    def live(self, ticker: str) -> tuple[float, float]:
        """Latest (price, % change today) for any covered symbol."""
        q = self.quotes.get(ticker) or {}
        return num(q.get("regularMarketPrice")), num(q.get("regularMarketChangePercent"))

    def quote_day(self, ticker: str) -> pd.Timestamp:
        """The session the latest quote belongs to."""
        at = num((self.quotes.get(ticker) or {}).get("regularMarketTime"))
        return pd.Timestamp(datetime.fromtimestamp(at).date()) if at == at else self.prices.closes.index[-1]

    def live_table(self) -> pd.DataFrame:
        """The master table with prices and upside moved to the latest quotes."""
        if not self.snapshot:
            return pd.DataFrame()
        table = self.snapshot.table.copy()
        live = pd.DataFrame({t: self.live(t) for t in table.index}, index=["price", "change"]).T
        table["price"] = live["price"].fillna(table["price"])
        table["change"] = live["change"]
        table["upside"] = table["fair_value"] / table["price"] - 1
        table["verdict"] = [verdict_for(u, s) if ok(u) else old for u, s, old in zip(table["upside"], table["spread"], table["verdict"])]
        return table

    def exposures(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Sensitivity of shares and sectors to world factors, once a day."""
        key = (self.prices.closes.index[-1], len(self.snapshot.table))
        if self._exposures is None or self._exposures[0] != key:
            self._exposures = (key, *measure(self.prices.closes, self.snapshot.table))
        return self._exposures[1], self._exposures[2]

    def add_ticker(self, ticker: str) -> str:
        """Track any other Yahoo symbol; returns an error message or ''."""
        ticker = ticker.strip().upper()
        if not ticker:
            return "Type a ticker first"
        if ticker in self.tickers:
            return ""
        try:
            quote = yahoo.fetch_quotes([ticker]).get(ticker)
            if not quote or quote.get("quoteType") != "EQUITY":
                return f"Yahoo does not list {ticker} as a company share"
            self.raw.put(f"company:{ticker}", yahoo.fetch_company(ticker))
            self.quotes[ticker] = quote
        except SourceError as exc:
            return f"Could not load {ticker}: {exc}"
        self.user.add_extra(ticker)
        self._download_prices([ticker])
        self.rebuild()
        return ""


# ══════════════════════════════════════════════════════════════════════════
#  Pure analysis (no network): payloads in, snapshot out
# ══════════════════════════════════════════════════════════════════════════
def build_snapshot(payloads: dict[str, tuple[dict, float]], quotes: dict[str, dict], prices: PriceStore,
                   listing, rates: MarketRates, rc, *, progress=lambda done, total: None) -> Snapshot:
    errors: dict[str, str] = {}
    weekly = prices.closes.resample("W-FRI").last().pct_change(fill_method=None)
    index = {cur: prices.series(sym) for cur, sym in INDEX_FOR.items()}
    vc = rc.valuation
    parsed: dict[str, Fundamentals] = {}
    total = len(payloads) * 2
    for i, (t, (raw, fetched)) in enumerate(payloads.items()):
        try:
            f = parse_company(t, raw, quotes.get(t, {}), name=listing(t).name, fx=rates.fx, fetched=fetched)
            own = market_beta(weekly, t, INDEX_FOR.get(f.currency, "^GSPC"))
            # Yahoo measures beta against the S&P 500 even for Madrid shares.
            weight = 0.75 if f.currency != "USD" else 0.5
            f.beta = own * weight + f.beta * (1 - weight) if ok(own, f.beta) else first(own, f.beta)
            parsed[t] = f
        except Exception as exc:  # noqa: BLE001 - one odd company must not stop the rest
            log.warning("Could not parse %s: %s", t, exc)
            errors[f"{t}:analysis"] = f"Accounts could not be read: {exc}"
        if i % 10 == 0:
            progress(i, total)
    growth = {t: growth_view(f, rates, vc) for t, f in parsed.items()}
    models = fit_warranted({t: (f, growth[t]) for t, f in parsed.items()})

    companies: dict[str, Company] = {}
    for i, (t, f) in enumerate(parsed.items()):
        closes = prices.series(t)
        try:
            v = value_company(f, growth[t], models, closes, rates, vc)
            trend = price_trend(closes, index.get(f.currency))
            companies[t] = Company(f, v, trend, build_forecast(f, v, trend, rc.forecast),
                                   business_trends(f), listing(t))
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not value %s: %s", t, exc)
            errors[f"{t}:analysis"] = f"Could not be valued: {exc}"
        if i % 10 == 0:
            progress(len(payloads) + i, total)
    table = pd.DataFrame([_row(c, quotes.get(t, {})) for t, c in companies.items()],
                         index=list(companies))
    table["cap_usd"] = table["market_cap"] * table["currency"].map(lambda c: rates.fx(c, "USD"))
    return Snapshot(companies, add_scores(table), rates, models, time.time(), errors)


# A gap backed by weak evidence earns fewer points than the same gap backed by strong evidence.
_TRUST = {"High": 1.0, "Medium": 0.75, "Low": 0.35}
_RATIO_COLUMNS = (
    "pe", "pe_norm", "pe_fwd", "pb", "ps", "ev_ebitda", "ev_sales", "p_fcf", "p_ffo", "peg", "div_yield",
    "payout", "fcf_yield", "fcf_yield_after_sbc", "buyback_yield", "gross_margin", "operating_margin",
    "net_margin", "fcf_margin", "roe", "roa", "roic", "cash_conversion", "net_debt_ebitda", "debt_equity",
    "interest_cover", "current_ratio", "equity_assets", "altman_z", "piotroski", "revenue_cagr",
    "net_income_cagr", "revenue_ttm_growth", "revenue_q_yoy", "share_change", "margin_volatility",
    "margin_change", "eps", "eps_norm", "eps_fwd", "dps", "dps_growth", "eps_growth_3y")


def _row(c: Company, quote: dict) -> dict:
    f, v, t = c.f, c.v, c.t
    year = c.forecast.year
    financial = f.kind in ("bank", "insurer", "financial")
    row = {
        "name": f.name,
        "indices": ", ".join(INDICES[i].label for i in c.listing.indices) or "Other",
        "in_ibex": "IBEX" in c.listing.indices, "in_sp500": "SP500" in c.listing.indices,
        "in_ndx": "NDX" in c.listing.indices, "cik": c.listing.cik,
        "sector": f.sector or "Unclassified", "industry": f.industry, "country": f.country,
        "kind": f.kind, "currency": f.currency, "price": f.price,
        "change": num(quote.get("regularMarketChangePercent")), "market_cap": f.market_cap,
        "fair_value": v.fair_value, "low": v.low, "high": v.high, "upside": v.upside,
        "value_gap": math.log1p(v.upside) * _TRUST[v.confidence] if v.available else NAN,
        "spread": v.spread, "verdict": v.verdict, "confidence": v.confidence,
        "confidence_score": v.confidence_score, "buy_below": v.buy_below,
        "methods": len(v.methods), "intrinsic": v.intrinsic, "relative": v.relative,
        "target_12m": year.p50 if year else NAN, "return_12m": year.total_return if year else NAN,
        "prob_up": year.prob_up if year else NAN, "low_12m": year.p10 if year else NAN,
        "high_12m": year.p90 if year else NAN,
        "analyst_target": f.analyst.get("target", NAN), "analysts": f.analyst.get("n", NAN),
        "analyst_upside": div(f.analyst.get("target", NAN), f.price) - 1,
        "growth_view": v.growth.start if v.growth else NAN,
        "expected_growth": v.growth.average if v.growth else NAN, "implied_growth": v.implied_growth,
        "rev_next_growth": f.e("rev_next_growth"),
        "eps_next_growth": f.e("eps_next_growth") if f.e("eps_cur") > 0 else NAN,
        "eps_revision": first(f.e("eps_next_rev90"), f.e("eps_cur_rev90")),
        "earnings_yield_fwd": div(f.r("eps_fwd_adj"), f.price),
        "ebitda_yield": div(f.m("ebitda"), f.r("ev")) if f.r("ev") > 0 else NAN,
        "shareholder_yield": first(f.r("div_yield"), 0.0) + first(f.r("buyback_yield"), 0.0),
        "return_on_capital": f.r("roe") if financial or f.kind == "reit" else f.r("roic"),
        "piotroski_pct": div(f.r("piotroski"), f.r("piotroski_max")),
        "capital_strength": f.r("equity_assets") if financial else NAN,
        "roa_financial": f.r("roa") if financial else NAN,
        "trend": t.label, "trend_score": t.score, "momentum": t.momentum,
        "relative_1y": t.relative.get("1y", NAN), "range_position": t.range_position,
        "high_52w": t.high_52w, "low_52w": t.low_52w, "drawdown": t.drawdown,
        "volatility": t.volatility, "beta": f.beta,
        "next_earnings": f.events.get("next_earnings", ""), "ex_dividend": f.events.get("ex_dividend", ""),
        "accounts": f.as_of, "flags": len(f.flags), "reason": short_reason(c),
    }
    row.update({f"ret_{label}": t.returns.get(label, NAN)
                for label in ("1w", "1m", "3m", "6m", "1y", "3y", "5y")})
    row.update({key: f.r(key) for key in _RATIO_COLUMNS})
    return row


def primary_listings(table: pd.DataFrame) -> pd.DataFrame:
    """One row per company: drops second share classes (GOOG/GOOGL) and second markets (FER/FER.MC).

    The IBEX listing stays first, then members of any index, then the largest.
    """
    key = table["cik"].where(table["cik"].astype(bool), table["name"].where(table["name"].astype(bool), table.index.to_series()))
    member = table["in_ibex"].astype(int) * 2 + (table["in_ibex"] | table["in_sp500"] | table["in_ndx"]).astype(int)
    order = pd.DataFrame({"member": member, "cap": table["cap_usd"].fillna(0)}).sort_values(["member", "cap"], ascending=False, kind="stable").index
    return table.loc[table.index.isin(key.loc[order].drop_duplicates().index)]


def index_summary(table: pd.DataFrame) -> pd.DataFrame:
    """Valuation and breadth per index, using medians so giants don't dominate."""
    rows = {}
    for index_id, column in (("IBEX", "in_ibex"), ("SP500", "in_sp500"), ("NDX", "in_ndx")):
        g = table[table[column].astype(bool)]
        if g.empty:
            continue
        verdict = g["verdict"]
        rows[index_id] = {
            "label": INDICES[index_id].label, "companies": len(g),
            "pe_fwd": g["pe_fwd"].median(), "ev_ebitda": g["ev_ebitda"].median(),
            "div_yield": g["div_yield"].median(), "upside": g["upside"].median(),
            "cheap": float(verdict.isin(["Undervalued", "Slightly undervalued"]).mean()),
            "fair": float((verdict == "Fairly valued").mean()),
            "dear": float(verdict.isin(["Overvalued", "Slightly overvalued"]).mean()),
            "uptrend": float(g["trend"].isin(["Uptrend", "Strong uptrend"]).mean()),
            "growth": g["expected_growth"].median(), "implied": g["implied_growth"].median(),
            "quality": g["quality"].median()}
    return pd.DataFrame(rows).T
