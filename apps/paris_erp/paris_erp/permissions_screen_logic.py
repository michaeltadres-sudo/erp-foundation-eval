"""D-145 item 7: the owner's permissions screen, its pure parts (no Frappe): the Arabic name of every action the program checks, the groups,
the durations he chose (D-060: a week, a month, three months, a date, or no end) and the words for a decision.

G12 (PERM-UI design): one catalogue in code. tests/paris/test_group_d_permissions.py fails when a module names an action in its ACTIONS table
that has no Arabic name here, and the screen lists only the actions the modules really check."""
import datetime as _dt

# the modules whose ACTIONS table (action -> default roles) the screen reads
MODULES = ("advances", "anomaly", "approvals", "attendance", "auto_po", "bank_rec", "branch_rank", "campaigns", "cash_handover", "cheques",
           "daily_report", "damaged", "dead_stock", "deposits", "discounts", "exchange", "expenses", "month_close", "morning_summary",
           "obligations", "online_orders", "overdue", "payroll", "reconcile", "sales_team", "season_pack_logic", "shortage_claim_logic", "size_curve",
           "statement_logic", "stocktake", "supplier_score", "supplier_watch", "transfer_suggest")

# review 29 Dec (group D, finding 2): actions whose default is the person's own roles (the exchange check passes them: everyone at the till);
# actions no rule can change (the owner's morning summary: the owner alone, D-036): not offered on the screen
EVERYONE = ("EXC-EXCHANGE", "EXC-CASH-BACK")
FIXED = ("MSUM-OWNER",)

DECISIONS = ("Grant", "Ask", "Block", "Default")
SAY = {"Grant": "مسموح", "Ask": "يستأذنك", "Block": "ممنوع"}
DURATIONS = {"week": 7, "month": 30, "three_months": 90, "none": None}

GROUPS = {
    "sell": "البيع والخصم", "cash": "الفلوس والدرج", "cheque": "الشيكات والبنك", "stock": "المخزن والجرد", "buy": "المشتريات والموردين",
    "staff": "الموظفين والحضور", "reports": "التقارير والمتابعة", "online": "الأونلاين والعملاء", "close": "قفل الشهر والالتزامات",
}

# prefix of the action id -> group
_PREFIX = {
    "DISC": "sell", "EXC": "sell", "DEP": "sell", "SALES": "sell",
    "HO": "cash", "EXP": "cash", "ADV": "cash",
    "CHQ": "cheque", "BNK": "cheque", "REC": "cheque",
    "STK": "stock", "DMG": "stock", "DSA": "stock", "TRS": "stock", "SZC": "stock",
    "APO": "buy", "SUP": "buy", "SHC": "buy", "STM": "buy", "SSC": "buy", "SPK": "buy",
    "ATT": "staff", "PAY": "staff", "PROD": "staff",
    "RPT": "reports", "RANK": "reports", "MARGIN": "reports", "ANM": "reports", "MSUM": "reports", "APR": "reports",
    "OO": "online", "CAMP": "online", "OVD": "online",
    "MCL": "close", "OBL": "close",
}

