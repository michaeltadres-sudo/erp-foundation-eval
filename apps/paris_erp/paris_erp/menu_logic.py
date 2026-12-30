"""MENU (Michael 24 Dec 2026: look 2 "شريط ثابت", the fixed bar, and «رجوع» on every screen; design paris-erp/menu-design.md). Pure (no Frappe),
tested by tests/paris/test_menu.py.

ONE registry, the single source of every button of the program:
- the owner home's buttons (owner_home: «شاشة البيع», «اسأل باريس», the approvals, the shortcuts),
- the staff screens' buttons (role_screens_logic.BUTTONS is built here, same order, same targets and rules),
- the fixed bar, the six doors and the reports list of every screen (paris_erp.menu.my_menu, /paris-menu, public/js/paris_nav.js).
Each entry: key, Arabic label and hint, door (and report section), target (kind + value), the permission rule that decides it (need, and the
feature's D-097 action where it has one), the screens whose menu may list it, and the staff screens whose home shows it as a button.

A button is shown ONLY when its target exists on this site and the person may already open it: paris_erp.menu.usable asks exactly what the
target itself asks (role_screens._usable for desk pages, lists, reports and methods; the phone page's own refusal() for /ask, /paris-cashflow...).
Hiding is not a permission and showing is not one either: the menu gives no access, changes no permission, and every server check stays."""

OWNER, CASHIER, MANAGER, KEEPER, ACCOUNTANT, SALES = "owner", "cashier", "branch_manager", "stock_keeper", "accountant", "salesperson"
SCREENS = (OWNER, MANAGER, ACCOUNTANT, KEEPER, CASHIER, SALES)
O, M, A, K, C, S = OWNER, MANAGER, ACCOUNTANT, KEEPER, CASHIER, SALES  # noqa: E741  (short names for the table below)

KINDS = ("page", "doctype", "report", "www", "method", "desk")
# the rule that decides each kind (paris_erp.menu.usable): never shown without it
NEED = {"page": "the desk page exists, the screen's scope has it and its roles let the person in (Page.is_permitted)",
        "doctype": "the doctype exists, the screen's scope has it and the person may read it (frappe.has_permission read)",
        "report": "the report exists, the screen's scope has it and its roles let the person in (Report.is_permitted)",
        "www": "the phone page's own gate lets the person in (its refusal() answers nothing)",
        "method": "the method is installed and whitelisted",
        "desk": "the person has the full desk (the owner, a System Manager)"}

DIRECT = "home"                 # a big button of its own (home screen, top of the menu page), not inside a door
DOORS = {
    "reports": ("التقارير", "كل الأرقام في مكان واحد"),
    "sell": ("المبيعات", "فواتير، حجوزات، أونلاين، عروض"),
    "stock": ("المخزن", "جرد، شراء، نقل، أصناف"),
    "money": ("الفلوس", "نقدية، مصروفات، شيكات"),
    "people": ("الناس", "بياعين، حضور، صلاحيات"),
    "settings": ("الإعدادات", "نسخ احتياطي، سجل، النظام الكامل"),
    "acc": ("الحسابات", "فواتير، سندات، قيود"),
}
SECTIONS = (("s", "المبيعات والفريق"), ("k", "المخزن"), ("m", "الفلوس"), ("v", "الموردين"), ("c", "الزباين"))
DOORS_OF = {OWNER: ("reports", "sell", "stock", "money", "people", "settings"), MANAGER: ("reports", "stock", "money"),
            ACCOUNTANT: ("reports", "acc", "money"), KEEPER: ("stock", "reports"), CASHIER: (), SALES: ()}
# the fixed bar on the phone (look 2): «القايمة» opens the other doors
BAR_OF = {OWNER: ("home", "pos", "reports", "ask", "menu"), MANAGER: ("home", "pos", "stock", "money", "reports"),
          ACCOUNTANT: ("home", "acc", "money", "reports"), KEEPER: ("home", "stock", "reports"), CASHIER: (), SALES: ()}
