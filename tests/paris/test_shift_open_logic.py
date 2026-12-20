"""SHIFT-1 (owner decision D-132, 20 Dec 2026): pure rules of the cashier's shift opening (paris_erp/shift_open_logic.py).
Written before the code. No Frappe needed:  python3 -m pytest -q tests/paris/test_shift_open_logic.py"""
import math
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import shift_open_logic as L  # noqa: E402

MODES = ["Cash", "TEST Card", "Gift Card"]


def rows(value, modes=MODES, cash="Cash"):
    return {r["mode_of_payment"]: r["opening_amount"] for r in L.opening_rows(value, modes, cash)}


def code(fn):
    with pytest.raises(L.OpeningError) as e:
        fn()
    return e.value.code


def test_SO1_bare_number_goes_to_the_cash_mode_others_zero():
    assert rows(1500) == {"Cash": 1500.0, "TEST Card": 0.0, "Gift Card": 0.0}


def test_SO2_numeric_string_accepted():
    assert rows("250.50")["Cash"] == 250.5
    assert rows(" 0 ")["Cash"] == 0.0


def test_SO3_zero_is_a_valid_opening():
    assert rows(0) == {"Cash": 0.0, "TEST Card": 0.0, "Gift Card": 0.0}


def test_SO4_per_mode_object_and_json():
    assert rows({"Cash": 100, "TEST Card": "20"}) == {"Cash": 100.0, "TEST Card": 20.0, "Gift Card": 0.0}
    assert rows('{"Cash": 7.25}') == {"Cash": 7.25, "TEST Card": 0.0, "Gift Card": 0.0}


def test_SO5_every_mode_once_in_profile_order():
    out = L.opening_rows(5, ["Cash", "TEST Card", "Cash"], "Cash")
    assert [r["mode_of_payment"] for r in out] == ["Cash", "TEST Card"]


@pytest.mark.parametrize("bad", [-1, -0.01, "-5", "-0.5"])
def test_SO6_negative_refused(bad):
    assert code(lambda: rows(bad)) == "BAD_PAYLOAD"


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, "NaN", "nan", "Infinity", "inf", "1e5", "0x10", "100 EGP", "abc",
                                 "", "   ", "١٠٠", "1,000", "12.345", 12.345, True, False, None, [100], {"Cash": [1]}])
def test_SO7_not_a_plain_amount_refused(bad):
    assert code(lambda: rows(bad)) == "BAD_PAYLOAD"


def test_SO8_above_the_ceiling_refused():
    assert code(lambda: rows(L.MAX_OPENING_PER_MODE + 0.01)) == "OPENING_TOO_LARGE"
    assert code(lambda: rows({"TEST Card": "999999999"})) == "OPENING_TOO_LARGE"
    assert rows(L.MAX_OPENING_PER_MODE)["Cash"] == L.MAX_OPENING_PER_MODE


def test_SO9_ceiling_is_sane():
    assert 10000 <= L.MAX_OPENING_PER_MODE <= 1000000


def test_SO10_mode_not_on_the_profile_refused():
    assert code(lambda: rows({"Bitcoin": 1})) == "BAD_PAYLOAD"
    assert code(lambda: rows({"": 1})) == "BAD_PAYLOAD"


def test_SO11_profile_without_modes_refused():
    assert code(lambda: L.opening_rows(0, [], "Cash")) == "POS_PROFILE_NO_MODES"


def test_SO12_profile_without_cash_mode_needs_per_mode_object():
    assert code(lambda: L.opening_rows(100, ["TEST Card"], "Cash")) == "BAD_PAYLOAD"
    assert {r["mode_of_payment"]: r["opening_amount"] for r in L.opening_rows({"TEST Card": 3}, ["TEST Card"], "Cash")} == {"TEST Card": 3.0}


def test_SO13_bad_json_refused():
    assert code(lambda: rows("{Cash: 1")) == "BAD_PAYLOAD"


def test_SO14_error_message_carries_the_code():
    with pytest.raises(L.OpeningError) as e:
        rows(-3)
    assert str(e.value).startswith("[BAD_PAYLOAD]")


# ---------------------------------------------------------------- the rows of a document a branch user saves himself (regression fix)
def drows(rows, modes=MODES):
    return L.document_rows(rows, modes)


def dcode(rows, modes=MODES):
    return code(lambda: L.document_rows(rows, modes))


def test_SO_D1_document_rows_as_the_old_suites_send_them():
    assert drows([{"mode_of_payment": "Cash", "opening_amount": 500}, {"mode_of_payment": "TEST Card", "opening_amount": 0}]) == {"Cash": 500.0, "TEST Card": 0.0}
    assert drows([{"mode_of_payment": "Cash", "opening_amount": 0}]) == {"Cash": 0.0}
    assert drows([{"mode_of_payment": "Cash", "opening_amount": None}]) == {"Cash": 0.0}
    assert drows([]) == {} and drows(None) == {}


def test_SO_D2_document_rows_refused():
    assert dcode([{"mode_of_payment": "Bitcoin", "opening_amount": 1}]) == "BAD_PAYLOAD"
    assert dcode([{"mode_of_payment": "Cash", "opening_amount": 1}, {"mode_of_payment": "Cash", "opening_amount": 2}]) == "BAD_PAYLOAD"
    assert dcode([{"mode_of_payment": "Cash", "opening_amount": -1}]) == "BAD_PAYLOAD"
    assert dcode([{"mode_of_payment": "Cash", "opening_amount": float("nan")}]) == "BAD_PAYLOAD"
    assert dcode([{"mode_of_payment": "Cash", "opening_amount": math.inf}]) == "BAD_PAYLOAD"
    assert dcode([{"mode_of_payment": "Cash", "opening_amount": "1e5"}]) == "BAD_PAYLOAD"
    assert dcode([{"mode_of_payment": "Cash", "opening_amount": 10.123}]) == "BAD_PAYLOAD"
    assert dcode([{"mode_of_payment": "Cash", "opening_amount": True}]) == "BAD_PAYLOAD"
    assert dcode([{"mode_of_payment": "Cash", "opening_amount": 10 ** 9}]) == "OPENING_TOO_LARGE"
    assert dcode([{"mode_of_payment": None, "opening_amount": 1}]) == "BAD_PAYLOAD"
    assert dcode(["Cash"]) == "BAD_PAYLOAD"
    assert dcode({"Cash": 1}) == "BAD_PAYLOAD"
    assert dcode([{"mode_of_payment": "Cash", "opening_amount": 1}], modes=[]) == "POS_PROFILE_NO_MODES"


def test_SO_D3_same_ceiling_as_the_cashier_screen():
    top = L.MAX_OPENING_PER_MODE
    assert drows([{"mode_of_payment": "Cash", "opening_amount": top}]) == {"Cash": top}
    assert dcode([{"mode_of_payment": "Cash", "opening_amount": top + 0.01}]) == "OPENING_TOO_LARGE"
