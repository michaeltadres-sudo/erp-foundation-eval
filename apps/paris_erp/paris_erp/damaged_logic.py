"""F31 DAMAGED / DEFECTIVE GOODS (owner decision D-086): the rules, in plain Python (no Frappe), so they are tested on their own
(tests/paris/test_damaged_logic.py). The Frappe side is damaged.py.

A damaged or defective piece (a "lot": one item, a whole quantity, one branch) is recorded with a photo, a reason and a supplier and moved
at its stock valuation into the branch's damaged warehouse (not sellable). The owner then decides the lot ONCE: claim it from the supplier,
sell it as defective at a price he sets (recorded only: no Item Price is changed), or write it off (a Material Issue to his loss account at
the stock ledger's valuation). A decided lot is sealed (HMAC of its fields, the decision included): a change made in the database is seen."""
import hashlib
import hmac
import math
import posixpath
import re
from datetime import date, timedelta
from urllib.parse import unquote, urlsplit

REASONS = ("Factory defect", "Store damage", "Customer return defect", "Theft found")
REASON_AR = {"Factory defect": "عيب صناعة", "Store damage": "تلف في المحل", "Customer return defect": "مرتجع عميل به عيب",
             "Theft found": "أثر سرقة"}
OPEN = "Recorded"
DECISIONS = ("Claim from supplier", "Sell as defective", "Write off")
STATUS_OF = {"Claim from supplier": "Claimed from supplier", "Sell as defective": "To sell as defective", "Write off": "Written off"}
STATUSES = (OPEN,) + tuple(STATUS_OF.values())
STATUS_AR = {"Recorded": "في انتظار قرار المالك", "Claimed from supplier": "مطالبة المورد", "To sell as defective": "يباع كمعيب",
             "Written off": "إعدام (خسارة)"}
MAX_QTY = 1000                    # pieces in one lot
MAX_PRICE = 10_000_000.0          # a typed sell-as-defective price above this is a typing error
MAX_PHOTO = 8 * 1024 * 1024
MIN_PHOTO = 100                   # bytes: an "image" smaller than this is not a photo
MIN_REASON = 10                   # characters of a written reason (write-off, settings changes)
FILE_PREFIXES = ("/private/files/", "/files/")
# the photo's stored name: a random token and the image's own extension; nothing of the name the phone gave
PHOTO_RE = re.compile(r"^dmg-[0-9a-f]{32}\.(jpg|png|webp|heic)$")
SEAL_FIELDS = ("name", "status", "company", "item_code", "qty", "branch", "damaged_warehouse", "supplier", "reason", "photo", "transfer_entry",
               "valuation_rate", "value", "recorded_by", "decision", "sell_price", "claim_qty", "claim_value", "writeoff_entry", "writeoff_value",
               "decided_by")
NUMERIC = ("qty", "valuation_rate", "value", "sell_price", "claim_qty", "claim_value", "writeoff_value")


# ---------------------------------------------------------------- typed values
def _num(v, what):
    if isinstance(v, bool) or v is None:
        raise ValueError(f"{what} is not a number")
    if isinstance(v, str):
        v = v.strip()
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} is not a number")
    if math.isnan(x) or math.isinf(x):
        raise ValueError(f"{what} is not a number")
    return x


def check_qty(v):
    """A whole number of pieces, 1 to MAX_QTY."""
    x = _num(v, "qty")
    if x != int(x) or x < 1 or x > MAX_QTY:
        raise ValueError(f"qty must be a whole number from 1 to {MAX_QTY}")
    return int(x)


def check_price(v):
    """The owner's sell-as-defective price for one piece: above 0, at most MAX_PRICE, two decimals."""
    x = _num(v, "price")
    if x <= 0 or x > MAX_PRICE:
        raise ValueError("the price must be above 0")
    return round(x, 2)


def check_reason(v):
    if v not in REASONS:
        raise ValueError("unknown reason")
    return v


def check_text(v, minimum=MIN_REASON, what="reason"):
    s = (v or "").strip() if isinstance(v, str) else ""
    if len(s) < minimum:
        raise ValueError(f"the {what} needs at least {minimum} characters")
    return s[:1000]


def check_decision(v):
    if v not in DECISIONS:
        raise ValueError("unknown decision")
    return v


def month_range(month):
    """'YYYY-MM' -> (first day, last day)."""
    if not isinstance(month, str) or not re.fullmatch(r"\d{4}-\d{2}", month.strip()):
        raise ValueError("month must be YYYY-MM")
    y, m = (int(p) for p in month.strip().split("-"))
    if not (2000 <= y <= 2100 and 1 <= m <= 12):
        raise ValueError("month must be YYYY-MM")
    start = date(y, m, 1)
    end = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    return start, end


