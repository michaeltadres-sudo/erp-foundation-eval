"""STAFF SCREENS (24 Dec, owner-lab run 51607591442 on c4f8bb3): the phone-size browser test found links on the staff screens that lead to a
page or a call the person's role is refused. The coordinator's decision: "Where a page is closed to a role, hide the link for now and list for
me which roles would need which page." Pure tests (no Frappe) of what is hidden and of what is fixed; the server's refusals are not touched:
role_screens_logic.SCOPE, the DocPerms and every PARIS rule stay exactly as they are (the table for the owner: docs/reviews/STAFF_SCREENS_24dec.md).

Where the links come from (Frappe 16.60.2 desk, read from its sources):
- the desk's own sidebar: bootinfo.module_sidebars, built by Frappe from each module (the PARIS ERP module's pages, doctypes and reports;
  ERPNext's Accounts / Stock / Selling ... sidebars with a Workspace "Home", a Dashboard, reports and the /banking URL);
- the desk's phone tab bar (frappe.ui.MobileNav): Home (/desk), Search (/desk/search), Notifications (/desk/notifications), Profile
  (/desk/profile); on a simple screen the pages desktop, search, notifications and profile are outside the screen ([ROLE_SCOPE]);
- the ERPNext Stock workspace's number cards and dashboard chart, refused to a blind-count user ([BLIND_COUNT])."""
import ast
import importlib.util
import json
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, APP / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


L = _load("role_screens_logic")
M = _load("menu_logic")
A = _load("approvals_logic")

FRAPPE_PAGES = ("backups", "dashboard-view", "desktop", "notifications", "permission-manager", "print", "profile", "search", "setup-wizard",
                "workspace-restore", "point-of-sale", "sales-funnel", "stock-balance", "warehouse-capacity-summary")


def _app_pages():
    return sorted(json.loads(j.read_text(encoding="utf-8"))["name"] for j in (APP / "paris_erp" / "page").glob("*/*.json"))


ALL_PAGES = tuple(sorted(set(_app_pages()) | set(FRAPPE_PAGES)))


def link(kind, target, label=None, child=0):
    if kind == "URL":
        return {"type": "Link", "link_type": "URL", "link_to": None, "url": target, "label": label or target, "child": child}
    return {"type": "Link", "link_type": kind, "link_to": target, "label": label or target, "child": child}


def section(label):
    return {"type": "Section Break", "link_type": "DocType", "link_to": None, "label": label}


# ERPNext 16.60.0's own Accounts sidebar (erpnext/accounts/sidebar/accounts/accounts.json), in its order
ACCOUNTS_SIDEBAR = [
    link("Workspace", "Accounting", "Home"), link("Dashboard", "Accounts", "Dashboard"), link("DocType", "Account", "Chart of Accounts"),
    link("DocType", "Sales Invoice"), link("DocType", "Purchase Invoice"), link("DocType", "Payment Entry"), link("DocType", "Journal Entry"),
    section("Reports"),
    *[link("Report", r, child=1) for r in ("General Ledger", "Trial Balance", "Trial Balance for Party", "Profit and Loss Statement", "Balance Sheet",
                                           "Cash Flow", "Consolidated Financial Statement", "Profitability Analysis", "Accounts Receivable",
                                           "Accounts Payable")],
    section("Banking"), link("URL", "/banking", "Banking", child=1), link("DocType", "Bank Account", child=1), link("DocType", "Bank Clearance", child=1),
    section("Budgeting"), link("DocType", "Budget", child=1), link("Report", "Budget Variance Report", child=1),
]
# the PARIS ERP module's sidebar as Frappe computes it (every page, some doctypes and reports of the module)
PARIS_SIDEBAR = ([link("Page", p) for p in _app_pages()] + [link("DocType", d) for d in ("PARIS Cash Move", "PARIS Gift Card", "PARIS Attendance",
                                                                                            "PARIS Cash Handover", "PARIS Transfer Suggestion")]
                 + [section("Reports")] + [link("Report", r, child=1) for r in ("PARIS Monthly Branch Expenses", "PARIS Supplier Claim",
                                                                              "PARIS Season Sell-Through")])
MODULE = {"Account": "Accounts", "Sales Invoice": "Accounts", "Purchase Invoice": "Accounts", "Payment Entry": "Accounts", "Journal Entry": "Accounts",
          "Bank Account": "Accounts", "Bank Clearance": "Accounts", "Budget": "Accounts"}


def _keep(wss, figures=False, page_ok=lambda p: True, report_ok=lambda r: True, doctype_ok=None):
    dok = doctype_ok or (lambda d: L.doctype_allowed(wss, d, MODULE.get(d, "PARIS ERP")))

    def allowed(item):
        kind, target = L.link_of(item)
        return L.sidebar_link_allowed(wss, kind, target, doctype_ok=dok, page_ok=page_ok, report_ok=report_ok, figures_closed=figures)
    return allowed


