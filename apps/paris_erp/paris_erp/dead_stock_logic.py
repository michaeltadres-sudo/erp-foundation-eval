"""F19 DEAD / SLOW STOCK ALERT (owner decision D-084): the rules, pure Python (no Frappe), tested by tests/paris/test_dead_stock_logic.py.
dead_stock.py reads the site and calls these. Nothing here writes anything, moves stock or changes a price.

A row is one item (variant: size / colour) in one branch with stock on hand, listed when:
  NO_SALE  no sale for at least `dsa_no_sale_days` days (owner setting, default 60). Counted from the last sale in that branch, or from the first
           arrival in that branch when it never sold there. A customer return is not a sale; a POS invoice not yet consolidated is.
  SLOW     otherwise, when the item has a season: sold in the season / (stock at the season start + received in the season) is below
           `dsa_sell_through_pct` % (default 20), and the stock is at least `dsa_min_age_days` days old (default 30) so a new delivery is not
           called slow.
Chain rows (branch CHAIN) apply the same rules to the sum of every branch: an item that sells in one branch is not dead chain-wide.
Suggested action (a suggestion only; the owner marks what he decides):
  Transfer  to the branch that sold the most of the same item in the last `dsa_no_sale_days` days (branch rows only);
  Return    to the supplier of the oldest pieces when the owner listed that supplier as accepting returns (`dsa_return_suppliers`);
  Bundle    when only a few odd pieces are left (at most `dsa_bundle_max_qty`);
  Markdown  `dsa_markdown_pct` %, twice as deep when the stock is twice as old (capped at MAX_MARKDOWN). The price itself changes only through
            the normal price change path (Item Price, logged in PARIS Price Change): never here.
FIFO value: the purchase cost of the pieces left, oldest lots first (lot_ledger), shown to cost readers only; never Item.valuation_rate."""
import datetime as _dt

CHAIN = "__CHAIN__"
DEFAULTS = {"dsa_no_sale_days": 60, "dsa_sell_through_pct": 20, "dsa_min_age_days": 30, "dsa_markdown_pct": 20, "dsa_bundle_max_qty": 2}
NUMERIC_FIELDS = tuple(DEFAULTS)
TEXT_FIELDS = ("dsa_return_suppliers",)
RANGES = {"dsa_no_sale_days": (7, 365, True), "dsa_sell_through_pct": (0, 100, False), "dsa_min_age_days": (0, 365, True),
          "dsa_markdown_pct": (1, 90, False), "dsa_bundle_max_qty": (0, 50, True)}
MAX_MARKDOWN = 70
ACTION_TYPES = ("Transfer", "Markdown", "Return", "Bundle", "Keep")
CLOSE_OUTCOMES = ("Done", "Dropped")
SIZE_WORDS = ("size", "مقاس")
COLOUR_WORDS = ("color", "colour", "لون")
SALES = ("Sales Invoice", "POS Invoice", "Delivery Note")
COST_KEYS = ("fifo_value", "cost_complete")
LABELS_AR = {"title": "تنبيه البضاعة الراكدة والبطيئة", "NO_SALE": "لم يُبع منذ مدة", "SLOW": "بيع بطيء في الموسم",
             "Transfer": "نقل لفرع يبيعه", "Markdown": "تخفيض السعر", "Return": "مرتجع للمورد", "Bundle": "عرض مجمّع", "Keep": "يبقى كما هو",
             "Done": "تم", "Dropped": "أُلغي", "Marked": "قرار المالك", "qty": "الكمية", "fifo": "قيمة التكلفة (الأقدم أولاً)",
             "days_since_last_sale": "أيام بدون بيع", "season": "الموسم", "supplier": "المورد", "other_branch": "فرع آخر", "chain": "كل الفروع"}


# ---------------------------------------------------------------- settings and arguments
def _num(v, f):
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{f} must be a number") from None


def lines_of(text):
    out = []
    for ln in str(text or "").replace("\r", "\n").split("\n"):
        ln = ln.strip()
        if ln and ln not in out:
            out.append(ln)
    return out


