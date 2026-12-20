"""F20 (D-084): the morning owner summary on WhatsApp - the pure part (no Frappe), unit-tested in tests/paris/test_morning_summary_logic.py.
paris_erp/morning_summary.py reads the figures (feature detection: a feature that is not installed is skipped) and hands them here as plain dicts.

The owner picks at most MAX_PICKS numbers from METRICS (one tick box each in PARIS Settings) and the time (hour, minute; PARIS time zone).
The message is Arabic, at most MAX_LINES lines, and holds only numbers and branch names: never a customer, a phone number, an e-mail or a person
(assert_no_personal is a check, not a filter: a message that holds one fails loudly)."""
import re

MAX_PICKS = 5
MAX_LINES = 10
BRANCH_LINE_MAX = 3            # branches shown on the second sales line; the rest are counted
ON_FIELD = "morning_summary_on"
HOUR_FIELD = "morning_summary_hour"
MINUTE_FIELD = "morning_summary_minute"

# (id, PARIS Settings field, Arabic label of the tick box, on by default)
METRICS = (
    ("sales", "morning_summary_sales", "مبيعات أمس لكل فرع مقابل نفس اليوم الأسبوع الماضي", 1),
    ("cash_diff", "morning_summary_cash_diff", "فروق النقدية", 1),
    ("anomalies", "morning_summary_anomalies", "أهم الحالات غير المعتادة", 0),
    ("overdue", "morning_summary_overdue", "إجمالي المديونيات المتأخرة", 1),
    ("cheques", "morning_summary_cheques", "شيكات تستحق اليوم", 1),
    ("dead_stock", "morning_summary_dead_stock", "قيمة البضاعة الراكدة", 0),
    ("stocktake", "morning_summary_stocktake", "فروق الجرد", 0),
    ("expenses", "morning_summary_expenses", "مصروفات تنتظر الموافقة", 1),
)
METRIC_IDS = tuple(m[0] for m in METRICS)
DEFAULT_HOUR, DEFAULT_MINUTE = 8, 0


def settings_fields():
    return (ON_FIELD, HOUR_FIELD, MINUTE_FIELD) + tuple(m[1] for m in METRICS)


def defaults():
    d = {ON_FIELD: 1, HOUR_FIELD: DEFAULT_HOUR, MINUTE_FIELD: DEFAULT_MINUTE}
    d.update({m[1]: m[3] for m in METRICS})
    return d


def _int(v, default):
    if v is None or (isinstance(v, str) and not v.strip()):
        return default
    try:
        f = float(v)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{v!r} is not a number") from exc
    if f != int(f):
        raise ValueError(f"{v!r} is not a whole number")
    return int(f)


def norm_settings(raw):
    """raw: {field: stored value or None (never saved)}. Returns {on, hour, minute, picks: [metric ids, METRICS order]}.
    Raises ValueError: hour outside 0..23, minute outside 0..59, more than MAX_PICKS numbers, or switched on with none."""
    d = defaults()
    raw = raw or {}
    on = _int(raw.get(ON_FIELD), d[ON_FIELD])
    hour = _int(raw.get(HOUR_FIELD), d[HOUR_FIELD])
    minute = _int(raw.get(MINUTE_FIELD), d[MINUTE_FIELD])
    if not 0 <= hour <= 23:
        raise ValueError(f"the hour {hour} is not 0 to 23")
    if not 0 <= minute <= 59:
        raise ValueError(f"the minute {minute} is not 0 to 59")
    picks = [mid for mid, field, _label, _d in METRICS if _int(raw.get(field), d[field])]
    if len(picks) > MAX_PICKS:
        raise ValueError(f"{len(picks)} numbers ticked: at most {MAX_PICKS}")
    if on and not picks:
        raise ValueError("switched on with no number ticked")
    return {"on": bool(on), "hour": hour, "minute": minute, "picks": picks}


def is_due(now_hour, now_minute, hour, minute):
    """True from the owner's time on (the scheduler looks every few minutes; the once-a-day key stops a second message)."""
    return (now_hour, now_minute) >= (hour, minute)


def money(v):
    v = round(float(v or 0))
    return f"{v:,}"


def pct(cur, prev):
    """Change against last week in whole percent; None when last week had nothing (no division by zero, no made-up figure)."""
    cur, prev = float(cur or 0), float(prev or 0)
    if abs(prev) < 0.005:
        return None
    return round((cur - prev) / abs(prev) * 100)


def _pct_text(cur, prev):
    p = pct(cur, prev)
    if p is None:
        return "لا مبيعات الأسبوع الماضي"
    return f"{'+' if p > 0 else ''}{p}%"


def short_branch(name, company_abbr=None):
    """The branch as the owner calls it: the ERPNext ' - ABBR' suffix of a warehouse removed, at most 24 characters, one line."""
    s = " ".join(str(name or "").split())
    if company_abbr and s.endswith(f" - {company_abbr}"):
        s = s[: -len(f" - {company_abbr}")]
    elif " - " in s:
        s = s.rsplit(" - ", 1)[0]
    return s[:24] or "?"


