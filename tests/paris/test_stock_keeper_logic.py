"""D-075 part 1 attack + rule tests on paris_erp/stock_keeper_logic.py (pure Python, no Frappe):
  python3 -m pytest -v tests/paris/test_stock_keeper_logic.py
BR1 / BR2 are two branch warehouses. SK1 is the stock keeper of BR1. Attack tests (D-072): never weaken."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import stock_keeper_logic as L  # noqa: E402

BR1, BR2 = "BR1 - T", "BR2 - T"
SE, MR, SR = "Stock Entry", "Material Request", "Stock Reconciliation"


# ---- A. reads: only documents that touch the keeper's own branch
def test_SK_A1_reads_own_branch_document():
    assert L.may_read(SE, {BR1}, BR1)


def test_SK_A2_reads_incoming_transfer_into_own_branch():
    assert L.may_read(SE, {BR2, BR1}, BR1)          # sent by BR2 to BR1: the receiver sees it


def test_SK_A3_ATTACK_BR1_keeper_reads_BR2_document():
    assert not L.may_read(SE, {BR2}, BR1)
    assert not L.may_read(MR, {BR2}, BR1)


def test_SK_A4_ATTACK_no_branch_assignment_reads_nothing():
    assert not L.may_read(SE, {BR1}, None)
    assert not L.may_read(SE, set(), BR1)            # a document without a warehouse is not readable


def test_SK_A5_ATTACK_stock_reconciliation_never():
    assert not L.may_read(SR, {BR1}, BR1)
    assert not L.may_write(SR, {BR1}, {BR1}, BR1)
    assert SR not in L.KEEPER_DOCTYPES


# ---- B. create / submit: only the keeper's own branch
def test_SK_B1_receipt_into_own_branch():
    assert L.may_write(SE, set(), {BR1}, BR1)


def test_SK_B2_ATTACK_receipt_into_other_branch():
    assert not L.may_write(SE, set(), {BR2}, BR1)


def test_SK_B3_transfer_out_of_own_branch_to_other():
    assert L.may_write(SE, {BR1}, {BR2}, BR1, transfer=True)


def test_SK_B4_ATTACK_pull_stock_out_of_other_branch():
    assert not L.may_write(SE, {BR2}, {BR1}, BR1, transfer=True)          # BR1 keeper cannot send BR2's stock
    assert not L.may_write(SE, {BR1, BR2}, {BR2}, BR1, transfer=True)     # one foreign source row is enough to refuse


def test_SK_B5_ATTACK_issue_or_repack_touching_other_branch_without_transfer_flag():
    assert not L.may_write(SE, {BR1}, {BR2}, BR1, transfer=False)


def test_SK_B6_ATTACK_empty_document_or_no_branch():
    assert not L.may_write(SE, set(), set(), BR1)
    assert not L.may_write(SE, {BR1}, {BR1}, None)


def test_SK_B7_material_request_is_the_requesting_branch():
    assert L.may_write(MR, set(), {BR1}, BR1)
    assert not L.may_write(MR, set(), {BR2}, BR1)       # a request in the name of BR2


def test_SK_B8_other_doctypes_never():
    for dt in ("Delivery Note", "Sales Order", "Purchase Receipt", "Pick List", "Pricing Rule"):
        assert not L.may_write(dt, {BR1}, {BR1}, BR1)


# ---- C. receipt confirmation (inter-branch transfer)
def test_SK_C1_receiver_branch_confirms():
    assert L.may_confirm({BR2}, {BR1}, BR1, is_manager=False, is_keeper=True)
    assert L.may_confirm({BR2}, {BR1}, BR1, is_manager=True, is_keeper=False)


def test_SK_C2_ATTACK_confirm_receipt_into_another_branch():
    assert not L.may_confirm({BR2}, {BR1}, BR2, is_manager=False, is_keeper=True)   # BR2 keeper confirms a BR1 receipt
    assert not L.may_confirm({BR2}, {BR1}, BR2, is_manager=True, is_keeper=False)


def test_SK_C3_ATTACK_sender_confirms_own_shipment():
    assert not L.may_confirm({BR1}, {BR1}, BR1, is_manager=False, is_keeper=True)
    assert not L.may_confirm({BR1}, {BR2}, BR1, is_manager=False, is_keeper=True)   # sender is not the receiver


def test_SK_C4_ATTACK_plain_user_or_mixed_target():
    assert not L.may_confirm({BR2}, {BR1}, BR1, is_manager=False, is_keeper=False)
    assert not L.may_confirm({BR2}, {BR1, "BR3 - T"}, BR1, is_manager=False, is_keeper=True)   # not a single receiving branch
    assert not L.may_confirm({BR2}, set(), BR1, is_manager=False, is_keeper=True)


def test_SK_C5_difference_recorded():
    rows = [{"item_code": "A", "qty": 10, "received": 10}, {"item_code": "B", "qty": 5, "received": 3}]
    d = L.receipt_differences(rows)
    assert d == [{"item_code": "B", "sent": 5, "received": 3, "difference": -2}]


def test_SK_C6_ATTACK_received_more_than_sent_or_negative_refused():
    with pytest.raises(ValueError):
        L.receipt_differences([{"item_code": "A", "qty": 5, "received": 6}])
    with pytest.raises(ValueError):
        L.receipt_differences([{"item_code": "A", "qty": 5, "received": -1}])
    with pytest.raises(ValueError):
        L.receipt_differences([{"item_code": "A", "qty": 5, "received": "x"}])


# ---- D. role combination (D-057): the keeper holds nothing else
def test_SK_D1_keeper_alone_ok():
    assert L.keeper_forbidden_roles({"PARIS Stock Keeper", "All", "Desk User"}) == set()


@pytest.mark.parametrize("other", ["PARIS Cashier", "PARIS Branch Manager", "Stock User", "Stock Manager", "Purchase User",
                                   "Purchase Manager", "Accounts User", "System Manager", "Sales Manager", "PARIS Auditor"])
def test_SK_D2_ATTACK_role_combination(other):
    assert L.keeper_forbidden_roles({"PARIS Stock Keeper", other}) == {other}


def test_SK_D3_non_keeper_unaffected():
    assert L.keeper_forbidden_roles({"PARIS Cashier", "PARIS Branch Manager"}) == set()


def test_SK_D4_cost_fields_declared():
    for dt in ("Stock Entry Detail", "Bin", "Stock Entry", "Material Request Item"):
        assert dt in L.COST_FIELDS_ADDED
    assert "basic_rate" in L.COST_FIELDS_ADDED["Stock Entry Detail"]
    assert "valuation_rate" in L.COST_FIELDS_ADDED["Bin"]


def test_SK_D5_keeper_not_in_chain_wide_roles():
    # static check of the source (branch.py imports Frappe): D-075 says do NOT add stock roles to CHAIN_WIDE_ROLES
    src = (pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp" / "branch.py").read_text()
    line = [x for x in src.splitlines() if x.startswith("CHAIN_WIDE_ROLES")][0]
    assert "Stock" not in line and "Keeper" not in line
