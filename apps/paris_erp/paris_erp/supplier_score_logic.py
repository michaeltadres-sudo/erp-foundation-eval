"""F30 SUPPLIER SCORECARD (owner decision D-086): the pure rules, no Frappe (unit-tested in tests/paris/test_supplier_score_logic.py).

Per supplier and season (the season of the purchase line, F1):
  sell_through   sold / (received - returned to supplier). Pieces are matched to the supplier's lots oldest first (FIFO) by the F2 lot ledger
                 (lot_ledger.py), the same matching as the supplier claim report; a customer return lowers "sold"; internal sales, opening
                 stock of unknown supplier and count surpluses belong to no supplier.
  margin         (revenue - cost) / revenue, revenue = pieces x net sale price, cost = pieces x the lot's purchase price (the agreed price
                 for compensated pieces). COST: shown only to a cost viewer.
  return_rate    returned to supplier / received (purchase returns, any reason).
  defect_rate    defective pieces (F31 damaged goods, reason factory defect / customer return defect) / received; "غير متاح" while F31 is
                 not on the site (then returns to the supplier are the only defect signal, in return_rate).
  on_time        receipt lines posted on or before the PO line's schedule date (+ the owner's grace days) / dated lines.
  price_changes  F13 supplier price change alerts of the season (count, not scored); "غير متاح" while F13 is not on the site.
  balance        the supplier's open GL balance in the company (credit - debit, all seasons). COST.
  claims         the F2 claim amount of the season (sales at or below the lot price). COST.
Every metric carries its numerator and denominator; no denominator gives "no data" (value None), never a fake 0.

Score (0-100) = 100 x sum(w_i x g_i) / sum(w_i) over the metrics that have data and a weight above 0 (the owner's weights, settings):
  g(sell_through) = min(1, value)            g(margin) = clamp(value / margin_target)      g(on_time) = value
  g(return_rate)  = 1 - clamp(value / cap)   g(defect_rate) = 1 - clamp(value / cap)        (clamp to 0..1)
A viewer without the cost permission gets the score WITHOUT the margin (its weight left out, so nothing about the margin can be read back).
No metric with data -> no score. Ranking: score high to low, then supplier, then season (a tie keeps one rank each, in that order, so the
same data always gives the same list); rows without a score come last without a rank."""
from datetime import date, datetime, timedelta

UNKNOWN = "UNKNOWN"
INTERNAL_SUPPLIER = "INTERNAL"
SURPLUS = "COUNT-SURPLUS"
NOT_SUPPLIERS = (UNKNOWN, INTERNAL_SUPPLIER, SURPLUS)
NO_SEASON = "(no season)"

DEFAULTS = {"ssc_w_sell": 35, "ssc_w_margin": 25, "ssc_w_return": 15, "ssc_w_ontime": 15, "ssc_w_defect": 10,
            "ssc_margin_target": 40, "ssc_return_cap": 20, "ssc_grace_days": 0}
NUMERIC_FIELDS = tuple(DEFAULTS)
WEIGHTS = {"sell_through": "ssc_w_sell", "margin": "ssc_w_margin", "return_rate": "ssc_w_return", "on_time": "ssc_w_ontime",
           "defect_rate": "ssc_w_defect"}
SCORED = ("sell_through", "margin", "return_rate", "on_time", "defect_rate")
# the keys a viewer without the cost permission never receives (any depth)
COST_KEYS = ("margin", "revenue", "cost", "balance", "claims")
NOT_AVAILABLE = "غير متاح"
NO_DATA = "لا توجد بيانات"
LABELS_AR = {"title": "تقييم الموردين", "supplier": "المورد", "season": "الموسم", "score": "التقييم", "rank": "الترتيب",
             "sell_through": "نسبة البيع", "margin": "هامش الربح", "return_rate": "نسبة المرتجع للمورد", "defect_rate": "نسبة العيوب",
             "on_time": "الالتزام بموعد التوريد", "price_changes": "تغييرات السعر", "balance": "الرصيد المفتوح", "claims": "المطالبات",
             "received": "المستلم", "sold": "المباع", "returned": "المرتجع", "no_data": NO_DATA, "not_available": NOT_AVAILABLE,
             "without_margin": "التقييم بدون هامش الربح", "with_margin": "التقييم مع هامش الربح", "settings": "إعدادات تقييم الموردين"}


