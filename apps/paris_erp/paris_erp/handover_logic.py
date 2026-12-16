"""F25 CASH HANDOVER FROM BRANCHES (owner decision D-085): the pure rules, no Frappe here (tests/paris/test_handover_logic.py).

Every cash movement out of a branch (to the main treasury, to the owner, a bank deposit, a courier) is a handover:
  Pending                    the sender (from the branch's cash) named the receiver; NOTHING is in the ledger
  Confirmed                  the named receiver counted exactly what was sent: one Journal Entry, receiving account debit, branch cash credit
  Confirmed with Difference  he counted another amount: the entry is for what he COUNTED (the cash that really arrived); the difference
                             (sent - counted; positive = short) is flagged, logged and the owner alerted
  Rejected                   the receiver says the money did not arrive: nothing posted, the owner alerted
  Cancelled                  withdrawn before any confirmation: nothing posted
The last four are final: a confirmed handover is never cancelled, edited or confirmed twice."""
import datetime as _dt
import math

STATUSES = ("Pending", "Confirmed", "Confirmed with Difference", "Rejected", "Cancelled")
TERMINAL = STATUSES[1:]
POSTED = ("Confirmed", "Confirmed with Difference")
KINDS = ("Main Treasury", "Owner", "Bank Deposit", "Courier")
SETTING_OF = {"Main Treasury": "handover_treasury_account", "Owner": "handover_owner_account", "Courier": "handover_transit_account",
              "Bank Deposit": None}
MAX_AMOUNT = 10 ** 8
TOL = 0.005
DEFAULT_LATE_HOURS = 24
MAX_LATE_HOURS = 240
MAX_LISTED = 10


def can_move(old, new):
    return old == "Pending" and new in TERMINAL


def is_terminal(status):
    return status in TERMINAL


def posts(status):
    return status in POSTED


def amount(v):
    """A positive amount of money with at most two decimals, below MAX_AMOUNT. "1,500" is read as 1500; anything else raises ValueError."""
    if v is None or isinstance(v, bool):
        raise ValueError("amount")
    if isinstance(v, str):
        s = v.strip().replace(",", "")
        if not s or any(c not in "0123456789." for c in s) or s.count(".") > 1:
            raise ValueError("amount")
        v = float(s)
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError("amount") from None
    if math.isnan(x) or math.isinf(x) or x <= 0 or x >= MAX_AMOUNT:
        raise ValueError("amount")
    if abs(round(x, 2) - x) > 1e-9:
        raise ValueError("amount")
    return round(x, 2)


def over_cash(book, pending, amount):
    """V25 (claim 3): a new handover may not take more than the branch cash the books show, less what is already handed over and still
    pending: True when pending + amount exceeds the book balance (a balance at or below zero takes nothing)."""
    try:
        b, p, a = float(book or 0), float(pending or 0), float(amount or 0)
    except (TypeError, ValueError):
        return True
    if any(math.isnan(x) or math.isinf(x) for x in (b, p, a)):
        return True
    return round(p + a, 2) > round(b, 2) + TOL


def outcome(sent, counted):
    """(status, difference) of a confirmation: difference = sent - counted, rounded to the piastre."""
    diff = round(float(sent) - float(counted), 2)
    if abs(diff) < TOL:
        return "Confirmed", 0.0
    return "Confirmed with Difference", diff


def journal_lines(from_account, to_account, counted, cost_center=None):
    """The one entry of a confirmation: the receiving account takes what was counted, the branch cash gives it."""
    if not from_account or not to_account or from_account == to_account:
        raise ValueError("accounts")
    x = round(float(counted), 2)
    if x <= 0:
        raise ValueError("amount")
    return [{"account": to_account, "debit": x, "credit": 0.0, "cost_center": cost_center},
            {"account": from_account, "debit": 0.0, "credit": x, "cost_center": cost_center}]


def setting_of(kind):
    if kind not in KINDS:
        raise ValueError("kind")
    return SETTING_OF[kind]


def needs_bank_ref(kind):
    return kind == "Bank Deposit"


def late_hours(v):
    if v in (None, ""):
        return DEFAULT_LATE_HOURS
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ValueError("late_hours") from None
    if n < 1 or n > MAX_LATE_HOURS or n != float(v):
        raise ValueError("late_hours")
    return n


def _dtm(v):
    if isinstance(v, _dt.datetime):
        return v
    return _dt.datetime.fromisoformat(str(v)[:19])


