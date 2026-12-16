"""F22 AUTOMATIC PURCHASE ORDER SUGGESTIONS (owner decision D-085; "when needed", Michael 11 Dec): the rules, pure Python (no Frappe), tested by
tests/paris/test_auto_po_logic.py. auto_po.py reads the site and calls these. Nothing here writes anything, sends anything or changes a price.

One line per stock item (variant: model / size / colour), chain-wide:
  sold        net pieces sold in the last `apo_velocity_weeks` weeks (default 4) in every warehouse: sales invoices, delivery notes, consolidated
              POS, minus customer returns, plus the submitted POS invoices not yet consolidated (ERPNext writes their stock ledger only at the
              POS closing). velocity = sold / weeks (pieces a week).
  lead_days   the owner's lead time for this supplier (`apo_supplier_lead_days`, "Supplier | days" per line), else the item's own lead time, else
              `apo_default_lead_days` (default 7).
  horizon     lead_days + `apo_cover_weeks` x 7 (default 1 week: Michael orders to cover one week of sales), never past the item's season end.
  target      velocity / 7 x horizon (whole pieces, rounded up); at least the item's min, at most its max. min = the sum of the item's reorder
              levels (Item Reorder rows), max = min + the sum of their reorder quantities (none when no reorder quantity).
  available   stock on hand in every warehouse (less the pieces of POS invoices not yet consolidated) + stock in transit (Transit warehouses) +
              open purchase orders (submitted, not closed, not yet received).
  suggested   target - available, whole pieces, never below 0.
Not suggested (reason): SEASON_ENDED (the item's season is over), SEASON_ENDS_BEFORE_ARRIVAL (it ends before the goods could arrive), DEAD (stock on
hand, nothing sold in the window and no sale for `apo_dead_days` days, default 60, or listed by the F19 dead stock alert when that is on the site).
Reorder point = max(min, velocity / 7 x lead_days): a line is "at the reorder point" when it needs ordering and what is available is at or
below that point. The DAILY check ("when needed") drafts only those lines; the WEEKLY run (the owner's day, default Wednesday) drafts every line
with a suggestion. Lines without a supplier are listed, never drafted. Drafts are ERPNext Purchase Orders left as DRAFTS for the owner."""
import datetime as _dt
import math

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")      # python weekday() order
WEEKDAYS_AR = {"Saturday": "السبت", "Sunday": "الأحد", "Monday": "الاثنين", "Tuesday": "الثلاثاء", "Wednesday": "الأربعاء", "Thursday": "الخميس",
               "Friday": "الجمعة"}
DEFAULT_WEEKDAY = "Wednesday"
DEFAULTS = {"apo_velocity_weeks": 4, "apo_cover_weeks": 1, "apo_default_lead_days": 7, "apo_dead_days": 60, "apo_daily_check": 1}
NUMERIC_FIELDS = tuple(DEFAULTS)
TEXT_FIELDS = ("apo_weekday", "apo_supplier_lead_days", "apo_receive_warehouse")
RANGES = {"apo_velocity_weeks": (1, 26), "apo_cover_weeks": (1, 12), "apo_default_lead_days": (0, 120), "apo_dead_days": (14, 365),
          "apo_daily_check": (0, 1)}
LEAD_RANGE = (0, 120)
SALES = ("Sales Invoice", "POS Invoice", "Delivery Note")
COST_KEYS = ("rate", "amount")
KINDS = ("weekly", "daily", "manual")
REASONS = ("ORDER", "ENOUGH", "DEAD", "SEASON_ENDED", "SEASON_ENDS_BEFORE_ARRIVAL")
KIND_AR = {"weekly": "الأسبوعي", "daily": "اليومي عند الحاجة", "manual": "يدوي"}
LABELS_AR = {"title": "اقتراحات أوامر الشراء", "ORDER": "يُطلب", "ENOUGH": "الرصيد يكفي", "DEAD": "بضاعة راكدة (لا تُطلب)",
             "SEASON_ENDED": "الموسم انتهى", "SEASON_ENDS_BEFORE_ARRIVAL": "الموسم ينتهي قبل وصول البضاعة", "suggested": "الكمية المقترحة",
             "sold": "المبيعات", "velocity": "متوسط البيع الأسبوعي", "on_hand": "الرصيد", "in_transit": "في الطريق", "on_order": "أوامر شراء مفتوحة",
             "min_qty": "الحد الأدنى", "max_qty": "الحد الأقصى", "lead_days": "مدة التوريد (يوم)", "at_reorder_point": "وصل لحد الطلب",
             "no_supplier": "بدون مورد", "supplier": "المورد", "drafts": "مسودات أوامر الشراء", "need": "احتياج الفرع", "branch": "الفرع"}
