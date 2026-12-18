"""X28 (merge defect, money): on the merged branch the campaign code was checked AFTER F37's discount plan (DS.evaluate) and its percent was
written into a variable the invoice no longer reads, so a valid code gave no discount. These pure checks read the cashier API's source and
guard the order: the code is checked before the plan, its percent goes into the plan's data, and the redemption records the plan's
discount (the ERPNext document discount is always 0 since F37). The money itself is proven on a real site by the x28_* checks of
tests/paris/f28_runtime_attacks.py."""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
POS = ROOT / "apps/paris_erp/paris_erp/api/pos.py"
CAMP = ROOT / "apps/paris_erp/paris_erp/campaigns.py"


def _func(path, name):
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node, ast.get_source_segment(path.read_text(), node)
    raise AssertionError(f"{name} not found in {path}")


def _calls(node, attr):
    return [n for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == attr]


def test_code_checked_before_the_plan():
    node, _src = _func(POS, "_build_and_submit")
    check = _calls(node, "check_code_for_sale")
    ev = _calls(node, "evaluate")
    assert len(check) == 1 and len(ev) == 1
    assert check[0].lineno < ev[0].lineno, "the campaign code must be checked before F37's plan (DS.evaluate)"


def test_plan_gets_the_code_percent():
    node, src = _func(POS, "_build_and_submit")
    ev = _calls(node, "evaluate")[0]
    data_arg = ev.args[1]
    assert isinstance(data_arg, ast.Name) and data_arg.id != "data", "DS.evaluate must get the data with the code's percent, not the raw payload"
    assert f"{data_arg.id} = dict(data, discount_percentage=inv_disc, discount_amount=0)" in src


def test_typed_amount_counts_as_another_discount():
    node, _src = _func(POS, "_build_and_submit")
    call = _calls(node, "check_code_for_sale")[0]
    other = ast.unparse(call.args[4])
    assert "inv_amt" in other and "inv_disc" in other, "a typed invoice discount amount must also refuse the code (no stacking)"


def test_redemption_records_the_plans_discount():
    node, _src = _func(POS, "_build_and_submit")
    rec = _calls(node, "record_use")[0]
    assert any(k.arg == "amount" and "invoice_discount" in ast.unparse(k.value) for k in rec.keywords)
    _n, csrc = _func(CAMP, "record_use")
    assert "amount=None" in csrc


# ---------------------------------------------------------------- D-122 (owner, 16 Dec 2026): the campaign's own percent is not measured by the caps
import os  # noqa: E402
import sys  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "apps", "paris_erp"))
from paris_erp import discount_logic as D  # noqa: E402

CASHIER = {"line_pct": 15, "inv_pct": None, "line_amt": None, "inv_amt": None}
MANAGER = {"line_pct": 25, "inv_pct": None, "line_amt": None, "inv_amt": None}


def _ln(pct=0, price=100, qty=1, item="A"):
    return {"item_code": item, "price": price, "qty": qty, "pct": pct, "amt": 0}


def test_d122_code_above_the_cashier_cap_is_not_measured():
    lines = [_ln()]
    p = D.plan(lines, 20)
    assert D.cap_errors(p, CASHIER), "control: a typed 20 % is above the cashier's 15 %"
    assert D.cap_errors(D.capped_part(lines, p, 20), CASHIER) == []
    assert p["net"] == 80.0, "the code's percent still reaches the money"


def test_d122_extra_line_discount_above_the_cap_is_still_capped():
    lines = [_ln(16)]
    p = D.plan(lines, 20)
    errs = D.cap_errors(D.capped_part(lines, p, 20), CASHIER)
    assert len(errs) == 1 and "line discount 16.00%" in errs[0]
    assert D.cap_errors(D.capped_part(lines, p, 20), MANAGER) == [], "the manager's own cap measures the extra discount only"
    assert p["net"] == 67.2


def test_d122_line_within_the_cap_plus_code_is_not_blocked():
    lines = [_ln(10)]
    p = D.plan(lines, 20)
    assert D.cap_errors(p, MANAGER), "control: 28 % in all would be above even the manager's 25 % if the code were measured"
    assert D.cap_errors(D.capped_part(lines, p, 20), CASHIER) == []


def test_d122_no_code_measures_the_whole_sale():
    lines = [_ln(16)]
    p = D.plan(lines, 5)
    assert D.capped_part(lines, p, 0) is p
    assert D.capped_part(lines, p, None) is p


def test_d122_floor_still_measured_on_the_whole_sale():
    lines = [_ln()]
    p = D.plan(lines, 10)
    assert D.floor_lines(p, [95]) == [1], "the code's percent counts for the price floor"


def test_d122_evaluate_caps_the_capped_part_and_floors_the_whole_plan():
    path = ROOT / "apps/paris_erp/paris_erp/discounts.py"
    node, src = _func(path, "evaluate")
    assert "campaign_pct" in [a.arg for a in node.args.args + node.args.kwonlyargs]
    assert "capped_part(" in src
    assert "floor_lines(p," in src, "the floor is checked on the whole plan (the code's percent included)"
    assert "cap_errors(p," not in src, "evaluate never measures the code's own percent against a cap"
    _n, asrc = _func(path, "_approver_check")
    assert "cap_errors(p," not in asrc, "the approver's own cap measures the capped part too"
    node, _s = _func(POS, "_build_and_submit")
    ev = _calls(node, "evaluate")[0]
    assert any(k.arg == "campaign_pct" for k in ev.keywords), "the cashier API passes the code's percent to F37's evaluate"
