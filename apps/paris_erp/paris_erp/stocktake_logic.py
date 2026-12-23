"""F4 MONTHLY STOCKTAKE (D-079, D-075, D-097, FIFO study O-8 / D-F6): the pure rules, no Frappe (tests/paris/test_stocktake_logic.py).

- Counting is BLIND: counters only ever add counted quantities; the system quantity is read by the server at the manager's submission.
- A first count with differences above the per-item limit asks for a SECOND count of those items only (the counters are told which items,
  never by how much); the second count replaces the first for those items.
- Tiered approval (D-079): SMALL when every item differs by at most `max_pieces` AND the total of the differences is at most `max_percent` %
  of the pieces counted; anything else is LARGE (the owner, or a person he grants). Stock that moved in the branch during the count makes the
  count LARGE (the comparison is no longer clean).
- Posting (FIFO study O-8 / D-F6): shortages leave by one Material Issue, surpluses come in by one Material Receipt; Stock Reconciliation is
  never used (it would collapse the FIFO queue into one bin). A surplus is a lot with no supplier, never claimed."""
import re

STATUSES = ("Counting", "Recount", "Submitted", "Posted", "Rejected", "Cancelled")
OPEN = ("Counting", "Recount")
REVIEW = ("Submitted",)
CLOSED = ("Posted", "Rejected", "Cancelled")
REASONS = ("Theft", "Damage", "Error", "Unknown")
REASON_AR = {"Theft": "سرقة", "Damage": "تلف", "Error": "خطأ (تسجيل أو عد)", "Unknown": "غير معروف"}
STATUS_AR = {"Counting": "جاري الجرد", "Recount": "إعادة عد", "Submitted": "في انتظار الاعتماد", "Posted": "معتمد ومرحّل",
             "Rejected": "مرفوض", "Cancelled": "ملغي"}
TIER_AR = {"Small": "فرق صغير (مدير الفرع)", "Large": "فرق كبير (المالك)"}
DEFAULT_MAX_PIECES = 3
DEFAULT_MAX_PERCENT = 1.0
MAX_QTY_PER_ENTRY = 100000
NO_SEASON = "(no season)"


def check_qty(qty):
    """A counted quantity: a whole number of pieces, 0 or more (0 = "I looked, there is none"). A JSON true / false is no number (V4 claim 3:
    Python's bool is an int, so it would be read as 1 / 0)."""
    if isinstance(qty, bool):
        raise ValueError("The quantity must be a whole number of pieces.")
    try:
        f = float(qty)
    except (TypeError, ValueError):
        raise ValueError("The quantity must be a whole number of pieces.") from None
    if f != f or f < 0 or f != int(f) or f > MAX_QTY_PER_ENTRY:
        raise ValueError("The quantity must be a whole number of pieces, 0 to {0}.".format(MAX_QTY_PER_ENTRY))
    return int(f)


UUID_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")


def check_uuid(value):
    """STK-PHONE: the id a phone gives one scan, so the same scan sent twice (offline queue, lost answer) is counted once. None or "" = no id;
    otherwise 8 to 64 of A-Z a-z 0-9 _ -, a string (never a number, a list or JSON true)."""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not UUID_RE.fullmatch(value):
        raise ValueError("The scan id must be 8 to 64 letters, digits, - or _.")
    return value


def check_reason(reason):
    r = (reason or "").strip()
    if r not in REASONS:
        raise ValueError("The reason must be one of: " + ", ".join(REASONS) + ".")
    return r


def check_text(text, minimum=10):
    t = (text or "").strip()
    if len(t) < minimum:
        raise ValueError("Give the reason (at least {0} characters).".format(minimum))
    return t[:1000]


def thresholds(max_pieces=None, max_percent=None):
    """The owner's setting, its defaults for a missing value. Refuses nonsense (negative, not a number, above the caps, a JSON true / false)."""
    if isinstance(max_pieces, bool) or isinstance(max_percent, bool):
        raise ValueError("The small-difference limits must be numbers.")
    p = DEFAULT_MAX_PIECES if max_pieces in (None, "") else max_pieces
    c = DEFAULT_MAX_PERCENT if max_percent in (None, "") else max_percent
    try:
        p, c = float(p), float(c)
    except (TypeError, ValueError):
        raise ValueError("The small-difference limits must be numbers.") from None
    if p != p or c != c or p < 0 or p != int(p) or p > 1000 or c < 0 or c > 100:
        raise ValueError("Pieces per item: a whole number 0 to 1000; percent of pieces counted: 0 to 100.")
    return int(p), round(c, 4)


def totals_by_item(entries, round_no=None):
    """Counted pieces per item from the count entries ({item_code, qty, round, voided}); voided entries do not count."""
    out = {}
    for e in entries:
        if e.get("voided"):
            continue
        if round_no is not None and int(e.get("round") or 1) != round_no:
            continue
        code = e.get("item_code")
        out[code] = out.get(code, 0) + int(e.get("qty") or 0)
    return out


def counted(entries, recount_items):
    """The final count of each item: the second count for the items sent to a second count, the first count for the others.
    Returns {item: (qty, round_used)}."""
    first, second = totals_by_item(entries, 1), totals_by_item(entries, 2)
    out = {k: (v, 1) for k, v in first.items() if k not in set(recount_items or ())}
    for k in recount_items or ():
        out[k] = (second.get(k, 0), 2)
    return out


