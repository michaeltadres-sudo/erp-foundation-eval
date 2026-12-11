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
def available_lines(probe):
    """probe(source key) -> True when that feature is installed. A probe that fails counts as 'not installed' (skipped, never a crash)."""
    found = {}
    out = {}
    for k, line in LINES.items():
        src = line["source"]
        if src is None:
            out[k] = True
            continue
        if src not in found:
            try:
                found[src] = bool(probe(src))
            except Exception:  # noqa: BLE001
                found[src] = False
        out[k] = found[src]
    return out


# ---------------------------------------------------------------- scope and summary
def scope_rows(rows, branches):
    """branches None: a chain-wide reader sees every row. Otherwise only the rows of those branches (company-level rows are no branch's)."""
    if branches is None:
        return list(rows)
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


def plan_close(periods, start, end, required):
    """periods: the company's Accounting Periods ({name, period_name, start_date, end_date, disabled, closed: set of doctypes}).
    -> ("noop", name) already locked, ("enable", name) our period again / completed, ("overlap", name) another period is in the way, ("create", None)."""
    required = set(required)
    ours = [p for p in periods if is_ours(p.get("period_name")) and p["start_date"] == start and p["end_date"] == end]
    covering = [p for p in periods if not p.get("disabled") and p["start_date"] <= start and p["end_date"] >= end and required <= set(p.get("closed") or ())]
    if covering:
        covering.sort(key=lambda p: (not is_ours(p.get("period_name")), p["name"]))
        return "noop", covering[0]["name"]
    foreign = [p for p in periods if not p.get("disabled") and p not in ours and _overlaps(p, start, end)]
    if foreign:
        return "overlap", foreign[0]["name"]
    if ours:
        return "enable", ours[0]["name"]
    return "create", None


def plan_reopen(periods, start, end):
    ours = [p for p in periods if is_ours(p.get("period_name")) and p["start_date"] == start and p["end_date"] == end and not p.get("disabled")]
    if ours:
        return "disable", ours[0]["name"]
    foreign = [p for p in periods if not p.get("disabled") and not is_ours(p.get("period_name")) and _overlaps(p, start, end) and p.get("closed")]
    if foreign:
        return "foreign", foreign[0]["name"]
    return "noop", None
