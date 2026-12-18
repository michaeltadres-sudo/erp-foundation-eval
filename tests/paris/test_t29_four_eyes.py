"""T29 (RF29 t1): pure tests (no Frappe) that the four-eyes runtime checks through the owner approvals inbox cover every document source of the
task, and that each of those sources is decided by the document's OWN method (the inbox never writes the document itself).
The proof itself is the real-site HTTP checks in tests/paris/t29_runtime_attacks.py.
Run: python3 -m pytest -q tests/paris/test_t29_four_eyes.py"""
import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "paris_erp"))
from paris_erp import approvals_logic as L  # noqa: E402

TASK_SOURCES = ("refund", "cash_move", "expense", "purchase_order", "discount")
RUNTIME = ROOT / "tests" / "paris" / "t29_runtime_attacks.py"


def _src():
    return RUNTIME.read_text(encoding="utf-8")


def test_every_task_source_is_a_document_source_with_its_own_approve_method():
    by = L.by_key()
    for k in TASK_SOURCES:
        s = by[k]
        assert s.kind == "doc", k
        assert s.approve is not None, k
        assert s.approve.method == "submit" or s.approve.method.startswith("paris_erp."), k
        assert s.by, f"{k}: the inbox must know who asked (four eyes compares him with the person who taps)"


def test_runtime_file_covers_every_task_source():
    m = re.search(r"^SOURCES = (\(.*?\))$", _src(), re.M)
    assert m, "SOURCES tuple missing in the runtime file"
    assert tuple(ast.literal_eval(m.group(1))) == TASK_SOURCES


def test_runtime_file_has_one_spec_per_source():
    src = _src()
    for k in TASK_SOURCES:
        assert re.search(rf'^\s+"{k}": \(make_{k},', src, re.M), k


def test_runtime_check_names_are_the_ones_of_the_task():
    src = _src()
    for name in ('f"delegate_cannot_approve_his_own_{key}"', 'f"other_delegate_may_approve_{key}"', 'f"own_{key}_left_unchanged_after_the_refusal"'):
        assert name in src, name


def test_an_absent_source_is_never_a_pass():
    src = _src()
    start = src.index("if src is None or not A.present(src):")
    block = src[start:src.index("return", start)]
    assert "_info(" in block and "NOT TESTED" in block
    assert "_out(" not in block and "check(" not in block


# ---------------------------------------------------------------- T29b (merged site): the office buyer fixture and the purchase-order four eyes
AUTO_PO = ROOT / "apps" / "paris_erp" / "paris_erp" / "auto_po.py"


def _func_src(path, name):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(path.read_text(encoding="utf-8"), fn)


def test_t29b_office_buyers_hold_purchase_user_and_the_same_roles():
    src = _src()
    roles = re.findall(r'make_user\("buy(?:own|other)", (\[[^\]]*\])\)', src)
    assert len(roles) == 2, roles
    a, b = (ast.literal_eval(r) for r in roles)
    assert a == b, "both buyers hold the same roles (four eyes compares two equal delegates)"
    assert {"Purchase Manager", "Purchase User"} <= set(a), a
    assert "PARIS Branch Manager" not in a and "PARIS Cashier" not in a, "D-057 RA-15: staff never hold the buying roles"


def test_t29b_route_and_item_create_checks_are_in_the_runtime_file():
    src = _src()
    for name in ("t29b_item_read_rights_positive_control", "t29b_po_without_item_read_refused_by_erpnext",
                 "t29b_refusal_is_erpnext_get_item_details_not_a_paris_hook", "t29b_buyer_with_purchase_user_makes_the_same_po_positive_control",
                 "t29b_buyer_has_no_item_create_right", "t29b_buyer_cannot_create_an_item_over_http",
                 "t29b_item_manager_may_create_an_item_over_http_positive_control"):
        assert f'"{name}"' in src, name
    # the old buyer (no Purchase User) is kept as the refused side of the route proof
    assert 'make_user("pmonly", ["Purchase Manager", "Accounts Manager"])' in src


def test_t29b_purchase_order_approval_has_its_own_four_eyes():
    """The inbox approves a PARIS purchase order by submit: the four-eyes rule must be the source's own (its before_submit), never the inbox's."""
    body = _func_src(AUTO_PO, "before_submit_purchase_order")
    assert "FOUR_EYES" in body, "the creator of a PARIS draft is refused approving it with [FOUR_EYES]"
    assert re.search(r"same_user\(\s*doc\.owner", body), "the creator is the draft's owner (the inbox's 'by' field), compared with same_user"
    assert "is_owner(" in body, "the owner keeps approving every draft, his own included (as expenses.approve)"
    i_four, i_req = body.index("FOUR_EYES"), body.index("PR.require(")
    assert i_req < i_four, "the D-097 approval right is checked first (its own codes NOT_ALLOWED / ASK_OWNER stay as F22 tests them)"
