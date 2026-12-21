"""PILOT-GATE (D-134 / brief item F12): a branch expense must never credit the POS drawer cash account. The drawer's expected cash at the
closing knows only the shift's invoices, cash moves, gift cards and deposits (drawer.drawer_extras), so an expense posted to the drawer
account made the count look short and, with the shift's cash-difference posting, credited the same cash twice. Fix: an expense is paid
from the branch's petty cash / safe account (POS Profile.paris_petty_cash_account), which is never a drawer account.
Pure Python, no Frappe."""
import json
import pathlib
import re
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import expense_logic as L  # noqa: E402

PKG = APP / "paris_erp"


def test_drawer_account_is_refused_even_if_listed_as_petty():
    drawers = {"Cash Till A - X"}
    assert L.cash_account_problem("Cash Till A - X", ["Petty A - X"], drawers) == "DRAWER_ACCOUNT"
    # a profile that names its own drawer as petty cash does not make the drawer usable
    assert L.cash_account_problem("Cash Till A - X", ["Cash Till A - X"], drawers) == "DRAWER_ACCOUNT"


def test_other_branch_petty_cash_refused_and_own_accepted():
    assert L.cash_account_problem("Petty B - X", ["Petty A - X"], {"Cash Till A - X"}) == "NOT_YOUR_BRANCH_CASH"
    assert L.cash_account_problem("Petty A - X", ["Petty A - X"], {"Cash Till A - X"}) is None


def test_petty_accounts_never_include_a_drawer():
    assert L.petty_accounts([("Petty A - X", "Cash Till A - X"), ("Cash Till B - X", "Cash Till B - X"), (None, "Cash Till C - X")],
                            {"Cash Till A - X", "Cash Till B - X", "Cash Till C - X"}) == ["Petty A - X"]


def test_branch_accounts_read_the_petty_cash_field_not_the_drawer():
    s = (PKG / "expenses.py").read_text(encoding="utf-8")
    body = re.search(r"def branch_accounts\(branch\):(.*?)\n\ndef ", s, re.S).group(1)
    assert "paris_petty_cash_account" in body
    assert "L.petty_accounts(" in body
    assert "DRAWER_ACCOUNT" in s                                     # the refusal text exists at record and at posting


def test_custom_field_exists_on_pos_profile():
    rows = json.loads((PKG / "fixtures" / "custom_field.json").read_text(encoding="utf-8"))
    f = [r for r in rows if r["dt"] == "POS Profile" and r["fieldname"] == "paris_petty_cash_account"]
    assert f and f[0]["fieldtype"] == "Link" and f[0]["options"] == "Account" and f[0].get("permlevel") == 1
