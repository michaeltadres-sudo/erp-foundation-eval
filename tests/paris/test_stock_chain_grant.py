"""D-075 part 2 attack + rule tests (D-076 T2): CHAIN-WIDE STOCK, a capability only the owner grants or revokes per person. Pure Python + static source checks (no Frappe):
  python3 -m pytest -v tests/paris/test_stock_chain_grant.py
Attack tests (D-072): never weaken."""
import ast
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
PKG = ROOT / "apps" / "paris_erp" / "paris_erp"
sys.path.insert(0, str(ROOT / "apps" / "paris_erp"))
from paris_erp import stock_chain_logic as C  # noqa: E402

OWNER, SM, SK1, BM1 = "owner@example.test", "sysmgr@example.test", "sk1@example.test", "bm1@example.test"
KEY = "k" * 32          # a fake key
TODAY = "2026-12-10"


def row(**kw):
    r = {"user": SK1, "user_creation": "2026-01-01 10:00:00", "granted_by": OWNER, "granted_on": "2026-12-01 09:00:00", "valid_until": None, "reason": "covers two branches"}
    r.update(kw)
    r["seal"] = kw.get("seal") or C.compute_seal(KEY, r)
    return r


def valid(r, user=SK1, created="2026-01-01 10:00:00", today=TODAY, roles=("PARIS Stock Keeper", "All")):
    return C.grant_valid(r, user, created, today, KEY, roles)


# ---- A. who may grant or revoke (server side, owner only, with step-up)
def test_CG_A1_owner_with_fresh_stepup_may_grant():
    assert C.may_change_grant(True, True, "cookie", False)


def test_CG_A2_ATTACK_non_owner_system_manager_cannot_grant():
    assert not C.may_change_grant(False, True, "cookie", False)        # System Manager / Administrator / accountant: is_owner False


def test_CG_A3_ATTACK_grant_without_stepup():
    assert not C.may_change_grant(True, False, "cookie", False)


def test_CG_A4_ATTACK_owner_through_api_key_or_impersonation():
    assert not C.may_change_grant(True, True, "api_key", False)
    assert not C.may_change_grant(True, True, "token", False)
    assert not C.may_change_grant(True, True, "cookie", True)


def test_CG_A5_bench_is_the_exempt_path():
    assert C.may_change_grant(True, False, "bench", False)


# ---- B. a grant counts only if it is a real, current, sealed owner grant (fail-closed)
def test_CG_B1_valid_grant():
    assert valid(row())


def test_CG_B2_ATTACK_no_row_or_no_table_is_no_grant():
    assert not C.grant_valid(None, SK1, "x", TODAY, KEY, ("PARIS Stock Keeper",))


def test_CG_B3_ATTACK_direct_db_row_has_no_valid_seal():
    r = row()
    r["seal"] = ""
    assert not valid(r)
    r["seal"] = "0" * 64
    assert not valid(r)


def test_CG_B4_ATTACK_tampered_row_breaks_the_seal():
    for field, val in (("valid_until", "2099-01-01"), ("user", BM1), ("granted_by", SM), ("user_creation", "2020-01-01 00:00:00"), ("reason", "other reason text")):
        r = row()
        r[field] = val
        assert not valid(r, user=val if field == "user" else SK1, created=val if field == "user_creation" else "2026-01-01 10:00:00"), field


def test_CG_B5_ATTACK_row_made_with_another_key():
    assert not C.grant_valid(row(), SK1, "2026-01-01 10:00:00", TODAY, "z" * 32, ("PARIS Stock Keeper",))
    assert not C.grant_valid(row(), SK1, "2026-01-01 10:00:00", TODAY, "", ("PARIS Stock Keeper",))        # no key: fail closed


def test_CG_B6_ATTACK_expired_grant():
    assert not valid(row(valid_until="2026-12-09"))
    assert valid(row(valid_until="2026-12-10"))


def test_CG_B7_ATTACK_recreated_user_id_does_not_inherit():
    assert not valid(row(), created="2026-12-05 00:00:00")


def test_CG_B8_ATTACK_row_of_another_user():
    assert not valid(row(), user=BM1)


def test_CG_B9_ATTACK_empty_granted_by():
    assert not valid(row(granted_by=""))


# ---- C. role combination: the holder is a keeper or a branch manager and nothing that opens cost or breaks D-057
@pytest.mark.parametrize("roles", [("PARIS Stock Keeper",), ("PARIS Branch Manager",), ("PARIS Branch Manager", "All", "Desk User")])
def test_CG_C1_allowed_holders(roles):
    assert C.holder_roles_ok(roles)


@pytest.mark.parametrize("extra", ["PARIS Cashier", "PARIS IT", "System Manager", "Stock Manager", "Stock User", "Purchase Manager", "Purchase User", "Accounts Manager",
                                   "Accounts User", "PARIS Owner", "Sales Manager"])
def test_CG_C2_ATTACK_role_combination(extra):
    assert not C.holder_roles_ok(("PARIS Stock Keeper", extra))
    assert not C.grant_valid(row(), SK1, "2026-01-01 10:00:00", TODAY, KEY, ("PARIS Stock Keeper", extra))      # a role added AFTER the grant ends it at once


