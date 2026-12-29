"""F33 MONTHLY BRANCH RANKING / ترتيب الفروع الشهري (owner decision D-086): the pure rules (no Frappe; tests/paris/test_branch_rank_logic.py).

A branch's figures for a month, the ranking of the branches, what improved or worsened against the month before, the Arabic summary and the
branch manager's card (his own figures only: no purchase cost, no margin, no score). branch_rank.py reads the documents and applies who sees what."""
import calendar
import datetime as dt
import re

# key -> (Arabic label, "high" = more is better / "low" = less is better)
METRICS = {
    "sales": ("صافي المبيعات", "high"),
    "growth_mom": ("النمو عن الشهر الماضي ٪", "high"),
    "growth_yoy": ("النمو عن نفس الشهر السنة الماضية ٪", "high"),
    "margin": ("مجمل الربح", "high"),
    "margin_pct": ("نسبة مجمل الربح ٪", "high"),
    "avg_ticket": ("متوسط الفاتورة", "high"),
    "pieces_per_invoice": ("عدد القطع في الفاتورة", "high"),
    "returns_pct": ("نسبة المرتجعات ٪", "low"),
    "stocktake_diff_pieces": ("فروق الجرد (قطع)", "low"),
    "stocktake_value": ("قيمة عجز الجرد", "low"),
    "cash_diff": ("فروق الخزنة", "low"),
    "expenses_pct": ("المصروفات ٪ من المبيعات", "low"),
    "dead_stock_pieces": ("البضاعة الراكدة (قطع)", "low"),
    "dead_stock_value": ("قيمة البضاعة الراكدة", "low"),
    "attendance_pct": ("نسبة حضور الموظفين ٪", "high"),
}
SCORE_KEYS = ("sales", "growth_mom", "growth_yoy", "margin_pct", "avg_ticket", "pieces_per_invoice", "returns_pct", "stocktake_diff_pieces",
              "cash_diff", "expenses_pct", "dead_stock_pieces", "attendance_pct")
COMPARE_KEYS = ("sales", "margin_pct", "avg_ticket", "pieces_per_invoice", "returns_pct", "stocktake_diff_pieces", "cash_diff", "expenses_pct",
                "dead_stock_pieces", "attendance_pct")
# purchase cost, and every figure from which it can be worked out (RA-15 / D-095 (2) / D-099): never on a branch manager's card
COST_KEYS = ("cost", "margin", "margin_pct", "costed_sales", "uncosted_sales", "stocktake_value", "dead_stock_value",
             "profit", "profit_pct")      # D-146 branch profit = margin less expenses: worked out from cost
MANAGER_KEYS = tuple(k for k in COMPARE_KEYS if k not in COST_KEYS)
LABELS_AR = {k: v[0] for k, v in METRICS.items()}
LABELS_AR.update({"title": "ترتيب الفروع الشهري", "position": "المركز", "of": "من", "score": "النقاط", "branch": "الفرع", "month": "الشهر",
                  "improved": "تحسن", "worsened": "تراجع", "summary": "الملخص", "expenses": "المصروفات", "uncosted_sales": "مبيعات بدون تكلفة معروفة",
                  "stocktake_short_pieces": "عجز الجرد (قطع)", "stocktake_over_pieces": "زيادة الجرد (قطع)", "not_available": "غير متاح بعد",
                  "partial": "الشهر الحالي حتى اليوم",
                  "profit": "ربح الفرع بعد المصروفات", "profit_pct": "نسبة ربح الفرع ٪"})
MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


def scalar_arg(v):
    if v is None:
        return None
    if isinstance(v, (list, tuple, dict, set)):
        raise ValueError("not plain text")
    s = str(v).strip()
    return s or None


def shift(y, m, k):
    n = y * 12 + (m - 1) + k
    return n // 12, n % 12 + 1


def month_range(y, m):
    return dt.date(y, m, 1), dt.date(y, m, calendar.monthrange(y, m)[1])


def parse_month(v, today):
    """'YYYY-MM' (the current month counts to date); default = the last full month; never a future month."""
    s = scalar_arg(v)
    if s is None:
        return shift(today.year, today.month, -1)
    m = MONTH_RE.match(s)
    if not m:
        raise ValueError("month is YYYY-MM")
    y, mo = int(m.group(1)), int(m.group(2))
    if y < 2000 or not 1 <= mo <= 12:
        raise ValueError("month is YYYY-MM")
    if (y, mo) > (today.year, today.month):
        raise ValueError("a future month has no figures")
    return y, mo