def norm_settings(raw):
    """raw: {field: stored value or None}. The settings in force (a blank or missing value is the default, never 0); ValueError when out of range."""
    raw = raw or {}
    out = {}
    for f, dflt in DEFAULTS.items():
        v = raw.get(f)
        x = dflt if v in (None, "") else _num(v, f)
        lo, hi, whole = RANGES[f]
        if (whole and x != int(x)) or not lo <= x <= hi:
            raise ValueError(f"{f} must be {'a whole number ' if whole else ''}from {lo} to {hi}")
        out[f] = int(x) if whole or x == int(x) else x
    out["dsa_return_suppliers"] = lines_of(raw.get("dsa_return_suppliers"))
    return out


def scalar_arg(v):
    """A whitelisted call's filter argument as plain text: a JSON list or object would become a filter operator; refused (ValueError)."""
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        raise ValueError("a filter argument must be plain text")
    v = str(v).strip()
    return v or None


def size_colour(attrs):
    size = colour = None
    for name, value in attrs or []:
        n = str(name or "").casefold()
        if size is None and any(k in n for k in SIZE_WORDS):
            size = str(value)
        elif colour is None and any(k in n for k in COLOUR_WORDS):
            colour = str(value)
    return size, colour


# ---------------------------------------------------------------- movements
def classify(r):
    """(kind, qty>0) of one stock ledger row: sale / sale_return / arrival (purchase, receipt, transfer in) / adjust_in / out."""
    vt, q = r.get("voucher_type"), float(r.get("actual_qty") or 0)
    if vt in SALES:
        return ("sale", -q) if q < 0 else ("sale_return", q)
    if vt == "Stock Reconciliation":
        return ("adjust_in", q) if q > 0 else ("out", -q)
    if vt in ("Purchase Receipt", "Purchase Invoice", "Stock Entry"):
        return ("arrival", q) if q > 0 else ("out", -q)
    return ("adjust_in", q) if q > 0 else ("out", -q)


def _date(v):
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    return _dt.date.fromisoformat(str(v)[:10])


def stats(movements, today, windows, recent_days, pending=()):
    """{(item, branch): facts}. movements: stock ledger rows (item_code, branch, date, actual_qty, voucher_type, purpose); pending: POS invoice
    lines not yet consolidated (item_code, branch, date, qty), counted as sales. windows: {item: (season start, season end) or None}."""
    out = {}
    recent_from = today - _dt.timedelta(days=recent_days)

    def st(item, branch):
        return out.setdefault((item, branch), {"last_sale": None, "first_arrival": None, "recent_sold": 0.0, "opening": 0.0, "received": 0.0,
                                               "sold": 0.0, "window": windows.get(item)})

    rows = [dict(m, _kind=classify(m)) for m in movements] + [
        dict(p, _kind=("sale", float(p.get("qty") or 0))) for p in pending if float(p.get("qty") or 0) > 0]
    for m in rows:
        kind, q = m["_kind"]
        if q <= 0:
            continue
        day = _date(m["date"])
        s = st(m["item_code"], m["branch"])
        if kind in ("arrival", "adjust_in") and (s["first_arrival"] is None or day < s["first_arrival"]):
            s["first_arrival"] = day
        if kind == "sale" and (s["last_sale"] is None or day > s["last_sale"]):
            s["last_sale"] = day
        sign = {"sale": -1, "out": -1}.get(kind, 1)
        if day >= recent_from:
            s["recent_sold"] += q if kind == "sale" else (-q if kind == "sale_return" else 0)
        win = s["window"]
        if win:
            start, end = _date(win[0]), min(_date(win[1]), today)
            if day < start:
                s["opening"] += sign * q
            elif day <= end:
                if kind == "arrival":
                    s["received"] += q
                elif kind == "sale":
                    s["sold"] += q
                elif kind == "sale_return":
                    s["sold"] -= q
                elif kind == "adjust_in":
                    s["opening"] += q        # a count found in the season is stock to sell, not a delivery
                elif kind == "out":
                    s["opening"] -= q
    return out


