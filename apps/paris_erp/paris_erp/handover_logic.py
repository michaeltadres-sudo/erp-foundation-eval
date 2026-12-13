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
