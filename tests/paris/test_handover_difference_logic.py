"""X25 (owner decision D-121, fix for RF25 Q1): booking a cash handover difference. Pure-Python tests on paris_erp/handover_logic.py (no
Frappe) plus static checks of the wiring, read from the files:
  python3 -m pytest -v tests/paris/test_handover_difference_logic.py
Written first; they fail until the code exists. The runtime proof is the X25 block of tests/paris/f25_runtime_attacks.py.

D-121: on a confirmation with a difference (sent - counted):
- shortage (> 0): a Journal Entry debits the employee receivable account (party type Employee = the SENDER, company of the handover) and credits
  the branch cash account, linked to the handover; F16 (advances / payroll) reads it as an amount to deduct;
- excess (< 0): the branch cash is debited and a cash-over account credited;
- the owner alone (step-up, a written reason, logged) may WAIVE a shortage: it is then booked to a cash-shortage expense instead (moved off the
  employee if it was booked to him, or straight from the branch cash if it was never booked); never twice;
- a difference that could not be booked (no employee record of the sender, an account not set) stays 'Not Booked'; F17 month close lists it."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import handover_logic as H  # noqa: E402

CC = "Main CC"


# ---- the kind of a difference
@pytest.mark.parametrize("diff,kind", [(100, "shortage"), (0.01, "shortage"), (-20, "excess"), (-0.01, "excess"), (0, None), (0.004, None),
                                       (-0.004, None), (None, None), ("x", None)])
def test_difference_kind(diff, kind):
    assert H.difference_kind(diff) == kind


def test_difference_states():
    assert H.DIFF_STATES == ("Not Booked", "Booked to Employee", "Booked to Cash Over", "Waived")
    assert H.UNBOOKED == "Not Booked"


# ---- booking at confirmation
def test_shortage_lines_debit_the_sender_as_employee_credit_the_branch_cash():
    lines = H.booking_lines(100, "Cash BR1", shortage_account="Staff Shortages", employee="HR-EMP-0001", cash_over_account="Cash Over",
                            cost_center=CC)
    assert lines == [
        {"account": "Staff Shortages", "debit": 100.0, "credit": 0.0, "party_type": "Employee", "party": "HR-EMP-0001", "cost_center": CC},
        {"account": "Cash BR1", "debit": 0.0, "credit": 100.0, "party_type": None, "party": None, "cost_center": CC},
    ]


def test_excess_lines_debit_the_branch_cash_credit_cash_over():
    lines = H.booking_lines(-20, "Cash BR1", shortage_account="Staff Shortages", employee="HR-EMP-0001", cash_over_account="Cash Over",
                            cost_center=CC)
    assert lines == [
        {"account": "Cash BR1", "debit": 20.0, "credit": 0.0, "party_type": None, "party": None, "cost_center": CC},
        {"account": "Cash Over", "debit": 0.0, "credit": 20.0, "party_type": None, "party": None, "cost_center": CC},
    ]


@pytest.mark.parametrize("diff,kw", [
    (100, {"shortage_account": None, "employee": "E1"}),          # no receivable account set
    (100, {"shortage_account": "Staff Shortages", "employee": None}),   # the sender has no employee record
    (100, {"shortage_account": "Cash BR1", "employee": "E1"}),     # the branch cash itself
    (-20, {"cash_over_account": None}),
    (-20, {"cash_over_account": "Cash BR1"}),
    (0, {"shortage_account": "Staff Shortages", "employee": "E1", "cash_over_account": "Cash Over"}),
])
def test_booking_lines_refuse_what_cannot_be_booked(diff, kw):
    with pytest.raises(ValueError):
        H.booking_lines(diff, "Cash BR1", cost_center=CC, **kw)


def test_booking_lines_balance():
    for diff in (100, -20, 0.01, -1234.56):
        lines = H.booking_lines(diff, "Cash BR1", shortage_account="S", employee="E", cash_over_account="O", cost_center=CC)
        assert round(sum(x["debit"] for x in lines), 2) == round(sum(x["credit"] for x in lines), 2) == round(abs(diff), 2)


def test_why_not_booked_names_the_missing_piece():
    assert H.why_not_booked(100, shortage_account=None, employee="E", cash_over_account="O") == "no_shortage_account"
    assert H.why_not_booked(100, shortage_account="S", employee=None, cash_over_account="O") == "no_employee"
    assert H.why_not_booked(-5, shortage_account="S", employee=None, cash_over_account=None) == "no_cash_over_account"
    assert H.why_not_booked(-5, shortage_account=None, employee=None, cash_over_account="O") is None
    assert H.why_not_booked(100, shortage_account="S", employee="E", cash_over_account=None) is None


# ---- the owner's waiver
def test_waive_lines_move_a_booked_shortage_off_the_employee_to_the_expense():
    lines = H.waive_lines("Booked to Employee", 100, "Cash BR1", shortage_account="Staff Shortages", employee="E1",
                          expense_account="Cash Shortage Expense", cost_center=CC)
    assert lines == [
        {"account": "Cash Shortage Expense", "debit": 100.0, "credit": 0.0, "party_type": None, "party": None, "cost_center": CC},
        {"account": "Staff Shortages", "debit": 0.0, "credit": 100.0, "party_type": "Employee", "party": "E1", "cost_center": CC},
    ]


def test_waive_lines_of_an_unbooked_shortage_come_from_the_branch_cash():
    lines = H.waive_lines("Not Booked", 100, "Cash BR1", shortage_account=None, employee=None, expense_account="Cash Shortage Expense",
                          cost_center=CC)
    assert lines == [
        {"account": "Cash Shortage Expense", "debit": 100.0, "credit": 0.0, "party_type": None, "party": None, "cost_center": CC},
        {"account": "Cash BR1", "debit": 0.0, "credit": 100.0, "party_type": None, "party": None, "cost_center": CC},
    ]


@pytest.mark.parametrize("state,diff,kw", [
    ("Booked to Employee", 100, {"expense_account": None}),
    ("Booked to Employee", 100, {"expense_account": "Exp", "employee": None}),
    ("Waived", 100, {"expense_account": "Exp"}),
    ("Booked to Cash Over", -20, {"expense_account": "Exp"}),
    ("Not Booked", -20, {"expense_account": "Exp"}),
    ("Not Booked", 100, {"expense_account": "Cash BR1"}),
])
def test_waive_lines_refused(state, diff, kw):
    args = {"shortage_account": "Staff Shortages", "employee": "E1"}
    args.update(kw)
    with pytest.raises(ValueError):
        H.waive_lines(state, diff, "Cash BR1", cost_center=CC, **args)


@pytest.mark.parametrize("status,state,diff,code", [
    ("Confirmed with Difference", "Booked to Employee", 100, None),
    ("Confirmed with Difference", "Not Booked", 100, None),
    ("Confirmed with Difference", "Waived", 100, "ALREADY_WAIVED"),
    ("Confirmed with Difference", "Booked to Cash Over", -20, "NOT_A_SHORTAGE"),
    ("Confirmed with Difference", "Not Booked", -20, "NOT_A_SHORTAGE"),
    ("Confirmed", "", 0, "NOT_A_SHORTAGE"),
    ("Pending", "", 0, "NOT_A_SHORTAGE"),
    ("Rejected", "", 0, "NOT_A_SHORTAGE"),
])
def test_waive_refusal(status, state, diff, code):
    assert H.waive_refusal(status, state, diff) == code


@pytest.mark.parametrize("status,state,diff,code", [
    ("Confirmed with Difference", "Not Booked", 100, None),
    ("Confirmed with Difference", "Not Booked", -20, None),
    ("Confirmed with Difference", "Booked to Employee", 100, "ALREADY_BOOKED"),
    ("Confirmed with Difference", "Waived", 100, "ALREADY_BOOKED"),
    ("Confirmed with Difference", "Booked to Cash Over", -20, "ALREADY_BOOKED"),
    ("Confirmed", "", 0, "NO_DIFFERENCE"),
    ("Pending", "", 0, "NO_DIFFERENCE"),
])
def test_book_refusal(status, state, diff, code):
    assert H.book_refusal(status, state, diff) == code


def test_recovered_shortage_is_not_waived():
    """A shortage the employee's account no longer holds (deducted from his pay through F16) is not waived (fail closed)."""
    assert H.still_owed(100, 100) is True
    assert H.still_owed(100, 250) is True
    assert H.still_owed(100, 99.99) is False
    assert H.still_owed(100, None) is False
    assert H.still_owed(100, "x") is False


