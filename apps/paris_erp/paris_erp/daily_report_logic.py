"""T3 daily branch report: the arithmetic, pure Python (no Frappe), unit-tested in tests/paris/test_daily_report_logic.py.
paris_erp/daily_report.py reads the documents of one branch and one day and hands them here as plain dicts.

What a branch manager must never see is cost: nothing here reads or returns a valuation, incoming rate, cost, margin or profit, and
assert_no_cost() refuses a report that holds such a key (a check, not a filter: a future field with that name fails loudly).
Alert texts are Arabic (the owner and his managers read them on a phone)."""
import datetime

TOL = 0.01
TOP_N = 5
MAX_DAYS_BACK = 400              # how far back the report may be asked for (a day older than this is refused)
LEVEL_ORDER = ["red", "orange", "info"]
COST_WORDS = ("cost", "valuation", "margin", "profit", "incoming", "buying")

# PARIS Audit Log events of a branch that the report counts (labels in Arabic). Anything else in the log is not shown here.
EVENT_LABELS = {
    "exceptional_discount": "خصم أعلى من حد الكاشير",
    "refund_mode_override": "مرتجع صُرف بطريقة دفع غير طريقة البيع",
    "return_approval": "قرار على طلب مرتجع",
    "return_approval_used": "تنفيذ مرتجع بموافقة",
    "cross_branch_approval": "عملية لفرع آخر بتفويض",
    "cash_limit_approval": "حركة نقدية فوق الحد (قرار)",
    "cash_move_cancel": "إلغاء حركة نقدية مُرحّلة",
    "gift_card_cancel": "إلغاء بيع أو شحن كارت هدية",
    "pos_exception": "عملية بيع أو إقفال من خارج شاشة الكاشير",
    "exchange_cash_back": "استبدال بقطعة أرخص وفرق اترد نقدي",          # EXCH-1 (D-131)
    "exchange_sync_flagged": "استبدال بدون نت لم يُسجّل: محتاج مراجعة المدير",    # EXCH-1 (D-130)
}


def money(v):
    return round(float(v or 0), 2)


def _drawer_amount(i):
    """What the drawer takes for one invoice: the rounded total when ERPNext rounded it, else the grand total (negative for a return)."""
    return money(i.get("rounded_total") or i.get("grand_total"))


def parse_day(day, today):
    """The day asked for, as a date: None means today; a future day, a day older than MAX_DAYS_BACK or anything that is not a
    YYYY-MM-DD date raises ValueError."""
    if day is None or day == "":
        return today
    if isinstance(day, datetime.datetime):
        day = day.date()
    if isinstance(day, datetime.date):
        d = day
    elif isinstance(day, str) and len(day.strip()) == 10:
        try:
            d = datetime.date.fromisoformat(day.strip())
        except ValueError as exc:
            raise ValueError(f"{day!r} is not a date (YYYY-MM-DD)") from exc
    else:
        raise ValueError(f"{day!r} is not a date (YYYY-MM-DD)")
    if d > today:
        raise ValueError(f"{d} is in the future")
    if (today - d).days > MAX_DAYS_BACK:
        raise ValueError(f"{d} is more than {MAX_DAYS_BACK} days back")
    return d


def sales_block(invoices):
    sales = [i for i in invoices if not i.get("is_return")]
    rets = [i for i in invoices if i.get("is_return")]
    total = money(sum(_drawer_amount(i) for i in sales))
    returned = money(abs(sum(_drawer_amount(i) for i in rets)))
    return {"count": len(sales), "total": total, "returns_count": len(rets), "returns_total": returned,
            "net_total": money(total - returned), "average": money(total / len(sales)) if sales else 0.0}


def pieces_block(invoices, items):
    """PAI-3 (Michael, 18-19 Dec 2026): the pieces sold on the day's SALES (the item rows of non-return invoices; a return and a row of an
    unknown invoice are not counted) and pieces per sales invoice. Its own top-level key: report["sales"] stays as it was."""
    sale_names = {i["name"] for i in invoices if not i.get("is_return")}
    sold = money(sum(float(it.get("qty") or 0) for it in items if it.get("parent") in sale_names))
    return {"sold": sold, "per_invoice": money(sold / len(sale_names)) if sale_names else 0.0}


