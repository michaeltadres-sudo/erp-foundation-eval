"""MENU (Michael 24 Dec, look 2 "شريط ثابت" + a way back): the one menu registry (paris_erp.menu_logic), pure tests (no Frappe).

The registry is the single source of the owner home's buttons, the staff screens' buttons (role_screens_logic.BUTTONS) and the bar / doors of
every screen. A button shows only when its target exists and the person may already open it (paris_erp.menu.usable reuses
role_screens._usable and each phone page's own refusal()); the menu gives no access and changes no permission.
Also here: the defects of the design file (paris-erp/menu-design.md, "Defects found by reading") proven by a test; the ones that would open a
page to a role are only recorded (the owner decides), the visual ones are fixed."""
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


M = _load("menu_logic")
RS = _load("role_screens_logic")
AR = re.compile(r"[\u0600-\u06FF]")
ALL = lambda e: True  # noqa: E731  (every target exists and may be opened)
NONE = lambda e: False  # noqa: E731

# ERPNext / Frappe targets (not in this repo): their names as ERPNext 16 ships them
ERPNEXT_DOCTYPES = {"Sales Invoice", "Customer", "Item", "Purchase Invoice", "Purchase Order", "Payment Entry", "Journal Entry", "Sales Person", "User"}
ERPNEXT_REPORTS = {"General Ledger", "Accounts Receivable", "Accounts Payable", "Profit and Loss Statement", "Balance Sheet", "Trial Balance",
                   "Stock Balance", "Stock Ledger"}


def _snake(name):
    return name.lower().replace(" ", "_").replace("-", "_")


def _app_doctypes():
    out = set()
    for j in (APP / "paris_erp" / "doctype").glob("*/*.json"):
        if j.stem == j.parent.name:
            out.add(json.loads(j.read_text(encoding="utf-8"))["name"])
    return out


def _app_reports():
    return {json.loads(j.read_text(encoding="utf-8"))["report_name"] for j in (APP / "paris_erp" / "report").glob("*/*.json") if j.stem == j.parent.name}


def _app_pages():
    return {json.loads(j.read_text(encoding="utf-8"))["name"] for j in (APP / "paris_erp" / "page").glob("*/*.json")}


def _page_roles(name):
    j = APP / "paris_erp" / "page" / _snake(name) / f"{_snake(name)}.json"
    return [r["role"] for r in json.loads(j.read_text(encoding="utf-8")).get("roles") or []]


def _assign(src, name):
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == name for t in n.targets):
            return n.value
    return None


# ---------------------------------------------------------------------------------------------------------------------------------- the registry
def test_every_entry_is_complete_arabic_and_unique():
    keys = [e["key"] for e in M.ENTRIES]
    assert len(keys) == len(set(keys)), "one key per entry"
    for e in M.ENTRIES:
        assert e["kind"] in M.KINDS, e["key"]
        assert e["target"], e["key"]
        assert AR.search(e["label"]), (e["key"], "Arabic label")
        assert e["hint"] == "" or AR.search(e["hint"]), (e["key"], "Arabic hint")
        assert e["need"] and e["need"] == M.NEED[e["kind"]], (e["key"], "no entry without its permission rule")
        assert e["door"] in M.DOORS or e["door"] in (M.DIRECT, None), e["key"]
        assert e["door"] != "reports" or e["sec"] in dict(M.SECTIONS), (e["key"], "a report has its section")
        assert set(e["menu"]) <= set(M.SCREENS) and set(e["staff"]) <= set(M.SCREENS), e["key"]
        assert e["menu"] or e["staff"], (e["key"], "someone sees it")
        assert e["door"] is not None or not e["menu"], (e["key"], "a menu entry has a place")
        if e["kind"] == "method":
            assert not e["menu"], "a method has no page to open from a menu"
        if e.get("action"):
            a, d = e["action"]
            assert isinstance(a, str) and a and isinstance(d, tuple), e["key"]
        if e["kind"] == "www":
            assert e["module"].startswith("paris_erp."), e["key"]


