"""F23 SIZE CURVE PER BRANCH (owner decision D-085): the pure rules, no Frappe (unit-tested in tests/paris/test_size_curve_logic.py).

Size and colour: an ERPNext item VARIANT carries them as Item Variant Attributes (the test data's "TEST Size" / "TEST Color"; in PARIS an
attribute named like "Size", "مقاس", "Color", "Colour", "لون"). The owner sets the words that mark the size / colour attribute (settings).
One item code = one model in one size and one colour.

For each category (Item Group) and season (Item.paris_season) the curve gives, per branch and per size (or colour, or size / colour), over a period:

  opening        stock at the start of the period (every movement before it)
  received       purchases and stock receipts in the period (a purchase return lowers it)
  transfer_in    stock received from another branch;  transfer_out: stock sent to another branch
  available      opening + received + transfer_in - transfer_out ("what the branch had to sell")
  sales / returned / sold     units sold, units returned by customers, sold = sales - returned (never below 0)
  closing        stock at the end of the period
  share_sold     this size's part of the category's sales in that branch;  share_available: its part of what the branch had
  sell_through   sold / available
  stockout_date  the first day in the period its stock ended at 0 after having had stock; days_out: days ending with 0 stock
  others_sold_while_out   units of the OTHER sizes of the category sold in that branch on days this size started at 0: sales went on
  flag           "early_out" (ran out early: others_sold_while_out > 0), "leftover" (stock left and sell_through below the owner's ratio
                 times the category's sell_through), else ""
  lost_estimate  sold per day in stock x days out (sales the stock-out probably cost); demand = sold + lost_estimate; demand_share

The balance is the running sum of the movements; a Stock Reconciliation SETS it (its qty_after_transaction). Movements after the period's
end are ignored. No price, cost, value or margin is read or computed anywhere here (D-095 (2)).

The split of a new receipt (Purchase Receipt) by branch: each line's quantity is shared among the branches in proportion to their demand for
that category / season / size (falling back to the same size in any season, the category in this season, the category in any season, then an
equal split), in whole pieces (largest remainder), never more than received, never to an excluded branch, a branch gets 0 or at least the
minimum per branch (if the whole quantity is below the minimum it all goes to the branch with the most demand); ties are broken by the bigger
demand, then by the branch name, so the same data always gives the same split. The plan is a proposal: the owner approves it as ordinary D-075
DRAFT transfers (one per pair source -> branch), made by D-075's own function when that exists on the site."""
import hashlib
import json
import math
from datetime import date, timedelta
from fractions import Fraction

NO_SIZE = "(no size)"
NO_COLOUR = "(no colour)"
CHAIN = "(all branches)"
DIMS = ("size", "colour", "size_colour")
MONEY_WORDS = ("rate", "cost", "amount", "price", "margin", "valuation", "value")
SALE_VOUCHERS = ("Sales Invoice", "POS Invoice", "Delivery Note")
RECEIPT_VOUCHERS = ("Purchase Receipt", "Purchase Invoice")
TRANSFER_PURPOSES = ("Material Transfer", "Send to Warehouse", "Receive at Warehouse", "Material Transfer for Manufacture")
RECEIPT_PURPOSES = ("Material Receipt",)
SIZE_ORDER = ("XXS", "XS", "S", "M", "L", "XL", "XXL", "2XL", "XXXL", "3XL", "4XL", "5XL", "6XL")
FLAG_AR = {"early_out": "نفد مبكرا", "leftover": "زيادة", "": ""}
# the Arabic labels of the owner's phone screen (column / button names)
LABELS_AR = {"title": "منحنى المقاسات لكل فرع", "branch": "الفرع", "group": "الفئة", "season": "الموسم", "key": "المقاس", "colour": "اللون",
             "available": "المتاح", "received": "المستلم", "sold": "المباع", "share_sold": "نسبة المبيعات", "share_available": "نسبة المتاح",
             "sell_through": "نسبة البيع", "stockout_date": "تاريخ النفاد", "closing": "الباقي", "early_out": "نفد مبكرا", "leftover": "زيادة",
             "split": "توزيع الفاتورة على الفروع", "approve": "موافقة", "kept": "يبقى في المخزن"}
BASIS = ("size", "size_any_season", "category", "category_any_season", "equal")
APPROVAL_PROBLEMS = ("NOT_AVAILABLE", "SZC_DONE", "SZC_STALE", "SZC_EMPTY", "SZC_STOCK")

