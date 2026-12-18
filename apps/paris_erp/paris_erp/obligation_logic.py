"""F34 FIXED OBLIGATIONS REMINDERS / الالتزامات الثابتة (owner decision D-086): the pure rules (no Frappe), tested by tests/paris/test_obligation_logic.py.
The Frappe side (doctype events, permissions, actions, reminders, the phone page) is obligations.py."""
import calendar
import datetime as dt

KINDS = ("Rent", "Electricity", "Water", "Gas", "Phone / Internet", "Social Insurance", "Tax (via accountant)", "Lease Contract", "Licence",
         "Commercial Registry", "Insurance Policy", "Subscription", "Other")
DOCUMENT_KINDS = ("Lease Contract", "Licence", "Commercial Registry", "Insurance Policy")      # a document that expires and is renewed
REMINDER_ONLY_KINDS = ("Tax (via accountant)",)        # the accountant computes and pays; the system only reminds (no tax rule here)
KIND_AR = {"Rent": "إيجار", "Electricity": "كهربا", "Water": "مية", "Gas": "غاز", "Phone / Internet": "تليفون / إنترنت", "Social Insurance": "تأمينات",
           "Tax (via accountant)": "ضرايب (عن طريق المحاسب)", "Lease Contract": "عقد إيجار", "Licence": "رخصة", "Commercial Registry": "سجل تجاري",
           "Insurance Policy": "بوليصة تأمين", "Subscription": "اشتراك", "Other": "تاني"}
RECURRENCE = {"None": 0, "Monthly": 1, "Every 2 months": 2, "Quarterly": 3, "Every 6 months": 6, "Yearly": 12}
PAYMENT_DOCTYPES = ("Payment Entry", "Journal Entry")
DEFAULT_REMINDER_DAYS = 7
MAX_REMINDER_DAYS = 365
MAX_AMOUNT = 100_000_000
MESSAGE_PREFIX = "PARIS - الالتزامات:"          # every message this feature queues starts with it (the owner's only; see obligations.q_whatsapp)


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def money(v):
    return round(_num(v), 2)


def months(recurrence):
    if recurrence in (None, ""):
        return 0
    if recurrence not in RECURRENCE:
        raise ValueError(f"unknown recurrence {recurrence}")
    return RECURRENCE[recurrence]


def add_months(d, n, anchor_day=None):
    """d plus n months on the anchor day (the first due date's day), clamped to the month's last day: 31 Jan -> 28 Feb -> 31 Mar."""
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    day = min(int(anchor_day or d.day), calendar.monthrange(y, m)[1])
    return dt.date(y, m, day)


def next_due(due, recurrence, anchor_day=None):
    n = months(recurrence)
    return add_months(due, n, anchor_day) if n else None


def norm_reminder_days(v):
    """The owner's default number of days before the due date (PARIS Settings obligation_reminder_days). Empty: the default."""
    if v in (None, ""):
        return DEFAULT_REMINDER_DAYS
    if isinstance(v, float) and not v.is_integer():
        raise ValueError("reminder days must be a whole number")
    try:
        n = int(str(v).strip()) if not isinstance(v, (int, float)) else int(v)
    except (TypeError, ValueError):
        raise ValueError("reminder days must be a whole number") from None
    if not 0 <= n <= MAX_REMINDER_DAYS:
        raise ValueError(f"reminder days must be between 0 and {MAX_REMINDER_DAYS}")
    return n


def effective_days(own, default):
    """The obligation's own number of days when set (above 0), else the owner's default."""
    try:
        own = int(own or 0)
    except (TypeError, ValueError):
        own = 0
    return own if own > 0 else int(default)


def reminder_due(due, today, days, reminded_for):
    """Remind when the due date is within `days` days (or passed) and no reminder was given for THIS due date yet."""
    if not due:
        return False
    return (due - today).days <= int(days) and reminded_for != due


