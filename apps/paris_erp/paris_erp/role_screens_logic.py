"""F36 (D-089) simple screens per role: the pure rules (no Frappe), tested by tests/paris/test_role_screens.py.

Each PARIS staff role gets a small Arabic workspace (desk page /desk/paris-home) with only its daily tasks, and the ERPNext desk shows it
nothing outside its role. Hiding a menu is NOT a permission: everything outside a role's SCOPE below is refused on the server too
(paris_erp.role_screens: a has_permission and a permission query hook for every doctype, and a before_request route guard for desk URLs,
REST, /api/method, reports, pages, workspaces and global search).

The scope only NARROWS: a doctype in scope is still governed by the role's DocPerm and every other PARIS rule (branch isolation, blind
count, cost guard, D-036). Doctypes outside ERPNext's business modules (Frappe core, PARIS ERP) are left to their own rules; child tables
follow their parent (Frappe checks a child through its parent_doctype, which is in the request and checked here)."""

OWNER, CASHIER, MANAGER, KEEPER, ACCOUNTANT, SALES = "owner", "cashier", "branch_manager", "stock_keeper", "accountant", "salesperson"
SIMPLE = (MANAGER, CASHIER, KEEPER, ACCOUNTANT, SALES)          # also the priority when a person holds two of these roles

# The role that puts a person on each simple screen (D-075 stock keeper; F5 salesperson login).
ROLE_OF = {
    "PARIS Branch Manager": MANAGER,
    "PARIS Cashier": CASHIER,
    "PARIS Stock Keeper": KEEPER,
    "Accounts Manager": ACCOUNTANT,
    "Accounts User": ACCOUNTANT,
    "PARIS Salesperson": SALES,
}
# The technical administrator keeps the full desk (D-036 already keeps the company figures from him); the owner keeps it too (+ owner home).
FULL_DESK_ROLES = ("System Manager", "Administrator")
# D-097: the owner may give one person the full desk (Grant); nobody has it by default. Ask counts as not granted (no alert on every request).
FULL_DESK_ACTION = "WS-FULL-DESK"
FULL_DESK_DEFAULT_ROLES = ()

TITLE = {CASHIER: "الكاشير", MANAGER: "مدير الفرع", KEEPER: "أمين المخزن", ACCOUNTANT: "المحاسب", SALES: "البائع", OWNER: "المالك"}

BUSINESS_MODULES = frozenset({
    "Accounts", "CRM", "Buying", "Projects", "Selling", "Setup", "Manufacturing", "Stock", "Support", "Utilities", "Assets", "Portal",
    "Maintenance", "Regional", "ERPNext Integrations", "Quality Management", "Communication", "Telephony", "Bulk Transaction",
    "Subcontracting", "EDI", "HR", "Payroll", "Loan Management", "Non Profit", "Education", "Healthcare", "Agriculture", "Hotels",
    "Restaurant", "Accounts Setup", "Manufacturing Setup",
})

# Masters every simple screen may need to show a sale, an item or a stock line. Reading them still needs the role's own DocPerm.
COMMON_DOCTYPES = frozenset({
    "Company", "Item", "Item Group", "Brand", "UOM", "Price List", "Item Price", "Warehouse", "Customer Group", "Territory", "Sales Person",
    "Mode of Payment", "Loyalty Program", "Currency Exchange", "Account", "Cost Center", "Fiscal Year", "Item Tax Template", "Tax Category",
    "Sales Taxes and Charges Template", "Payment Terms Template", "Holiday List", "Finance Book", "Accounting Dimension", "Item Attribute",
    "Department", "Designation", "Branch",
})
_SALE = frozenset({"Sales Invoice", "POS Invoice", "POS Opening Entry", "POS Closing Entry", "POS Profile", "Customer", "Loyalty Point Entry",
                   "Bin", "Stock Ledger Entry", "Batch", "Serial No", "Pricing Rule", "Coupon Code"})
_BRANCH_STOCK = frozenset({"Stock Entry", "Delivery Note", "Sales Order", "Stock Reconciliation", "Material Request", "Purchase Receipt"})

