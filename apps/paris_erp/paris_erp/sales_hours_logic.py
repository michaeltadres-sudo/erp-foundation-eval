"""D-146 sales by hour, the pure part (no Frappe): the 24 hours, the busiest one, the days of the range as a line, the range rules."""
import datetime as _dt

MAX_DAYS = 62
DEFAULT_DAYS = 7


def by_hour(rows):
    """rows: {hour, is_return, total}. 24 entries, 0 to 23: sale invoices, returns, net (returns are negative totals)."""
    out = [{"hour": h, "invoices": 0, "returns": 0, "net": 0.0} for h in range(24)]
    for r in rows or []:
        h = int(r.get("hour") or 0) % 24
        if r.get("is_return"):
            out[h]["returns"] += 1
        else:
            out[h]["invoices"] += 1
        out[h]["net"] = round(out[h]["net"] + float(r.get("total") or 0), 2)
    return out


def busiest(hours):
    """The hour with the highest net sales, or None when nothing was sold."""
    best = max(hours or [], key=lambda x: (x["net"], -x["hour"]), default=None)
    return best["hour"] if best and best["net"] > 0 else None


def by_day(rows, day_from, day_to):
    """rows: {day, total}. Every day of the range, a day with no sale at 0."""
    tot = {}
    for r in rows or []:
        k = str(r.get("day"))[:10]
        tot[k] = round(tot.get(k, 0.0) + float(r.get("total") or 0), 2)
    a, b = _dt.date.fromisoformat(day_from), _dt.date.fromisoformat(day_to)
    return [{"day": str(a + _dt.timedelta(days=i)), "net": tot.get(str(a + _dt.timedelta(days=i)), 0.0)} for i in range((b - a).days + 1)]


def parse_range(day_from, day_to, today):
    """(from, to) as YYYY-MM-DD: the last 7 days by default; never after today, from not after to, at most 62 days."""
    t = _dt.date.fromisoformat(str(today)[:10])
    try:
        b = _dt.date.fromisoformat(str(day_to)) if day_to else t
        a = _dt.date.fromisoformat(str(day_from)) if day_from else b - _dt.timedelta(days=DEFAULT_DAYS - 1)
    except ValueError:
        raise ValueError("a day is YYYY-MM-DD") from None
    if b > t:
        raise ValueError("the range ends after today")
    if a > b:
        raise ValueError("the range starts after it ends")
    if (b - a).days + 1 > MAX_DAYS:
        raise ValueError(f"at most {MAX_DAYS} days")
    return str(a), str(b)
