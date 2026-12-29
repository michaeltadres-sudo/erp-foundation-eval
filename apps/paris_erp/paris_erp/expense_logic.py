"""F12 (D-083) branch expenses: the pure rules (no Frappe), tested by tests/paris/test_expense_logic.py. The Frappe side is paris_erp.expenses."""
import calendar
import datetime as dt
import math
import posixpath
from urllib.parse import unquote, urlsplit

STATUSES = ("Pending Approval", "Posted", "Rejected", "Withdrawn", "Cancelled")
MOVES = {("Pending Approval", "Posted"), ("Pending Approval", "Rejected"), ("Pending Approval", "Withdrawn"), ("Posted", "Cancelled")}
REASON_STATUSES = ("Rejected", "Withdrawn", "Cancelled")
MAX_AMOUNT = 1_000_000.0          # one expense of a branch; anything bigger is not a branch expense
MAX_AGE_DAYS = 31                 # an expense is recorded within a month of the day the cash was paid
MIN_REASON = 10
RECEIPT_TYPES = ("jpg", "jpeg", "png", "webp", "heic", "heif")       # a photo from the phone camera


# ---------------------------------------------------------------- amounts and limits
def money(v):
    """A typed amount as a number rounded to 2 places; ValueError for text, booleans, NaN and infinity."""
    if isinstance(v, bool) or v is None:
        raise ValueError("not an amount")
    if isinstance(v, str):
        v = v.strip()
        if not v or "," in v:
            raise ValueError("not an amount")
    f = float(v)
    if math.isnan(f) or math.isinf(f):
        raise ValueError("not an amount")
    return round(f, 2)


def amount_error(v):
    try:
        a = money(v)
    except (TypeError, ValueError):
        return "amount"
    if a <= 0 or a > MAX_AMOUNT:
        return "amount"
    return None


def limit_value(v):
    if v in (None, ""):
        return 0.0
    return money(v)


def limit_error(v):
    try:
        a = limit_value(v)
    except (TypeError, ValueError):
        return "limit"
    if a < 0 or a > MAX_AMOUNT:
        return "limit"
    return None


