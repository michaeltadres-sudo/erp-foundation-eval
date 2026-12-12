"""F27 ONLINE ORDERS (owner decision D-085): the pure rules, no Frappe here (tests/paris/test_online_logic.py).

Status flow: New -> Confirmed -> Packed -> Shipped (courier, tracking no.) -> Delivered / Returned / Refused; New, Confirmed and Packed may be
Cancelled. An open order (New .. Shipped) RESERVES its pieces in its branch; Returned, Refused and Cancelled release them (nothing left the
books: the stock is taken out only when the order is Delivered, by its Sales Invoice, so a delivered order no longer reserves: no double count).
The courier's settlement sheet is untrusted input: every cell is parsed strictly (a formula is never a number, text is kept safe for Excel), and
matching is deterministic (by tracking number, in sheet order; duplicates, unknown numbers, another courier's rows, orders not delivered or
already settled and amount differences are flagged for review and never posted)."""
import math
import re
from collections import OrderedDict

STATUSES = ("New", "Confirmed", "Packed", "Shipped", "Delivered", "Returned", "Refused", "Cancelled")
RESERVING = {"New", "Confirmed", "Packed", "Shipped"}
TERMINAL = {"Delivered", "Returned", "Refused", "Cancelled"}
MOVES = {"New": {"Confirmed", "Cancelled"}, "Confirmed": {"Packed", "Cancelled"}, "Packed": {"Shipped", "Cancelled"},
         "Shipped": {"Delivered", "Returned", "Refused"}}
REASON_STATUSES = {"Cancelled", "Returned", "Refused"}
CHANNELS = ("Instagram", "Facebook", "TikTok", "WhatsApp", "Website", "Other")
GOVERNORATES = ("القاهرة", "الجيزة", "الإسكندرية", "القليوبية", "الشرقية", "الدقهلية", "الغربية", "المنوفية", "البحيرة", "كفر الشيخ", "دمياط",
                "بورسعيد", "الإسماعيلية", "السويس", "الفيوم", "بني سويف", "المنيا", "أسيوط", "سوهاج", "قنا", "الأقصر", "أسوان", "البحر الأحمر",
                "الوادي الجديد", "مطروح", "شمال سيناء", "جنوب سيناء")
MAX_LINES = 30
MAX_QTY = 1000
MAX_ROWS = 3000
MAX_COLS = 30
RESULTS = ("Matched", "Amount Mismatch", "Duplicate", "Unknown", "Other Courier", "Not Delivered", "Already Settled", "Bad Row")
FORMULA_START = ("=", "+", "-", "@")
_TRACK = re.compile(r"^[A-Z0-9-]{3,40}$")
_AMOUNT = re.compile(r"^(\d{1,9}|\d{1,3}(,\d{3}){1,2})(\.\d{1,2})?$")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")

COLUMNS = OrderedDict([
    ("tracking", ("tracking", "tracking no", "tracking number", "awb", "awb no", "shipment", "رقم الشحنة", "رقم البوليصة", "البوليصة")),
    ("amount", ("amount", "cod", "cod amount", "collected", "collected amount", "المبلغ", "المبلغ المحصل", "المحصل", "قيمة التحصيل")),
    ("fee", ("fee", "fees", "shipping fee", "courier fee", "مصاريف الشحن", "العمولة", "رسوم الشحن")),
    ("courier", ("courier", "courier name", "company", "شركة الشحن")),
])
REQUIRED = ("tracking", "amount")


def can_move(old, new):
    return new in MOVES.get(old, set())


def needs_reason(status):
    return status in REASON_STATUSES


def safe_text(v, n=140):
    """Text stored from untrusted input: no control characters, cut, and never read by Excel as a formula (a leading = + - @ gets a quote)."""
    if v is None:
        return ""
    s = _CTRL.sub("", str(v)).strip()[:n]
    if s.startswith(FORMULA_START):
        s = ("'" + s)[:n]
    return s


def norm_phone(v):
    """An Egyptian mobile number as 01XXXXXXXXX, or None."""
    if v is None:
        return None
    s = str(v).strip()
    if not re.fullmatch(r"\+?[\d\s\-]{8,20}", s):
        return None
    d = re.sub(r"\D", "", s)
    if d.startswith("0020"):
        d = "0" + d[4:]
    elif d.startswith("20") and len(d) == 12:
        d = "0" + d[2:]
    return d if re.fullmatch(r"01[0125]\d{8}", d) else None


def norm_tracking(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, float):
        if not math.isfinite(v) or v != int(v):
            return None
        v = int(v)
    s = re.sub(r"\s+", "", str(v)).upper()
    return s if _TRACK.match(s) else None


