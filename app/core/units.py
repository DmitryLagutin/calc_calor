"""Единицы питательных веществ.

Белки, жиры и углеводы хранятся в целых десятых грамма: суммы за неделю
и месяц тогда совпадают с ручным подсчётом до последнего знака.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

_NBSP = " "


class UnitError(ValueError):
    """Значение не является числом."""


def to_number(value: object) -> Decimal:
    """Привести ввод человека или модели к Decimal: «12,5», 12.5, «150 г»."""
    if isinstance(value, bool):
        raise UnitError("не число")
    if isinstance(value, (int, Decimal)):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))
    text = str(value or "").strip().lower()
    for suffix in ("ккал", "кал", "гр", "г", "kcal", "g"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
            break
    text = text.replace(_NBSP, "").replace(" ", "").replace(",", ".")
    if not text:
        raise UnitError("пустое значение")
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise UnitError(f"не число: {value!r}") from exc


def grams_to_dg(value: object) -> int:
    """Граммы -> целые десятые грамма, отрицательное считается нулём."""
    number = to_number(value)
    return max(0, int((number * 10).quantize(Decimal("1"), rounding=ROUND_HALF_UP)))


def to_int(value: object) -> int:
    """Целое неотрицательное: граммы порции, ккал."""
    number = to_number(value)
    return max(0, int(number.quantize(Decimal("1"), rounding=ROUND_HALF_UP)))


def dg_to_g(value: int) -> float:
    return round(value / 10, 1)


def format_kcal(kcal: int) -> str:
    """1234 -> '1 234 ккал'."""
    sign = "-" if kcal < 0 else ""
    return f"{sign}{abs(kcal):,}".replace(",", _NBSP) + f"{_NBSP}ккал"


def format_grams(dg: int) -> str:
    """Десятые грамма -> '12 г' или '12,5 г'."""
    grams = dg / 10
    text = f"{grams:.0f}" if dg % 10 == 0 else f"{grams:.1f}".replace(".", ",")
    return f"{text}{_NBSP}г"


def kcal_from_macros(protein_dg: int, fat_dg: int, carbs_dg: int) -> int:
    """Энергия по коэффициентам Этуотера: 4 / 9 / 4 ккал на грамм."""
    return round((protein_dg * 4 + fat_dg * 9 + carbs_dg * 4) / 10)
