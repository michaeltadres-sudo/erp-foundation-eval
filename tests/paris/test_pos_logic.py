"""Unit tests PU1-PU12 on paris_erp/pos_logic.py (pure rules of the cashier API, docs/PARIS_POS_API.md).
pos_logic is pure Python, so these run without Frappe:  python3 -m pytest -v tests/paris/test_pos_logic.py"""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import pos_logic as L  # noqa: E402


def pay(mode, amount, kind="Cash"):
    return {"mode_of_payment": mode, "type": kind, "amount": amount}


@pytest.mark.parametrize("phone", ["01012345678", "01112345678", "01212345678", "01512345678"])
def test_PU1_valid_egyptian_mobiles(phone):
    assert L.valid_phone(phone)


@pytest.mark.parametrize("phone", ["", None, "0101234567", "010123456789", "01312345678", "02012345678",
                                   "+201012345678", "0101234567a", "1012345678"])
def test_PU2_invalid_phones(phone):
    assert not L.valid_phone(phone)


def test_PU3_normalize_spaces_dashes_and_arabic_digits():
    assert L.normalize_phone(" 010-1234 5678 ") == "01012345678"
    assert L.normalize_phone("٠١٠١٢٣٤٥٦٧٨") == "01012345678"
    assert L.normalize_phone(None) == ""


def test_PU4_discount_within_limit_ok():
    assert L.discount_errors([10, 0], 0, 1000, 950, 15) == []


def test_PU5_line_discount_over_limit():
    errs = L.discount_errors([20], 0, 100, 80, 15)
    assert len(errs) == 1 and "line 1" in errs[0]


def test_PU6_invoice_discount_over_limit():
    errs = L.discount_errors([0], 16, 100, 84, 15)
    assert errs and "invoice" in errs[0]


def test_PU7_combined_effective_discount_over_limit():
    # 10 % on the line and 10 % on the invoice is 19 % of the list total
    errs = L.discount_errors([10], 10, 100, 81, 15)
    assert errs and "total" in errs[-1]


def test_PU8_no_limit_set_means_zero():
    assert L.discount_errors([1], 0, 100, 99, None)
    assert L.discount_errors([0], 0, 100, 100, None) == []


def test_PU9_split_payment_with_cash_change():
    r = L.settle(450, [pay("TEST Card", 100, "Bank"), pay("Cash", 400)])
    assert (r["paid"], r["change"], r["unpaid"], r["code"]) == (500.0, 50.0, 0.0, None)


def test_PU10_change_only_from_cash():
    r = L.settle(450, [pay("TEST Card", 500, "Bank")])
    assert r["code"] == "PAYMENT_TOO_HIGH"


def test_PU11_unpaid_is_credit_and_extra_paid_counts():
    r = L.settle(500, [pay("Cash", 100)], extra_paid=150)
    assert (r["paid"], r["change"], r["unpaid"], r["code"]) == (250.0, 0.0, 250.0, None)


def test_PU12_negative_payment_refused():
    assert L.settle(100, [pay("Cash", -1)])["code"] == "BAD_PAYLOAD"


def test_PU13_returnable_qty():
    assert L.returnable_qty(3, 1) == 2
    assert L.returnable_qty(1, 1) == 0
    assert L.return_error(1, 0, 2) and L.return_error(2, 1, 1) is None and L.return_error(1, 0, 0)


def test_PU14_rounding_half_up():
    assert L.money(2.675) == 2.68 and L.money(19.996000000001) == 20.0
