"""F24 WEEKLY GROSS MARGIN (owner decision D-085): the pure rules, no Frappe (margin.py is the Frappe side).

Gross margin = sales net of returns and discounts (the lines' net amounts, tax excluded) minus their cost (FIFO: the stock ledger value of the
line; else the line's incoming rate x quantity; else unknown). A line whose cost is unknown stays in the sales but out of the margin and its %
(shown apart as uncosted_sales), so it can never make a margin look better than it is.
Periods: the week runs Saturday to Friday; "week" = this week to the reference day against the same days of the week before; "last_week" =
the last full week against the one before; "mtd" = the month to the reference day against the same days of the month before (clipped to that
month's last day). Flags per row: LOSS (margin below 0), LOSS_SALES (at least one piece sold below its cost), BELOW_MIN (margin % below the
owner's minimum; 0 = off). The item flags (flagged) are listed whatever dimension the screen groups by."""
import calendar
import datetime as dt

WEEK_START = 5                 # Saturday (Python: Monday = 0)
DIMENSIONS = ("item", "item_group", "supplier", "season", "branch", "sales_person")
DIM_FIELD = {"item": "item_code", "item_group": "item_group", "supplier": "supplier", "season": "season", "branch": "branch",
             "sales_person": "sales_person"}
PERIODS = ("week", "last_week", "mtd")
SORTS = ("sales", "margin", "margin_pct", "change")
THRESHOLD_FIELD = "margin_min_percent"
DEFAULTS = {THRESHOLD_FIELD: 0}
EPS = 0.005

LABELS_AR = {
    "title": "هامش الربح الأسبوعي", "week": "هذا الأسبوع", "last_week": "الأسبوع الماضي", "mtd": "من أول الشهر",
    "item": "الصنف", "item_group": "الفئة", "supplier": "المورد", "season": "الموسم", "branch": "الفرع", "sales_person": "البائع",
    "sales": "صافي المبيعات", "cost": "التكلفة", "margin": "مجمل الربح", "margin_pct": "نسبة الهامش ٪", "qty": "الكمية",
    "prev_margin": "ربح الفترة السابقة", "margin_change": "الفرق", "pct_change": "فرق النسبة",
    "uncosted_sales": "مبيعات بدون تكلفة معروفة", "LOSS": "بخسارة", "LOSS_SALES": "قطع بيعت تحت التكلفة",
    "BELOW_MIN": "تحت الحد الأدنى للهامش", "threshold": "الحد الأدنى للهامش ٪", "flagged": "أصناف تحتاج مراجعة",
    "none": "(غير محدد)",
}


def scalar_arg(v):
    if v is None:
        return None
    if isinstance(v, (list, tuple, dict, set)):
        raise ValueError("not plain text")
    s = str(v).strip()
    return s or None


def check_dimension(v):
    v = scalar_arg(v) or "item"
    if v not in DIMENSIONS:
        raise ValueError(f"dimension must be one of {', '.join(DIMENSIONS)}")
    return v


def check_sort(v):
    v = scalar_arg(v) or "sales"
    if v not in SORTS:
        raise ValueError(f"sort must be one of {', '.join(SORTS)}")
    return v


def norm_threshold(v):
    if v in (None, ""):
        return 0.0
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError("the minimum margin is a number from 0 to 100") from None
    if f < 0 or f > 100:
        raise ValueError("the minimum margin is a number from 0 to 100")
    return f


# ---------------------------------------------------------------- periods
def week_start(d):
    return d - dt.timedelta(days=(d.weekday() - WEEK_START) % 7)


def _same_day_prev_month(d):
    y, m = (d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12)
    first = dt.date(y, m, 1)
    return first, dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def periods(kind, ref):
    if kind == "week":
        ws = week_start(ref)
        return {"current": (ws, ref), "previous": (ws - dt.timedelta(days=7), ref - dt.timedelta(days=7))}
    if kind == "last_week":
        ws = week_start(ref) - dt.timedelta(days=7)
        return {"current": (ws, ws + dt.timedelta(days=6)), "previous": (ws - dt.timedelta(days=7), ws - dt.timedelta(days=1))}
    if kind == "mtd":
        return {"current": (ref.replace(day=1), ref), "previous": _same_day_prev_month(ref)}
    raise ValueError(f"period must be one of {', '.join(PERIODS)}")


# ---------------------------------------------------------------- lines
def line_cost(row):
    """The FIFO cost of one invoice line: minus its stock ledger value (a sale takes value out, a return puts it back); else the line's
    incoming rate x quantity; else None (unknown)."""
    if row.get("sle_value") is not None:
        return -float(row["sle_value"])
    rate = float(row.get("incoming_rate") or 0)
    if rate > 0:
        return rate * float(row.get("qty") or 0)
    return None