# the owner's settings (PARIS Settings, permission level 1) and their defaults; a missing / blank row is the default
DEFAULTS = {"szc_weeks": 12, "szc_min_per_branch": 2, "szc_leftover_ratio": 0.5}
TEXT_DEFAULTS = {"szc_size_attributes": "Size\nمقاس", "szc_colour_attributes": "Color\nColour\nلون", "szc_excluded_branches": ""}
NUMERIC_FIELDS = tuple(DEFAULTS)
TEXT_FIELDS = tuple(TEXT_DEFAULTS)
MAX_WEEKS = 52


# ---------------------------------------------------------------- settings
def _num(v, name):
    if isinstance(v, bool):
        v = int(v)
    if isinstance(v, str):
        v = v.strip()
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} is not a number")
    if math.isnan(x) or math.isinf(x):
        raise ValueError(f"{name} is not a number")
    return x


def keywords(text):
    return [w.strip().casefold() for w in str(text or "").splitlines() if w.strip()]


def lines_of(text):
    return sorted({w.strip() for w in str(text or "").replace(",", "\n").splitlines() if w.strip()})


def norm_settings(raw):
    """raw: {field: stored value or None}. The settings in force; ValueError for a value out of range (the owner's screen refuses it, and a
    damaged row never runs with nonsense)."""
    raw = raw or {}
    out = {}
    for f, dflt in DEFAULTS.items():
        v = raw.get(f)
        out[f] = dflt if v in (None, "") else _num(v, f)
    for f, lo, hi in (("szc_weeks", 1, MAX_WEEKS), ("szc_min_per_branch", 1, 100000)):
        if out[f] != int(out[f]) or not lo <= out[f] <= hi:
            raise ValueError(f"{f} must be a whole number from {lo} to {hi}")
        out[f] = int(out[f])
    if not 0 < out["szc_leftover_ratio"] <= 1:
        raise ValueError("szc_leftover_ratio must be more than 0 and at most 1")
    for f in ("szc_size_attributes", "szc_colour_attributes"):
        out[f] = keywords(raw.get(f)) or keywords(TEXT_DEFAULTS[f])
    out["szc_excluded_branches"] = lines_of(raw.get("szc_excluded_branches"))
    return out


# ---------------------------------------------------------------- size and colour
def size_colour(attrs, size_keys, colour_keys):
    """attrs: [(attribute name, value)] of one variant. The first attribute whose name contains a size word is the size, the first other one
    whose name contains a colour word the colour."""
    size = colour = None
    for name, value in attrs or []:
        n = str(name or "").casefold()
        if size is None and any(k in n for k in size_keys):
            size = str(value)
        elif colour is None and any(k in n for k in colour_keys):
            colour = str(value)
    return (size if size not in (None, "") else NO_SIZE), (colour if colour not in (None, "") else NO_COLOUR)


def size_rank(size, order=None):
    """Sort key of a size: the attribute's own value order when given, else letter sizes, then numbers, then the rest by name; no size last."""
    s = str(size)
    if s == NO_SIZE:
        return (9, 0, "")
    if order and s in order:
        return (0, order[s], s)
    if s.upper() in SIZE_ORDER:
        return (1, SIZE_ORDER.index(s.upper()), s)
    try:
        return (2, float(s), s)
    except ValueError:
        return (3, 0, s.casefold())


def key_of(item, dim):
    if dim == "size":
        return item.get("size") or NO_SIZE
    if dim == "colour":
        return item.get("colour") or NO_COLOUR
    return f"{item.get('size') or NO_SIZE} / {item.get('colour') or NO_COLOUR}"


def _key_rank(key, dim, order):
    if dim == "colour":
        return (0, 0, str(key).casefold())
    if dim == "size_colour":
        s, _, c = str(key).partition(" / ")
        return size_rank(s, order) + (c.casefold(),)
    return size_rank(key, order)


# ---------------------------------------------------------------- movements
def classify(voucher_type, purpose, qty):
    if voucher_type in SALE_VOUCHERS:
        return "return" if qty > 0 else "sale"
    if voucher_type in RECEIPT_VOUCHERS:
        return "receipt"
    if voucher_type == "Stock Entry":
        if purpose in TRANSFER_PURPOSES:
            return "transfer_in" if qty > 0 else "transfer_out"
        if purpose in RECEIPT_PURPOSES:
            return "receipt"
    return "adjust"


def as_date(v):
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def _r(x, n=6):
    return round(float(x), n)


