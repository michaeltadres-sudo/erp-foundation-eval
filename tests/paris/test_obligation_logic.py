"""F34 (D-086) fixed obligations reminders: the pure rules of paris_erp/obligation_logic.py (no Frappe). Tests written before the code."""
import datetime as dt
import importlib.util
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("obligation_logic", ROOT / "apps/paris_erp/paris_erp/obligation_logic.py")
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)

D = dt.date


def test_every_kind_of_the_spec_is_offered():
    for k in ("Rent", "Electricity", "Water", "Social Insurance", "Tax (via accountant)", "Lease Contract", "Licence", "Commercial Registry",
              "Insurance Policy", "Subscription"):
        assert k in L.KINDS
    assert set(L.DOCUMENT_KINDS) <= set(L.KINDS)
    assert "Tax (via accountant)" in L.REMINDER_ONLY_KINDS


@pytest.mark.parametrize("due,rec,anchor,expect", [
    (D(2026, 1, 31), "Monthly", 31, D(2026, 2, 28)),
    (D(2026, 2, 28), "Monthly", 31, D(2026, 3, 31)),          # the anchor day comes back (no drift to the 28th)
    (D(2028, 1, 31), "Monthly", 31, D(2028, 2, 29)),          # leap year
    (D(2026, 11, 15), "Quarterly", 15, D(2027, 2, 15)),
    (D(2026, 12, 1), "Yearly", 1, D(2027, 12, 1)),
    (D(2026, 8, 30), "Every 6 months", 30, D(2027, 2, 28)),
    (D(2026, 5, 10), "Every 2 months", 10, D(2026, 7, 10)),
])
def test_next_due(due, rec, anchor, expect):
    assert L.next_due(due, rec, anchor) == expect


def test_no_recurrence_has_no_next_date():
    assert L.next_due(D(2026, 5, 1), "None", 1) is None
    assert L.months("None") == 0
    with pytest.raises(ValueError):
        L.months("Weekly")


def test_reminder_window_and_once_per_due_date():
    today = D(2026, 12, 12)
    assert L.reminder_due(D(2026, 12, 19), today, 7, None)          # 7 days left, setting 7
    assert not L.reminder_due(D(2026, 12, 20), today, 7, None)      # 8 days left
    assert L.reminder_due(D(2026, 12, 1), today, 7, None)           # overdue and never reminded
    assert not L.reminder_due(D(2026, 12, 19), today, 7, D(2026, 12, 19))     # already reminded for this due date
    assert L.reminder_due(D(2027, 1, 12), D(2027, 1, 10), 7, D(2026, 12, 12))  # a new due date: reminded again
    assert L.reminder_due(D(2026, 12, 12), today, 0, None)          # 0 days: on the day itself
    assert not L.reminder_due(D(2026, 12, 13), today, 0, None)


def test_reminder_days_setting():
    assert L.norm_reminder_days(None) == L.DEFAULT_REMINDER_DAYS == 7
    assert L.norm_reminder_days("") == 7
    assert L.norm_reminder_days("10") == 10
    for bad in (-1, 366, "abc", 2.5):
        with pytest.raises(ValueError):
            L.norm_reminder_days(bad)
    assert L.effective_days(0, 7) == 7 and L.effective_days(3, 7) == 3 and L.effective_days(None, 9) == 9


def test_problems_of_a_new_obligation():
    ok = {"title": "TEST rent", "kind": "Rent", "due_date": D(2026, 12, 30), "amount": 5000, "recurrence": "Monthly", "reminder_days": 5}
    assert L.problems(ok) == []
    assert "title" in L.problems(dict(ok, title=" a "))
    assert "kind" in L.problems(dict(ok, kind="Holiday"))
    assert "due_date" in L.problems(dict(ok, due_date=None))
    assert "amount" in L.problems(dict(ok, amount=-1))
    assert "amount" in L.problems(dict(ok, amount=L.MAX_AMOUNT + 1))
    assert "recurrence" in L.problems(dict(ok, recurrence="Weekly"))
    assert "reminder_days" in L.problems(dict(ok, reminder_days=400))
    assert L.problems(dict(ok, amount=0, kind="Licence", recurrence="None")) == []      # a document to renew may carry no amount


def _pay(**kw):
    p = {"doctype": "Payment Entry", "docstatus": 1, "company": "C1", "payment_type": "Pay", "linked_to": None, "amount": 5000}
    p.update(kw)
    return p


