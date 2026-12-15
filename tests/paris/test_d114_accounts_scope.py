"""D-114 (Michael, 15 Dec 2026): an accountant seeing every branch is no longer built into the Accounts Manager / Accounts User roles; it is the
D-097 per-person permission ACC-ALL-BRANCHES that the owner switches on or off (default: not granted).

Pure tests (no Frappe) of paris_erp/branch_scope_logic.py, plus static checks that branch.py and hooks.py use it. The real-site checks are the
d114_* lines of tests/paris/h1b_runtime_attacks.py (PART bo1)."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
try:
    from paris_erp import branch_scope_logic as L  # noqa: E402
except ImportError:          # tests first: each test fails on its own (a collection error would stop the other unit tests)
    L = None


@pytest.fixture(autouse=True)
def _module_present():
    assert L is not None, "paris_erp/branch_scope_logic.py is missing (D-114 not built yet)"

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"
ALL = ("WH-A", "WH-B", "WH-C")


def scope(rules, works_in=(), all_branches=ALL):
    return L.accounts_scope([{"decision": d, "branch": b} for d, b in rules], works_in=works_in, all_branches=all_branches)


# ---------------------------------------------------------------- the decision
def test_action_code_and_roles():
    assert L.ACC_ALL_BRANCHES == "ACC-ALL-BRANCHES"
    assert set(L.ACCOUNTS_ROLES) == {"Accounts Manager", "Accounts User"}


def test_no_rule_no_branch_default_not_granted():
    assert scope([]) == (False, frozenset())


def test_no_rule_works_in_only():
    assert scope([], works_in=("WH-A",)) == (False, frozenset({"WH-A"}))


def test_general_grant_is_chain_wide():
    chain, branches = scope([("Grant", None)])
    assert chain is True and branches == frozenset(ALL)


def test_general_block_or_ask_is_not_granted():
    for d in ("Block", "Ask"):
        assert scope([(d, None)], works_in=("WH-A",)) == (False, frozenset({"WH-A"}))


def test_branch_grant_adds_that_branch_only():
    assert scope([("Grant", "WH-B")]) == (False, frozenset({"WH-B"}))
    assert scope([("Grant", "WH-B")], works_in=("WH-A",)) == (False, frozenset({"WH-A", "WH-B"}))


def test_branch_block_or_ask_adds_nothing():
    assert scope([("Block", "WH-B"), ("Ask", "WH-C")]) == (False, frozenset())


def test_general_grant_with_a_blocked_branch_is_every_other_branch():
    chain, branches = scope([("Grant", None), ("Block", "WH-B")])
    assert chain is False and branches == frozenset({"WH-A", "WH-C"})


def test_general_block_with_a_branch_grant():
    assert scope([("Block", None), ("Grant", "WH-C")]) == (False, frozenset({"WH-C"}))


def test_strictest_of_the_same_level_wins():
    # two rows of one level can only come from a race (the doctype refuses a duplicate): the strictest decision counts, as in permission_rules.decide
    assert scope([("Grant", None), ("Block", None)]) == (False, frozenset())
    assert scope([("Grant", "WH-B"), ("Ask", "WH-B")]) == (False, frozenset())


def test_unknown_decision_is_ignored():
    assert scope([("Yes", None), ("", "WH-B")]) == (False, frozenset())


def test_works_in_is_kept_under_a_general_grant_with_exceptions():
    chain, branches = scope([("Grant", None), ("Block", "WH-A")], works_in=("WH-A",))
    assert chain is False and branches == frozenset(ALL)


# ---------------------------------------------------------------- the SQL conditions for a limited accountant
def test_chain_level_doctypes_are_closed():
    for dt in ("Journal Entry", "Bank Transaction", "Period Closing Voucher"):
        assert dt in L.CHAIN_LEVEL_DOCTYPES
        assert L.condition(dt, "`tabX`", "'WH-A'", "'P-A'") == "1=0"


def test_every_scoped_doctype_is_listed():
    for dt in ("Purchase Invoice", "Purchase Receipt", "Purchase Order", "Payment Entry", "GL Entry", "Payment Ledger Entry", "Journal Entry"):
        assert dt in L.ACCOUNTS_SCOPED_DOCTYPES


def test_unknown_doctype_is_not_touched():
    assert L.condition("Customer", "`tabCustomer`", "'WH-A'", "'P-A'") == ""


def test_no_branch_means_nothing():
    for dt in L.ACCOUNTS_SCOPED_DOCTYPES:
        assert L.condition(dt, f"`tab{dt}`", None, None) == "1=0", dt


def test_purchase_invoice_needs_a_warehouse_of_the_branch():
    c = L.condition("Purchase Invoice", "`tabPurchase Invoice`", "'WH-A'", "'P-A'")
    assert "`tabPurchase Invoice`.`set_warehouse`" in c and "`tabPurchase Invoice Item`" in c
    assert "not exists" in c          # no line of another branch
    assert "in ('WH-A')" in c          # and at least one line or the header in the branch: a PI without any warehouse is chain-level


def test_payment_entry_by_its_invoices():
    c = L.condition("Payment Entry", "`tabPayment Entry`", "'WH-A'", "'P-A'")
    assert "`tabPayment Entry Reference`" in c and "pos_profile in ('P-A')" in c and "not exists" in c and "exists" in c


def test_payment_entry_without_profiles_still_by_purchase_invoices():
    c = L.condition("Payment Entry", "`tabPayment Entry`", "'WH-A'", None)
    assert c != "1=0" and "pos_profile" not in c and "`tabPurchase Invoice`" in c


def test_ledger_rows_by_their_voucher():
    c = L.condition("GL Entry", "`tabGL Entry`", "'WH-A'", "'P-A'")
    assert "`tabGL Entry`.`voucher_type`" in c and "`tabGL Entry`.`voucher_no`" in c
    for v in ("'Sales Invoice'", "'POS Invoice'", "'Payment Entry'", "'Purchase Invoice'"):
        assert v in c, v
    assert "'Journal Entry'" not in c       # a journal entry is chain-level


def test_warehouses_in_scope():
    assert L.warehouses_in_scope({"WH-A"}, {"WH-A", "WH-B"})
    assert not L.warehouses_in_scope(set(), {"WH-A"})                 # no warehouse: chain-level
    assert not L.warehouses_in_scope({"WH-A", "WH-C"}, {"WH-A"})       # one line of another branch


# ---------------------------------------------------------------- the wiring (static)
def test_accounts_roles_are_no_longer_chain_wide_by_role():
    src = (APP / "branch.py").read_text()
    line = [x for x in src.splitlines() if x.startswith("CHAIN_WIDE_ROLES")]
    assert line and "Accounts" not in line[0], line
    assert "ACC_ALL_BRANCHES" in src and "branch_scope_logic" in src


def test_hooks_scope_the_accounting_doctypes():
    src = (APP / "hooks.py").read_text()
    assert "paris_erp.branch.q_accounts" in src and "paris_erp.branch.has_permission_accounts" in src
    assert "ACCOUNTS_SCOPED_DOCTYPES" in src


def test_the_permission_rule_store_is_on_this_branch():
    assert (APP / "permission_rules.py").exists()
    assert (APP / "paris_erp" / "doctype" / "paris_permission_rule" / "paris_permission_rule.json").exists()