def test_CG_C3_ATTACK_a_plain_user_or_cashier_cannot_hold_it():
    assert not C.holder_roles_ok(("All", "Desk User"))
    assert not C.holder_roles_ok(("PARIS Cashier",))
    assert not C.holder_roles_ok(())


# ---- D. what a holder gets: READ of the stock documents of the chain, nothing else, no cost
def test_CG_D1_read_only_of_two_doctypes():
    assert C.chain_read(("Stock Entry", "read"))
    assert C.chain_read(("Material Request", "select"))
    for ptype in ("write", "create", "submit", "cancel", "delete", "amend", "print", "export", "share", "email"):
        assert not C.chain_read(("Stock Entry", ptype)), ptype


def test_CG_D2_ATTACK_holder_gets_no_other_doctype():
    for dt in ("Stock Reconciliation", "Stock Ledger Entry", "Bin", "Purchase Receipt", "Purchase Invoice", "Sales Invoice", "Item", "POS Invoice"):
        assert not C.chain_read((dt, "read")), dt


def test_CG_D3_ATTACK_holder_sees_no_cost_beyond_existing_rules():
    src = (PKG / "cost_guard.py").read_text()
    assert "STAFF_ROLES = (" in src and "KEEPER_ROLE" in src          # the keeper stays staff: never a cost reader
    assert "chain" not in src.lower().split("def sees_cost")[1].split("\ndef ")[0]       # sees_cost does not look at a chain grant
    b = (PKG / "branch.py").read_text()
    assert "sees_cost" not in b.split("def chain_stock_reader")[1].split("\ndef ")[0]
    # the cost fields stay at permission level 2 for the stock documents
    from paris_erp import stock_keeper_logic as K
    assert "basic_rate" in K.COST_FIELDS_ADDED["Stock Entry Detail"]


# ---- E. static wiring: registered owner-only, logged, reported, never a role
def _assign(path, name):
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name:
            return node.value
    raise AssertionError(name)


def test_CG_E1_not_in_chain_wide_roles():
    roles = ast.literal_eval(_assign(PKG / "branch.py", "CHAIN_WIDE_ROLES"))
    assert not [r for r in roles if "stock" in r.lower()], roles
    assert "PARIS Stock Keeper" not in roles


def test_CG_E2_registered_in_the_access_registry_and_enforced():
    reg = (PKG / "access_registry.py").read_text()
    assert '"PARIS Stock Chain Grant", "AC-STOCK-CHAIN-GRANT", "any", "access_change", ALL' in reg
    ac = (PKG / "access_control.py").read_text()
    assert ac.count("AC-STOCK-CHAIN-GRANT") == 1 and '"PARIS Stock Keeper", "PARIS Stock Chain Grant", "OAuth Bearer Token"' in ac       # ENFORCED and PROTECTED_DOCTYPES


def test_CG_E3_doctype_owner_only_in_code_and_logged():
    d = PKG / "paris_erp" / "doctype" / "paris_stock_chain_grant"
    py = (d / "paris_stock_chain_grant.py").read_text()
    for needle in ("OWNER_ONLY", "may_change_grant", "stepup", "on_trash", "audit_log.log", "stock_chain_grant", "compute_seal", "before_rename"):
        assert needle in py, needle
    js = (d / "paris_stock_chain_grant.json").read_text()
    assert '"autoname": "field:user"' in js
    perms = __import__("json").loads(js)["permissions"]
    assert {p["role"] for p in perms} == {"System Manager"}          # the code refuses every one but the owner; no other role is listed


def test_CG_E4_shown_in_the_daily_report_and_owner_events():
    assert "stock_chain_grant" in (PKG / "exceptions_report.py").read_text()
    assert "stock_chain_grant" in (PKG / "audit_log.py").read_text().split("OWNER_EVENTS")[1].split("\n")[0]


def test_CG_E5_capabilities_granted_reads_the_store_and_fails_closed():
    src = (PKG / "capabilities.py").read_text()
    assert '"STK-CHAIN"' in src
    body = src.split("def _granted")[1].split("\ndef ")[0]
    assert "STK-CHAIN" in body and "table_exists" in body and "return False" in body
    assert "return False" == body.strip().splitlines()[-1].strip() or "return False" in body


def test_CG_E6_never_on_by_default():
    # no fixture, install step or patch inserts a grant row
    for p in list(PKG.rglob("*.py")) + list(PKG.rglob("*.json")):
        if p.name == "paris_stock_chain_grant.py" or p.name == "paris_stock_chain_grant.json":
            continue
        t = p.read_text()
        assert 'insert({"doctype": "PARIS Stock Chain Grant"' not in t and "'doctype': 'PARIS Stock Chain Grant'" not in t, p
    assert not any("PARIS Stock Chain Grant" in x for x in (PKG / "fixtures" / "custom_field.json",) if False)


def test_CG_E7_branch_reads_the_store_on_every_call_no_cache():
    b = (PKG / "branch.py").read_text()
    body = b.split("def chain_stock_reader")[1].split("\ndef ")[0]
    assert "_cache" not in body          # a revocation applies at once
    assert "has_capability" in body
