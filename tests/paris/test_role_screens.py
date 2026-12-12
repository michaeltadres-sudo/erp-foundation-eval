"""F36 (D-089) simple screens per role: pure tests of paris_erp.role_screens_logic (no Frappe)."""
import importlib.util
import pathlib

_P = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp/role_screens_logic.py"
_spec = importlib.util.spec_from_file_location("role_screens_logic", _P)
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)


def test_screen_of_each_role():
    assert L.workspace_of(["PARIS Cashier"]) == L.CASHIER
    assert L.workspace_of(["PARIS Branch Manager"]) == L.MANAGER
    assert L.workspace_of(["PARIS Stock Keeper"]) == L.KEEPER
    assert L.workspace_of(["Accounts User"]) == L.ACCOUNTANT
    assert L.workspace_of(["Accounts Manager"]) == L.ACCOUNTANT
    assert L.workspace_of(["PARIS Salesperson"]) == L.SALES


def test_owner_and_admins_keep_the_full_desk():
    assert L.workspace_of(["PARIS Cashier"], is_owner=True) == L.OWNER
    assert L.held(["PARIS Cashier"], is_owner=True) == ()
    assert L.workspace_of(["System Manager", "Accounts User"]) is None
    assert L.workspace_of(["Administrator"]) is None
    assert L.workspace_of(["Sales User", "All"]) is None          # no PARIS staff role: nothing changes
    assert L.workspace_of([]) is None


def test_owner_grant_of_full_desk():
    assert L.workspace_of(["Accounts User"], full_desk_granted=True) is None
    assert L.FULL_DESK_DEFAULT_ROLES == ()                       # nobody has it by default (D-097 default)


def test_manager_first_and_scopes_add_up():
    assert L.workspace_of(["PARIS Cashier", "PARIS Branch Manager"]) == L.MANAGER
    both = L.held(["PARIS Branch Manager", "Accounts User"])
    assert both == (L.MANAGER, L.ACCOUNTANT)
    assert L.doctype_allowed(both, "Journal Entry", "Accounts")   # the accountant part
    assert not L.doctype_allowed((L.MANAGER,), "Journal Entry", "Accounts")


def test_cashier_scope():
    c = L.CASHIER
    for dt, mod in (("Sales Invoice", "Accounts"), ("POS Opening Entry", "Accounts"), ("Customer", "Selling"), ("Item", "Stock"), ("Company", "Setup")):
        assert L.doctype_allowed(c, dt, mod), dt
    for dt, mod in (("Journal Entry", "Accounts"), ("Purchase Invoice", "Accounts"), ("Supplier", "Buying"), ("Stock Entry", "Stock"),
                    ("Project", "Projects"), ("Lead", "CRM"), ("Asset", "Assets"), ("Accounts Settings", "Accounts")):
        assert not L.doctype_allowed(c, dt, mod), dt


def test_non_business_and_child_doctypes_left_to_their_rules():
    assert L.doctype_allowed(L.CASHIER, "PARIS Cash Move", "PARIS ERP")
    assert L.doctype_allowed(L.CASHIER, "ToDo", "Desk")
    assert L.doctype_allowed(L.CASHIER, "Journal Entry Account", "Accounts", istable=True)
    assert L.doctype_allowed(None, "Journal Entry", "Accounts")          # full desk: unchanged


def test_keeper_and_accountant_modules():
    assert L.doctype_allowed(L.KEEPER, "Stock Entry", "Stock")
    assert L.doctype_allowed(L.KEEPER, "Bin", "Stock")
    assert not L.doctype_allowed(L.KEEPER, "Sales Invoice", "Accounts")
    assert not L.doctype_allowed(L.KEEPER, "Customer", "Selling")
    assert L.doctype_allowed(L.ACCOUNTANT, "Journal Entry", "Accounts")
    assert L.doctype_allowed(L.ACCOUNTANT, "Supplier", "Buying")
    assert not L.doctype_allowed(L.ACCOUNTANT, "Lead", "CRM")
    assert not L.doctype_allowed(L.ACCOUNTANT, "BOM", "Manufacturing")
    assert not L.doctype_allowed(L.SALES, "Sales Invoice", "Accounts")


