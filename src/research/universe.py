"""The companies the app covers: IBEX 35, S&P 500 and Nasdaq-100.

Constituents change several times a year, so they are *data*, not code.  A
snapshot ships in ``data/universe.json``; :func:`refresh_universe` rebuilds it
from public lists and only replaces the file when every list looks complete.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path

from ..config import ROOT_DIR
from ..utils.persistence import atomic_write_json
from .http import SourceError, web_get

log = logging.getLogger("ibex.research.universe")

UNIVERSE_PATH = ROOT_DIR / "data" / "universe.json"


@dataclass(frozen=True)
class IndexInfo:
    id: str
    label: str
    symbol: str
    currency: str
    country: str
    expected: tuple[int, int]          # plausible number of constituents
    blurb: str = ""


INDICES: dict[str, IndexInfo] = {
    "IBEX": IndexInfo("IBEX", "IBEX 35", "^IBEX", "EUR", "Spain", (33, 37),
                      "The 35 most traded companies in Madrid"),
    "SP500": IndexInfo("SP500", "S&P 500", "^GSPC", "USD", "United States", (490, 512),
                       "500 of the largest US companies"),
    "NDX": IndexInfo("NDX", "Nasdaq-100", "^NDX", "USD", "United States", (95, 110),
                     "The 100 largest non-financial companies on Nasdaq"),
}


@dataclass
class Listing:
    ticker: str
    name: str
    indices: list[str] = field(default_factory=list)
    cik: str = ""                      # SEC identifier, for long US history
    gics_sector: str = ""

    @property
    def currency(self) -> str:
        return "EUR" if self.ticker.endswith(".MC") else "USD"


@dataclass
class Universe:
    listings: dict[str, Listing]
    as_of: str = ""

    def members(self, index_id: str) -> list[str]:
        return [t for t, x in self.listings.items() if index_id in x.indices]

    @property
    def tickers(self) -> list[str]:
        return list(self.listings)

    @property
    def age_days(self) -> int:
        try:
            return (date.today() - date.fromisoformat(self.as_of[:10])).days
        except ValueError:
            return 9999


def load_universe(path: Path = UNIVERSE_PATH) -> Universe:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Universe({x["ticker"]: Listing(**x) for x in raw["listings"]}, raw.get("as_of", ""))


def save_universe(universe: Universe, path: Path = UNIVERSE_PATH) -> None:
    atomic_write_json(path, {"as_of": universe.as_of,
                             "listings": [asdict(x) for x in universe.listings.values()]},
                      indent=1)


# ── public sources ───────────────────────────────────────────────────────
def _clean(text: str) -> str:
    return " ".join(text.replace("[ es ]", "").split()).strip()


def _wiki_rows(page: str, table_id: str) -> list[list[str]]:
    from bs4 import BeautifulSoup
    html = web_get(f"https://en.wikipedia.org/wiki/{page}").text
    table = BeautifulSoup(html, "html.parser").select_one(f"table#{table_id}")
    if table is None:
        raise SourceError(f"Wikipedia layout changed: no '{table_id}' table on {page}")
    return [[_clean(c.get_text(" ", strip=True)) for c in row.select("th,td")]
            for row in table.select("tr")]


def fetch_sp500() -> list[Listing]:
    rows = _wiki_rows("List_of_S%26P_500_companies", "constituents")
    head = rows[0]
    sym, name, sector, cik = (head.index(k) for k in ("Symbol", "Security", "GICS Sector", "CIK"))
    return [Listing(r[sym].replace(".", "-"), r[name], ["SP500"], r[cik].zfill(10), r[sector])
            for r in rows[1:] if len(r) > cik]


def fetch_ibex() -> list[Listing]:
    rows = _wiki_rows("IBEX_35", "components")
    return [Listing(r[0], r[1], ["IBEX"]) for r in rows[1:] if len(r) >= 2 and r[0].endswith(".MC")]


def fetch_nasdaq100() -> list[Listing]:
    resp = web_get("https://api.nasdaq.com/api/quote/list-type/nasdaq100",
                   accept="application/json", attempts=3)
    rows = resp.json()["data"]["data"]["rows"]
    out = []
    for r in rows:
        name = r["companyName"]
        for tail in (" Common Stock", " Ordinary Shares", " American Depositary Shares",
                     " Class A", " Class C", " Capital Stock", " Common Shares"):
            name = name.split(tail)[0]
        out.append(Listing(r["symbol"].replace(".", "-"), name.strip().rstrip(","), ["NDX"]))
    return out


def merge_listings(groups: dict[str, list[Listing]]) -> dict[str, Listing]:
    merged: dict[str, Listing] = {}
    for index_id in INDICES:                       # stable order: IBEX, S&P, Nasdaq
        for item in groups.get(index_id, []):
            known = merged.get(item.ticker)
            if known is None:
                merged[item.ticker] = item
                continue
            known.indices = list(dict.fromkeys(known.indices + item.indices))
            known.cik = known.cik or item.cik
            known.gics_sector = known.gics_sector or item.gics_sector
    return merged


def refresh_universe(current: Universe | None = None,
                     path: Path = UNIVERSE_PATH) -> tuple[Universe, list[str]]:
    """Rebuild constituents; an index whose source fails keeps its old list."""
    notes: list[str] = []
    groups: dict[str, list[Listing]] = {}
    for index_id, fetch in (("IBEX", fetch_ibex), ("SP500", fetch_sp500), ("NDX", fetch_nasdaq100)):
        lo, hi = INDICES[index_id].expected
        try:
            found = fetch()
            if not lo <= len(found) <= hi:
                raise SourceError(f"implausible constituent count {len(found)}")
            groups[index_id] = found
        except Exception as exc:  # noqa: BLE001 - keep the previous list on any failure
            notes.append(f"{INDICES[index_id].label}: kept the previous list ({exc})")
            if current:
                groups[index_id] = [
                    Listing(x.ticker, x.name, [index_id], x.cik, x.gics_sector)
                    for t in current.members(index_id) if (x := current.listings[t])]
    merged = merge_listings(groups)
    if not merged:
        raise SourceError("No constituent list could be loaded")
    stamp = datetime.now().date().isoformat() if len(notes) < len(INDICES) else (
        current.as_of if current else "")
    universe = Universe(merged, stamp)
    save_universe(universe, path)
    return universe, notes