BAR_LABEL = {"home": "الرئيسية", "pos": "البيع", "ask": "اسأل باريس", "menu": "القايمة"}
HOME_OF = {OWNER: "/paris-home", None: "/desk"}
STAFF_HOME = "/desk/paris-home"
MENU_PATH = "/paris-menu"
# the owner home: its two big buttons first, then the shortcuts (the full desk last, as before)
OWNER_HOME = ("pos", "ask", "approvals", "my_team", "r_daily", "handover", "r_cash", "r_obl", "r_adv", "full_desk")


def _e(key, door, sec, kind, target, label, hint="", menu=(), staff=(), action=None, module=None):
    e = {"key": key, "door": door, "sec": sec, "kind": kind, "target": target, "label": label, "hint": hint, "need": NEED[kind],
         "menu": frozenset(menu), "staff": frozenset(staff), "action": action}
    if module:
        e["module"] = module
    return e


ENTRIES = [
    # ---- big buttons
    _e("pos", DIRECT, None, "page", "paris-pos", "شاشة البيع", "بيع، مرتجع، وفتح وقفل الوردية", (O, M, C), (C, M)),
    _e("ask", DIRECT, None, "www", "ask", "اسأل باريس", "سؤال وإجابته بالأرقام", (O, M, A), module="paris_erp.ask"),
    _e("approvals", DIRECT, None, "page", "paris-approvals", "الموافقات", "طلبات مستنية موافقتك", (O, M), (M,), action=("APR-VIEW", ())),
    _e("my_team", DIRECT, None, "page", "paris-team", "فريقك", "مديرينك بيراجعوا ويقولولك على اللي محتاجك", (O,)),      # TEAM-1 step 2
    _e("branch_desk", DIRECT, None, "page", "paris-branch-desk", "شغل الفرع", "مرتجعات وصرف مستنيين موافقتك، والجرد، والتحويلات", (O, M), (M,)),      # D-145 item 2
    _e("attendance_me", DIRECT, None, "page", "paris-attendance", "تسجيل الحضور", "حضور وانصراف", (C, S)),
    # ---- the staff screens' own buttons (role_screens_logic.BUTTONS), also in the doors
    _e("handover", "money", None, "page", "paris-cash-handover", "تسليم النقدية", "تسليم واستلام فلوس الفرع", (O, M, A), (M, A)),
    _e("expenses", "money", None, "doctype", "PARIS Branch Expense", "مصروفات الفرع", "تسجيل مصروف بإيصال", (O, M, A), (M, A)),
    _e("stocktake", "stock", None, "doctype", "PARIS Stocktake", "الجرد", "عدّ البضاعة في الفرع", (O, M, K), (M, K)),
    # design defect 3: the list is empty when the feature's own TRS-VIEW rule blocks the person (owner only by default): hidden then
    _e("transfers", "stock", None, "doctype", "PARIS Transfer Suggestion", "تحويلات الفروع", "بضاعة رايحة وجاية بين الفروع", (O, M, K), (K, M),
       action=("TRS-VIEW", ())),
    _e("cheques", "money", None, "doctype", "PARIS Cheque", "الشيكات", "شيكات العملاء والموردين", (O, M, A), (M, A)),
    _e("team", None, None, "method", "paris_erp.sales_team.sales_team_report", "فريق البيع", "قطع ومبيعات كل بائع", (), (M,)),
    _e("my_sales", None, None, "method", "paris_erp.sales_team.my_sales", "مبيعاتي", "قطعك والتارجت بتاعك", (), (S,)),
    _e("invoices", "acc", None, "doctype", "Sales Invoice", "فواتير المبيعات", "مراجعة الفواتير", (A,), (A,)),
    _e("payments", "acc", None, "doctype", "Payment Entry", "سندات القبض والصرف", "تحصيل ودفع", (A,), (A,)),
    _e("journals", "acc", None, "doctype", "Journal Entry", "قيود اليومية", "قيد يدوي", (A,), (A,)),
    _e("ledger", None, None, "report", "General Ledger", "دفتر الأستاذ", "حركة أي حساب", (), (A,)),
    _e("receivable", None, None, "report", "Accounts Receivable", "مديونيات العملاء", "مين عليه فلوس ومن إمتى", (), (A,)),
    # ---- المبيعات
    _e("sales_invoices", "sell", None, "doctype", "Sales Invoice", "فواتير البيع", "كل فواتير الفروع", (O,)),
    _e("deposits", "sell", None, "doctype", "PARIS Deposit", "حجز بعربون", "مين حاجز إيه ودفع كام", (O,)),
    _e("online", "sell", None, "doctype", "PARIS Online Order", "الطلبات الأونلاين", "طلبات فيسبوك وإنستجرام وتيك توك", (O,)),
    _e("campaigns", "sell", None, "page", "paris-campaigns", "الحملات والعروض", "عرض جديد لزباينك", (O,)),
    _e("customers", "sell", None, "doctype", "Customer", "الزباين", "", (O,)),
    _e("gift_cards", "sell", None, "doctype", "PARIS Gift Card", "كروت الهدايا", "", (O,)),
    _e("promotions", "sell", None, "doctype", "PARIS Promotion", "عروض الكاشير", "خصم أوتوماتيك على أصناف أو مجموعات لأيام", (O,)),      # D-146
    # ---- المخزن
    _e("stocktake_phone", "stock", None, "www", "stocktake", "عدّ الجرد بالموبايل", "امسح الباركود وعدّ", (O, M, K), module="paris_erp.stocktake_page"),
    _e("purchase_invoices", "stock", None, "doctype", "Purchase Invoice", "فواتير الشراء", "بضاعة جاية من المورد", (O,)),
    _e("purchase_orders", "stock", None, "doctype", "Purchase Order", "أوامر الشراء", "", (O,)),
    _e("goods_receiving", "stock", None, "page", "paris-goods-receiving", "استلام بضاعة", "اللي وصل من المورد بالعدد بس", (O, M, K)),      # D-145 item 3
    _e("margin_pricing", "stock", None, "page", "paris-margin-pricing", "تسعير بنسبة ربح", "سعّر فاتورة شراء بنسبة ربح على التكلفة", (O,)),      # D-146
    _e("price_labels", "stock", None, "page", "paris-price-labels", "ملصقات السعر الجديد", "اطبع ملصق لكل قطعة سعرها اتغير", (O, M)),      # D-146
    _e("damaged", "stock", None, "page", "paris-damaged", "تسجيل تالف", "قطعة فيها عيب أو اتكسرت", (O, M)),
    _e("items", "stock", None, "doctype", "Item", "الأصناف والأسعار", "", (O,)),
    # ---- الفلوس
    _e("payments_all", "money", None, "doctype", "Payment Entry", "سند قبض أو دفع", "", (O,)),
    _e("advances", "money", None, "www", "paris-advances", "سلف الموظفين", "مين واخد سلفة وفاضل عليه كام", (O, A), module="paris_erp.advances"),
    _e("obligations", "money", None, "www", "paris-obligations", "الالتزامات الثابتة", "الإيجار والتأمينات والعقود", (O,), module="paris_erp.obligations"),
    _e("cashflow", "money", None, "www", "paris-cashflow", "توقع الكاش 30 يوم", "هيبقى معاك كام بعد شهر", (O,), module="paris_erp.cashflow"),
    # ---- الناس
    _e("sales_people", "people", None, "doctype", "Sales Person", "البياعين", "", (O,)),
    _e("targets", "people", None, "doctype", "PARIS Sales Target", "التارجت", "تارجت كل بياع في الشهر", (O,)),
    _e("attendance", "people", None, "page", "paris-attendance", "الحضور والورديات", "", (O,)),
    _e("production", "people", None, "page", "paris-production", "قطع العمال اليومية", "المشرف يسجّل قطع كل عامل، والمدير يوافق", (O,)),      # PIECE-2
    _e("users", "people", None, "doctype", "User", "المستخدمين", "", (O,)),
    _e("permissions", "people", None, "page", "paris-permissions", "الصلاحيات", "مين يقدر يعمل إيه", (O,)),      # D-145 item 7: the phone screen
    # ---- الإعدادات
    _e("settings", "settings", None, "doctype", "PARIS Settings", "إعدادات باريس", "", (O,)),
    _e("backups", "settings", None, "doctype", "PARIS Backup Run", "النسخ الاحتياطي", "", (O,)),
    _e("audit", "settings", None, "doctype", "PARIS Audit Log", "سجل الحركات", "مين عمل إيه وإمتى", (O,)),
    _e("import", "settings", None, "doctype", "PARIS Import Run", "نقل البيانات من برنامج تاني", "", (O,)),
    _e("full_desk", "settings", None, "desk", "/desk", "النظام الكامل (ERPNext)", "كل شاشات البرنامج الأصلي", (O,)),
    # ---- التقارير. Not listed (proven in the owner lab, 24 Dec): «الحركات الغريبة» (PARIS Anomaly) and «تغيّر أسعار الموردين» (PARIS Supplier
    # Alert) are read-only doctypes, which the desk cannot open as a list by address (Page missing / [ROLE_SCOPE]); their figures stay on the
    # owner home's alerts and in «اسأل باريس». ERPNext's Profit and Loss, Balance Sheet and Accounts Payable are the owner's only here: for the
    # accountant they open but their filters are refused by his screen's scope (Accounting Dimension, Party Type), and widening that scope is a
    # permission change for the owner to decide.
    # ---- التقارير: المبيعات والفريق
    _e("r_daily", "reports", "s", "page", "paris-daily-report", "التقرير اليومي", "باع كام كل فرع النهارده", (O, M)),
    _e("r_morning", "reports", "s", "page", "paris-morning-summary", "ملخص الصباح", "أرقام امبارح في رسالة واحدة", (O,)),
    _e("r_hours", "reports", "s", "page", "paris-sales-hours", "البيع بالساعة", "أكتر ساعة بيع، والبيع كل يوم", (O,)),      # D-146
    _e("r_rank", "reports", "s", "page", "paris-branch-rank", "ترتيب الفروع", "مين الأول ومين الأخير الشهر ده", (O, M)),
    _e("r_exc", "reports", "s", "doctype", "PARIS Exceptions Digest", "تقرير الاستثناءات اليومي", "", (O,)),
    _e("r_att", "reports", "s", "page", "paris-attendance", "كشف الحضور", "مين حضر ومين اتأخر ومين غاب", (O, M, A)),
    # المخزن
    _e("r_season", "reports", "k", "report", "PARIS Season Sell-Through", "بيع الموسم", "اتباع كام في المية من بضاعة الموسم", (O, A)),
    _e("r_dmg", "reports", "k", "page", "paris-damaged", "البضاعة التالفة", "إيه اللي تلف وخسّر كام", (O, M, A)),
    _e("r_trs", "reports", "k", "doctype", "PARIS Transfer Suggestion", "اقتراحات النقل بين الفروع", "بضاعة واقفة في فرع ومطلوبة في فرع تاني", (O,),
       action=("TRS-VIEW", ())),
    _e("r_sb", "reports", "k", "report", "Stock Balance", "رصيد المخزن", "عندك كام قطعة من كل صنف", (O, A)),
    _e("r_sl", "reports", "k", "report", "Stock Ledger", "حركة صنف", "الصنف دخل إمتى وخرج إمتى", (O, A)),
    # الفلوس
    _e("r_cash", "reports", "m", "www", "paris-cashflow", "توقع الكاش 30 يوم", "هيبقى معاك كام بعد شهر، وأقل يوم إمتى", (O,), module="paris_erp.cashflow"),
    _e("r_exp", "reports", "m", "report", "PARIS Monthly Branch Expenses", "مصروفات الفروع", "كل فرع صرف كام وعلى إيه", (O, M, A)),
    _e("r_budget", "reports", "m", "doctype", "PARIS Expense Budget", "ميزانية مصروفات الفروع", "كل فرع يصرف لحد كام في الشهر", (O,)),      # D-146
    _e("r_due", "reports", "m", "report", "PARIS Overdue Receivables", "المديونيات المتأخرة", "مين عليه فلوس وبقاله قد إيه", (O, A)),
    _e("r_chq", "reports", "m", "doctype", "PARIS Cheque", "الشيكات المستحقة", "أنهي شيك قرب معاده", (O, M, A)),
    _e("r_obl", "reports", "m", "www", "paris-obligations", "الالتزامات الثابتة", "الإيجار والتأمينات ومعاد كل واحد", (O,), module="paris_erp.obligations"),
    _e("r_pay", "reports", "m", "page", "paris-payroll", "كشف المرتبات", "المرتب والعمولة والمكافآت والخصومات لكل موظف", (O, A, M)),      # D-146
    _e("r_adv", "reports", "m", "www", "paris-advances", "سلف الموظفين", "مين واخد سلفة وفاضل عليه كام", (O, A), module="paris_erp.advances"),
    _e("r_bank", "reports", "m", "doctype", "PARIS Bank Statement", "مطابقة البنك", "كشف البنك قصاد دفاترنا", (O, A)),
    _e("r_rec", "reports", "m", "doctype", "PARIS Reconciliation", "مطابقة كشف عميل أو مورد", "", (O, A)),
    _e("r_close", "reports", "m", "page", "paris-month-close", "إقفال الشهر", "إيه اللي ناقص قبل ما تقفل الشهر", (O, M, A)),
    _e("r_ho", "reports", "m", "page", "paris-cash-handover", "فروق تسليم النقدية", "اتسلم كام ناقص أو زيادة", (O, M, A)),
    _e("r_pl", "reports", "m", "report", "Profit and Loss Statement", "المكسب والخسارة", "كسبت ولا خسرت بعد كل المصاريف", (O,)),
    _e("r_bs", "reports", "m", "report", "Balance Sheet", "الميزانية", "عندك إيه وعليك إيه", (O,)),
    _e("r_tb", "reports", "m", "report", "Trial Balance", "ميزان المراجعة", "رصيد كل حساب", (O, A)),
    _e("r_gl", "reports", "m", "report", "General Ledger", "دفتر الأستاذ", "كل حركة على أي حساب", (O, A)),
    # الموردين
    _e("r_claim", "reports", "v", "report", "PARIS Supplier Claim", "مطالبات الموردين", "ليك كام عند المورد", (O, A)),
    _e("r_short", "reports", "v", "doctype", "PARIS Shortage Claim", "البضاعة الناقصة من المورد", "", (O,)),
    _e("r_ap", "reports", "v", "report", "Accounts Payable", "مستحقات الموردين", "عليك كام لكل مورد", (O,)),
    # الزباين
    _e("r_camp", "reports", "c", "page", "paris-campaigns", "الحملات", "العرض وصل لكام زبون وكام اشترى", (O,)),
    _e("r_stm", "reports", "c", "doctype", "PARIS Statement Batch", "كشوف حساب عملاء الجملة", "", (O, A)),
    _e("r_online", "reports", "c", "doctype", "PARIS Online Order", "الأونلاين", "كل قناة جابت كام طلب", (O, M, A)),
    _e("r_dep", "reports", "c", "doctype", "PARIS Deposit", "الحجوزات والعربون", "مين حاجز إيه ومعاده إمتى", (O, M, A)),
]
BY_KEY = {e["key"]: e for e in ENTRIES}
# the staff screens' buttons, in the order the screens always had them
STAFF_ORDER = ("pos", "approvals", "handover", "expenses", "stocktake", "transfers", "cheques", "team", "my_sales", "invoices", "payments",
               "journals", "ledger", "receivable")


