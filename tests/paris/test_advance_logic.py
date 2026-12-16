"""F16 (D-083) employee advances deducted from pay: the pure rules of paris_erp/advance_logic.py (no Frappe).
Run: python3 -m pytest -q tests/paris/test_advance_logic.py"""
import datetime as dt
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import advance_logic as L  # noqa: E402

D = dt.date


# ---------------------------------------------------------------- months
def test_month_start_accepts_the_usual_forms():
    assert L.month_start("2026-12") == D(2026, 12, 1)
    assert L.month_start("2026-12-17") == D(2026, 12, 1)
    assert L.month_start(D(2027, 2, 28)) == D(2027, 2, 1)
    assert L.month_start(dt.datetime(2027, 3, 5, 10, 0)) == D(2027, 3, 1)


@pytest.mark.parametrize("bad", [None, "", "12-2026", "2026-13", "abc", "2026-12-40", 5])
def test_month_start_refuses_junk(bad):
    with pytest.raises(ValueError):
        L.month_start(bad)


def test_add_months_crosses_the_year():
    assert L.add_months(D(2026, 11, 1), 3) == D(2027, 2, 1)
    assert L.add_months(D(2026, 1, 1), -1) == D(2025, 12, 1)


# ---------------------------------------------------------------- the repayment plan
def test_one_time_plan_is_one_instalment():
    assert L.instalments(1500, "One-time", 7) == [1500.0]


def test_monthly_plan_splits_and_last_takes_the_rounding():
    parts = L.instalments(1000, "Monthly", 3)
    assert parts == [333.33, 333.33, 333.34]
    assert round(sum(parts), 2) == 1000


@pytest.mark.parametrize("amount,plan,n", [(0, "Monthly", 2), (-5, "One-time", 1), (1000, "Weekly", 2), (1000, "Monthly", 0),
                                           (1000, "Monthly", L.MAX_INSTALMENTS + 1), (L.MAX_AMOUNT + 1, "One-time", 1), ("x", "Monthly", 2),
                                           (0.004, "One-time", 1), (1, "Monthly", 3)])
def test_bad_plans_refused(amount, plan, n):
    with pytest.raises(ValueError):
        L.instalments(amount, plan, n)


def test_schedule_runs_from_the_first_month():
    s = L.schedule(900, "Monthly", 3, D(2026, 12, 1))
    assert s == [(D(2026, 12, 1), 300.0), (D(2027, 1, 1), 300.0), (D(2027, 2, 1), 300.0)]


# ---------------------------------------------------------------- one month of the payroll sheet
def test_month_line_on_plan():
    adv = {"amount": 900, "plan": "Monthly", "instalments": 3, "first_month": D(2026, 12, 1)}
    ded = [(D(2026, 12, 1), 300)]
    m = L.month_line(adv, ded, D(2027, 1, 1))
    assert m == {"due": 300.0, "deducted": 0.0, "remaining_before": 600.0, "remaining_after": 600.0}
    m = L.month_line(adv, ded + [(D(2027, 1, 1), 300)], D(2027, 1, 1))
    assert m == {"due": 300.0, "deducted": 300.0, "remaining_before": 600.0, "remaining_after": 300.0}


def test_month_line_skipped_month_is_caught_up():
    adv = {"amount": 900, "plan": "Monthly", "instalments": 3, "first_month": D(2026, 12, 1)}
    # December was not deducted (the employee was on leave): January asks December's and January's instalments
    assert L.month_line(adv, [], D(2027, 1, 1))["due"] == 600.0


def test_month_line_partial_deduction_and_never_more_than_remaining():
    adv = {"amount": 900, "plan": "Monthly", "instalments": 3, "first_month": D(2026, 12, 1)}
    ded = [(D(2026, 12, 1), 100), (D(2027, 1, 1), 700)]
    m = L.month_line(adv, ded, D(2027, 2, 1))
    assert m["remaining_before"] == 100.0 and m["due"] == 100.0 and m["remaining_after"] == 100.0