def _kept(items, allowed):
    return [(i.get("link_type"), i.get("link_to") or i.get("url")) for i in L.filter_sidebar(items, allowed) if i.get("type") == "Link"]


# ------------------------------------------------------------------------------------------------------------- the server's refusals stay
def test_the_scope_is_not_widened():
    """Hiding is the whole change: no page, module, report module or doctype was added to any screen's scope (but the owner's D-143 pages)."""
    # D-072 (29 Dec 2026): the owner opened these pages (D-143, 25 Dec): branch manager daily report, damaged, month close, ranking card,
    # attendance; accountant damaged, month close, attendance; cashier and salesperson attendance. Still pinned exactly.
    assert {w: L.SCOPE[w]["pages"] for w in L.SIMPLE} == {
        L.CASHIER: frozenset({"paris-pos", "paris-attendance"}),
        L.MANAGER: frozenset({"paris-pos", "paris-approvals", "paris-cash-handover", "paris-daily-report", "paris-damaged", "paris-month-close",
                              "paris-branch-rank", "paris-attendance",
                              "paris-branch-desk", "paris-goods-receiving"}),      # D-072 (29 Dec): D-145 items 2 and 3 (their server scope: branch_desk and goods_receiving runtime tests)
        L.KEEPER: frozenset({"paris-goods-receiving"}), L.ACCOUNTANT: frozenset({"paris-cash-handover", "paris-damaged", "paris-month-close", "paris-attendance"}),
        L.SALES: frozenset({"paris-attendance"})}
    assert L.ALWAYS_PAGES == frozenset({"paris-home", "print"})
    assert {w: L.SCOPE[w]["modules"] for w in L.SIMPLE} == {L.CASHIER: frozenset(), L.MANAGER: frozenset(), L.KEEPER: frozenset({"Stock"}),
                                                            L.ACCOUNTANT: frozenset({"Accounts"}), L.SALES: frozenset()}
    assert L.SCOPE[L.ACCOUNTANT]["report_modules"] == frozenset({"Accounts", "Selling", "Buying", "Stock"})
    assert L.SCOPE[L.KEEPER]["report_modules"] == frozenset({"Stock"})
    for w in (L.CASHIER, L.MANAGER, L.SALES):
        assert L.SCOPE[w]["report_modules"] == frozenset() and L.SCOPE[w]["reports"] == frozenset()
    # the Stock User of the lab has no PARIS screen: he keeps the full desk (a stock role is the owner's decision, D-075)
    assert "Stock User" not in L.ROLE_OF and L.held(["Stock User"]) == ()


# ------------------------------------------------------------------------------------------------------------- the desk's own sidebar
@pytest.mark.parametrize("ws", L.SIMPLE)
def test_no_sidebar_link_to_a_page_the_screen_closes(ws):
    kept = _kept(PARIS_SIDEBAR, _keep((ws,)))
    pages = {t for k, t in kept if k == "Page"}
    assert all(L.page_allowed(ws, p) for p in pages), pages
    assert pages == {p for p in _app_pages() if L.page_allowed(ws, p)}


def test_the_manager_sees_his_pages_and_not_the_others():
    pages = {t for k, t in _kept(PARIS_SIDEBAR, _keep((L.MANAGER,))) if k == "Page"}
    # D-072 (29 Dec 2026): the owner opened these pages (D-143, 25 Dec): branch manager daily report, damaged, month close, ranking card,
    # attendance; accountant damaged, month close, attendance; cashier and salesperson attendance. The rest is unchanged.
    assert {"paris-pos", "paris-cash-handover", "paris-home", "paris-damaged", "paris-month-close", "paris-daily-report", "paris-branch-rank",
            "paris-attendance"} <= pages
    for p in ("paris-campaigns", "paris-morning-summary"):
        assert p not in pages, p
    # the approvals page is in his scope, but its own gate (the inbox) decides: not shown when it would refuse him
    gated = {t for k, t in _kept(PARIS_SIDEBAR, _keep((L.MANAGER,), page_ok=lambda p: p != "paris-approvals")) if k == "Page"}
    assert "paris-approvals" not in gated and "paris-pos" in gated
    # the PARIS doctypes stay (their lists opened clean in the run): the doctype PARIS Attendance is not the page paris-attendance
    docs = {t for k, t in _kept(PARIS_SIDEBAR, _keep((L.MANAGER,))) if k == "DocType"}
    assert {"PARIS Cash Move", "PARIS Gift Card", "PARIS Attendance"} <= docs


@pytest.mark.parametrize("ws", L.SIMPLE)
def test_no_workspace_dashboard_or_closed_url_on_a_simple_screen(ws):
    kept = _kept(ACCOUNTS_SIDEBAR + PARIS_SIDEBAR, _keep((ws,)))
    kinds = {k for k, _t in kept}
    assert not kinds & {"Workspace", "Dashboard"}, kept
    assert ("URL", "/banking") not in kept


