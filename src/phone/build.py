"""Puts the phone page together, as a folder to host or as a single file to send to the phone."""

from __future__ import annotations

import base64
import gzip
import json
from pathlib import Path

from ..config import ROOT_DIR, user_file
from ..utils.persistence import atomic_write_json
from . import export

WEB = Path(__file__).parent / "web"
CHART = ROOT_DIR / "static" / "market"                     # the interactive chart is the same one as in the app
PIECES = ("chart.js", "live.js", "lightweight-charts.js")
MIME = {".woff2": "font/woff2", ".png": "image/png"}


def address() -> dict[str, str]:
    """Where the user put the page: {"project": …, "page": …}, or nothing.  Not in the watchlist file, which the open app also writes."""
    try:
        return dict(json.loads(user_file("data/phone.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def save_address(project: str, page: str) -> None:
    atomic_write_json(user_file("data/phone.json"), {"project": project, "page": page})


def write_site(files: dict[str, dict], out: Path) -> Path:
    """A folder that any web server can serve."""
    data = {f"data/{name}.json": export.dumps(content).encode("utf-8") for name, content in files.items()}       # all of it, before touching the folder
    page = {source.name: source.read_bytes() for source in WEB.iterdir() if source.is_file()}
    page |= {f"market/{name}": (CHART / name).read_bytes() for name in (*PIECES, "market.css")}
    page["sw.js"] = page["sw.js"].replace(b"BUILD", str(files["core"]["built"]).encode())
    for name, body in (page | data).items():
        target = Path(out) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
    return Path(out)


def single_file(files: dict[str, dict], personal: str = "", language: str = "") -> bytes:
    """The whole page in one HTML file that works without a server.

    *personal* is a code made by :func:`pack`.  It opens in *language* ("en" or "es"), or in the phone's own.
    """
    text = {name: (WEB / name).read_text(encoding="utf-8") for name in ("index.html", "app.css", "app.js")}
    css = text["app.css"]
    looks = (CHART / "market.css").read_text(encoding="utf-8")
    for font in ("sans.woff2", "serif.woff2"):
        css = css.replace(f"url({font})", f"url({_inline(WEB / font)})")
    blobs = "".join(f'<script type="text/plain" id="d-{name}">{base64.b64encode(gzip.compress(export.dumps(content).encode("utf-8"), 9)).decode()}</script>\n'
                    for name, content in files.items())
    blobs += "".join(f'<script type="text/plain" id="m-{name[:-3]}">{base64.b64encode(gzip.compress((CHART / name).read_bytes(), 9)).decode()}</script>\n' for name in PIECES)
    if personal:
        blobs += f'<script type="text/plain" id="d-mine">{personal}</script>\n'
    page = text["index.html"]
    for old, new in (('<html lang="en">', f'<html lang="en" data-lang="{language}">'), ('<link rel="manifest" href="manifest.webmanifest">\n', ""), ('<link rel="icon" href="icon-192.png">', f'<link rel="icon" href="{_inline(WEB / "icon-192.png")}">'),
                     ('<link rel="apple-touch-icon" href="icon-180.png">\n', ""), ('<link rel="stylesheet" href="app.css">', f'<style>\n{css}</style>\n<style id="mk-style">\n{looks}</style>'),
                     ('<script src="app.js"></script>', f"{blobs}<script>\n{text['app.js']}</script>")):
        if page.count(old) != 1:
            raise ValueError(f"index.html no longer contains {old.strip()}")
        page = page.replace(old, new)
    return page.encode("utf-8")


def _inline(path: Path) -> str:
    return f"data:{MIME[path.suffix]};base64,{base64.b64encode(path.read_bytes()).decode()}"


def pack(watches: dict, positions=()) -> str:
    """The user's own list as the short code that the phone page reads and writes: [[ticker, shares, paid, below, above, note], …]"""
    rows: dict[str, list] = {t: [t, None, None, w.alert_below, w.alert_above, w.note or None] for t, w in watches.items()}
    held: dict[str, tuple[float, float]] = {}
    for p in positions:
        shares, cost = held.get(p.ticker, (0.0, 0.0))
        held[p.ticker] = (shares + p.shares, cost + p.shares * p.entry_price)
    for t, (shares, cost) in held.items():
        row = rows.setdefault(t, [t, None, None, None, None, None])
        row[1:3] = [round(shares, 6), round(cost / shares, 6) if shares else None]
    for row in rows.values():
        while row[-1] is None:                                          # shorter, so that the square code stays easy to read
            row.pop()
    body = json.dumps(list(rows.values()), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "SA1." + base64.urlsafe_b64encode(body).decode().rstrip("=")