def _clip(y, m, day):
    return dt.date(y, m, min(day, calendar.monthrange(y, m)[1]))


def ranges(y, m, today):
    """The month and what it is compared with; the current month counts to today, against the same days of the months compared."""
    partial = (y, m) == (today.year, today.month)
    py, pm = shift(y, m, -1)
    if partial:
        return {"current": (dt.date(y, m, 1), today), "previous": (dt.date(py, pm, 1), _clip(py, pm, today.day)),
                "last_year": (dt.date(y - 1, m, 1), _clip(y - 1, m, today.day)), "partial": True}
    return {"current": month_range(y, m), "previous": month_range(py, pm), "last_year": month_range(y - 1, m), "partial": False}


def line_cost(row):
    """The FIFO cost of one invoice line: minus its stock ledger value (a sale takes value out, a return puts it back); else the line's incoming
    rate x quantity; else None (unknown). Same rule as F24 (margin_logic.line_cost)."""
    if row.get("sle_value") is not None:
        return -float(row["sle_value"])
    rate = float(row.get("incoming_rate") or 0)
    if rate > 0:
        return rate * float(row.get("qty") or 0)
    return None


def _r(v):
    return None if v is None else round(float(v), 2)


def _pct(a, b):
    return None if a is None or not b or b <= 0 else _r(100.0 * a / b)


def _growth(cur, prev):
    return None if prev is None or prev <= 0 else _r(100.0 * (cur - prev) / prev)


def figures(raw):
    """raw: sales (net, returns deducted), gross_sales (invoices that are not returns), returns (their size), invoices, pieces, costed_sales, cost,
    uncosted_sales, prev_sales, ly_sales; and, only when their feature exists on the site: stocktake {short_pieces, over_pieces, short_value,
    over_value}, cash_diff (size of the differences), expenses, dead {pieces, value}, attendance_pct."""
    sales = float(raw.get("sales") or 0)
    gross = float(raw.get("gross_sales") or 0)
    inv = int(raw.get("invoices") or 0)
    costed = float(raw.get("costed_sales") or 0)
    cost = float(raw.get("cost") or 0)
    margin = None if abs(costed) < 1e-9 else costed - cost
    st = raw.get("stocktake")
    dead = raw.get("dead")
    exp = raw.get("expenses")
    out = {
        "sales": _r(sales), "gross_sales": _r(gross), "returns": _r(raw.get("returns") or 0), "invoices": inv, "pieces": _r(raw.get("pieces") or 0),
        "growth_mom": _growth(sales, raw.get("prev_sales")), "growth_yoy": _growth(sales, raw.get("ly_sales")),
        "costed_sales": _r(costed), "cost": _r(cost), "uncosted_sales": _r(raw.get("uncosted_sales") or 0),
        "margin": _r(margin), "margin_pct": _pct(margin, costed) if margin is not None else None,
        "avg_ticket": _r(gross / inv) if inv else None, "pieces_per_invoice": _r(float(raw.get("pieces") or 0) / inv) if inv else None,
        "returns_pct": _pct(float(raw.get("returns") or 0), gross) if inv else None,
        "stocktake_short_pieces": None, "stocktake_over_pieces": None, "stocktake_diff_pieces": None, "stocktake_value": None,
        "cash_diff": _r(raw.get("cash_diff")), "expenses": _r(exp), "expenses_pct": _pct(exp, sales) if exp is not None else None,
        "dead_stock_pieces": None, "dead_stock_value": None, "attendance_pct": _r(raw.get("attendance_pct")),
        # D-146: the branch's profit = its gross margin less its posted expenses; unknown (None) when either is unknown, never the margin alone
        "profit": _r(margin - float(exp)) if margin is not None and exp is not None else None,
        "profit_pct": _pct(margin - float(exp), sales) if margin is not None and exp is not None and abs(sales) > 1e-9 else None,
    }
    if st is not None:
        s, o = float(st.get("short_pieces") or 0), float(st.get("over_pieces") or 0)
        out.update({"stocktake_short_pieces": _r(s), "stocktake_over_pieces": _r(o), "stocktake_diff_pieces": _r(s + o),
                    "stocktake_value": _r(float(st.get("short_value") or 0) - float(st.get("over_value") or 0))})
    if dead is not None:
        out.update({"dead_stock_pieces": _r(dead.get("pieces") or 0), "dead_stock_value": _r(dead.get("value")) if dead.get("value") is not None else None})
    return out