def test_reports_on_a_simple_screen_are_only_those_its_menu_lists():
    acc = {t for k, t in _kept(ACCOUNTS_SIDEBAR + PARIS_SIDEBAR, _keep((L.ACCOUNTANT,))) if k == "Report"}
    assert {"General Ledger", "Trial Balance", "Accounts Receivable", "PARIS Monthly Branch Expenses", "PARIS Supplier Claim",
            "PARIS Season Sell-Through"} <= acc
    # refused by his screen's filters (Accounting Dimension, Party Type; commit 4cdd288) or never proven on his screen: not drawn
    for r in ("Profit and Loss Statement", "Balance Sheet", "Accounts Payable", "Trial Balance for Party", "Cash Flow", "Consolidated Financial Statement",
              "Profitability Analysis", "Budget Variance Report"):
        assert r not in acc, r
    man = {t for k, t in _kept(ACCOUNTS_SIDEBAR + PARIS_SIDEBAR, _keep((L.MANAGER,))) if k == "Report"}
    assert man == {"PARIS Monthly Branch Expenses"}
    assert not {t for k, t in _kept(ACCOUNTS_SIDEBAR + PARIS_SIDEBAR, _keep((L.CASHIER,))) if k == "Report"}
    # a report the menu lists is still dropped when the screen's scope refuses it
    assert "General Ledger" not in {t for k, t in _kept(ACCOUNTS_SIDEBAR, _keep((L.ACCOUNTANT,), report_ok=lambda r: r != "General Ledger"))}
    assert L.staff_reports((L.MANAGER,)) == frozenset({"PARIS Monthly Branch Expenses"})
    assert {"Profit and Loss Statement", "Balance Sheet", "Accounts Payable"}.isdisjoint(L.staff_reports((L.ACCOUNTANT,)))
    assert L.staff_reports(()) == frozenset()


def test_a_doctype_link_follows_the_screen_scope():
    acc = {t for k, t in _kept(ACCOUNTS_SIDEBAR, _keep((L.ACCOUNTANT,))) if k == "DocType"}
    assert {"Account", "Sales Invoice", "Journal Entry", "Bank Account"} <= acc
    cash = {t for k, t in _kept(ACCOUNTS_SIDEBAR, _keep((L.CASHIER,))) if k == "DocType"}
    assert "Sales Invoice" in cash and "Journal Entry" not in cash and "Account" in cash      # Account is a common master (COMMON_DOCTYPES)


def test_sections_with_nothing_left_are_dropped_and_the_order_kept():
    out = L.filter_sidebar(ACCOUNTS_SIDEBAR, _keep((L.MANAGER,)))
    labels = [i["label"] for i in out]
    assert "Reports" not in labels and "Banking" not in labels and "Budgeting" not in labels
    acc = [i["label"] for i in L.filter_sidebar(ACCOUNTS_SIDEBAR, _keep((L.ACCOUNTANT,)))]
    assert acc.index("Reports") < acc.index("General Ledger") < acc.index("Banking") < acc.index("Bank Account")
    assert L.filter_sidebar([], lambda i: True) == []
    assert L.filter_sidebar([section("A"), {"type": "Spacer"}], lambda i: True) == [{"type": "Spacer"}]
    items = [dict(i) for i in ACCOUNTS_SIDEBAR]
    L.filter_sidebar(items, lambda i: False)
    assert items == ACCOUNTS_SIDEBAR                     # the boot's own list is not changed in place


def test_the_full_desk_keeps_its_sidebar_but_closed_dashboards():
    everything = _kept(ACCOUNTS_SIDEBAR + PARIS_SIDEBAR, _keep(()))
    assert len(everything) == sum(1 for i in ACCOUNTS_SIDEBAR + PARIS_SIDEBAR if i["type"] == "Link")
    blind = _kept(ACCOUNTS_SIDEBAR, _keep((), figures=True))
    assert ("Dashboard", "Accounts") not in blind and ("Workspace", "Accounting") in blind and ("URL", "/banking") in blind


def test_link_of_and_closed_urls():
    assert L.link_of(link("Page", "paris-pos")) == ("page", "paris-pos")
    assert L.link_of(link("URL", "/banking")) == ("url", "/banking")
    assert L.link_of(section("Reports")) == (None, None)
    assert L.link_of({"type": "Spacer"}) == (None, None)
    assert L.link_of({"type": "Link", "link_type": "Help", "url": "https://docs.example.test"})[0] == "other"
    for u in ("/banking", "/banking/", "/banking/rules", "https://shop.test/banking"):
        assert L.closed_url(u), u
    for u in ("/bankingx", "/desk/bank-account", "", None, "/desk/banking-x"):
        assert not L.closed_url(u), u


