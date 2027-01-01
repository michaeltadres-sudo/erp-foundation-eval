"""F17 PRE-MONTH-CLOSE CHECKLIST (owner decision D-083): the pure rules, no Frappe here (tests/paris/test_month_close_logic.py).

The checklist lists, per company and branch, what is not settled before a month is closed. Each line has a count; a line whose feature is not
installed (F1 seasons, F4 stocktake, F7 overdue, F9 bank, F10 cheques, F12 expenses, F13 supplier returns) is skipped cleanly. The owner chooses
which lines BLOCK the close (DEFAULT_BLOCKING below); the others are warnings. A blocking line that is still open, or that could not be counted
(its source failed: fail closed), must be waived with a written reason before the month is closed.

Closing a month = an ERPNext Accounting Period for that company and month that closes every period-closing doctype, with NO exempted role
(nobody posts in it, the owner included, until he reopens it). Reopening disables that period (it is never deleted: the history stays)."""
import calendar
import datetime as _dt
import re

MIN_REASON = 10
PREFIX = "PARIS MCL "
MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
EARLIEST_YEAR = 2000

# id -> Arabic label (Michael's screen), English label, the feature it needs (None: ERPNext's own data, always there), blocking by default
LINES = {
    "drafts": {"ar": "مستندات مسودة لم تُعتمد", "en": "Unsubmitted drafts", "source": None, "block": True},
    "open_shifts": {"ar": "ورديات كاشير مفتوحة", "en": "Open POS shifts", "source": None, "block": True},
    # Fable review: a closing in draft / Queued / Failed, or a submitted POS Invoice not consolidated, is a sale not posted to the books yet
    "pos_unposted": {"ar": "مبيعات كاشير لم تُرحّل للحسابات", "en": "POS sales not posted yet", "source": None, "block": True},
    "cash_diff": {"ar": "فروق نقدية بدون تفسير", "en": "Cash differences not explained", "source": None, "block": True},
    "bank_unreconciled": {"ar": "سطور بنك / إنستاباي غير مطابقة", "en": "Unreconciled bank / InstaPay lines", "source": "F9", "block": True},
    "cheques_due": {"ar": "شيكات مستحقة لم تُصرف", "en": "Cheques due, not cleared", "source": "F10", "block": False},
    "cheques_bounced": {"ar": "شيكات مرتجعة هذا الشهر", "en": "Cheques bounced this month", "source": "F10", "block": False},
    "expenses_pending": {"ar": "مصروفات تنتظر الاعتماد", "en": "Expenses awaiting approval", "source": "F12", "block": True},
    "returns_no_credit": {"ar": "مرتجعات للموردين بدون إشعار دائن", "en": "Supplier returns awaiting a credit note", "source": "F13", "block": False},
    "stocktake_pending": {"ar": "فروق جرد تنتظر الاعتماد", "en": "Stocktake differences awaiting approval", "source": None, "block": True},
    "negative_stock": {"ar": "أصناف رصيدها بالسالب", "en": "Items with negative stock", "source": None, "block": True},
    "no_season": {"ar": "فواتير شراء بدون موسم", "en": "Purchase invoices without a season", "source": "F1", "block": False},
    "overdue_customers": {"ar": "عملاء متأخرين في السداد", "en": "Overdue customers", "source": "F7", "block": False},
}
LINE_IDS = tuple(LINES)
DEFAULT_BLOCKING = frozenset(k for k, v in LINES.items() if v["block"])

# How each feature is detected on a site (the Frappe side probes these; a test may replace an entry).
SOURCES = {
    "F1": ("field", "Purchase Invoice Item", "paris_season"),
    "F4": ("doctype", "PARIS Stocktake"),
    "F7": ("doctype", "PARIS Overdue Alert"),
    "F9": ("doctype", "PARIS Bank Statement"),
    "F10": ("doctype", "PARIS Cheque"),
    "F12": ("doctype", "PARIS Expense"),
    "F13": ("doctype", "PARIS Supplier Alert"),
}

# Always closed by the lock, whatever ERPNext's own hook list says (the four the owner named first).
REQUIRED_CLOSED = ("Sales Invoice", "Purchase Invoice", "Payment Entry", "Journal Entry", "Stock Entry")
# ERPNext 16's own period_closing_doctypes (erpnext/hooks.py): its validate hook refuses saving / submitting them in a closed Accounting Period.
ERPNEXT_PERIOD_DOCTYPES = ("Sales Invoice", "Purchase Invoice", "Journal Entry", "Bank Clearance", "Stock Entry", "Dunning", "Invoice Discounting",
                           "Payment Entry", "Period Closing Voucher", "Process Deferred Accounting", "Asset", "Asset Capitalization", "Asset Repair",
                           "Delivery Note", "Landed Cost Voucher", "Purchase Receipt", "Stock Reconciliation", "Subcontracting Receipt")