# role -> what it reaches: whole modules, single doctypes, report modules / reports, desk pages
SCOPE = {
    CASHIER: {"modules": frozenset(), "doctypes": COMMON_DOCTYPES | _SALE, "report_modules": frozenset(), "reports": frozenset(),
              "pages": frozenset({"paris-pos", "paris-attendance"})},      # D-143: his own attendance
    MANAGER: {"modules": frozenset(), "doctypes": COMMON_DOCTYPES | _SALE | _BRANCH_STOCK, "report_modules": frozenset(), "reports": frozenset(),
              # D-143 (owner, 25 Dec 2026): the daily report, damaged goods, month close, his branch's ranking card, attendance (each page's own server
              # rules keep him on his own branch)
              "pages": frozenset({"paris-pos", "paris-approvals", "paris-cash-handover", "paris-daily-report", "paris-damaged", "paris-month-close",
                                  "paris-branch-rank", "paris-attendance", "paris-branch-desk",
                                  "paris-goods-receiving"})},      # D-145 items 2 and 3: his one screen, goods receiving (quantities only)
    KEEPER: {"modules": frozenset({"Stock"}), "doctypes": COMMON_DOCTYPES, "report_modules": frozenset({"Stock"}), "reports": frozenset(),
             "pages": frozenset({"paris-goods-receiving"})},      # D-145 item 3: goods receiving at his branch, quantities only
    ACCOUNTANT: {"modules": frozenset({"Accounts"}),
                 "doctypes": COMMON_DOCTYPES | _SALE | _BRANCH_STOCK | {"Supplier", "Supplier Group", "Purchase Order", "Employee", "Bank",
                                                                        "Bank Account", "Bank Account Type"},
                 "report_modules": frozenset({"Accounts", "Selling", "Buying", "Stock"}), "reports": frozenset(),
                 "pages": frozenset({"paris-cash-handover", "paris-damaged", "paris-month-close", "paris-attendance"})},      # D-143
    SALES: {"modules": frozenset(), "doctypes": COMMON_DOCTYPES, "report_modules": frozenset(), "reports": frozenset(),
            "pages": frozenset({"paris-attendance"})},      # D-143: his own attendance
}
ALWAYS_PAGES = frozenset({"paris-home", "print"})
HOME_PAGE = "paris-home"


def held(roles, is_owner=False, full_desk_granted=False):
    """The simple screens a person's roles give (several when he holds several PARIS staff roles: his scope is their union), or () for the
    full desk: the owner (full desk + owner home), System Manager, Administrator, a person the owner gave the full desk, anyone without a
    PARIS staff role."""
    roles = set(roles or ())
    if is_owner or roles & set(FULL_DESK_ROLES) or full_desk_granted:
        return ()
    mine = {ROLE_OF[r] for r in roles if r in ROLE_OF}
    return tuple(ws for ws in SIMPLE if ws in mine)


def workspace_of(roles, is_owner=False, full_desk_granted=False):
    """The screen a person sees: OWNER, the first of SIMPLE he holds, or None (the full desk, unchanged)."""
    if is_owner:
        return OWNER
    h = held(roles, is_owner, full_desk_granted)
    return h[0] if h else None


def _norm(wss):
    if isinstance(wss, str) or wss is None:
        wss = (wss,)
    return tuple(w for w in wss if w in SIMPLE)


def is_simple(wss):
    return bool(_norm(wss))


def doctype_allowed(wss, doctype, module, istable=False):
    """True unless a simple screen reaches a business doctype outside its scope (wss: one screen or the screens a person holds)."""
    wss = _norm(wss)
    if not wss or not doctype:
        return True
    if istable or module not in BUSINESS_MODULES:
        return True
    return any(doctype in SCOPE[w]["doctypes"] or module in SCOPE[w]["modules"] for w in wss)


def report_allowed(wss, report, module, ref_doctype=None, ref_module=None, ref_istable=False):
    """A report is open to a simple screen when its module (or the report itself) is in scope AND its base doctype is in scope.
    Non-business reports (PARIS ERP) keep their own rules, but their base doctype is checked all the same."""
    wss = _norm(wss)
    if not wss:
        return True
    ref_ok = doctype_allowed(wss, ref_doctype, ref_module, ref_istable) if ref_doctype else True
    if module not in BUSINESS_MODULES:
        return ref_ok
    return ref_ok and any(report in SCOPE[w]["reports"] or module in SCOPE[w]["report_modules"] for w in wss)