def test_month_line_before_the_first_month_asks_nothing():
    adv = {"amount": 900, "plan": "Monthly", "instalments": 3, "first_month": D(2027, 1, 1)}
    assert L.month_line(adv, [], D(2026, 12, 1))["due"] == 0.0


def test_month_line_early_repayment_lowers_later_dues():
    adv = {"amount": 900, "plan": "Monthly", "instalments": 3, "first_month": D(2026, 12, 1)}
    ded = [(D(2026, 12, 1), 600)]
    assert L.month_line(adv, ded, D(2027, 1, 1))["due"] == 0.0
    assert L.month_line(adv, ded, D(2027, 2, 1))["due"] == 300.0


def test_month_line_control_can_fail():
    """A control that cannot fail is no control (lessons of 11 Dec): a deduction above the amount shows a negative remaining."""
    adv = {"amount": 900, "plan": "One-time", "instalments": 1, "first_month": D(2026, 12, 1)}
    assert L.month_line(adv, [(D(2026, 12, 1), 950)], D(2026, 12, 1))["remaining_after"] == -50.0


# ---------------------------------------------------------------- a deduction
def test_deduction_checks():
    assert L.deduction_problem(300, 600) is None
    assert L.deduction_problem(600, 600) is None
    assert L.deduction_problem(600.004, 600) is None
    assert L.deduction_problem(0, 600) == "AMOUNT"
    assert L.deduction_problem(-1, 600) == "AMOUNT"
    assert L.deduction_problem("x", 600) == "AMOUNT"
    assert L.deduction_problem(601, 600) == "MORE_THAN_REMAINING"
    assert L.deduction_problem(10, 0) == "NOTHING_LEFT"


# ---------------------------------------------------------------- the owner's limit
def test_owner_limit():
    assert L.needs_owner(2000.01, 2000) is True
    assert L.needs_owner(2000, 2000) is False
    assert L.needs_owner(1, 0) is True          # 0 or nothing: every advance goes to the owner (the safe reading of a missing setting)
    assert L.needs_owner(1, None) is True
    assert L.needs_owner(1, "junk") is True


# ---------------------------------------------------------------- the request
def test_request_problems():
    today = D(2026, 12, 12)
    good = {"amount": 1200, "plan": "Monthly", "instalments": 4, "advance_date": D(2026, 12, 10), "first_month": D(2027, 1, 1)}
    assert L.request_problems(good, today) == []
    assert "first_month" in L.request_problems(dict(good, first_month=D(2026, 11, 1)), today)
    assert "first_month" in L.request_problems(dict(good, first_month=D(2028, 6, 1)), today)
    assert "advance_date" in L.request_problems(dict(good, advance_date=D(2026, 6, 1)), today)
    assert "advance_date" in L.request_problems(dict(good, advance_date=D(2027, 3, 1)), today)
    assert "plan" in L.request_problems(dict(good, instalments=0), today)
    assert "amount" in L.request_problems(dict(good, amount=-3), today)
    assert L.default_first_month(D(2026, 12, 10)) == D(2027, 1, 1)


# ---------------------------------------------------------------- status moves
def test_moves():
    assert L.can_move("Pending", "Approved") and L.can_move("Pending", "Rejected") and L.can_move("Pending", "Cancelled")
    assert L.can_move("Approved", "Paid") and L.can_move("Approved", "Payment Pending")
    assert L.can_move("Payment Pending", "Approved") and L.can_move("Payment Pending", "Paid")
    assert L.can_move("Paid", "Repaid") and L.can_move("Repaid", "Paid") and L.can_move("Paid", "Cancelled")
    assert not L.can_move("Rejected", "Approved")
    assert not L.can_move("Cancelled", "Paid")
    assert not L.can_move("Repaid", "Cancelled")
    assert not L.can_move("Pending", "Paid")
    assert not L.can_move("Payment Pending", "Cancelled")