# ---- what F16 and F17 read
ROWS = [
    {"name": "PCH-1", "branch": "BR1", "difference": 100, "difference_status": "Booked to Employee", "difference_employee": "E1"},
    {"name": "PCH-2", "branch": "BR1", "difference": 50, "difference_status": "Booked to Employee", "difference_employee": "E1"},
    {"name": "PCH-3", "branch": "BR2", "difference": 70, "difference_status": "Booked to Employee", "difference_employee": "E2"},
    {"name": "PCH-4", "branch": "BR1", "difference": 40, "difference_status": "Waived", "difference_employee": "E1"},
    {"name": "PCH-5", "branch": "BR1", "difference": -20, "difference_status": "Booked to Cash Over", "difference_employee": None},
    {"name": "PCH-6", "branch": "BR2", "difference": 30, "difference_status": "Not Booked", "difference_employee": None},
    {"name": "PCH-7", "branch": "BR2", "difference": -5, "difference_status": "Not Booked", "difference_employee": None},
]


def test_unbooked_rows_for_the_month_close():
    assert [r["name"] for r in H.unbooked(ROWS)] == ["PCH-6", "PCH-7"]


def test_deductions_per_employee_are_what_his_account_still_holds():
    out = H.deductions(ROWS, {"E1": 150, "E2": 70})
    assert out == [
        {"employee": "E1", "to_deduct": 150.0, "handovers": ["PCH-1", "PCH-2"], "branches": ["BR1"]},
        {"employee": "E2", "to_deduct": 70.0, "handovers": ["PCH-3"], "branches": ["BR2"]},
    ]


