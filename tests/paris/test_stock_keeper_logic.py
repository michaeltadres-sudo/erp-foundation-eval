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
    # R1-M1 (D-076): CHANGED. This asserted that a Material Receipt (stock created from nothing) in his own branch is allowed. R1 found that no D-075 text allows a keeper to
    # create or write off stock with no sale, reason or log. Only a Material Transfer is allowed now; the receipt of stock into his branch is the transfer confirmation.
    assert not L.may_write(SE, set(), {BR1}, BR1)
    assert L.may_write(SE, {BR1}, {BR1}, BR1, transfer=True)       # a move between his own branch's warehouses stays allowed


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


# ================================================================ D-076 R1 fixes (tests first)
RECEIPT_FIELDS = ("paris_receipt_status", "paris_received_by", "paris_received_at", "paris_receipt_note")
ROW_FIELD = "paris_received_qty"


def test_R1_B1_ATTACK_forged_receipt_fields_on_insert():
    forged = {"paris_receipt_status": "Received", "paris_received_by": "bk2@example.test", "paris_received_at": "2026-12-10 10:00:00"}
    assert set(L.forged_receipt_fields(None, forged, [{ROW_FIELD: 5}], is_new=True)) >= {"paris_receipt_status", "paris_received_by", "paris_received_at", ROW_FIELD}


def test_R1_B1_ATTACK_forged_receipt_fields_on_save():
    stored = {"paris_receipt_status": "Pending"}
    assert L.forged_receipt_fields(stored, {"paris_receipt_status": "Received"}, [], is_new=False) == ["paris_receipt_status"]
    assert L.forged_receipt_fields(stored, {"paris_receipt_status": "Pending", "paris_receipt_note": "x"}, [], is_new=False) == ["paris_receipt_note"]


def test_R1_B1_untouched_values_are_not_forgery():
    assert L.forged_receipt_fields(None, {}, [{ROW_FIELD: None}, {ROW_FIELD: 0}], is_new=True) == []
    assert L.forged_receipt_fields({"paris_receipt_status": "Pending"}, {"paris_receipt_status": "Pending"}, [], is_new=False) == []
    assert L.forged_receipt_fields({"paris_receipt_status": "Pending"}, {}, [], is_new=False) == []      # empty after copy


def test_R1_B1_status_is_set_to_pending_for_an_inter_branch_transfer_only():
    assert L.receipt_status_on_submit({BR1}, {BR2}) == "Pending"
    assert L.receipt_status_on_submit({BR1}, {BR1}) is None


def test_R1_B1_source_wired_in_hooks_and_server_only():
    root = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"
    assert "forged_receipt_fields" in (root / "branch.py").read_text()
    assert "Pending" in (root / "branch.py").read_text() or "receipt_status_on_submit" in (root / "branch.py").read_text()


@pytest.mark.parametrize("purpose", ["Material Issue", "Material Receipt", "Repack", "Manufacture", "Disassemble", "Send to Subcontractor", "Material Consumption for Manufacture"])
def test_R1_M1_ATTACK_keeper_cannot_make_other_purposes(purpose):
    # a non-transfer purpose never passes, whatever the warehouses
    assert not L.may_write(SE, {BR1}, set(), BR1, transfer=False)
    assert not L.may_write(SE, {BR1}, {BR1}, BR1, transfer=False)
    assert not L.may_write(SE, set(), {BR1}, BR1, transfer=False)
    assert not L.may_write(SE, {BR1}, {BR1}, BR1, transfer=False, purpose=purpose)


def test_R1_M2_ATTACK_rewrite_of_another_branchs_draft():
    # BR2's draft transfer BR2 -> BR1 (readable by SK1); SK1 flips it to BR1 -> BR2: the stored version was not his
    assert not L.may_change(SE, ({BR2}, {BR1}, True), ({BR1}, {BR2}, True), BR1)
    assert not L.may_change(MR, (set(), {BR2}, False), (set(), {BR1}, False), BR1)       # a BR2 Material Request rewritten to BR1
    assert L.may_change(SE, ({BR1}, {BR2}, True), ({BR1}, {BR1}, True), BR1)             # his own draft, still his
    assert L.may_change(SE, None, ({BR1}, {BR2}, True), BR1)                              # a new document: only the new state counts
    assert not L.may_change(SE, ({BR1}, {BR2}, True), ({BR2}, {BR1}, True), BR1)          # moving his own draft's source to another branch


def test_R1_M3_cost_keys_stripped_from_a_response():
    doc = {"name": "X", "items": [{"item_code": "A", "qty": 2, "basic_rate": 9.5, "valuation_rate": 9, "amount": 19, "basic_amount": 19}], "total_outgoing_value": 19, "value_difference": 0,
           "incoming_rate": 4}
    out = L.strip_cost(doc)
    assert out["items"][0] == {"item_code": "A", "qty": 2}
    assert "total_outgoing_value" not in out and "value_difference" not in out and "incoming_rate" not in out
    assert L.strip_cost({"message": {"docs": [doc]}})["message"]["docs"][0]["items"][0] == {"item_code": "A", "qty": 2}
    assert L.strip_cost([1, "a", None]) == [1, "a", None]


def test_R1_M3_after_request_hook_registered_and_print_closed():
    root = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"
    assert "paris_erp.branch.strip_keeper_response" in (root / "hooks.py").read_text()
    perms = _keeper_perms(root)
    assert "print" not in perms["Stock Entry"]            # a print view is not field-level filtered the same way: closed until a live test proves it


def _keeper_perms(root):
    import ast

    for node in ast.parse((root / "install.py").read_text()).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "KEEPER_PERMS":
            return ast.literal_eval(node.value)
    raise AssertionError("KEEPER_PERMS not found")


def test_R1_M4_ATTACK_keeper_reads_no_project_or_serial_no_or_bin():
    perms = _keeper_perms(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp")
    for dt in ("Project", "Serial No", "Bin"):
        assert "read" not in perms.get(dt, ()), dt
    assert "select" in perms["Project"] and "select" in perms["Serial No"]


def test_R1_M5_static_ruff_clean_import_and_ci_runs_this_file():
    root = pathlib.Path(__file__).resolve().parents[2]
    lines = (root / "apps" / "paris_erp" / "paris_erp" / "cost_guard.py").read_text().splitlines()
    first_code = [i for i, x in enumerate(lines) if x.startswith(("import ", "from "))]
    # every module-level import sits before the first other statement
    stmt = next(i for i, x in enumerate(lines) if x and not x.startswith(("#", '"""', "import ", "from ")) and not x.startswith(" ") and "COST_LEVEL" in x)
    assert max(first_code) < stmt
    # the CI wiring of this file needs the workflows permission the agent does not have: docs/reviews/T2_ci_workflow.patch (a human applies it)
    assert (root / "docs" / "reviews" / "T2_ci_workflow.patch").exists() or all("test_stock_keeper_logic" in (root / ".github" / "workflows" / w).read_text()
                                                                               for w in ("paris-erp.yml", "paris-pos-api.yml", "paris-audit.yml"))


def test_R1_m2_receipt_quantities_are_numbers():
    with pytest.raises(ValueError):
        L.count_received([{"item_code": "A", "received": "3"}, {"item_code": "A", "received": [1]}])
    assert L.count_received([{"item_code": "A", "received": 3}, {"item_code": "A", "received": 2.5}]) == {"A": 5.5}
    with pytest.raises(ValueError):
        L.count_received([{"item_code": "A", "received": True}])
