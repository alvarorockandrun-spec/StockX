"""Two languages from one source.

The code is written in English.  An import hook, installed when ``src`` or ``ui``
is imported, makes every f-string and every catalogued literal of those packages
produce a ``T``: a normal English ``str`` that also carries its Spanish version.
Comparisons, dictionary keys and files keep using the English value, so switching
language can never change a calculation.  Screens call ``tr`` at the very end.

The catalogue is ``src/locale/es.py``: English template → Spanish template.  In a
template ``{0}`` is the first inserted value.  ``{0|up=al alza|down=a la baja}``
chooses the Spanish for a given English value, with ``*`` for any other.
Numbers and dates inserted into text are converted by themselves (1,234.5 → 1.234,5).
"""

from __future__ import annotations

import ast
import importlib.abc
import importlib.machinery
import re
import sys
import threading
from functools import lru_cache
from pathlib import Path

from .locale.es import ES

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("ui", "src")
SKIP = ("src.i18n", "src.locale", "src.config", "src.dashboard", "src.education", "src.main", "ui.theme")
LANGUAGES = {"en": "English", "es": "Español"}

_SEEN: dict[str, str] = {}                 # English → Spanish of recent texts, for those that lost their class on the way
_OLDER: dict[str, str] = {}                # the generation before
_NAMES: set[str] = set()                   # company names: never translated
_LOWER = {k.lower(): v for k, v in ES.items() if len(k) < 60 and "{" not in k}
_LOCK = threading.Lock()


class T(str):
    """English text that knows its Spanish version."""

    def __new__(cls, en: str, es: str) -> "T":
        self = cls.piece(en, es)
        if en != es and len(en) > 3 and en[:1] != "<":
            if len(_SEEN) > 60_000:
                with _LOCK:
                    if len(_SEEN) > 60_000:
                        _OLDER.clear()
                        _OLDER.update(_SEEN)
                        _SEEN.clear()
            _SEEN[str.__str__(self)] = self.es
        return self

    @classmethod
    def piece(cls, en: str, es: str) -> "T":
        """Part of a text.  It is not remembered: "0" cut from one sentence says nothing about the next "0"."""
        self = super().__new__(cls, en)
        self.es = es.es if isinstance(es, T) else es               # a Spanish sentence whose numbers were already converted
        return self

    def __reduce__(self):
        return T, (str.__str__(self), self.es)

    def __format__(self, spec: str) -> str:
        return self if not spec else T(str.__format__(self, spec), format(self.es, spec))

    def __add__(self, other):
        return T(str.__add__(self, other), self.es + spanish(other)) if isinstance(other, str) else NotImplemented

    def __radd__(self, other):
        return T(str.__add__(other, self), spanish(other) + self.es) if isinstance(other, str) else NotImplemented

    def __getitem__(self, at):
        return T.piece(str.__getitem__(self, at), self.es[at] if isinstance(at, slice) or len(self.es) > at >= -len(self.es) else "")

    def replace(self, old, new, count=-1):
        return T(str.replace(self, old, new, count), self.es.replace(plain(old), spanish(new), count))

    def split(self, sep=None, maxsplit=-1):
        a, b = str.split(self, sep, maxsplit), self.es.split(sep, maxsplit)
        return [T.piece(x, y) for x, y in zip(a, b)] if len(a) == len(b) else a

    def partition(self, sep):
        return tuple(T.piece(x, y) for x, y in zip(str.partition(self, sep), self.es.partition(sep)))


def _both(name: str):
    def method(self, *args):
        return T(getattr(str, name)(self, *args), getattr(self.es, name)(*args))
    return method


for _name in ("lower", "upper", "capitalize", "title", "strip", "lstrip", "rstrip", "removesuffix", "removeprefix"):
    setattr(T, _name, _both(_name))


# ══════════════════════════════════════════════════════════════════════════
#  Looking things up
# ══════════════════════════════════════════════════════════════════════════
def plain(x) -> str:
    return str.__str__(x) if isinstance(x, str) else str(x)


def spanish(x) -> str:
    """Spanish version of any value that is about to be shown."""
    if isinstance(x, T):
        return x.es
    if not isinstance(x, str):
        return str(x)
    if not x or x in _NAMES:
        return x
    found = ES.get(x) or _SEEN.get(x) or _OLDER.get(x)
    if found is None and x.islower():                      # "basic materials" from "Basic Materials"
        found = _LOWER.get(x)
        found = found.lower() if found else None
    elif found is None and x[0].isupper() and x[1:2].islower():             # "Results published" from "results published"
        found = ES.get(x[0].lower() + x[1:])
        found = found[:1].upper() + found[1:] if found else None
    return found if found is not None and "{" not in found else x