def curve(rows, items, start, end, dim="size", leftover_ratio=0.5, chain=False, size_order=None):
    """rows: stock movements {item_code, branch, date, seq, actual_qty, voucher_type, purpose, qty_after}; items: {item_code: {group, season,
    size, colour, model}}. Returns the curve rows (see the module text), sorted by branch, category, season, size. chain=True: the branches
    are added up into one CHAIN row set (a transfer between branches then is neither received nor sent: both legs show and cancel out)."""
    if dim not in DIMS:
        raise ValueError(f"unknown dimension {dim}")
    start, end = as_date(start), as_date(end)
    evs = []
    for r in rows or []:
        it = items.get(r.get("item_code"))
        if not it:
            continue
        dt = as_date(r["date"])
        if dt > end:
            continue
        q = float(r.get("actual_qty") or 0)
        evs.append((dt, r.get("seq") or 0, str(r["item_code"]), str(r["branch"]), q, r.get("voucher_type"), r.get("purpose"), r.get("qty_after")))
    evs.sort(key=lambda e: (e[0], e[1], e[2], e[3], e[4]))
    gkey = {}          # (item, real branch) -> (shown branch, group, season, key)
    for e in evs:
        it = items[e[2]]
        gkey[(e[2], e[3])] = (CHAIN if chain else e[3], str(it.get("group") or ""), str(it.get("season") or ""), key_of(it, dim))
    keys = sorted(set(gkey.values()))
    if not keys:
        return []
    st = {k: {"opening": 0.0, "received": 0.0, "transfer_in": 0.0, "transfer_out": 0.0, "sales": 0.0, "returned": 0.0, "adjust": 0.0,
              "bal": 0.0, "ever": False, "pos": False, "stockout_date": None, "days_out": 0, "days_in": 0, "while_out": 0.0} for k in keys}
    item_bal = {}

    def accrue(n):
        if n <= 0:
            return
        for s in st.values():
            if s["pos"]:
                s["days_in"] += n
            elif s["ever"]:
                s["days_out"] += n

    by_day = {}
    for e in evs:
        by_day.setdefault(e[0], []).append(e)
    cursor = start
    started = False
    for dt in sorted(by_day):
        if dt >= start and not started:
            for s in st.values():
                s["opening"] = s["bal"]
            started = True
        if dt >= start:
            accrue((dt - cursor).days)
            sold_today = {}
            for e in by_day[dt]:
                if classify(e[5], e[6], e[4]) == "sale":
                    k = gkey[(e[2], e[3])]
                    sold_today[k] = sold_today.get(k, 0.0) - e[4]
            for k, s in st.items():
                if not s["pos"] and s["ever"]:
                    s["while_out"] += sum(v for k2, v in sold_today.items() if k2 != k and k2[:3] == k[:3])
        for e in by_day[dt]:
            k = gkey[(e[2], e[3])]
            s = st[k]
            ib = item_bal.get((e[2], e[3]), 0.0)
            kind = classify(e[5], e[6], e[4])
            if e[5] == "Stock Reconciliation" and e[7] is not None:
                change = float(e[7]) - ib
            else:
                change = e[4]
            item_bal[(e[2], e[3])] = ib + change
            s["bal"] += change
            if dt < start:
                continue
            if kind == "sale":
                s["sales"] -= e[4]
            elif kind == "return":
                s["returned"] += e[4]
            elif kind == "receipt":
                s["received"] += e[4]
            elif kind == "transfer_in":
                s["transfer_in"] += e[4]
            elif kind == "transfer_out":
                s["transfer_out"] -= e[4]
            else:
                s["adjust"] += change
        for s in st.values():
            now_pos = s["bal"] > 1e-9
            if dt >= start:
                if s["pos"] and not now_pos and s["stockout_date"] is None:
                    s["stockout_date"] = dt
                if now_pos:
                    s["days_in"] += 1
                elif s["ever"] or now_pos:
                    s["days_out"] += 1
            s["pos"] = now_pos
            s["ever"] = s["ever"] or now_pos
        if dt >= start:
            cursor = dt + timedelta(days=1)
    if not started:
        for s in st.values():
            s["opening"] = s["bal"]
    if cursor <= end:
        accrue((end - cursor).days + 1)
    out = []
    for k in keys:
        s = st[k]
        sold = max(0.0, s["sales"] - s["returned"])
        available = s["opening"] + s["received"] + s["transfer_in"] - s["transfer_out"]
        days_in = s["days_in"] or (1 if sold > 0 else 0)
        lost = sold / days_in * s["days_out"] if days_in and sold > 0 else 0.0
        out.append({"branch": k[0], "group": k[1], "season": k[2], "key": k[3], "opening": _r(s["opening"]), "received": _r(s["received"]),
                    "transfer_in": _r(s["transfer_in"]), "transfer_out": _r(s["transfer_out"]), "available": _r(available), "sales": _r(s["sales"]),
                    "returned": _r(s["returned"]), "sold": _r(sold), "adjust": _r(s["adjust"]), "closing": _r(s["bal"]),
                    "stockout_date": s["stockout_date"].isoformat() if isinstance(s["stockout_date"], date) else None,
                    "days_out": s["days_out"], "days_in_stock": s["days_in"], "others_sold_while_out": _r(s["while_out"]),
                    "lost_estimate": _r(lost, 2), "demand": _r(sold + lost, 2)})
    groups = {}
    for r in out:
        groups.setdefault((r["branch"], r["group"], r["season"]), []).append(r)
    for g in groups.values():
        tot_sold = sum(r["sold"] for r in g)
        tot_av = sum(max(0.0, r["available"]) for r in g)
        tot_dem = sum(r["demand"] for r in g)
        g_through = tot_sold / tot_av if tot_av > 0 else 0.0
        for r in g:
            r["share_sold"] = _r(r["sold"] / tot_sold) if tot_sold > 0 else 0.0
            r["share_available"] = _r(max(0.0, r["available"]) / tot_av) if tot_av > 0 else 0.0
            r["demand_share"] = _r(r["demand"] / tot_dem) if tot_dem > 0 else 0.0
            r["sell_through"] = _r(r["sold"] / r["available"]) if r["available"] > 0 else 0.0
            flag = ""
            if r["others_sold_while_out"] > 0:
                flag = "early_out"
            elif r["closing"] > 0 and g_through > 0 and r["available"] > 0 and r["sold"] / r["available"] < leftover_ratio * g_through:
                flag = "leftover"
            r["flag"], r["flag_ar"] = flag, FLAG_AR[flag]
    out.sort(key=lambda r: (r["branch"] == CHAIN, r["branch"], r["group"], r["season"], _key_rank(r["key"], dim, size_order)))
    return out


