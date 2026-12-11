"""F7 OVERDUE RECEIVABLES ALERTS (owner decision D-082): the pure rules, no Frappe here (tests/paris/test_overdue_logic.py).

Every credit invoice gets a due date: ERPNext's own due date when the invoice carries a payment terms template, otherwise the posting date plus the
customer's credit days (Customer.paris_credit_days; when empty or 0, the company setting PARIS Settings.overdue_default_credit_days; when that is empty
or 0 too, 30). The due date is fixed at submit (Sales Invoice.paris_due_date) so a later change of the credit days does not move old invoices.
The amount still owed is ERPNext's outstanding_amount (it already counts payments, partial payments and credit notes against the invoice).
An invoice is overdue from the day after its due date. Rows are grouped per customer and branch (the warehouse of the invoice's POS Profile; a
wholesale invoice with no POS Profile has no branch and is seen chain-wide only)."""
import datetime as _dt

DEFAULT_CREDIT_DAYS = 30
MAX_CREDIT_DAYS = 365
TOL = 0.005                         # an outstanding amount at or below this (rounding left over) is paid
BUCKETS = ("1-30", "31-60", "61-90", "90+")
BUCKET_FIELDS = {"1-30": "b_1_30", "31-60": "b_31_60", "61-90": "b_61_90", "90+": "b_90_plus"}
SCHEDULES = ("Weekly", "Monthly", "Every N days")
WEEK = 7
MAX_LISTED = 10                     # customers named in the owner's message; the rest are counted


def _date(v):
    if v is None or v == "":
        return None
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    return _dt.date.fromisoformat(str(v)[:10])


def _int(v):
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def check_credit_days(days):
    d = _int(days)
    if d < 0 or d > MAX_CREDIT_DAYS:
        raise ValueError(f"credit days must be between 0 and {MAX_CREDIT_DAYS}")
    return d


def credit_days(customer_days, default_days):
    """The customer's own credit days when set (> 0), else the company setting (> 0), else 30."""
    c, d = _int(customer_days), _int(default_days)
    if c > 0:
        return c
    return d if d > 0 else DEFAULT_CREDIT_DAYS


def due_date(posting_date, days, native_due=None, has_terms=False):
    """ERPNext's due date when the invoice has a payment terms template (its schedule is the agreement), else posting date + credit days."""
    if has_terms and native_due:
        return _date(native_due)
    return _date(posting_date) + _dt.timedelta(days=_int(days) if _int(days) > 0 else DEFAULT_CREDIT_DAYS)


def invoice_due(inv, days):
    """The due date of one invoice row: the one fixed at submit (paris_due_date), else computed now."""
    if inv.get("paris_due_date"):
        return _date(inv["paris_due_date"])
    return due_date(inv.get("posting_date"), days, inv.get("due_date"), bool(inv.get("payment_terms_template")))


def days_overdue(due, today):
    return (_date(today) - _date(due)).days


def bucket(days):
    if days is None or days <= 0:
        return None
    if days <= 30:
        return "1-30"
    if days <= 60:
        return "31-60"
    if days <= 90:
        return "61-90"
    return "90+"


def _r(x):
    return round(x + 0.0, 2)


def build_overdue(invoices, today, last_payments):
    """invoices: dicts with name, customer, customer_name, branch, due, outstanding, posting_date. One row per (customer, branch) with the
    overdue invoices (oldest first), the amount, the aging buckets, the most days overdue and the customer's last payment date.
    Rows come largest amount first (ties: most days overdue, then customer and branch for a stable order)."""
    today = _date(today)
    groups = {}
    for inv in invoices:
        out = float(inv.get("outstanding") or 0)
        if out <= TOL:
            continue
        days = days_overdue(inv["due"], today)
        b = bucket(days)
        if b is None:
            continue
        key = (inv["customer"], inv.get("branch") or None)
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"customer": inv["customer"], "customer_name": inv.get("customer_name") or inv["customer"], "branch": key[1],
                               "items": [], "overdue_amount": 0.0, "max_days_overdue": 0,
                               **{f: 0.0 for f in BUCKET_FIELDS.values()}}
        g["items"].append((days, inv["name"]))
        g["overdue_amount"] += out
        g[BUCKET_FIELDS[b]] += out
        g["max_days_overdue"] = max(g["max_days_overdue"], days)
    rows = []
    for g in groups.values():
        g["items"].sort(key=lambda x: (-x[0], x[1]))
        g["invoices"] = [n for _d, n in g.pop("items")]
        g["invoice_count"] = len(g["invoices"])
        g["overdue_amount"] = _r(g["overdue_amount"])
        for f in BUCKET_FIELDS.values():
            g[f] = _r(g[f])
        lp = (last_payments or {}).get(g["customer"])
        g["last_payment_date"] = _date(lp) if lp else None
        rows.append(g)
    rows.sort(key=lambda r: (-r["overdue_amount"], -r["max_days_overdue"], r["customer"], r["branch"] or ""))
    return rows


