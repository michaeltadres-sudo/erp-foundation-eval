"""The «fast» sales invoice, part 6: how it is reached (design paris-erp/invoice-design.md). «البيع» in the fixed bar opens the cashier screen,
never ERPNext's new Sales Invoice form; the original form stays under «النظام الكامل» for those who already have it. Nothing is opened to any role."""
import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
_spec = importlib.util.spec_from_file_location("menu_logic_inv", APP / "menu_logic.py")
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)


def test_the_bar_sale_opens_the_cashier_screen():
    for screen in (M.OWNER, M.MANAGER):
        bar = M.menu_for(screen, lambda e: True)["bar"]
        pos = [b for b in bar if b["k"] == "pos"]
        assert pos and pos[0]["u"] == "/desk/paris-pos" and pos[0]["l"] == "البيع", (screen, bar)
    assert M.url_of(M.BY_KEY["pos"]) == "/desk/paris-pos"


def test_nothing_points_at_a_new_sales_invoice_form():
    for e in M.ENTRIES:
        u = M.url_of(e) or ""
        assert "sales-invoice/new" not in u and "new-sales-invoice" not in u, e["key"]
    for f in (APP / "public/js/paris_nav.js", APP / "paris_erp/page/paris_pos/paris_pos.js", APP / "menu.py", APP / "owner_home.py"):
        t = f.read_text(encoding="utf-8")
        assert "sales-invoice/new" not in t and "new-sales-invoice" not in t, f


def test_the_original_form_stays_for_those_who_have_it():
    fd = M.BY_KEY["full_desk"]
    assert fd["door"] == "settings" and fd["kind"] == "desk" and M.OWNER in fd["menu"] and "النظام الكامل" in fd["label"]
    assert M.BY_KEY["sales_invoices"]["target"] == "Sales Invoice" and M.OWNER in M.BY_KEY["sales_invoices"]["menu"]
    assert M.BY_KEY["invoices"]["target"] == "Sales Invoice" and M.ACCOUNTANT in M.BY_KEY["invoices"]["menu"]
    # nothing opened: the cashier screen's entry keeps its screens
    assert M.BY_KEY["pos"]["menu"] == frozenset((M.OWNER, M.MANAGER, M.CASHIER)) and M.BY_KEY["pos"]["staff"] == frozenset((M.CASHIER, M.MANAGER))


def test_the_owner_still_does_not_sell_from_his_own_account():
    src = (APP / "shift_open.py").read_text(encoding="utf-8") + (APP / "shift_open_logic.py").read_text(encoding="utf-8")
    assert "NOT_A_CASHIER" in src