COST_LABELS_AR = {"rate": "السعر", "amount": "القيمة"}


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
        if ln:
            out.append(ln)
    return out


def parse_lead_lines(text):
    """'Supplier | days' per line -> {supplier: days}. ValueError on a damaged line, a duplicate or days out of range."""
    out = {}
    for ln in lines_of(text):
        if "|" not in ln:
            raise ValueError(f"'{ln}': write 'supplier | days'")
        name, days = (p.strip() for p in ln.rsplit("|", 1))
        if not name:
            raise ValueError(f"'{ln}': the supplier is missing")
        x = _num(days, "lead days")
        if x != int(x) or not LEAD_RANGE[0] <= x <= LEAD_RANGE[1]:
            raise ValueError(f"'{ln}': days must be a whole number from {LEAD_RANGE[0]} to {LEAD_RANGE[1]}")
        if name in out:
            raise ValueError(f"'{name}' is listed twice")
        out[name] = int(x)
    return out


def norm_settings(raw):
    """raw: {field: stored value or None}. The settings in force (a blank or missing value is the default, never 0); ValueError when out of range."""
    raw = raw or {}
    out = {}
    for f, dflt in DEFAULTS.items():
        v = raw.get(f)
        x = dflt if v in (None, "") else _num(v, f)
        lo, hi = RANGES[f]
        if x != int(x) or not lo <= x <= hi:
            raise ValueError(f"{f} must be a whole number from {lo} to {hi}")
        out[f] = int(x)
    day = str(raw.get("apo_weekday") or "").strip() or DEFAULT_WEEKDAY
    if day not in WEEKDAYS:
        raise ValueError(f"apo_weekday must be one of {', '.join(WEEKDAYS)}")
    out["apo_weekday"] = day
    out["apo_supplier_lead_days"] = parse_lead_lines(raw.get("apo_supplier_lead_days"))
    out["apo_receive_warehouse"] = str(raw.get("apo_receive_warehouse") or "").strip() or None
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
        if size is None and any(k in n for k in ("size", "مقاس")):
            size = str(value)
        elif colour is None and any(k in n for k in ("color", "colour", "لون")):
            colour = str(value)
    return size, colour


def _date(v):
    if v is None:
        return None
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    return _dt.date.fromisoformat(str(v)[:10])


def _ceil(x):
    return int(math.ceil(x - 1e-9)) if x > 0 else 0


def _n(x):
    x = float(x or 0)
    return int(x) if x == int(x) else round(x, 3)


# ---------------------------------------------------------------- sales
def sales(movements, pending, today, weeks):
    """movements: stock ledger rows (item_code, branch, date, actual_qty, voucher_type); pending: POS invoice lines not yet consolidated
    (item_code, branch, date, qty; a negative line is a return and is not counted). Returns {"by_branch": {(item, branch): net sold in the
    window, >= 0}, "chain": {item: net sold}, "last_sale": {item: date of the last sale, any time in the rows given}}."""
    since = today - _dt.timedelta(days=7 * int(weeks))
    by, last = {}, {}
    rows = [(m["item_code"], m["branch"], _date(m["date"]), -float(m.get("actual_qty") or 0)) for m in movements
            if m.get("voucher_type") in SALES] + [(p["item_code"], p["branch"], _date(p["date"]), float(p.get("qty") or 0)) for p in pending
                                                  if float(p.get("qty") or 0) > 0]
    for item, branch, day, q in rows:
        if q > 0 and (last.get(item) is None or day > last[item]):
            last[item] = day
        if day > since and day <= today:
            by[(item, branch)] = by.get((item, branch), 0.0) + q
    by = {k: max(0.0, v) for k, v in by.items()}
    chain = {}
    for (item, _b), v in by.items():
        chain[item] = chain.get(item, 0.0) + v
    return {"by_branch": by, "chain": chain, "last_sale": last}