def view_rows(rows, viewer):
    """The rows this person may see: chain viewers every row; a branch-scoped person only the rows of his branches (never the chain rows)."""
    if viewer.get("chain"):
        return list(rows)
    mine = set(viewer.get("branches") or ())
    return [r for r in rows if r["branch"] in mine and r["branch"] != CHAIN]


def demand_shares(rows, level="size"):
    """For a purchase suggestion (F22): {(group, season, key): share of the category's demand} over the given curve rows (branches added up).
    level "size" keeps the season; "size_any_season" adds the seasons up ({(group, key): share})."""
    dem = {}
    for r in rows:
        if r["branch"] == CHAIN:
            continue
        k = (r["group"], r["season"], r["key"]) if level == "size" else (r["group"], r["key"])
        dem[k] = dem.get(k, 0.0) + float(r["demand"])
    tot = {}
    for k, v in dem.items():
        tot[k[:-1]] = tot.get(k[:-1], 0.0) + v
    return {k: (_r(v / tot[k[:-1]]) if tot[k[:-1]] > 0 else 0.0) for k, v in sorted(dem.items())}


# ---------------------------------------------------------------- the split of a new receipt
def weights_for(line, rows, branches):
    """{branch: demand} for one receipt line {group, season, size}, and the basis used (BASIS)."""
    g, s, z = line.get("group") or "", line.get("season") or "", line.get("size") or NO_SIZE
    tests = (("size", lambda r: r["group"] == g and r["season"] == s and r["key"] == z),
             ("size_any_season", lambda r: r["group"] == g and r["key"] == z),
             ("category", lambda r: r["group"] == g and r["season"] == s),
             ("category_any_season", lambda r: r["group"] == g))
    brs = set(branches)
    for basis, fits in tests:
        w = {}
        for r in rows:
            if r["branch"] in brs and fits(r):
                w[r["branch"]] = w.get(r["branch"], 0.0) + float(r["demand"])
        if sum(w.values()) > 0:
            return {b: _r(v) for b, v in w.items()}, basis
    return {b: 1 for b in sorted(brs)}, "equal"


