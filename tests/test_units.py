import pytest

from app.core.units import (
    UnitError, format_grams, format_kcal, grams_to_dg, kcal_from_macros, to_int,
)


@pytest.mark.parametrize("value, expected", [(12.5, 125), ("12,5", 125), ("7 г", 70), (0.04, 0), (-3, 0)])
def test_grams_to_tenths(value, expected):
    assert grams_to_dg(value) == expected


def test_to_int_rounds_half_up():
    assert to_int("149,5") == 150
    assert to_int("320 ккал") == 320


def test_garbage_is_rejected():
    with pytest.raises(UnitError):
        to_int("много")


def test_formatting():
    assert format_kcal(1234) == "1 234 ккал"
    assert format_kcal(-300) == "-300 ккал"
    assert format_grams(125) == "12,5 г"
    assert format_grams(120) == "12 г"


def test_atwater():
    # 10 г белка, 10 г жира, 10 г углеводов = 40 + 90 + 40
    assert kcal_from_macros(100, 100, 100) == 170
