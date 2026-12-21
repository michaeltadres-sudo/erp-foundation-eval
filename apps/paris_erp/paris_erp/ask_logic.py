"""PAI-1 "اسأل باريس" stage 1 (D-123): the Arabic answers, built from templates. Pure Python (no Frappe), tested in tests/paris/test_ask_logic.py.

Every answer is {"text", "figures": [{"label", "value"}]}. The numbers in the text are the very strings of the figures (format_money / format_count),
so a figure and the sentence can never disagree, and stage 2 (PAI-2) can check a model's sentence against the figures. No answer carries a
person's name except the customer names of the overdue list (the owner's own collection list); an anomaly never names who did it. A cost
figure (margin, purchase value) appears only when the feature itself returned it to this viewer."""

CURRENCY = "ج.م"
TOP = 3                     # how many lines an answer lists by name (the rest is counted)

# (id, Arabic title, needs_branch, link): the fixed list of questions. needs_branch: the page offers the branch picker.
QUESTIONS = (
    ("sales_today", "مبيعات النهارده", True, "/app/paris-daily-report"),
    ("reorder", "النواقص واقتراحات الشراء", True, None),
    ("overdue", "العملاء المتأخرين في الدفع", True, None),
    ("branch_rank", "ترتيب الفروع الشهر ده", True, "/app/paris-branch-rank"),
    ("dead_stock", "البضاعة الراكدة", True, None),
    ("cashflow", "توقع الكاش ٣٠ يوم", False, "/paris-cashflow"),
    ("anomalies", "الحاجات الغريبة (آخر ٧ أيام)", True, None),
    ("approvals", "الموافقات المستنية", True, "/app/paris-approvals"),
    ("margin", "هامش الربح الأسبوع ده", True, None),
    ("sales_compare", "مقارنة المبيعات بالفترة اللي فاتت", True, "/app/paris-daily-report"),     # Michael, 18 Dec 2026
    ("where_now", "إحنا فين دلوقتي؟", True, None),                                            # Michael, 19 Dec 2026
    ("avg_invoice", "متوسط الفاتورة والقطع في الفاتورة", True, "/app/paris-daily-report"),    # Michael, 18-19 Dec 2026 (PAI-3)
    ("cash_today", "الخزنة والمصروفات النهارده", True, None),                                 # Michael, 18-19 Dec 2026 (PAI-3)
    ("supplier_dues", "مستحقات الموردين الأسبوع ده", False, None),                            # Michael, 18-19 Dec 2026 (PAI-4)
    ("transfer_suggest", "اقتراحات التحويل بين الفروع", True, None),                          # Michael, 18-19 Dec 2026 (PAI-4)
    ("top_sellers", "الأكتر والأقل مبيعًا", True, None),                                      # Michael, 18-19 Dec 2026 (PAI-4)
    ("branch_target", "هدف الفرع قصاد المحقق", True, "/app/paris-branch-target"),             # Michael, 18-19 Dec 2026 (PBT)
    ("customer_statement", "كشف حساب عميل", False, None),                                      # PAI-3b: D-136, Michael 21 Dec 2026
    ("supplier_statement", "كشف حساب مورد", False, None),
    ("no_sales", "أصناف عليها رصيد ومتباعتش", True, None),
    ("salesperson_target", "البياعين قصاد التارجت", True, None),
)
IDS = tuple(q[0] for q in QUESTIONS)
# keys that name a purchase cost: an answer may carry them only when the feature gave them (checked by tests and by assert_shape)
COST_WORDS = ("cost", "fifo", "margin", "purchase", "valuation")


def question(qid):
    for q in QUESTIONS:
        if q[0] == qid:
            return {"id": q[0], "title": q[1], "needs_branch": q[2], "link": q[3]}
    raise ValueError("unknown question")


def _num(x):
    try:
        v = float(x or 0)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if v != v else v          # NaN -> 0


def format_money(x):
    v = round(_num(x), 2)
    if v == int(v):
        s = f"{abs(int(v)):,}"
    else:
        s = f"{abs(v):,.2f}"
    return f"{'-' if v < 0 else ''}{s} {CURRENCY}"


def format_count(x):
    return f"{int(round(_num(x))):,}"


def format_pct(x):
    v = round(_num(x), 1)
    return f"{v:g}%"


def format_ratio(x):
    """A plain number with one decimal at most (pieces per invoice): 2.5, 3, 1,234.5. No % sign, no currency."""
    v = round(_num(x), 1)
    if v == int(v):
        return f"{int(v):,}"
    return f"{v:,.1f}"


def _fig(label, value):
    return {"label": str(label), "value": str(value)}


def _label(branch, labels):
    return (labels or {}).get(branch) or branch or "-"


def _answer(text, figures):
    return {"text": text, "figures": figures}


# ---------------------------------------------------------------- one builder per question
def sales_today(reports, labels=None):
    """reports: the daily report's per-branch reports ({"branch", "sales": {"count", "net_total", ...}})."""
    if not reports:
        return _answer("مفيش فروع تقدر تشوف مبيعاتها.", [])
    figs, total, count = [], 0.0, 0
    for r in reports:
        s = r.get("sales") or {}
        total += _num(s.get("net_total"))
        count += int(_num(s.get("count")))
        figs.append(_fig(_label(r.get("branch"), labels), format_money(s.get("net_total"))))
    t, c = format_money(total), format_count(count)
    if len(reports) > 1:
        figs.insert(0, _fig("الإجمالي", t))
        figs.append(_fig("عدد الفروع", format_count(len(reports))))
        text = f"صافي مبيعات النهارده في {format_count(len(reports))} فروع {t} من {c} فاتورة."
    else:
        text = f"صافي مبيعات النهارده في {_label(reports[0].get('branch'), labels)} {t} من {c} فاتورة."
    figs.append(_fig("عدد الفواتير", c))
    return _answer(text, figs)


def reorder_chain(suppliers):
    """auto_po chain view: suppliers [{supplier, lines, qty, at_reorder_point, amount (cost readers only)}]."""
    rows = [s for s in (suppliers or []) if _num(s.get("qty")) > 0]
    if not rows:
        return _answer("مفيش اقتراحات شراء دلوقتي.", [])
    qty = sum(_num(s.get("qty")) for s in rows)
    lines = sum(int(_num(s.get("lines"))) for s in rows)
    figs = [_fig("عدد الموردين", format_count(len(rows))), _fig("عدد الأصناف", format_count(lines)), _fig("إجمالي القطع المقترحة", format_count(qty))]
    text = f"فيه {format_count(lines)} صنف محتاجين طلب شراء من {format_count(len(rows))} مورد، بإجمالي {format_count(qty)} قطعة."
    if all("amount" in s for s in rows):
        amt = format_money(sum(_num(s.get("amount")) for s in rows))
        figs.append(_fig("القيمة التقريبية", amt))
        text += f" القيمة التقريبية {amt}."
    for s in sorted(rows, key=lambda s: -_num(s.get("qty")))[:TOP]:
        figs.append(_fig(s.get("supplier") or "-", f"{format_count(s.get('qty'))} قطعة"))
    return _answer(text, figs)