# Fable review B2 / B3: the PARIS lock itself (guard_document) also refuses cancel, update after submit and delete of these, and covers the POS
# documents ERPNext's period check does not know (a POS Invoice writes no GL). Bank Clearance has no date of its own (ERPNext skips it too).
POS_DOCTYPES = ("POS Invoice", "POS Opening Entry", "POS Closing Entry")
LOCKED_DOCTYPES = tuple(d for d in REQUIRED_CLOSED + ERPNEXT_PERIOD_DOCTYPES + POS_DOCTYPES if d != "Bank Clearance")
LOCKED_DOCTYPES = tuple(dict.fromkeys(LOCKED_DOCTYPES))
LOCK_EVENTS = ("before_validate", "validate", "before_submit", "before_cancel", "before_update_after_submit", "on_trash")
PERIOD_EVENTS = ("before_insert", "before_validate", "validate", "on_trash", "before_rename")
_LOCK_DATE = {"Asset": "available_for_use_date", "Asset Repair": "completion_date", "Period Closing Voucher": "period_end_date"}


def lock_date_field(doctype):
    """The date that puts a document in a month (ERPNext's validate_accounting_period_on_doc_save uses the same fields)."""
    return _LOCK_DATE.get(doctype, "posting_date")


# ---------------------------------------------------------------- the month
def month_bounds(text, today, ended=True):
    """'YYYY-MM' -> (first day, last day). ended=True (closing): the month must be over (its last day before today)."""
    m = MONTH_RE.match(text.strip()) if isinstance(text, str) else None
    if not m:
        raise ValueError("month must be YYYY-MM")
    y, mo = int(m.group(1)), int(m.group(2))
    if not 1 <= mo <= 12 or y < EARLIEST_YEAR:
        raise ValueError("month must be YYYY-MM")
    start = _dt.date(y, mo, 1)
    end = _dt.date(y, mo, calendar.monthrange(y, mo)[1])
    if ended and end >= today:
        raise ValueError("the month is not over yet")
    return start, end


def period_name(abbr, start):
    return f"{PREFIX}{abbr} {start:%Y-%m}"


def is_ours(name):
    return isinstance(name, str) and name.startswith(PREFIX)


# ---------------------------------------------------------------- the owner's choice of blocking lines
def parse_blocking(text):
    """The stored setting -> the set of blocking line ids. Empty: the defaults; 'none': nothing blocks. Unknown ids are refused."""
    if text is None or not str(text).strip():
        return DEFAULT_BLOCKING
    parts = [p.strip() for p in re.split(r"[,\n]", str(text)) if p.strip()]
    if parts == ["none"]:
        return frozenset()
    bad = [p for p in parts if p not in LINES]
    if bad:
        raise ValueError("unknown checklist line: " + ", ".join(bad[:5]))
    return frozenset(parts)


def format_blocking(ids):
    ids = [k for k in LINE_IDS if k in set(ids)]
    return ", ".join(ids) if ids else "none"


# ---------------------------------------------------------------- feature detection
def available_lines(probe, errors=None):
    """probe(source key) -> True when that feature is installed; False: not installed (the line is skipped). A probe that FAILS proves nothing
    (Fable review: it was fail open): the line is available and, when `errors` is given, marked with an error there (a blocking line is then
    open until waived). Never a crash."""
    found, failed = {}, {}
    out = {}
    for k, line in LINES.items():
        src = line["source"]
        if src is None:
            out[k] = True
            continue
        if src not in found:
            try:
                found[src] = bool(probe(src))
            except Exception as exc:  # noqa: BLE001
                found[src] = True
                failed[src] = (str(exc)[:200] or type(exc).__name__)
        out[k] = found[src]
        if src in failed and errors is not None:
            errors[k] = "feature check failed: " + failed[src]
    return out


def status_words(options, words):
    """The pending words (in order) that a status field's options really hold. None of them: ValueError (the guess is wrong: count nothing
    silently would pass the line; the caller marks it errored instead)."""
    have = {o.strip() for o in str(options or "").split("\n") if o.strip()}
    found = [w for w in words if w in have]
    if not found:
        raise ValueError("none of the status words " + ", ".join(words) + " is an option of the status field")
    return found


# ---------------------------------------------------------------- scope and summary
def scope_rows(rows, branches):
    """branches None: a chain-wide reader sees every row. Otherwise only the rows of those branches (company-level rows are no branch's)."""
    if branches is None:
        return list(rows)
    return []  # MUTATION (lab only): a restricted reader gets no rows
    allowed = set(branches)
    return [r for r in rows if r.get("branch") and r["branch"] in allowed]