LABELS = {
    # البيع والخصم
    "DISC-GIVE": "يدي خصم", "DISC-APPROVE": "يوافق على خصم فوق الحد", "DISC-FLOOR-APPROVE": "يوافق على خصم تحت أقل سعر",
    "DISC-REPORT": "يشوف تقرير الخصومات اليومي", "DISC-BO-GIVE": "يدي خصم على فاتورة من المكتب",
    "DISC-BO-APPROVE": "يوافق على خصم فاتورة المكتب فوق الحد",
    "EXC-EXCHANGE": "يعمل استبدال", "EXC-CASH-BACK": "يرجّع فرق فلوس في الاستبدال",
    "DEP-VIEW": "يشوف الحجوزات والعربون", "DEP-TAKE": "ياخد عربون ويحجز", "DEP-PICKUP": "يسلّم حجز لصاحبه", "DEP-CANCEL": "يلغي حجز",
    "DEP-REFUND-OVERRIDE": "يرجّع عربون خارج القاعدة", "DEP-CONTACT": "يكلم صاحب الحجز",
    "SALES-TEAM-SETUP": "يجهّز البيّاعين في الفرع", "SALES-TARGET-SET": "يحدد الهدف الشهري للبيّاع", "SALES-COMMISSION-SET": "يحدد عمولة البيّاع",
    "SALES-REPORT": "يشوف تقرير فريق البيع", "SALES-OWN-VIEW": "البيّاع يشوف أرقامه هو",
    # الفلوس والدرج
    "HO-VIEW": "يشوف تسليمات الفلوس", "HO-SEND": "يسلّم فلوس الفرع", "HO-RECEIVE": "يستلم فلوس متسلمة", "HO-CANCEL": "يلغي تسليم لسه ماوصلش",
    "HO-BOOK": "يسجل فرق التسليم",
    "EXP-VIEW": "يشوف مصروفات الفرع", "EXP-RECORD": "يسجل مصروف", "EXP-APPROVE": "يوافق على مصروف", "EXP-CANCEL": "يلغي مصروف اتسجل",
    "EXP-REPORT": "يشوف تقرير المصروفات الشهري", "EXP-DESK": "يفتح شاشة المصروفات", "EXP-DESK-REPORT": "يفتح تقرير المصروفات الشهري",
    "PAY-VIEW": "يشوف كشف المرتبات", "PAY-ADJ-RECORD": "يسجل مكافأة أو خصم لموظف",
    "PROD-RECORD": "يسجل قطع العمال في اليوم", "PROD-APPROVE": "يوافق على قطع العمال في اليوم",
    "ADV-VIEW": "يشوف سلف الموظفين", "ADV-REQUEST": "يطلب سلفة", "ADV-APPROVE": "يوافق على سلفة", "ADV-PAY": "يصرف سلفة",
    "ADV-DEDUCT": "يخصم سلفة من المرتب", "ADV-REVERSE": "يرجّع خصم سلفة", "ADV-CANCEL": "يلغي طلب سلفة",
    # الشيكات والبنك
    "CHQ-VIEW": "يشوف الشيكات", "CHQ-REGISTER": "يسجل شيك", "CHQ-REGISTER-BRANCH": "يسجل شيك في الفرع", "CHQ-CONFIRM": "يأكد شيك",
    "CHQ-DEPOSIT": "يودع شيك في البنك", "CHQ-CLEAR": "يأكد إن الشيك اتصرف", "CHQ-BOUNCE": "يسجل شيك راجع من البنك",
    "CHQ-RETURN": "يرجّع شيك لصاحبه",
    "BNK-VIEW": "يشوف مطابقة البنك", "BNK-UPLOAD": "يرفع كشف البنك", "BNK-REVIEW": "يراجع سطور كشف البنك", "BNK-CLEAR": "يأكد مطابقة سطر في الكشف",
    "BNK-CREATE-ENTRY": "يعمل قيد من سطر في كشف البنك",
    "REC-USE": "يستخدم مطابقة الحسابات",
    # المخزن والجرد
    "STK-OPEN": "يفتح جرد", "STK-COUNT": "يعدّ في الجرد", "STK-SUBMIT": "يسلّم الجرد", "STK-VIEW": "يشوف الجرد", "STK-REVIEW": "يشوف فروق الجرد",
    "STK-REPORT": "يشوف تقرير العجز", "STK-APPROVE-SMALL": "يوافق على جرد فرقه صغير", "STK-APPROVE-LARGE": "يوافق على جرد فرقه كبير",
    "DMG-RECORD": "يسجل قطعة تالفة", "DMG-VIEW": "يشوف التالف", "DMG-REPORT": "يشوف تقرير التالف الشهري", "DMG-DECIDE": "يقرر هيتعمل إيه في التالف",
    "DMG-WRITEOFF": "يشطب التالف", "DMG-SETTINGS": "يحدد مخزن التالف في الفرع", "DMG-NOTIFY": "يجهز رسالة للمورد عن التالف",
    "DSA-VIEW": "يشوف البضاعة الراكدة", "DSA-MARK": "يعلّم بضاعة إنها راكدة",
    "TRS-VIEW": "يشوف اقتراحات التحويل بين الفروع", "TRS-APPROVE": "يوافق على تحويل مقترح", "TRS-RUN": "يشغّل اقتراح التحويلات",
    "SZC-VIEW": "يشوف توزيع المقاسات", "SZC-SPLIT": "يقسم الكمية على المقاسات", "SZC-APPROVE": "يوافق على توزيع المقاسات",
    # المشتريات والموردين
    "APO-VIEW": "يشوف اقتراحات الشراء", "APO-DRAFT": "يعمل أمر شراء مسودة", "APO-EXCEL": "ينزّل أمر الشراء ملف إكسل",
    "SUP-ALERT-VIEW": "يشوف تنبيهات أسعار الموردين", "SUP-APPROVE-PRICE": "يوافق على سعر مورد اتغير", "SUP-MATCH-CREDIT": "يربط إشعار خصم من المورد",
    "SUP-RUN": "يشغّل فحص أسعار الموردين", "SUP-PRICE-NOTE": "يكتب ملاحظة على سعر مورد",
    "SHC-VIEW": "يشوف مطالبات النقص من الموردين", "SHC-CREATE": "يعمل مطالبة نقص", "SHC-APPROVE": "يوافق على مطالبة نقص",
    "SHC-SETTLE": "يقفل مطالبة نقص",
    "STM-VIEW": "يشوف كشف حساب المورد", "STM-GENERATE": "يعمل كشف حساب للمورد", "STM-APPROVE": "يوافق على كشف حساب المورد",
    "SSC-VIEW": "يشوف تقييم الموردين", "SSC-MARGIN": "يشوف هامش الربح في تقييم الموردين",
    "SPK-VIEW": "يشوف ملف الموسم", "SPK-GENERATE": "يعمل ملف الموسم", "SPK-APPROVE": "يوافق على ملف الموسم",
    # الموظفين والحضور
    "ATT-SELF": "يسجل حضوره هو", "ATT-STAFF-SETUP": "يجهّز الموظفين للحضور", "ATT-SHIFT-SET": "يحدد مواعيد الورديات", "ATT-CORRECT": "يصحح يوم حضور",
    "ATT-REPORT": "يشوف تقرير الحضور", "ATT-CLOSE-MONTH": "يقفل شهر الحضور",
    # التقارير والمتابعة
    "RPT-DAILY-VIEW": "يشوف تقرير اليوم", "RANK-VIEW-ALL": "يشوف ترتيب كل الفروع", "RANK-VIEW-OWN": "يشوف كارت فرعه في الترتيب",
    "MARGIN-VIEW": "يشوف هامش الربح في ترتيب الفروع", "ANM-VIEW": "يشوف تنبيهات الحركات الغريبة", "ANM-RUN": "يشغّل فحص الحركات الغريبة",
    "MSUM-OWNER": "يشوف ملخص الصبح", "APR-VIEW": "يشوف صندوق الموافقات", "APR-DECIDE": "يوافق أو يرفض من صندوق الموافقات",
    # الأونلاين والعملاء
    "OO-VIEW": "يشوف طلبات الأونلاين", "OO-REGISTER": "يسجل طلب أونلاين", "OO-STATUS": "يغير حالة طلب أونلاين", "OO-DELIVER": "يأكد تسليم طلب أونلاين",
    "OO-CONTACT": "يكلم زبون الأونلاين", "OO-REPORT": "يشوف تقرير الأونلاين", "OO-COD-VIEW": "يشوف تحصيل شركة الشحن",
    "OO-COD-UPLOAD": "يرفع كشف شركة الشحن", "OO-COD-POST": "يسجل تحصيل شركة الشحن",
    "CAMP-PREPARE": "يجهز رسالة عرض للزباين", "CAMP-VIEW-BRANCH": "يشوف عروض فرعه", "CAMP-OPTIN": "يسجل موافقة زبون على العروض",
    "CAMP-OPTOUT": "يوقف العروض عن زبون",
    "OVD-VIEW": "يشوف الآجل المتأخر", "OVD-TERMS": "يحدد مدة الآجل لزبون", "OVD-ALERT-DAYS": "يحدد أيام تنبيه الآجل",
    # قفل الشهر والالتزامات
    "MCL-VIEW": "يشوف قفل الشهر", "MCL-EXPLAIN": "يكتب سبب فرق في الشهر", "MCL-CLOSE": "يقفل الشهر", "MCL-REOPEN": "يفتح شهر مقفول",
    "OBL-VIEW": "يشوف الالتزامات (إيجار وفواتير)", "OBL-MANAGE": "يضيف أو يعدّل التزام", "OBL-MARK": "يعلّم التزام إنه اتدفع",
    "OBL-UNLINK": "يفك ربط دفعة بالتزام", "OBL-FILES": "يشوف ملفات الالتزامات",
}


def group_of(action):
    return _PREFIX.get(str(action).split("-", 1)[0], "reports")


def until(today, choice):
    """The end date of a rule: a week, a month or three months from today, no end (None), or a date after today (YYYY-MM-DD)."""
    t = _dt.date.fromisoformat(str(today)[:10])
    if choice in DURATIONS:
        days = DURATIONS[choice]
        return None if days is None else str(t + _dt.timedelta(days=days))
    try:
        d = _dt.date.fromisoformat(str(choice or ""))
    except ValueError:
        raise ValueError("the end is a week, a month, three months, no end, or a date after today") from None
    if d <= t or len(str(choice)) != 10:
        raise ValueError("the end date is after today")
    return str(d)