def reorder_branches(rows, labels=None):
    """auto_po branch view: branch_rows [{item_code, branch, need, ...}] (no cost)."""
    need = [r for r in (rows or []) if _num(r.get("need")) > 0]
    if not need:
        return _answer("مفيش نواقص محتاجة طلب دلوقتي.", [])
    qty = sum(_num(r.get("need")) for r in need)
    figs = [_fig("عدد الأصناف الناقصة", format_count(len(need))), _fig("القطع المطلوبة", format_count(qty))]
    per = {}
    for r in need:
        per[r.get("branch")] = per.get(r.get("branch"), 0) + _num(r.get("need"))
    for b, q in sorted(per.items(), key=lambda x: -x[1]):
        figs.append(_fig(_label(b, labels), f"{format_count(q)} قطعة"))
    text = f"فيه {format_count(len(need))} صنف ناقص محتاجين {format_count(qty)} قطعة."
    return _answer(text, figs)


def overdue(rows):
    """overdue list rows [{customer_name, overdue_amount, max_days_overdue, ...}]."""
    rows = [r for r in (rows or []) if _num(r.get("overdue_amount")) > 0]
    if not rows:
        return _answer("مفيش عملاء متأخرين في الدفع.", [])
    total = format_money(sum(_num(r.get("overdue_amount")) for r in rows))
    n = format_count(len(rows))
    oldest = format_count(max(_num(r.get("max_days_overdue")) for r in rows))
    figs = [_fig("عدد العملاء", n), _fig("إجمالي المتأخر", total), _fig("أقدم تأخير (يوم)", oldest)]
    for r in sorted(rows, key=lambda r: -_num(r.get("overdue_amount")))[:TOP]:
        figs.append(_fig(r.get("customer_name") or r.get("customer") or "-", format_money(r.get("overdue_amount"))))
    text = f"فيه {n} عميل متأخرين في الدفع بإجمالي {total}، وأقدم تأخير {oldest} يوم."
    return _answer(text, figs)


def branch_rank(rows, labels=None, chain=True):
    """branch ranking rows [{branch, position, n, summary}] (a manager: his own rows only)."""
    rows = sorted(rows or [], key=lambda r: (int(_num(r.get("position"))), str(r.get("branch"))))
    if not rows:
        return _answer("مفيش ترتيب للفروع لسه الشهر ده.", [])
    n = format_count(rows[0].get("n") or len(rows))
    figs = [_fig(_label(r.get("branch"), labels), f"المركز {format_count(r.get('position'))} من {n}") for r in rows]
    if chain and len(rows) > 1:
        text = f"الأول الشهر ده {_label(rows[0].get('branch'), labels)}، والأخير {_label(rows[-1].get('branch'), labels)}، من {n} فروع."
    else:
        r = rows[0]
        text = f"{_label(r.get('branch'), labels)} في المركز {format_count(r.get('position'))} من {n} فروع."
    return _answer(text, figs)


def dead_stock(rows, labels=None):
    """dead stock rows [{branch, qty, reason, fifo_value (cost readers only)}]."""
    rows = rows or []
    if not rows:
        return _answer("مفيش بضاعة راكدة دلوقتي.", [])
    qty = sum(_num(r.get("qty")) for r in rows)
    figs = [_fig("عدد الأصناف", format_count(len(rows))), _fig("إجمالي القطع", format_count(qty))]
    text = f"فيه {format_count(len(rows))} صنف راكد بإجمالي {format_count(qty)} قطعة."
    if rows and all("fifo_value" in r for r in rows):
        v = format_money(sum(_num(r.get("fifo_value")) for r in rows))
        figs.append(_fig("قيمتها بالتكلفة", v))
        text += f" قيمتها بالتكلفة {v}."
    per = {}
    for r in rows:
        per[r.get("branch")] = per.get(r.get("branch"), 0) + _num(r.get("qty"))
    for b, q in sorted(per.items(), key=lambda x: -x[1])[:TOP]:
        figs.append(_fig(_label(b, labels), f"{format_count(q)} قطعة"))
    return _answer(text, figs)


def cashflow(companies):
    """cash forecast companies [{company, lowest {date, balance}, end_balance, below, first_below, warning}]."""
    if not companies:
        return _answer("مفيش شركات في التوقع.", [])
    figs, parts = [], []
    for c in companies:
        name = c.get("company") or "-"
        low = c.get("lowest") or {}
        end = format_money(c.get("end_balance"))
        lowest = format_money(low.get("balance"))
        figs.append(_fig(f"{name}: الرصيد بعد ٣٠ يوم", end))
        figs.append(_fig(f"{name}: أقل رصيد", f"{lowest} يوم {low.get('date') or '-'}"))
        part = f"{name}: الرصيد المتوقع بعد ٣٠ يوم {end}، وأقل رصيد {lowest} يوم {low.get('date') or '-'}"
        if c.get("below"):
            figs.append(_fig(f"{name}: أول يوم تحت الحد الأدنى", c.get("first_below") or "-"))
            part += f"، وهينزل تحت الحد الأدنى يوم {c.get('first_below') or '-'}"
        parts.append(part + ".")
    return _answer(" ".join(parts), figs)


def anomalies(rows, labels=None):
    """anomaly rows [{rule_label, branch, ...}]: counted per kind and branch, never who did it."""
    rows = rows or []
    if not rows:
        return _answer("مفيش حاجات غريبة اتسجلت في آخر أسبوع.", [])
    per = {}
    for r in rows:
        k = r.get("rule_label") or r.get("rule") or "-"
        per[k] = per.get(k, 0) + 1
    figs = [_fig("الإجمالي", format_count(len(rows)))] + [_fig(k, format_count(v)) for k, v in sorted(per.items(), key=lambda x: -x[1])]
    br = {}
    for r in rows:
        br[r.get("branch")] = br.get(r.get("branch"), 0) + 1
    top = max(br.items(), key=lambda x: (x[1], str(x[0])))
    figs.append(_fig(f"في {_label(top[0], labels)}", format_count(top[1])))
    text = f"اتسجل {format_count(len(rows))} حاجة غريبة في آخر أسبوع، أكترها في {_label(top[0], labels)} ({format_count(top[1])})."
    return _answer(text, figs)


