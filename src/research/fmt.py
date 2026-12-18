"""Number formatting shared by the written readings and the web pages."""

from __future__ import annotations

import math
from datetime import date, datetime

from ..i18n import T, plain, spanish
from ..i18n import digits as comma

SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£"}
DASH = "–"


def _bad(x) -> bool:
    try:
        return x is None or not math.isfinite(float(x))
    except (TypeError, ValueError):
        return True


def price(x, currency: str = "", digits: int | None = None) -> str:
    if _bad(x):
        return DASH
    if digits is None:
        digits = 3 if abs(x) < 1 else 2 if abs(x) < 10_000 else 0
    return _money("−" if x < 0 else "", format(abs(x), f",.{digits}f"), SYMBOLS.get(currency, ""))


def _money(sign: str, amount: str, symbol: str) -> str:
    """€1,234.50 in English, 1.234,50 € in Spanish."""
    return T(sign + symbol + amount, sign + comma(amount) + (f"\u00a0{symbol}" if symbol else ""))


def big(x, currency: str = "") -> str:
    """1234567890 → $1.23bn"""
    if _bad(x):
        return DASH
    sign, x, symbol = "−" if x < 0 else "", abs(float(x)), SYMBOLS.get(currency, "")
    for size, unit in ((1e12, "tn"), (1e9, "bn"), (1e6, "m"), (1e3, "k")):
        if x >= size:
            v = x / size
            return T(sign + symbol + _short(v) + unit, sign + _spanish_big(x, symbol))
    return _money(sign, format(x, ",.0f"), symbol)


def _short(v: float) -> str:
    return format(v, f",.{2 if v < 10 else 1 if v < 100 else 0}f")


def _spanish_big(x: float, symbol: str) -> str:
    """Spanish reports count in millions: 24.100 M€.  A billón is a million millions."""
    if x >= 1e12:
        return comma(_short(x / 1e12)) + "\u00a0bill." + (f"\u00a0{symbol}" if symbol else "")
    if x >= 1e6:
        return comma(format(x / 1e6, ",.0f" if x >= 1e8 else ",.1f")) + f"\u00a0M{symbol}"
    return comma(format(x, ",.0f")) + (f"\u00a0{symbol}" if symbol else "")


def pct(x, digits: int = 1, sign: bool = False) -> str:
    """0.123 → 12.3%"""
    if _bad(x):
        return DASH
    value = round(float(x) * 100, digits)
    lead = "−" if value < 0 else "+" if sign and value > 0 else ""
    return f"{lead}{abs(value):,.{digits}f}%"


def times(x, digits: int = 1) -> str:
    if _bad(x):
        return DASH
    value = round(float(x), digits) + 0.0          # −0.04 → 0.0, without a stray minus
    return f"{'−' if value < 0 else ''}{abs(value):,.{digits}f}×"


def number(x, digits: int = 1) -> str:
    return DASH if _bad(x) else f"{'−' if x < 0 else ''}{abs(x):,.{digits}f}"


_MONTHS = (T("January", "enero"), T("February", "febrero"), T("March", "marzo"), T("April", "abril"), T("May", "mayo"), T("June", "junio"), T("July", "julio"), T("August", "agosto"),
           T("September", "septiembre"), T("October", "octubre"), T("November", "noviembre"), T("December", "diciembre"))


def month_of(when) -> T:
    """A date → March 2027"""
    name = _MONTHS[when.month - 1]
    return T(f"{plain(name)} {when.year}", f"{name.es} de {when.year}")


def day(value, with_year: bool = True) -> str:
    """ISO string / date → 4 Mar 2026"""
    if not value:
        return DASH
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if not isinstance(value, (date, datetime)):
        return str(value)
    return f"{value.day} {value:%b}" + (f" {value.year}" if with_year else "")


def plural(n: int, word: str, many: str | None = None) -> str:
    shown, word = format(n, ","), plain(word) if n == 1 else plain(many) if many else plain(word) + "s"
    return T(f"{shown} {word}", f"{comma(shown)} {spanish(word)}")


def join(items: list[str]) -> str:
    items = [i for i in items if i]
    if len(items) < 2:
        return items[0] if items else ""
    words = [spanish(i) for i in items]
    last = words[-1].lower()
    conjunction = "e" if last.startswith(("i", "í", "hi")) and not last.startswith(("ia", "ie", "hie", "ibex", "ishares")) else "y"
    return T(", ".join(plain(i) for i in items[:-1]) + f" and {plain(items[-1])}", ", ".join(words[:-1]) + f" {conjunction} {words[-1]}")