def page_allowed(wss, page):
    wss = _norm(wss)
    if not wss:
        return True
    return page in ALWAYS_PAGES or any(page in SCOPE[w]["pages"] for w in wss)


def desk_target(path):
    """What a desk URL opens: (kind, value). kind: "home" (/desk, /app), "report" (/desk/query-report/<name>), "slug" (the first segment,
    a doctype / page / workspace / report route resolved against the site), or None (not a desk URL)."""
    from urllib.parse import unquote

    for prefix in ("/desk", "/app"):
        if path == prefix or path.startswith(prefix + "/"):
            rest = [unquote(p) for p in path[len(prefix):].split("/") if p]
            if not rest:
                return ("home", None)
            if rest[0] == "query-report" and len(rest) > 1:
                return ("report", rest[1])
            if rest[0] == "query-report":
                return ("home", None)
            return ("slug", rest[0])
    return (None, None)


def slug_names(slug):
    """Names a desk slug may stand for: 'journal-entry' -> 'journal entry' (the site matches names case-insensitively), and the slug itself."""
    s = (slug or "").strip()
    return [n for n in dict.fromkeys([s.replace("-", " "), s]) if n]


# ---------------------------------------------------------------------------------------------------------------------------------------------
# The buttons of each screen. kind: page (desk page name), doctype (its list), report (query report), method (a whitelisted method whose
# answer the screen shows). A button is shown only when its target EXISTS on this site (another feature may not be merged yet) and the
# person may open it (paris_erp.role_screens checks DocPerm / page roles / the D-097 action) and it is inside the role's scope.
# MENU (24 Dec): the buttons come from the one menu registry (paris_erp.menu_logic), the single source of every button of the program.
_MENU_LOGIC = []


def _menu_logic():
    if _MENU_LOGIC:
        return _MENU_LOGIC[0]
    try:
        from paris_erp import menu_logic
    except ImportError:          # this file loaded on its own (unit tests): its neighbour, by path
        import importlib.util
        import os

        spec = importlib.util.spec_from_file_location("paris_menu_logic", os.path.join(os.path.dirname(os.path.abspath(__file__)), "menu_logic.py"))
        menu_logic = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(menu_logic)
    _MENU_LOGIC.append(menu_logic)
    return menu_logic


BUTTONS = _menu_logic().staff_buttons()


def route_of(button):
    k, t = button["kind"], button["target"]
    if k == "page":
        return t
    if k == "doctype":
        return t.lower().replace(" ", "-")
    if k == "report":
        return "query-report/" + t
    return None


def buttons_for(wss, usable):
    """The buttons of a screen, in order: those for the person's roles whose target `usable(button)` says exists and may be opened."""
    out = []
    wss = _norm(wss)
    for b in BUTTONS:
        if b["for"] & set(wss) and usable(b):
            out.append({"key": b["key"], "label": b["label"], "hint": b["hint"], "kind": b["kind"], "route": route_of(b),
                        "method": b["target"] if b["kind"] == "method" else None})
    return out


def target_in_scope(wss, button, module, ref=None):
    """A button never leads outside the role's scope (a shown button is never the only thing standing between a role and a refused page)."""
    k, t = button["kind"], button["target"]
    if k == "page":
        return page_allowed(wss, t)
    if k == "doctype":
        return doctype_allowed(wss, t, module)
    if k == "report":
        return report_allowed(wss, t, module, *(ref or (None, None)))
    return True


# ---------------------------------------------------------------------------------------------------------------------------------------------
# STAFF SCREENS (24 Dec, owner-lab run 51607591442): the links the DESK itself draws for a person (Frappe 16.60's sidebar from
# bootinfo.module_sidebars, its phone tab bar Home / Search / Notifications / Profile, the workspaces) must not lead to a page or a call his
# screen refuses. Owner coordinator's decision: hide the link for now and list for the owner which roles would need which page
# (docs/reviews/STAFF_SCREENS_24dec.md). Hiding only: SCOPE above, the DocPerms and every PARIS rule are unchanged, and a hidden target typed by
# hand is still refused by the server exactly as before.
# ERPNext 16.60.0's bank screen (/banking) asks for frappe.translate.get_boot_translations, which Frappe 16.60.2 does not have: Frappe answers
# "Failed to get method" (HTTP 417) to everybody. Not a PARIS refusal and not ours to patch in Frappe: hidden from the simple screens, listed.
CLOSED_URLS = ("/banking",)
NO_SEARCH = {"search_bar": 0, "notifications": 0}       # the desk pages search and notifications are outside every simple screen
FIGURE_WIDGETS = ("number_cards", "charts")             # the workspace widgets a blind-count / D-036 person is refused (blind.py)
_LINK_KINDS = ("doctype", "page", "report", "workspace", "dashboard")