def test_every_target_exists():
    pages, dts, reps = _app_pages(), _app_doctypes() | ERPNEXT_DOCTYPES, _app_reports() | ERPNEXT_REPORTS
    hooks = (APP / "hooks.py").read_text(encoding="utf-8")
    for e in M.ENTRIES:
        k, t = e["kind"], e["target"]
        if k == "page":
            assert t in pages, (e["key"], t)
        elif k == "doctype":
            assert t in dts, (e["key"], t)
        elif k == "report":
            assert t in reps, (e["key"], t)
        elif k == "method":
            mod, fn = t.rsplit(".", 1)
            src = (APP / (mod.split(".", 1)[1].replace(".", "/") + ".py")).read_text(encoding="utf-8")
            assert re.search(rf"@frappe\.whitelist\([^)]*\)\s*\ndef {fn}\(", src), t
        elif k == "www":
            src = (APP / (e["module"].split(".", 1)[1] + ".py")).read_text(encoding="utf-8")
            assert re.search(rf'^PATH = "{re.escape(t)}"', src, re.M), (e["key"], "the module serves this path")
            assert re.search(r"^def refusal\(", src, re.M), (e["key"], "the page's own gate, reused by the menu")
            cls = re.search(r"^class (\w+Page)\b", src, re.M).group(1)
            assert f'"{e["module"]}.{cls}"' in hooks, (e["key"], "registered in hooks.page_renderer")
        elif k == "desk":
            assert t == "/desk"


def test_no_list_the_desk_cannot_open():
    """Owner lab 24 Dec: a read-only doctype ("User Cannot Search") is not routed by the desk: /desk/<its slug> answered "Page missing" for the
    owner and [ROLE_SCOPE] for staff. The registry lists none (menu.usable also hides one by its read_only flag)."""
    ro = set()
    for j in (APP / "paris_erp" / "doctype").glob("*/*.json"):
        if j.stem == j.parent.name:
            d = json.loads(j.read_text(encoding="utf-8"))
            if d.get("read_only"):
                ro.add(d["name"])
    assert {"PARIS Anomaly", "PARIS Supplier Alert"} <= ro
    assert not [e["key"] for e in M.ENTRIES if e["kind"] == "doctype" and e["target"] in ro]
    assert 'frappe.db.get_value("DocType", e["target"], "read_only")' in (APP / "menu.py").read_text(encoding="utf-8")


def test_reports_the_accountants_screen_breaks_are_the_owners_only():
    """Owner lab 24 Dec: for the accountant, Profit and Loss / Balance Sheet / Accounts Payable open but their filters are refused by his
    screen's scope (Accounting Dimension, Party Type). Not shown to him; the scope is unchanged (a permission change is the owner's)."""
    for k in ("r_pl", "r_bs", "r_ap"):
        assert M.BY_KEY[k]["menu"] == {M.OWNER}, k
    assert M.ACCOUNTANT in M.BY_KEY["r_tb"]["menu"] and M.ACCOUNTANT in M.BY_KEY["r_gl"]["menu"]


def test_urls_stay_inside_the_site():
    for e in M.ENTRIES:
        u = M.url_of(e)
        if e["kind"] == "method":
            assert u is None
            continue
        assert u.startswith("/") and not u.startswith("//") and "\\" not in u and " " not in u.replace("%20", ""), (e["key"], u)
    assert M.url_of(M.BY_KEY["pos"]) == "/desk/paris-pos"
    assert M.url_of(M.BY_KEY["r_gl"]) == "/desk/query-report/General%20Ledger"
    assert M.url_of(M.BY_KEY["expenses"]) == "/desk/paris-branch-expense"
    assert M.url_of(M.BY_KEY["ask"]) == "/ask"
    assert M.door_url("reports") == "/paris-menu?door=reports" and M.door_url(None) == "/paris-menu"


