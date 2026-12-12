"""X4_4 (N9): Sales Invoice must keep BOTH the branch hook and the D-098 cashier hook; they must never replace each other."""
import ast
import pathlib

HOOKS = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp/hooks.py"


def _assigned():
    out = {}
    for n in ast.parse(HOOKS.read_text()).body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Subscript) and getattr(n.targets[0].value, "id", "") == "has_permission":
            out[ast.literal_eval(n.targets[0].slice)] = ast.literal_eval(n.value)
    return out


def test_sales_invoice_keeps_branch_and_cashier_hooks():
    v = _assigned()["Sales Invoice"]
    v = [v] if isinstance(v, str) else v
    assert "paris_erp.branch.has_permission" in v
    assert "paris_erp.customer_guard.sales_invoice_permission" in v


def test_payment_entry_has_branch_hook():
    assert "paris_erp.branch.payment_entry_permission" in str(_assigned()["Payment Entry"])