def slug(name):
    """The desk's route of a name (frappe.router.slug): 'Stock Entry' -> 'stock-entry'."""
    return (name or "").strip().lower().replace(" ", "-")


def link_of(item):
    """(kind, target) of one desk sidebar row: kind is doctype / page / report / workspace / dashboard / url / other, (None, None) for a row
    that links nowhere (Section Break, Spacer)."""
    item = item or {}
    if item.get("type") in ("Section Break", "Spacer") or not item.get("type"):
        return (None, None)
    lt = str(item.get("link_type") or "").lower()
    if lt == "url":
        return ("url", item.get("url") or "")
    if lt in _LINK_KINDS:
        return (lt, item.get("link_to"))
    return ("other", item.get("link_to") or item.get("url"))


def closed_url(url):
    """True for a same-site address of CLOSED_URLS (or under it)."""
    from urllib.parse import urlparse

    if not isinstance(url, str) or not url:
        return False
    path = (urlparse(url).path or "").rstrip("/")
    return any(path == c or path.startswith(c + "/") for c in CLOSED_URLS)


def staff_reports(wss):
    """The reports a simple screen's menu lists (menu_logic registry: its doors or its staff buttons): the only reports its desk links show.
    ERPNext's other reports stay in the full desk (design paris-erp/menu-design.md); several are refused to the accountant's screen by
    their filters (Accounting Dimension, Party Type: commit 4cdd288)."""
    wss = set(_norm(wss))
    if not wss:
        return frozenset()
    return frozenset(e["target"] for e in _menu_logic().ENTRIES if e["kind"] == "report" and (e["menu"] | e["staff"]) & wss)


def registry_action(kind, target):
    """The D-097 action the menu registry checks for this target (the first entry that has one), or None."""
    for e in _menu_logic().ENTRIES:
        if e["kind"] == kind and e["target"] == target and e.get("action"):
            return e["action"]
    return None


def sidebar_link_allowed(wss, kind, target, doctype_ok, page_ok, report_ok, figures_closed=False):
    """Whether the desk may draw one sidebar link for this person. Full desk (wss empty): every link but a dashboard when its figures are
    refused to him (blind count, D-036). Simple screen: a list only when its doctype is in his scope (doctype_ok), a page only when his screen
    has it and its own gate lets him in (page_ok), a report only when his menu lists it and his scope allows it (report_ok), never a
    workspace or a dashboard (refused to every simple screen), never a CLOSED_URL."""
    wss = _norm(wss)
    if kind is None:
        return True
    if not wss:
        return not (figures_closed and kind == "dashboard")
    if kind == "doctype":
        return bool(target) and bool(doctype_ok(target))
    if kind == "page":
        return bool(target) and page_allowed(wss, target) and bool(page_ok(target))
    if kind == "report":
        return bool(target) and target in staff_reports(wss) and bool(report_ok(target))
    if kind in ("workspace", "dashboard"):
        return False
    if kind == "url":
        return not closed_url(target)
    return True


def filter_sidebar(items, allowed):
    """The rows of one sidebar the person may follow, in their order: a link when allowed(row); a Section Break only when one of its links is
    kept (an empty heading is not drawn); a Spacer as it is. Returns a new list; the rows themselves are not changed."""
    out, heading = [], None
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "Section Break":
            heading = item
            continue
        if item.get("type") == "Spacer":
            out.append(item)
            continue
        if allowed(item):
            if heading is not None:
                out.append(heading)
                heading = None
            out.append(item)
    return out