def approvals(items):
    """approvals inbox items [{label, amount, age_hours, ...}]."""
    items = items or []
    if not items:
        return _answer("مفيش موافقات مستنياك.", [])
    per = {}
    for i in items:
        k = i.get("label") or i.get("source") or "-"
        per[k] = per.get(k, 0) + 1
    oldest = format_count(max(_num(i.get("age_hours")) for i in items))
    figs = [_fig("الإجمالي", format_count(len(items))), _fig("أقدم طلب (ساعة)", oldest)]
    figs += [_fig(k, format_count(v)) for k, v in sorted(per.items(), key=lambda x: -x[1])]
    text = f"فيه {format_count(len(items))} موافقة مستنية، أقدمها من {oldest} ساعة."
    return _answer(text, figs)


def margin(rep):
    """the gross margin report {totals {sales, margin, margin_pct}, prev_totals, flagged}."""
    t = (rep or {}).get("totals") or {}
    if not _num(t.get("sales")):
        return _answer("مفيش مبيعات الأسبوع ده لسه عشان نحسب الهامش.", [])
    sales, mg, pct = format_money(t.get("sales")), format_money(t.get("margin")), format_pct(t.get("margin_pct"))
    figs = [_fig("المبيعات", sales), _fig("هامش الربح", mg), _fig("نسبة الهامش", pct)]
    text = f"مبيعات الأسبوع ده {sales} وهامش الربح {mg} يعني {pct}."
    p = (rep or {}).get("prev_totals") or {}
    if _num(p.get("sales")):
        pp = format_pct(p.get("margin_pct"))
        figs.append(_fig("نسبة الهامش الأسبوع اللي فات", pp))
        text += f" الأسبوع اللي فات كانت {pp}."
    flagged = (rep or {}).get("flagged") or []
    if flagged:
        figs.append(_fig("أصناف محتاجة مراجعة", format_count(len(flagged))))
        text += f" فيه {format_count(len(flagged))} صنف محتاجين مراجعة."
    return _answer(text, figs)


# ---------------------------------------------------------------- the tenth question (Michael, 18 Dec 2026): net sales against the period before
WEEK_START = 5          # Saturday (Monday = 0): the week of the shops
PERIODS = (             # key, now, the same days before (figure label), the period before (sentence), short word (branch line)
    ("day", "النهارده", "امبارح", "امبارح", "النهارده"),
    ("wday", "", "نفس اليوم الأسبوع اللي فات", "نفس اليوم الأسبوع اللي فات", "نفس اليوم"),     # Michael 19 Dec: no figure of its own for today
    ("week", "الأسبوع ده", "نفس الأيام من الأسبوع اللي فات", "لنفس الأيام من الأسبوع اللي فات", "الأسبوع"),
    ("month", "الشهر ده", "نفس الأيام من الشهر اللي فات", "لنفس الأيام من الشهر اللي فات", "الشهر"),
    ("year", "السنة دي", "نفس الأيام من السنة اللي فاتت", "لنفس الأيام من السنة اللي فاتت", "السنة"),
)


def _back_months(d, n):
    import calendar
    import datetime

    y, m = d.year, d.month - n
    while m < 1:
        m += 12
        y -= 1
    return datetime.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def compare_periods(today):
    """[{key, now, prev_label, prev_words, short, cur: (start, end), prev: (start, end)}]: so far in this day / week (from Saturday) / month /
    year, against the same number of days of the one before (cut at the end of a shorter month, 28 February for a leap day)."""
    import datetime

    one = datetime.timedelta(days=1)
    ws = today - datetime.timedelta(days=(today.weekday() - WEEK_START) % 7)
    m1 = today.replace(day=1)
    pm1 = _back_months(m1, 1)
    pm_end = _back_months(today, 1)
    y1 = today.replace(month=1, day=1)
    py_end = today.replace(year=today.year - 1, day=28) if (today.month, today.day) == (2, 29) else today.replace(year=today.year - 1)
    spans = {"day": ((today, today), (today - one, today - one)), "wday": ((today, today), (today - 7 * one, today - 7 * one)), "week": ((ws, today), (ws - 7 * one, today - 7 * one)),
             "month": ((m1, today), (pm1, pm_end if pm_end.month == pm1.month else pm1)),
             "year": ((y1, today), (y1.replace(year=y1.year - 1), py_end))}
    return [{"key": k, "now": now, "prev_label": pl, "prev_words": pw, "short": sh, "cur": spans[k][0], "prev": spans[k][1]}
            for k, now, pl, pw, sh in PERIODS]


def change_text(cur, prev):
    cur, prev = _num(cur), _num(prev)
    if not prev:
        return "جديد" if cur else "-"
    pct = (cur - prev) / abs(prev) * 100
    return f"{'+' if pct >= 0 else '-'}{format_pct(abs(pct))}"


def sales_compare(totals, per_branch=None, labels=None):
    """totals {key: (current, before)} net sales; per_branch {branch: {key: (current, before)}}: a line per branch when there are two or more."""
    figs, parts = [], []
    for k, now, pl, pw, _sh in PERIODS:
        cur, prev = (totals or {}).get(k) or (0, 0)
        c, p, ch = format_money(cur), format_money(prev), change_text(cur, prev)
        if not now:          # today against the same weekday last week: today's own figure is already there
            figs += [_fig(pl, p), _fig(f"التغيير عن {pw}", ch)]
            parts.append(f"وقدام {p} {pw}" + (f" ({ch})" if ch != "-" else "") + ".")
            continue
        figs += [_fig(now, c), _fig(pl, p), _fig(f"التغيير عن {pw.replace('لنفس الأيام من ', '')}", ch)]
        parts.append(f"{now} {c} مقابل {p} {pw}" + (f" ({ch})" if ch != "-" else "") + ".")
    branches = per_branch or {}
    if len(branches) > 1:
        for b in sorted(branches, key=lambda b: _label(b, labels)):
            v = branches[b] or {}
            figs.append(_fig(_label(b, labels), " · ".join(f"{sh} {change_text(*(v.get(k) or (0, 0)))}" for k, _n, _pl, _pw, sh in PERIODS)))
    return _answer(" ".join(parts), figs)


# ---------------------------------------------------------------- "إحنا فين دلوقتي؟" (Michael, 19 Dec 2026): the overall picture
STATUS_WORDS = {"good": "كويس", "watch": "محتاج متابعة", "problem": "فيه مشكلة"}
DROP_PROBLEM = -20.0         # sales this week down by 20% or more against the same days last week: a problem
ANOMALY_PROBLEM = 3          # three or more odd events in the last 7 days: a problem
MONEY = (("sales", "المبيعات (الشهر ده)"), ("purchases", "المشتريات (الشهر ده)"), ("profit", "المكسب أو الخسارة (الشهر ده)"),
         ("cash", "الفلوس اللي معانا (خزن وبنوك)"), ("receivable", "لينا عند العملاء"), ("payable", "علينا للموردين"),
         ("stock", "البضاعة اللي عندنا (بالتكلفة)"))


