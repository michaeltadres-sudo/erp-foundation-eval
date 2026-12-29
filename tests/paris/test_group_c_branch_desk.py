"""Group C, D-145 item 2: ONE BRANCH-MANAGER SCREEN (desk page paris-branch-desk, «شغل الفرع»).
What waits for the manager of HIS branches, in one place: returns waiting for his approval, cash moves (payouts / cash in) waiting for his
approval, the open and submitted stocktakes, and the transfers sent to his branch whose receipt is not confirmed. The screen only reads
(branch_desk.overview); every action is the document's own whitelisted method with its own rules (who decides, own branch, not one's own
request, the step-up): pos.decide_return_approval, pos.approve_cash_move, stock_transfer.confirm_receipt, and the stocktake's own page.
Runtime: tests/paris/branch_desk_runtime_attacks.py."""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
BD = (APP / "branch_desk.py").read_text(encoding="utf-8") if (APP / "branch_desk.py").exists() else ""
PAGE = APP / "paris_erp/page/paris_branch_desk"


def test_the_server_reads_only_and_scopes_to_his_branches():
    assert "@frappe.whitelist(methods=[\"GET\"])\ndef overview(" in BD
    for w in ("db.set_value", ".save(", ".submit(", ".insert(", "db.sql(\"update", "delete"):
        assert w not in BD, w
    assert "NOT_A_MANAGER" in BD and "manages_branch(" in BD
    for dt in ("PARIS Return Approval", "PARIS Cash Move", "Stock Entry"):
        assert dt in BD, dt
    assert "list_stocktakes(" in BD                     # the stocktake's own scoped list


def test_the_page_uses_the_documents_own_methods():
    js = (PAGE / "paris_branch_desk.js").read_text(encoding="utf-8")
    for m in ("paris_erp.branch_desk.overview", "paris_erp.api.pos.decide_return_approval", "paris_erp.api.pos.approve_cash_move",
              "paris_erp.stock_transfer.confirm_receipt", "/stocktake"):
        assert m in js, m
    assert "frappe.utils.escape_html" in js                              # every value drawn is escaped
    meta = json.loads((PAGE / "paris_branch_desk.json").read_text(encoding="utf-8"))
    roles = {r["role"] for r in meta.get("roles", [])}
    assert meta["name"] == "paris-branch-desk" and "PARIS Branch Manager" in roles and "PARIS Cashier" not in roles


def test_the_manager_screen_opens_it_and_the_menu_offers_it():
    import importlib.util
    spec = importlib.util.spec_from_file_location("rsl", APP / "role_screens_logic.py")
    L = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(L)
    assert "paris-branch-desk" in L.SCOPE[L.MANAGER]["pages"]
    assert all("paris-branch-desk" not in L.SCOPE[w]["pages"] for w in (L.CASHIER, L.KEEPER, L.ACCOUNTANT, L.SALES))
    menu = (APP / "menu_logic.py").read_text(encoding="utf-8")
    i = menu.index('"paris-branch-desk"')
    line = menu[menu.rfind("\n", 0, i):menu.find("\n", i)]
    assert "(O, M)" in line and "(M,)" in line


def test_review_fixes_transfers_and_stocktakes():
    """Review 29 Dec (group C, findings 4, 10): only transfers still waiting for the branch (status Pending) are listed (an empty status is an
    old or inside-one-branch move and would never leave the screen); open stocktakes are asked for per open status, not filtered out of
    the newest hundred."""
    assert "se.paris_receipt_status = 'Pending'" in BD and "not in ('Received'" not in BD
    assert "for status in OPEN_STOCKTAKES" in BD and "list_stocktakes(status=status)" in BD


def test_no_sql_alias_is_a_reserved_word():
    """paris-features 52551692542: `count(*) as lines` is refused by MariaDB (LINES is a reserved word): the screen fell with a SQL error."""
    import re
    for alias in re.findall(r"\bas\s+(\w+)", BD):
        assert alias.lower() not in {"lines", "rows", "key", "keys", "range", "rank", "status_", "order", "group", "select", "table", "index"}, alias
