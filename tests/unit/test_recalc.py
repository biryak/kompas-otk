"""R3 blocker 1 (lesson 17 / «Пересчёт размеров») without KOMPAS: how `tolerance_recalc` is read, which user recalc
is reused and what the section lists (spike s168)."""
import pytest

from kompas_mcp.backends.com_recalc import LIMIT_NAMES, LIMITS, SYSTEM_RECALCS, find_user_recalc, parse_recalc
from kompas_mcp.errors import Code, KompasMcpError


def test_parse_recalc_tells_the_three_kinds_apart():
    assert parse_recalc("upper") == ("system", "upper")
    assert parse_recalc(" Lower ") == ("system", "lower")
    assert parse_recalc("Пользовательский: 1") == ("named", "Пользовательский: 1")
    assert parse_recalc({"Корпус": "lower", "Крышка": "upper"}) == ("set", {"Корпус": "lower", "Крышка": "upper"})


@pytest.mark.parametrize("bad", [None, "", "  ", {}, {"Корпус": "top"}, {"Корпус": "lower", "Крышка": 2}, 3])
def test_parse_recalc_refuses_what_names_no_limit(bad):
    with pytest.raises(KompasMcpError) as e:
        parse_recalc(bad)
    assert e.value.code is Code.VALIDATION and e.value.changed == "no"


def test_limits_are_the_values_of_ksToleranceRecalcsEnum():
    assert LIMITS == {"lower": 1, "upper": 2, "middle": 3}          # ksTRLowerLimit, ksTRTopLimit, ksTRMiddle
    assert LIMIT_NAMES == {1: "lower", 2: "upper", 3: "middle"}
    assert set(SYSTEM_RECALCS.values()) == {"lower", "middle", "upper"}


ROWS = [
    {"name": "По нижнему пределу", "id": 10881, "current": False, "limit": "lower"},
    {"name": "Пользовательский: 1", "id": 1, "current": False,
     "items": [{"name": "Корпус", "limit": "lower"}, {"name": "Крышка", "limit": "upper"}]},
    {"name": "Пользовательский: 2", "id": 2, "current": False,
     "items": [{"name": "Корпус", "limit": "upper"}]},
]


def test_a_user_recalc_with_the_same_limits_is_reused_whatever_the_order():
    assert find_user_recalc(ROWS, {"Крышка": "upper", "Корпус": "lower"})["name"] == "Пользовательский: 1"
    assert find_user_recalc(ROWS, {"Корпус": "upper"})["name"] == "Пользовательский: 2"


def test_a_recalc_with_other_limits_or_more_components_is_not_reused():
    assert find_user_recalc(ROWS, {"Корпус": "lower"}) is None            # recalc 1 also has the Крышка
    assert find_user_recalc(ROWS, {"Корпус": "lower", "Крышка": "lower"}) is None
    assert find_user_recalc(ROWS, {"Корпус": "upper", "Крышка": "upper"}) is None
    assert find_user_recalc([ROWS[0]], {}) is None                        # a built-in recalc is never a match