def _quote(s):
    from urllib.parse import quote

    return quote(s, safe="-_.~")


def url_of(e):
    """The same-site address of an entry's target (None for a method: its answer is shown on the staff screen)."""
    k, t = e["kind"], e["target"]
    if k == "page":
        return "/desk/" + _quote(t)
    if k == "doctype":
        return "/desk/" + _quote(t.lower().replace(" ", "-"))
    if k == "report":
        return "/desk/query-report/" + _quote(t)
    if k == "www":
        return "/" + _quote(t)
    if k == "desk":
        return "/desk"
    return None


def door_url(door=None):
    return MENU_PATH + (f"?door={door}" if door else "")


def staff_buttons():
    """role_screens_logic.BUTTONS: the staff screens' buttons (same shape, order, targets, labels and rules as before)."""
    out = []
    for k in STAFF_ORDER:
        e = BY_KEY[k]
        b = {"key": k, "for": set(e["staff"]), "kind": e["kind"], "target": e["target"], "label": e["label"], "hint": e["hint"]}
        if e["action"]:
            b["action"] = e["action"]
        out.append(b)
    return out


def _screens(screen):
    if screen is None:
        return ()
    if isinstance(screen, str):
        return (screen,)
    return tuple(s for s in screen if s in SCREENS)


def home_of(screen):
    ss = _screens(screen)
    if not ss:
        return HOME_OF[None]
    return HOME_OF.get(ss[0], STAFF_HOME)