def summarize(rows, company, blocking, available, errors=None):
    errors = errors or {}
    out = {}
    for k in LINE_IDS:
        out[k] = {"id": k, "ar": LINES[k]["ar"], "en": LINES[k]["en"], "source": LINES[k]["source"], "blocking": k in blocking,
                  "available": bool(available.get(k)), "error": bool(errors.get(k)) and bool(available.get(k)), "total": 0, "by_branch": {}}
    for r in rows:
        if r.get("company") != company or r.get("line") not in out or not out[r["line"]]["available"]:
            continue
        n = int(r.get("count") or 0)
        if n <= 0:
            continue
        s = out[r["line"]]
        s["total"] += n
        b = r.get("branch") or ""
        s["by_branch"][b] = s["by_branch"].get(b, 0) + n
    return out


def open_blocking(summary):
    """Blocking lines still open: {id: count} (count None when the line could not be counted)."""
    out = {}
    for k, s in summary.items():
        if not s["blocking"] or not s["available"]:
            continue
        if s["error"]:
            out[k] = None
        elif s["total"] > 0:
            out[k] = s["total"]
    return out


# ---------------------------------------------------------------- waivers
def check_waivers(open_blk, waivers):
    """Every open blocking line needs a written reason (>= MIN_REASON characters). Returns (clean waivers of the open lines, errors)."""
    if waivers in (None, ""):
        waivers = {}
    if not isinstance(waivers, dict):
        raise ValueError("waivers must be {line id: reason}")
    errors, clean = [], {}
    for k in waivers:
        if k not in LINES:
            errors.append(f"unknown:{k}")
    for k in LINE_IDS:
        if k not in open_blk:
            continue
        reason = " ".join(str(waivers.get(k) or "").split())
        if not waivers.get(k):
            errors.append(f"missing:{k}")
        elif len(reason) < MIN_REASON:
            errors.append(f"short:{k}")
        else:
            clean[k] = reason[:500]
    return clean, errors


# ---------------------------------------------------------------- the lock
def closed_doctypes(hook_list):
    out = list(REQUIRED_CLOSED)
    for d in hook_list or []:
        if d and d not in out:
            out.append(d)
    return out


def _overlaps(p, start, end):
    return not (p["end_date"] < start or p["start_date"] > end)


def _exact_ours(p, start, end):
    return is_ours(p.get("period_name")) and p["start_date"] == start and p["end_date"] == end


def plan_close(periods, start, end, required):
    """periods: the company's Accounting Periods ({name, period_name, start_date, end_date, disabled, exempted_role, closed: set of doctypes}).
    -> ("noop", name) already locked by OUR period (exact month, no exempted role, every required doctype closed); ("enable", name) our period
    again / repaired; ("overlap", name) any other enabled period overlapping the month (Fable review B1: someone else's period, possibly with an
    exempted role, never counts as a PARIS close; the owner decides about it); ("create", None)."""
    required = set(required)
    ours = [p for p in periods if _exact_ours(p, start, end)]
    foreign = sorted((p for p in periods if not p.get("disabled") and p not in ours and _overlaps(p, start, end)), key=lambda p: p["name"])
    if foreign:
        return "overlap", foreign[0]["name"]
    live = [p for p in ours if not p.get("disabled")]
    if live:
        p = live[0]
        if not p.get("exempted_role") and required <= set(p.get("closed") or ()):
            return "noop", p["name"]
        return "enable", p["name"]
    if ours:
        return "enable", ours[0]["name"]
    return "create", None


def lock_for(periods, date):
    """The PARIS lock (our own enabled period) covering the date, or None. Another Accounting Period is never read as a PARIS close."""
    for p in sorted(periods, key=lambda p: p["name"]):
        if is_ours(p.get("period_name")) and not p.get("disabled") and p["start_date"] <= date <= p["end_date"]:
            return p["name"]
    return None


def foreign_period_refusal(new, old, periods, is_owner):
    """Fable review B1 (c). new / old: another (not PARIS) Accounting Period as saved now / as stored (None for a new one). periods: the company's
    periods. When it overlaps (now or as stored) a month PARIS has closed: an exempted role is refused for everyone ("exempted_role"); any insert
    or change by someone who is not the owner is refused ("not_owner"). Elsewhere (or once the month is reopened) nothing is decided here."""
    names = {x.get("name") for x in (new, old) if x} - {None}
    closed = [p for p in periods if is_ours(p.get("period_name")) and not p.get("disabled") and p.get("name") not in names]

    def hits(x):
        return bool(x and x.get("start_date") and x.get("end_date")) and any(_overlaps(x, p["start_date"], p["end_date"]) for p in closed)

    if not (hits(new) or hits(old)):
        return None
    if new and new.get("exempted_role"):
        return "exempted_role"
    if not is_owner:
        return "not_owner"
    return None


def plan_reopen(periods, start, end):
    ours = [p for p in periods if is_ours(p.get("period_name")) and p["start_date"] == start and p["end_date"] == end and not p.get("disabled")]
    if ours:
        return "disable", ours[0]["name"]
    foreign = [p for p in periods if not p.get("disabled") and not is_ours(p.get("period_name")) and _overlaps(p, start, end) and p.get("closed")]
    if foreign:
        return "foreign", foreign[0]["name"]
    return "noop", None