def test_payment_document_checks():
    ob = {"name": "OBL-1", "company": "C1", "amount": 5000}
    assert L.payment_problem(_pay(), ob) is None
    assert L.payment_problem(_pay(doctype="Journal Entry", payment_type=None), ob) is None
    assert L.payment_problem(_pay(docstatus=0), ob) == "PAYMENT_NOT_SUBMITTED"         # draft
    assert L.payment_problem(_pay(docstatus=2), ob) == "PAYMENT_NOT_SUBMITTED"         # cancelled
    assert L.payment_problem(_pay(company="C2"), ob) == "PAYMENT_OTHER_COMPANY"
    assert L.payment_problem(_pay(payment_type="Receive"), ob) == "PAYMENT_NOT_OUT"     # money in never pays an obligation
    assert L.payment_problem(_pay(payment_type="Internal Transfer"), ob) == "PAYMENT_NOT_OUT"
    assert L.payment_problem(_pay(linked_to="OBL-2"), ob) == "PAYMENT_ALREADY_LINKED"
    assert L.payment_problem(_pay(doctype="Sales Invoice"), ob) == "PAYMENT_KIND"
    assert L.payment_key("Payment Entry", "ACC-PAY-1") == "Payment Entry::ACC-PAY-1"


def test_amount_mismatch_is_flagged_not_refused():
    assert L.mismatch(5000, 5000) == (False, 0.0)
    assert L.mismatch(5000, 4999.995) == (False, 0.0)
    assert L.mismatch(5000, 4500) == (True, -500.0)
    assert L.mismatch(5000, 5600) == (True, 600.0)
    assert L.mismatch(0, 750) == (False, 0.0)          # no expected amount: nothing to compare


def test_done_as():
    assert L.done_as("Rent", True, False) == "Paid"
    assert L.done_as("Licence", False, True) == "Renewed"
    assert L.done_as("Licence", True, True) == "Paid"
    assert L.done_as("Tax (via accountant)", False, False) == "Done"


def test_cashflow_items_open_only_overdue_today_and_projected_recurrences():
    today = D(2026, 12, 12)
    rows = [
        {"status": "Open", "due_date": D(2026, 12, 20), "amount": 5000, "recurrence": "Monthly", "due_day": 20},
        {"status": "Open", "due_date": D(2026, 12, 1), "amount": 300, "recurrence": "None", "due_day": 1},          # overdue: today
        {"status": "Done", "due_date": D(2026, 12, 25), "amount": 999, "recurrence": "None", "due_day": 25},         # paid: gone
        {"status": "Cancelled", "due_date": D(2026, 12, 25), "amount": 888, "recurrence": "None", "due_day": 25},
        {"status": "Open", "due_date": D(2027, 3, 1), "amount": 777, "recurrence": "None", "due_day": 1},           # beyond the window
        {"status": "Open", "due_date": D(2026, 12, 15), "amount": 0, "recurrence": "Yearly", "due_day": 15},        # no amount: no money
    ]
    items = L.cashflow_items(rows, today, 30)
    assert items == [{"kind": "obligations", "date": D(2026, 12, 12), "amount": 300.0},
                     {"kind": "obligations", "date": D(2026, 12, 20), "amount": 5000.0}]
    long = L.cashflow_items(rows, today, 60)                     # the next month's rent is projected inside a longer window
    assert {"kind": "obligations", "date": D(2027, 1, 20), "amount": 5000.0, "projected": True} in long
    assert all(i["date"] >= today for i in long)


def test_owner_message_is_arabic_with_the_fixed_prefix():
    m = L.owner_message({"title": "TEST rent", "branch": "BR1", "due_date": D(2026, 12, 19), "amount": 5000, "kind": "Rent"}, D(2026, 12, 12))
    assert m.startswith(L.MESSAGE_PREFIX) and "7" in m and "5,000" in m and "إيجار" in m
    o = L.owner_message({"title": "x", "branch": None, "due_date": D(2026, 12, 1), "amount": 0, "kind": "Licence"}, D(2026, 12, 12))
    assert "متأخر" in o and o.startswith(L.MESSAGE_PREFIX)
    assert L.MESSAGE_PREFIX.startswith("PARIS - ") and "%" not in L.MESSAGE_PREFIX and "_" not in L.MESSAGE_PREFIX