def branch_status(b):
    """(good | watch | problem, [reasons]) from what is known of one branch: week (sales now, same days last week), shortages, dead (stock),
    anomalies (7 days), approvals (waiting), overdue (customers). A missing part counts for nothing."""
    b = b or {}
    reasons, level = [], 0
    week = b.get("week")
    if week and _num(week[1]):
        pct = (_num(week[0]) - _num(week[1])) / abs(_num(week[1])) * 100
        if pct < 0:
            reasons.append(f"المبيعات {change_text(*week)} عن نفس الأيام الأسبوع اللي فات")
            level = max(level, 2 if pct <= DROP_PROBLEM else 1)
    for key, words, problem_at in (("anomalies", "حاجة غريبة", ANOMALY_PROBLEM), ("shortages", "صنف ناقص", None), ("overdue", "عميل متأخر في الدفع", None),
                                   ("approvals", "موافقة مستنية", None), ("dead", "صنف راكد", None)):
        n = int(_num(b.get(key)))
        if n > 0:
            reasons.append(f"{format_count(n)} {words}")
            level = max(level, 2 if problem_at and n >= problem_at else 1)
    return ("good", "watch", "problem")[level], reasons


def where_now(branches, money=None, labels=None):
    """branches {branch: parts for branch_status}; money {sales, purchases, profit, cash, receivable, payable, stock} (None = not shown to
    this person; a None value = not available in the program). Every number of the sentence is one of the figures."""
    figs, counts = [], {"good": 0, "watch": 0, "problem": 0}
    lines = []
    for br in sorted(branches or {}, key=lambda x: _label(x, labels)):
        st, reasons = branch_status(branches[br])
        counts[st] += 1
        lines.append(_fig(_label(br, labels), STATUS_WORDS[st] + (": " + "، ".join(reasons) if reasons else "")))
    n = len(lines)
    figs += [_fig("عدد الفروع", format_count(n)), _fig("فروع كويسة", format_count(counts["good"])), _fig("فروع محتاجة متابعة", format_count(counts["watch"])),
             _fig("فروع فيها مشكلة", format_count(counts["problem"]))] + lines
    text = (f"عندك {format_count(n)} فروع: {format_count(counts['good'])} كويسين، {format_count(counts['watch'])} محتاجين متابعة، "
            f"و{format_count(counts['problem'])} فيهم مشكلة.") if n else "مفيش فروع تقدر تشوفها."
    if money is None:
        return _answer(text + " الأرقام المالية (المكسب والفلوس والديون والبضاعة) لصاحب الشغل بس.", figs)
    shown = {}
    for key, label in MONEY:
        v = money.get(key)
        shown[key] = None if v is None else format_money(abs(_num(v)) if key == "profit" else v)
        figs.append(_fig(label, "مش متاح" if v is None else format_money(v)))
    parts = []
    if shown["sales"]:
        parts.append(f"الشهر ده بعنا بـ{shown['sales']}" + (f" واشترينا بـ{shown['purchases']}" if shown["purchases"] else ""))
    if shown["profit"] is not None:
        parts.append(("كسبانين " if _num(money["profit"]) >= 0 else "خسرانين ") + shown["profit"])
    if shown["cash"]:
        parts.append(f"معانا {shown['cash']} في الخزن والبنوك")
    if shown["receivable"] is not None and shown["payable"] is not None:
        parts.append(f"لينا {shown['receivable']} عند العملاء وعلينا {shown['payable']} للموردين")
    if shown["stock"]:
        parts.append(f"وعندنا بضاعة بـ{shown['stock']} بالتكلفة")
    text += " " + "، ".join(parts) + "." if parts else ""
    if money.get("cash") is not None and money.get("payable") is not None:
        if _num(money["payable"]) > _num(money["cash"]):
            text += " اللي علينا أكتر من اللي معانا، فخلي بالك من مواعيد الدفع."
        else:
            text += " الفلوس اللي معانا تغطي اللي علينا للموردين."
    if money.get("profit") is not None and _num(money["profit"]) < 0:
        text += " الشهر ده لسه خسران لحد دلوقتي."
    missing = [label for key, label in MONEY if money.get(key) is None]
    if missing:
        text += " مش متاح في البرنامج: " + "، ".join(missing) + "."
    return _answer(text, figs)


# ---------------------------------------------------------------- PAI-3 (Michael, 18-19 Dec 2026): average invoice, and the cash and expenses of today
def avg_invoice(reports, labels=None):
    """reports: the daily report's per-branch reports ({"branch", "sales": {"count", "total"}, "pieces": {"sold"}}). The average is the sales
    total over the count of sales invoices (returns off, the daily report's own rule); over several branches: their totals over their counts,
    never an average of the averages. Pieces per invoice the same way."""
    rows = [(r.get("branch"), int(_num((r.get("sales") or {}).get("count"))), _num((r.get("sales") or {}).get("total")),
             _num((r.get("pieces") or {}).get("sold"))) for r in (reports or [])]
    n = sum(c for _b, c, _t, _p in rows)
    if not n:
        return _answer("مفيش فواتير بيع النهارده لسه.", [])
    total = sum(t for _b, _c, t, _p in rows)
    pieces = sum(p for _b, _c, _t, p in rows)
    avg, ppi, cnt, pcs = format_money(total / n), format_ratio(pieces / n), format_count(n), format_count(pieces)
    if len(rows) > 1:
        figs = [_fig("متوسط الفاتورة (كل الفروع)", avg), _fig("قطع في الفاتورة (كل الفروع)", ppi), _fig("عدد الفواتير", cnt), _fig("عدد القطع", pcs),
                _fig("عدد الفروع", format_count(len(rows)))]
        for b, c, t, p in sorted(rows, key=lambda x: _label(x[0], labels)):
            figs.append(_fig(f"{_label(b, labels)}: متوسط الفاتورة", format_money(t / c if c else 0)))
            figs.append(_fig(f"{_label(b, labels)}: قطع في الفاتورة", format_ratio(p / c if c else 0)))
        where = f"في {format_count(len(rows))} فروع"
    else:
        figs = [_fig("متوسط الفاتورة", avg), _fig("قطع في الفاتورة", ppi), _fig("عدد الفواتير", cnt), _fig("عدد القطع", pcs),
                _fig("الفرع", _label(rows[0][0], labels))]           # the branch name of the sentence (it may hold a digit) is a figure too
        where = f"في {_label(rows[0][0], labels)}"
    text = f"متوسط الفاتورة النهارده {where} {avg}، و{ppi} قطعة في الفاتورة، من {cnt} فاتورة و{pcs} قطعة."
    return _answer(text, figs)