# ---------------------------------------------------------------- the suggestion
def suggest(f, cfg, today, dead_items=frozenset()):
    """One line from the item's facts (see the module doc); returns a new dict."""
    weeks = cfg["apo_velocity_weeks"]
    sold = max(0.0, float(f.get("sold") or 0))
    velocity = sold / weeks
    sup = f.get("supplier")
    leads = cfg.get("apo_supplier_lead_days") or {}
    if sup and sup in leads:
        lead = leads[sup]
    elif int(f.get("item_lead_days") or 0) > 0:
        lead = int(f["item_lead_days"])
    else:
        lead = cfg["apo_default_lead_days"]
    on_hand, transit, on_order = (max(0.0, float(f.get(k) or 0)) for k in ("on_hand", "in_transit", "on_order"))
    available = on_hand + transit + on_order
    mn = max(0.0, float(f.get("min_qty") or 0))
    mx = f.get("max_qty")
    mx = float(mx) if mx not in (None, "") and float(mx) > 0 else None
    horizon = lead + 7 * cfg["apo_cover_weeks"]
    end = _date(f.get("season_end"))
    last = _date(f.get("last_sale"))
    reason = None
    if end and end < today:
        reason = "SEASON_ENDED"
    elif end and end < today + _dt.timedelta(days=lead):
        reason = "SEASON_ENDS_BEFORE_ARRIVAL"
    elif f.get("item_code") in dead_items or (on_hand > 0 and sold <= 0 and (last is None or (today - last).days >= cfg["apo_dead_days"])):
        reason = "DEAD"
    if end and not reason:
        horizon = min(horizon, (end - today).days)
    target = _ceil(velocity / 7 * horizon)
    if mn:
        target = max(target, _ceil(mn))
    if mx is not None:
        target = min(target, int(math.floor(mx + 1e-9)))
    suggested = 0 if reason else max(0, _ceil(target - available))
    point = max(_ceil(mn), _ceil(velocity / 7 * lead))
    rate = float(f.get("rate") or 0)
    out = {k: f.get(k) for k in ("item_code", "model", "item_name", "size", "colour", "supplier", "season")}
    out.update({"weeks": weeks, "sold": _n(sold), "velocity": _n(round(velocity, 3)), "on_hand": _n(on_hand), "in_transit": _n(transit),
                "on_order": _n(on_order), "available": _n(available), "min_qty": _n(mn), "max_qty": _n(mx) if mx is not None else None,
                "lead_days": lead, "horizon_days": horizon, "target": target, "suggested": suggested, "reorder_point": point,
                "at_reorder_point": bool(suggested > 0 and available <= point), "reason": reason or ("ORDER" if suggested > 0 else "ENOUGH"),
                "no_supplier": not sup, "rate": _n(rate), "amount": _n(round(rate * suggested, 2))})
    return out


# ---------------------------------------------------------------- runs and drafts
def run_kind(today, cfg):
    """The automatic run of this day: "weekly" on the owner's day, else "daily" when the daily check is on, else None."""
    if WEEKDAYS[today.weekday()] == cfg["apo_weekday"]:
        return "weekly"
    return "daily" if cfg["apo_daily_check"] else None


def _key(x):
    return (str(x.get("model") or ""), str(x.get("size") or ""), str(x.get("colour") or ""), str(x.get("item_code") or ""))