# ---------------------------------------------------------------- the photo
def image_kind(content):
    """The image type of the uploaded bytes, read from their own header (the name and the type the phone sent are not trusted)."""
    if not isinstance(content, (bytes, bytearray)) or len(content) < MIN_PHOTO:
        raise ValueError("the photo is missing or empty")
    if len(content) > MAX_PHOTO:
        raise ValueError("the photo is larger than 8 MB")
    b = bytes(content[:16])
    if b.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if b.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    if b[4:8] == b"ftyp" and b[8:12] in (b"heic", b"heix", b"mif1", b"heim", b"heis"):
        return "heic"
    raise ValueError("the photo must be a JPEG, PNG, WEBP or HEIC image")


def stored_photo_name(kind, token):
    if kind not in ("jpg", "png", "webp", "heic") or not re.fullmatch(r"[0-9a-f]{32}", token or ""):
        raise ValueError("bad photo name")
    return f"dmg-{token}.{kind}"


def is_photo_name(name):
    return isinstance(name, str) and bool(PHOTO_RE.match(name))


def norm_file_url(u):
    """The path a file URL really names, as the server would serve it: percent-decoding repeated, backslashes as slashes, scheme, host, query
    and fragment dropped, repeated slashes merged, dot segments resolved. '' when it names nothing."""
    if not isinstance(u, str) or not u.strip():
        return ""
    s = u.strip()
    for _ in range(4):
        s2 = unquote(s)
        if s2 == s:
            break
        s = s2
    s = s.replace("\\", "/")
    parts = urlsplit(s)
    path = parts.path if (parts.scheme or parts.netloc) else s.split("?", 1)[0].split("#", 1)[0]
    path = re.sub(r"/{2,}", "/", "/" + path.lstrip("/"))
    path = posixpath.normpath(path)
    return path if path != "/" else ""


def is_file_path(p):
    return isinstance(p, str) and p.startswith(FILE_PREFIXES)


# ---------------------------------------------------------------- the damaged warehouse of a branch (the owner's setting)
def mapping_problem(branch, damaged, pos_warehouses, other_mappings, wh):
    """Why a (branch -> damaged warehouse) setting is refused, or None.
    pos_warehouses: the warehouses of the POS Profiles (the branches, sellable); other_mappings: {damaged warehouse: branch} of the OTHER rows;
    wh: {name: {"company", "is_group", "disabled"}} of both warehouses."""
    if not branch or not damaged:
        return "both the branch and its damaged warehouse are needed"
    if branch == damaged:
        return "the damaged warehouse cannot be the branch itself"
    if branch not in pos_warehouses:
        return "the branch must be the warehouse of a POS Profile"
    if damaged in pos_warehouses:
        return "the damaged warehouse is a POS Profile's warehouse (sellable): choose a warehouse no POS Profile uses"
    if damaged in set(other_mappings.values()):
        return "that warehouse is a branch of another damaged setting"
    if branch in other_mappings:
        return "a branch cannot be another branch's damaged warehouse"
    if damaged in other_mappings and other_mappings[damaged] != branch:
        return "that damaged warehouse already belongs to another branch"
    b, d = wh.get(branch), wh.get(damaged)
    if not b or not d:
        return "unknown warehouse"
    if d.get("is_group") or d.get("disabled") or b.get("is_group"):
        return "the damaged warehouse must be an active warehouse that is not a group"
    if b.get("company") != d.get("company"):
        return "the damaged warehouse must belong to the branch's company"
    return None


# ---------------------------------------------------------------- the ledger figures (read from the stock ledger, never typed)
def moved_value(sle_rows, warehouse, sign):
    """The value the stock ledger rows of one voucher moved in one warehouse: sign +1 for stock coming in (the transfer into the damaged
    warehouse), -1 for stock going out (the write-off). Raises ValueError when the ledger shows no such movement."""
    rows = [r for r in sle_rows or () if r.get("warehouse") == warehouse and not r.get("is_cancelled")]
    if not rows:
        raise ValueError("no stock ledger row for the warehouse")
    qty = sum(float(r.get("actual_qty") or 0) for r in rows) * sign
    val = sum(float(r.get("stock_value_difference") or 0) for r in rows) * sign
    if qty <= 0 or val < 0:
        raise ValueError("the stock ledger moved nothing in that direction")
    return round(qty, 6), round(val, 2)


def rate_of(qty, value):
    return round(float(value) / float(qty), 4) if qty else 0.0


# ---------------------------------------------------------------- closed periods
def period_closed(periods, day, doctype="Stock Entry"):
    """True when an enabled Accounting Period covering `day` closes `doctype`. periods: [{"start_date", "end_date", "disabled", "closed": set}]."""
    for p in periods or ():
        if p.get("disabled"):
            continue
        if p.get("start_date") and p.get("end_date") and p["start_date"] <= day <= p["end_date"] and doctype in (p.get("closed") or ()):
            return True
    return False


