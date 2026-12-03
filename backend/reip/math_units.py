"""Exact unit algebra for user-defined mathematical models."""

from dataclasses import dataclass
from fractions import Fraction


class UnitError(ValueError):
    pass


@dataclass(frozen=True)
class Unit:
    dimensions: tuple[tuple[str, int], ...] = ()
    scale: Fraction = Fraction(1)

    def combine(self, other, sign=1):
        dimensions = dict(self.dimensions)
        for key, exponent in other.dimensions:
            dimensions[key] = dimensions.get(key, 0) + exponent * sign
        return Unit(
            tuple(sorted((key, n) for key, n in dimensions.items() if n)),
            self.scale * other.scale**sign,
        )

    def power(self, exponent):
        return Unit(
            tuple((key, n * exponent) for key, n in self.dimensions if n * exponent),
            self.scale**exponent,
        )


ONE = Unit()
CURRENCIES = {"RUB", "USD", "EUR", "CNY", "KZT", "BYN", "TRY"}
ALIASES = {
    "1": "",
    "index": "",
    "coefficient": "",
    "м": "m",
    "км": "km",
    "м²": "m²",
    "m2": "m²",
    "м2": "m²",
    "сотка": "sotka",
    "га": "ha",
    "₽": "RUB",
    "year": "years",
}


def unit(name, currency=None):
    if not name:
        return ONE
    name = ALIASES.get(name, name)
    if not name:
        return ONE
    if "/" in name:
        left, right = name.split("/", 1)
        if not left or not right:
            raise UnitError("unit_unknown")
        return unit(left, currency).combine(unit(right, currency), -1)
    if name == "currency":
        if not currency:
            raise UnitError("currency_required")
        name = currency
    if name in CURRENCIES:
        return Unit(((f"money:{name}", 1),))
    if name in {"m", "km", "m²", "sotka", "ha"}:
        exponent = 1 if name in {"m", "km"} else 2
        return Unit(
            (("length", exponent),),
            Fraction({"km": 1000, "sotka": 100, "ha": 10000}.get(name, 1)),
        )
    if name == "%":
        return Unit(scale=Fraction(1, 100))
    if name in {"years", "rooms", "objects", "observations"}:
        return Unit(((name, 1),))
    raise UnitError("unit_unknown")


def normalised_currency(value):
    if value is not None and value not in CURRENCIES:
        raise UnitError("currency_unknown")
    return value


def same_units(*items):
    if any(item != items[0] for item in items[1:]):
        raise UnitError("unit_mismatch")
    return items[0]