def rank(cards):
    """{branch: figures} -> {branch: {"position", "score", "points"}}. Per figure, the branches that have it are placed from worst (0) to best (100)
    by distinct value (ties share the points; a figure with fewer than two distinct values ranks nobody); score = the mean of a branch's points;
    position 1 = best; equal scores share a position; a branch with no score comes last."""
    points = {b: {} for b in cards}
    for k in SCORE_KEYS:
        better = METRICS[k][1]
        vals = {b: c.get(k) for b, c in cards.items() if c.get(k) is not None}
        distinct = sorted(set(vals.values()), reverse=(better == "low"))       # worst first
        if len(distinct) < 2:
            continue
        for b, v in vals.items():
            points[b][k] = _r(100.0 * distinct.index(v) / (len(distinct) - 1))
    out = {}
    for b in cards:
        p = points[b]
        out[b] = {"points": p, "score": _r(sum(p.values()) / len(p)) if p else None}
    order = sorted(cards, key=lambda b: (out[b]["score"] is None, -(out[b]["score"] or 0), -float(cards[b].get("sales") or 0), b))
    for i, b in enumerate(order):
        prev = order[i - 1] if i else None
        out[b]["position"] = out[prev]["position"] if prev is not None and out[prev]["score"] == out[b]["score"] else i + 1
    return out


def compare(cur, prev, keys=COMPARE_KEYS):
    """(improved, worsened): the figures of `keys` present in both months that moved by more than half a percent."""
    up, down = [], []
    for k in keys:
        a, b = (cur or {}).get(k), (prev or {}).get(k)
        if a is None or b is None or abs(a - b) <= max(0.005 * abs(b), 0.01):
            continue
        better = (a > b) if METRICS[k][1] == "high" else (a < b)
        (up if better else down).append(k)
    return up, down


def summary_ar(position, n, prev_position, improved, worsened):
    s = f"المركز {position} من {n}"
    if prev_position:
        if prev_position > position:
            s += f" (تقدم من المركز {prev_position})"
        elif prev_position < position:
            s += f" (تأخر من المركز {prev_position})"
        else:
            s += " (نفس مركز الشهر الماضي)"
    s += "."
    if improved:
        s += " تحسن: " + "، ".join(LABELS_AR[k] for k in improved) + "."
    if worsened:
        s += " تراجع: " + "، ".join(LABELS_AR[k] for k in worsened) + "."
    if not improved and not worsened:
        s += " لا تغيير يذكر عن الشهر الماضي."
    return s


def chain_summary_ar(rk, rk_prev, changes):
    """The owner's summary of the chain (names other branches: owner / chain-wide viewers only)."""
    if not rk:
        return "لا توجد فروع."
    order = sorted(rk, key=lambda b: (rk[b]["position"], b))
    s = f"الأول: {order[0]}."
    if len(order) > 1:
        s += f" الأخير: {order[-1]}."
    moves = [(rk_prev[b]["position"] - rk[b]["position"], b) for b in order if b in (rk_prev or {}) and rk_prev[b].get("position")]
    best = max(moves, default=None)
    worst = min(moves, default=None)
    if best and best[0] > 0:
        s += f" أكبر تقدم: {best[1]} (من المركز {rk_prev[best[1]]['position']} إلى {rk[best[1]]['position']})."
    if worst and worst[0] < 0:
        s += f" أكبر تراجع: {worst[1]} (من المركز {rk_prev[worst[1]]['position']} إلى {rk[worst[1]]['position']})."
    most_up = max(order, key=lambda b: len((changes.get(b) or ([], []))[0]))
    most_down = max(order, key=lambda b: len((changes.get(b) or ([], []))[1]))
    if (changes.get(most_up) or ([], []))[0]:
        s += f" أكثر فرع تحسنت أرقامه: {most_up}."
    if (changes.get(most_down) or ([], []))[1]:
        s += f" أكثر فرع تراجعت أرقامه: {most_down}."
    return s


def for_manager(card):
    """A branch manager's own card: his figures without purchase cost or margin, his position and the number of branches; never the score or
    the per-figure points (they are worked out from the other branches' figures)."""
    return {k: v for k, v in card.items() if k not in COST_KEYS and k not in ("score", "points")}


def owner_message(month_label):
    return f"PARIS - ترتيب الفروع الشهري لشهر {month_label} جاهز. افتح شاشة «ترتيب الفروع» لترى ترتيب كل فرع وما تحسن وما تراجع."
