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
