"""F21 (D-084) customer deposits and reservations: the pure rules (no Frappe). paris_erp/deposit_logic.py holds them; deposits.py is the
Frappe side. Statuses, input checks, free stock against every reservation, the owner's refund rule (never above the deposit), the overdue
selection (idempotent) and the customer's queued message (minimal)."""
import importlib.util
import pathlib
from datetime import date

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("deposit_logic", ROOT / "apps/paris_erp/paris_erp/deposit_logic.py")
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)

TODAY = date(2026, 12, 12)
GOOD = {"customer_name": "Mona", "phone": "01012345678", "items": [{"item_code": "A", "qty": 2}], "deposit_amount": 100,
        "pickup_date": "2026-12-20"}


def test_statuses():
    assert L.RESERVING == {"Open"}
    assert L.TERMINAL == {"Picked Up", "Cancelled"}
    assert set(L.STATUSES) == L.RESERVING | L.TERMINAL


def test_good_deposit_has_no_problem():
    assert L.deposit_problems(GOOD, TODAY) == []


@pytest.mark.parametrize("field,value", [("phone", "12345"), ("phone", ""), ("phone", "01312345678"), ("customer_name", " "),
                                         ("deposit_amount", 0), ("deposit_amount", -5), ("deposit_amount", "abc"), ("deposit_amount", float("nan")),
                                         ("deposit_amount", float("inf")), ("deposit_amount", True), ("deposit_amount", 10.005),
                                         ("pickup_date", "2026-12-11"), ("pickup_date", "2027-03-13"), ("pickup_date", "not a date"),
                                         ("items", []), ("items", "x"), ("items", [{"item_code": "A", "qty": 0}]),
                                         ("items", [{"item_code": "A", "qty": 1.5}]), ("items", [{"item_code": "A", "qty": 101}]),
                                         ("items", [{"item_code": "", "qty": 1}]), ("items", [{"qty": 1}]), ("items", [{"item_code": "A", "qty": 1}] * 31)])
def test_bad_fields(field, value):
    data = dict(GOOD, **{field: value})
    assert field in L.deposit_problems(data, TODAY)


def test_pickup_date_bounds():
    assert "pickup_date" not in L.deposit_problems(dict(GOOD, pickup_date="2026-12-12"), TODAY)          # today is fine
    assert "pickup_date" not in L.deposit_problems(dict(GOOD, pickup_date="2027-03-12"), TODAY)          # 90 days
    assert "pickup_date" in L.deposit_problems(dict(GOOD, pickup_date="2027-03-13"), TODAY)


def test_arabic_digits_phone():
    assert L.valid_phone("٠١٠١٢٣٤٥٦٧٨") and L.norm_phone("010 1234-5678") == "01012345678"


def test_parse_items_and_need():
    rows = L.parse_items([{"item_code": "A", "qty": "2"}, {"item_code": "A", "qty": 1}, {"item_code": "B", "qty": 3}])
    assert rows == [("A", 2), ("A", 1), ("B", 3)]
    assert L.need_by_item(rows) == {"A": 3, "B": 3}


def test_shortages_count_every_reservation():
    # 3 on hand, 2 reserved (any source): only 1 free
    assert L.shortages({"A": 1}, {"A": 3}, {"A": 2}) == {}
    assert L.shortages({"A": 2}, {"A": 3}, {"A": 2}) == {"A": 1.0}
    assert L.shortages({"B": 1}, {}, {}) == {"B": 1.0}
    # more reserved than on hand (stock left by another route): nothing free, never a negative missing count
    assert L.shortages({"A": 1}, {"A": 1}, {"A": 3}) == {"A": 1.0}


@pytest.mark.parametrize("rule,pct,want", [("Full refund", 0, 120.0), ("No refund", 0, 0.0), ("Keep a percentage", 25, 90.0),
                                           ("Keep a percentage", 0, 120.0), ("Keep a percentage", 100, 0.0), ("Keep a percentage", 150, 120.0),
                                           ("Keep a percentage", -5, 120.0), ("", 0, 120.0), ("Bogus", 50, 120.0), ("Keep a percentage", "x", 120.0)])
def test_rule_refund(rule, pct, want):
    assert L.rule_refund(120, rule, pct) == want


def test_rule_refund_rounding_never_above_rule():
    # 33.33% of 100.01 kept = 33.333..: the kept part is rounded up, so the refund is 66.67, never 66.68
    assert L.rule_refund(100.01, "Keep a percentage", 33.33) == 66.67
    for dep in (0.01, 1, 7.77, 99.99, 1234.56):
        for p in (0, 1, 12.5, 33.33, 50, 99.9, 100):
            r = L.rule_refund(dep, "Keep a percentage", p)
            assert 0 <= r <= dep


def test_rule_refund_zero_deposit():
    assert L.rule_refund(0, "Full refund") == 0.0


@pytest.mark.parametrize("asked,want", [(None, "ok"), (90, "ok"), ("90.00", "ok"), (100, "override"), (0, "override"), (120, "override"),
                                        (120.01, "above"), (1e6, "above"), (-1, "bad"), ("abc", "bad"), (float("nan"), "bad"), (10.001, "bad"),
                                        (True, "bad")])
def test_refund_check(asked, want):
    # deposit 120, the rule gives 90 back
    assert L.refund_check(120, 90, asked) == want


def test_refund_never_above_deposit_whatever_the_rule_says():
    # even a rule amount above the deposit cannot make a refund above the deposit "ok"
    assert L.refund_check(100, 150, 150) == "above"


def test_overdue_selection_is_idempotent():
    rows = [{"name": "D1", "status": "Open", "pickup_date": "2026-12-10", "overdue_alerted_on": None},
            {"name": "D2", "status": "Open", "pickup_date": "2026-12-12", "overdue_alerted_on": None},       # due today: not overdue yet
            {"name": "D3", "status": "Open", "pickup_date": "2026-12-01", "overdue_alerted_on": "2026-12-05"},   # alerted already
            {"name": "D4", "status": "Cancelled", "pickup_date": "2026-12-01", "overdue_alerted_on": None},
            {"name": "D5", "status": "Picked Up", "pickup_date": "2026-12-01", "overdue_alerted_on": None}]
    assert [r["name"] for r in L.due_for_alert(rows, TODAY)] == ["D1"]


def test_ages():
    assert L.age_days("2026-12-01 10:00:00", TODAY) == 11
    assert L.overdue_days("2026-12-10", TODAY) == 2
    assert L.overdue_days("2026-12-20", TODAY) == 0


def test_customer_message_is_minimal():
    m = L.customer_message("DEP-00001", "=Branch A", "2026-12-10")
    assert "DEP-00001" in m and "2026-12-10" in m and "'=Branch A" in m
    assert len(m) <= 500


def test_owner_message():
    m = L.owner_message([{"deposit_amount": 100}, {"deposit_amount": 50.5}], TODAY)
    assert "2 حجز" in m and "150.50" in m


def test_safe_text():
    assert L.safe_text("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert L.safe_text("a\x00b") == "ab"
    assert L.safe_text(None) == ""