def problems(o):
    """The fields of an obligation that are wrong (empty list: fine)."""
    bad = []
    if len(str(o.get("title") or "").strip()) < 3:
        bad.append("title")
    if o.get("kind") not in KINDS:
        bad.append("kind")
    if not o.get("due_date"):
        bad.append("due_date")
    a = o.get("amount")
    try:
        a = float(a or 0)
        if not 0 <= a <= MAX_AMOUNT:
            bad.append("amount")
    except (TypeError, ValueError):
        bad.append("amount")
    if (o.get("recurrence") or "None") not in RECURRENCE:
        bad.append("recurrence")
    r = o.get("reminder_days")
    if r not in (None, ""):
        try:
            if not 0 <= int(r) <= MAX_REMINDER_DAYS:
                bad.append("reminder_days")
        except (TypeError, ValueError):
            bad.append("reminder_days")
    return bad


def payment_key(doctype, name):
    return f"{doctype}::{name}"


def payment_problem(pay, ob):
    """Why this payment document cannot mark the obligation paid (a code), or None. pay: doctype, docstatus, company, payment_type (Payment Entry),
    linked_to (the obligation it already marks, if any). Only an existing SUBMITTED document of the same company that pays money out; one
    document marks one obligation."""
    if pay.get("doctype") not in PAYMENT_DOCTYPES:
        return "PAYMENT_KIND"
    if int(pay.get("docstatus") or 0) != 1:
        return "PAYMENT_NOT_SUBMITTED"
    if pay.get("company") != ob.get("company"):
        return "PAYMENT_OTHER_COMPANY"
    if pay.get("doctype") == "Payment Entry" and pay.get("payment_type") != "Pay":
        return "PAYMENT_NOT_OUT"
    if pay.get("linked_to") and pay.get("linked_to") != ob.get("name"):
        return "PAYMENT_ALREADY_LINKED"
    return None


def mismatch(expected, paid):
    """(flag, paid - expected). Flagged, never refused: rent may be paid with a late fee or in part. No expected amount: nothing to compare."""
    e, p = _num(expected), _num(paid)
    if e <= 0:
        return False, 0.0
    if abs(p - e) < 0.01:
        return False, 0.0
    return True, round(p - e, 2)


def done_as(kind, has_payment, has_new_date):
    if has_payment:
        return "Paid"
    if has_new_date or kind in DOCUMENT_KINDS:
        return "Renewed"
    return "Done"


def cashflow_items(rows, today, days=30):
    """For the cash flow forecast (F26): money OUT for every Open obligation with an amount, on its due date (today when it has passed), and its
    next recurrences inside the window (marked projected; they are created only when the current one is marked done)."""
    end = today + dt.timedelta(days=int(days))
    out = []
    for r in rows:
        if r.get("status") != "Open" or money(r.get("amount")) <= 0 or not r.get("due_date"):
            continue
        due = r["due_date"]
        if due <= end:
            out.append({"kind": "obligations", "date": max(due, today), "amount": money(r["amount"])})
        n = months(r.get("recurrence"))
        nxt = add_months(due, n, r.get("due_day")) if n else None
        while nxt and nxt <= end:
            if nxt >= today:
                out.append({"kind": "obligations", "date": nxt, "amount": money(r["amount"]), "projected": True})
            nxt = add_months(nxt, n, r.get("due_day"))
    return sorted(out, key=lambda x: (x["date"], x["amount"]))


def owner_message(o, today):
    """The owner's WhatsApp reminder (queued Pending, never sent here), Egyptian Arabic."""
    left = (o["due_date"] - today).days
    when = f"متأخر {-left} يوم" if left < 0 else ("النهارده" if left == 0 else f"باقي {left} يوم")
    amount = money(o.get("amount"))
    parts = [MESSAGE_PREFIX, f"{KIND_AR.get(o.get('kind'), o.get('kind') or '')}: {o.get('title') or ''}"]
    if o.get("name"):
        parts.append(f"({o['name']})")
    if o.get("branch"):
        parts.append(f"- فرع {o['branch']}")
    parts.append(f"- ميعاده {o['due_date'].isoformat()} ({when})")
    if amount > 0:
        parts.append(f"- المبلغ {amount:,.0f}")
    if o.get("kind") in REMINDER_ONLY_KINDS:
        parts.append("- تذكير بس: المحاسب هو اللي بيحسب ويدفع")
    return " ".join(parts)
