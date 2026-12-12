"""F5 (D-080, D-090 revised by D-091, D-097): pure rules of the salesperson / monthly target / commission feature. No Frappe here
(tests/paris/test_sales_team_logic.py); the Frappe side is paris_erp/sales_team.py.

- The salesperson is set PER LINE: the invoice's salesperson is preselected on every line and the cashier may change any line, so two or
  more salespeople can share one invoice (D-091). Commission and target pieces follow each line.
- Commission per person (D-080): DEFAULT = pieces sold x a fixed amount per piece; a percentage of the line's net sales is selectable per
  person. Rules are never edited: a change is a new rule with a start date (not before the first day of the current month, so a closed month
  is never re-priced); the rule in force on the SALE day applies.
- A return deducts from the salesperson of the ORIGINAL line it returns, with the original line's rule and net of that line's discount
  (the original line's net amount per piece x pieces returned). It counts in the month of the return.
- Monthly target per salesperson per branch in PIECES; a value target is an optional extra."""
import calendar
import datetime
import math
import re

BASES = ("Per Piece", "Percent")
DEFAULT_BASIS = "Per Piece"
BASIS_AR = {"Per Piece": "مبلغ ثابت لكل قطعة", "Percent": "نسبة من صافي البيع"}
MAX_PER_PIECE = 100000.0
MAX_TARGET_PIECES = 1000000
MAX_TARGET_VALUE = 1e10
# keys that carry money: closed to a user who sells now (blind drawer, D-026 #2 / D-032 (3)); pieces stay
VALUE_KEYS = ("sales_value", "returns_value", "net_value", "commission_earned", "commission_reversed", "commission_due", "target_value",
              "value_pct", "net_amount", "commission", "rule")
_MONTH = re.compile(r"^(\d{4})-(\d{2})$")


def money(x):
    return float(math.floor(abs(float(x)) * 100 + 0.5 + 1e-9) / 100.0) * (1 if float(x) >= 0 else -1)


def _num(value, what):
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} is not a number")
    if math.isnan(v) or math.isinf(v):
        raise ValueError(f"{what} is not a number")
    return v


def _date(value):
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        raise ValueError(f"{value!r} is not a date (YYYY-MM-DD)")


# ---------------------------------------------------------------- rules
def check_rule(basis, rate):
    if basis not in BASES:
        raise ValueError(f"basis must be one of {', '.join(BASES)}")
    r = _num(rate, "rate")
    if r < 0:
        raise ValueError("rate cannot be negative")
    if basis == "Percent" and r > 100:
        raise ValueError("a percentage is at most 100")
    if basis == "Per Piece" and r > MAX_PER_PIECE:
        raise ValueError(f"an amount per piece is at most {MAX_PER_PIECE:g}")
    return basis, r


def check_valid_from(value, today):
    """A new rule starts today by default; never before the first day of the current month (a closed month is never re-priced)."""
    today = _date(today)
    d = today if value in (None, "") else _date(value)
    if d < today.replace(day=1):
        raise ValueError("a rule cannot start before the first day of the current month")
    return d


def rule_at(rules, sales_person, day):
    """The rule in force for this person on that day: the latest start date on or before the day (same day: the newest)."""
    if not sales_person:
        return None
    day = _date(day)
    best = None
    for r in rules:
        if r.get("sales_person") != sales_person:
            continue
        start = _date(r.get("valid_from"))
        if start > day:
            continue
        key = (start, str(r.get("creation") or ""))
        if best is None or key > best[0]:
            best = (key, r)
    return best[1] if best else None


def line_commission(rule, qty, net_amount):
    if not rule:
        return 0.0
    if rule.get("basis") == "Percent":
        return money(float(net_amount) * float(rule.get("rate") or 0) / 100.0)
    return money(float(qty) * float(rule.get("rate") or 0))


def return_value(orig_qty, orig_net, returned_qty):
    """The returned pieces' share of the original line's net amount (net of that line's discount)."""
    if not orig_qty:
        return 0.0
    return money(float(orig_net) * float(returned_qty) / float(orig_qty))


def return_commission(rule, orig_qty, orig_net, returned_qty):
    """The commission taken back for `returned_qty` pieces of an original line, with the original line's rule (a positive amount)."""
    if not orig_qty:
        return 0.0
    return line_commission(rule, returned_qty, float(orig_net) * float(returned_qty) / float(orig_qty))


# ---------------------------------------------------------------- the salesperson of each line
def resolve_lines(line_people, invoice_person, allowed, required):
    """line_people: the salesperson asked on each line (or none); invoice_person: the invoice's, preselected on every line. allowed: the
    salespeople of this branch. Raises ValueError(code, message)."""
    out = []
    if invoice_person not in (None, "") and (not isinstance(invoice_person, str) or invoice_person not in allowed):
        raise ValueError("BAD_SALESPERSON", f"{invoice_person!r} is not a salesperson of this branch")
    for i, sp in enumerate(line_people, start=1):
        if sp in (None, ""):
            sp = invoice_person or None
        elif not isinstance(sp, str) or sp not in allowed:
            raise ValueError("BAD_SALESPERSON", f"line {i}: {sp!r} is not a salesperson of this branch")
        if required and not sp:
            raise ValueError("SALESPERSON_REQUIRED", f"line {i}: choose the salesperson (this branch has salespeople)")
        out.append(sp)
    return out


# ---------------------------------------------------------------- months and targets
def month_range(month):
    m = _MONTH.match(month or "") if isinstance(month, str) else None
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise ValueError("month must be YYYY-MM")
    y, mo = int(m.group(1)), int(m.group(2))
    return datetime.date(y, mo, 1), datetime.date(y, mo, calendar.monthrange(y, mo)[1])