def cash_today(rows, labels=None, cash_total=None):
    """rows [{branch, cash (the owner only; absent or None otherwise), spent (posted expenses dated today), spent_count, pending (waiting)}].
    The cash figure shows only when every row carries one (the reader gives it to the owner alone). cash_total: the cash of the branches'
    distinct cash accounts (two branches sharing one account are counted once); None = the sum of the rows."""
    rows = list(rows or [])
    if not rows:
        return _answer("مفيش فروع تقدر تشوف مصروفاتها.", [])
    show = all(r.get("cash") is not None for r in rows)
    spent = format_money(sum(_num(r.get("spent")) for r in rows))
    n = format_count(sum(_num(r.get("spent_count")) for r in rows))
    pending = int(sum(_num(r.get("pending")) for r in rows))
    p = format_count(pending)
    if len(rows) > 1:
        cash = format_money(cash_total if cash_total is not None else sum(_num(r.get("cash")) for r in rows)) if show else None
        figs = ([_fig("إجمالي الخزنة دلوقتي", cash)] if show else []) + [_fig("إجمالي مصروفات النهارده", spent), _fig("عدد المصروفات", n),
                                                                       _fig("مصروفات مستنية موافقة", p), _fig("عدد الفروع", format_count(len(rows)))]
        for r in sorted(rows, key=lambda r: _label(r.get("branch"), labels)):
            lb = _label(r.get("branch"), labels)
            if show:
                figs.append(_fig(f"{lb}: الخزنة دلوقتي", format_money(r.get("cash"))))
            figs.append(_fig(f"{lb}: مصروفات النهارده", format_money(r.get("spent"))))
            if _num(r.get("pending")) > 0:
                figs.append(_fig(f"{lb}: مستنية موافقة", format_count(r.get("pending"))))
        where = f"في {format_count(len(rows))} فروع"
    else:
        cash = format_money(rows[0].get("cash")) if show else None
        figs = ([_fig("الخزنة دلوقتي", cash)] if show else []) + [_fig("مصروفات النهارده", spent), _fig("عدد المصروفات", n), _fig("مصروفات مستنية موافقة", p),
                                                               _fig("الفرع", _label(rows[0].get("branch"), labels))]
        where = f"في {_label(rows[0].get('branch'), labels)}"
    if show:
        text = f"{where} الخزنة فيها دلوقتي {cash}، ومصروفات النهارده {spent} في {n} مصروف."
    else:
        text = f"مصروفات النهارده {where} {spent} في {n} مصروف."
    if pending:
        text += f" وفيه {p} مصروف مستني موافقة."
    if not show:
        text += " رصيد الخزنة لصاحب الشغل بس."
    return _answer(text, figs)


# ---------------------------------------------------------------- PAI-4 (Michael, 18-19 Dec 2026): supplier dues, transfer suggestions, best / slowest sellers
OTHER_BRANCH = "فرع تاني"          # the other side of a transfer line, for a viewer whose scope does not hold it
NO_ATTR = ("(no size)", "(no colour)")      # size_curve_logic's markers of a variant without that attribute


def supplier_dues(rows):
    """rows [{supplier, overdue (owed, its due date passed), week (owed, due from today to a week ahead)}] (the reader allocates each invoice by
    its payment schedule). Largest first (overdue + week), TOP by name, the rest counted; a supplier with nothing due is not counted; one name
    met twice is one supplier."""
    per = {}
    for r in rows or []:
        name = str(r.get("supplier") or "-")
        o, w = max(_num(r.get("overdue")), 0.0), max(_num(r.get("week")), 0.0)
        p = per.setdefault(name, [0.0, 0.0])
        p[0] += o
        p[1] += w
    per = {k: v for k, v in per.items() if round(v[0] + v[1], 2) > 0}
    if not per:
        return _answer("مفيش مستحقات للموردين خلال أسبوع ولا متأخرات.", [])
    over, week = sum(v[0] for v in per.values()), sum(v[1] for v in per.values())
    o, w, t, n = format_money(over), format_money(week), format_money(over + week), format_count(len(per))
    figs = [_fig("مستحق خلال أسبوع", w), _fig("متأخر عن ميعاده", o), _fig("إجمالي المستحق", t), _fig("عدد الموردين", n)]
    ranked = sorted(per.items(), key=lambda kv: (-(kv[1][0] + kv[1][1]), kv[0]))
    names = []
    for name, (a, b) in ranked[:TOP]:
        val = format_money(a + b) + (f" (منها {format_money(a)} متأخر)" if round(a, 2) > 0 else "")
        figs.append(_fig(name, val))
        names.append(f"{name} {val}")
    text = f"عليك للموردين {w} مستحقين من النهارده لحد أسبوع، و{o} متأخرين عن ميعادهم، يعني {t} لـ {n} مورد. أكبرهم: {'، '.join(names)}"
    rest = len(ranked) - TOP
    if rest > 0:
        figs.append(_fig("موردين تانيين", format_count(rest)))
        text += f"، و{format_count(rest)} موردين تانيين"
    return _answer(text + ".", figs)


def transfer_suggest(lines, labels=None, visible=None):
    """lines: the Open transfer suggestion lines as the feature gave them to this person, in its own order (expected benefit first)
    [{item_code, item_name, from_branch, to_branch, qty}]. visible: None = every branch may be named; else the branches whose name this viewer
    may read, any other side reads OTHER_BRANCH. TOP by name, the rest counted. Pieces only (no price, cost or value)."""
    vis = None if visible is None else set(visible)

    def name(b):
        return _label(b, labels) if vis is None or b in vis else OTHER_BRANCH
    rows = [ln for ln in (lines or []) if _num(ln.get("qty")) > 0]
    if not rows:
        return _answer("مفيش اقتراحات تحويل بين الفروع دلوقتي.", [])
    qty = sum(_num(ln.get("qty")) for ln in rows)
    n, q = format_count(len(rows)), format_count(qty)
    figs = [_fig("عدد الاقتراحات", n), _fig("إجمالي القطع", q)]
    seen, parts = {}, []
    for ln in rows[:TOP]:
        item = str(ln.get("item_name") or ln.get("item_code") or "-")
        desc = f"{item}: من {name(ln.get('from_branch'))} لـ {name(ln.get('to_branch'))}"
        seen[desc] = seen.get(desc, 0) + 1
        label = desc if seen[desc] == 1 else f"{desc} ({format_count(seen[desc])})"
        pcs = f"{format_count(ln.get('qty'))} قطعة"
        figs.append(_fig(label, pcs))
        parts.append(f"{desc} ({pcs})")
    text = f"فيه {n} اقتراح تحويل بين الفروع بإجمالي {q} قطعة. أولهم: {'، '.join(parts)}"
    rest = len(rows) - TOP
    if rest > 0:
        figs.append(_fig("اقتراحات تانية", format_count(rest)))
        text += f"، و{format_count(rest)} اقتراحات تانية"
    return _answer(text + ".", figs)


def _item_desc(r):
    bits = []
    if r.get("size") not in (None, "") and r.get("size") not in NO_ATTR:
        bits.append(f"مقاس {r.get('size')}")
    if r.get("colour") not in (None, "") and r.get("colour") not in NO_ATTR:
        bits.append(f"لون {r.get('colour')}")
    name = str(r.get("item_name") or r.get("item_code") or "-")
    return f"{name} ({'، '.join(bits)})" if bits else name