def _hamilton(q, w):
    ws = {b: Fraction(str(round(float(v), 6))) for b, v in w.items()}
    tot = sum(ws.values())
    quota = {b: q * v / tot for b, v in ws.items()}
    alloc = {b: int(math.floor(x)) for b, x in quota.items()}
    rest = q - sum(alloc.values())
    order = sorted(ws, key=lambda b: (-(quota[b] - alloc[b]), -ws[b], b))
    for b in order[:rest]:
        alloc[b] += 1
    return alloc


def split_line(qty, weights, min_per_branch=1):
    """Whole pieces of `qty` shared by `weights` ({branch: demand}); never more than qty; a branch gets 0 or >= min_per_branch."""
    if float(qty) < 0:
        raise ValueError("quantity below 0")
    q = int(math.floor(float(qty) + 1e-9))
    if q <= 0 or not weights:
        return {}
    w = {b: float(v) for b, v in weights.items() if float(v) > 0}
    if not w:
        w = {b: 1.0 for b in weights}
    mn = max(1, int(min_per_branch or 1))
    if q < mn:
        top = sorted(w, key=lambda b: (-w[b], b))[0]
        return {top: q}
    active = dict(w)
    while True:
        alloc = _hamilton(q, active)
        low = [b for b, a in alloc.items() if 0 < a < mn]
        if not low or len(active) == 1:
            return {b: a for b, a in sorted(alloc.items()) if a > 0}
        lowest = min(active[b] for b in low)
        drop = sorted(b for b in low if active[b] == lowest)[-1]
        del active[drop]


def plan_split(receipt, lines, rows, branches, excluded=(), min_per_branch=1):
    """lines: [{item_code, qty (stock units), warehouse (the receiving one), group, season, size}]. Returns the plan: each line's allocation
    and the transfers it needs (from the line's warehouse to each other branch; a branch's share of a receipt into itself stays)."""
    brs = sorted(set(branches) - set(excluded or ()))
    out_lines, moves = [], {}
    for ln in sorted(lines, key=lambda x: (str(x["item_code"]), str(x.get("warehouse") or ""))):
        w, basis = weights_for(ln, rows, brs) if brs else ({}, "equal")
        alloc = split_line(ln["qty"], w, min_per_branch) if brs else {}
        q = float(ln["qty"])
        out_lines.append({"item_code": ln["item_code"], "warehouse": ln.get("warehouse"), "qty": _r(q), "size": ln.get("size") or NO_SIZE,
                          "group": ln.get("group") or "", "season": ln.get("season") or "", "basis": basis, "alloc": alloc,
                          "kept": _r(q - sum(alloc.values()))})
        for b, n in alloc.items():
            if b != ln.get("warehouse"):
                m = moves.setdefault((ln.get("warehouse"), b), {})
                m[ln["item_code"]] = m.get(ln["item_code"], 0) + n
    transfers = [{"from": s, "to": t, "items": [{"item_code": i, "qty": n} for i, n in sorted(items.items())]}
                 for (s, t), items in sorted(moves.items(), key=lambda x: (str(x[0][0]), str(x[0][1])))]
    return {"receipt": receipt, "branches": brs, "excluded": sorted(set(excluded or ())), "min_per_branch": int(min_per_branch or 1),
            "lines": out_lines, "transfers": transfers}


def plan_hash(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":")).encode()).hexdigest()


def approval_problem(plan, client_hash, done, source_free, maker_available):
    """Why a split cannot be approved now (APPROVAL_PROBLEMS), or None. source_free: {(source, item) or item: free stock}."""
    if not maker_available:
        return "NOT_AVAILABLE"
    if done:
        return "SZC_DONE"
    if str(client_hash or "") != plan_hash(plan):
        return "SZC_STALE"
    if not plan.get("transfers"):
        return "SZC_EMPTY"
    need = {}
    for t in plan["transfers"]:
        for it in t["items"]:
            k = (t["from"], it["item_code"])
            need[k] = need.get(k, 0) + it["qty"]
    for (src, item), n in sorted(need.items(), key=lambda x: (str(x[0][0]), str(x[0][1]))):
        free = source_free.get((src, item), source_free.get(item, 0))
        if n > float(free or 0) + 1e-9:
            return "SZC_STOCK"
    return None


def run_approval(plan, make_draft, remarks=None):
    """One D-075 DRAFT transfer per (source, branch) of the plan, made by make_draft(source, target, items, remarks=...). Nothing moves here."""
    made = []
    for t in plan["transfers"]:
        se = make_draft(t["from"], t["to"], [dict(i) for i in t["items"]], remarks=remarks)
        made.append({"stock_entry": se, "from": t["from"], "to": t["to"], "items": t["items"]})
    return made