# ------------------------------------------------------------------------------------------------------------- the rest of the desk (JS sweep)
def test_hide_rules_for_the_desk_links_outside_the_sidebar():
    closed = [p for p in ALL_PAGES if not L.page_allowed((L.MANAGER,), p)]
    r = L.hide_rules((L.MANAGER,), closed, ["Accounting", "Stock", "Home"], {"paris-attendance", "sales-invoice", "stock"})
    # D-072 (29 Dec 2026): the owner opened these pages (D-143, 25 Dec): branch manager daily report, damaged, month close, ranking card,
    # attendance; accountant damaged, month close, attendance; cashier and salesperson attendance. The rest is unchanged.
    for p in ("desktop", "search", "notifications", "profile", "dashboard-view", "paris-campaigns", "paris-morning-summary"):
        assert p in r["pages"], p
    assert not {"paris-damaged", "paris-month-close", "paris-daily-report", "paris-branch-rank"} & set(r["pages"])
    assert "paris-attendance" not in r["pages"]          # the doctype list of the same slug opens (the person reads PARIS Attendance)
    assert not {"paris-pos", "paris-cash-handover", "paris-home", "print"} & set(r["pages"])
    assert r["workspaces"] == ["accounting", "home"]     # "stock" is also a list he reads: never hidden by its slug
    assert r["reports"] == ["PARIS Monthly Branch Expenses"] and r["urls"] == ["/banking"]
    assert L.hide_rules((), [], [], set(), figures_closed=True) == {"pages": ["dashboard-view"], "workspaces": [], "reports": None, "urls": []}
    assert L.hide_rules((), [], [], set()) is None       # the owner's and a full desk's links are left as they are
    assert L.slug("Stock Entry") == "stock-entry" and L.slug("PARIS Cash Handover") == "paris-cash-handover"


def test_boot_screen_home_and_desk_settings():
    b = L.boot_screen(True)
    assert b["home_page"] == "paris-home"                # /desk opens his own home, not the closed apps page "desktop"
    assert b["desk_settings"] == {"search_bar": 0, "notifications": 0}      # the closed search and notifications pages: no tab, no bar
    assert L.boot_screen(False) == {}


def test_number_cards_and_charts_are_left_out_for_a_person_they_are_refused_to():
    page = {"charts": {"items": [{"chart_name": "Warehouse wise Stock Value"}]}, "number_cards": {"items": [{"label": "Total Active Items"}]},
            "shortcuts": {"items": [{"label": "Item"}]}, "cards": {"items": [{"label": "Items"}]}, "quick_lists": {"items": []}}
    out = L.strip_figures(page)
    assert out["charts"]["items"] == [] and out["number_cards"]["items"] == []
    assert out["shortcuts"] == page["shortcuts"] and out["cards"] == page["cards"]
    assert page["charts"]["items"] and page["number_cards"]["items"]          # the original is not changed
    assert L.strip_figures({}) == {} and L.strip_figures(None) is None and L.strip_figures([1]) == [1]


def test_registry_actions_of_a_link():
    assert L.registry_action("page", "paris-approvals") == ("APR-VIEW", ())
    assert L.registry_action("doctype", "PARIS Transfer Suggestion") == ("TRS-VIEW", ())
    assert L.registry_action("page", "paris-pos") is None
    assert L.registry_action("doctype", "Nope") is None