def differences(system, counts, scope=None):
    """Lines for every item in the comparison: the items counted, the items with system stock (scope), each with system, counted and the
    difference (counted - system: negative = shortage). system: {item: qty}; counts: {item: (qty, round)}."""
    items = set(counts) | {k for k, v in system.items() if abs(float(v or 0)) > 1e-9}
    if scope is not None:
        items |= set(scope)
    lines = []
    for k in sorted(items):
        sq = float(system.get(k, 0) or 0)
        cq, rnd = counts.get(k, (0, 1))
        lines.append({"item_code": k, "system_qty": sq, "counted_qty": float(cq), "diff_qty": round(float(cq) - sq, 6), "round": rnd})
    return lines


def recount_list(system, first_counts, max_pieces):
    """Items whose first count differs from the system by MORE than the per-item limit: they get a second count."""
    items = set(first_counts) | {k for k, v in system.items() if abs(float(v or 0)) > 1e-9}
    return sorted(k for k in items if abs(float(first_counts.get(k, 0)) - float(system.get(k, 0) or 0)) > max_pieces + 1e-9)


def summary(lines):
    short = sum(-ln["diff_qty"] for ln in lines if ln["diff_qty"] < 0)
    over = sum(ln["diff_qty"] for ln in lines if ln["diff_qty"] > 0)
    return {"counted_pieces": sum(ln["counted_qty"] for ln in lines), "short_pieces": short, "over_pieces": over,
            "diff_lines": sum(1 for ln in lines if abs(ln["diff_qty"]) > 1e-9), "abs_diff": short + over}


def tier(lines, max_pieces, max_percent, moved_during_count=False):
    """D-079: "Small" when every item differs by at most max_pieces AND the total absolute difference is at most max_percent % of the pieces
    counted; else "Large". No difference at all is Small. Stock moved during the count: Large (the owner looks at it)."""
    s = summary(lines)
    if s["diff_lines"] == 0:
        return "Small"
    if moved_during_count:
        return "Large"
    if any(abs(ln["diff_qty"]) > max_pieces + 1e-9 for ln in lines):
        return "Large"
    if s["abs_diff"] > s["counted_pieces"] * max_percent / 100.0 + 1e-9:
        return "Large"
    return "Small"


def approve_action(tier_name):
    return "STK-APPROVE-SMALL" if tier_name == "Small" else "STK-APPROVE-LARGE"


def missing_reasons(lines):
    return sorted(ln["item_code"] for ln in lines if abs(float(ln.get("diff_qty") or 0)) > 1e-9 and ln.get("reason") not in REASONS)


def postings(lines):
    """The stock documents of an approved count (FIFO study O-8 / D-F6): (issue_rows, receipt_rows), each [(item_code, qty)]."""
    issue = [(ln["item_code"], -ln["diff_qty"]) for ln in lines if ln["diff_qty"] < -1e-9]
    receipt = [(ln["item_code"], ln["diff_qty"]) for ln in lines if ln["diff_qty"] > 1e-9]
    return issue, receipt


def can_move(old, new):
    allowed = {"Counting": {"Recount", "Submitted", "Cancelled"}, "Recount": {"Submitted", "Cancelled"}, "Submitted": {"Posted", "Rejected"}}
    return new in allowed.get(old, set())


def season_of(value):
    v = (value or "").strip() if isinstance(value, str) else value
    return v or NO_SEASON


def report(lines, with_values):
    """Shrinkage by reason, by season and by branch from the lines of POSTED counts (each {branch, reason, season, diff_qty, value}).
    Shortages and surpluses are kept apart (a surplus never hides a theft). Values only when with_values."""
    def bucket(key):
        out = {}
        for ln in lines:
            d = float(ln.get("diff_qty") or 0)
            if abs(d) < 1e-9:
                continue
            k = ln.get(key) or (NO_SEASON if key == "season" else "-")
            b = out.setdefault(k, {"key": k, "short_pieces": 0.0, "over_pieces": 0.0, "lines": 0})
            b["lines"] += 1
            if d < 0:
                b["short_pieces"] += -d
            else:
                b["over_pieces"] += d
            if with_values:
                v = float(ln.get("value") or 0)
                b["short_value"] = round(b.get("short_value", 0.0) + (-v if d < 0 else 0.0), 2)
                b["over_value"] = round(b.get("over_value", 0.0) + (v if d > 0 else 0.0), 2)
        return [out[k] for k in sorted(out)]
    rep = {"by_reason": bucket("reason"), "by_season": bucket("season"), "by_branch": bucket("branch"), "values_shown": bool(with_values)}
    for b in rep["by_reason"]:
        b["label"] = REASON_AR.get(b["key"], b["key"])
    return rep


def owner_message(name, branch, s, tier_name, event):
    """The owner's WhatsApp text (queued Pending, never sent here): pieces only, no value."""
    words = {"submitted": "جرد مُقدَّم", "approved": "جرد اعتمده", "rejected": "جرد مرفوض"}
    return ("PARIS - {0}: {1} - فرع {2} - عجز {3:g} قطعة، زيادة {4:g} قطعة، {5} صنف به فرق - {6}"
            .format(words.get(event, event), name, branch, s["short_pieces"], s["over_pieces"], s["diff_lines"], TIER_AR.get(tier_name, tier_name)))[:1000]


def month_range(month):
    import datetime

    try:
        y, m = (int(x) for x in str(month).split("-")[:2])
        start = datetime.date(y, m, 1)
    except (TypeError, ValueError):
        raise ValueError("The month is YYYY-MM.") from None
    end = (datetime.date(y + (m == 12), m % 12 + 1, 1) - datetime.timedelta(days=1))
    return start, end
