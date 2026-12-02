"""Pack-size parser, unit-price maths and a tiny EUR -> PLN converter.

Recognises the number of pieces in a pack from Polish, German and English
product titles, e.g.::

    "Zestaw 4x Filtr HEPA ..."        -> 4
    "6 szt. Worki na kurz"            -> 6
    "4 sztuki"                        -> 4
    "4er Pack Seitenbürsten"          -> 4
    "6 pack HEPA filters"             -> 6
    "zestaw 2"                        -> 2
    "Pack of 8", "Doppelpack"         -> 8, 2

Design notes
------------
* Several rules can fire on one title. Each rule has a priority; the highest
  priority wins, ties go to the leftmost match. ("explicit" piece counts like
  "4 szt." beat the vaguer "zestaw 2".)
* Mixed bundles such as "2x Filtr + 2x Szczotka" are summed (4 pieces), because
  the price per *piece* is still price / total pieces.
* A bare "x4" is deliberately NOT supported: it collides with model names such
  as "Xiaomi X10+" (that would otherwise read as 10 pieces).
* No match -> quantity 1 (single item).

Only the standard library is used.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Union

MAX_QTY = 100
CENT = Decimal("0.01")

Number = Union[int, float, str, Decimal]

# --------------------------------------------------------------------------
# Quantity parsing
# --------------------------------------------------------------------------

_NOT_PART_OF_WORD = r"(?<![\w.,/-])"  # don't start inside "S10", "1.5", "a-4"

# (rule name, priority, compiled regex with the quantity in group 1)
_RULES: list[tuple[str, int, re.Pattern[str]]] = [
    (
        "unit_word",
        3,
        re.compile(
            _NOT_PART_OF_WORD
            + r"(\d{1,3})\s?-?\s?"
            r"(?:sztuki|sztuk|sztuka|szt\.?|pcs\.?|pc\.?|pieces?|"
            r"st[üu]e?ck|stk\.?|st\.|units?)(?![A-Za-zÀ-ž])",
            re.IGNORECASE,
        ),
    ),
    (
        "multiplier",  # 4x / 4 x / 4×  (but not 10x10 and not a model like "X10")
        3,
        re.compile(_NOT_PART_OF_WORD + r"(\d{1,3})\s?[x×](?![\w])", re.IGNORECASE),
    ),
    (
        "er_pack",  # 4er Pack / 6er-Set / 10er Packung
        3,
        re.compile(
            _NOT_PART_OF_WORD + r"(\d{1,3})\s?er[\s-]?(?:pack(?:ung)?|set|pak)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "n_pack",  # 6 pack / 6-pack / 4pk / 10-pak
        2,
        re.compile(_NOT_PART_OF_WORD + r"(\d{1,3})\s?-?\s?(?:pack|pak|pk)\b", re.IGNORECASE),
    ),
    (
        "pack_of",  # pack of 6 / set of 4 / 4er? no -> "Set von 4"
        2,
        re.compile(r"\b(?:pack|set|bundle|kit|box)\s+(?:of|von)\s+(\d{1,3})\b", re.IGNORECASE),
    ),
    (
        "set_word",  # zestaw 2 / komplet 3 / Set 2
        1,
        re.compile(r"\b(?:zestaw|komplet|set)\s+(\d{1,3})\b(?!\s?[.,]\d)", re.IGNORECASE),
    ),
]

_WORD_RULES: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"\bdoppel-?pack\b|\bdwu-?pak\b|\btwin[\s-]?pack\b|\bdouble[\s-]?pack\b", re.I), 2),
    (re.compile(r"\bdreier-?pack\b|\btr[oó]j-?pak\b|\btriple[\s-]?pack\b", re.I), 3),
]

# Text between two matches that marks them as *different* items in a bundle.
_BUNDLE_GLUE = re.compile(r"(?:\s\+\s|\s&\s|\sund\s|\soraz\s|\sand\s|\splus\s)", re.IGNORECASE)


@dataclass(frozen=True)
class PackInfo:
    qty: int
    rule: str  # which rule decided ("default" if nothing matched)
    matched: str  # the matched text, "" for default

    @property
    def explicit(self) -> bool:
        return self.rule != "default"


def parse_pack(title: str) -> PackInfo:
    """Return the number of pieces in the pack described by ``title``."""
    if not title:
        return PackInfo(1, "default", "")

    found: list[tuple[int, int, int, str, str]] = []  # (priority, start, qty, rule, text)
    for rule, prio, rx in _RULES:
        for m in rx.finditer(title):
            qty = int(m.group(1))
            if 1 <= qty <= MAX_QTY:
                found.append((prio, m.start(), qty, rule, m.group(0)))
    for rx, qty in _WORD_RULES:
        m = rx.search(title)
        if m:
            found.append((3, m.start(), qty, "word", m.group(0)))

    if not found:
        return PackInfo(1, "default", "")

    best_prio = max(f[0] for f in found)
    top = sorted((f for f in found if f[0] == best_prio), key=lambda f: f[1])

    # Mixed bundle? "2x Filtr + 2x Szczotka" -> sum the distinct items.
    chosen = [top[0]]
    for nxt in top[1:]:
        prev = chosen[-1]
        between = title[prev[1] + len(prev[4]) : nxt[1]]
        if _BUNDLE_GLUE.search(between):
            chosen.append(nxt)
    qty = sum(c[2] for c in chosen)
    if qty > MAX_QTY:
        qty = chosen[0][2]
        chosen = [chosen[0]]
    first = chosen[0]
    return PackInfo(qty, first[3], " + ".join(c[4].strip() for c in chosen))


def parse_pack_quantity(title: str) -> int:
    """Convenience wrapper returning only the quantity."""
    return parse_pack(title).qty


# --------------------------------------------------------------------------
# Money helpers
# --------------------------------------------------------------------------


def to_decimal(value: Number) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def round_money(value: Number) -> Decimal:
    """Round to whole grosze / cents, half-up (what shoppers expect)."""
    return to_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def unit_price(total_price: Number, qty: int) -> Decimal:
    """Exact price per piece, rounded to 0.01."""
    if qty < 1:
        raise ValueError("qty must be >= 1")
    return round_money(to_decimal(total_price) / qty)


def unit_price_from_title(title: str, total_price: Number) -> tuple[int, Decimal]:
    """Parse the pack size from ``title`` and return ``(qty, unit_price)``."""
    qty = parse_pack_quantity(title)
    return qty, unit_price(total_price, qty)


# --------------------------------------------------------------------------
# Currency
# --------------------------------------------------------------------------

DEFAULT_EUR_PLN = Decimal("4.30")


@dataclass(frozen=True)
class CurrencyConverter:
    """EUR <-> PLN with a configurable rate (1 EUR = ``eur_pln`` PLN).

    The rate can be set via the ``EUR_PLN_RATE`` environment variable
    (comma or dot decimals), see :meth:`from_env`.
    """

    eur_pln: Decimal = DEFAULT_EUR_PLN

    def __post_init__(self) -> None:
        object.__setattr__(self, "eur_pln", to_decimal(self.eur_pln))
        if self.eur_pln <= 0:
            raise ValueError("eur_pln must be positive")

    @classmethod
    def from_env(cls, var: str = "EUR_PLN_RATE") -> "CurrencyConverter":
        raw = (os.environ.get(var) or os.environ.get("EUR_TO_PLN") or "").strip().replace(",", ".")
        return cls(Decimal(raw)) if raw else cls()

    def convert(self, amount: Number, src: str, dst: str) -> Decimal:
        src, dst = src.upper(), dst.upper()
        amount = to_decimal(amount)
        if src == dst:
            return round_money(amount)
        if (src, dst) == ("EUR", "PLN"):
            return round_money(amount * self.eur_pln)
        if (src, dst) == ("PLN", "EUR"):
            return round_money(amount / self.eur_pln)
        raise ValueError(f"unsupported conversion {src}->{dst}")

    def to_pln(self, amount: Number, currency: str) -> Decimal:
        return self.convert(amount, currency, "PLN")

    def unit_price_pln(self, total_price: Number, currency: str, qty: int) -> Decimal:
        """Per-piece price in PLN. Divides first, converts the *exact* value
        afterwards, so rounding errors don't pile up."""
        exact = to_decimal(total_price) / qty
        if currency.upper() == "EUR":
            exact *= self.eur_pln
        return round_money(exact)


def cheapest(values: Iterable[Decimal]) -> Decimal | None:
    values = list(values)
    return min(values) if values else None
