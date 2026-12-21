"""Weekly record of what the model said, so it can be judged later.

A backtest can always be flattered by hindsight.  This journal cannot: each
row is written when the estimate is made and never rewritten.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from datetime import date
from pathlib import Path

import pandas as pd

from ..config import user_file

# In data/ rather than cache/: this history cannot be downloaded again.
JOURNAL_PATH = user_file("data/model_journal.db")
COLUMNS = ("price", "fair_value", "low", "high", "target_12m", "overall", "stance", "verdict")


class Journal:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or JOURNAL_PATH)
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS journal(day TEXT, ticker TEXT, price REAL, "
                       "fair_value REAL, low REAL, high REAL, target_12m REAL, overall REAL, "
                       "stance TEXT, verdict TEXT, PRIMARY KEY(day, ticker))")

    def last_day(self) -> str:
        with closing(sqlite3.connect(self.path, timeout=30)) as db:
            row = db.execute("SELECT MAX(day) FROM journal").fetchone()
        return row[0] or ""

    def record(self, table: pd.DataFrame, every_days: int = 7, today: date | None = None) -> bool:
        today = today or date.today()
        last = self.last_day()
        if last and (today - date.fromisoformat(last)).days < every_days:
            return False
        good = table[table["fair_value"].notna() & table["price"].notna()]
        if len(good) < 20:                # a partial load must not become the record
            return False
        rows = [(today.isoformat(), t, *[None if pd.isna(r[c]) else r[c] for c in COLUMNS])
                for t, r in good[list(COLUMNS)].iterrows()]
        with self._lock, closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.executemany(f"INSERT OR IGNORE INTO journal VALUES ({','.join('?' * 10)})", rows)
        return True

    def load(self, ticker: str | None = None) -> pd.DataFrame:
        query = "SELECT * FROM journal" + (" WHERE ticker=?" if ticker else "") + " ORDER BY day, ticker"
        with closing(sqlite3.connect(self.path, timeout=30)) as db:
            df = pd.read_sql_query(query, db, params=(ticker,) if ticker else None)
        df["day"] = pd.to_datetime(df["day"])
        return df