def draft_plan(lines, kind):
    """{supplier: [lines to draft]}: every line with a suggestion (weekly, manual), only those at the reorder point (daily); no supplier, no draft."""
    if kind not in KINDS:
        raise ValueError("unknown run")
    out = {}
    for x in lines:
        if x["suggested"] <= 0 or not x.get("supplier") or (kind == "daily" and not x["at_reorder_point"]):
            continue
        out.setdefault(x["supplier"], []).append(x)
    return {s: sorted(v, key=_key) for s, v in sorted(out.items())}


def view_lines(lines, cost):
    return [dict(x) if cost else {k: v for k, v in x.items() if k not in COST_KEYS} for x in lines]


def branch_rows(rows, cfg):
    """A branch-scoped person's view: his branch's own sales and stock and what his branch needs for the cover weeks; never a chain figure,
    supplier, open order or cost. rows: {item_code, model, size, colour, branch, sold, on_hand}."""
    weeks, cover = cfg["apo_velocity_weeks"], cfg["apo_cover_weeks"]
    out = []
    for r in rows:
        sold = max(0.0, float(r.get("sold") or 0))
        vel = sold / weeks
        need = max(0, _ceil(vel * cover - float(r.get("on_hand") or 0)))
        if sold <= 0 and need <= 0:
            continue
        out.append({"item_code": r["item_code"], "model": r.get("model"), "size": r.get("size"), "colour": r.get("colour"), "branch": r["branch"],
                    "sold": _n(sold), "velocity": _n(round(vel, 3)), "on_hand": _n(r.get("on_hand")), "need": need})
    return sorted(out, key=lambda x: (x["branch"],) + _key(x))


# ---------------------------------------------------------------- the Excel (Michael's weekly order, Arabic, right to left)
HEADER = ("الموديل", "الصنف", "اسم الصنف", "المقاس", "اللون", "المبيعات", "متوسط البيع الأسبوعي", "الرصيد", "في الطريق", "أوامر شراء مفتوحة",
          "الحد الأدنى", "الكمية المقترحة")
COST_HEADER = ("السعر", "القيمة")


def excel_table(supplier, lines, cost, day, cfg, source=None):
    """(title rows, header, rows, total row) of one supplier's order. Quantities only, unless the reader may see cost."""
    header = list(HEADER) + (list(COST_HEADER) if cost else [])
    title = [f"أمر شراء — المورد: {supplier}", f"التاريخ: {day}", "مسودة للمراجعة — لا تُرسل للمورد إلا بعد موافقة المالك",
             f"المبيعات عن آخر {cfg['apo_velocity_weeks']} أسابيع" + (f" — {source}" if source else "")]
    rows, qty, amount = [], 0, 0.0
    for x in sorted(lines, key=_key):
        row = [x.get("model"), x.get("item_code"), x.get("item_name"), x.get("size"), x.get("colour"), x.get("sold"), x.get("velocity"),
               x.get("on_hand"), x.get("in_transit"), x.get("on_order"), x.get("min_qty"), x.get("suggested")]
        if cost:
            row += [x.get("rate"), x.get("amount")]
            amount += float(x.get("amount") or 0)
        qty += int(x.get("suggested") or 0)
        rows.append(row)
    total = ["الإجمالي"] + [None] * (len(HEADER) - 2) + [qty] + ([None, _n(round(amount, 2))] if cost else [])
    return title, header, rows, total


def owner_message(kind, day):
    """The owner's alert: no figure (the WhatsApp queue table is readable by other roles, D-036)."""
    return (f"PARIS - اقتراحات أوامر الشراء ({KIND_AR.get(kind, kind)}) {day}: مسودات أوامر شراء جاهزة لمراجعتك وموافقتك. "
            "لم يُرسل شيء للموردين.")


def mark_problem(is_new, sanctioned, mark, db_mark, amended_mark):
    """The PARIS draft mark on a Purchase Order (it makes approval the owner's): set only by the server when it drafts; kept by an amendment of a
    marked order; never added, changed or removed by hand. Returns "APO_MARK" or None."""
    mark, db_mark, amended_mark = (m or None for m in (mark, db_mark, amended_mark))
    if sanctioned:
        return None
    if is_new:
        return None if mark == amended_mark else "APO_MARK"
    return None if mark == db_mark else "APO_MARK"