def age_hours(sent_on, now):
    return max(0.0, round((_dtm(now) - _dtm(sent_on)).total_seconds() / 3600.0, 1))


def pending(rows, now, hours=None):
    """The unconfirmed handovers, oldest first, each with its age in hours (and late when the owner's hours are given)."""
    out = []
    for r in rows:
        if r.get("status") != "Pending" or not r.get("sent_on"):
            continue
        x = dict(r)
        x["age_hours"] = age_hours(r["sent_on"], now)
        x["late"] = hours is not None and x["age_hours"] >= hours
        x["sent_on"] = str(r["sent_on"])
        x["amount"] = round(float(r.get("amount") or 0), 2)
        out.append(x)
    out.sort(key=lambda x: (-x["age_hours"], x["name"]))
    return out


def _day(v):
    if not v:
        return None
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    return _dt.date.fromisoformat(str(v)[:10])


def to_alert(rows, now, hours):
    """The late unconfirmed handovers not alerted yet today (each late one is raised again every morning until it is answered)."""
    today = _dtm(now).date()
    return [r for r in pending(rows, now, hours) if r["late"] and _day(r.get("alerted_on")) != today]


def owner_message(rows, now):
    total = round(sum(float(r["amount"]) for r in rows), 2)
    lines = [f"PARIS - تسليمات نقدية لم يؤكد استلامها: {len(rows)} بإجمالي {total:,.2f}"]
    for r in rows[:MAX_LISTED]:
        lines.append(f"{r['name']} | {r.get('branch') or ''} | {float(r['amount']):,.2f} | إلى {r.get('to_user') or ''} | منذ {r['age_hours']:g} ساعة")
    if len(rows) > MAX_LISTED:
        lines.append(f"و{len(rows) - MAX_LISTED} أخرى")
    return "\n".join(lines)[:1000]


def difference_message(name, branch, sent, counted, sender, receiver):
    """The owner's alert: a difference (counted given) or a rejection (counted None)."""
    if counted is None:
        return (f"PARIS - تنبيه: تم رفض استلام تسليم نقدية {name} من فرع {branch}: المبلغ المرسل {float(sent):,.2f} "
                f"(المرسل {sender}، المستلم {receiver}). لم يُسجل شيء في الحسابات.")[:1000]
    diff = round(float(sent) - float(counted), 2)
    kind = "عجز" if diff > 0 else "زيادة"
    return (f"PARIS - تنبيه فرق في تسليم نقدية {name} من فرع {branch}: المرسل {float(sent):,.2f} والمستلم فعلاً {float(counted):,.2f} "
            f"({kind} {abs(diff):,.2f}). المرسل {sender}، المستلم {receiver}.")[:1000]


# ---------------------------------------------------------------- X25 (owner decision D-121, fix for RF25 Q1): booking a difference
# On a confirmation with a difference (sent - counted): a shortage is booked as a receivable on the SENDER (party type Employee: debit the
# employee receivable account, credit the branch cash) and deducted later from his pay (F16 reads it); an excess is booked to a cash-over
# account (debit the branch cash, credit cash over). The owner alone may WAIVE a shortage: it goes to a cash-shortage expense instead. A
# difference that cannot be booked (no employee record of the sender, an account not set) stays Not Booked and F17 month close lists it.
DIFF_STATES = ("Not Booked", "Booked to Employee", "Booked to Cash Over", "Waived")
UNBOOKED = "Not Booked"
PARTY = "Employee"


def difference_kind(diff):
    """'shortage' (sent more than counted), 'excess' (counted more than sent) or None."""
    try:
        d = float(diff)
    except (TypeError, ValueError):
        return None
    if math.isnan(d) or math.isinf(d) or abs(d) < TOL:
        return None
    return "shortage" if d > 0 else "excess"


def _line(account, debit, credit, cost_center, party=None):
    return {"account": account, "debit": debit, "credit": credit, "party_type": PARTY if party else None, "party": party or None,
            "cost_center": cost_center}


def why_not_booked(diff, shortage_account=None, employee=None, cash_over_account=None):
    """The missing piece that keeps a difference from being booked (None: it can be booked, or there is nothing to book)."""
    kind = difference_kind(diff)
    if kind == "shortage":
        if not shortage_account:
            return "no_shortage_account"
        if not employee:
            return "no_employee"
    elif kind == "excess" and not cash_over_account:
        return "no_cash_over_account"
    return None