def parse_amount(v):
    """A non-negative amount with at most 2 decimals, or None (a formula, text, a negative number, a bool are never an amount)."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        if isinstance(v, float) and not math.isfinite(v):
            return None
        if v < 0 or v >= 10 ** 9:
            return None
        return round(float(v), 2)
    s = str(v).strip()
    if not _AMOUNT.match(s):
        return None
    return round(float(s.replace(",", "")), 2)


def ship_problems(courier, tracking_no):
    out = []
    if not courier:
        out.append("courier")
    if not norm_tracking(tracking_no):
        out.append("tracking_no")
    return out


def order_problems(d):
    out = []
    if d.get("channel") not in CHANNELS:
        out.append("channel")
    if len(str(d.get("campaign") or "")) > 140:
        out.append("campaign")
    name = str(d.get("customer_name") or "").strip()
    if not name or len(name) > 140:
        out.append("customer_name")
    if not norm_phone(d.get("phone")):
        out.append("phone")
    if d.get("governorate") not in GOVERNORATES:
        out.append("governorate")
    addr = str(d.get("address") or "").strip()
    if not addr or len(addr) > 300:
        out.append("address")
    items = d.get("items")
    if not isinstance(items, list) or not items or len(items) > MAX_LINES or any(not _line_ok(x) for x in items):
        out.append("items")
    return out


def _line_ok(x):
    if not isinstance(x, dict) or not str(x.get("item_code") or "").strip():
        return False
    q = x.get("qty")
    if isinstance(q, bool):
        return False
    try:
        fq = float(q)
    except (TypeError, ValueError):
        return False
    return fq == int(fq) and 0 < fq <= MAX_QTY


def need_by_item(items):
    out = {}
    for x in items:
        out[x["item_code"]] = out.get(x["item_code"], 0) + int(float(x["qty"]))
    return out


def shortages(need, actual, reserved):
    """{item: missing qty}: what the branch cannot cover (actual stock minus what other open orders already reserved)."""
    out = {}
    for item, q in need.items():
        free = max(0.0, float(actual.get(item) or 0) - float(reserved.get(item) or 0))
        if q > free:
            out[item] = round(q - free, 3)
    return out


# ---------------------------------------------------------------- the settlement sheet
def _norm_head(v):
    return re.sub(r"\s+", " ", str(v or "")).strip().lower().replace("_", " ").replace(".", "")


def find_columns(header):
    heads = [_norm_head(h) for h in header[:MAX_COLS]]
    cols = {}
    for key, names in COLUMNS.items():
        for i, h in enumerate(heads):
            if h in names or any(h.startswith(n + " ") for n in names if len(n) > 3):
                cols[key] = i
                break
    missing = [k for k in REQUIRED if k not in cols]
    if missing:
        raise ValueError("missing columns: " + ", ".join(missing))
    return cols


def _blank(row):
    return not row or all(c is None or str(c).strip() == "" for c in row[:MAX_COLS])


def parse_sheet(rows):
    """rows: the sheet as lists of cell values (first non-empty row = header). Returns one dict per non-empty data row."""
    rows = list(rows)
    start = next((i for i, r in enumerate(rows) if not _blank(r)), None)
    if start is None:
        raise ValueError("empty sheet")
    cols = find_columns(list(rows[start]))
    out = []
    for i in range(start + 1, len(rows)):
        r = list(rows[i] or [])[:MAX_COLS]
        if _blank(r):
            continue
        if len(out) >= MAX_ROWS:
            raise ValueError(f"more than {MAX_ROWS} rows")
        cell = lambda k: r[cols[k]] if k in cols and cols[k] < len(r) else None  # noqa: E731
        raw_t, raw_a, raw_f = cell("tracking"), cell("amount"), cell("fee")
        t, a = norm_tracking(raw_t), parse_amount(raw_a)
        f = 0.0 if raw_f is None or str(raw_f).strip() == "" else parse_amount(raw_f)
        err = None
        if t is None:
            err = "tracking_no"
        elif a is None:
            err = "amount"
        elif f is None or f > a:
            err = "fee"
        out.append({"row_no": i + 1, "tracking_no": t if t else safe_text(raw_t, 60), "amount": a if a is not None else 0.0,
                    "fee": f if f is not None else 0.0, "courier_text": safe_text(cell("courier"), 140), "error": err})
    return out


def _cname(v):
    return re.sub(r"\s+", " ", str(v or "")).strip().casefold()


def match(lines, orders_by_tracking, courier, courier_names=()):
    """Deterministic: each row on its own, in sheet order; the result never depends on the order of the orders given."""
    names = {_cname(n) for n in (courier, *courier_names) if n}
    counts = {}
    for ln in lines:
        if not ln.get("error"):
            counts[ln["tracking_no"]] = counts.get(ln["tracking_no"], 0) + 1
    out = []
    for ln in lines:
        res = dict(ln, result=None, online_order=None, difference=0.0)
        if ln.get("error"):
            res["result"] = "Bad Row"
        elif ln.get("courier_text") and _cname(ln["courier_text"]) not in names:
            res["result"] = "Other Courier"
        elif counts.get(ln["tracking_no"], 0) > 1:
            res["result"] = "Duplicate"
        else:
            found = sorted(orders_by_tracking.get(ln["tracking_no"]) or [], key=lambda o: str(o["name"]))
            mine = [o for o in found if o.get("courier") == courier]
            if not found:
                res["result"] = "Unknown"
            elif not mine:
                res["result"] = "Other Courier"
            elif len(mine) > 1:
                res["result"] = "Duplicate"
            else:
                o = mine[0]
                res["online_order"] = o["name"]
                res["difference"] = round(float(ln["amount"]) - float(o.get("cod_amount") or 0), 2)
                if o.get("cod_status") == "Collected":
                    res["result"] = "Already Settled"
                elif o.get("status") != "Delivered":
                    res["result"] = "Not Delivered"
                elif abs(res["difference"]) > 0.005:
                    res["result"] = "Amount Mismatch"
                else:
                    res["result"] = "Matched"
        out.append(res)
    return out


def summary(results):
    s = {r: 0 for r in RESULTS}
    for x in results:
        s[x["result"]] += 1
    m = [x for x in results if x["result"] == "Matched"]
    s["rows"] = len(results)
    s["to_review"] = len(results) - len(m)
    s["matched_amount"] = round(sum(float(x["amount"]) for x in m), 2)
    s["matched_fee"] = round(sum(float(x["fee"]) for x in m), 2)
    s["matched_net"] = round(s["matched_amount"] - s["matched_fee"], 2)
    return s


def settlement_journal(rows, receipt, fee_account, receivable, customer):
    """rows: [{invoice, amount, fee}] of the matched orders. Dr receipt (net) + Dr fee account (fees) = Cr receivable per invoice (gross)."""
    if not rows:
        raise ValueError("nothing to post")
    fees = round(sum(float(r["fee"]) for r in rows), 2)
    gross = round(sum(float(r["amount"]) for r in rows), 2)
    if fees > 0 and not fee_account:
        raise ValueError("no fee account")
    out = [{"account": receipt, "debit": round(gross - fees, 2), "credit": 0}]
    if fees > 0:
        out.append({"account": fee_account, "debit": fees, "credit": 0})
    for r in sorted(rows, key=lambda x: str(x["invoice"])):
        out.append({"account": receivable, "debit": 0, "credit": round(float(r["amount"]), 2), "party_type": "Customer", "party": customer,
                    "reference_type": "Sales Invoice", "reference_name": r["invoice"]})
    return out


# ---------------------------------------------------------------- reports
def channel_report(rows):
    groups = OrderedDict()
    for r in sorted(rows, key=lambda x: (str(x.get("channel") or ""), str(x.get("campaign") or ""))):
        key = (r.get("channel") or "Other", (r.get("campaign") or "").strip() or "(none)")
        g = groups.setdefault(key, {"channel": key[0], "campaign": key[1], "orders": 0, "open": 0, "delivered": 0, "returned": 0, "refused": 0,
                                    "cancelled": 0, "delivered_amount": 0.0})
        g["orders"] += 1
        st = r.get("status")
        if st in RESERVING:
            g["open"] += 1
        elif st == "Delivered":
            g["delivered"] += 1
            g["delivered_amount"] = round(g["delivered_amount"] + float(r.get("cod_amount") or 0), 2)
        elif st == "Returned":
            g["returned"] += 1
        elif st == "Refused":
            g["refused"] += 1
        elif st == "Cancelled":
            g["cancelled"] += 1
    for g in groups.values():
        closed = g["delivered"] + g["returned"] + g["refused"]
        g["return_rate"] = round(100.0 * (g["returned"] + g["refused"]) / closed, 1) if closed else 0
    return list(groups.values())


def unpaid_by_courier(rows, today):
    groups = {}
    for r in rows:
        if r.get("status") != "Delivered" or r.get("cod_status") == "Collected":
            continue
        g = groups.setdefault(r.get("courier") or "(none)", {"courier": r.get("courier") or "(none)", "orders": 0, "amount": 0.0, "oldest_days": 0})
        g["orders"] += 1
        g["amount"] = round(g["amount"] + float(r.get("cod_amount") or 0), 2)
        if r.get("delivered_on"):
            g["oldest_days"] = max(g["oldest_days"], (today - r["delivered_on"]).days)
    return sorted(groups.values(), key=lambda g: (-g["amount"], g["courier"]))


def customer_message(order_no, courier_name, tracking_no, amount):
    """The customer's shipping notice (queued only): the order number, the courier, the tracking number and the amount to pay; no address."""
    return (f"PARIS: طلبك رقم {order_no} اتشحن مع {courier_name}، رقم الشحنة {tracking_no}. "
            f"المطلوب عند الاستلام {float(amount):,.0f} جنيه. شكراً لطلبك.")
