"""OFF-1 / D-090: pure rules of the cashier's exact-mobile customer lookup (no Frappe, unit-tested in tests/paris/test_customer_lookup.py).
One exact Egyptian mobile finds ONE customer; the answer holds only the D-090 fields."""
import re

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_MOBILE = re.compile(r"^01[0125][0-9]{8}$")
_SEP = re.compile(r"[ \-]")
DEFAULT_PER_MINUTE, DEFAULT_PER_HOUR = 6, 60


def exact_mobile(raw):
    """The normalised 11-digit mobile, or None for anything else (partial, wildcard, name, non-text)."""
    if not isinstance(raw, str):
        return None
    s = _SEP.sub("", raw.strip().translate(_DIGITS))
    return s if _MOBILE.match(s) else None


def debt_summary(rows, today):
    """rows = (posting_date, due_date or None, outstanding). Paid rows are ignored. Overdue = a due date (else the posting date) before today."""
    open_rows = [(p, d or p, float(o)) for p, d, o in rows if float(o or 0) > 0]
    if not open_rows:
        return {"outstanding": 0.0, "oldest_unpaid_days": None, "overdue": False, "overdue_days": 0}
    overdue = [d for _p, d, _o in open_rows if d < today]
    return {"outstanding": round(sum(o for _p, _d, o in open_rows), 2), "oldest_unpaid_days": (today - min(p for p, _d, _o in open_rows)).days,
            "overdue": bool(overdue), "overdue_days": (today - min(overdue)).days if overdue else 0}


def loyalty_value(points, factor):
    return round(max(float(points or 0), 0.0) * float(factor or 0), 2)


def shape(customer, name, mobile, debt, points, value, program):
    """The ONLY fields a lookup returns."""
    return {"customer": customer, "customer_name": name, "mobile": mobile, "outstanding": debt["outstanding"], "oldest_unpaid_days": debt["oldest_unpaid_days"],
            "overdue": debt["overdue"], "overdue_days": debt["overdue_days"], "loyalty_program": program, "loyalty_points": points, "loyalty_value": value}


def within_limit(count, limit):
    return limit >= 1 and count <= limit


def limits(conf):
    """(per minute, per hour): the site config may only LOWER the defaults."""
    def one(key, default):
        v = (conf or {}).get(key)
        return v if isinstance(v, int) and not isinstance(v, bool) and 1 <= v < default else default
    return one("paris_customer_lookup_per_minute", DEFAULT_PER_MINUTE), one("paris_customer_lookup_per_hour", DEFAULT_PER_HOUR)


def mask_mobile(mobile):
    m = str(mobile or "")
    return m[:4] + "****" + m[-3:] if len(m) == 11 and m.isdigit() else "***"