def menu_for(screen, usable):
    """What one person's menu shows. screen: one screen or the screens a person holds (their menus add up; the first one's bar); usable(entry)
    is asked only for entries his screens may list, and decides (exists + may be opened). Nothing here grants anything."""
    ss = _screens(screen)
    entries = [e for e in ENTRIES if e["menu"] & set(ss) and usable(e)]
    out_entries = [{"k": e["key"], "l": e["label"], "h": e["hint"], "door": e["door"], "sec": e["sec"], "u": url_of(e)} for e in entries]
    doors, seen = [], set()
    for s in ss:
        for d in DOORS_OF.get(s, ()):
            n = sum(1 for e in entries if e["door"] == d)
            if d in seen or not n:
                continue
            seen.add(d)
            doors.append({"k": d, "l": DOORS[d][0], "h": DOORS[d][1], "u": door_url(d), "n": n})
    direct = [{"k": e["k"], "l": e["l"], "h": e["h"], "u": e["u"]} for e in out_entries if e["door"] == DIRECT]
    home = home_of(ss)
    bar = []
    keys = {e["key"] for e in entries}
    for b in (BAR_OF.get(ss[0], ()) if ss else ()):
        if b == "home":
            bar.append({"k": b, "l": BAR_LABEL[b], "u": home})
        elif b in ("pos", "ask"):
            if b in keys:
                bar.append({"k": b, "l": BAR_LABEL[b], "u": url_of(BY_KEY[b])})
        elif b == "menu":
            if doors:
                bar.append({"k": b, "l": BAR_LABEL[b], "u": door_url()})
        elif b in seen:
            bar.append({"k": b, "l": DOORS[b][0], "u": door_url(b)})
    if len(bar) < 2:
        bar = []                    # a bar with the home button alone is no bar
    return {"screen": ss[0] if ss else None, "home": home, "bar": bar, "doors": doors, "entries": out_entries, "direct": direct}


def home_actions(usable):
    """The owner home's buttons, from the registry: {"k", "l", "u"} of the owner's entries that may be opened (the full desk is "desk")."""
    out = []
    for k in OWNER_HOME:
        e = BY_KEY[k]
        if OWNER in e["menu"] and usable(e):
            out.append({"k": "desk" if k == "full_desk" else k, "l": e["label"], "u": url_of(e)})
    return out
