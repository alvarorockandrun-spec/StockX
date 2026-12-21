"""Make the phone page: refresh the data, run the analysis, write the folder to host.

    python scripts/build_phone.py --out site          start from nothing if need be, and insist (what the cloud does)
    python scripts/build_phone.py --out site --quick  one refresh over the analysis this computer already has
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import load_config                                 # noqa: E402
from src.phone import build, export                                # noqa: E402
from src.research import futures                                  # noqa: E402
from src.research.service import ResearchService                   # noqa: E402

ENOUGH = 0.85                          # share of the index members that must be valued, or the old page stays


def make(quick: bool = False) -> dict[str, dict]:
    """The four data files, or an error that says what is missing.  Prices are always refreshed: the page says when it was made."""
    service = ResearchService(load_config())
    service.prices.load()
    for attempt in range(1 if quick and service.snapshot is not None else 3):       # a source may refuse for a minute when everything is asked at once
        if attempt:
            service.status.errors = {}
            time.sleep(45)
        service.cycle()
        waiting = [t for t in service.universe.tickers if service.company(t) is None]
        print(f"Round {attempt + 1}: {len(service.universe.tickers) - len(waiting)} of {len(service.universe.tickers)} companies", flush=True)
        if len(waiting) <= 5 and "quotes" not in service.status.errors:
            break
    if "quotes" in service.status.errors:
        raise SystemExit(f"No prices arrived, so the page was not made: {service.status.errors['quotes']}")
    service.markets.board.ask([c.symbol for c in futures.ON_INDICES] + [c.symbol for c in futures.ALL.values() if c.source == "bme"])          # slow exchanges, meanwhile
    export.wait_for_world(service)
    if service.snapshot is None:
        raise SystemExit(f"No analysis could be made: {service.status.errors}")
    covered = sum(service.company(t) is not None for t in service.universe.tickers) / len(service.universe.tickers)
    if covered < ENOUGH:
        raise SystemExit(f"Only {covered:.0%} of the companies could be analysed, so the page was not replaced: {dict(list(service.status.errors.items())[:5])}")
    service.markets.board.finish(60 if quick else 900)                              # Frankfurt asks for half a minute between requests
    return export.collect(service)


def main() -> None:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--out", default="site")
    ask.add_argument("--quick", action="store_true")
    options = ask.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    start = time.time()
    files = make(options.quick)
    out = build.write_site(files, Path(options.out))
    print(f"{len(files['core']['companies'])} companies written to {out} in {time.time() - start:.0f} s")


if __name__ == "__main__":
    main()