def top_sellers(rows, branches=None, labels=None, words=None):
    """rows [{item_code, item_name, qty, size, colour}]: the period's pieces sold per item (variant) on the branches shown. The best TOP by pieces
    (ties by item code), then the slowest TOP among the items sold that are not already among the best. Pieces only: no price, cost or value.
    words: the period in words (PERIOD_WORDS, PAI-3b); None = this week, the question's first wording, unchanged."""
    branches = list(branches or [])
    if not branches:
        return _answer("مفيش فروع تقدر تشوف مبيعاتها.", [])
    agg = {}
    for r in rows or []:
        code = str(r.get("item_code") or "")
        if not code:
            continue
        a = agg.setdefault(code, dict(r, item_code=code, qty=0.0))
        a["qty"] += _num(r.get("qty"))
    sold = [a for a in agg.values() if a["qty"] > 0]
    if len(branches) > 1:
        where, place = f"في {format_count(len(branches))} فروع", _fig("عدد الفروع", format_count(len(branches)))
    else:
        where, place = f"في {_label(branches[0], labels)}", _fig("الفرع", _label(branches[0], labels))
    if not sold:
        return _answer(f"مفيش مبيعات الأسبوع ده لسه {where}." if words is None else f"مفيش مبيعات {words} {where}.", [])
    best = sorted(sold, key=lambda a: (-a["qty"], a["item_code"]))[:TOP]
    taken = {a["item_code"] for a in best}
    slow = sorted([a for a in sold if a["item_code"] not in taken], key=lambda a: (a["qty"], a["item_code"]))[:TOP]
    descs = {}
    for a in best + slow:
        descs.setdefault(_item_desc(a), []).append(a["item_code"])

    def desc(a):
        d = _item_desc(a)
        return d if len(descs[d]) == 1 else f"{d} [{a['item_code']}]"
    n, q = format_count(len(sold)), format_count(sum(a["qty"] for a in sold))
    figs = [_fig("عدد الأصناف اللي اتباعت", n), _fig("إجمالي القطع", q), place]
    bparts, sparts = [], []
    for a in best:
        pcs = f"{format_count(a['qty'])} قطعة"
        figs.append(_fig(f"الأكتر مبيعًا: {desc(a)}", pcs))
        bparts.append(f"{desc(a)} {pcs}")
    for a in slow:
        pcs = f"{format_count(a['qty'])} قطعة"
        figs.append(_fig(f"الأقل مبيعًا: {desc(a)}", pcs))
        sparts.append(f"{desc(a)} {pcs}")
    text = f"{'الأسبوع ده (من السبت)' if words is None else words} {where} اتباع {q} قطعة من {n} صنف. الأكتر مبيعًا: {'، '.join(bparts)}."
    if sparts:
        text += f" الأقل مبيعًا: {'، '.join(sparts)}."
    return _answer(text, figs)


# ---------------------------------------------------------------- PBT (Michael, 18-19 Dec 2026): the owner's branch target against what was achieved
def _day(v):
    import datetime

    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    return datetime.date.fromisoformat(str(v)[:10])


def branch_target(rows, branches=None, labels=None, today=None):
    """rows: the targets shown today [{branch, occasion, from_date, to_date, target_value, achieved (net sales from from_date to
    min(today, to_date)), target_pieces (0 = none), pieces (sold in that span; read only when target_pieces is set)}]; branches: the
    branches of the question. Per target: achieved, percent, what remains and, while it runs, the days left (today counted) and what is needed
    per day. No target -> a sentence that names no figure. A branch of the question with no target is counted, never named."""
    import datetime

    today = _day(today or datetime.date.today())
    rows = sorted(rows or [], key=lambda r: (_label(r.get("branch"), labels), str(_day(r.get("from_date")))))
    branches = list(branches or [])
    if not rows:
        if len(branches) > 1:
            return _answer("مفيش هدف متحدد لأي فرع من الفروع دي دلوقتي.", [])
        return _answer("مفيش هدف متحدد للفرع ده دلوقتي.", [])
    figs, parts, seen = [], [], {}
    for r in rows:
        start, end = _day(r.get("from_date")), _day(r.get("to_date"))
        target, got = _num(r.get("target_value")), _num(r.get("achieved"))
        head = f"{_label(r.get('branch'), labels)}، {str(r.get('occasion') or '-')}"
        seen[head] = seen.get(head, 0) + 1
        if seen[head] > 1:
            head = f"{head} ({start})"
        pct = format_pct(got / target * 100 if target > 0 else 0)
        left = round(target - got, 2)
        days = (end - today).days + 1 if today <= end else 0
        tv, gv = format_money(target), format_money(got)
        figs += [_fig(f"{head}: الفترة", f"{start} لـ {end}"), _fig(f"{head}: الهدف", tv), _fig(f"{head}: المحقق", gv), _fig(f"{head}: نسبة التحقيق", pct)]
        text = f"{head} ({start} لـ {end}): الهدف {tv} والمحقق {gv} يعني {pct}"
        if left <= 0:
            text += "، الهدف اتحقق"
        else:
            lv = format_money(left)
            figs.append(_fig(f"{head}: الباقي", lv))
            if days > 0:
                dv, need = format_count(days), format_money(left / days)
                figs += [_fig(f"{head}: الأيام الباقية", dv), _fig(f"{head}: المطلوب في اليوم", need)]
                text += f"، فاضل {lv} في {dv} يوم يعني {need} في اليوم"
            else:
                text += f"، الفترة خلصت وكان ناقص {lv}"
        tp = int(round(_num(r.get("target_pieces"))))
        if tp > 0:
            sold = _num(r.get("pieces"))
            pleft = round(tp - sold, 2)
            ptv, psv, ppct = format_count(tp), format_count(sold), format_pct(sold / tp * 100)
            figs += [_fig(f"{head}: هدف القطع", ptv), _fig(f"{head}: القطع المتباعة", psv), _fig(f"{head}: نسبة القطع", ppct)]
            text += f". القطع: الهدف {ptv} واتباع {psv} يعني {ppct}"
            if pleft > 0:
                plv = format_count(pleft)
                figs.append(_fig(f"{head}: القطع الباقية", plv))
                if days > 0:
                    pneed = format_ratio(pleft / days)
                    figs.append(_fig(f"{head}: القطع المطلوبة في اليوم", pneed))
                    text += f"، فاضل {plv} قطعة يعني {pneed} في اليوم"
                else:
                    text += f"، وكان ناقص {plv} قطعة"
        parts.append(text + ".")
    without = len({b for b in branches} - {r.get("branch") for r in rows})
    if without:
        n = format_count(without)
        figs.append(_fig("فروع من غير هدف", n))
        parts.append(f"و{n} فرع من غير هدف متحدد.")
    return _answer(" ".join(parts), figs)


