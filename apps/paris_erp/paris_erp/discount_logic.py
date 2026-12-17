"""F37 (D-091) pure rules of POS discounts. No Frappe imports (tests/paris/test_discount_logic.py runs them without a site).

Money is counted in whole piastres (integers) so a total is never off by a rounding: every line ends with ONE net price per piece (its
`rate`), and the invoice discount is folded into the lines' rates. That keeps the FIFO margin, the per-line salesperson's commission (F5
reads each line's net amount) and returns right: a returned piece refunds its own net price, whatever was discounted on the invoice.

- A line discount is a percentage (as before) or a fixed amount PER PIECE (ERPNext's own Sales Invoice Item.discount_amount is per piece).
- An invoice discount is a percentage (as before) or a fixed amount off the total after the line discounts. It is spread over the lines in
  proportion to their net value, in whole piastres per piece; what cannot be given in whole piastres per piece (a few piastres when every
  line has several pieces) is NOT given (`leftover`): the customer is never charged more than the screen showed minus that leftover.
- Caps per role: a percentage and an amount, per line and per invoice. A fixed amount is checked against the percentage cap too, and the
  per-line caps count all the lines of the same item together, so splitting a line into several does not lift the cap.
- The floor (e.g. cost) names the lines below it, never the floor's value (the cashier never learns the cost)."""
import hashlib
import hmac
import json
import math
import os
from decimal import ROUND_HALF_UP, Decimal

PIN_ITERATIONS = 120_000


class DiscountError(ValueError):
    def __init__(self, code, message):
        super().__init__(f"[{code}] {message}")
        self.code, self.message = code, message


def _p(value):
    """EGP -> whole piastres (half up)."""
    return int(Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) * 100)


def _egp(piastres):
    return round(piastres / 100.0, 2)


def _num(v, what):
    try:
        f = float(v or 0)
    except (TypeError, ValueError):
        raise DiscountError("BAD_PAYLOAD", f"{what} is not a number") from None
    if math.isnan(f) or math.isinf(f):
        raise DiscountError("BAD_PAYLOAD", f"{what} is not a number")
    return f