def customer_totals(rows):
    out = {}
    for r in rows:
        out[r["customer"]] = _r(out.get(r["customer"], 0.0) + r["overdue_amount"])
    return out


def scope_mode(chain_wide, manager):
    """all: the owner and the chain-wide roles; branches: a PARIS Branch Manager (his own branches only); refused: everyone else (a cashier)."""
    if chain_wide:
        return "all"
    return "branches" if manager else "refused"


def scope_rows(rows, allowed_branches):
    """None = every row; a list = only the rows of those branches (a row with no branch, a wholesale customer, is never a branch's)."""
    if allowed_branches is None:
        return list(rows)
    allowed = set(allowed_branches)
    return [r for r in rows if r.get("branch") and r["branch"] in allowed]


def normalize_schedule(s):
    return s if s in SCHEDULES else "Weekly"


def is_due(schedule, every_days, last_alert, today, override_days=None):
    """Whether a customer's overdue alert is due today. The customer's own interval (days, > 0) wins over the owner's schedule. Weekly: 7 days
    after the last alert; Monthly: once per calendar month (the first run of a new month); Every N days: N days after (N
    missing or 0: weekly). Never twice on one day; the first alert is due at once."""
    today = _date(today)
    last = _date(last_alert)
    if last is None:
        return True
    if last >= today:
        return False
    o = _int(override_days)
    if o > 0:
        return (today - last).days >= o
    s = normalize_schedule(schedule)
    if s == "Monthly":
        return (today.year, today.month) > (last.year, last.month)
    n = _int(every_days) if s == "Every N days" else WEEK
    return (today - last).days >= (n if n > 0 else WEEK)


def block_decision(enabled, threshold, overdue_amount, credit_sale, offline_sync):
    """(block, note). The owner's optional rule (default OFF): a new credit sale is refused while the customer's overdue amount is above the
    threshold (0 = any overdue amount). A cash sale is never refused. A sale made offline and synced later is posted (D-008) with a note."""
    amount = float(overdue_amount or 0)
    if not enabled or not credit_sale or amount <= TOL:
        return False, None
    if amount <= float(threshold or 0) + 1e-9:
        return False, None
    why = f"overdue {amount:,.2f} is above the owner's threshold {float(threshold or 0):,.2f}"
    if offline_sync:
        return False, f"posted from offline sync (D-008) although {why}"
    return True, why


def owner_message(rows, today):
    """The owner's WhatsApp text (queued only, never sent here): totals, then up to ten customers, largest first."""
    totals = customer_totals(rows)
    order = sorted(totals, key=lambda c: (-totals[c], c))
    names = {}
    for r in rows:
        names.setdefault(r["customer"], r["customer_name"])
    total = sum(totals.values())
    text = f"PARIS - ديون متأخرة حتى {_date(today).isoformat()}\nعدد العملاء: {len(totals)} - الإجمالي: {total:,.2f}"
    for c in order[:MAX_LISTED]:
        text += f"\n- {names[c]}: {totals[c]:,.2f}"
    if len(order) > MAX_LISTED:
        text += f"\nو {len(order) - MAX_LISTED} عملاء آخرين في التطبيق"
    return text[:1000]