def _num(v, field):
    if v is None or (isinstance(v, str) and not v.strip()):
        return float(DEFAULTS[field])
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{field} is not a number") from None
    if x != x or x in (float("inf"), float("-inf")):
        raise ValueError(f"{field} is not a number")
    return x


def norm_settings(raw):
    """The settings in force: a missing or blank value is the documented default; anything out of range raises ValueError."""
    raw = raw or {}
    c = {f: _num(raw.get(f), f) for f in NUMERIC_FIELDS}
    for f in WEIGHTS.values():
        if not 0 <= c[f] <= 100:
            raise ValueError(f"{f} must be between 0 and 100")
    if sum(c[f] for f in WEIGHTS.values()) <= 0:
        raise ValueError("at least one weight must be above 0")
    for f in ("ssc_margin_target", "ssc_return_cap"):
        if not 0 < c[f] <= 100:
            raise ValueError(f"{f} must be above 0 and at most 100")
    if not 0 <= c["ssc_grace_days"] <= 60 or c["ssc_grace_days"] != int(c["ssc_grace_days"]):
        raise ValueError("ssc_grace_days must be a whole number of days between 0 and 60")
    return c


def fraction(num, den):
    if den is None or den <= 0:
        return {"num": num, "den": den, "value": None, "status": "no_data"}
    return {"num": num, "den": den, "value": round(num / den, 4), "status": "ok"}


def not_available():
    return {"num": None, "den": None, "value": None, "status": "not_available", "label": NOT_AVAILABLE}


def _money(x):
    x = round(float(x), 2)
    return int(x) if x == int(x) else x


# ------------------------------------------------------------------ the data
def aggregate(lots, cons, returned, whs=None):
    """From the F2 lot ledger (Ledger.lots, .cons, .returned_to_supplier): {(supplier, season): received, returned, sold, revenue, cost}.
    whs: only the lots received into these warehouses (the company's)."""
    out = {}

    def acc(lot):
        m = lots.get(lot) if lot else None
        if not m or m.get("supplier") in NOT_SUPPLIERS or not m.get("supplier"):
            return None
        if whs is not None and m.get("wh") not in whs:
            return None
        return out.setdefault((m["supplier"], m.get("season") or NO_SEASON), {"received": 0, "returned": 0, "sold": 0, "revenue": 0.0, "cost": 0.0})

    for lid in sorted(lots):
        a = acc(lid)
        if a is not None:
            a["received"] += lots[lid]["qty"]
            a["returned"] += sum(n for _seq, n in returned.get(lid, []))
    for r in cons:
        if r.get("qty", 0) <= 0 or r.get("internal"):
            continue
        a = acc(r.get("lot"))
        if a is None:
            continue
        a["sold"] += r["qty"]
        a["revenue"] += r["qty"] * (r.get("sale_price") or 0)
        a["cost"] += r["qty"] * (r.get("effective") or 0)
    for a in out.values():
        a["revenue"], a["cost"] = _money(a["revenue"]), _money(a["cost"])
    return out


def _day(v):
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def on_time(lines, grace_days=0):
    """Receipt lines {supplier, season, posting_date, schedule_date}: {(supplier, season): on_time, lines, undated}. A line without a PO
    date is counted as undated (not late, not on time)."""
    out = {}
    for ln in lines:
        k = (ln["supplier"], ln.get("season") or NO_SEASON)
        a = out.setdefault(k, {"on_time": 0, "lines": 0, "undated": 0})
        sched, posted = _day(ln.get("schedule_date")), _day(ln.get("posting_date"))
        if sched is None or posted is None:
            a["undated"] += 1
            continue
        a["lines"] += 1
        if posted <= sched + timedelta(days=int(grace_days or 0)):
            a["on_time"] += 1
    return out


