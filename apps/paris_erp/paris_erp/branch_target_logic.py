"""PBT (D-072: Michael 18-19 Dec 2026 adds the branch target): the owner's sales target of ONE branch for one period (an occasion such as the Eid
season). Pure Python (no Frappe), tested in tests/paris/test_branch_target.py; the Frappe side is paris_erp/branch_target.py.

- A target: branch (a PARIS branch), occasion (free words, e.g. "عيد"), from_date .. to_date (both days counted, at most MAX_DAYS days), the value
  target (> 0) and, optionally, a target in pieces (>= 0; 0 = no pieces target).
- Two targets of the same branch never overlap (both ends counted: one ending on the 6th and one starting on the 6th overlap).
- Ask PARIS shows a target while its period holds today, or for GRACE_DAYS days after it ended."""
import datetime
import hashlib
import json

MAX_DAYS = 120
GRACE_DAYS = 7
OCCASION_MAX = 140
FIELDS = ("branch", "occasion", "from_date", "to_date", "target_value", "target_pieces", "note")


class TargetError(Exception):
    def __init__(self, code, message):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


def as_date(v):
    """A date from a date, a datetime or "YYYY-MM-DD"; None for anything else."""
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    if isinstance(v, str):
        try:
            return datetime.date.fromisoformat(v.strip()[:10])
        except ValueError:
            return None
    return None


def _number(v):
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f or f in (float("inf"), float("-inf")) else f


def period_days(from_date, to_date):
    """The days of the period, both ends counted."""
    return (as_date(to_date) - as_date(from_date)).days + 1


def check(values):
    """The normalized target, or TargetError. values: {branch, occasion, from_date, to_date, target_value, target_pieces, note}."""
    branch = values.get("branch")
    if not isinstance(branch, str) or not branch.strip():
        raise TargetError("BAD_BRANCH", "choose the branch")
    occasion = values.get("occasion")
    occasion = occasion.strip() if isinstance(occasion, str) else ""
    if not occasion:
        raise TargetError("BAD_OCCASION", "write the occasion (for example: عيد)")
    if len(occasion) > OCCASION_MAX:
        raise TargetError("BAD_OCCASION", f"the occasion is longer than {OCCASION_MAX} characters")
    start, end = as_date(values.get("from_date")), as_date(values.get("to_date"))
    if start is None or end is None:
        raise TargetError("BAD_DATES", "the start and the end of the period are needed")
    if end < start:
        raise TargetError("BAD_DATES", "the end of the period is before its start")
    if period_days(start, end) > MAX_DAYS:
        raise TargetError("PERIOD_TOO_LONG", f"a target period is at most {MAX_DAYS} days")
    value = _number(values.get("target_value"))
    if value is None or round(value, 2) <= 0:
        raise TargetError("BAD_TARGET", "the target value must be more than zero")
    raw = values.get("target_pieces")
    if raw in (None, ""):
        pieces = 0
    else:
        p = _number(raw)
        if p is None or p < 0 or p != int(p):
            raise TargetError("BAD_PIECES", "the pieces target is a whole number, zero or more")
        pieces = int(p)
    note = values.get("note")
    return {"branch": branch, "occasion": occasion, "from_date": start, "to_date": end, "target_value": round(value, 2), "target_pieces": pieces,
            "note": note.strip() if isinstance(note, str) and note.strip() else None}


def overlaps(a_from, a_to, b_from, b_to):
    """Both ends counted."""
    return as_date(a_from) <= as_date(b_to) and as_date(b_from) <= as_date(a_to)


def first_overlap(target, others):
    """The name of the first other target of the same branch whose period overlaps; None if none. A target is never compared with itself."""
    for o in sorted(others or [], key=lambda o: (str(as_date(o.get("from_date"))), str(o.get("name")))):
        if o.get("name") and o.get("name") == target.get("name"):
            continue
        if o.get("branch") != target.get("branch"):
            continue
        if overlaps(target["from_date"], target["to_date"], o.get("from_date"), o.get("to_date")):
            return o.get("name")
    return None


def shown_on(from_date, to_date, today, grace=GRACE_DAYS):
    """True while the period holds today, or for `grace` days after it ended. A target that has not started is not shown."""
    start, end, day = as_date(from_date), as_date(to_date), as_date(today)
    return start <= day and day <= end + datetime.timedelta(days=grace)


def fingerprint(values):
    """A short hash of what the owner set (the audit row carries it instead of the figures themselves)."""
    canon = {f: (str(as_date(values.get(f))) if f in ("from_date", "to_date") else values.get(f)) for f in FIELDS}
    if canon.get("target_value") is not None:
        canon["target_value"] = f"{float(canon['target_value']):.2f}"
    canon["target_pieces"] = int(canon.get("target_pieces") or 0)
    blob = json.dumps(canon, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def changed_fields(old, new):
    out = []
    for f in FIELDS:
        a, b = old.get(f), new.get(f)
        if f in ("from_date", "to_date"):
            a, b = as_date(a), as_date(b)
        elif f == "target_value":
            a, b = round(_number(a) or 0, 2), round(_number(b) or 0, 2)
        elif f == "target_pieces":
            a, b = int(_number(a) or 0), int(_number(b) or 0)
        else:
            a, b = (a or None), (b or None)
        if a != b:
            out.append(f)
    return out