def test_the_approvals_inbox_gate_without_a_refusal():
    """The page paris-approvals calls the OWNER inbox (approvals.inbox); its fixed rules refuse a till account (a manager who is also a
    cashier, as in the lab) whatever the owner grants. The link is hidden for such a person; the inbox itself is unchanged."""
    assert A.inbox_closed_by_rule(is_owner=True, roles={"PARIS Cashier"}, owner_only_figures=False) is None
    assert A.inbox_closed_by_rule(False, {"PARIS Branch Manager", "PARIS Cashier"}, False) == "cashier"
    assert A.inbox_closed_by_rule(False, {"PARIS Branch Manager"}, False) is None      # then the owner's rule APR-VIEW decides, as before
    assert A.inbox_closed_by_rule(False, {"System Manager"}, True) == "D-036"
    assert A.inbox_closed_by_rule(False, set(), False, guest=True) == "guest"
    src = (APP / "approvals.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "may_open")
    body = ast.get_source_segment(src, fn)
    assert "inbox_closed_by_rule" in body and "PR.decide" in body and "audit_log" not in body and "_refuse" not in body


# ------------------------------------------------------------------------------------------------------------- the Frappe side, read statically
def _fn(path, name):
    src = (APP / path).read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(src, fn)


def test_role_screens_wires_the_hiding_into_the_boot_and_the_workspace():
    boot = _fn("role_screens.py", "boot_session")
    for word in ("_filter_sidebars", "hide_rules", "boot_screen", "has_screen", "_figures_closed"):
        assert word in boot, word
    dp = _fn("role_screens.py", "desktop_page")
    assert "_guarded_original" in dp and "strip_figures" in dp and "_figures_closed" in dp
    hooks = (APP / "hooks.py").read_text(encoding="utf-8")
    assert 'override_whitelisted_methods["frappe.desk.desktop.get_desktop_page"] = "paris_erp.role_screens.desktop_page"' in hooks
    usable = _fn("role_screens.py", "_usable")
    assert "PAGE_GATES" in usable                        # the menu and the staff buttons ask the same page gate as the desk's sidebar
    rs = (APP / "role_screens.py").read_text(encoding="utf-8")
    assert '"paris-approvals": "paris_erp.approvals.may_open"' in rs


def test_the_stock_keeper_without_a_screen_gets_a_clear_line_not_an_error():
    js = (APP / "paris_erp/page/paris_home/paris_home.js").read_text(encoding="utf-8")
    i_check = js.index("has_screen === false")
    i_call = js.index('method: "paris_erp.role_screens.my_workspace"')
    load = js[js.index("function load()"):]
    assert load.index("has_screen === false") < load.index("my_workspace")       # no call that would be refused (403) for him
    assert i_check and i_call
    m = re.search(r"NO_SCREEN = \"([^\"]+)\"", js)
    assert m and re.search(r"[\u0600-\u06FF]", m.group(1))
    e2e = (ROOT / "tests/paris/pages_phone_e2e.py").read_text(encoding="utf-8")
    texts = ast.literal_eval(re.search(r"ERROR_TEXTS = (\(.*?\))\n", e2e).group(1))
    assert not any(t in m.group(1) for t in texts)        # the line itself is no error text of the phone test


# ------------------------------------------------------------------------------------------------------------- the JS sweep (node)
NODE = shutil.which("node")


def _closed(href, rules, origin="https://shop.test"):
    js = (APP / "public/js/paris_role_screens.js").as_posix()
    prog = (f"const S=require({json.dumps(js)});process.stdout.write(JSON.stringify(S.closedPath({json.dumps(href)},{json.dumps(rules)},"
            f"{json.dumps(origin)})));")
    return json.loads(subprocess.run([NODE, "-e", prog], capture_output=True, text=True, timeout=30, check=True).stdout)


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_desk_links_the_screen_closes_are_recognised():
    closed = [p for p in ALL_PAGES if not L.page_allowed((L.MANAGER,), p)]
    rules = L.hide_rules((L.MANAGER,), closed, ["Accounting", "Stock", "Selling"], {"paris-attendance", "sales-invoice"})
    # D-072 (29 Dec 2026): the owner opened these pages (D-143, 25 Dec): branch manager daily report, damaged, month close, ranking card,
    # attendance; accountant damaged, month close, attendance; cashier and salesperson attendance. The rest is unchanged.
    for h in ("/desk/search", "/desk/notifications", "/desk/profile", "/desk/paris-erp/paris-campaigns", "/desk/paris-erp/paris-morning-summary",
              "/desk/accounts/dashboard-view/Accounts", "/desk/accounts/accounting", "/desk/stock", "/app/selling", "/banking", "/banking/x",
              "https://shop.test/desk/profile", "/desk/query-report/Profit%20and%20Loss%20Statement", "/desk/accounts/query-report/Balance%20Sheet"):
        assert _closed(h, rules) is True, h
    for h in ("/desk", "/desk/paris-home", "/desk/paris-pos", "/desk/paris-erp/paris-cash-handover", "/desk/paris-erp/paris-attendance",
              "/desk/paris-erp/paris-damaged", "/desk/paris-erp/paris-month-close", "/desk/paris-erp/paris-daily-report", "/desk/paris-erp/paris-branch-rank",
              "/desk/paris-erp/paris-cash-move", "/desk/sales-invoice", "/desk/sales-invoice/SINV-0001", "/desk/stock/item",
              "/desk/query-report/PARIS%20Monthly%20Branch%20Expenses", "/paris-menu?door=stock", "/stocktake", "https://other.test/desk/profile",
              "#", "javascript:void(0)", "/bankingx"):
        assert _closed(h, rules) is False, h
    assert _closed("/desk/profile", None) is False
    full = L.hide_rules((), [], [], set(), figures_closed=True)
    assert _closed("/desk/stock/dashboard-view/Stock", full) is True
    assert _closed("/desk/stock", full) is False and _closed("/desk/query-report/Stock%20Ageing", full) is False


def test_the_sweep_never_touches_the_menu_bar_and_runs_where_the_rules_are():
    js = (APP / "public/js/paris_role_screens.js").read_text(encoding="utf-8")
    assert 'closest("#paris-nav")' in js                  # the bar's links come from my_menu, already checked by the server
    assert "MutationObserver" in js and "frappe-mobile-nav-item" in js
    assert "ws.hide" in js


# ------------------------------------------------------------------------------------------------------------- the shells (Frappe "Build")
@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_shell_the_server_refuses_closes_every_address_under_it():
    """owner-lab run 51614605945: the cashier's desk drew /desk/build/<doctype> links; the route guard refuses a desk address by its FIRST
    segment (role_screens._slug_rule: "build" is Frappe's Build workspace), so every address under that shell is refused to him."""
    closed = [p for p in ALL_PAGES if not L.page_allowed((L.CASHIER,), p)]
    rules = dict(L.hide_rules((L.CASHIER,), closed, ["Build", "Stock"], {"sales-invoice", "todo"}), heads=["build"])
    for h in ("/desk/build", "/desk/build/todo", "/desk/Build/event", "/app/build/tag", "/desk/build/notification-settings"):
        assert _closed(h, rules) is True, h
    for h in ("/desk", "/desk/paris-pos", "/desk/paris-erp/paris-cash-move", "/desk/sales-invoice", "/desk/todo", "/desk/accounts/sales-invoice",
              "/desk/buildings"):
        assert _closed(h, rules) is False, h
    # without a head the first segment is not judged on its own (the server's own answer decides which shells are heads)
    assert _closed("/desk/stock/item", dict(rules, heads=[])) is False


def test_closed_shells_lose_every_row_and_are_judged_by_the_route_guard_itself():
    fs = _fn("role_screens.py", "_filter_sidebars")
    assert "_slug_closed" in fs and "heads" in fs and 'entry["items"] = []' in fs
    sc = _fn("role_screens.py", "_slug_closed")
    assert "_slug_rule(h, user, slug)" in sc                       # the very function that refuses the address, not a copy of it
    assert "message_log" in sc and "finally" in sc                 # the refusal's message does not reach the person's boot
    assert "except frappe.PermissionError" in sc and "except Exception" not in sc
    boot = _fn("role_screens.py", "boot_session")
    assert 'rules["heads"]' in boot
    rule = _fn("role_screens.py", "_slug_rule")
    assert rule.count("_refuse(") == 3                            # the route guard itself is unchanged: doctype, page, workspace


def test_the_desk_settings_are_set_after_frappe_sets_them():
    """Frappe 16.60.2 (frappe/boot.py) sets bootinfo.desk_settings AFTER the boot_session hooks: the search / notifications tabs are turned
    off in extend_bootinfo (frappe/sessions.py runs it on every boot, cached or not)."""
    hooks = (APP / "hooks.py").read_text(encoding="utf-8")
    assert 'extend_bootinfo = ["paris_erp.role_screens.extend_bootinfo"]' in hooks
    ext = _fn("role_screens.py", "extend_bootinfo")
    assert "boot_screen" in ext and "desk_settings" in ext and "held(" in ext
    assert "desk_settings" not in _fn("role_screens.py", "boot_session")     # set there it was overwritten by Frappe


# ------------------------------------------------------------------------------------------------------------- the script reaches the desk
def test_the_screens_script_is_served_by_the_app_not_from_assets():
    """owner-lab run 51639697563: the lab (and the trial copy) add the app with scripts/app_runtime.sh, which runs no `bench build`, so
    /assets/paris_erp/... is not there and paris_role_screens.js never ran (the /desk/profile tab stayed). It is served like /paris-nav.js:
    read from the app by a page renderer, public (it carries no data: the rules it applies come from the person's own boot)."""
    hooks = (APP / "hooks.py").read_text(encoding="utf-8")
    assert 'app_include_js.append("/paris-role-screens.js")' in hooks
    assert "/assets/paris_erp/js/paris_role_screens.js" not in hooks
    assert 'page_renderer.append("paris_erp.role_screens.ScriptPage")' in hooks
    rs = (APP / "role_screens.py").read_text(encoding="utf-8")
    assert 'SCRIPT_PATH = "paris-role-screens.js"' in rs and 'mimetype="application/javascript"' in rs
    cls = next(n for n in ast.parse(rs).body if isinstance(n, ast.ClassDef) and n.name == "ScriptPage")
    body = ast.get_source_segment(rs, cls)
    assert "can_render" in body and "self.path == SCRIPT_PATH" in body and "public/js/paris_role_screens.js".split("/")[-1] in rs
    assert "frappe.db" not in body and "session" not in body          # the same bytes for everybody: no data in it


def test_the_search_bar_hiding_leaves_the_form_fields_alone():
    """Frappe draws every Link field of a form inside .awesomplete; hiding .awesomplete everywhere would take those fields off a simple screen's
    forms (the manager's cash move, the cashier's invoice) once the script runs. Only the navbar's search is hidden (F36: the search bar)."""
    js = (APP / "public/js/paris_role_screens.js").read_text(encoding="utf-8")
    css = re.search(r'const css = (".*?");', js, re.S).group(1)
    assert "body.paris-simple .navbar .awesomplete" in css
    assert not re.search(r"body\.paris-simple \.awesomplete", css)
    for sel in (".desk-sidebar", ".layout-side-section", ".sidebar-toggle-btn", ".navbar .search-bar", ".navbar .dropdown-help", ".body-sidebar-container"):
        assert "body.paris-simple " + sel in css, sel                   # the rest of F36's hiding is kept as it was


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_node_export_never_stops_the_script_in_a_browser():
    """The unit test's export must not end the script in a page that happens to define a global `module`."""
    js = (APP / "public/js/paris_role_screens.js").read_text(encoding="utf-8")
    assert 'typeof window === "undefined"' in js
    prog = ("global.window={};global.document={};global.module={exports:{}};let ran=false;global.$=function(){return {on:function(){ran=true;}}};"
            f"require({json.dumps((APP / 'public/js/paris_role_screens.js').as_posix())});process.stdout.write(String(ran));")
    # under node (no browser window object at load time) the file only exports; with a window it registers its desk handlers
    out = subprocess.run([NODE, "-e", prog], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert out.stdout == "true", out.stdout                          # with a window (a page), a global `module` did not end the script


# ------------------------------------------------------------------------------------------------- review of 862faf9 (MENU_STAFF_24dec.md)
import sys  # noqa: E402
import types  # noqa: E402


def _stub_frappe(monkeypatch, tables, user="cashier@lab.test"):
    """A stand-in for frappe, enough to run role_screens._hide_rules and the PARIS Permission Rule's hooks without a site. Its get_all applies
    filters / or_filters as Frappe does (a permission-free read: every row of the table that matches)."""
    calls = {"hdel": [], "get_all": []}
    fake = types.ModuleType("frappe")
    fake._ = lambda s, *a, **k: s
    fake.flags = types.SimpleNamespace(in_install=False, in_migrate=False, in_patch=False, in_uninstall=False, in_test=True)
    fake.local = types.SimpleNamespace()
    fake.session = types.SimpleNamespace(user=user)
    fake.PermissionError = type("PermissionError", (Exception,), {})
    fake.ValidationError = type("ValidationError", (Exception,), {})

    def match(row, cond):
        if isinstance(cond, dict):
            return all(row.get(k) == v for k, v in cond.items())
        field, op, value = (cond[0], "=", cond[1]) if len(cond) == 2 else cond[-3:]
        assert op == "=", op
        return row.get(field) == value

    def get_all(doctype, filters=None, or_filters=None, pluck=None, fields=None, **kw):
        calls["get_all"].append((doctype, filters, or_filters))
        rows = [r for r in tables.get(doctype, []) if match(r, filters or {})]
        if or_filters:
            ors = list(or_filters.items()) if isinstance(or_filters, dict) else or_filters
            rows = [r for r in rows if any(match(r, ({c[0]: c[1]} if isinstance(c, tuple) else c)) for c in ors)]
        return [r[pluck] for r in rows] if pluck else rows

    fake.get_all = get_all
    fake.whitelist = lambda *a, **k: (a[0] if a and callable(a[0]) and not k else (lambda f: f))
    fake.read_only = lambda *a, **k: (lambda f: f)
    fake.only_for = lambda *a, **k: None
    fake.cache = types.SimpleNamespace(hdel=lambda key, field: calls["hdel"].append((key, field)))
    fake.log_error = lambda *a, **k: None
    fake.get_traceback = lambda: ""
    fake.throw = lambda msg, exc=None, **k: (_ for _ in ()).throw((exc or Exception)(msg))
    model = types.ModuleType("frappe.model")
    document = types.ModuleType("frappe.model.document")
    document.Document = type("Document", (), {})
    utils = types.ModuleType("frappe.utils")
    utils.now_datetime = lambda: "2026-12-24 12:00:00"
    utils.getdate = lambda x: x
    wz = types.ModuleType("werkzeug")
    wzw = types.ModuleType("werkzeug.wrappers")
    wzw.Response = object
    pkg = types.ModuleType("paris_erp")
    pkg.__path__ = [str(APP)]
    for name, mod in (("frappe", fake), ("frappe.model", model), ("frappe.model.document", document), ("frappe.utils", utils),
                      ("werkzeug", wz), ("werkzeug.wrappers", wzw), ("paris_erp", pkg)):
        monkeypatch.setitem(sys.modules, name, mod)
    for name in ("paris_erp.role_screens_logic", "paris_erp.role_screens"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    return fake, calls


def _load_as(monkeypatch, name, path):
    spec = importlib.util.spec_from_file_location(name, APP / path)
    m = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, m)
    spec.loader.exec_module(m)
    return m


def test_another_persons_private_workspace_never_reaches_a_simple_screens_boot(monkeypatch):
    """Review M1: Frappe 16.60.2 names a private workspace "{title}-{for_user}" (the owner's login email in it); the boot of a simple screen
    lists only the workspaces the person could be shown (the public ones and his own), never another person's private one."""
    tables = {"Page": [], "Workspace": [
        {"name": "Stock", "public": 1, "for_user": None},
        {"name": "Accounting", "public": 1, "for_user": None},
        {"name": "My Workspace-owner@lab.test", "public": 0, "for_user": "owner@lab.test"},
        {"name": "Notes-manager@lab.test", "public": 0, "for_user": "manager@lab.test"},
        {"name": "Mine-cashier@lab.test", "public": 0, "for_user": "cashier@lab.test"}]}
    _stub_frappe(monkeypatch, tables)
    rs = _load_as(monkeypatch, "paris_erp.role_screens", "role_screens.py")
    rules = rs._hide_rules({"user": {"can_read": []}}, "cashier@lab.test", (L.CASHIER,), False)
    spaces = rules["workspaces"]
    assert not [w for w in spaces if "owner@" in w or "manager@" in w], spaces       # no other person's login reaches his browser
    assert "stock" in spaces and "accounting" in spaces                              # the public ones are still hidden from him
    assert "mine-cashier@lab.test" in spaces                                         # and his own private one too (as before)
    src = _fn("role_screens.py", "_hide_rules")
    assert '"public"' in src and '"for_user"' in src


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_a_document_named_like_a_page_keeps_its_link():
    """Review L3: a page is matched only where the desk puts one: the first segment (/desk/<page>) or the one after a shell
    (/desk/<shell>/<page>); a shell is a first segment that is not a list the person reads. A document named like a page keeps its link."""
    closed = [p for p in ALL_PAGES if not L.page_allowed((L.MANAGER,), p)]
    rules = dict(L.hide_rules((L.MANAGER,), closed, ["Accounting"], {"paris-attendance", "sales-invoice"}),
                 lists=["paris-attendance", "sales-invoice", "item"])
    for h in ("/desk/sales-invoice/profile", "/desk/sales-invoice/backups", "/desk/item/activity", "/desk/paris-erp/item/profile",
              "/desk/sales-invoice/SINV-1/profile"):
        assert _closed(h, rules) is False, h
    for h in ("/desk/profile", "/desk/backups", "/desk/paris-erp/paris-campaigns", "/desk/accounts/dashboard-view/Accounts", "/app/selling/backups",
              "/desk/search"):
        assert _closed(h, rules) is True, h
    js = (APP / "public/js/paris_role_screens.js").read_text(encoding="utf-8")
    assert "can_read" in js and "lists" in js                     # the sweep gives the rule the person's own lists (the boot's can_read)


def test_a_rule_change_forgets_the_persons_cached_boot(monkeypatch):
    """Review L4: Frappe caches each person's boot ("bootinfo"); the desk's hidden links are computed in it. When the owner saves or removes a
    PARIS Permission Rule, that person's cached boot is dropped, so his next page load is drawn from the rule as it now is."""
    fake, calls = _stub_frappe(monkeypatch, {}, user="owner@lab.test")
    logged = []
    audit = types.ModuleType("paris_erp.audit_log")
    audit.log = lambda *a, **k: logged.append(a)
    audit.defer = lambda *a, **k: None
    owner = types.ModuleType("paris_erp.owner")
    owner.is_owner = lambda u: u == "owner@lab.test"
    owner.same_user = lambda a, b: a == b
    pr = types.ModuleType("paris_erp.permission_rules")
    pr.works_in_branch = lambda u, b: True
    for name, mod in (("paris_erp.audit_log", audit), ("paris_erp.owner", owner), ("paris_erp.permission_rules", pr)):
        monkeypatch.setitem(sys.modules, name, mod)
    mod = _load_as(monkeypatch, "paris_erp.paris_erp.doctype.paris_permission_rule.paris_permission_rule",
                   "paris_erp/doctype/paris_permission_rule/paris_permission_rule.py")
    doc = mod.PARISPermissionRule()
    doc.doctype, doc.name, doc.user, doc.action, doc.branch, doc.decision = "PARIS Permission Rule", "PPR-1", "manager@lab.test", "APR-VIEW", None, "Block"
    doc.reason, doc.valid_until = "the owner's choice", None
    doc.get_doc_before_save = lambda: None
    doc.on_update()
    assert ("bootinfo", "manager@lab.test") in calls["hdel"]
    calls["hdel"].clear()
    doc.on_trash()
    assert ("bootinfo", "manager@lab.test") in calls["hdel"]
    assert logged                                                  # the audit rows are still written


def test_the_owners_list_cites_the_runtime_proof_of_the_refusals():
    """Review L6: "a hidden page typed by hand is refused exactly as before" is proven by the unchanged runtime attacks (f36_runtime_attacks.py,
    paris-features run 51648333282), not by the static scope check."""
    doc = (ROOT / "docs/reviews/STAFF_SCREENS_24dec.md").read_text(encoding="utf-8")
    para = doc.split("\n\n")[2]
    assert "f36_runtime_attacks.py" in para and "51648333282" in para, para


def test_the_route_guard_waits_for_the_desk_to_read_the_address():
    """owner-lab run 51682641516: the desk's "startup" comes before its router has read the address (Frappe 16.60.2 desk.js set_route ->
    router.route() is async), so frappe.get_route() was still empty and the guard sent every opened or reloaded screen (the cashier screen
    too) to the person's home. The guard now waits for a read route; the router's "change" calls it again. It still sends the home page and
    the workspaces to his screen, and it opens nothing: the server refuses what is outside the screen."""
    js = (APP / "public/js/paris_role_screens.js").read_text(encoding="utf-8")
    g = js[js.index("function guard()"):js.index("function sweep(")]
    assert "frappe.router.current_route == null) return;" in g
    assert g.index("current_route == null") < g.index("frappe.set_route(")
    assert '["", "home", "workspaces", "workspace"].includes(head.toLowerCase())' in g
    assert 'frappe.router.on("change", guard)' in js