# ---------------------------------------------------------------- PAI-3b (D-136, Michael 21 Dec 2026): statements, items with no sale, salespeople, periods
# the periods a question may be asked for (the first is the default); the words carry no digit, so every number of a sentence is a figure
PERIOD_WORDS = {"today": "النهارده", "week": "الأسبوع ده (من السبت)", "month": "الشهر ده", "last_month": "الشهر اللي فات",
                "90d": "آخر تلات شهور", "year": "السنة دي"}
PERIOD_CHOICES = {"top_sellers": ("week", "today", "month", "last_month", "year"),
                  "no_sales": ("month", "week", "90d"),
                  "customer_statement": ("month", "last_month", "90d", "year"),
                  "supplier_statement": ("month", "last_month", "90d", "year"),
                  "salesperson_target": ("month", "last_month")}
PARTY = {"customer_statement": "customer", "supplier_statement": "supplier"}
MAX_PARTY = 140
MAX_CHOICES = 5          # a name that fits several parties: at most this many codes are listed (the rest counted)
MAX_PEOPLE = 6           # salespeople listed by name (the furthest from the target first; the rest counted)
STATEMENT_FIGURES = ("opening", "invoices", "returns", "payments", "adjustments", "closing")


def check_period(qid, period):
    """The period key of a question (its default when none is given); ValueError for a question that takes none or a key it does not take."""
    choices = PERIOD_CHOICES.get(qid)
    if period is None or period == "":
        return choices[0] if choices else None
    if not choices or not isinstance(period, str) or period not in choices:
        raise ValueError("bad period")
    return period


def check_party(qid, party):
    """The customer / supplier typed for a statement (stripped), None when none; ValueError for any other question or a bad value."""
    if party is None:
        return None
    if qid not in PARTY or not isinstance(party, str):
        raise ValueError("bad party")
    p = party.strip()
    if len(p) > MAX_PARTY or any(ord(ch) < 32 for ch in p):
        raise ValueError("bad party")
    return p or None


def period_span(key, today):
    """(start, end) of a period, end included: the day, the shops' week (from Saturday, compare_periods), the month, the month before (whole),
    the last 90 days, the year."""
    import datetime

    if key in ("today", "week", "month", "year"):
        span = {p["key"]: p["cur"] for p in compare_periods(today)}
        return span["day" if key == "today" else key]
    if key == "last_month":
        first = today.replace(day=1)
        last = first - datetime.timedelta(days=1)
        return last.replace(day=1), last
    if key == "90d":
        return today - datetime.timedelta(days=89), today
    raise ValueError("bad period")


def month_key(key, today):
    """YYYY-MM of "month" (this month) or "last_month"."""
    start, _end = period_span(key, today)
    return f"{start:%Y-%m}"


def overdue_part(overdue, closing):
    """What is past its due date, never above the balance and never below zero (F11's rule)."""
    return round(max(0.0, min(_num(overdue), _num(closing))), 2) + 0.0


def _kind_word(kind):
    return "العميل" if kind == "customer" else "المورد"


def party_prompt(kind):
    """No customer / supplier typed yet: what to type. No figure."""
    return _answer(f"اكتب اسم {_kind_word(kind)} أو كوده عشان أطلعلك كشف حسابه.", [])


def party_not_found(kind):
    """Nothing fits among the parties this person may see: the same sentence whether it exists elsewhere or not."""
    return _answer(f"مش لاقي {_kind_word(kind)} ده في اللي تقدر تشوفه. اتأكد من الاسم أو الكود.", [])


def party_choices(kind, matches):
    """matches [(code, name)]: several parties fit the name; the codes of the first MAX_CHOICES are listed to type again (never a phone)."""
    n = format_count(len(matches))
    plural = "عملاء" if kind == "customer" else "موردين"
    figs = [_fig(f"عدد ال{plural}", n)]
    for code, name in list(matches)[:MAX_CHOICES]:
        figs.append(_fig(name or code, code))
    text = f"فيه {n} {plural} بالاسم ده. اكتب الكود بتاع اللي إنت عايزه."
    return _answer(text, figs)


def _statement(kind, name, fig, overdue, words):
    fig = {k: _num((fig or {}).get(k)) for k in STATEMENT_FIGURES}
    late = overdue_part(overdue, fig["closing"])
    cust = kind == "customer"
    m = {k: format_money(v) for k, v in fig.items()}
    owes = (" (عليه)" if cust else " (علينا)") if fig["closing"] > 0 else ((" (ليه عندنا)" if cust else " (لينا عنده)") if fig["closing"] < 0 else "")
    words_in, words_ret, words_paid = ("الفواتير", "المرتجعات", "المدفوعات") if cust else ("المشتريات", "مرتجعات للمورد", "المدفوع له")
    figs = [_fig(_kind_word(kind), name), _fig("رصيد أول المدة", m["opening"]), _fig(words_in, m["invoices"]), _fig(words_ret, m["returns"]),
            _fig(words_paid, m["payments"])]
    if round(fig["adjustments"], 2):
        figs.append(_fig("تسويات", m["adjustments"]))
    figs.append(_fig("الرصيد آخر المدة", m["closing"]))
    text = (f"كشف حساب {name} ({words}): رصيد أول المدة {m['opening']}، {words_in} {m['invoices']}، {words_ret} {m['returns']}، "
            f"{words_paid} {m['payments']}")
    if round(fig["adjustments"], 2):
        text += f"، تسويات {m['adjustments']}"
    text += f". الرصيد آخر المدة {m['closing']}{owes}"
    if late:
        lt = format_money(late)
        figs.append(_fig("منه متأخر عن ميعاده", lt))
        text += f"، منه {lt} متأخر عن ميعاده"
    return _answer(text + ".", figs)


def customer_statement(name, fig, overdue, words):
    """F11's figures of one customer for the period (statement_logic.figures: opening, invoices, returns, payments, adjustments, closing) and
    the part past its due date (statement_logic.overdue). The name the reader asked for; never a phone."""
    return _statement("customer", name, fig, overdue, words)


