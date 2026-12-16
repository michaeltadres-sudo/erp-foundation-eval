"""F26 30-DAY CASH FLOW FORECAST (owner decision D-085): the pure rules, no Frappe (cashflow.py is the Frappe side).

Per company, day by day from tomorrow to day 30:
  balance(day) = balance(day before) + money in - money out, starting from today's Cash + Bank balance.
Money in:  sales     the average money taken in from sales on that weekday (the last 8 weeks, only the days since the first sale counted)
           customers_due      customer invoices falling due that day x the share customers historically paid by the due date (no history: 100 %)
           customers_overdue  what is already overdue x the share of overdue money historically collected within 30 days (no history: 0 %,
                              prudent), spread evenly over the 30 days
           cheques_in         received cheques still open (in hand / deposited) on their date
Money out: suppliers  purchase invoice dues by their payment schedule (what is already paid consumes the earliest rows)
           cheques_out        our issued cheques still open, on their date
           expenses           the average daily branch expense of the last 8 weeks
Money due before tomorrow and not settled counts on day 1 (it is owed now); money after day 30 is left out (shown as "beyond").
The lowest projected balance and its day are given; the warning is on when it goes UNDER the owner's threshold (0 = under zero)."""
import datetime as dt
import math

HORIZON = 30
HISTORY_DAYS = 56                   # 8 weeks of sales / expenses history
RATE_FROM, RATE_TO = 120, 31        # collection history: invoices due between 120 and 31 days ago
LATE_WINDOW = 30                    # overdue money counted as collected when it comes in within 30 days after the due date
THRESHOLD_FIELD = "cashflow_min_balance"
DEFAULTS = {THRESHOLD_FIELD: 0}
MAX_THRESHOLD = 10 ** 10
TOL = 0.005
INFLOWS = ("sales", "customers_due", "customers_overdue", "cheques_in")
OUTFLOWS = ("suppliers", "cheques_out", "expenses")
DATED = ("customers_due", "cheques_in", "suppliers", "cheques_out")
CHEQUE_OPEN = {"Received": ("In Hand", "Deposited"), "Issued": ("In Hand",)}
WEEKDAYS_AR = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")

LABELS_AR = {
    "title": "توقع الكاش ٣٠ يوم", "company": "الشركة", "opening": "الكاش والبنك النهارده", "date": "اليوم", "weekday": "اليوم",
    "inflow": "داخل", "outflow": "خارج", "net": "الصافي", "balance": "الرصيد المتوقع", "lowest": "أقل رصيد متوقع",
    "threshold": "الحد الأدنى للرصيد", "end_balance": "الرصيد بعد ٣٠ يوم", "beyond": "مستحقات بعد ٣٠ يوم",
    "sales": "مبيعات الفروع (متوسط اليوم)", "customers_due": "فلوس عملاء مستحقة", "customers_overdue": "تحصيل متأخرات العملاء",
    "cheques_in": "شيكات واردة", "suppliers": "مستحقات الموردين", "cheques_out": "شيكات صادرة", "expenses": "مصروفات الفروع (متوسط)",
    "warning": "تحذير", "ok": "الرصيد فوق الحد طول الشهر", "on_time_rate": "نسبة السداد في الميعاد", "overdue_rate": "نسبة تحصيل المتأخرات",
    "NO_ON_TIME_HISTORY": "مفيش تاريخ سداد كفاية: الفواتير الجاية محسوبة كاملة", "NO_COLLECTION_HISTORY": "مفيش تاريخ تحصيل: المتأخرات محسوبة صفر",
    "SOURCE_NOT_INSTALLED": "مصدر مش موجود في النسخة دي", "SOURCE_PRESENT_NOT_READ": "مصدر موجود ولسه مش داخل في التوقع",
    "PENDING_CHEQUES_LEFT_OUT": "شيكات مستنية تأكيد مش محسوبة",
}


def scalar_arg(v):
    if v is None:
        return None
    if isinstance(v, (list, tuple, dict, set)):
        raise ValueError("not plain text")
    s = str(v).strip()
    return s or None


