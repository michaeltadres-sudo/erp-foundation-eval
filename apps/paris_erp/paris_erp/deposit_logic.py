"""F21 CUSTOMER DEPOSITS AND RESERVATIONS (العربون والحجوزات, owner decision D-084): the pure rules, no Frappe here
(tests/paris/test_deposit_logic.py). deposits.py is the Frappe side.

A deposit (عربون) is taken at the counter against pieces of one branch; the pieces are RESERVED in that branch while the deposit is Open
(never more than the branch's stock minus every other reservation). Open -> Picked Up (the sale is made, the deposit applied once) or
Open -> Cancelled (the owner's refund rule decides how much goes back; never more than the deposit). Nothing else moves a deposit."""
import math
import re
from datetime import date, datetime

STATUSES = ("Open", "Picked Up", "Cancelled")
RESERVING = {"Open"}
TERMINAL = {"Picked Up", "Cancelled"}
# The owner's refund rule (PARIS Settings, owner only). Until he chooses, a cancelled deposit is refunded in full (keeping a customer's money is
# a decision for him, D-084; see docs/features/F21.md).
RULES = ("Full refund", "Keep a percentage", "No refund")
DEFAULT_RULE = "Full refund"
MAX_LINES = 30
MAX_QTY = 100
MAX_DAYS = 90            # the promised pickup date: today .. today + 90 days
MAX_AMOUNT = 1e9
MIN_REASON = 10
_PHONE = re.compile(r"^01[0125]\d{8}$")
_ARABIC = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
FORMULA_START = ("=", "+", "-", "@")


def money(v):
    return round(float(v) + 0.0, 2)


def safe_text(v, n=140):
    """Text stored from untrusted input: no control characters, cut, never read by Excel as a formula."""
    if v is None:
        return ""
    s = _CTRL.sub("", str(v)).strip()[:n]
    if s.startswith(FORMULA_START):
        s = ("'" + s)[:n]
    return s


def norm_phone(v):
    if v is None:
        return ""
    return re.sub(r"[\s\-]", "", str(v).translate(_ARABIC))


def valid_phone(v):
    return bool(_PHONE.match(norm_phone(v)))


def number(v):
    """A finite number from untrusted input, else None (bool, NaN, infinity, text that is not a number)."""
    if isinstance(v, bool) or v is None or v == "":
        return None
    try:
        x = float(str(v).strip()) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(x) or math.isinf(x) or abs(x) > MAX_AMOUNT:
        return None
    return x


def _date(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def parse_items(items):
    """[(item_code, qty)] from untrusted rows, or None when any row is bad (whole pieces, 1..MAX_QTY, at most MAX_LINES rows)."""
    if not isinstance(items, list) or not items or len(items) > MAX_LINES:
        return None
    out = []
    for x in items:
        if not isinstance(x, dict):
            return None
        code = x.get("item_code")
        q = number(x.get("qty"))
        if not isinstance(code, str) or not code.strip() or len(code) > 140 or q is None or q != int(q) or not 1 <= q <= MAX_QTY:
            return None
        out.append((code.strip(), int(q)))
    return out


def need_by_item(rows):
    need = {}
    for code, q in rows or []:
        need[code] = need.get(code, 0) + q
    return need


def deposit_problems(data, today):
    """The fields of a new deposit that are wrong (empty list = fine). data: customer_name, phone, items, deposit_amount, pickup_date."""
    bad = []
    if len(safe_text(data.get("customer_name"))) < 2:
        bad.append("customer_name")
    if not valid_phone(data.get("phone")):
        bad.append("phone")
    if parse_items(data.get("items")) is None:
        bad.append("items")
    amt = number(data.get("deposit_amount"))
    if amt is None or amt <= 0 or round(amt, 2) != amt:
        bad.append("deposit_amount")
    d, t = _date(data.get("pickup_date")), _date(today)
    if d is None or t is None or d < t or (d - t).days > MAX_DAYS:
        bad.append("pickup_date")
    return bad


def shortages(need, actual, reserved):
    """{item: missing} where the branch's free stock (actual minus every other reservation) is less than asked."""
    out = {}
    for code, q in sorted(need.items()):
        free = float(actual.get(code, 0) or 0) - float(reserved.get(code, 0) or 0)
        if free + 1e-9 < q:
            out[code] = q - max(0.0, free)
    return out


def rule_refund(deposit, rule, keep_percent=0):
    """What the owner's rule gives back on a cancel (never more than the deposit, never negative). An unknown or empty rule is the default
    (Full refund); a percentage outside 0..100 is refused by the settings and read here as 0 (nothing kept)."""
    deposit = money(deposit)
    if deposit <= 0:
        return 0.0
    rule = rule if rule in RULES else DEFAULT_RULE
    if rule == "No refund":
        return 0.0
    if rule == "Keep a percentage":
        p = number(keep_percent)
        p = p if p is not None and 0 <= p <= 100 else 0.0
        kept = math.ceil(deposit * p - 1e-6) / 100.0          # the kept part rounded UP to the piastre: the refund never exceeds the rule
        return money(max(0.0, deposit - kept))
    return deposit


def refund_check(deposit, rule_amount, asked):
    """The refund a person asks for against the deposit and the rule: "ok" (the rule's amount), "override" (another amount within the deposit:
    needs DEP-REFUND-OVERRIDE), "above" (more than the deposit: refused for everyone, the owner included), "bad" (not a number or negative)."""
    if asked is None:
        return "ok"
    x = number(asked)
    if x is None or x < 0 or round(x, 2) != x:
        return "bad"
    if x > money(deposit) + 0.004:
        return "above"
    return "ok" if abs(x - money(rule_amount)) < 0.005 else "override"


def age_days(created, today):
    a, b = _date(created), _date(today)
    return max(0, (b - a).days) if a and b else 0


def overdue_days(pickup_date, today):
    a, b = _date(pickup_date), _date(today)
    return max(0, (b - a).days) if a and b else 0


def due_for_alert(rows, today):
    """Open deposits whose promised pickup date has passed and that were not alerted yet (one alert per deposit: idempotent)."""
    t = _date(today)
    return [r for r in rows if r.get("status") == "Open" and _date(r.get("pickup_date")) and _date(r.get("pickup_date")) < t
            and not r.get("overdue_alerted_on")]


def customer_message(name, branch_label, pickup_date):
    """The reminder queued for the customer (Pending, never sent here): the deposit number, the branch and the date only."""
    return (f"PARIS: حجزك رقم {name} لسه مستنيك في فرع {safe_text(branch_label, 60)}. "
            f"ميعاد الاستلام كان {str(pickup_date)[:10]}. ياريت تعدي تستلمه أو تكلمنا.")[:500]


def owner_message(rows, today):
    total = money(sum(float(r.get("deposit_amount") or 0) for r in rows))
    return f"PARIS - حجوزات عدّى ميعاد استلامها ({str(today)[:10]}): {len(rows)} حجز، عربون {total:,.2f} ج"[:1000]


def refund_cap_problem(taken, refund, limit, tol=0.005):
    """PILOT-GATE (D-134 (2), D-026 #1): a deposit refund is cash out of the shift's drawer, counted with the shift's cash moves out against the
    per-shift cap. None when within the cap (exactly the cap included), else APPROVAL_REQUIRED (the branch manager or the owner pays it)."""
    if float(refund or 0) <= tol:
        return None
    return "APPROVAL_REQUIRED" if float(taken or 0) + float(refund) > float(limit or 0) + tol else None