# ---------------------------------------------------------------- the decision and the seal
def _payload(lot):
    parts = []
    for f in SEAL_FIELDS:
        v = lot.get(f)
        if f in NUMERIC:
            try:
                v = f"{round(float(v or 0), 4):.4f}"
            except (TypeError, ValueError):
                v = str(v)
        parts.append(str(v if v is not None else ""))
    return "\x1f".join(parts)


def compute_seal(key, lot):
    if not key:
        raise ValueError("no seal key")
    return hmac.new(str(key).encode(), _payload(lot).encode(), hashlib.sha256).hexdigest()


def seal_ok(key, lot):
    s = str(lot.get("seal") or "")
    return bool(key) and bool(s) and hmac.compare_digest(s, compute_seal(key, lot))


def decision_problem(lot, sealed_ok, decided_before):
    """Why a decision on this lot is refused (a code), or None. A decision is taken once: on a lot still Recorded, whose seal matches its
    fields, with no decision already in the (sealed) audit log."""
    if not sealed_ok:
        return "DMG_TAMPERED"
    if decided_before or lot.get("status") != OPEN or lot.get("decision") or lot.get("decided_by") or lot.get("writeoff_entry"):
        return "DMG_DECIDED"
    return None


def decision_fields(decision, lot, price=None):
    """The fields a decision writes (besides who / when / the write-off entry, which the server sets). The claim is the lot's own quantity and
    its value at the stock valuation of the move into the damaged warehouse: never a typed figure."""
    decision = check_decision(decision)
    out = {"decision": decision, "status": STATUS_OF[decision], "sell_price": None, "claim_qty": None, "claim_value": None}
    if decision == "Sell as defective":
        out["sell_price"] = check_price(price)
    elif decision == "Claim from supplier":
        out["claim_qty"] = int(lot.get("qty") or 0)
        out["claim_value"] = round(float(lot.get("value") or 0), 2)
    elif price not in (None, ""):
        raise ValueError("a price is given only with Sell as defective")
    return out


# ---------------------------------------------------------------- what F13 (returns awaiting credit) and F14 (season pack) will read
def claim_rows(lots, supplier=None):
    """The open supplier claims: one row per lot decided "Claim from supplier", for F13 / F14 (not on this base). Pure: lots are dicts."""
    out = []
    for x in lots or ():
        if x.get("status") != STATUS_OF["Claim from supplier"]:
            continue
        if supplier and x.get("supplier") != supplier:
            continue
        out.append({"lot": x.get("name"), "supplier": x.get("supplier"), "item_code": x.get("item_code"), "branch": x.get("branch"),
                    "reason": x.get("reason"), "qty": int(x.get("claim_qty") or 0), "value": round(float(x.get("claim_value") or 0), 2),
                    "decided_on": str(x.get("decided_on") or "")})
    return sorted(out, key=lambda r: (r["supplier"] or "", r["decided_on"], r["lot"] or ""))


def claim_totals(rows):
    tot = {}
    for r in rows or ():
        t = tot.setdefault(r["supplier"], {"qty": 0, "value": 0.0, "lots": 0})
        t["qty"] += int(r["qty"])
        t["value"] = round(t["value"] + float(r["value"]), 2)
        t["lots"] += 1
    return tot


# ---------------------------------------------------------------- the monthly report
def report(lots, show_values):
    """Per branch, reason and supplier: the pieces recorded (and, for a cost reader, their value at valuation). Also the totals by branch, by
    reason, by supplier and by decision. lots: dicts with branch, reason, supplier, qty, value, status."""
    def blank():
        d = {"qty": 0, "lots": 0}
        if show_values:
            d["value"] = 0.0
        return d

    def add(bucket, x):
        bucket["qty"] += int(x.get("qty") or 0)
        bucket["lots"] += 1
        if show_values:
            bucket["value"] = round(bucket["value"] + float(x.get("value") or 0), 2)

    rows, by_branch, by_reason, by_supplier, by_status, total = {}, {}, {}, {}, {}, blank()
    for x in lots or ():
        key = (x.get("branch") or "", x.get("reason") or "", x.get("supplier") or "")
        add(rows.setdefault(key, blank()), x)
        add(by_branch.setdefault(key[0], blank()), x)
        add(by_reason.setdefault(key[1], blank()), x)
        add(by_supplier.setdefault(key[2], blank()), x)
        add(by_status.setdefault(x.get("status") or "", blank()), x)
        add(total, x)
    out_rows = [dict({"branch": k[0], "reason": k[1], "reason_ar": REASON_AR.get(k[1], k[1]), "supplier": k[2]}, **v) for k, v in sorted(rows.items())]
    return {"rows": out_rows, "by_branch": by_branch, "by_reason": by_reason, "by_supplier": by_supplier, "by_status": by_status, "total": total,
            "values_shown": bool(show_values)}