def norm_threshold(v):
    if v in (None, ""):
        return 0.0
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"the minimum balance is a number from 0 to {MAX_THRESHOLD}") from None
    if not math.isfinite(f) or f < 0 or f > MAX_THRESHOLD:
        raise ValueError(f"the minimum balance is a number from 0 to {MAX_THRESHOLD}")
    return f


def _date(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return dt.date.fromisoformat(str(v)[:10])


def _r(x):
    return round(float(x) + 0.0, 2)


def horizon_days(today, horizon=HORIZON):
    t = _date(today)
    return [t + dt.timedelta(days=i) for i in range(1, horizon + 1)]


# ---------------------------------------------------------------- payment schedule
def allocate(total, outstanding, rows, fallback_due):
    """What is still owed on one invoice, by due date. rows: [(due, amount)] of its payment schedule (any order); what is already paid
    (total - outstanding) consumes the earliest rows first; the rest is scaled to the outstanding (rounding / rounded total)."""
    out = float(outstanding or 0)
    if out <= TOL:
        return []
    if not rows:
        return [(_date(fallback_due), _r(out))]
    rows = sorted(((_date(d), float(a or 0)) for d, a in rows), key=lambda x: x[0])
    paid = max(0.0, float(total or 0) - out)
    left = []
    for d, a in rows:
        take = min(a, paid)
        paid -= take
        if a - take > TOL:
            left.append((d, a - take))
    s = sum(a for _, a in left)
    if s <= TOL:
        return [(rows[-1][0], _r(out))]
    return [(d, _r(a * out / s)) for d, a in left]


# ---------------------------------------------------------------- history
def _window(daily, today, history):
    t = _date(today)
    start = t - dt.timedelta(days=history)
    inside = {_date(d): float(a or 0) for d, a in daily.items() if start <= _date(d) < t}
    if not inside:
        return None, {}
    return min(inside), inside


def weekday_average(daily, today, history=HISTORY_DAYS):
    """{weekday (Monday 0): average amount}: each weekday's total over the history, divided by how many times that weekday occurs from the
    first day with money (inside the history) to yesterday."""
    first, inside = _window(daily, today, history)
    out = {k: 0.0 for k in range(7)}
    if first is None:
        return out
    t = _date(today)
    counts = {k: 0 for k in range(7)}
    d = first
    while d < t:
        counts[d.weekday()] += 1
        d += dt.timedelta(days=1)
    sums = {k: 0.0 for k in range(7)}
    for d, a in inside.items():
        sums[d.weekday()] += a
    return {k: (sums[k] / counts[k] if counts[k] else 0.0) for k in range(7)}


def daily_average(daily, today, history=HISTORY_DAYS):
    first, inside = _window(daily, today, history)
    if first is None:
        return 0.0
    return sum(inside.values()) / max(1, (_date(today) - first).days)


def collection_rates(invoices, today):
    """invoices: [{"due", "amount", "payments": [(date, amount)]}]. Only invoices due between 120 and 31 days ago count.
    on_time = paid by the due date / amount; overdue = of what was unpaid at the due date, the share paid within 30 days after it."""
    t = _date(today)
    lo, hi = t - dt.timedelta(days=RATE_FROM), t - dt.timedelta(days=RATE_TO)
    n, amt, by_due, unpaid, late = 0, 0.0, 0.0, 0.0, 0.0
    for i in invoices:
        due, a = _date(i["due"]), float(i.get("amount") or 0)
        if a <= TOL or not (lo <= due <= hi):
            continue
        n += 1
        paid_by = sum(float(x) for d, x in i.get("payments") or [] if _date(d) <= due)
        paid_late = sum(float(x) for d, x in i.get("payments") or [] if due < _date(d) <= due + dt.timedelta(days=LATE_WINDOW))
        on = min(a, max(0.0, paid_by))
        amt += a
        by_due += on
        u = a - on
        if u > TOL:
            unpaid += u
            late += min(u, max(0.0, paid_late))
    return {"on_time": (by_due / amt if amt > TOL else None), "overdue": (late / unpaid if unpaid > TOL else None), "invoices": n}


def rates_or_default(r):
    notes = []
    on_time, overdue = r.get("on_time"), r.get("overdue")
    if on_time is None:
        on_time = 1.0
        notes.append("NO_ON_TIME_HISTORY")
    if overdue is None:
        overdue = 0.0
        notes.append("NO_COLLECTION_HISTORY")
    return on_time, overdue, notes


def cheque_flows(rows):
    """The open cheques as dated flows; a received cheque still waiting for the accountant's confirmation is left out (counted)."""
    flows, pending = [], 0
    for c in rows:
        if c.get("status") == "Pending Confirmation":
            pending += 1
            continue
        if c.get("status") not in CHEQUE_OPEN.get(c.get("direction"), ()):
            continue
        flows.append({"kind": "cheques_in" if c["direction"] == "Received" else "cheques_out", "date": _date(c["cheque_date"]),
                      "amount": _r(c.get("amount") or 0)})
    return flows, pending


# ---------------------------------------------------------------- the forecast
def forecast(today, opening, threshold, dated, weekday_avg, expense_avg, overdue_total, rates, horizon=HORIZON):
    """dated: [{"kind" in DATED, "date", "amount"}]; rates: (on_time, overdue)."""
    on_time, overdue_rate = rates
    days = horizon_days(today, horizon)
    first, last = days[0], days[-1]
    by_day = {d: {"in": {k: 0.0 for k in INFLOWS}, "out": {k: 0.0 for k in OUTFLOWS}} for d in days}
    beyond = 0.0
    for f in dated:
        kind = f["kind"]
        if kind not in DATED:
            raise ValueError(f"unknown flow {kind}")
        d = max(_date(f["date"]), first)
        amount = float(f["amount"] or 0) * (on_time if kind == "customers_due" else 1.0)
        if d > last:
            beyond += float(f["amount"] or 0) if kind in OUTFLOWS else 0.0
            continue
        side = "in" if kind in INFLOWS else "out"
        by_day[d][side][kind] += amount
    per_day_overdue = float(overdue_total or 0) * float(overdue_rate) / horizon
    bal = float(opening or 0)
    out, totals = [], {"in": {k: 0.0 for k in INFLOWS}, "out": {k: 0.0 for k in OUTFLOWS}}
    for d in days:
        x = by_day[d]
        x["in"]["sales"] += float(weekday_avg.get(d.weekday(), 0.0))
        x["in"]["customers_overdue"] += per_day_overdue
        x["out"]["expenses"] += float(expense_avg or 0)
        inn = {k: _r(v) for k, v in x["in"].items()}
        outt = {k: _r(v) for k, v in x["out"].items()}
        i, o = _r(sum(inn.values())), _r(sum(outt.values()))
        bal = _r(bal + i - o)
        for k in INFLOWS:
            totals["in"][k] = _r(totals["in"][k] + inn[k])
        for k in OUTFLOWS:
            totals["out"][k] = _r(totals["out"][k] + outt[k])
        out.append({"date": d, "weekday": WEEKDAYS_AR[d.weekday()], "in": inn, "out": outt, "inflow": i, "outflow": o, "net": _r(i - o),
                    "balance": bal, "below": bal < float(threshold or 0) - TOL})
    low = min(out, key=lambda r: (r["balance"], r["date"]))
    first_below = next((r["date"] for r in out if r["below"]), None)
    return {"opening": _r(opening or 0), "threshold": _r(threshold or 0), "days": out, "totals": totals,
            "lowest": {"date": low["date"], "balance": low["balance"]}, "below": first_below is not None, "first_below": first_below,
            "end_balance": out[-1]["balance"], "beyond": _r(beyond)}


def warning_text(first_below):
    if not first_below:
        return ""
    d = _date(first_below)
    return f"الرصيد المتوقع هينزل تحت الحد اللي حددته يوم {WEEKDAYS_AR[d.weekday()]} {d.isoformat()}"