def discount_block(invoices, items):
    """Discounts given on the day's SALES (returns give a discount back; they are not counted): the line discounts (list price above
    the price sold at, times the quantity) and the discounts on the invoice total."""
    sale_names = {i["name"] for i in invoices if not i.get("is_return")}
    per_invoice = {}
    for it in items:
        if it.get("parent") not in sale_names:
            continue
        gap = float(it.get("price_list_rate") or 0) - float(it.get("rate") or 0)
        if gap > 0:
            per_invoice[it["parent"]] = per_invoice.get(it["parent"], 0.0) + gap * float(it.get("qty") or 0)
    inv_level = {i["name"]: float(i.get("discount_amount") or 0) for i in invoices if i["name"] in sale_names}
    lines = money(sum(per_invoice.values()))
    level = money(sum(v for v in inv_level.values() if v > 0))
    with_discount = len({n for n, v in per_invoice.items() if v > TOL} | {n for n, v in inv_level.items() if v > TOL})
    return {"lines": lines, "invoice": level, "total": money(lines + level), "invoices_with_discount": with_discount}


def payments_block(payments):
    by_mode = {}
    for p in payments:
        m = p.get("mode_of_payment")
        by_mode[m] = by_mode.get(m, 0.0) + float(p.get("amount") or 0)
    rows = [{"mode": m, "amount": money(a)} for m, a in by_mode.items()]
    rows.sort(key=lambda r: (-r["amount"], str(r["mode"])))
    return {"rows": rows, "total": money(sum(by_mode.values()))}


def top_items(invoices, items, n=TOP_N):
    sale_names = {i["name"] for i in invoices if not i.get("is_return")}
    agg = {}
    for it in items:
        if it.get("parent") not in sale_names:
            continue
        a = agg.setdefault(it["item_code"], {"item_code": it["item_code"], "item_name": it.get("item_name") or it["item_code"], "qty": 0.0, "amount": 0.0})
        a["qty"] += float(it.get("qty") or 0)
        a["amount"] += float(it.get("amount") or 0)
    rows = [{"item_code": a["item_code"], "item_name": a["item_name"], "qty": money(a["qty"]), "amount": money(a["amount"])} for a in agg.values()]
    rows.sort(key=lambda r: (-r["qty"], -r["amount"], str(r["item_code"])))
    return rows[:n]


def drawer_block(closings, open_shifts, day):
    """Expected vs counted, from the submitted closings of the day. The difference is recomputed (counted - expected) from the two
    amounts, not read from the stored difference."""
    out, by_mode = [], {}
    for c in closings:
        rows = []
        for r in c.get("rows") or []:
            e, k = money(r.get("expected_amount")), money(r.get("closing_amount"))
            d = money(k - e)
            if abs(d) <= TOL:
                d = 0.0
            rows.append({"mode": r.get("mode_of_payment"), "expected": e, "counted": k, "difference": d})
            m = by_mode.setdefault(r.get("mode_of_payment"), {"expected": 0.0, "counted": 0.0, "difference": 0.0})
            m["expected"], m["counted"] = money(m["expected"] + e), money(m["counted"] + k)
            m["difference"] = money(m["counted"] - m["expected"]) if abs(m["counted"] - m["expected"]) > TOL else 0.0
        out.append({"name": c.get("name"), "user": c.get("user"), "rows": rows})
    shifts = []
    for s in open_shifts:
        start = str(s.get("period_start_date") or "")[:19]
        try:
            started = datetime.date.fromisoformat(start[:10])
        except ValueError:
            started = day
        if started > day:
            continue
        shifts.append({"name": s.get("name"), "user": s.get("user"), "opened": start, "from_previous_day": started < day})
    total = money(sum(m["difference"] for m in by_mode.values()))
    return {"closings": out, "by_mode": by_mode, "difference_total": 0.0 if abs(total) <= TOL else total, "open_shifts": shifts}


def _alert(code, level, text):
    return {"code": code, "level": level, "text": text}


