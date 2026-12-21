"""F10 POST-DATED CHEQUES (owner decision D-083): the pure rules, no Frappe here (tests/paris/test_cheque_logic.py).

A cheque is Received (from a customer) or Issued (to a supplier). Its life:
  Pending Confirmation  registered by a branch manager; nothing in the ledger until an accountant confirms it
  In Hand               confirmed: a Payment Entry moved the amount between the party and the owner's cheque account
                        (cheques under collection for received ones, cheques issued for ours)
  Deposited             a received cheque handed to the bank; still under collection
  Cleared               the bank paid: a Journal Entry dated that day moves the amount to the real bank account (terminal)
  Bounced               the bank refused it: a NEW reversing Journal Entry dated that day puts the debt back on the party (terminal);
                        a received one also flags the customer
  Returned / Cancelled  handed back, or registered by mistake: the same reversing entry when something was posted (terminal)
History is never rewritten: nothing posted is cancelled, so a closed period is never touched and invoices already settled stay settled."""
import datetime as _dt
import re

STATUSES = ("Pending Confirmation", "In Hand", "Deposited", "Cleared", "Bounced", "Returned", "Cancelled")
TERMINAL = ("Cleared", "Bounced", "Returned", "Cancelled")
OPEN = ("Pending Confirmation", "In Hand", "Deposited")
# PILOT-GATE (review finding F10): a received cheque confirmed (In Hand) or handed to the bank (Deposited) already took the amount off the
# customer's account, but the bank has not paid it: for a credit-limit decision it is still the customer's debt until Cleared
UNCLEARED = ("In Hand", "Deposited")
DIRECTIONS = ("Received", "Issued")
MOVES = {
    "Pending Confirmation": ("In Hand", "Cancelled"),
    "In Hand": ("Deposited", "Cleared", "Bounced", "Returned", "Cancelled"),
    "Deposited": ("Cleared", "Bounced"),
}
REASON_FOR = ("Bounced", "Returned", "Cancelled")
MAX_AMOUNT = 10 ** 9
MAX_NO = 30
NO_RE = re.compile(r"^[A-Z0-9][A-Z0-9/-]*$")
MAX_AHEAD_DAYS = 730                # a post-dated cheque at most two years ahead
STALE_DAYS = 183                    # a cheque dated more than six months before it was received is stale
DEFAULT_DAYS_AHEAD = 7
MAX_DAYS_AHEAD = 60
MAX_LISTED = 10


def can_move(direction, old, new):
    if direction not in DIRECTIONS or new not in STATUSES:
        return False
    if direction == "Issued" and new == "Deposited":
        return False
    return new in MOVES.get(old, ())


def is_terminal(status):
    return status in TERMINAL


def ledger_action(old, new):
    if old == "Pending Confirmation":
        return "post_payment" if new == "In Hand" else None
    if new == "Cleared":
        return "transfer_to_bank"
    if new in ("Bounced", "Returned", "Cancelled"):
        return "reverse"
    return None


def flags_customer(direction, new):
    return direction == "Received" and new == "Bounced"


def needs_reason(new):
    return new in REASON_FOR


def _line(account, debit=0.0, credit=0.0, party_type=None, party=None):
    row = {"account": account, "debit": round(float(debit), 2), "credit": round(float(credit), 2)}
    if party_type:
        row["party_type"], row["party"] = party_type, party
    return row


def journal_lines(direction, action, amount, *, collection, issued, bank, party_account, party_type, party):
    """The Journal Entry lines of a clearing or a reversal (the Payment Entry of a confirmation is built by ERPNext itself)."""
    a = round(float(amount), 2)
    if direction == "Received":
        if action == "transfer_to_bank":
            return [_line(bank, debit=a), _line(collection, credit=a)]
        if action == "reverse":
            return [_line(party_account, debit=a, party_type=party_type, party=party), _line(collection, credit=a)]
    elif direction == "Issued":
        if action == "transfer_to_bank":
            return [_line(issued, debit=a), _line(bank, credit=a)]
        if action == "reverse":
            return [_line(issued, debit=a), _line(party_account, credit=a, party_type=party_type, party=party)]
    raise ValueError(f"no journal for {direction} {action}")


def norm_no(v):
    return re.sub(r"\s+", "", str(v or "")).upper()