def test_staff_buttons_come_from_the_registry_unchanged():
    """role_screens_logic.BUTTONS (the staff screens) is built from the registry, in the same order with the same targets, labels and rules.
    One change (design defect 3, visual): «تحويلات الفروع» carries the feature's own TRS-VIEW rule, so it is hidden when that rule blocks."""
    before = [
        ("pos", ("branch_manager", "cashier"), "page", "paris-pos", "شاشة البيع", "بيع، مرتجع، وفتح وقفل الوردية", None),
        ("approvals", ("branch_manager",), "page", "paris-approvals", "الموافقات", "طلبات مستنية موافقتك", ("APR-VIEW", ())),
        ("handover", ("accountant", "branch_manager"), "page", "paris-cash-handover", "تسليم النقدية", "تسليم واستلام فلوس الفرع", None),
        ("expenses", ("accountant", "branch_manager"), "doctype", "PARIS Branch Expense", "مصروفات الفرع", "تسجيل مصروف بإيصال", None),
        ("stocktake", ("branch_manager", "stock_keeper"), "doctype", "PARIS Stocktake", "الجرد", "عدّ البضاعة في الفرع", None),
        ("transfers", ("branch_manager", "stock_keeper"), "doctype", "PARIS Transfer Suggestion", "تحويلات الفروع", "بضاعة رايحة وجاية بين الفروع",
         ("TRS-VIEW", ())),
        ("cheques", ("accountant", "branch_manager"), "doctype", "PARIS Cheque", "الشيكات", "شيكات العملاء والموردين", None),
        ("team", ("branch_manager",), "method", "paris_erp.sales_team.sales_team_report", "فريق البيع", "قطع ومبيعات كل بائع", None),
        ("my_sales", ("salesperson",), "method", "paris_erp.sales_team.my_sales", "مبيعاتي", "قطعك والتارجت بتاعك", None),
        ("invoices", ("accountant",), "doctype", "Sales Invoice", "فواتير المبيعات", "مراجعة الفواتير", None),
        ("payments", ("accountant",), "doctype", "Payment Entry", "سندات القبض والصرف", "تحصيل ودفع", None),
        ("journals", ("accountant",), "doctype", "Journal Entry", "قيود اليومية", "قيد يدوي", None),
        ("ledger", ("accountant",), "report", "General Ledger", "دفتر الأستاذ", "حركة أي حساب", None),
        ("receivable", ("accountant",), "report", "Accounts Receivable", "مديونيات العملاء", "مين عليه فلوس ومن إمتى", None),
    ]
    got = [(b["key"], tuple(sorted(b["for"])), b["kind"], b["target"], b["label"], b["hint"], b.get("action")) for b in RS.BUTTONS]
    assert got == before
    assert RS.BUTTONS == M.staff_buttons()


# ---------------------------------------------------------------------------------------------------------------------------------- who sees what
def _menu(screen, usable=ALL):
    return M.menu_for(screen, usable)


def test_owner_gets_six_doors_the_sales_screen_and_ask():
    m = _menu(M.OWNER)
    assert [d["k"] for d in m["doors"]] == ["reports", "sell", "stock", "money", "people", "settings"]
    assert [d["l"] for d in m["doors"]][0] == "التقارير" and m["doors"][1]["l"] == "المبيعات"       # not «البيع»: not the sales screen
    assert [b["k"] for b in m["bar"]] == ["home", "pos", "reports", "ask", "menu"]
    assert [b["l"] for b in m["bar"]] == ["الرئيسية", "البيع", "التقارير", "اسأل باريس", "القايمة"]
    assert m["home"] == "/paris-home"
    direct = [d["k"] for d in m["direct"]]
    assert "pos" in direct and "ask" in direct and "approvals" in direct
    acts = M.home_actions(ALL)
    assert [a["k"] for a in acts][:2] == ["pos", "ask"] and acts[-1]["k"] == "desk" and acts[-1]["u"] == "/desk"
    assert all(a["u"].startswith("/") and not a["u"].startswith("//") and AR.search(a["l"]) for a in acts)
    assert not any("paris-permissions" in a["u"] for a in acts), "design defect 4: no shortcut to a page that is not on the site"
    sections = {e["sec"] for e in m["entries"] if e["door"] == "reports"}
    assert sections == {k for k, _ in M.SECTIONS}


def test_branch_manager_accountant_keeper():
    mg = _menu(M.MANAGER)
    assert [d["k"] for d in mg["doors"]] == ["reports", "stock", "money"]
    assert [b["k"] for b in mg["bar"]] == ["home", "pos", "stock", "money", "reports"]
    assert mg["home"] == "/desk/paris-home"
    ac = _menu(M.ACCOUNTANT)
    assert [d["k"] for d in ac["doors"]] == ["reports", "acc", "money"]
    assert [b["k"] for b in ac["bar"]] == ["home", "acc", "money", "reports"]
    assert "pos" not in [d["k"] for d in ac["direct"]]
    kp = _menu(M.KEEPER)
    assert {d["k"] for d in kp["doors"]} <= {"stock", "reports"}
    assert not {e["k"] for e in kp["entries"]} & {"pos", "handover", "expenses", "invoices", "journals", "r_gl", "r_pl"}