# ---------------------------------------------------------------- rules
def _flag(last_sale, first_arrival, opening, received, sold, has_window, today, cfg):
    ref = last_sale or first_arrival
    days = (today - ref).days if ref else None
    available = max(0.0, opening) + received
    st = (max(0.0, sold) / available) if (has_window and available > 0) else None
    age = (today - first_arrival).days if first_arrival else None
    if days is not None and days >= cfg["dsa_no_sale_days"]:
        return "NO_SALE", days, available, st
    if st is not None and age is not None and age >= cfg["dsa_min_age_days"] and st * 100 < cfg["dsa_sell_through_pct"]:
        return "SLOW", days, available, st
    return None, days, available, st


def _markdown(days, cfg):
    pct = cfg["dsa_markdown_pct"]
    if days is not None and days >= 2 * cfg["dsa_no_sale_days"]:
        return min(2 * pct, max(pct, MAX_MARKDOWN))
    return pct


def suggest(item, branch, qty, days, supplier, sellers, cfg):
    """sellers: {branch: qty sold of this item recently} (other branches). The first that applies: Transfer, Return, Bundle, Markdown."""
    best = sorted(((q, b) for b, q in (sellers or {}).items() if b != branch and q > 0), key=lambda t: (-t[0], t[1]))
    if branch != CHAIN and best:
        q, b = best[0]
        return {"action": "Transfer", "target": b, "action_qty": int(min(qty, max(1, round(q)))), "markdown_pct": None}
    if supplier and supplier in cfg["dsa_return_suppliers"]:
        return {"action": "Return", "target": None, "action_qty": int(qty), "markdown_pct": None}
    if qty <= cfg["dsa_bundle_max_qty"]:
        return {"action": "Bundle", "target": None, "action_qty": int(qty), "markdown_pct": None}
    return {"action": "Markdown", "target": None, "action_qty": int(qty), "markdown_pct": _markdown(days, cfg)}


def analyse(st, on_hand, items, cfg, today, suppliers=None, values=None):
    """Rows of the alert: branch rows, then chain rows. on_hand: {(item, branch): pieces} (POS invoices not yet consolidated already taken off);
    items: {item: {model, size, colour, item_group, season}}; suppliers: {(item, branch): supplier of the oldest pieces};
    values: {(item, branch): (FIFO value, complete)} or None (no cost read at all)."""
    suppliers, rows = suppliers or {}, []
    by_item = {}
    for (item, branch), qty in on_hand.items():
        if qty and qty > 0:
            by_item.setdefault(item, []).append(branch)
    recent = {}
    for (item, branch), s in st.items():
        if s["recent_sold"] > 0:
            recent.setdefault(item, {})[branch] = s["recent_sold"]
    empty = {"last_sale": None, "first_arrival": None, "recent_sold": 0.0, "opening": 0.0, "received": 0.0, "sold": 0.0, "window": None}

    def make(item, branch, qty, s, supplier, value):
        reason, days, available, sth = _flag(s["last_sale"], s["first_arrival"], s["opening"], s["received"], s["sold"], bool(s["window"]), today, cfg)
        if not reason:
            return None
        it = items.get(item) or {}
        r = {"branch": branch, "chain": branch == CHAIN, "item_code": item, "model": it.get("model") or item, "size": it.get("size"),
             "colour": it.get("colour"), "item_group": it.get("item_group"), "season": it.get("season"), "supplier": supplier,
             "qty": qty, "reason": reason, "days_since_last_sale": days, "last_sale": str(s["last_sale"]) if s["last_sale"] else None,
             "first_arrival": str(s["first_arrival"]) if s["first_arrival"] else None, "opening": max(0.0, s["opening"]), "received": s["received"],
             "available": available, "sold": max(0.0, s["sold"]), "sell_through": sth, "target_hidden": False}
        r.update(suggest(item, branch, qty, days, supplier, recent.get(item, {}), cfg))
        if values is not None:
            r["fifo_value"], r["cost_complete"] = (value if value else (None, False))
        return r

    for item in sorted(by_item):
        for branch in sorted(by_item[item]):
            k = (item, branch)
            r = make(item, branch, on_hand[k], st.get(k, dict(empty, window=None)), suppliers.get(k), (values or {}).get(k))
            if r:
                rows.append(r)
    for item in sorted(by_item):
        brs = by_item[item]
        parts = [s for (i, b), s in st.items() if i == item]
        agg = dict(empty, window=next((s["window"] for s in parts if s["window"]), None))
        for s in parts:
            if s["last_sale"] and (agg["last_sale"] is None or s["last_sale"] > agg["last_sale"]):
                agg["last_sale"] = s["last_sale"]
            if s["first_arrival"] and (agg["first_arrival"] is None or s["first_arrival"] < agg["first_arrival"]):
                agg["first_arrival"] = s["first_arrival"]
            for key in ("recent_sold", "opening", "received", "sold"):
                agg[key] += s[key]
        qty = sum(on_hand[(item, b)] for b in brs)
        sup = next((suppliers.get((item, b)) for b in sorted(brs) if suppliers.get((item, b))), None)
        val = None
        if values is not None:
            got = [values.get((item, b)) for b in brs]
            known = [g for g in got if g and g[0] is not None]
            val = (sum(g[0] for g in known), all(g and g[1] for g in got)) if known else None
        r = make(item, CHAIN, qty, agg, sup, val)
        if r:
            rows.append(r)
    return rows