def hide_rules(wss, closed_pages, workspaces, readable_slugs, figures_closed=False):
    """What the desk's script (public/js/paris_role_screens.js) hides outside the sidebar: links to these pages, workspaces (their routes),
    reports not in this list, these addresses. A page or workspace whose route is also a list the person reads is left alone (the desk opens
    the list: /desk/paris-attendance is the PARIS Attendance list). None: nothing to hide (the owner, a full desk with his figures)."""
    wss = _norm(wss)
    readable = set(readable_slugs or ())
    if wss:
        return {"pages": sorted(set(closed_pages or ()) - readable), "workspaces": sorted({slug(w) for w in workspaces or ()} - readable),
                "reports": sorted(staff_reports(wss)), "urls": list(CLOSED_URLS)}
    if figures_closed:
        return {"pages": ["dashboard-view"], "workspaces": [], "reports": None, "urls": []}
    return None


def boot_screen(simple):
    """The desk boot of a simple screen: /desk opens his own home (the apps page "desktop" is outside his screen), and the desk's search and
    notifications (pages outside his screen) are not offered."""
    return {"home_page": HOME_PAGE, "desk_settings": dict(NO_SEARCH)} if simple else {}


def strip_figures(page):
    """A workspace's widgets without the number cards and charts (for a person to whom number_card.get_result and dashboard_chart.get are
    refused: the blind count, D-036). A copy; anything that is not a workspace answer is returned as it is."""
    if not isinstance(page, dict):
        return page
    out = dict(page)
    for k in FIGURE_WIDGETS:
        if isinstance(out.get(k), dict):
            out[k] = dict(out[k], items=[])
    return out


# ---------------------------------------------------------------------------------------------------------------------------------------------
# "First day" guide per role (also in docs/features/F36.md), shown at the bottom of the screen.
GUIDE = {
    CASHIER: [
        "افتح الموبايل وادخل على البرنامج، هتلاقي شاشتك فيها زرار «شاشة البيع» بس.",
        "أول حاجة: افتح الوردية وعدّ الفلوس اللي في الدرج واكتب الرقم.",
        "البيع: امسح باركود القطعة أو اكتب الكود، اختار البائع لكل سطر، وبعدين «دفع».",
        "المرتجع: امسح باركود الفاتورة أو اكتب رقمها كامل.",
        "آخر اليوم: «قفل الوردية» وعدّ الدرج من غير ما تشوف المفروض كام، والبرنامج يقارن.",
        "أي حاجة مش ظاهرة لك مقفولة عليك من السيرفر كمان، ده طبيعي. لو محتاجها كلّم المدير.",
    ],
    MANAGER: [
        "شاشتك فيها شغل فرعك بس، والفرع مختار لوحده.",
        "الصبح: بص على «الموافقات» لو ظاهرة لك، وعلى مرتجعات وخصومات امبارح.",
        "خلال اليوم: سجّل المصروف بإيصاله من «مصروفات الفرع»، وتابع «فريق البيع».",
        "آخر اليوم: «تسليم النقدية» للمحاسب أو البنك، واتأكد إن الورديات اتقفلت.",
        "الجرد: افتح جرد جديد وسمّي اللي هيعدّوا، والفروقات الكبيرة بتروح للمالك.",
        "أي فرع تاني أو رقم على مستوى الشركة مقفول عليك، حتى لو حد بعت لك رابط.",
    ],
    KEEPER: [
        "شاشتك فيها مخزن فرعك بس.",
        "الجرد: لما المدير يسمّيك على جرد، افتحه وعدّ وسجّل الكمية اللي قدامك.",
        "التحويلات: لما بضاعة توصل من فرع تاني، أكّد الاستلام واكتب أي فرق في العدد.",
        "مش هتشوف أسعار الشراء ولا التكلفة، ولا مخازن الفروع التانية.",
    ],
    ACCOUNTANT: [
        "شاشتك فيها الحسابات: الفواتير، السندات، القيود، ودفتر الأستاذ.",
        "الصبح: استلم «تسليم النقدية» من الفروع وطابق المبلغ.",
        "راجع «مصروفات الفرع» و«الشيكات» المستحقة.",
        "آخر الشهر: «مديونيات العملاء» و«دفتر الأستاذ» للمراجعة.",
        "شاشات المخزن التفصيلية والإعدادات مش ليك، ومقفولة من السيرفر.",
    ],
    SALES: [
        "شاشتك فيها «مبيعاتي» بس: قطعك والتارجت بتاعك.",
        "الكاشير بيختار اسمك على كل سطر بتبيعه، فاتأكد إنه اختارك.",
        "لو رقمك مش مظبوط كلّم مدير الفرع.",
    ],
}