def protect(names) -> None:
    """Company names that happen to be words (Target, Gap) stay as they are."""
    _NAMES.update(plain(n) for n in names)


_MONTHS = {"January": "enero", "February": "febrero", "March": "marzo", "April": "abril", "May": "mayo", "June": "junio", "July": "julio",
           "August": "agosto", "September": "septiembre", "October": "octubre", "November": "noviembre", "December": "diciembre",
           "Jan": "ene", "Feb": "feb", "Mar": "mar", "Apr": "abr", "Jun": "jun", "Jul": "jul", "Aug": "ago", "Sep": "sep", "Oct": "oct",
           "Nov": "nov", "Dec": "dic", "Monday": "lunes", "Tuesday": "martes", "Wednesday": "miércoles", "Thursday": "jueves", "Friday": "viernes",
           "Saturday": "sábado", "Sunday": "domingo", "Mon": "lun", "Tue": "mar", "Wed": "mié", "Thu": "jue", "Fri": "vie", "Sat": "sáb", "Sun": "dom"}
_MONTH = re.compile(r"\b(" + "|".join(_MONTHS) + r")\b")
_SWAP = str.maketrans(",.", ".,")


def dates(text: str, short: bool = False) -> str:
    """*short* tells the abbreviated "May" from the whole word."""
    return _MONTH.sub(lambda m: "may" if short and m.group(1) == "May" else _MONTHS[m.group(1)], text)


def digits(text: str) -> str:
    """1,234.5 → 1.234,5"""
    return text.translate(_SWAP)


_DAY = re.compile(r"\b(\d{1,2}) (enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\b")
_YEAR = re.compile(r"\b(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre) (\d{4})\b")
_OVER = re.compile(r"\b(un|del) más de un\b")
_EXPECTS = re.compile(r"\b([Ee]l modelo espera) (?=\d[\d.,]*%)")
_ARTICLE = re.compile(r"\b([Dd]e|[Aa]) el (?=[a-z0-9])")


def polish(text: str) -> str:
    """Joins that only show once the pieces are together: "3 marzo" → "3 de marzo", "de el" → "del"."""
    text = _YEAR.sub(r"\1 de \2", _DAY.sub(r"\1 de \2", text))
    text = _OVER.sub(lambda m: "más de un" if m.group(1) == "un" else "de más de un", _EXPECTS.sub(r"\1 un ", text))
    return _ARTICLE.sub(lambda m: {"de": "del", "a": "al", "De": "Del", "A": "Al"}[m.group(1)] + " ", text)


def both(x) -> list[str] | str:
    """[English, Spanish] of a text about to be shown, or the text alone when they are the same."""
    english, other = plain(x), polish(spanish(x))
    return english if english == other else [english, other]


# ══════════════════════════════════════════════════════════════════════════
#  What the hook calls
# ══════════════════════════════════════════════════════════════════════════
_SLOT = re.compile(r"\{(\d+)((?:\|[^{}|=]*=[^{}|]*)*)\}")


@lru_cache(maxsize=None)
def _parts(template: str) -> list:
    """Text pieces and slots (index, {English: Spanish}) of a Spanish template."""
    out, at = [], 0
    for m in _SLOT.finditer(template):
        out.append(template[at:m.start()].replace("{{", "{").replace("}}", "}"))
        choices = dict(c.split("=", 1) for c in m.group(2).split("|") if c)
        out.append((int(m.group(1)), choices))
        at = m.end()
    out.append(template[at:].replace("{{", "{").replace("}}", "}"))
    return out


def fstring(key: str, inside: tuple, *args):
    """An f-string.  *inside* marks values within an HTML tag, which stay as they are."""
    english = key.format(*args)
    template = ES.get(key)
    if template is None:
        if not any(isinstance(a, str) and spanish(a) != plain(a) and not t for a, t in zip(args, inside)):
            return plain(english)
        template = key
    out = []
    for piece in _parts(template):
        if isinstance(piece, str):
            out.append(piece)
            continue
        i, choices = piece
        word = plain(args[i])
        out.append(choices[word] if word in choices else choices["*"] if "*" in choices else word if inside[i] else spanish(args[i]))
    return T(plain(english), "".join(out))


def value(x, conversion: str, spec: str):
    """One inserted value with a format, such as {x:,.1f} or {day:%b}."""
    if conversion:
        x = {"r": repr, "s": str, "a": ascii}[conversion](x)
    if isinstance(x, T):
        return T(plain(format(plain(x), spec)), format(x.es, spec))
    text = format(x, spec)
    if isinstance(x, str) or isinstance(x, bool):
        return text
    other = dates(text, "%b" in spec) if hasattr(x, "strftime") else digits(text)
    return T(text, other) if other != text else text