def test_deductions_after_a_recovery_or_none_left():
    out = H.deductions(ROWS, {"E1": 60, "E2": 0})
    assert out == [{"employee": "E1", "to_deduct": 60.0, "handovers": ["PCH-1", "PCH-2"], "branches": ["BR1"]}]
    assert H.deductions(ROWS, {"E1": 999, "E2": 999})[0]["to_deduct"] == 150.0        # never more than the shortages booked to him
    assert H.deductions([], {"E1": 100}) == []


def test_waive_message_arabic():
    t = H.waive_message("PCH-00009", "BR1", 100, "Michael's reason here")
    assert "PCH-00009" in t and "100.00" in t and "إعفاء" in t


# ---- wiring (static)
DOC = PKG / "paris_erp" / "doctype" / "paris_cash_handover" / "paris_cash_handover.json"
SET = PKG / "paris_erp" / "doctype" / "paris_settings" / "paris_settings.json"
SRC = PKG / "cash_handover.py"
NEW = ("difference_status", "difference_entry", "difference_employee", "difference_note", "waived_by", "waived_on", "waive_reason", "waive_entry")
SETTINGS = ("handover_shortage_account", "handover_cash_over_account", "handover_shortage_expense_account")


def _src():
    return SRC.read_text(encoding="utf-8")


def _fn(name):
    return _src().split(f"def {name}(", 1)[1].split("\ndef ", 1)[0]


def test_doctype_has_the_difference_fields_read_only():
    d = json.loads(DOC.read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in d["fields"]}
    for n in NEW:
        assert n in f and n in d["field_order"] and f[n].get("read_only") == 1, n
    assert f["difference_status"]["options"].split("\n") == [""] + list(H.DIFF_STATES)
    assert f["difference_entry"]["options"] == f["waive_entry"]["options"] == "Journal Entry"
    assert f["difference_employee"]["options"] == "Employee"


def test_difference_fields_are_written_only_by_the_module():
    import re
    src = _src()
    controlled = re.search(r"CONTROLLED = \(([^)]*)\)", src, re.S).group(1)
    for n in NEW:
        assert f'"{n}"' in controlled, n


def test_settings_accounts_owner_only():
    d = json.loads(SET.read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in d["fields"]}
    for n in SETTINGS:
        assert n in f and f[n].get("permlevel") == 1 and f[n]["options"] == "Account" and n in d["field_order"], n
    lim = (PKG / "limits.py").read_text(encoding="utf-8")
    owner_fields = lim.split("HANDOVER_OWNER_FIELDS = (", 1)[1].split(")", 1)[0]
    for n in SETTINGS:
        assert f'"{n}"' in owner_fields, n
    vs = _fn("validate_settings")          # the checks live in a helper it calls (named here, not inlined)
    assert "_validate_difference_accounts(doc)" in vs
    helper = _fn("_validate_difference_accounts")
    assert "DIFF_SETTING_ACCOUNTS" in helper and "_bad(" in helper
    for n in SETTINGS:
        assert f'"{n}"' in _src().split("DIFF_SETTING_ACCOUNTS = (", 1)[1].split(")", 1)[0], n


def test_confirm_books_the_difference_in_the_same_transaction():
    c = _fn("confirm")
    assert c.index("_post(") < c.index("_book(") < c.index("_save(doc)")


def test_waive_is_the_owners_with_step_up_and_a_reason():
    w = _fn("waive_difference")
    assert "_owner_gate(" in w and "_reason(" in w and "_lock(" in w and "H.waive_refusal(" in w
    g = _fn("_owner_gate")
    assert "OWNER_STEPUP" in g and "_stepup_needed()" in g and "_owner_himself()" in g and "_refuse_direct(" in g
    assert '"handover_difference_waived"' in w


def test_ledger_guard_covers_the_difference_and_waive_entries():
    g = _fn("guard_ledger")
    assert "difference_entry" in g and "waive_entry" in g


def test_f16_and_f17_links_are_whitelisted_and_scoped():
    src = _src()
    for name in ("payroll_deductions", "unbooked_differences", "book_difference", "waive_difference", "difference_list"):
        head = src.split(f"def {name}(", 1)[0].rsplit("\n", 2)[-2]
        assert "@frappe.whitelist" in head, name
        body = _fn(name)
        assert "_not_blind(" in body, name
    for name in ("payroll_deductions", "unbooked_differences", "difference_list"):
        assert "_scope_branches(" in _fn(name), name


def test_page_shows_differences_and_the_owner_waiver():
    js = (PKG / "paris_erp" / "page" / "paris_cash_handover" / "paris_cash_handover.js").read_text(encoding="utf-8")
    for m in ("cash_handover.difference_list", "cash_handover.waive_difference", "cash_handover.book_difference", "إعفاء", "عجز"):
        assert m in js, m