# ---------------------------------------------------------------- reports
def _adv(name, emp, branch, amount, deducted, status="Paid", employee_name=None):
    return {"name": name, "employee": emp, "employee_name": employee_name or emp, "branch": branch, "amount": amount, "deducted": deducted, "status": status}


def test_open_report_per_employee_and_branch():
    rows = [_adv("A1", "E1", "B1", 1000, 200), _adv("A2", "E1", "B1", 500, 0), _adv("A3", "E2", "B2", 300, 300, status="Repaid"),
            _adv("A4", "E3", "B2", 800, 100)]
    r = L.open_report(rows)
    emp = {(x["employee"], x["branch"]): x for x in r["employees"]}
    assert set(emp) == {("E1", "B1"), ("E3", "B2")}
    assert emp[("E1", "B1")]["count"] == 2 and emp[("E1", "B1")]["remaining"] == 1300.0
    br = {x["branch"]: x for x in r["branches"]}
    assert br["B1"]["remaining"] == 1300.0 and br["B2"]["remaining"] == 700.0 and br["B2"]["employees"] == 1
    assert r["total_remaining"] == 2000.0


def test_payroll_rows_group_by_employee():
    lines = [{"employee": "E1", "employee_name": "Ahmed", "branch": "B1", "advance": "A1", "due": 300, "deducted": 300, "remaining_before": 600,
              "remaining_after": 300},
             {"employee": "E1", "employee_name": "Ahmed", "branch": "B1", "advance": "A2", "due": 100, "deducted": 0, "remaining_before": 500,
              "remaining_after": 500}]
    rows = L.payroll_rows(lines)
    assert rows == [{"employee": "E1", "employee_name": "Ahmed", "branch": "B1", "advances": ["A1", "A2"], "due": 400.0, "deducted": 300.0,
                     "remaining": 800.0, "short": 100.0}]


def test_csv_is_arabic_and_safe_against_formulas():
    rows = [{"employee": "E1", "employee_name": "=HYPERLINK(\"x\")", "branch": "+B1", "advances": ["A1"], "due": 400, "deducted": 300, "remaining": 800,
             "short": 100}]
    text = L.csv_text(rows, D(2026, 12, 1))
    assert text.startswith("﻿")
    first = text.splitlines()[1]
    assert "الموظف" in first and "المخصوم" in first and "الباقي" in first
    assert "'=HYPERLINK" in text and "'+B1" in text
    assert "\n=" not in text and ",=" not in text


def test_owner_message_has_no_markup():
    msg = L.owner_message({"name": "ADV-00001", "employee_name": "<b>Ahmed</b>", "branch": "B1", "amount": 5000}, 2000)
    assert msg.startswith("PARIS - ") and "<" not in msg and "5,000" in msg and "2,000" in msg


def test_cashflow_items_only_waiting_payments():
    today = D(2026, 12, 12)
    rows = [{"status": "Approved", "advance_date": D(2026, 12, 20), "amount": 700, "company": "C"},
            {"status": "Approved", "advance_date": D(2026, 12, 1), "amount": 100, "company": "C"},
            {"status": "Payment Pending", "advance_date": D(2026, 12, 12), "amount": 50, "company": "C"},
            {"status": "Pending", "advance_date": D(2026, 12, 14), "amount": 999, "company": "C"},
            {"status": "Paid", "advance_date": D(2026, 12, 14), "amount": 999, "company": "C"},
            {"status": "Approved", "advance_date": D(2027, 3, 1), "amount": 5, "company": "C"}]
    items = L.cashflow_items(rows, today, 30)
    assert items == [{"kind": "advances", "date": D(2026, 12, 12), "amount": 100.0}, {"kind": "advances", "date": D(2026, 12, 12), "amount": 50.0},
                     {"kind": "advances", "date": D(2026, 12, 20), "amount": 700.0}]