def booking_lines(diff, branch_cash, shortage_account=None, employee=None, cash_over_account=None, cost_center=None):
    """The entry that books a difference. Shortage: employee receivable (party = the sender as employee) debit, branch cash credit.
    Excess: branch cash debit, cash over credit. ValueError when it cannot be booked."""
    kind = difference_kind(diff)
    if kind is None or not branch_cash:
        raise ValueError("difference")
    x = round(abs(float(diff)), 2)
    if kind == "shortage":
        if not shortage_account or not employee or shortage_account == branch_cash:
            raise ValueError("shortage")
        return [_line(shortage_account, x, 0.0, cost_center, employee), _line(branch_cash, 0.0, x, cost_center)]
    if not cash_over_account or cash_over_account == branch_cash:
        raise ValueError("excess")
    return [_line(branch_cash, x, 0.0, cost_center), _line(cash_over_account, 0.0, x, cost_center)]


def waive_lines(difference_status, diff, branch_cash, shortage_account=None, employee=None, expense_account=None, cost_center=None):
    """The owner's waiver of a shortage: the cash-shortage expense takes it. Booked to the employee: off his account (expense debit,
    employee receivable credit, party = him). Never booked: straight from the branch cash (expense debit, branch cash credit)."""
    if difference_kind(diff) != "shortage" or not expense_account or expense_account in (branch_cash, shortage_account):
        raise ValueError("waive")
    x = round(float(diff), 2)
    if difference_status == "Booked to Employee":
        if not shortage_account or not employee:
            raise ValueError("waive")
        return [_line(expense_account, x, 0.0, cost_center), _line(shortage_account, 0.0, x, cost_center, employee)]
    if difference_status == UNBOOKED:
        if not branch_cash:
            raise ValueError("waive")
        return [_line(expense_account, x, 0.0, cost_center), _line(branch_cash, 0.0, x, cost_center)]
    raise ValueError("waive")


def waive_refusal(status, difference_status, diff):
    """None when the owner may waive this difference; otherwise the refusal code."""
    if status != "Confirmed with Difference" or difference_kind(diff) != "shortage":
        return "NOT_A_SHORTAGE"
    if difference_status == "Waived":
        return "ALREADY_WAIVED"
    if difference_status not in ("Booked to Employee", UNBOOKED):
        return "NOT_A_SHORTAGE"
    return None


def book_refusal(status, difference_status, diff):
    """None when a difference still waits to be booked (Not Booked); otherwise the refusal code."""
    if status != "Confirmed with Difference" or difference_kind(diff) is None:
        return "NO_DIFFERENCE"
    if difference_status != UNBOOKED:
        return "ALREADY_BOOKED"
    return None


def still_owed(amount, balance):
    """A shortage booked to an employee is waived only while his account still holds at least that much (not deducted from his pay yet)."""
    try:
        a, b = float(amount), float(balance)
    except (TypeError, ValueError):
        return False
    if math.isnan(b) or math.isinf(b):
        return False
    return round(b, 2) + TOL >= round(a, 2)


def unbooked(rows):
    """F17 month close: the confirmed differences not booked yet."""
    return [r for r in rows if r.get("difference_status") == UNBOOKED and difference_kind(r.get("difference"))]


def deductions(rows, balances):
    """F16: per employee, what to deduct from his pay = what his receivable account still holds (after any recovery), never more than the
    shortages booked to him and not waived. Rows with nothing left are dropped."""
    per = {}
    for r in rows:
        if r.get("difference_status") != "Booked to Employee" or not r.get("difference_employee") or difference_kind(r.get("difference")) != "shortage":
            continue
        e = per.setdefault(r["difference_employee"], {"booked": 0.0, "handovers": [], "branches": []})
        e["booked"] += float(r["difference"])
        e["handovers"].append(r["name"])
        if r.get("branch") and r["branch"] not in e["branches"]:
            e["branches"].append(r["branch"])
    out = []
    for emp in sorted(per):
        try:
            held = float((balances or {}).get(emp) or 0)
        except (TypeError, ValueError):
            held = 0.0
        x = round(max(0.0, min(per[emp]["booked"], held)), 2)
        if x >= TOL:
            out.append({"employee": emp, "to_deduct": x, "handovers": sorted(per[emp]["handovers"]), "branches": sorted(per[emp]["branches"])})
    return out


def waive_message(name, branch, amount, reason):
    return (f"PARIS - إعفاء من عجز تسليم نقدية {name} من فرع {branch}: {float(amount):,.2f} اتسجل مصروف عجز نقدية بدل ما يتخصم من المرتب. "
            f"السبب: {str(reason or '')[:200]}")[:1000]