def check_target(pieces, value):
    p = _num(pieces, "target pieces")
    if p < 0 or p != int(p) or p > MAX_TARGET_PIECES:
        raise ValueError(f"target pieces must be a whole number from 0 to {MAX_TARGET_PIECES}")
    v = None
    if value not in (None, ""):
        v = _num(value, "target value")
        if v < 0 or v > MAX_TARGET_VALUE:
            raise ValueError("target value must be 0 or more")
    return int(p), v


# ---------------------------------------------------------------- the report
def _pct(part, whole):
    if whole in (None, 0, 0.0):
        return None
    return round(float(part) * 100.0 / float(whole), 1)


def report(sales, returns, rules, targets, detail=False):
    """sales: [{sales_person, branch, qty, net_amount, posting_date, invoice, row}] (submitted cashier sales of the month);
    returns: [{sales_person, branch (of the ORIGINAL line), returned_qty, orig_qty, orig_net, orig_date, posting_date, invoice, row}];
    rules: every commission rule of these people; targets: {(sales_person, branch): {target_pieces, target_value}}."""
    rows, lines = {}, []

    def row(sp, br):
        k = (sp, br)
        if k not in rows:
            rows[k] = {"sales_person": sp, "branch": br, "pieces_sold": 0.0, "pieces_returned": 0.0, "sales_value": 0.0, "returns_value": 0.0,
                       "commission_earned": 0.0, "commission_reversed": 0.0, "no_rule": False}
        return rows[k]

    for s in sales:
        if not s.get("sales_person"):
            continue
        r = row(s["sales_person"], s.get("branch"))
        rl = rule_at(rules, s["sales_person"], s["posting_date"])
        c = line_commission(rl, s["qty"], s["net_amount"])
        r["pieces_sold"] += float(s["qty"])
        r["sales_value"] += float(s["net_amount"])
        r["commission_earned"] += c
        r["no_rule"] = r["no_rule"] or rl is None
        if detail:
            lines.append({"kind": "sale", "invoice": s.get("invoice"), "row": s.get("row"), "posting_date": str(s["posting_date"])[:10],
                          "sales_person": s["sales_person"], "branch": s.get("branch"), "item_code": s.get("item_code"), "qty": s["qty"],
                          "net_amount": money(s["net_amount"]), "commission": c})
    for t in returns:
        if not t.get("sales_person"):
            continue
        r = row(t["sales_person"], t.get("branch"))
        rl = rule_at(rules, t["sales_person"], t["orig_date"])
        c = return_commission(rl, t["orig_qty"], t["orig_net"], t["returned_qty"])
        v = return_value(t["orig_qty"], t["orig_net"], t["returned_qty"])
        r["pieces_returned"] += float(t["returned_qty"])
        r["returns_value"] += v
        r["commission_reversed"] += c
        r["no_rule"] = r["no_rule"] or rl is None
        if detail:
            lines.append({"kind": "return", "invoice": t.get("invoice"), "row": t.get("row"), "posting_date": str(t["posting_date"])[:10],
                          "sales_person": t["sales_person"], "branch": t.get("branch"), "item_code": t.get("item_code"), "qty": -t["returned_qty"],
                          "net_amount": -v, "commission": -c})
    for (sp, br) in targets:
        if sp:
            row(sp, br)
    out = []
    for (sp, br), r in sorted(rows.items(), key=lambda kv: (str(kv[0][1] or ""), str(kv[0][0]))):
        tg = targets.get((sp, br)) or {}
        net_pieces = r["pieces_sold"] - r["pieces_returned"]
        net_value = money(r["sales_value"] - r["returns_value"])
        cur = rule_at(rules, sp, datetime.date.max)
        out.append(dict(r, sales_value=money(r["sales_value"]), returns_value=money(r["returns_value"]), net_pieces=_int(net_pieces),
                        pieces_sold=_int(r["pieces_sold"]), pieces_returned=_int(r["pieces_returned"]), net_value=net_value,
                        commission_earned=money(r["commission_earned"]), commission_reversed=money(r["commission_reversed"]),
                        commission_due=money(r["commission_earned"] - r["commission_reversed"]),
                        target_pieces=tg.get("target_pieces"), target_value=tg.get("target_value"),
                        pieces_pct=_pct(net_pieces, tg.get("target_pieces")), value_pct=_pct(net_value, tg.get("target_value")),
                        rule={"basis": cur["basis"], "rate": float(cur["rate"]), "valid_from": str(cur["valid_from"])[:10]} if cur else None))
    rep = {"rows": out, "totals": totals(out), "values_shown": True}
    if detail:
        rep["lines"] = lines
    return rep


def _int(x):
    return int(x) if float(x) == int(float(x)) else float(x)


def totals(rows):
    t = {"pieces_sold": 0, "pieces_returned": 0, "net_pieces": 0, "sales_value": 0.0, "returns_value": 0.0, "net_value": 0.0,
         "commission_earned": 0.0, "commission_reversed": 0.0, "commission_due": 0.0}
    for r in rows:
        for k in t:
            t[k] += r.get(k) or 0
    return {k: (money(v) if isinstance(v, float) else v) for k, v in t.items()}


def totals_match(rep):
    """Control: the totals shown are the sum of the rows shown (a hidden or dropped row breaks it)."""
    return totals(rep["rows"]) == rep["totals"]


def strip_values(rep):
    """Pieces only (a copy): for a user who sells now (blind drawer)."""
    def clean(d):
        return {k: v for k, v in d.items() if k not in VALUE_KEYS}
    out = {"rows": [clean(r) for r in rep["rows"]], "totals": clean(rep["totals"]), "values_shown": False}
    if "lines" in rep:
        out["lines"] = [clean(x) for x in rep["lines"]]
    return out