def plan(lines, inv_pct=0, inv_amt=0):
    """lines: [{"item_code", "price", "qty", "pct", "amt"}] (price = server price per piece; pct = line %; amt = line amount per piece).
    Returns {"lines": [{..., "unit_line", "unit_inv", "rate", "line_discount", "inv_share", "net_amount", "gross"}], "gross", "after_lines",
    "invoice_discount", "invoice_asked", "leftover", "net", "total_discount", "has_discount", "inv_pct", "inv_amt"}.
    Raises DiscountError(BAD_PAYLOAD) for a discount that is out of range or would make a line negative."""
    inv_pct, inv_amt = _num(inv_pct, "invoice discount %"), _num(inv_amt, "invoice discount amount")
    if inv_pct and inv_amt:
        raise DiscountError("BAD_PAYLOAD", "give the invoice discount as a percentage OR an amount, not both")
    if inv_pct < 0 or inv_pct > 100:
        raise DiscountError("BAD_PAYLOAD", "invoice discount must be between 0 and 100 %")
    if inv_amt < 0:
        raise DiscountError("BAD_PAYLOAD", "invoice discount amount cannot be negative")
    out = []
    for i, x in enumerate(lines, start=1):
        price, qty = _num(x.get("price"), f"line {i} price"), _num(x.get("qty"), f"line {i} qty")
        pct, amt = _num(x.get("pct"), f"line {i} discount %"), _num(x.get("amt"), f"line {i} discount amount")
        if pct and amt:
            raise DiscountError("BAD_PAYLOAD", f"line {i}: give the discount as a percentage OR an amount, not both")
        if pct < 0 or pct > 100:
            raise DiscountError("BAD_PAYLOAD", f"line {i}: discount must be between 0 and 100 %")
        if amt < 0:
            raise DiscountError("BAD_PAYLOAD", f"line {i}: discount amount cannot be negative")
        pp = _p(price)
        if pct:
            unit = pp - _p(price * (1 - pct / 100.0))       # as the cashier API always did: rate = money(price x (1 - %))
        else:
            unit = _p(amt)
        if unit > pp:
            raise DiscountError("BAD_PAYLOAD", f"line {i}: the discount ({_egp(unit):g}) is more than the price ({price:g}): a line can never go negative")
        out.append({"item_code": x.get("item_code"), "price": _egp(pp), "qty": qty, "pct": pct, "amt": amt, "_pp": pp, "_unit": unit,
                    "_u": pp - unit, "_exact_line": (price * pct / 100.0 if pct else amt) * qty})
    gross = sum(x["_pp"] * x["qty"] for x in out)
    after = sum(x["_u"] * x["qty"] for x in out)
    asked = int(Decimal(str(after * inv_pct / 100.0)).quantize(Decimal(1), rounding=ROUND_HALF_UP)) if inv_pct else _p(inv_amt)
    if asked > after + 1e-9:
        raise DiscountError("BAD_PAYLOAD", f"the invoice discount ({_egp(asked):g}) is more than the total after line discounts ({_egp(after):g})")
    shares = _spread(asked, [(x["_u"], x["qty"]) for x in out])
    given = 0
    for x, s in zip(out, shares):
        x["_s"] = s
        given += s * x["qty"]
    res = []
    for x in out:
        rate = x["_u"] - x["_s"]
        res.append({"item_code": x["item_code"], "price": x["price"], "qty": x["qty"], "pct": x["pct"], "amt": x["amt"],
                    "unit_line": _egp(x["_unit"]), "unit_inv": _egp(x["_s"]), "rate": _egp(rate),
                    "line_discount": _egp(x["_unit"] * x["qty"]), "inv_share": _egp(x["_s"] * x["qty"]), "net_amount": _egp(rate * x["qty"]),
                    "gross": _egp(x["_pp"] * x["qty"]), "exact_line": x["_exact_line"]})
    net = after - given
    return {"lines": res, "gross": _egp(gross), "after_lines": _egp(after), "invoice_discount": _egp(given), "invoice_asked": _egp(asked),
            "leftover": _egp(asked - given), "net": _egp(net), "total_discount": _egp(gross - net), "has_discount": gross != net,
            "inv_pct": inv_pct, "inv_amt": inv_amt}