def _r(v):
    return None if v is None else round(v, 2)


def _aggregate(lines, field):
    out = {}
    for ln in lines:
        key = ln.get(field) or ""
        a = out.setdefault(key, {"key": key, "sales": 0.0, "costed_sales": 0.0, "cost": 0.0, "qty": 0.0, "loss_lines": 0, "lines": 0})
        net = float(ln.get("net") or 0)
        a["sales"] += net
        a["qty"] += float(ln.get("qty") or 0)
        a["lines"] += 1
        cost = ln.get("cost")
        if cost is None:
            continue
        a["costed_sales"] += net
        a["cost"] += float(cost)
        if not ln.get("is_return") and net < float(cost) - EPS:
            a["loss_lines"] += 1
    return out


def _finish(a, threshold):
    margin = a["costed_sales"] - a["cost"]
    pct = (margin / a["costed_sales"] * 100) if a["costed_sales"] > EPS else None
    flags = []
    if a["lines"] and margin < -EPS:
        flags.append("LOSS")
    if a["loss_lines"]:
        flags.append("LOSS_SALES")
    if threshold > 0 and pct is not None and pct < threshold - 1e-9:
        flags.append("BELOW_MIN")
    return {"key": a["key"], "sales": _r(a["sales"]), "costed_sales": _r(a["costed_sales"]), "uncosted_sales": _r(a["sales"] - a["costed_sales"]),
            "cost": _r(a["cost"]), "margin": _r(margin), "margin_pct": _r(pct), "qty": _r(a["qty"]), "loss_lines": a["loss_lines"], "flags": flags}


def _totals(aggs, threshold):
    t = {"key": None, "sales": 0.0, "costed_sales": 0.0, "cost": 0.0, "qty": 0.0, "loss_lines": 0, "lines": 0}
    for a in aggs.values():
        for k in ("sales", "costed_sales", "cost", "qty", "loss_lines", "lines"):
            t[k] += a[k]
    out = _finish(t, threshold)
    out.pop("key")
    return out


def _sort_key(sort):
    if sort == "margin":
        return lambda r: (-(r["margin"] or 0), str(r["key"]))
    if sort == "margin_pct":
        return lambda r: (r["margin_pct"] is None, r["margin_pct"] if r["margin_pct"] is not None else 0, str(r["key"]))
    if sort == "change":
        return lambda r: (r["margin_change"] is None, r["margin_change"] if r["margin_change"] is not None else 0, str(r["key"]))
    return lambda r: (-(r["sales"] or 0), str(r["key"]))


def report(cur_lines, prev_lines, dimension, threshold, sort="sales", limit=200):
    field = DIM_FIELD[check_dimension(dimension)]
    threshold = norm_threshold(threshold)
    cur, prev = _aggregate(cur_lines, field), _aggregate(prev_lines, field)
    rows = []
    for key in sorted(set(cur) | set(prev), key=str):
        r = _finish(cur.get(key) or {"key": key, "sales": 0.0, "costed_sales": 0.0, "cost": 0.0, "qty": 0.0, "loss_lines": 0, "lines": 0}, threshold)
        p = _finish(prev[key], threshold) if key in prev else None
        r["prev_sales"] = p["sales"] if p else None
        r["prev_margin"] = p["margin"] if p else None
        r["prev_margin_pct"] = p["margin_pct"] if p else None
        r["margin_change"] = _r(r["margin"] - p["margin"]) if p else None
        r["pct_change"] = _r(r["margin_pct"] - p["margin_pct"]) if p and r["margin_pct"] is not None and p["margin_pct"] is not None else None
        rows.append(r)
    rows.sort(key=_sort_key(check_sort(sort)))
    items = _aggregate(cur_lines, "item_code")
    flagged = []
    for key in sorted(items, key=str):
        f = _finish(items[key], threshold)
        if f["flags"]:
            flagged.append({"item_code": key, "sales": f["sales"], "margin": f["margin"], "margin_pct": f["margin_pct"], "flags": f["flags"]})
    flagged.sort(key=lambda r: (r["margin"] or 0, r["item_code"]))
    return {"rows": rows[:max(int(limit or 0), 0)] if limit else rows, "row_count": len(rows), "totals": _totals(cur, threshold),
            "prev_totals": _totals(prev, threshold), "flagged": flagged}


def owner_message(week_label):
    """The owner's weekly alert: no figure at all (the WhatsApp queue is readable by other roles, D-036)."""
    return f"PARIS - هامش الربح الأسبوعي للأسبوع الذي بدأ {week_label} جاهز، وفيه أصناف بخسارة أو تحت الحد الأدنى للهامش. افتح شاشة هامش الربح."
