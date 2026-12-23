"""Integer micro-USD helpers. Rounding is always stated, never left to floats."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from clipfactory.core.models import MICRO

BPS = 10_000
_NUMBER = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+")


def exact(x: int | float | str | Decimal | Fraction) -> Fraction:
    """The number as written: 0.1 means one tenth, not the nearest binary float."""
    return x if isinstance(x, Fraction) else Fraction(str(x))


def round_half_up(x: Fraction) -> int:
    return (2 * x.numerator + x.denominator) // (2 * x.denominator)


def share_floor(amount: int, bps: int) -> int:
    return amount * bps // BPS


def fee_ceil(amount: int, bps: int) -> int:
    """Fees round up, so what we expect to receive is never overstated."""
    return -(-amount * bps // BPS)


def parse_usd(text: str) -> int:
    """'$1,234.56', '(3.00)' or '-3' to micro-USD. Anything ambiguous is refused."""
    s = text.strip().replace("\u2212", "-")
    negative = s.startswith("(") and s.endswith(")")
    if negative:
        s = s[1:-1].strip()
    if s.startswith("-"):
        if negative:
            raise ValueError(f"cannot read amount '{text}'")
        negative, s = True, s[1:].strip()
    s = s.removeprefix("USD").removesuffix("USD").strip().removeprefix("$").strip()
    if not _NUMBER.fullmatch(s):
        raise ValueError(f"cannot read amount '{text}'")
    try:
        micros = Decimal(s.replace(",", "")) * MICRO
    except InvalidOperation:
        raise ValueError(f"cannot read amount '{text}'") from None
    if micros != micros.to_integral_value():
        raise ValueError(f"'{text}' is finer than one millionth of a dollar")
    return -int(micros) if negative else int(micros)


def usd(micros: int | None) -> str:
    if micros is None:
        return "n/a"
    cents = round_half_up(Fraction(abs(micros), MICRO // 100))
    sign = "-" if micros < 0 and cents else ""
    return f"{sign}${cents // 100:,}.{cents % 100:02d}"
