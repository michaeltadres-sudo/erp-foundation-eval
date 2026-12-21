"""F13 (D-083) supplier price change alert and supplier returns awaiting a credit note: the pure rules (no Frappe).

What is compared (the same on both sides, so like is compared with like):
- base: the price per STOCK unit in the COMPANY currency, net of the line discount and of the invoice's own discount, plus the taxes and
  charges ERPNext adds to the item's valuation (base_net_amount + item_tax_amount) / stock_qty. A different purchase unit (a box of 12) or
  conversion factor, a discount on the line, a margin, a "valuation" tax, or a foreign currency cannot hide a change.
- txn: when the new line and the last purchase are in the SAME foreign currency, also the price per stock unit in that currency
  (net_rate / conversion_factor): a lowered exchange rate typed on the invoice cannot hide a rise in the supplier's own price.
A line is flagged when either differs from the last purchase by MORE than the owner's percent (default 5), up or down.
Fable review (11 Dec): a line is also flagged when the currency changed since the last purchase (compared in the company currency); a
document whose non-valuation extras (charges of category Total, non-stock and item-less lines) rose by more than the percent of the goods
value against the last purchase document from that supplier is flagged too; a return line with a positive quantity is checked like a
purchase (ERPNext checks a return's lines only when return_against is set)."""
import datetime
import hashlib
import json

FIELDS = ("supplier_price_alert_percent", "supplier_price_require_approval", "supplier_credit_note_days")
DEFAULTS = {"supplier_price_alert_percent": 5, "supplier_price_require_approval": 0, "supplier_credit_note_days": 14}
BOUNDS = {"supplier_price_alert_percent": (0.0, 100.0), "supplier_price_require_approval": (0, 1), "supplier_credit_note_days": (1, 365)}
BASES = ("item", "supplier code", "style")
BASIS_AR = {"item": "نفس الصنف", "supplier code": "نفس كود المورد", "style": "نفس الموديل", "charges": "مصاريف مش داخلة في تكلفة الصنف"}
CURRENCY_CHANGED = "currency changed"
CHARGES = "non-valuation charges"
CHARGES_LABEL = "مصاريف إضافية على الفاتورة"
COST_KINDS = ("Price Change", "Landed Cost")
RETURN_KIND = "Awaiting Credit Note"
KINDS = COST_KINDS + (RETURN_KIND,)
ROUND_TOLERANCE = 0.5          # a return counts as covered when less than half a pound is left (rounding of a debit note)


def settings_fields():
    return FIELDS


def defaults():
    return dict(DEFAULTS)


def _num(v):
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def read_settings(raw):
    """raw: the stored values (missing / blank = None). A missing or unreadable value is the default; one out of range is held to the bound
    (a bad stored value never switches the alert off)."""
    out = {}
    for f in FIELDS:
        v = _num((raw or {}).get(f))
        lo, hi = BOUNDS[f]
        v = DEFAULTS[f] if v is None else min(max(v, lo), hi)
        out[f] = v
    return {"percent": float(out["supplier_price_alert_percent"]), "require_approval": bool(round(out["supplier_price_require_approval"])),
            "days": int(round(out["supplier_credit_note_days"]))}


def check_setting(field, value):
    """The value a save may store; raises ValueError when it is out of range or not a number."""
    v = _num(value)
    lo, hi = BOUNDS[field]
    if v is None or v < lo or v > hi:
        raise ValueError(f"{field} must be between {lo} and {hi}")
    if field != "supplier_price_alert_percent":
        if v != int(v):
            raise ValueError(f"{field} must be a whole number")
        return int(v)
    return v


def unit_costs(line):
    """line: base_net_amount, item_tax_amount, stock_qty, net_rate, conversion_factor, currency. None when there is no quantity."""
    qty = float(line.get("stock_qty") or 0)
    if qty <= 0:
        return None
    cf = float(line.get("conversion_factor") or 0) or 1.0
    return {"base": (float(line.get("base_net_amount") or 0) + float(line.get("item_tax_amount") or 0)) / qty,
            "txn": float(line.get("net_rate") or 0) / cf, "currency": line.get("currency")}


def _pct(new, old):
    if old <= 0:
        return None if new > 0 else 0.0
    return (new - old) / old * 100.0


