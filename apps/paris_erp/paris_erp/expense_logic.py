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


# ---------------------------------------------------------------- PILOT-GATE (F12): petty cash, never the POS drawer
def petty_accounts(rows, drawers):
    """rows: [(petty cash account, drawer account)] of a branch's POS Profiles; drawers: every POS Profile's drawer cash account. The branch's
    petty cash / safe accounts an expense may be paid from: never an account that is the drawer of any till (the drawer's expected cash at the
    closing knows only the shift's own moves, so an expense there would show as a false shortage and credit the same cash twice)."""
    drawers = set(drawers or ())
    return sorted({p for p, _d in rows or () if p and p not in drawers})


def cash_account_problem(account, petty, drawers):
    """None when `account` is one of the branch's petty cash accounts; DRAWER_ACCOUNT when it is any till's drawer account (whatever the
    profile says); NOT_YOUR_BRANCH_CASH otherwise."""
    if account in set(drawers or ()):
        return "DRAWER_ACCOUNT"
    if account not in set(petty or ()):
        return "NOT_YOUR_BRANCH_CASH"
    return None


# ---------------------------------------------------------------- D-138 (1): each cashier's expense allowance (the owner sets it)
ALLOWANCE_KINDS = ("Amount per month", "Percent of own sales")
NO_ALLOWANCE_NEEDED = ("PARIS Branch Manager", "Accounts User", "Accounts Manager")


def allowance_error(kind, value):
    """None for a valid allowance row; the problem otherwise."""
    if kind not in ALLOWANCE_KINDS:
        return "kind"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "value"
    if math.isnan(v) or v <= 0:
        return "value"
    if kind == "Percent of own sales" and v > 100:
        return "percent"
    if v > MAX_AMOUNT:
        return "value"
    return None


def allowance_limit(kind, value, month_sales):
    """The month's allowance: a fixed amount, or a percent of the cashier's own net sales of the month (never below 0)."""
    v = float(value or 0)
    if v <= 0:
        return 0.0
    if kind == "Percent of own sales":
        return round(max(float(month_sales or 0), 0.0) * v / 100.0, 2)
    return round(v, 2)


def allowance_ok(amount, limit, used):
    limit = float(limit or 0)
    return limit > 0 and float(used or 0) + float(amount) <= limit + 0.005


def needs_allowance(roles):
    """A cashier (PARIS Cashier without a branch manager or accountant role) needs an allowance for any expense to be posted at once."""
    roles = set(roles or ())
    return "PARIS Cashier" in roles and not (roles & set(NO_ALLOWANCE_NEEDED))


def pick_allowance(rows, branch):
    """The person's enabled row for this branch, else his enabled row for every branch (blank branch), else None."""
    live = [r for r in rows or () if int(r.get("enabled") or 0)]
    for r in live:
        if r.get("branch") and r.get("branch") == branch:
            return r
    for r in live:
        if not r.get("branch"):
            return r
    return None


def auto_with_allowance(category_ok, needs, row, limit, used, amount):
    """Posted at once only when the category rule allows it AND (with an allowance row) within the allowance; a cashier without a row
    waits for the owner; a person who needs none and has none keeps the category rule alone."""
    if not category_ok:
        return False
    if row is None:
        return not needs
    return allowance_ok(amount, limit, used)


def allowance_fingerprint(rows):
    """The allowance table as a sorted list of plain lines (for the change log and to see whether it changed)."""
    out = []
    for r in rows or ():
        out.append("|".join([str(r.get("user") or ""), str(r.get("branch") or ""), str(r.get("kind") or ""),
                             f"{float(r.get('value') or 0):.2f}", str(int(r.get("enabled") or 0))]))
    return sorted(out)
