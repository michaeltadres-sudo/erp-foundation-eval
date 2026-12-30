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


def net_row(salary, commission_paid, bonuses, penalties, advance, piece=0):
    return _r(float(salary or 0) + float(commission_paid or 0) + float(piece or 0) + float(bonuses or 0) - float(penalties or 0) - float(advance or 0))


# ---------------------------------------------------------------- PIECE-1: piece pay
DEFECT_PAY = ("None", "Half", "Full")
MAX_PIECES = 100000            # one worker, one stage, one day


def defect_factor(setting):
    """A defective piece: not paid (None, also for anything unknown: the careful choice), half, or in full; the owner's setting."""
    return {"Half": 0.5, "Full": 1.0}.get(str(setting or ""), 0.0)


def piece_rate_for(rates, operation, item, mon):
    """The rate of a stage in a month: the model's own rate when there is one, else the stage's; the latest from_month on or before the month.
    None when the stage has no rate yet (the sheet pays 0 and flags it)."""
    def latest(cands):
        ok = [r for r in cands if str(r["from_month"]) <= mon]
        return float(max(ok, key=lambda r: str(r["from_month"]))["rate"]) if ok else None
    own = latest([r for r in rates or [] if r["operation"] == operation and item and r.get("item") == item])
    return own if own is not None else latest([r for r in rates or [] if r["operation"] == operation and not r.get("item")])


def piece_pay(logs, rates, mon, defect_setting):
    """{employee: {"amount", "good", "defective", "no_rate": [stages]}} of the month's APPROVED production days."""
    f = defect_factor(defect_setting)
    out = {}
    for x in logs or []:
        e = out.setdefault(x["employee"], {"amount": 0.0, "good": 0.0, "defective": 0.0, "no_rate": []})
        good, bad = float(x.get("good_qty") or 0), float(x.get("defective_qty") or 0)
        e["good"] += good
        e["defective"] += bad
        rate = piece_rate_for(rates, x["operation"], x.get("item"), mon)
        if rate is None:
            if x["operation"] not in e["no_rate"]:
                e["no_rate"].append(x["operation"])
            continue
        e["amount"] = _r(e["amount"] + rate * (good + f * bad))
    for e in out.values():
        e["good"], e["defective"] = whole(e["good"]), whole(e["defective"])
    return out


def oldest_day(today):
    """PIECE-1 review 1 #6: the first day a production day may be recorded for: the start of the previous month (an older sheet is not rewritten)."""
    y, m = int(str(today)[:4]), int(str(today)[5:7])
    y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return f"{y:04d}-{m:02d}-01"


def log_problem(good, defective):
    """Whole pieces, none negative, at least one, at most MAX_PIECES a day."""
    try:
        g, d = float(good), float(defective or 0)
    except (TypeError, ValueError):
        return "BAD_PAYLOAD"
    if g < 0 or d < 0 or g != int(g) or d != int(d) or g + d <= 0 or g + d > MAX_PIECES:
        return "BAD_PAYLOAD"
    return None


def adjustment_problem(kind, amount, reason):
    try:
        a = float(amount)
    except (TypeError, ValueError):
        return "BAD_PAYLOAD"
    if kind not in KINDS or not a > 0:
        return "BAD_PAYLOAD"
    return None


AR = {"employee_name": "الموظف", "branch": "الفرع", "salary": "المرتب", "pieces": "قطع مبيعة", "commission_gross": "العمولة",
      "commission_held": "محجوز للمرتجع", "commission_paid": "العمولة المصروفة", "piece_pay": "أجر القطعة", "pieces_made": "قطع اتعملت",
      "pieces_defective": "قطع بايظة", "piece_no_rate": "مراحل مالهاش سعر",
      "piece_mode_mismatch": "قطع في شهر مرتبه شهري", "bonuses": "مكافآت", "penalties": "خصومات",
      "advance": "قسط السلفة", "net": "الصافي"}
COLUMNS = ("employee_name", "branch", "salary", "pieces", "commission_gross", "commission_held", "commission_paid", "piece_pay", "pieces_made",
           "pieces_defective", "piece_no_rate", "piece_mode_mismatch", "bonuses", "penalties", "advance", "net")


def csv_text(rows):
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([AR[c] for c in COLUMNS])
    for r in rows:
        r = dict(r, piece_no_rate="، ".join(str(x) for x in (r.get("piece_no_rate") or [])), piece_mode_mismatch="نعم" if r.get("piece_mode_mismatch") else "")
        w.writerow([("'" + str(r.get(c) or "")) if c in ("employee_name", "branch", "piece_no_rate") and str(r.get(c) or "")[:1] in ("=", "+", "-", "@", "\t", "\r") else r.get(c) for c in COLUMNS])
    return "\ufeff" + buf.getvalue()