def alerts(sales, drawer, out_of_stock, events, pending_moves):
    a = []
    for c in drawer["closings"]:
        for r in c["rows"]:
            if abs(r["difference"]) > TOL:
                kind = "عجز" if r["difference"] < 0 else "زيادة"
                a.append(_alert("DRAWER_DIFF", "red", f"{kind} في الدرج: إقفال {c['name']} ({c['user']}) - {r['mode']}: المتوقع {r['expected']:g} "
                                                      f"والمعدود {r['counted']:g} والفرق {r['difference']:g}"))
    for s in drawer["open_shifts"]:
        if s["from_previous_day"]:
            a.append(_alert("SHIFT_OPEN_OLD", "red", f"وردية مفتوحة من يوم سابق لم تُقفل: {s['name']} ({s['user']}) منذ {s['opened']}"))
        else:
            a.append(_alert("SHIFT_OPEN", "info", f"وردية ما زالت مفتوحة: {s['name']} ({s['user']}) منذ {s['opened']}"))
    if pending_moves:
        a.append(_alert("PENDING_MOVES", "orange", f"حركات نقدية تنتظر موافقة المدير: {pending_moves}"))
    if out_of_stock:
        a.append(_alert("OUT_OF_STOCK", "orange", f"أصناف بيعت مؤخرًا ورصيدها في مخزن الفرع صفر أو أقل: {len(out_of_stock)}"))
    for ev in sorted(events or {}):
        if ev in EVENT_LABELS and events[ev]:
            a.append(_alert(f"EVENT_{ev}", "orange", f"{EVENT_LABELS[ev]}: {events[ev]}"))
    if sales["returns_count"]:
        a.append(_alert("RETURNS", "info", f"مرتجعات اليوم: {sales['returns_count']} بقيمة {sales['returns_total']:g}"))
    if not sales["count"] and not sales["returns_count"] and not drawer["closings"]:
        a.append(_alert("NO_SALES", "info", "لا توجد مبيعات مسجلة في هذا اليوم"))
    a.sort(key=lambda x: LEVEL_ORDER.index(x["level"]))       # stable: same-level alerts keep their order
    return a


def build(branch, day, invoices, items, payments, closings, open_shifts, out_of_stock, events, pending_moves, company=None):
    sales = sales_block(invoices)
    drawer = drawer_block(closings, open_shifts, day)
    oos = sorted(({"item_code": x["item_code"], "item_name": x.get("item_name") or x["item_code"], "actual_qty": money(x.get("actual_qty"))}
                  for x in out_of_stock), key=lambda x: str(x["item_code"]))
    report = {"branch": branch, "company": company, "day": str(day), "sales": sales, "discounts": discount_block(invoices, items),
              "payments": payments_block(payments), "drawer": drawer, "top_items": top_items(invoices, items), "pieces": pieces_block(invoices, items), "out_of_stock": oos,
              "alerts": alerts(sales, drawer, oos, events, pending_moves)}
    assert_no_cost(report)
    return report


def chain_totals(reports):
    """Totals over several branches (the owner, or anyone the owner granted more than one branch)."""
    return {"branches": len(reports), "count": sum(r["sales"]["count"] for r in reports),
            "total": money(sum(r["sales"]["total"] for r in reports)), "returns_total": money(sum(r["sales"]["returns_total"] for r in reports)),
            "net_total": money(sum(r["sales"]["net_total"] for r in reports)),
            "difference_total": money(sum(r["drawer"]["difference_total"] for r in reports)),
            "red_alerts": sum(1 for r in reports for x in r["alerts"] if x["level"] == "red")}


def assert_no_cost(x, path="report"):
    """Raises ValueError when any key, at any depth, names a cost (managers never see cost)."""
    if isinstance(x, dict):
        for k, v in x.items():
            if any(w in str(k).lower() for w in COST_WORDS):
                raise ValueError(f"{path}.{k}: a cost field in the daily report")
            assert_no_cost(v, f"{path}.{k}")
    elif isinstance(x, (list, tuple)):
        for n, v in enumerate(x):
            assert_no_cost(v, f"{path}[{n}]")