def compare(new, old, percent, stock_qty):
    """The finding for one line, or None. The percent is strict: a change of exactly the threshold is not flagged."""
    if not new or not old:
        return None
    pb = _pct(new["base"], old["base"])
    hits = []
    if pb is None or abs(pb) > percent + 1e-9:
        hits.append(("company currency", pb, new["base"], old["base"]))
    if new.get("currency") and new.get("currency") == old.get("currency"):
        pt = _pct(new["txn"], old["txn"])
        if pt is not None and abs(pt) > percent + 1e-9:
            hits.append((new["currency"], pt, new["txn"], old["txn"]))
    if not hits:
        return None
    # the company currency first (it is what the books carry); the transaction currency when only it shows the change
    where, pct, n, o = hits[0]
    if where == "company currency" and pb is not None and len(hits) > 1 and abs(hits[1][1]) > abs(pb):
        where, pct, n, o = hits[1]
    return {"old_rate": round(o, 6), "new_rate": round(n, 6), "difference": round(n - o, 6), "percent": None if pct is None else round(pct, 4),
            "qty_impact": round((new["base"] - old["base"]) * float(stock_qty or 0), 4), "compared_in": where}


def finding(new, old, percent, stock_qty):
    """compare(), plus a switch of currency since the last purchase: flagged even at the same company-currency price (the figures are then
    in the company currency); reason price_changed / currency_changed."""
    if not new or not old:
        return None
    switched = bool(new.get("currency") and old.get("currency") and new["currency"] != old["currency"])
    f = compare(new, old, percent, stock_qty)
    if f:
        if switched:
            f.update(compared_in=CURRENCY_CHANGED, reason="currency_changed")
        else:
            f["reason"] = "price_changed"
        return f
    if not switched:
        return None
    pb = _pct(new["base"], old["base"])
    return {"old_rate": round(old["base"], 6), "new_rate": round(new["base"], 6), "difference": round(new["base"] - old["base"], 6),
            "percent": None if pb is None else round(pb, 4), "qty_impact": round((new["base"] - old["base"]) * float(stock_qty or 0), 4),
            "compared_in": CURRENCY_CHANGED, "reason": "currency_changed"}


def lines_to_check(lines):
    """Every line with an item and a positive stock quantity, whatever the document's is_return says (only lines going back, with a
    negative quantity, are a return)."""
    return [ln for ln in lines or [] if ln.get("item_code") and float(ln.get("stock_qty") or 0) > 0]


def charges_finding(new_charges, new_net, old_charges, old_net, percent):
    """The non-valuation extras per 100 of goods against the last purchase document: flagged when they rose by MORE than the percent
    (points of the goods value). A fall is not flagged (it cannot hide a rise)."""
    new_net, old_net = float(new_net or 0), float(old_net or 0)
    if new_net <= 0 or old_net <= 0:
        return None
    n = float(new_charges or 0) / new_net * 100.0
    o = float(old_charges or 0) / old_net * 100.0
    if n - o <= percent + 1e-9:
        return None
    return {"old_rate": round(o, 4), "new_rate": round(n, 4), "difference": round(n - o, 4), "percent": round(n - o, 4),
            "qty_impact": round((n - o) / 100.0 * new_net, 4), "compared_in": CHARGES, "reason": "charges_rose"}


BANK_CASH = ("Bank", "Cash")
ALLOCATED = ("Purchase Invoice", "Purchase Order")


def journal_credit(rows, supplier):
    """(amount, None) when a journal entry is a credit note from this supplier: no Bank / Cash leg (that is a payment), no row allocated
    against an invoice or order, and a net debit (debit - credit) to the supplier above zero; else (None, why)."""
    if any((r.get("account_type") or "") in BANK_CASH for r in rows):
        return None, "bank or cash leg"
    if any(r.get("reference_name") and r.get("reference_type") in ALLOCATED for r in rows):
        return None, "allocated against an invoice or order"
    mine = [r for r in rows if r.get("party_type") == "Supplier" and r.get("party") == supplier]
    net = round(sum(float(r.get("debit") or 0) - float(r.get("credit") or 0) for r in mine), 2)
    if net <= 0:
        return None, "nothing given back"
    return net, None


def close_reason(in_window, submitted, covered):
    """Why an open return row is closed, or None to keep it awaiting. A return older than the window is never 'cancelled': it stays."""
    if not submitted:
        return "return cancelled"
    if not in_window:
        return None
    return "debit note made from the return" if covered else None


def pick_last(history, items_by_basis):
    """history: purchase lines newest first (dicts with item_code). items_by_basis: basis -> set of item codes. Returns (basis, row)."""
    for basis in BASES:
        codes = items_by_basis.get(basis) or set()
        if not codes:
            continue
        for row in history:
            if row.get("item_code") in codes:
                return basis, row
    return None, None


def _r(v, n=4):
    if isinstance(v, float):
        return round(v, n)
    return v


