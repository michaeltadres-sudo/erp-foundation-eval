"""D-138 (1) (Michael, 22 Dec 2026): each cashier has his own expense allowance that the owner sets and approves. An expense of a cashier
is posted at once only within the category rule AND within his allowance for the month; above it, or with no allowance, it waits for the
owner. The allowance is a fixed amount per month or a percent of his own sales of the month. Pure Python, no Frappe."""
import json
import pathlib
import re
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import expense_logic as L  # noqa: E402

PKG = APP / "paris_erp"


def test_amount_allowance():
    assert L.allowance_limit("Amount per month", 500, 0) == 500.0
    assert L.allowance_limit("Amount per month", 0, 9999) == 0.0


def test_percent_allowance_is_of_his_own_sales():
    assert L.allowance_limit("Percent of own sales", 2, 30000) == 600.0
    assert L.allowance_limit("Percent of own sales", 2, -500) == 0.0        # returns larger than sales never give a negative limit


def test_within_and_above_the_allowance():
    assert L.allowance_ok(100, 500, 400) is True
    assert L.allowance_ok(100.01, 500, 400) is False
    assert L.allowance_ok(10, 0, 0) is False          # no allowance left: the owner decides


def test_who_needs_an_allowance():
    assert L.needs_allowance(["PARIS Cashier"]) is True
    assert L.needs_allowance(["PARIS Cashier", "PARIS Branch Manager"]) is False
    assert L.needs_allowance(["Accounts User"]) is False


def test_branch_row_wins_over_general_row_and_disabled_rows_are_ignored():
    rows = [{"branch": None, "kind": "Amount per month", "value": 300, "enabled": 1},
            {"branch": "B1", "kind": "Amount per month", "value": 800, "enabled": 1},
            {"branch": "B2", "kind": "Amount per month", "value": 900, "enabled": 0}]
    assert L.pick_allowance(rows, "B1")["value"] == 800
    assert L.pick_allowance(rows, "B2")["value"] == 300
    assert L.pick_allowance([rows[2]], "B2") is None


def test_the_decision():
    # category rule refuses: never auto, whatever the allowance
    assert L.auto_with_allowance(False, True, {"x": 1}, 1000, 0, 10) is False
    # a cashier without an allowance: the owner decides
    assert L.auto_with_allowance(True, True, None, 0, 0, 10) is False
    # a branch manager / accountant without an allowance: unchanged (the category rule decides)
    assert L.auto_with_allowance(True, False, None, 0, 0, 10) is True
    # with an allowance: held to it
    assert L.auto_with_allowance(True, True, {"x": 1}, 500, 450, 60) is False
    assert L.auto_with_allowance(True, True, {"x": 1}, 500, 400, 60) is True


def test_row_errors():
    assert L.allowance_error("Amount per month", 500) is None
    assert L.allowance_error("Percent of own sales", 101)
    assert L.allowance_error("Percent of own sales", 0)
    assert L.allowance_error("Weekly", 5)
    assert L.allowance_error("Amount per month", L.MAX_AMOUNT + 1)


def test_the_table_is_on_the_settings_at_permission_level_1():
    s = json.loads((PKG / "paris_erp" / "doctype" / "paris_settings" / "paris_settings.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in s["fields"]}
    assert f["expense_allowances"]["fieldtype"] == "Table" and f["expense_allowances"]["options"] == "PARIS Expense Allowance"
    assert f["expense_allowances"].get("permlevel") == 1
    c = json.loads((PKG / "paris_erp" / "doctype" / "paris_expense_allowance" / "paris_expense_allowance.json").read_text(encoding="utf-8"))
    assert c["istable"] == 1 and {"user", "branch", "kind", "value", "enabled"} <= {x["fieldname"] for x in c["fields"]}


def test_the_owner_alone_changes_the_allowances_with_a_reason():
    s = (PKG / "limits.py").read_text(encoding="utf-8")
    body = re.search(r"def _owner_changes\(doc, before\):(.*?)\n\n\ndef ", s, re.S).group(1)
    assert "allowance_changes" in body and "is_owner" in body


def test_posting_reads_the_allowance():
    s = (PKG / "expenses.py").read_text(encoding="utf-8")
    body = re.search(r"def after_insert\(doc, method=None\):(.*?)\n\n\ndef ", s, re.S).group(1)
    assert "_allowance_allows" in body