def supplier_figures(rows, period_from, period_to):
    """F11's rule mirrored for a supplier's ledger rows [{posting_date, voucher_type, is_return, debit, credit, is_cancelled}]: what we owe is
    credit - debit. opening before the period; invoices = credits of his purchase invoices; returns = debits of his debit notes; payments =
    what we paid (at an invoice or by a payment entry) minus what he paid back; adjustments = every other row (credit - debit); closing =
    opening + invoices - returns - payments + adjustments (his balance at the end of the period)."""
    import datetime

    def day(v):
        if isinstance(v, datetime.datetime):
            return v.date()
        if isinstance(v, datetime.date):
            return v
        return datetime.date.fromisoformat(str(v)[:10])
    f, t = day(period_from), day(period_to)
    if f > t:
        raise ValueError("the period starts after it ends")
    out = dict.fromkeys(STATEMENT_FIGURES, 0.0)
    for r in rows or []:
        try:
            if int(r.get("is_cancelled") or 0):
                continue
        except (TypeError, ValueError):
            continue
        d = day(r["posting_date"])
        if d > t:
            continue
        dr, cr = _num(r.get("debit")), _num(r.get("credit"))
        if d < f:
            out["opening"] += cr - dr
            continue
        vt = r.get("voucher_type")
        if vt == "Purchase Invoice" and not int(r.get("is_return") or 0):
            out["invoices"] += cr
            out["payments"] += dr
        elif vt == "Purchase Invoice":
            out["returns"] += dr
            out["payments"] -= cr
        elif vt == "Payment Entry":
            out["payments"] += dr - cr
        else:
            out["adjustments"] += cr - dr
    out = {k: round(v, 2) for k, v in out.items()}
    out["closing"] = round(out["opening"] + out["invoices"] - out["returns"] - out["payments"] + out["adjustments"], 2)
    return {k: (0.0 if v == 0 else v) for k, v in out.items()}


def supplier_statement(name, fig, overdue, words):
    """supplier_figures of one supplier for the period and what is past its due date (his submitted purchase invoices still owed)."""
    return _statement("supplier", name, fig, overdue, words)


def _where(branches, labels):
    if len(branches) > 1:
        return f"في {format_count(len(branches))} فروع", _fig("عدد الفروع", format_count(len(branches)))
    return f"في {_label(branches[0], labels)}", _fig("الفرع", _label(branches[0], labels))


def no_sales(rows, branches=None, labels=None, words=""):
    """rows [{branch, item_code, item_name, stock (pieces on hand), size, colour}]: items with stock in a branch and no piece sold there in the
    period. Counted per branch, the TOP largest stock by name (with the branch when there are two or more). Pieces only: no price, cost or value."""
    branches = list(branches or [])
    if not branches:
        return _answer("مفيش فروع تقدر تشوف مبيعاتها.", [])
    rows = [r for r in (rows or []) if _num(r.get("stock")) > 0 and r.get("branch") in branches]
    where, place = _where(branches, labels)
    if not rows:
        return _answer(f"كل الأصناف اللي عليها رصيد اتباع منها {words}.", [])
    n, q = format_count(len(rows)), format_count(sum(_num(r.get("stock")) for r in rows))
    figs = [_fig("عدد الأصناف", n), _fig("إجمالي القطع", q), place]
    if len(branches) > 1:
        for b in branches:
            k = len([r for r in rows if r.get("branch") == b])
            if k:
                figs.append(_fig(_label(b, labels), f"{format_count(k)} صنف"))
    parts = []
    for r in sorted(rows, key=lambda r: (-_num(r.get("stock")), str(r.get("item_code")), str(r.get("branch"))))[:TOP]:
        d = _item_desc(r) + (f" - {_label(r.get('branch'), labels)}" if len(branches) > 1 else "")
        pcs = f"{format_count(r.get('stock'))} قطعة"
        figs.append(_fig(f"أكبر رصيد: {d}", pcs))
        parts.append(f"{d} {pcs}")
    text = f"{where} فيه {n} صنف عليهم {q} قطعة رصيد ومتباعش منهم ولا قطعة {words}. أكبر رصيد: {'، '.join(parts)}."
    return _answer(text, figs)


def salesperson_target(rows, branches=None, labels=None, words="", values=False):
    """rows: F5's report rows as the reader may see them [{name, branch, net_pieces, target_pieces, pieces_pct, net_value, target_value}].
    Pieces against the monthly target per salesperson (the furthest from the target first, MAX_PEOPLE by name), totals; the value only when the
    feature showed it (values) and the person has a value target. No commission."""
    branches = list(branches or [])
    if not branches:
        return _answer("مفيش فروع تقدر تشوف بياعينها.", [])
    rows = [r for r in (rows or []) if r.get("branch") in branches]
    where, place = _where(branches, labels)
    if not rows:
        return _answer(f"مفيش بياعين ليهم مبيعات أو تارجت {words}.", [])
    many = len(branches) > 1
    sold = sum(_num(r.get("net_pieces")) for r in rows)
    with_t = [r for r in rows if _num(r.get("target_pieces")) > 0]
    tgt = sum(_num(r.get("target_pieces")) for r in with_t)
    got = sum(_num(r.get("net_pieces")) for r in with_t)
    figs = [_fig("عدد البياعين", format_count(len(rows))), _fig("إجمالي القطع المباعة", format_count(sold)), place]
    text = f"{words} {where}: {format_count(len(rows))} بياع باعوا {format_count(sold)} قطعة"
    if tgt:
        pct = format_pct(got / tgt * 100)
        figs += [_fig("إجمالي التارجت (قطع)", format_count(tgt)), _fig("نسبة التحقيق", pct)]
        text += f"، واللي ليهم تارجت حققوا {pct} من {format_count(tgt)} قطعة"
    text += "."

    def order(r):
        t = _num(r.get("target_pieces"))
        return (0 if t > 0 else 1, (_num(r.get("net_pieces")) / t) if t > 0 else 0, str(r.get("name")))
    listed = sorted(rows, key=order)
    for r in listed[:MAX_PEOPLE]:
        who = str(r.get("name") or "-") + (f" - {_label(r.get('branch'), labels)}" if many else "")
        t = _num(r.get("target_pieces"))
        if t > 0:
            figs.append(_fig(who, f"{format_count(r.get('net_pieces'))} من {format_count(t)} قطعة ({format_pct(_num(r.get('net_pieces')) / t * 100)})"))
        else:
            figs.append(_fig(who, f"{format_count(r.get('net_pieces'))} قطعة (من غير تارجت)"))
        if values and _num(r.get("target_value")) > 0 and r.get("net_value") is not None:
            figs.append(_fig(f"{who}: القيمة", f"{format_money(r.get('net_value'))} من {format_money(r.get('target_value'))}"))
    rest = len(listed) - MAX_PEOPLE
    if rest > 0:
        figs.append(_fig("بياعين تانيين", format_count(rest)))
    return _answer(text, figs)


def numbers_in(text):
    """The numeric tokens of a sentence (digits with , and .), for the check that each one is a figure's."""
    out, cur = [], ""
    for ch in str(text) + " ":
        if ch.isdigit() or (cur and ch in ",." and cur[-1].isdigit()):
            cur += ch
        else:
            if cur:
                out.append(cur.rstrip(",."))
            cur = ""
    return out


def text_matches_figures(ans):
    """True when every number in the text appears in a figure's value (or label). Stage 2 will check a model's sentence the same way."""
    blob = " ".join(f"{f['label']} {f['value']}" for f in ans.get("figures") or [])
    return all(n in blob for n in numbers_in(ans.get("text")))