def fingerprint(parts):
    """The approval is for exactly these figures on exactly this document line: any edit, an amendment (new name and creation) or a rename
    gives another fingerprint, so an approval never carries over."""
    norm = {k: (_r(float(v), 4) if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v or "")) for k, v in sorted(parts.items())}
    return hashlib.sha1(json.dumps(norm, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _days(a, b):
    if isinstance(a, datetime.datetime):
        a = a.date()
    if isinstance(b, datetime.datetime):
        b = b.date()
    return (a - b).days


def awaiting(returns, linked, claimed, days, today):
    """returns: {name, supplier, posting_date, value (positive), branch}; linked: return name -> value of the debit notes made from it;
    claimed: return names matched by hand to a credit note. The returns at least `days` old with more than ROUND_TOLERANCE left, oldest first."""
    out = []
    for r in returns:
        if r["name"] in claimed:
            continue
        value = abs(float(r.get("value") or 0))
        matched = abs(float((linked or {}).get(r["name"]) or 0))
        remaining = round(value - matched, 2)
        age = _days(today, r["posting_date"])
        if age < days or remaining <= ROUND_TOLERANCE:
            continue
        out.append(dict(r, value=value, matched=matched, remaining=remaining, age=age))
    out.sort(key=lambda x: (-x["age"], x["name"]))
    return out


def visible(row, v):
    """row: {kind, branch}; v: the viewer (paris_erp.supplier_watch.viewer). Fixed guards first, then the owner's rule (may_view)."""
    if v.get("owner"):
        return True
    if v.get("fixed_out") or not v.get("may_view"):
        return False
    if row.get("kind") != RETURN_KIND and not v.get("sees_cost"):
        return False
    if not v.get("chain"):
        return bool(row.get("branch")) and row.get("branch") in (v.get("branches") or set())
    return True


def price_message(docname, count, blocked=False):
    tail = " ومحتاجة موافقة المالك قبل الترحيل" if blocked else ""
    return f"PARIS - تنبيه أسعار موردين: {docname}: {count} صنف سعره اتغير عن آخر شراء{tail}. افتح شاشة تنبيهات الموردين."


def credit_message(count, days):
    if not count:
        return None
    return f"PARIS - مرتجعات موردين: {count} مرتجع عدى عليه {days} يوم أو أكتر من غير إشعار دائن. افتح شاشة مرتجعات مستنية إشعار."


def _fmt(v):
    return f"{v:,.2f}".rstrip("0").rstrip(".")


def flag_note(findings, require_approval):
    """D-099: the note left ON the purchase document carries no figure (no price, no count): who reads the document is not necessarily allowed
    to see cost. The old / new price is read through supplier_watch.price_note by the people the owner allows (SUP-PRICE-NOTE)."""
    if not findings:
        return ""
    if all(f.get("approved") for f in findings):
        state = "متوافق عليه"
    else:
        state = "محتاج موافقة المالك" if require_approval else "تنبيه للمالك"
    return f"تنبيه سعر مورد: سعر مختلف عن آخر شراء من نفس المورد - {state}. السعر القديم والجديد يظهر لمن له صلاحية رؤية التكلفة (زرار سعر المورد)."


def document_note(findings, require_approval):
    if not findings:
        return ""
    lines = []
    for f in findings:
        pct = "?" if f.get("percent") is None else f"{f['percent']:+.1f}%"
        state = "متوافق عليه" if f.get("approved") else ("محتاج موافقة المالك" if require_approval else "تنبيه للمالك")
        lines.append(f"{f.get('item_code') or CHARGES_LABEL}: {_fmt(f['old_rate'])} -> {_fmt(f['new_rate'])} ({pct}, {BASIS_AR.get(f.get('basis'), f.get('basis'))}) - {state}")
    return "\n".join(lines)[:2000]


def replacement_amount(receipt, ret):
    """PILOT-GATE (review finding F13): (amount, None) when a Purchase Receipt is replacement goods for a return to a supplier: submitted, not a
    return, same supplier and company, dated on or after the return, and NEVER billed (no invoice line made from it, nothing billed): the
    supplier sent goods instead of a credit note, so nobody pays for them. Else (None, why)."""
    r = receipt or {}
    if int(r.get("docstatus") or 0) != 1 or int(r.get("is_return") or 0):
        return None, "not a submitted receipt of goods"
    if r.get("supplier") != ret.get("supplier"):
        return None, "another supplier"
    if r.get("company") != ret.get("company"):
        return None, "another company"
    rd, td = r.get("posting_date"), ret.get("posting_date")
    if rd is None or td is None or _days(rd, td) < 0:
        return None, "dated before the return"
    if float(r.get("per_billed") or 0) > 0 or int(r.get("billed_lines") or 0):
        return None, "billed (the goods are paid for, not a replacement)"
    return abs(float(r.get("base_net_total") or 0)), None
