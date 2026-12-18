"""On-disk storage for statements (SQLite) and daily prices (Parquet).

Statements are kept as the compressed raw provider payload.  Keeping the raw
form means an improved parser can be re-run without downloading anything.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
import zlib
from contextlib import closing
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..config import ROOT_DIR

log = logging.getLogger("ibex.research.store")

CACHE_DIR = ROOT_DIR / "cache"
DB_PATH = CACHE_DIR / "research.db"
PRICES_PATH = CACHE_DIR / "research_prices.parquet"
FIELDS = ("open", "high", "low", "close", "volume")


class RawStore:
    """Thread-safe key/value store for raw provider payloads."""

    def __init__(self, path: Path = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._lock, closing(self._connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS raw(key TEXT PRIMARY KEY, "
                       "fetched REAL NOT NULL, body BLOB NOT NULL)")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        return db

    def put(self, key: str, value: Any, fetched: float | None = None) -> None:
        body = zlib.compress(json.dumps(value, separators=(",", ":")).encode("utf-8"), 6)
        with self._lock, closing(self._connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO raw VALUES (?,?,?)",
                       (key, fetched or time.time(), body))

    def get(self, key: str) -> tuple[Any, float] | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT body, fetched FROM raw WHERE key=?", (key,)).fetchone()
        return self._decode(key, row[0], row[1]) if row else None

    def load_prefix(self, prefix: str) -> dict[str, tuple[Any, float]]:
        with closing(self._connect()) as db:
            rows = db.execute("SELECT key, body, fetched FROM raw WHERE key GLOB ?",
                              (prefix + "*",)).fetchall()
        out = {}
        for key, body, fetched in rows:
            item = self._decode(key, body, fetched)
            if item:
                out[key[len(prefix):]] = item
        return out

    def ages(self, prefix: str) -> dict[str, float]:
        """Hours since each stored payload was fetched."""
        now = time.time()
        with closing(self._connect()) as db:
            rows = db.execute("SELECT key, fetched FROM raw WHERE key GLOB ?",
                              (prefix + "*",)).fetchall()
        return {k[len(prefix):]: (now - f) / 3600.0 for k, f in rows}

    @staticmethod
    def _decode(key: str, body: bytes, fetched: float) -> tuple[Any, float] | None:
        try:
            return json.loads(zlib.decompress(body)), float(fetched)
        except Exception as exc:  # noqa: BLE001 - one corrupt row must not be fatal
            log.warning("Ignoring corrupt cache entry %s: %s", key, exc)
            return None


class PriceStore:
    """Adjusted daily OHLCV for the whole universe, held as wide frames."""

    def __init__(self, path: Path = PRICES_PATH):
        self.path = Path(path)
        self.wide: dict[str, pd.DataFrame] = {}
        self._lock = threading.RLock()

    # ── persistence ──────────────────────────────────────────────────────
    def load(self) -> bool:
        if not self.path.exists():
            return False
        try:
            long = pd.read_parquet(self.path)
            with self._lock:
                self.wide = {f: long[f].unstack("ticker").sort_index().astype("float64")
                             for f in FIELDS}
            return not self.wide["close"].empty
        except Exception as exc:  # noqa: BLE001
            log.warning("Price cache unreadable, it will be rebuilt: %s", exc)
            return False

    def save(self) -> None:
        with self._lock:
            if not self.wide:
                return
            long = pd.DataFrame({f: self.wide[f].stack(future_stack=True) for f in FIELDS})
        long = long.dropna(subset=["close"]).astype("float32")
        long.index.names = ["date", "ticker"]
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        try:
            long.to_parquet(tmp)
            os.replace(tmp, self.path)
        finally:
            tmp.unlink(missing_ok=True)

    @property
    def age_hours(self) -> float:
        return ((time.time() - self.path.stat().st_mtime) / 3600.0
                if self.path.exists() else float("inf"))

    # ── access ───────────────────────────────────────────────────────────
    @property
    def closes(self) -> pd.DataFrame:
        return self.wide.get("close", pd.DataFrame())

    def ohlcv(self, ticker: str) -> pd.DataFrame:
        with self._lock:
            if ticker not in self.closes.columns:
                return pd.DataFrame(columns=list(FIELDS))
            df = pd.DataFrame({f: self.wide[f][ticker] for f in FIELDS})
        return clean_ohlcv(df)

    def series(self, ticker: str) -> pd.Series:
        with self._lock:
            return (self.closes[ticker].dropna() if ticker in self.closes.columns
                    else pd.Series(dtype=float))

    # ── today ────────────────────────────────────────────────────────────
    def touch(self, quotes: dict[str, dict]) -> None:
        """Write the latest prices into the bar of their own session, so every chart and return ends now."""
        names = {"close": "regularMarketPrice", "open": "regularMarketOpen", "high": "regularMarketDayHigh", "low": "regularMarketDayLow",
                 "volume": "regularMarketVolume"}
        with self._lock:
            if not self.wide or self.closes.empty:
                return
            days: dict[pd.Timestamp, list[str]] = {}
            for t in self.closes.columns:
                q = quotes.get(t) or {}
                if q.get("regularMarketTime") and (q.get("regularMarketPrice") or 0) > 0:
                    at = pd.Timestamp(q["regularMarketTime"] + (q.get("gmtOffSetMilliseconds") or 0) / 1000, unit="s").normalize()
                    days.setdefault(at, []).append(t)
            for at, tickers in days.items():
                if at < self.closes.index[-1] or at.weekday() > 4:          # a finished session: its final bar is already here
                    continue
                for f in FIELDS:
                    frame, values = self.wide[f], [quotes[t].get(names[f]) for t in tickers]
                    if at not in frame.index:
                        frame = frame.reindex(frame.index.append(pd.DatetimeIndex([at], name=frame.index.name)))
                    row = frame.loc[at].copy()
                    row[tickers] = pd.Series(values, index=tickers, dtype="float64").fillna(row[tickers])
                    frame.loc[at] = row
                    self.wide[f] = frame

    # ── merging ──────────────────────────────────────────────────────────
    def merge(self, fresh: dict[str, pd.DataFrame]) -> list[str]:
        """Merge a newer tail; return tickers whose adjustment basis changed.

        Yahoo re-bases adjusted history on every split and dividend.  Splicing
        a re-based tail onto old history would fabricate a price jump, so any
        ticker whose overlapping closes disagree is left untouched and reported
        back for a full re-download.
        """
        if not fresh or fresh["close"].empty:
            return []
        with self._lock:
            if not self.wide:
                self.wide = {f: fresh[f].sort_index() for f in FIELDS}
                return []
            old, new = self.closes, fresh["close"]
            shared = old.index.intersection(new.index)[:-1]   # last bar may be partial
            rebased: list[str] = []
            for tk in new.columns.intersection(old.columns):
                pair = pd.concat([old[tk].reindex(shared), new[tk].reindex(shared)], axis=1).dropna()
                if pair.empty:
                    if old[tk].notna().any():
                        rebased.append(tk)
                    continue
                if abs(float(np.median(pair.iloc[:, 1] / pair.iloc[:, 0])) - 1.0) > 0.0015:
                    rebased.append(tk)
            keep = [c for c in new.columns if c not in rebased]
            for f in FIELDS:
                base, tail = self.wide[f], fresh[f][keep]
                index = base.index.union(tail.index)
                merged = base.reindex(index=index, columns=base.columns.union(tail.columns))
                merged.update(tail)
                self.wide[f] = merged
            return rebased

    def replace(self, tickers: list[str], fresh: dict[str, pd.DataFrame]) -> None:
        """Swap in complete re-downloaded histories for specific tickers."""
        with self._lock:
            for f in FIELDS:
                base = self.wide.get(f, pd.DataFrame())
                have = [t for t in tickers if t in fresh[f].columns and fresh[f][t].notna().any()]
                rest = base.drop(columns=[t for t in have if t in base.columns], errors="ignore")
                self.wide[f] = pd.concat([rest, fresh[f][have]], axis=1).sort_index()


def clean_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    """Drop impossible bars; repair highs/lows that miss the open or close."""
    df = df.dropna(subset=["close"])
    df = df[df["close"] > 0].copy()
    for col in ("open", "high", "low"):
        df[col] = df[col].where(df[col] > 0, df["close"])
    df["high"] = df[["open", "high", "low", "close"]].max(axis=1)
    df["low"] = df[["open", "high", "low", "close"]].min(axis=1)
    df["volume"] = df["volume"].fillna(0.0).clip(lower=0)
    return df


def flag_bad_prints(close: pd.Series, limit: float = 0.65) -> pd.Series:
    """True where a single bar spikes away and immediately comes back."""
    r = close.pct_change(fill_method=None)
    nxt = r.shift(-1)
    return ((r.abs() > limit) & (nxt.abs() > limit * 0.6) & (np.sign(r) != np.sign(nxt))).fillna(False)