def test_cashier_gets_only_what_the_design_says():
    """Cashier: one big «شاشة البيع» and «تسجيل الحضور»; no door, no bar (design: look 2, cashier)."""
    c = _menu(M.CASHIER)
    assert c["doors"] == [] and c["bar"] == []
    assert [d["k"] for d in c["direct"]] == ["pos", "attendance_me"]
    assert {e["k"] for e in c["entries"]} <= {"pos", "attendance_me"}
    s = _menu(M.SALES)
    assert s["doors"] == [] and s["bar"] == []
    assert {e["k"] for e in s["entries"]} <= {"attendance_me"}


def test_a_button_shows_only_when_its_target_may_be_opened():
    assert _menu(M.OWNER, NONE) == {"screen": M.OWNER, "home": "/paris-home", "bar": [], "doors": [], "entries": [], "direct": []}
    only = _menu(M.OWNER, lambda e: e["key"] in ("pos", "r_daily"))
    assert [d["k"] for d in only["doors"]] == ["reports"]                    # a door with nothing in it is not shown
    assert [b["k"] for b in only["bar"]] == ["home", "pos", "reports", "menu"]  # nor its bar button (ask is closed here)
    assert {e["k"] for e in only["entries"]} == {"pos", "r_daily"}
    seen = []
    _menu(M.MANAGER, lambda e: seen.append(e["key"]) or True)
    assert seen and all(M.MANAGER in M.BY_KEY[k]["menu"] for k in seen), "an entry outside the role's menu is never even asked about"
    assert _menu(None)["home"] == "/desk" and _menu(None)["doors"] == []      # full desk (a System Manager): his own desk, no PARIS doors


def test_two_screens_add_up():
    both = M.menu_for((M.MANAGER, M.ACCOUNTANT), ALL)
    ks = [d["k"] for d in both["doors"]]
    assert ks == ["reports", "stock", "money", "acc"]
    assert [b["k"] for b in both["bar"]] == ["home", "pos", "stock", "money", "reports"]        # the first screen's bar