def build_rows(agg, ontime, price_changes=None, defects=None, balances=None, claims=None):
    """One row per (supplier, season) found in the ledger or in the receipt lines. price_changes / defects None = the module (F13 / F31) is
    not on the site: "غير متاح". balances None = not read; a supplier without a GL row has balance None (no data)."""
    rows = []
    for key in sorted(set(agg) | set(ontime)):
        sup, season = key
        a = agg.get(key) or {"received": 0, "returned": 0, "sold": 0, "revenue": 0, "cost": 0}
        o = ontime.get(key) or {"on_time": 0, "lines": 0, "undated": 0}
        net = a["received"] - a["returned"]
        m = {
            "sell_through": fraction(a["sold"], net),
            "margin": fraction(_money(a["revenue"] - a["cost"]), a["revenue"]),
            "return_rate": fraction(a["returned"], a["received"]),
            "on_time": fraction(o["on_time"], o["lines"]),
            "defect_rate": not_available() if defects is None else fraction(defects.get(key, 0), a["received"]),
            "price_changes": not_available() if price_changes is None else {"value": int(price_changes.get(key, 0)), "status": "ok"},
        }
        rows.append({"supplier": sup, "season": season, "received": a["received"], "returned": a["returned"], "sold": a["sold"],
                     "revenue": a["revenue"], "cost": a["cost"], "undated_lines": o["undated"], "metrics": m,
                     "balance": None if not balances or sup not in balances else _money(balances[sup]),
                     "claims": _money((claims or {}).get(key, 0))})
    return rows


def _clamp(x):
    return max(0.0, min(1.0, x))


def goodness(metric, value, c):
    if metric == "sell_through":
        return _clamp(value)
    if metric == "margin":
        return _clamp(value / (c["ssc_margin_target"] / 100.0))
    if metric in ("return_rate", "defect_rate"):
        return _clamp(1 - value / (c["ssc_return_cap"] / 100.0))
    if metric == "on_time":
        return _clamp(value)
    raise ValueError(metric)


def score(row, c, with_cost):
    used, num, den = [], 0.0, 0.0
    for metric in SCORED:
        if metric == "margin" and not with_cost:
            continue
        f = row["metrics"].get(metric) or {}
        w = c[WEIGHTS[metric]]
        if w <= 0 or f.get("status") != "ok" or f.get("value") is None:
            continue
        g = goodness(metric, f["value"], c)
        used.append({"metric": metric, "weight": w, "goodness": round(g, 4)})
        num += w * g
        den += w
    return {"value": round(100 * num / den, 1) if den else None, "used": used, "basis": "with_margin" if with_cost else "without_margin"}


def rank_rows(rows):
    scored = sorted((r for r in rows if r["score"]["value"] is not None), key=lambda r: (-r["score"]["value"], r["supplier"], r["season"]))
    rest = sorted((r for r in rows if r["score"]["value"] is None), key=lambda r: (r["supplier"], r["season"]))
    for i, r in enumerate(scored, 1):
        r["rank"] = i
    for r in rest:
        r["rank"] = None
    return scored + rest


def strip_cost(row):
    """The row for a viewer without the cost permission: no margin, revenue, cost, balance or claims at any depth."""
    out = {k: v for k, v in row.items() if k not in COST_KEYS}
    out["metrics"] = {k: v for k, v in row["metrics"].items() if k not in COST_KEYS}
    return out


def scorecard(agg, ontime, c, with_cost, price_changes=None, defects=None, balances=None, claims=None, season=None, supplier=None):
    rows = build_rows(agg, ontime, price_changes=price_changes, defects=defects, balances=balances, claims=claims)
    if season:
        rows = [r for r in rows if r["season"] == season]
    if supplier:
        rows = [r for r in rows if r["supplier"] == supplier]
    for r in rows:
        r["score"] = score(r, c, with_cost)
    rows = rank_rows(rows)
    return rows if with_cost else [strip_cost(r) for r in rows]