# ---------------------------------------------------------------- the supplier notice (queued only, on the owner's explicit request)
def notice_text(lot, supplier_name):
    """The WhatsApp text to the supplier: the item, the quantity, the reason and the lot reference. No value, no price."""
    return (f"PARIS - مطالبة عن بضاعة معيبة\nالمورد: {supplier_name}\nالصنف: {lot.get('item_code')}\nالكمية: {int(lot.get('qty') or 0)}\n"
            f"السبب: {REASON_AR.get(lot.get('reason'), lot.get('reason'))}\nالمرجع: {lot.get('name')}")[:1000]


# ---------------------------------------------------------------- stock that leaves a damaged warehouse (review fix 1)
def _wh(*values):
    return {v for v in values if v}


def stock_sides(doctype, doc):
    """(sources, targets): the warehouses a stock document takes goods OUT of and puts goods INTO when it is submitted (a cancel reverses
    them). doc and its rows only need .get. A Sales / Purchase Invoice without Update Stock moves nothing; a return reverses the sides."""
    rows = doc.get("items") or []
    ret = bool(doc.get("is_return"))
    if doctype == "Stock Entry":
        return (_wh(doc.get("from_warehouse"), *[r.get("s_warehouse") for r in rows]),
                _wh(doc.get("to_warehouse"), *[r.get("t_warehouse") for r in rows]))
    if doctype == "Stock Reconciliation":
        w = _wh(*[r.get("warehouse") for r in rows])
        return w, set(w)
    if doctype in ("Delivery Note", "Sales Invoice", "POS Invoice"):
        if doctype != "Delivery Note" and not doc.get("update_stock"):
            return set(), set()
        out = _wh(doc.get("set_warehouse"), *[r.get("warehouse") for r in rows])
        into = _wh(doc.get("set_target_warehouse"), *[r.get("target_warehouse") for r in rows])
        return (into, out) if ret else (out, into)
    if doctype in ("Purchase Receipt", "Purchase Invoice"):
        if doctype == "Purchase Invoice" and not doc.get("update_stock"):
            return set(), set()
        into = _wh(doc.get("set_warehouse"), doc.get("rejected_warehouse"), *[r.get("warehouse") for r in rows],
                   *[r.get("rejected_warehouse") for r in rows])
        out = _wh(doc.get("set_from_warehouse"), *[r.get("from_warehouse") for r in rows])
        return (into, out) if ret else (out, into)
    return set(), set()


def lot_sale_problem(lot, want, sold, items, warehouses, company, sealed):
    """Why this sale cannot take `want` pieces of this lot (a message), or None. A lot is sold only once the owner decided "sell as
    defective", from its own damaged warehouse, its own item, its company, never more than the lot minus what submitted sales already took."""
    if not lot:
        return "no such damaged lot"
    if not sealed:
        return f"lot {lot.get('name')} was changed outside PARIS (its seal does not match)"
    if lot.get("status") != STATUS_OF["Sell as defective"]:
        return f"lot {lot.get('name')} is not decided 'sell as defective' by the owner ({lot.get('status')})"
    if set(items) != {lot.get("item_code")}:
        return f"lot {lot.get('name')} is item {lot.get('item_code')}"
    if set(warehouses) != {lot.get("damaged_warehouse")}:
        return f"lot {lot.get('name')} is sold from its damaged warehouse {lot.get('damaged_warehouse')} only"
    if company != lot.get("company"):
        return f"lot {lot.get('name')} belongs to {lot.get('company')}"
    want, left = float(want or 0), float(lot.get("qty") or 0) - float(sold or 0)
    if want <= 0:
        return "nothing to sell"
    if want > left + 1e-9:
        return f"lot {lot.get('name')} has {max(left, 0):g} left to sell, not {want:g}"
    return None


# ---------------------------------------------------------------- the loss account of a write-off (review fix 6)
LOSS_ACCOUNT_TYPES = ("", "Expense Account", "Indirect Expense", "Direct Expense", "Stock Adjustment")


def loss_account_problem(acc, company=None):
    """Why an account cannot take damaged-goods losses (a message), or None: a ledger (not group), not disabled, of the Expense root, of an
    expense / loss type (never Bank, Cash, Payable, Receivable, Stock, Tax...), and of the given company when one is given."""
    if not acc:
        return "unknown account"
    if company and acc.get("company") != company:
        return f"the account belongs to {acc.get('company')}, not {company}"
    if int(acc.get("is_group") or 0):
        return "the account is a group, not a ledger"
    if int(acc.get("disabled") or 0):
        return "the account is disabled"
    if acc.get("root_type") != "Expense":
        return "the account is not of the Expense type"
    if (acc.get("account_type") or "") not in LOSS_ACCOUNT_TYPES:
        return f"an account of type {acc.get('account_type')} does not take losses"
    return None