def _sales(f):
    head = f"• المبيعات أمس: {money(f['total'])} ج (الأسبوع الماضي {money(f['last_week'])}، {_pct_text(f['total'], f['last_week'])})"
    rows = sorted(f.get("branches") or [], key=lambda b: (-float(b.get("total") or 0), str(b.get("branch"))))
    if not rows:
        return [head]
    shown = [f"{short_branch(b['branch'], b.get('abbr'))} {money(b['total'])} ({_pct_text(b['total'], b.get('last_week'))})" for b in rows[:BRANCH_LINE_MAX]]
    more = len(rows) - BRANCH_LINE_MAX
    tail = f" و{more} فروع أخرى" if more > 0 else ""
    return [head, "  " + " | ".join(shown) + tail]


def _cash(f):
    parts = []
    if f.get("closings") is not None:
        if not f.get("diff_count"):
            parts.append("الأدراج مضبوطة")
        else:
            parts.append(f"عجز {money(f.get('short'))} | زيادة {money(f.get('over'))} ({f['diff_count']} تقفيلة بفرق)")
    if f.get("handover_count"):
        parts.append(f"فرق تسليم نقدية {money(f.get('handover_diff'))} ({f['handover_count']})")
    return [f"• فروق النقدية أمس: {' | '.join(parts) or 'لا يوجد'}"]


def _anomalies(f):
    if not f.get("count"):
        return ["• حالات غير معتادة أمس: لا يوجد"]
    top = "، ".join(f"{str(lbl)[:30]} {n}" for lbl, n in (f.get("top") or [])[:2])
    return [f"• حالات غير معتادة أمس: {f['count']}" + (f" ({top})" if top else "")]


def _overdue(f):
    if not f.get("customers"):
        return ["• مديونيات متأخرة: لا يوجد"]
    return [f"• مديونيات متأخرة: {money(f['total'])} ج على {f['customers']} عميل"]


def _cheques(f):
    if not f.get("in_count") and not f.get("out_count"):
        return ["• شيكات تستحق اليوم: لا يوجد"]
    return [f"• شيكات تستحق اليوم: تحصيل {f.get('in_count') or 0} بـ {money(f.get('in_total'))} | دفع {f.get('out_count') or 0} بـ {money(f.get('out_total'))}"]


def _dead(f):
    if not f.get("items"):
        return ["• بضاعة راكدة: لا يوجد"]
    if f.get("value") is None:
        return [f"• بضاعة راكدة: {f['items']} صنف (القيمة غير متاحة)"]
    return [f"• بضاعة راكدة: {f['items']} صنف بقيمة {money(f['value'])} ج" + ("" if f.get("complete", True) else " (تقريبية)")]


def _stocktake(f):
    if not f.get("count"):
        return ["• جرد ينتظر قرارك: لا يوجد"]
    return [f"• جرد ينتظر قرارك: {f['count']} (عجز {money(f.get('short'))} | زيادة {money(f.get('over'))})"]


def _expenses(f):
    if not f.get("count"):
        return ["• مصروفات تنتظر موافقتك: لا يوجد"]
    return [f"• مصروفات تنتظر موافقتك: {f['count']} بـ {money(f.get('total'))} ج"]


FORMATTERS = {"sales": _sales, "cash_diff": _cash, "anomalies": _anomalies, "overdue": _overdue, "cheques": _cheques,
              "dead_stock": _dead, "stocktake": _stocktake, "expenses": _expenses}

_DIGITS = re.compile(r"\d{7,}")
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+")


def assert_no_personal(text, names=()):
    """Refuses a message that holds something personal: a run of 7 digits or more (a phone number; amounts are written 1,234,567), an
    e-mail address, or one of `names` (the customers and people the caller knows of)."""
    if _DIGITS.search(text or ""):
        raise ValueError("the message holds a long number (a phone?)")
    if _EMAIL.search(text or ""):
        raise ValueError("the message holds an e-mail address")
    low = (text or "").lower()
    for n in names or ():
        n = str(n or "").strip().lower()
        if len(n) >= 3 and n in low:
            raise ValueError("the message holds a person's name")
    return True


def build_message(day, picks, facts, names=(), health_line=None):
    """day: the morning (YYYY-MM-DD text); picks: metric ids; facts: {id: dict, or None when the feature is not installed or failed}.
    health_line (MON-1, D-133 (3)): the program's health line (paris_erp.health.morning_line), always the last line when given.
    Returns (text, used ids, skipped ids). At most MAX_LINES lines; never a personal detail."""
    lines = [f"PARIS - ملخص صباح {day}"]
    used, skipped = [], []
    for mid in picks:
        if mid not in FORMATTERS:
            continue
        f = (facts or {}).get(mid)
        if f is None:
            skipped.append(mid)
            continue
        lines += FORMATTERS[mid](f)
        used.append(mid)
    if not used:
        lines.append("لا توجد أرقام متاحة من البنود المختارة.")
    if health_line:
        lines.append(" ".join(str(health_line).split())[:200])
    if len(lines) > MAX_LINES:
        raise ValueError(f"{len(lines)} lines: at most {MAX_LINES}")
    text = "\n".join(lines)
    assert_no_personal(text, names)
    return text, used, skipped
