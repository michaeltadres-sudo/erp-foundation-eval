"""UPG-1664 (ERPNext v16.64.0): erpnext's get_bank_cash_account became a permission-checked endpoint (Company select, Mode of Payment list,
Account select for the session user). PARIS used it as an internal lookup of a payment method's account after its own gates, so on the new
version a cashier / delegate was refused (CI 51362371973: f16, f25, f25g, t29). PARIS calls the plain lookup (the old body, kept upstream as
get_mode_of_payment_account) through paris_erp.erp_compat.mode_account, the same behaviour as on v16.60.0."""
import ast
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp"


def test_no_paris_code_calls_the_permission_checked_endpoint():
    hits = []
    for p in APP.rglob("*.py"):
        if p.name == "erp_compat.py":
            continue
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom) and any(a.name == "get_bank_cash_account" for a in n.names):
                hits.append(f"{p.relative_to(APP)}:{n.lineno}")
    assert hits == []


def test_the_compat_lookup_prefers_the_plain_one():
    src = (APP / "erp_compat.py").read_text(encoding="utf-8")
    assert "get_mode_of_payment_account" in src and "def mode_account(" in src and "whitelist" not in src
