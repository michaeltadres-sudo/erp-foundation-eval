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
              "pages": frozenset({"paris-pos"})},
    MANAGER: {"modules": frozenset(), "doctypes": COMMON_DOCTYPES | _SALE | _BRANCH_STOCK, "report_modules": frozenset(), "reports": frozenset(),
              "pages": frozenset({"paris-pos", "paris-approvals", "paris-cash-handover"})},
    KEEPER: {"modules": frozenset({"Stock"}), "doctypes": COMMON_DOCTYPES, "report_modules": frozenset({"Stock"}), "reports": frozenset(),
             "pages": frozenset()},
    ACCOUNTANT: {"modules": frozenset({"Accounts"}),
                 "doctypes": COMMON_DOCTYPES | _SALE | _BRANCH_STOCK | {"Supplier", "Supplier Group", "Purchase Order", "Employee", "Bank",
                                                                        "Bank Account", "Bank Account Type"},
                 "report_modules": frozenset({"Accounts", "Selling", "Buying", "Stock"}), "reports": frozenset(),
                 "pages": frozenset({"paris-cash-handover"})},
    SALES: {"modules": frozenset(), "doctypes": COMMON_DOCTYPES, "report_modules": frozenset(), "reports": frozenset(), "pages": frozenset()},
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
BUTTONS = [
    {"key": "pos", "for": {CASHIER, MANAGER}, "kind": "page", "target": "paris-pos", "label": "شاشة البيع", "hint": "بيع، مرتجع، وفتح وقفل الوردية"},
    {"key": "approvals", "for": {MANAGER}, "kind": "page", "target": "paris-approvals", "label": "الموافقات", "hint": "طلبات مستنية موافقتك",
     "action": ("APR-VIEW", ())},
    {"key": "handover", "for": {MANAGER, ACCOUNTANT}, "kind": "page", "target": "paris-cash-handover", "label": "تسليم النقدية",
     "hint": "تسليم واستلام فلوس الفرع"},
    {"key": "expenses", "for": {MANAGER, ACCOUNTANT}, "kind": "doctype", "target": "PARIS Branch Expense", "label": "مصروفات الفرع",
     "hint": "تسجيل مصروف بإيصال"},
    {"key": "stocktake", "for": {MANAGER, KEEPER}, "kind": "doctype", "target": "PARIS Stocktake", "label": "الجرد", "hint": "عدّ البضاعة في الفرع"},
    {"key": "transfers", "for": {KEEPER, MANAGER}, "kind": "doctype", "target": "PARIS Transfer Suggestion", "label": "تحويلات الفروع",
     "hint": "بضاعة رايحة وجاية بين الفروع"},
    {"key": "cheques", "for": {MANAGER, ACCOUNTANT}, "kind": "doctype", "target": "PARIS Cheque", "label": "الشيكات", "hint": "شيكات العملاء والموردين"},
    {"key": "team", "for": {MANAGER}, "kind": "method", "target": "paris_erp.sales_team.sales_team_report", "label": "فريق البيع",
     "hint": "قطع ومبيعات كل بائع"},
    {"key": "my_sales", "for": {SALES}, "kind": "method", "target": "paris_erp.sales_team.my_sales", "label": "مبيعاتي", "hint": "قطعك والتارجت بتاعك"},
    {"key": "invoices", "for": {ACCOUNTANT}, "kind": "doctype", "target": "Sales Invoice", "label": "فواتير المبيعات", "hint": "مراجعة الفواتير"},
    {"key": "payments", "for": {ACCOUNTANT}, "kind": "doctype", "target": "Payment Entry", "label": "سندات القبض والصرف", "hint": "تحصيل ودفع"},
    {"key": "journals", "for": {ACCOUNTANT}, "kind": "doctype", "target": "Journal Entry", "label": "قيود اليومية", "hint": "قيد يدوي"},
    {"key": "ledger", "for": {ACCOUNTANT}, "kind": "report", "target": "General Ledger", "label": "دفتر الأستاذ", "hint": "حركة أي حساب"},
    {"key": "receivable", "for": {ACCOUNTANT}, "kind": "report", "target": "Accounts Receivable", "label": "مديونيات العملاء", "hint": "مين عليه فلوس ومن إمتى"},
]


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