def _date(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return dt.date.fromisoformat(str(v)[:10])


def date_error(v, today):
    """The day the cash was paid: not in the future, not older than MAX_AGE_DAYS."""
    if v in (None, ""):
        return "expense_date"
    try:
        d = _date(v)
    except (TypeError, ValueError):
        return "expense_date"
    if d > today or (today - d).days > MAX_AGE_DAYS:
        return "expense_date"
    return None


# ---------------------------------------------------------------- approval
def receipt_needed(amount, below):
    """D-145 item 6: the receipt photo may be left out only for an expense strictly under the owner's amount; an empty or 0 setting keeps it
    required for every expense."""
    try:
        amount, below = float(amount or 0), float(below or 0)
    except (TypeError, ValueError):
        return True
    return not (below > 0 and 0 < amount < below - 0.005)


def auto_approved(amount, limit, monthly_cap, month_auto_total):
    """Below (or at) the owner's limit for the category, and within the category's monthly cap for the branch when the owner set one (so a large
    expense cannot be split into small ones that each pass). No limit (0): every expense goes to the owner."""
    amount, limit = float(amount), float(limit or 0)
    if limit <= 0 or amount > limit + 0.005:
        return False
    cap = float(monthly_cap or 0)
    if cap > 0 and float(month_auto_total or 0) + amount > cap + 0.005:
        return False
    return True


def can_move(old, new):
    return (old, new) in MOVES


def needs_reason(new):
    return new in REASON_STATUSES


def reason_ok(text):
    return len(str(text or "").strip()) >= MIN_REASON


# ---------------------------------------------------------------- the ledger
def journal_lines(amount, expense_account, cash_account, reverse=False):
    """Paying an expense from the branch cash: Dr the category's expense account, Cr the branch cash account. A reversal swaps the sides."""
    a = money(amount)
    if a <= 0:
        raise ValueError("amount")
    if not expense_account or not cash_account or expense_account == cash_account:
        raise ValueError("accounts")
    dr, cr = (cash_account, expense_account) if reverse else (expense_account, cash_account)
    rows = [{"account": expense_account, "debit": 0.0, "credit": 0.0}, {"account": cash_account, "debit": 0.0, "credit": 0.0}]
    for r in rows:
        if r["account"] == dr:
            r["debit"] = a
        if r["account"] == cr:
            r["credit"] = a
    return rows


# ---------------------------------------------------------------- months
def parse_month(v):
    s = str(v or "").strip()
    if len(s) != 7 or s[4] != "-" or not (s[:4].isdigit() and s[5:].isdigit()):
        raise ValueError("month")
    y, m = int(s[:4]), int(s[5:])
    if not (1 <= m <= 12 and 2000 <= y <= 2100):
        raise ValueError("month")
    return y, m


def month_of(d):
    d = _date(d)
    return d.year, d.month


def month_bounds(y, m):
    return dt.date(y, m, 1), dt.date(y, m, calendar.monthrange(y, m)[1])


def previous_month(y, m):
    return (y - 1, 12) if m == 1 else (y, m - 1)


# ---------------------------------------------------------------- the monthly report
def report(this_rows, prev_rows):
    """Rows {branch, category, total, count} of this month and of the previous one -> per branch and category: this month, previous month,
    difference, change % (None when the previous month had none) and this month's count; totals per branch and overall."""
    cur, prev, cnt = {}, {}, {}
    for r in this_rows or []:
        k = (r["branch"], r["category"])
        cur[k] = cur.get(k, 0.0) + float(r.get("total") or 0)
        cnt[k] = cnt.get(k, 0) + int(r.get("count") or 0)
    for r in prev_rows or []:
        k = (r["branch"], r["category"])
        prev[k] = prev.get(k, 0.0) + float(r.get("total") or 0)
    rows, branches = [], {}
    for k in sorted(set(cur) | set(prev)):
        a, b = round(cur.get(k, 0.0), 2), round(prev.get(k, 0.0), 2)
        rows.append({"branch": k[0], "category": k[1], "this_month": a, "previous_month": b, "difference": round(a - b, 2),
                     "change_percent": round((a - b) * 100.0 / b, 1) if b else None, "count": cnt.get(k, 0)})
        t = branches.setdefault(k[0], {"this_month": 0.0, "previous_month": 0.0, "difference": 0.0})
        t["this_month"], t["previous_month"] = round(t["this_month"] + a, 2), round(t["previous_month"] + b, 2)
        t["difference"] = round(t["this_month"] - t["previous_month"], 2)
    total = {"this_month": round(sum(x["this_month"] for x in rows), 2), "previous_month": round(sum(x["previous_month"] for x in rows), 2)}
    total["difference"] = round(total["this_month"] - total["previous_month"], 2)
    return {"rows": rows, "branches": branches, "total": total}


# ---------------------------------------------------------------- the receipt file
def norm_file_path(url):
    """A file address as the server resolves it: %-encoding (twice), backslashes, a scheme and host, a query or fragment, double slashes and dot
    segments resolved; lower case."""
    s = str(url or "")
    for _ in range(3):
        u = unquote(s)
        if u == s:
            break
        s = u
    s = s.replace("\\", "/").strip()
    if "://" in s:
        s = urlsplit(s).path
    s = s.split("?", 1)[0].split("#", 1)[0]
    if not s:
        return ""
    p = posixpath.normpath("/" + s.lstrip("/"))
    return p.lower()


def file_basename(url):
    p = norm_file_path(url)
    return p.rsplit("/", 1)[-1] if p and p != "/" else ""


def is_file_path(url):
    return norm_file_path(url).startswith(("/private/files/", "/files/"))


def is_private_url(url):
    s = str(url or "").strip()
    if "://" in s:
        return False                    # a receipt is a file of this site, never an outside address
    return norm_file_path(s).startswith("/private/files/")


def receipt_type_ok(url):
    base = file_basename(url)
    return "." in base and base.rsplit(".", 1)[-1] in RECEIPT_TYPES


# ---------------------------------------------------------------- messages (queued only, never sent here)
def owner_message(name, branch, category, amount, recorded_by):
    return (f"PARIS - مصروف فرع ينتظر اعتمادك: {name} - الفرع {branch} - البند {category} - المبلغ {float(amount):,.2f} - سجله {recorded_by}")[:1000]


def budget_state(month_total, amount, budget, alert_percent):
    """D-146 the branch's monthly expense budget. month_total: what the month already holds (posted and waiting), without this expense.
    'none' no budget (0 or empty); 'over' this expense takes the month past the budget; 'crossed' it takes the month across the owner's alert share
    for the first time; 'ok' otherwise."""
    budget = float(budget or 0)
    if budget <= 0:
        return "none"
    before, after = float(month_total or 0), float(month_total or 0) + float(amount or 0)
    if after > budget + 0.005:
        return "over"
    share = budget * max(0, min(100, int(alert_percent or 0))) / 100.0
    if 0 < share and before < share - 0.005 and after >= share - 0.005:
        return "crossed"
    return "ok"