# ---------------------------------------------------------------------------------------------------------------------------------- no new access
def test_the_menu_grants_nothing():
    src = (APP / "menu.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in ast.walk(tree) if isinstance(n, ast.Call)}
    for bad in ("insert", "save", "submit", "set_value", "db_set", "add_roles", "remove_roles", "delete_doc", "share", "add_permission",
                "update_permission_property", "commit"):
        assert bad not in called, bad
    assert "_usable" in called and "refusal" in called, "the same detection as the staff screens and the pages' own gates"
    assert "only_for" in called
    assert "ignore_permissions" not in src
    lg = (APP / "menu_logic.py").read_text(encoding="utf-8")
    assert "import frappe" not in lg


def test_role_screens_scope_is_unchanged():
    """The menu adds no page, doctype or module to any staff screen (a permission change is the owner's)."""
    assert RS.SCOPE[RS.MANAGER]["pages"] == frozenset({"paris-pos", "paris-approvals", "paris-cash-handover"})
    assert RS.SCOPE[RS.ACCOUNTANT]["pages"] == frozenset({"paris-cash-handover"})
    assert RS.SCOPE[RS.CASHIER]["pages"] == frozenset({"paris-pos"})
    assert RS.SCOPE[RS.SALES]["pages"] == frozenset() and RS.SCOPE[RS.KEEPER]["pages"] == frozenset()
    assert RS.ALWAYS_PAGES == frozenset({"paris-home", "print"})


# ---------------------------------------------------------------------------------------------------------------------------------- design defects
def test_defect_1_pages_the_feature_allows_but_the_simple_screen_closes():
    """PROVEN, NOT FIXED (it would open pages to roles: the owner decides). The page's own roles (and its feature's default) let the role in,
    but role_screens_logic.SCOPE closes the page to that simple screen, so the menu does not show it (same detection) and a direct link is
    refused [ROLE_SCOPE]."""
    att = (APP / "attendance.py").read_text(encoding="utf-8")
    assert '"ATT-SELF": ("All",)' in att and '"ATT-REPORT": BACK_OFFICE + (B.MANAGER_ROLE,)' in att
    dr = (APP / "daily_report.py").read_text(encoding="utf-8")
    assert 'DEFAULT_ROLES = ("PARIS Branch Manager",)' in dr
    found = []
    for page, screen, role in (("paris-daily-report", RS.MANAGER, "PARIS Branch Manager"), ("paris-damaged", RS.MANAGER, "PARIS Branch Manager"),
                               ("paris-month-close", RS.MANAGER, "PARIS Branch Manager"), ("paris-damaged", RS.ACCOUNTANT, "Accounts User"),
                               ("paris-month-close", RS.ACCOUNTANT, "Accounts User")):
        roles = _page_roles(page)
        if role in roles and not RS.page_allowed(screen, page):
            found.append((page, screen))
    for page, screen in (("paris-branch-rank", RS.MANAGER), ("paris-attendance", RS.MANAGER), ("paris-attendance", RS.ACCOUNTANT),
                         ("paris-attendance", RS.CASHIER), ("paris-attendance", RS.SALES)):
        if _page_roles(page) == [] and not RS.page_allowed(screen, page):          # a page with no roles is open to every desk user
            found.append((page, screen))
    assert len(found) == 10, found
    # the menu follows the screen, never the other way round
    for page, screen in found:
        shown = [e["key"] for e in M.ENTRIES if e["kind"] == "page" and e["target"] == page and screen in e["menu"]]
        m = M.menu_for(screen, lambda e: not (e["kind"] == "page" and not RS.page_allowed(screen, e["target"])))
        assert not {e["k"] for e in m["entries"]} & set(shown), (page, screen)


def test_defect_3_transfers_button_follows_the_feature_rule():
    src = (APP / "transfer_suggest.py").read_text(encoding="utf-8")
    actions = ast.literal_eval(_assign(src, "ACTIONS"))
    b = {x["key"]: x for x in RS.BUTTONS}["transfers"]
    assert b["action"] == ("TRS-VIEW", tuple(actions["TRS-VIEW"]))


def test_defect_2_staff_screen_shows_the_rows_with_names():
    js = (APP / "paris_erp/page/paris_home/paris_home.js").read_text(encoding="utf-8")
    assert "Array.isArray(r.rows)" in js, "the figures are in rows: they are shown"
    for k, ar in (('name', 'الاسم'), ('net_pieces', 'صافي القطع'), ('commission_due', 'العمولة')):
        assert re.search(rf'\b{k}: "{ar}"', js), k
    assert "esc(prefix + k)" not in js, "no raw English key on the screen"


def test_defect_4_owner_home_shortcuts_from_the_registry():
    src = (APP / "owner_home.py").read_text(encoding="utf-8")
    assert "paris-permissions" not in src
    assert "menu.home_actions" in src or "home_actions(" in src


# ---------------------------------------------------------------------------------------------------------------------------------- the owner's remarks
def test_approvals_wait_in_days_and_clear_words():
    A = _load("approvals_logic")
    assert A.wait_text(565.9) == "23 يوم"
    assert A.wait_text(0.2) == "أقل من ساعة"
    assert A.wait_text(1) == "ساعة" and A.wait_text(2) == "ساعتين" and A.wait_text(5) == "5 ساعات" and A.wait_text(23.9) == "23 ساعة"
    assert A.wait_text(24) == "يوم" and A.wait_text(50) == "يومين" and A.wait_text(24 * 7) == "7 أيام" and A.wait_text(24 * 40) == "40 يوم"
    assert A.wait_text(None) == ""
    js = (APP / "paris_erp/page/paris_approvals/paris_approvals.js").read_text(encoding="utf-8")
    assert "يُقرَّر من شاشته" not in js and 'esc(x.age_hours) + " ساعة"' not in js
    assert "x.age_text" in js
    assert re.search(r'btn[^"]*pa-open', js) and "فتح المستند" in js, "«فتح المستند» looks like a button"
    ap = (APP / "approvals.py").read_text(encoding="utf-8")
    assert '"age_text": L.wait_text(' in ap


def test_palette_is_the_design_navy_and_orange():
    css = (APP / "public/js/paris_nav.js").read_text(encoding="utf-8") + (APP / "public/html/menu.html").read_text(encoding="utf-8")
    for c in ("#13294B", "#1E3A5F", "#B8430A", "#F6F4EF"):
        assert c in css, c
    for f in ("public/html/owner_home.html", "paris_erp/page/paris_home/paris_home.js", "paris_erp/page/paris_approvals/paris_approvals.js"):
        assert "#13294B" in (APP / f).read_text(encoding="utf-8"), f


# ---------------------------------------------------------------------------------------------------------------------------------- the pages
WWW = ("owner_home", "ask", "ask_ai", "cashflow", "obligations", "advances", "stocktake", "menu")


RENDERERS = {"owner_home": "owner_home.py", "ask": "ask.py", "ask_ai": "ask_ai.py", "cashflow": "cashflow.py", "obligations": "obligations.py",
             "advances": "advances.py", "stocktake": "stocktake_page.py", "menu": "menu.py"}


def test_every_phone_page_carries_the_bar_with_its_nonce():
    """The bar's script is inlined in every phone page at its marker, under the page's own CSP nonce (an app installed at runtime has no
    /assets build, so the script is read from the app, as the stocktake decoder and the cashier's service worker are)."""
    for f in WWW:
        page = (APP / "public/html" / f"{f}.html").read_text(encoding="utf-8")
        assert page.count("<!--PARIS_NAV-->") == 1, f
        assert page.index("<!--PARIS_NAV-->") > page.index("<body>"), f
        src = (APP / RENDERERS[f]).read_text(encoding="utf-8")
        assert re.search(r"with_nav\((?:fh|f)\.read\(\)\)\.replace\(\"\{\{NONCE\}\}\", nonce\)", src), (f, "the nav first, then the nonce")
    m = (APP / "menu.py").read_text(encoding="utf-8")
    assert """'<script nonce="{{NONCE}}">' + js + "</script>\"""" in m
    js = (APP / "public/js/paris_nav.js").read_text(encoding="utf-8")
    assert "{{NONCE}}" not in js and "{{CSRF}}" not in js and "<!--PARIS_NAV-->" not in js


def test_hooks_carry_the_bar_on_the_desk_and_the_menu_page():
    h = (APP / "hooks.py").read_text(encoding="utf-8")
    assert 'app_include_js.append("/paris-nav.js")' in h
    assert 'page_renderer.append("paris_erp.menu.MenuPage")' in h and 'page_renderer.append("paris_erp.menu.NavScriptPage")' in h
    m = (APP / "menu.py").read_text(encoding="utf-8")
    assert 'NAV_PATH = "paris-nav.js"' in m and 'mimetype="application/javascript"' in m


def test_nav_script_is_safe():
    js = (APP / "public/js/paris_nav.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "document.write" not in js, "text only"
    assert "localStorage" not in js and "sessionStorage" not in js and "indexedDB" not in js and "document.cookie" not in js
    assert not re.search(r"https?://", js), "no outside address"
    assert "/api/method/paris_erp.menu.my_menu" in js
    assert "rtl" in js
    for word in ("رجوع", "الرئيسية"):
        assert word in js


def test_menu_page_is_arabic_rtl_text_only():
    page = (APP / "public/html/menu.html").read_text(encoding="utf-8")
    assert '<html lang="ar" dir="rtl">' in page and 'name="viewport"' in page and 'nonce="{{NONCE}}"' in page
    assert "innerHTML" not in page and "insertAdjacentHTML" not in page and "document.write" not in page
    assert page.count("fetch(") == 1 and "paris_erp.menu.my_menu" in page
    assert "localStorage" not in page and "sessionStorage" not in page
    assert not re.search(r"https?://", page)


# ---------------------------------------------------------------------------------------------------------------------------------- the back button
NODE = shutil.which("node")


def _back(**case):
    js = (APP / "public/js/paris_nav.js").as_posix()
    prog = f"const N=require({json.dumps(js)});process.stdout.write(JSON.stringify(N.backTarget({json.dumps(case)})));"
    return json.loads(subprocess.run([NODE, "-e", prog], capture_output=True, text=True, timeout=30, check=True).stdout)


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_back_goes_back_on_the_same_site_else_home():
    base = {"origin": "https://shop.test", "here": "/paris-cashflow", "home": "/paris-home", "deskDepth": 0}
    assert _back(**base, referrer="https://shop.test/paris-home") == "back"
    assert _back(**base, referrer="https://shop.test/desk/paris-pos?x=1") == "back"
    assert _back(**base, referrer="") == "/paris-home"                                   # opened from the iPhone home screen: no previous page
    assert _back(**base, referrer="https://evil.test/paris-home") == "/paris-home"        # never back to another site
    assert _back(**base, referrer="https://shop.test.evil.test/x") == "/paris-home"
    assert _back(**base, referrer="https://shop.test/login?redirect-to=/paris-home") == "/paris-home"   # never back to the sign-in page
    assert _back(**base, referrer="https://shop.test/api/method/logout") == "/paris-home"
    assert _back(**base, referrer="https://shop.test/paris-cashflow") == "/paris-home"     # the same page: home
    assert _back(**dict(base, deskDepth=3), referrer="") == "back"                         # inside the desk: its own history
    assert _back(**dict(base, home="javascript:alert(1)"), referrer="") == "/desk"         # a home that is not a path of this site
    assert _back(**dict(base, home="//evil.test/"), referrer="") == "/desk"


# ------------------------------------------------------------------------------------------------- review of 862faf9 (MENU_STAFF_24dec.md)
def _nav(expr):
    js = (APP / "public/js/paris_nav.js").as_posix()
    prog = f"const N=require({json.dumps(js)});process.stdout.write(JSON.stringify({expr}));"
    return json.loads(subprocess.run([NODE, "-e", prog], capture_output=True, text=True, timeout=30, check=True).stdout)


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_bars_node_export_never_stops_the_script_in_a_browser():
    """Review L1: as paris_role_screens.js (862faf9), a page that defines a global `module` must not end the bar's script."""
    js = (APP / "public/js/paris_nav.js").read_text(encoding="utf-8")
    assert 'typeof window === "undefined" && typeof module === "object"' in js
    prog = ("global.window={};global.document={body:null,addEventListener:function(){global.__ran=true;}};global.module={exports:{}};"
            f"require({json.dumps((APP / 'public/js/paris_nav.js').as_posix())});process.stdout.write(String(!!global.__ran));")
    out = subprocess.run([NODE, "-e", prog], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert out.stdout == "true", out.stdout             # with a window (a page) the script went on to wait for the page


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_one_same_site_rule_for_every_link_of_the_bar():
    """Review L2: a path that starts with /\\ is read by browsers as //host (another site). The bar's links and its home share one rule."""
    for good in ("/desk", "/paris-home", "/desk/paris-pos?x=1", "/paris-menu?door=stock"):
        assert _nav(f"N.safe({json.dumps(good)})") is True, good
    for bad in ("//evil.test/", "/\\evil.test", "\\\\evil.test", "https://evil.test/", "javascript:alert(1)", "", "desk", None, 7):
        assert _nav(f"N.safe({json.dumps(bad)})") is False, bad
    assert _nav('N.safeHome("/\\\\evil.test")') == "/desk"
    js = (APP / "public/js/paris_nav.js").read_text(encoding="utf-8")
    draw = js[js.index("function draw()"):js.index("function load()")]
    assert "safe(b.u)" in draw and 'charAt(1) !== "/"' not in draw


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_desks_depth_counts_screens_not_repeats():
    """Review L5: the desk records a route more than once (a re-route, a page that sets its own address); «رجوع» counts distinct screens, and
    the desk's own start (/desk, Workspaces) is no screen to go back to (a simple screen's /desk is his home)."""
    assert _nav('N.deskDepth([["paris-home"],["paris-home"]])') == 1
    assert _nav('N.deskDepth([[""],["paris-home"]])') == 1
    assert _nav('N.deskDepth([["Workspaces"],["paris-home"]])') == 1
    assert _nav('N.deskDepth([["paris-home"],["List","Item"],["paris-home"]])') == 2
    assert _nav("N.deskDepth(null)") == 0 and _nav("N.deskDepth([])") == 0


def test_the_dock_sits_above_frappes_own_phone_tab_bar():
    """Review M2: on a phone Frappe 16.60.2 draws its tab bar (Home, Search, Notifications, Profile; frappe-mobile-nav.desk-mobile-nav, fixed at
    bottom 0, z-index 1010) while body has .has-mobile-nav, below 768px (mobile_nav.scss, --desk-mobile-nav-height). For every person whose
    desk keeps those tabs (the owner, a System Manager, a full desk, a person with no screen) the PARIS dock sits just above it, so Search,
    Notifications and Profile (the desk's sign-out) stay reachable. A simple screen's tabs are switched off or swept (paris_role_screens.js)."""
    js = (APP / "public/js/paris_nav.js").read_text(encoding="utf-8")
    assert "@media (max-width:767.98px){body.has-mobile-nav:not(.paris-simple) #paris-nav.pn-desk .pn-dock{bottom:var(--desk-mobile-nav-height,57px)}}" in js
    assert "getBoundingClientRect" in js                    # --pn-dock is what the dock covers from the bottom (the cashier screen's room)
    rs = (APP / "public/js/paris_role_screens.js").read_text(encoding="utf-8")
    assert 'classList.add("paris-simple")' in rs


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_sign_out_is_on_every_screen_and_uses_frappes_own_sign_out():
    """Review M3: «خروج» in the bar of every screen (a till or a shared phone: the next person must not work in this one's session). It uses
    Frappe's own sign-out and opens nothing: on the desk frappe.app.logout() (asks first), elsewhere POST /api/method/logout with the
    session's CSRF token, then the sign-in page."""
    js = (APP / "public/js/paris_nav.js").read_text(encoding="utf-8")
    assert "خروج" in js and 'setAttribute("data-pn", "out")' in js
    assert "frappe.app.logout()" in js
    assert '"/api/method/logout"' in js and 'method: "POST"' in js and '"X-Frappe-CSRF-Token"' in js
    assert 'location.assign("/login")' in js
    build = js[js.index("function build()"):js.index("function active(")]
    assert build.count("outButton(") == 2                  # the desk's dock and the phone pages' top strip
    assert _nav('N.signOutWay({desk: true, app: true, token: ""})') == "desk"
    assert _nav('N.signOutWay({desk: true, app: false, token: "abc"})') == "post"
    assert _nav('N.signOutWay({desk: false, app: false, token: "abc"})') == "post"
    m = (APP / "menu.py").read_text(encoding="utf-8")
    wn = m[m.index("def with_nav("):m.index("class NavScriptPage")]
    assert "get_csrf_token" in wn and 'id="pn-csrf"' in wn        # the phone pages carry the session's token for the sign-out
    assert "pn-csrf" in js and "csrf-token" in js                # the page's own token first (ask-ai, stocktake), else the bar's


def test_the_phone_check_proves_profile_sign_out_and_where_back_lands():
    """Review M2, M3, L5: the phone browser check (pages_phone_e2e.py): Frappe's Profile tab is reachable (not covered) for the owner and the
    person with no screen; «خروج» is visible and ends the session (every person); «رجوع» lands on the previous same-site screen, or on the
    person's home when there is none; the cashier and the branch manager open the cashier screen itself (its dialog over the bar is noted)."""
    e2e = (ROOT / "tests/paris/pages_phone_e2e.py").read_text(encoding="utf-8")
    assert "_desk_profile_reachable" in e2e and "/desk/profile" in e2e and "elementFromPoint" in e2e
    assert "_signs_out" in e2e and 'data-pn="out"' in e2e and "frappe.auth.get_logged_user" in e2e
    assert "def back_problems(page, errors, failed=(), prev=None)" in e2e and "expected" in e2e
    lab = (ROOT / "lab/lab_check.py").read_text(encoding="utf-8")
    exp = ast.literal_eval(re.search(r"MENU_EXPECT = (\{.*?\n\})\n", lab, re.S).group(1))
    assert "/desk/paris-pos" in exp["cashier_br1"]["pages"] and "/desk/paris-pos" in exp["manager_br1"]["pages"]
    assert exp["owner"].get("profile") is True and exp["stock"].get("profile") is True


def test_the_phone_check_knows_the_dock_sits_on_frappes_tab_bar_and_a_screen_keeps_its_shell(monkeypatch, tmp_path):
    """owner-lab run 51682641516 (D-072): the bar's floor is the top of Frappe's own phone tab bar when that bar is shown (review M2), not the
    window's bottom; a desk screen is the same with or without its shell segment (/desk/paris-erp/paris-home = /desk/paris-home); the Profile
    tab is pressed and must open /desk/profile; the desk's "Are you sure?" button is .btn-modal-primary (Frappe 16.60.2 dialog.js)."""
    import importlib.util
    import sys
    import types
    e2e = (ROOT / "tests/paris/pages_phone_e2e.py").read_text(encoding="utf-8")
    assert "frappe-mobile-nav.desk-mobile-nav" in e2e and "floor" in e2e and "paris-simple" in e2e
    assert ".btn-modal-primary" in e2e and "page.mouse.click" in e2e
    sync = types.ModuleType("playwright.sync_api")
    sync.sync_playwright = lambda: None
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", sync)
    people = tmp_path / "people.json"
    people.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["pages_phone_e2e.py", "https://lab.invalid", str(people)])
    spec = importlib.util.spec_from_file_location("pages_phone_e2e_t", ROOT / "tests/paris/pages_phone_e2e.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.same_screen("/desk/paris-erp/paris-home", "/desk/paris-home") and m.same_screen("/desk/paris-home", "/desk/accounts/paris-home")
    assert m.same_screen("/desk/paris-pos?x=1", "/desk/paris-pos")
    assert not m.same_screen("/desk/paris-erp/paris-cash-move", "/desk/paris-home")
    assert not m.same_screen("/desk/paris-pos", "/paris-pos") and not m.same_screen("/paris-home", "/desk/paris-home")
