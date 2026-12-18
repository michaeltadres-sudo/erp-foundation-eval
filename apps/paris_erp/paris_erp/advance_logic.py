"""F16 EMPLOYEE ADVANCES DEDUCTED FROM PAY / سلف الموظفين (owner decision D-083): the pure rules (no Frappe). The Frappe side is advances.py.

An advance is an amount paid to an employee (from a treasury account or from a branch drawer during a shift) and repaid by deductions from his
monthly pay: one time, or N equal monthly instalments from a first month. The payroll itself stays the owner's monthly payroll sheet (outside
the system): for each month the sheet shows per employee the instalment due, what was deducted and what is left. A month that was not deducted
is caught up the next month; a partial deduction leaves the rest due; an early repayment lowers the later dues."""
import csv
import datetime as dt
import io

MAX_INSTALMENTS = 24
MAX_AMOUNT = 1_000_000.0
MIN_INSTALMENT = 1.0
PLANS = ("One-time", "Monthly")
STATUSES = ("Pending", "Approved", "Payment Pending", "Paid", "Repaid", "Rejected", "Cancelled")
TERMINAL = ("Rejected", "Cancelled")
WAITING_PAYMENT = ("Approved", "Payment Pending")
DAYS_BACK = 31          # an advance is registered within a month of the day it was given
DAYS_AHEAD = 31
FIRST_MONTH_MAX = 12    # the first deduction is at most a year after the advance
TOL = 0.005

MOVES = {
    "Pending": ("Approved", "Rejected", "Cancelled"),
    "Approved": ("Payment Pending", "Paid", "Cancelled"),
    "Payment Pending": ("Paid", "Approved"),          # the drawer's cash move posted, or rejected by the branch manager
    "Paid": ("Repaid", "Cancelled"),                  # Cancelled only while no deduction was ever recorded (checked by the Frappe side)
    "Repaid": ("Paid",),                              # a deduction reversed
}


def money(v):
    return round(float(v) + 0.0, 2)


def _num(v):
    if isinstance(v, bool):
        raise ValueError("amount")
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError("amount") from None
    if x != x or x in (float("inf"), float("-inf")):
        raise ValueError("amount")
    return x


def month_start(v):
    """The first day of the month of v: a date, a datetime, "YYYY-MM" or "YYYY-MM-DD". Anything else raises ValueError."""
    if isinstance(v, dt.datetime):
        return dt.date(v.year, v.month, 1)
    if isinstance(v, dt.date):
        return dt.date(v.year, v.month, 1)
    if not isinstance(v, str) or not v.strip():
        raise ValueError("month")
    s = v.strip()
    try:
        if len(s) == 7:
            d = dt.datetime.strptime(s, "%Y-%m").date()
        else:
            d = dt.datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("month") from None
    return dt.date(d.year, d.month, 1)


