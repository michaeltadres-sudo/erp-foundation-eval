"""Unit tests U1-U7 (docs/PARIS_APP_PLAN.md) on paris_erp/cash_logic.py, plus reconcile tests U8-U11.
cash_logic is pure Python, so these run without Frappe:  python3 -m pytest -v tests/paris/test_cash_logic.py"""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import cash_logic as L  # noqa: E402

DIFF, CASH, PETTY = "TEST Cash Difference - TPG", "Cash - TPG", "TEST Petty Cash - TPG"


def cash(diff, mode="Cash", account=CASH):
    return {"mode_of_payment": mode, "mode_type": "Cash", "account": account, "difference": diff}


def card(diff):
    return {"mode_of_payment": "TEST Card", "mode_type": "Bank", "account": "TEST Card Clearing - TPG", "difference": diff}


def line(account, debit, credit, mode="Cash"):
    return {"account": account, "debit": debit, "credit": credit, "mode_of_payment": mode}


def balanced(plan):
    return round(sum(x["debit"] for x in plan["lines"]), 9) == round(sum(x["credit"] for x in plan["lines"]), 9)


def test_U1_shortage_minus20():
    plan = L.plan_postings([cash(-20)], DIFF, 2)
    assert plan["lines"] == [line(DIFF, 20.0, 0.0), line(CASH, 0.0, 20.0)]
    assert plan["non_cash"] == []
    assert balanced(plan)


def test_U2_excess_plus15():
    plan = L.plan_postings([cash(15)], DIFF, 2)
    assert plan["lines"] == [line(CASH, 15.0, 0.0), line(DIFF, 0.0, 15.0)]
    assert balanced(plan)


def test_U3_zero_none():
    plan = L.plan_postings([cash(0)], DIFF, 2)
    assert plan["lines"] == [] and plan["non_cash"] == []


@pytest.mark.parametrize("diff", [0.004, -0.004, 0.0049])
def test_U4_subunit_0_004_none(diff):
    assert L.plan_postings([cash(diff)], DIFF, 2)["lines"] == []


def test_U5_card_mode_ignored():
    plan = L.plan_postings([card(-10), cash(0)], DIFF, 2)
    assert plan["lines"] == []
    assert plan["non_cash"] == [{"mode_of_payment": "TEST Card", "difference": -10.0}]


def test_U6_two_cash_modes_two_lines():
    plan = L.plan_postings([cash(-20), cash(5, "TEST Petty Cash", PETTY), card(3)], DIFF, 2)
    cash_lines = [x for x in plan["lines"] if x["account"] != DIFF]
    assert cash_lines == [line(CASH, 0.0, 20.0), line(PETTY, 5.0, 0.0, "TEST Petty Cash")]
    assert [x for x in plan["lines"] if x["account"] == DIFF] == [line(DIFF, 20.0, 0.0), line(DIFF, 0.0, 5.0, "TEST Petty Cash")]
    assert plan["non_cash"] == [{"mode_of_payment": "TEST Card", "difference": 3.0}]
    assert balanced(plan)


@pytest.mark.parametrize("diff,precision,amount", [(-19.996, 2, 20.0), (-0.005, 2, 0.01), (2.675, 2, 2.68),
                                                   (-0.0005, 3, 0.001), (1.0004, 3, 1.0)])
def test_U7_rounding_to_currency_precision(diff, precision, amount):
    plan = L.plan_postings([cash(diff)], DIFF, precision)
    assert [x["debit"] + x["credit"] for x in plan["lines"]] == [amount, amount]
    assert balanced(plan)
    assert L.round_amount(2.675, 2) == 2.68 and L.round_amount(-2.675, 2) == -2.68


def test_U8_reconcile_overwrites_client_difference():
    rows = [{"mode_of_payment": "Cash", "opening_amount": 500, "expected_amount": 720, "closing_amount": 700, "difference": 0}]
    errors, fixed = L.reconcile(rows, {"Cash": 500.0}, {"Cash": 720.0}, 2)
    assert errors == []
    assert fixed[0]["difference"] == -20.0 and fixed[0]["expected_amount"] == 720.0 and fixed[0]["opening_amount"] == 500.0


def test_U9_reconcile_tampered_expected_refused():
    rows = [{"mode_of_payment": "Cash", "opening_amount": 500, "expected_amount": 820, "closing_amount": 800, "difference": -20}]
    errors, _ = L.reconcile(rows, {"Cash": 500.0}, {"Cash": 720.0}, 2)
    assert len(errors) == 1 and "Cash" in errors[0]
    ok, _ = L.reconcile([dict(rows[0], expected_amount=720.01)], {"Cash": 500.0}, {"Cash": 720.0}, 2)
    assert ok == []  # within the 0.01 tolerance


def test_U10_reconcile_missing_or_duplicate_mode_refused():
    rows = [{"mode_of_payment": "Cash", "expected_amount": 720, "closing_amount": 720}]
    errors, _ = L.reconcile(rows, {"Cash": 500.0}, {"Cash": 720.0, "TEST Card": 960.0}, 2)
    assert len(errors) == 1 and "TEST Card" in errors[0]
    errors, _ = L.reconcile(rows + rows, {"Cash": 500.0}, {"Cash": 720.0}, 2)
    assert len(errors) == 1 and "more than once" in errors[0]


def test_U11_expected_by_mode():
    assert L.expected_by_mode({"Cash": 500, "TEST Card": 0}, {"Cash": 780.0, "TEST Card": 204.0, "Other": 1.005}, 2) == \
        {"Cash": 1280.0, "TEST Card": 204.0, "Other": 1.01}