def test_reports():
    assert L.report_allowed(L.ACCOUNTANT, "General Ledger", "Accounts", "GL Entry", "Accounts")
    assert not L.report_allowed(L.CASHIER, "General Ledger", "Accounts", "GL Entry", "Accounts")
    assert not L.report_allowed(L.MANAGER, "Stock Balance", "Stock", "Stock Ledger Entry", "Stock")
    assert L.report_allowed(L.KEEPER, "Stock Balance", "Stock", "Stock Ledger Entry", "Stock")
    # a PARIS report keeps its own rules, but its base doctype is checked all the same
    assert L.report_allowed(L.CASHIER, "PARIS Monthly Branch Expenses", "PARIS ERP", "PARIS Branch Expense", "PARIS ERP")
    assert not L.report_allowed(L.CASHIER, "PARIS X", "PARIS ERP", "Journal Entry", "Accounts")
    # the report's module in scope is not enough: its base doctype must be too
    assert not L.report_allowed(L.ACCOUNTANT, "Lead Details", "Accounts", "Lead", "CRM")
    assert L.report_allowed(None, "General Ledger", "Accounts", "GL Entry", "Accounts")


def test_pages():
    assert L.page_allowed(L.CASHIER, "paris-pos")
    assert L.page_allowed(L.CASHIER, "paris-home")
    assert not L.page_allowed(L.KEEPER, "paris-pos")
    assert not L.page_allowed(L.CASHIER, "paris-approvals")
    assert not L.page_allowed(L.CASHIER, "permission-manager")
    assert L.page_allowed(None, "permission-manager")


def test_desk_target():
    assert L.desk_target("/desk") == ("home", None)
    assert L.desk_target("/app/") == ("home", None)
    assert L.desk_target("/desk/journal-entry/new") == ("slug", "journal-entry")
    assert L.desk_target("/app/journal-entry/view/report") == ("slug", "journal-entry")
    assert L.desk_target("/desk/query-report/General%20Ledger") == ("report", "General Ledger")
    assert L.desk_target("/desktop") == (None, None)
    assert L.desk_target("/api/resource/Item") == (None, None)
    assert L.slug_names("journal-entry")[0] == "journal entry"


def test_buttons_feature_detection():
    every = L.buttons_for(L.MANAGER, lambda b: True)
    none = L.buttons_for(L.MANAGER, lambda b: False)
    assert none == []
    keys = [b["key"] for b in every]
    assert keys[0] == "pos" and "approvals" in keys and "invoices" not in keys
    only_pos = L.buttons_for(L.MANAGER, lambda b: b["target"] == "paris-pos")
    assert [b["key"] for b in only_pos] == ["pos"]
    assert L.buttons_for(None, lambda b: True) == []
    assert L.buttons_for(L.OWNER, lambda b: True) == []                  # the owner's desk is left unchanged here (F35 has his home)
    acc = {b["key"]: b for b in L.buttons_for(L.ACCOUNTANT, lambda b: True)}
    assert acc["ledger"]["route"] == "query-report/General Ledger"
    assert acc["journals"]["route"] == "journal-entry"
    assert L.buttons_for(L.SALES, lambda b: True)[0]["method"] == "paris_erp.sales_team.my_sales"


def test_every_button_stays_inside_its_role_scope():
    mod = {"Sales Invoice": "Accounts", "Payment Entry": "Accounts", "Journal Entry": "Accounts", "General Ledger": "Accounts",
           "Accounts Receivable": "Accounts"}
    ref = {"General Ledger": ("GL Entry", "Accounts"), "Accounts Receivable": ("Sales Invoice", "Accounts")}
    for b in L.BUTTONS:
        for ws in b["for"]:
            assert L.target_in_scope(ws, b, mod.get(b["target"], "PARIS ERP"), ref.get(b["target"])), (ws, b["key"])


def test_guide_for_every_simple_role_in_arabic():
    for ws in L.SIMPLE:
        assert len(L.GUIDE[ws]) >= 3
        assert all(any("؀" <= ch <= "ۿ" for ch in line) for line in L.GUIDE[ws])
        assert ws in L.TITLE