def add_months(d, n):
    m = d.year * 12 + (d.month - 1) + int(n)
    return dt.date(m // 12, m % 12 + 1, 1)


def month_end(d):
    return add_months(month_start(d), 1) - dt.timedelta(days=1)


def default_first_month(advance_date):
    return add_months(month_start(advance_date), 1)


def instalments(amount, plan, n):
    """The amounts of the instalments: equal, the last one takes the rounding. Raises ValueError for a plan that cannot be."""
    a = money(_num(amount))
    if a <= 0 or a > MAX_AMOUNT:
        raise ValueError("amount")
    if plan not in PLANS:
        raise ValueError("plan")
    if plan == "One-time":
        return [a]
    try:
        k = int(n)
    except (TypeError, ValueError):
        raise ValueError("plan") from None
    if k < 1 or k > MAX_INSTALMENTS:
        raise ValueError("plan")
    part = money(a / k)
    if part < MIN_INSTALMENT:
        raise ValueError("plan")
    parts = [part] * (k - 1)
    parts.append(money(a - sum(parts)))
    return parts


def schedule(amount, plan, n, first_month):
    first = month_start(first_month)
    return [(add_months(first, i), p) for i, p in enumerate(instalments(amount, plan, n))]


def _get(adv, key):
    return adv.get(key) if isinstance(adv, dict) else getattr(adv, key)


def month_line(adv, deductions, month):
    """One advance in one month of the payroll sheet. adv: amount, plan, instalments, first_month. deductions: (month, amount) of its live
    deductions. due = what the plan asks up to this month less what was deducted before it (a missed month is caught up), never more than
    what was left at the start of the month and never below 0."""
    month = month_start(month)
    amount = money(_num(_get(adv, "amount")))
    sched = schedule(amount, _get(adv, "plan"), _get(adv, "instalments"), _get(adv, "first_month"))
    before = money(sum(_num(a) for m, a in deductions if month_start(m) < month))
    this = money(sum(_num(a) for m, a in deductions if month_start(m) == month))
    upto = money(sum(p for m, p in sched if m <= month))
    remaining_before = money(amount - before)
    due = money(max(0.0, min(remaining_before, upto - before)))
    return {"due": due, "deducted": this, "remaining_before": remaining_before, "remaining_after": money(amount - before - this)}


def deduction_problem(amount, remaining):
    """None when a deduction of `amount` may be recorded on an advance with `remaining` left; else the problem's code."""
    try:
        a = money(_num(amount))
    except ValueError:
        return "AMOUNT"
    if a <= 0:
        return "AMOUNT"
    if money(remaining) <= TOL:
        return "NOTHING_LEFT"
    if a > money(remaining) + TOL:
        return "MORE_THAN_REMAINING"
    return None


def needs_owner(amount, limit):
    """An advance above the owner's limit is approved by the owner himself. A limit of 0, empty or unreadable: every advance goes to him."""
    try:
        lim = float(limit)
    except (TypeError, ValueError):
        return True
    if lim != lim or lim <= 0:
        return True
    return money(_num(amount)) > money(lim) + TOL


def request_problems(d, today):
    """The fields of a request that are wrong (empty list: none)."""
    out = []
    try:
        a = money(_num(d.get("amount")))
        if a <= 0 or a > MAX_AMOUNT:
            out.append("amount")
    except ValueError:
        out.append("amount")
    try:
        instalments(d.get("amount"), d.get("plan"), 1 if d.get("plan") == "One-time" else d.get("instalments"))
    except ValueError as e:
        if str(e) != "amount":
            out.append("plan")
    adate = d.get("advance_date")
    if not isinstance(adate, dt.date) or adate < today - dt.timedelta(days=DAYS_BACK) or adate > today + dt.timedelta(days=DAYS_AHEAD):
        out.append("advance_date")
    else:
        try:
            fm = month_start(d.get("first_month"))
        except ValueError:
            fm = None
        if fm is None or fm < month_start(adate) or fm > add_months(month_start(adate), FIRST_MONTH_MAX):
            out.append("first_month")
    return out


def can_move(old, new):
    return new in MOVES.get(old, ())


def open_report(rows):
    """Open advances (status Paid) per employee and branch, and per branch. rows: name, employee, employee_name, branch, amount, deducted, status."""
    emp, br = {}, {}
    for r in rows:
        if r.get("status") != "Paid":
            continue
        rem = money(_num(r["amount"]) - _num(r.get("deducted") or 0))
        k = (r["employee"], r.get("branch"))
        e = emp.setdefault(k, {"employee": r["employee"], "employee_name": r.get("employee_name") or r["employee"], "branch": r.get("branch"),
                               "count": 0, "amount": 0.0, "deducted": 0.0, "remaining": 0.0, "advances": []})
        e["count"] += 1
        e["amount"] = money(e["amount"] + _num(r["amount"]))
        e["deducted"] = money(e["deducted"] + _num(r.get("deducted") or 0))
        e["remaining"] = money(e["remaining"] + rem)
        e["advances"].append(r["name"])
        b = br.setdefault(r.get("branch"), {"branch": r.get("branch"), "employees": set(), "count": 0, "remaining": 0.0})
        b["employees"].add(r["employee"])
        b["count"] += 1
        b["remaining"] = money(b["remaining"] + rem)
    branches = [dict(b, employees=len(b["employees"])) for _k, b in sorted(br.items(), key=lambda kv: str(kv[0]))]
    employees = sorted(emp.values(), key=lambda e: (str(e["branch"]), -e["remaining"], str(e["employee_name"])))
    return {"employees": employees, "branches": branches, "total_remaining": money(sum(b["remaining"] for b in branches))}


def payroll_rows(lines):
    """The month's lines (one per advance) grouped per employee: due, deducted, remaining after the month, and short (due not deducted)."""
    out = {}
    for ln in lines:
        k = (ln["employee"], ln.get("branch"))
        e = out.setdefault(k, {"employee": ln["employee"], "employee_name": ln.get("employee_name") or ln["employee"], "branch": ln.get("branch"),
                               "advances": [], "due": 0.0, "deducted": 0.0, "remaining": 0.0, "short": 0.0})
        e["advances"].append(ln["advance"])
        e["due"] = money(e["due"] + _num(ln["due"]))
        e["deducted"] = money(e["deducted"] + _num(ln["deducted"]))
        e["remaining"] = money(e["remaining"] + _num(ln["remaining_after"]))
        e["short"] = money(e["short"] + max(0.0, _num(ln["due"]) - _num(ln["deducted"])))
    return sorted(out.values(), key=lambda e: (str(e["branch"]), str(e["employee_name"])))


CSV_HEAD = ("الشهر", "كود الموظف", "الموظف", "الفرع", "السلف", "القسط المستحق", "المخصوم", "الباقي بعد الشهر", "لم يُخصم")


def _cell(v):
    s = str(v if v is not None else "")
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def csv_text(rows, month):
    """The month's sheet as CSV for Excel (UTF-8 with its mark, Arabic headers). A cell that a spreadsheet would read as a formula is quoted."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["PARIS - سلف الموظفين: الخصم من المرتب"])
    w.writerow(CSV_HEAD)
    m = month_start(month).strftime("%Y-%m")
    for r in rows:
        w.writerow([m, _cell(r["employee"]), _cell(r["employee_name"]), _cell(r["branch"]), _cell(" ".join(r["advances"])),
                    f"{r['due']:.2f}", f"{r['deducted']:.2f}", f"{r['remaining']:.2f}", f"{r['short']:.2f}"])
    return "﻿" + buf.getvalue()


def _plain(s):
    return "".join(ch for ch in str(s or "") if ch not in "<>&\"'")[:80]


def owner_message(adv, limit):
    return (f"PARIS - سلفة فوق حدك: {_plain(adv.get('employee_name'))} - فرع {_plain(adv.get('branch'))} - {money(adv['amount']):,.0f} جنيه "
            f"(الحد {money(limit or 0):,.0f}) - {_plain(adv.get('name'))} مستنية موافقتك")


def cashflow_items(rows, today, days=30):
    """For the cash flow forecast (F26): the money still to be paid out for approved advances, on their date (today when it has passed)."""
    end = today + dt.timedelta(days=int(days))
    out = []
    for r in rows:
        if r.get("status") not in WAITING_PAYMENT:
            continue
        d = max(r["advance_date"], today)
        if d <= end:
            out.append({"kind": "advances", "date": d, "amount": money(_num(r["amount"]))})
    return sorted(out, key=lambda x: x["date"])