def _spread(total, units):
    """Spread `total` piastres over lines [(net piastres per piece, qty)] in proportion to their value, as whole piastres per piece.
    Returns the per-piece share of each line. Never more than a line's own net price per piece; never more than `total` in all."""
    value = sum(u * q for u, q in units)
    if total <= 0 or value <= 0:
        return [0] * len(units)
    shares = [min(u, int(total * u // value)) if u > 0 else 0 for u, _q in units]
    left = total - sum(s * q for s, (_u, q) in zip(shares, units))
    order = sorted(range(len(units)), key=lambda i: (units[i][1], -units[i][0], i))      # one-piece lines first: they absorb any piastre
    changed = True
    while left > 0 and changed:
        changed = False
        for i in order:
            u, q = units[i]
            if q != int(q) or q <= 0 or shares[i] >= u:
                continue
            step = min(u - shares[i], int(left // q))
            if step > 0:
                shares[i] += step
                left -= int(step * q)
                changed = True
            if left <= 0:
                break
    return shares


def refund_of(line, qty):
    """What a return of `qty` pieces of a planned line refunds: its own net price per piece (the invoice discount included)."""
    return round(line["rate"] * float(qty), 2)


def _cap(v):
    return None if v in (None, "") else float(v)


def cap_errors(p, caps):
    """caps: {"line_pct", "inv_pct", "line_amt", "inv_amt"}; a missing / None percentage = no discount allowed (as before: a profile without a
    limit allows none); inv_pct None = line_pct; a missing amount cap = no amount limit (the percentage caps still hold). Returns messages."""
    line_pct = float(caps.get("line_pct") or 0)
    inv_pct = _cap(caps.get("inv_pct"))
    inv_pct = line_pct if inv_pct is None else inv_pct
    line_amt, inv_amt = _cap(caps.get("line_amt")), _cap(caps.get("inv_amt"))
    errors = []
    by_item = {}
    for x in p["lines"]:
        g = by_item.setdefault(x["item_code"], {"gross": 0.0, "exact": 0.0, "amount": 0.0})
        g["gross"] += x["gross"]
        g["exact"] += x["exact_line"]
        g["amount"] += x["line_discount"]
    for item, g in by_item.items():
        pct = g["exact"] * 100.0 / g["gross"] if g["gross"] > 0 else 0.0
        if pct > line_pct + 1e-9:
            errors.append(f"{item}: line discount {pct:.2f}% is above the {line_pct:g}% limit")
        if line_amt is not None and g["amount"] > line_amt + 0.005:
            errors.append(f"{item}: line discount {g['amount']:g} is above the {line_amt:g} limit per item")
    after = p["after_lines"]
    ipct = p["inv_pct"] if p["inv_pct"] else (p["invoice_asked"] * 100.0 / after if after > 0 else 0.0)
    if ipct > inv_pct + 1e-9:
        errors.append(f"invoice discount {ipct:.2f}% is above the {inv_pct:g}% limit")
    if not errors and p["gross"] > 0:
        effective = p["total_discount"] * 100.0 / p["gross"]
        if effective > max(line_pct, inv_pct) + 0.01:
            errors.append(f"total discount {effective:.2f}% is above the {max(line_pct, inv_pct):g}% limit")
    if inv_amt is not None and p["total_discount"] > inv_amt + 0.005:
        errors.append(f"total discount {p['total_discount']:g} is above the {inv_amt:g} limit per invoice")
    return errors


def capped_part(lines, p, campaign_pct=0):
    """D-122 (owner, 16 Dec 2026): the part of a sale the caps measure. A campaign code's percent was approved by the owner with the campaign, so
    it is not measured against anybody's cap (cashier, manager, approver); every OTHER discount on the sale (the line discounts) is, exactly as
    without the code. The cashier API refuses a typed invoice discount together with a code, so the code's percent is the only invoice discount
    here. The price floor is still checked on the whole plan `p` (the code's percent included). Without a code: `p` itself."""
    if not campaign_pct:
        return p
    return plan(lines)


def floor_lines(p, floors):
    """Indexes (1-based) of the lines whose net price per piece is below their floor (floors: per piece, None / 0 = no floor)."""
    return [i for i, (x, f) in enumerate(zip(p["lines"], floors), start=1) if f and x["rate"] < float(f) - 0.005]


def floor_message(lines):
    return "; ".join(f"line {i} is below the price floor the owner set" for i in lines) + ": this discount needs the owner's approval"


_FP_LINE = ("item_code", "qty", "discount_percentage", "discount_amount")


def fingerprint(payload):
    """What an approval approves: the profile, every line (item, qty, discount % / amount) in order, the invoice discount and the reason code.
    Payments, notes, the client's prices and the uuid are not part of it (the server prices the sale itself)."""
    def n(v):
        try:
            return round(float(v or 0), 6)
        except (TypeError, ValueError):
            return str(v)
    items = [[str(x.get("item_code") or ""), n(x.get("qty")), n(x.get("discount_percentage")), n(x.get("discount_amount"))]
             for x in (payload.get("items") or []) if isinstance(x, dict)]
    body = {"p": str(payload.get("pos_profile") or ""), "i": items, "ip": n(payload.get("discount_percentage")), "ia": n(payload.get("discount_amount"))}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def pin_problem(pin):
    """None for an acceptable approval PIN: 4 to 8 digits, not all the same digit."""
    pin = "" if pin is None else str(pin)
    if not pin.isdigit() or not 4 <= len(pin) <= 8 or len(pin) != len(pin.strip()):
        return "the PIN is 4 to 8 digits"
    if len(set(pin)) == 1:
        return "the PIN cannot be one digit repeated"
    return None


def pin_hash(pin):
    salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", str(pin).encode(), bytes.fromhex(salt), PIN_ITERATIONS).hex()
    return f"pbkdf2_sha256${PIN_ITERATIONS}${salt}${dk}"


def pin_ok(pin, stored):
    try:
        algo, it, salt, dk = str(stored or "").split("$")
        if algo != "pbkdf2_sha256":
            return False
        got = hashlib.pbkdf2_hmac("sha256", str(pin or "").encode(), bytes.fromhex(salt), int(it)).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, dk)


_MONEY_KEYS = ("gross", "line_discount", "invoice_discount", "discount")


def summarize(rows, money=True):
    """Daily discount report rows [{branch, cashier, sales_person, invoice, qty, gross, line_discount, invoice_discount, approved}] (one per
    discounted sales line) -> {"rows": per (branch, cashier, sales_person), "totals"}. money=False keeps the counts only (D-034 blind)."""
    groups, tot = {}, {"invoices": set(), "pieces": 0.0, "approved_invoices": set(), "gross": 0.0, "line_discount": 0.0, "invoice_discount": 0.0}
    for r in rows:
        key = (r.get("branch"), r.get("cashier"), r.get("sales_person"))
        g = groups.setdefault(key, {"invoices": set(), "pieces": 0.0, "approved_invoices": set(), "gross": 0.0, "line_discount": 0.0, "invoice_discount": 0.0})
        for t in (g, tot):
            t["invoices"].add(r.get("invoice"))
            t["pieces"] += float(r.get("qty") or 0)
            if r.get("approved"):
                t["approved_invoices"].add(r.get("invoice"))
            for k in ("gross", "line_discount", "invoice_discount"):
                t[k] += float(r.get(k) or 0)

    def shape(t):
        d = {"invoices": len(t["invoices"]), "pieces": round(t["pieces"], 3), "approved_invoices": len(t["approved_invoices"])}
        if money:
            d.update({k: round(t[k], 2) for k in ("gross", "line_discount", "invoice_discount")})
            d["discount"] = round(t["line_discount"] + t["invoice_discount"], 2)
        return d
    out = [dict({"branch": k[0], "cashier": k[1], "sales_person": k[2]}, **shape(v)) for k, v in sorted(groups.items(), key=lambda kv: tuple(str(x) for x in kv[0]))]
    return {"rows": out, "totals": shape(tot)}


# ---------------------------------------------------------------------------------------------------------------------------------------
# F37b (D-120): Sales Invoices made OUTSIDE the cashier API (desk, REST, back office, wholesale). The invoice is already priced by ERPNext;
# it is MEASURED here, never re-priced: per row the reference price (the server's price list, never a lower price typed on the invoice), the
# row's own rate and ERPNext's net_rate (after the document discount). A write-off counts as invoice discount too.
def desk_plan(rows, write_off=0):
    """rows: [{"item_code", "ref", "qty", "rate", "net_rate"}] -> the same shape as plan() (lines with unit_line, unit_inv, rate = the net price
    per piece, line_discount, inv_share, gross, exact_line; totals gross, after_lines, invoice_discount, invoice_asked, net, total_discount,
    has_discount), so cap_errors() and floor_lines() apply unchanged. A rate above the reference is no discount (and never a negative one)."""
    wo = _num(write_off, "write-off")
    if wo < 0:
        raise DiscountError("BAD_PAYLOAD", "the write-off cannot be negative")
    res, gross, after, inv = [], 0.0, 0.0, 0.0
    for i, x in enumerate(rows, start=1):
        ref, qty = _num(x.get("ref"), f"line {i} price"), _num(x.get("qty"), f"line {i} qty")
        rate, net = _num(x.get("rate"), f"line {i} rate"), _num(x.get("net_rate"), f"line {i} net rate")
        if qty <= 0:
            raise DiscountError("BAD_PAYLOAD", f"line {i}: the quantity must be more than 0")
        if ref < 0 or rate < 0 or net < 0:
            raise DiscountError("BAD_PAYLOAD", f"line {i}: a price cannot be negative")
        rp, ap, np_ = _p(ref), _p(rate), _p(net)
        top = max(rp, ap)
        unit_line = max(0, rp - ap)
        unit_inv = max(0, ap - np_)
        gross += top * qty
        after += ap * qty
        inv += unit_inv * qty
        res.append({"item_code": x.get("item_code"), "price": _egp(top), "qty": qty, "unit_line": _egp(unit_line), "unit_inv": _egp(unit_inv),
                    "rate": _egp(ap - unit_inv), "line_discount": _egp(unit_line * qty), "inv_share": _egp(unit_inv * qty),
                    "net_amount": _egp((ap - unit_inv) * qty), "gross": _egp(top * qty), "exact_line": unit_line * qty / 100.0,
                    "line_pct": round(unit_line * 100.0 / top, 2) if top else 0.0})
    inv += _p(wo)
    net_total = after - inv
    return {"lines": res, "gross": _egp(gross), "after_lines": _egp(after), "invoice_discount": _egp(inv), "invoice_asked": _egp(inv), "leftover": 0.0,
            "net": _egp(net_total), "total_discount": _egp(gross - net_total), "has_discount": round(gross - net_total) > 0, "inv_pct": 0, "inv_amt": 0}


_CAP_KEYS = ("line_pct", "inv_pct", "line_amt", "inv_amt")


def _safe_pct(v):
    try:
        f = float(v or 0)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(f) or f < 0:
        return 0.0
    return min(f, 100.0)


def _safe_amt(v):
    """0 / empty = no amount limit (None); a bad value (negative, not a number) never widens: it becomes a 0 limit (no discount at all)."""
    if v in (None, "", 0, 0.0):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(f) or f < 0:
        return 0.0
    return None if f == 0 else f


def _cap_row(r):
    line = _safe_pct(r.get("line_pct"))
    inv = _safe_pct(r.get("inv_pct")) or line
    return {"line_pct": line, "inv_pct": inv, "line_amt": _safe_amt(r.get("line_amt")), "inv_amt": _safe_amt(r.get("inv_amt"))}


def backoffice_caps(person_row, role_rows):
    """The caps of one person outside the cashier API: his own row (the owner's PARIS Discount Cap for him) beats his roles' rows; several role
    rows add up to the most generous (a role without an amount limit lifts it). No row at all = 0 %: every discount needs an approval."""
    if person_row:
        return _cap_row(person_row)
    rows = [_cap_row(r) for r in (role_rows or []) if r]
    if not rows:
        return {"line_pct": 0.0, "inv_pct": 0.0, "line_amt": None, "inv_amt": None}
    out = {"line_pct": max(r["line_pct"] for r in rows), "inv_pct": max(r["inv_pct"] for r in rows)}
    for k in ("line_amt", "inv_amt"):
        vals = [r[k] for r in rows]
        out[k] = None if any(v is None for v in vals) else max(vals)
    return out


_FP_HEAD = ("company", "customer", "selling_price_list", "currency", "pos_profile", "discount_amount", "additional_discount_percentage",
            "apply_discount_on", "write_off_amount", "is_return")
_FP_ROW = ("item_code", "qty", "uom", "conversion_factor", "rate", "net_rate", "ref")


def invoice_fingerprint(head, lines):
    """What a back-office approval approves: the invoice's header (customer, price list, document discount, write-off ...) and every row
    (item, qty, unit, rate, net rate, reference price) in order. A change to any of them after the approval needs a new approval."""
    def n(v):
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, (int, float)):
            return round(float(v), 6)
        try:
            return round(float(v), 6) if v not in (None, "") and str(v).strip().lstrip("-").replace(".", "", 1).isdigit() else str(v or "")
        except (TypeError, ValueError):
            return str(v)
    body = {"h": [n((head or {}).get(k)) for k in _FP_HEAD], "l": [[n(x.get(k)) for k in _FP_ROW] for x in (lines or [])]}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def anomaly_row(head, p):
    """The row the F15 anomaly feed reads for a back-office invoice (the same keys it reads for a POS invoice)."""
    return {"name": head.get("name"), "customer": head.get("customer"), "owner": head.get("owner"), "modified_by": head.get("modified_by"),
            "docstatus": head.get("docstatus"), "branch": head.get("branch"), "grand_total": head.get("grand_total"), "created": head.get("created"),
            "walk_in": False, "list_total": p["gross"], "after_discount": p["net"], "line_discounts": [x["line_pct"] for x in p["lines"]],
            "additional_discount_percentage": head.get("additional_discount_percentage") or 0, "is_return": 0,
            "items": [(x["item_code"], float(x["qty"])) for x in p["lines"]], "channel": "back office"}