@lru_cache(maxsize=None)
def literal(text: str) -> T:
    return T(text, ES[text])


def joined(separator: str, items):
    """``separator.join(items)``.  Single words between spaces may be parts of a name, so only whole texts are looked up there."""
    items = list(items)
    listed = separator not in ("", " ")
    other = [i.es if isinstance(i, T) else spanish(i) if listed or " " in i else i for i in items]
    if not isinstance(separator, T) and all(a == plain(b) for a, b in zip(other, items)):
        return separator.join(items)
    return T(plain(separator).join(plain(i) for i in items), spanish(separator).join(other))


# ══════════════════════════════════════════════════════════════════════════
#  The hook
# ══════════════════════════════════════════════════════════════════════════
def template_of(node: ast.JoinedStr) -> tuple[str, tuple[bool, ...]]:
    """The catalogue key of an f-string and which values sit inside an HTML tag."""
    key, flags, i = "", [], 0
    for v in node.values:
        if isinstance(v, ast.Constant):
            key += v.value.replace("{", "{{").replace("}", "}}")
        else:
            flags.append(key.rfind("<") > key.rfind(">") and bool(re.match(r"</?[a-zA-Z]", key[key.rfind("<"):])))
            key += "{%d}" % i
            i += 1
    return key, tuple(flags)


class _Rewrite(ast.NodeTransformer):
    def _call(self, name: str, *args: ast.expr) -> ast.Call:
        return ast.Call(ast.Name(f"_i18n_{name}", ast.Load()), list(args), [])

    def _block(self, node):
        first = node.body[0] if node.body else None
        doc = isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
        self.generic_visit(node)
        if doc:
            node.body[0] = first
        return node

    visit_Module = visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _block

    def visit_Expr(self, node):
        return node if isinstance(node.value, ast.Constant) else self.generic_visit(node)

    def visit_match_case(self, node):
        node.body = [self.visit(n) for n in node.body]
        return node

    def visit_Constant(self, node):
        return ast.copy_location(self._call("literal", node), node) if isinstance(node.value, str) and node.value in ES else node

    def visit_JoinedStr(self, node):
        key, flags = template_of(node)
        if not flags:
            return self.visit_Constant(ast.copy_location(ast.Constant(key.replace("{{", "{").replace("}}", "}")), node))
        args = []
        for v in node.values:
            if isinstance(v, ast.FormattedValue):
                inner = self.visit(v.value)
                if v.format_spec is not None or v.conversion != -1:
                    conversion = chr(v.conversion) if v.conversion != -1 else ""
                    inner = self._call("value", inner, ast.Constant(conversion), v.format_spec or ast.Constant(""))
                args.append(inner)
        flag_node = ast.Tuple([ast.Constant(f) for f in flags], ast.Load())
        return ast.copy_location(self._call("fstring", ast.Constant(key), flag_node, *args), node)

    def visit_Call(self, node):
        text = node.func.value if isinstance(node.func, ast.Attribute) and node.func.attr == "join" else None
        self.generic_visit(node)
        if text is not None and len(node.args) == 1 and not node.keywords and (
                isinstance(text, ast.JoinedStr) or isinstance(text, ast.Constant) and isinstance(text.value, str)):
            return ast.copy_location(self._call("joined", node.func.value, node.args[0]), node)
        return node


def rewrite(source: str, filename: str) -> ast.Module:
    tree = _Rewrite().visit(ast.parse(source, filename))
    at = 0
    while at < len(tree.body) and (isinstance(tree.body[at], ast.ImportFrom) and tree.body[at].module == "__future__" or
                                   at == 0 and isinstance(tree.body[0], ast.Expr)):
        at += 1
    tree.body.insert(at, ast.ImportFrom("src.i18n", [ast.alias(n, f"_i18n_{n}") for n in ("fstring", "value", "literal", "joined")], 0))
    return ast.fix_missing_locations(tree)


class _Loader(importlib.machinery.SourceFileLoader):
    """Compiles from source every time, so that rewritten code never reaches __pycache__."""

    def get_code(self, fullname):
        path = self.get_filename(fullname)
        return compile(rewrite(Path(path).read_text(encoding="utf-8-sig"), path), path, "exec", dont_inherit=True)


class _Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname.split(".")[0] not in PACKAGES or fullname in PACKAGES or fullname.startswith(SKIP):
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        if spec and spec.origin and spec.origin.endswith(".py") and Path(spec.origin).is_relative_to(ROOT):
            spec.loader = _Loader(fullname, spec.origin)
            return spec
        return None


def install() -> None:
    if not any(type(f).__name__ == "_Finder" for f in sys.meta_path):
        sys.meta_path.insert(0, _Finder())


install()