def _date(v):
    if v is None or v == "":
        return None
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    return _dt.date.fromisoformat(str(v)[:10])


def check_cheque(c):
    """The field names that are wrong (empty list: the cheque is acceptable)."""
    bad = []
    if c.get("direction") not in DIRECTIONS:
        bad.append("direction")
    try:
        amount = float(c.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0
    if not (0 < amount <= MAX_AMOUNT):
        bad.append("amount")
    no = norm_no(c.get("cheque_no"))
    if not no or len(no) > MAX_NO or not NO_RE.match(no) or " " in str(c.get("cheque_no") or "").strip():
        bad.append("cheque_no")
    if not str(c.get("bank_name") or "").strip():
        bad.append("bank_name")
    try:
        cd, ro = _date(c.get("cheque_date")), _date(c.get("received_on")) or _dt.date.today()
    except ValueError:
        cd, ro = None, None
    if not cd or (cd - ro).days > MAX_AHEAD_DAYS or (ro - cd).days > STALE_DAYS:
        bad.append("cheque_date")
    return bad


def days_ahead(v):
    if v is None or v == "":
        return DEFAULT_DAYS_AHEAD
    n = int(v)
    if not 0 <= n <= MAX_DAYS_AHEAD:
        raise ValueError(n)
    return n


def due(rows, today, ahead):
    """Open cheques (pending, in hand, deposited) dated up to `ahead` days from today, late ones included; oldest first."""
    today = _date(today)
    limit = today + _dt.timedelta(days=int(ahead))
    out = [r for r in rows if r.get("status") in OPEN and _date(r.get("cheque_date")) and _date(r["cheque_date"]) <= limit]
    return sorted(out, key=lambda r: (_date(r["cheque_date"]), str(r.get("name"))))


def to_alert(rows, today, ahead):
    return [r for r in due(rows, today, ahead) if not r.get("alerted_on")]


def owner_message(rows, today, ahead=None):
    """The owner's WhatsApp text (queued only, never sent here)."""
    rec = [r for r in rows if r.get("direction") == "Received"]
    iss = [r for r in rows if r.get("direction") == "Issued"]
    t_rec = sum(float(r.get("amount") or 0) for r in rec)
    t_iss = sum(float(r.get("amount") or 0) for r in iss)
    until = _date(today) + _dt.timedelta(days=int(ahead)) if ahead is not None else _date(today)
    text = (f"PARIS - شيكات مستحقة حتى {until.isoformat()}\n"
            f"شيكات واردة: {len(rec)} - الإجمالي: {t_rec:,.2f}\n"
            f"شيكات صادرة: {len(iss)} - الإجمالي: {t_iss:,.2f}")
    ordered = sorted(rows, key=lambda r: (_date(r.get("cheque_date")) or _dt.date.max, -float(r.get("amount") or 0)))
    for r in ordered[:MAX_LISTED]:
        kind = "وارد" if r.get("direction") == "Received" else "صادر"
        text += f"\n- {kind} {r.get('party_name') or r.get('party')}: {float(r.get('amount') or 0):,.2f} ({_date(r.get('cheque_date')).isoformat()})"
    if len(ordered) > MAX_LISTED:
        text += f"\nو {len(ordered) - MAX_LISTED} شيكات أخرى في التطبيق"
    return text[:1000]


def credit_exposure_problem(limit, outstanding, uncleared, new_amount, tol=0.01):
    """PILOT-GATE (F10): None, or the refusal text, when a new credit sale of `new_amount` would take the customer above `limit` once the
    received cheques not yet cleared (`uncleared`, already off the ledger balance `outstanding`) are counted back. No limit (0) = not this rule
    (ERPNext's own check). Only refuses because of uncleared cheques: without them ERPNext's own check decides, as before."""
    limit, outstanding, uncleared, new_amount = (float(x or 0) for x in (limit, outstanding, uncleared, new_amount))
    if limit <= 0 or uncleared <= tol or new_amount <= tol:
        return None
    if outstanding + uncleared + new_amount <= limit + tol:
        return None
    return (f"the credit limit is {limit:,.2f}; the customer owes {outstanding:,.2f} plus {uncleared:,.2f} in cheques the bank has not paid yet, "
            f"and this sale adds {new_amount:,.2f}")
