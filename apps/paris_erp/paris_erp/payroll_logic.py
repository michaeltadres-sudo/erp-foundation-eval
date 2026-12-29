"""D-146 monthly payroll and bonuses / penalties, the pure part: the month, the salary of a month, the commission, the net, the checks."""
import re

KINDS = ("Bonus", "Penalty")
MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


def month(text):
    m = MONTH_RE.match(str(text or ""))
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise ValueError("a month is YYYY-MM")
    return m.group(0)


def salary_for(rates, mon):
    """The monthly salary that holds in a month: the rate with the latest from_month on or before it (0 when none)."""
    ok = [r for r in rates or [] if str(r["from_month"]) <= mon]
    return float(max(ok, key=lambda r: str(r["from_month"]))["monthly_salary"]) if ok else 0.0


def _r(x):
    return round(float(x) + 1e-9, 2)


def held_split(due, held_percent):
    """The commission due (F5's, returns already taken back) and the owner's share held back against returns until the season ends. A month
    with more returned than sold takes the difference back and holds nothing."""
    gross = _r(due or 0)
    held = _r(gross * max(0.0, min(100.0, float(held_percent or 0))) / 100.0) if gross > 0 else 0.0
    return {"gross": gross, "held": held, "paid": _r(gross - held)}


def whole(x):
    x = float(x or 0)
    return int(x) if x == int(x) else x


def net_row(salary, commission_paid, bonuses, penalties, advance):
    return _r(float(salary or 0) + float(commission_paid or 0) + float(bonuses or 0) - float(penalties or 0) - float(advance or 0))


def adjustment_problem(kind, amount, reason):
    try:
        a = float(amount)
    except (TypeError, ValueError):
        return "BAD_PAYLOAD"
    if kind not in KINDS or not a > 0:
        return "BAD_PAYLOAD"
    return None


AR = {"employee_name": "الموظف", "branch": "الفرع", "salary": "المرتب", "pieces": "قطع مبيعة", "commission_gross": "العمولة",
      "commission_held": "محجوز للمرتجع", "commission_paid": "العمولة المصروفة", "bonuses": "مكافآت", "penalties": "خصومات",
      "advance": "قسط السلفة", "net": "الصافي"}
COLUMNS = ("employee_name", "branch", "salary", "pieces", "commission_gross", "commission_held", "commission_paid", "bonuses", "penalties",
           "advance", "net")


def csv_text(rows):
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([AR[c] for c in COLUMNS])
    for r in rows:
        w.writerow([("'" + str(r.get(c) or "")) if c in ("employee_name", "branch") and str(r.get(c) or "")[:1] in ("=", "+", "-", "@", "\t", "\r") else r.get(c) for c in COLUMNS])
    return "\ufeff" + buf.getvalue()