def fifo_value(slots, pending_qty, on_hand):
    """slots: [(qty, price per piece)] of the lots left in one branch, oldest first (the lot ledger replay). The POS invoices not yet consolidated
    took the oldest pieces; the value is that of the on-hand pieces, oldest kept first. complete is False when the ledger and the stock disagree."""
    left = [[float(q), float(p)] for q, p in slots if q and q > 0]
    take = float(pending_qty or 0)
    while take > 0 and left:
        n = min(left[0][0], take)
        left[0][0] -= n
        take -= n
        if left[0][0] <= 0:
            left.pop(0)
    total_left = sum(q for q, _p in left)
    need, value = float(on_hand), 0.0
    for q, p in left:
        n = min(q, need)
        value += n * p
        need -= n
        if need <= 0:
            break
    value = round(value, 2)
    value = int(value) if value == int(value) else value
    return value, abs(total_left - float(on_hand)) < 1e-9


# ---------------------------------------------------------------- the view
def view_rows(rows, v):
    """What one person may see: a chain viewer every row; a branch-scoped person only his branches' rows, never the chain rows, and never the
    other branch a transfer would go to; the FIFO value only when v["cost"]."""
    out = []
    for r in rows:
        if not v.get("chain") and (r["chain"] or r["branch"] not in v.get("branches", set())):
            continue
        x = dict(r)
        if not v.get("cost"):
            for k in COST_KEYS:
                x.pop(k, None)
        if not v.get("chain") and x.get("target"):
            x["target"], x["target_hidden"] = None, True
        out.append(x)
    return out


# ---------------------------------------------------------------- the owner's marks
def week_key(day):
    y, w, _d = _date(day).isocalendar()
    return f"{y}-W{w:02d}"


def mark_states(marks):
    """marks: [{branch, item_code, status, seq, ...}] of one week. The latest per (branch, item)."""
    out = {}
    for m in sorted(marks, key=lambda x: x["seq"]):
        out[(m["branch"], m["item_code"])] = m
    return out


def mark_problem(action, markdown_pct, target, source, branches, in_list, state):
    if action not in ACTION_TYPES:
        return "BAD_PAYLOAD"
    if action == "Markdown":
        try:
            p = float(markdown_pct)
        except (TypeError, ValueError):
            return "BAD_PAYLOAD"
        if not 1 <= p <= 90:
            return "BAD_PAYLOAD"
    if action == "Transfer" and (not target or target == source or target not in branches):
        return "BAD_PAYLOAD"
    if state in CLOSE_OUTCOMES:
        return "DSA_CLOSED"
    if not in_list:
        return "DSA_NOT_IN_LIST"
    return None


def close_problem(outcome, state):
    if outcome not in CLOSE_OUTCOMES:
        return "BAD_PAYLOAD"
    if state in CLOSE_OUTCOMES:
        return "DSA_CLOSED"
    if state != "Marked":
        return "DSA_NO_MARK"
    return None


def owner_message(week):
    """The queued WhatsApp / desk alert: no figure (counts and values are the owner's; the queue table is readable by other roles, D-036)."""
    return (f"PARIS - {LABELS_AR['title']} ({week}): القائمة الأسبوعية جاهزة. افتح شاشة «{LABELS_AR['title']}» لترى الأصناف "
            "والإجراء المقترح لكل صنف.")
