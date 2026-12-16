"""D-100 SUPPLIER SHORTAGE CLAIMS (البضاعة الناقصة من المورد, owner decision 12 Dec 2026): the pure rules, no Frappe (unit-tested in
tests/paris/test_shortage_claim_logic.py). The Frappe side (the record, the hooks on the debit note / journal entry / receipt, who may act)
is shortage_claim.py; the F14 pack shows the claims (season_pack_logic.build_pack(..., shortage=pack_section(...))).

The case: the supplier's invoice bills 100 pieces, the warehouse received 90 (the Purchase Receipt), 10 are short.
  - Stock holds what was received (90). Nothing in the claim path moves stock: no Stock Ledger Entry, ever.
  - The claim records the 10 against the supplier: the quantities come from the two documents (never typed), its value is at most the short
    quantity x the invoice line's net rate per stock unit.
  - A deduction is financial only: a debit note (return Purchase Invoice, Update Stock off) or a Journal Entry on the supplier's payable,
    each carrying the claim (custom field paris_shortage_claim). Only an approved claim is settled, by the same supplier and company, and
    never beyond what remains (a second deduction is refused, [SHC_DOUBLE]).
  - Cancelling the deduction reverses it on the claim (back to approved / partly settled).
  - The 10 arrive later: a receipt line linked to the claim closes it ("Goods received"); while a deduction of the claim stands such a receipt
    is refused ([SHORT_CREDITED]): reverse the deduction first, so the supplier is never both credited and delivered.

States: Draft -> Submitted to supplier -> Approved by supplier -> Partly settled -> Settled; Rejected (the supplier refuses);
Goods received (the goods came); Reversed (PARIS withdrew the claim before any deduction)."""
import re

from paris_erp import season_pack_logic as SPL

DRAFT = "Draft"
SUBMITTED = "Submitted to supplier"
APPROVED = "Approved by supplier"
PARTLY = "Partly settled"
SETTLED = "Settled"
REJECTED = "Rejected"
GOODS = "Goods received"
REVERSED = "Reversed"
STATUSES = (DRAFT, SUBMITTED, APPROVED, PARTLY, SETTLED, REJECTED, GOODS, REVERSED)
OPEN = (DRAFT, SUBMITTED, APPROVED, PARTLY)           # still to be resolved: the pack needs review while one is open
SETTLEABLE = (APPROVED, PARTLY)
NOT_BINDING = (REJECTED, REVERSED)                     # a new claim may be made for the same line
CLAIM = "PARIS Shortage Claim"
CHILD = "PARIS Shortage Claim Settlement"
INVOICE = "Purchase Invoice"
JOURNAL = "Journal Entry"
ACTIVE = "Active"
REVERSED_ROW = "Reversed"
EPS = 0.005
# D-097: the actions of this feature and their DEFAULT roles. No role by default: the owner only.
ACTIONS = {"SHC-VIEW": (), "SHC-CREATE": (), "SHC-APPROVE": (), "SHC-SETTLE": ()}
FILE_PREFIX = "shortage-claim-"
EVIDENCE_EXT = ("pdf", "png", "jpg", "jpeg", "webp", "heic", "txt")
FILE_RE = re.compile(r"^shortage-claim-[a-z0-9-]+-[0-9a-f]{32}\.(" + "|".join(EVIDENCE_EXT) + r")$")
MAX_EVIDENCE_BYTES = 10 * 1024 * 1024
LABEL_AR = "مطالبات البضاعة الناقصة"


class ClaimError(Exception):
    def __init__(self, code, msg=""):
        super().__init__(f"[{code}] {msg}".strip())
        self.code = code
        self.msg = msg


_f, _m, _q = SPL._f, SPL._m, SPL._q


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and x not in (float("inf"), float("-inf")) else None


# ---------------------------------------------------------------- the shortage, from the documents
def derive(inv, rec, billed_on_receipt=None, paired=False):
    """The shortage of one invoice line against one receipt line.
    inv: the Purchase Invoice line (with its document's docstatus, is_return, update_stock, supplier, company); rec: the Purchase Receipt line.
    billed_on_receipt: the qty all submitted invoice lines bill on that receipt line (the invoice line linked to it through pr_detail).
    paired: the invoice line has no receipt link and is paired with the receipt line explicitly (that line is billed by nobody else).
    short = min(this line's qty, billed on the receipt line - received) (an invoice line never carries more shortage than it bills)."""
    if int(_f(inv.get("docstatus"))) != 1 or int(_f(inv.get("is_return"))) or int(_f(inv.get("update_stock"))):
        raise ClaimError("SHC_INVOICE", "a submitted supplier invoice that did not move stock (Update Stock off), not a return")
    if (int(_f(rec.get("docstatus"))) != 1 or int(_f(rec.get("is_return"))) or rec.get("supplier") != inv.get("supplier")
            or rec.get("company") != inv.get("company") or rec.get("item_code") != inv.get("item_code")):
        raise ClaimError("SHC_RECEIPT", "a submitted receipt (not a return) of the same supplier, company and item")
    inv_q, rec_q = abs(_f(inv.get("stock_qty"))), _f(rec.get("stock_qty"))
    if paired:
        short = inv_q - rec_q
    else:
        billed = _f(billed_on_receipt) if billed_on_receipt is not None else inv_q
        short = min(inv_q, billed - rec_q)
    short = _q(short)
    if short <= 1e-9:
        raise ClaimError("SHC_NO_SHORTAGE", "the invoice does not bill more than was received on this line")
    rate = SPL.unit_rate(inv)
    return {"invoiced_qty": _q(inv_q), "received_qty": _q(rec_q), "short_qty": short, "rate": _m(rate), "short_value": _m(short * rate),
            "season": rec.get("paris_season")}


def claim_value(v, short, rate):
    cap = _m(_f(short) * _f(rate))
    if v in (None, ""):
        return cap
    x = _num(v)
    if x is None:
        raise ClaimError("SHC_VALUE", "the claim value is a number")
    x = _m(x)
    if x <= 0 or x > cap + 1e-9:
        raise ClaimError("SHC_VALUE", f"the claim value is above 0 and at most the short value {cap}")
    return x


def duplicate(existing, pi_detail, pr_detail):
    """The name of a claim that already binds this invoice line or this receipt line (one open claim per line), or None."""
    for e in existing or []:
        if e.get("status") in NOT_BINDING:
            continue
        if (pi_detail and e.get("pi_detail") == pi_detail) or (pr_detail and e.get("pr_detail") == pr_detail):
            return e.get("name")
    return None


# ---------------------------------------------------------------- states
def next_status(status, act, settled=0):
    if status == REJECTED:
        raise ClaimError("SHC_REJECTED", "the supplier rejected this claim")
    if _f(settled) > EPS and act in ("reject", "withdraw"):
        raise ClaimError("SHC_STATE", "a deduction of this claim stands: cancel it first")
    flow = {"submit": ((DRAFT,), SUBMITTED), "approve": ((DRAFT, SUBMITTED), APPROVED), "reject": ((DRAFT, SUBMITTED, APPROVED), REJECTED),
            "withdraw": ((DRAFT, SUBMITTED, APPROVED), REVERSED)}
    if act not in flow:
        raise ClaimError("SHC_STATE", f"unknown step {act}")
    allowed, to = flow[act]
    if status not in allowed:
        raise ClaimError("SHC_STATE", f"a claim in status {status} cannot {act}")
    return to


def approved_value(v, claim_value_):
    cap = _m(claim_value_)
    if v in (None, ""):
        return cap
    x = _num(v)
    if x is None or _m(x) <= 0 or _m(x) > cap + 1e-9:
        raise ClaimError("SHC_VALUE", f"the approved value is above 0 and at most the claim value {cap}")
    return _m(x)


# ---------------------------------------------------------------- settlement (financial only)
def _active(claim):
    return [r for r in claim.get("settlements") or [] if r.get("state", ACTIVE) == ACTIVE]


def settled_of(claim):
    return _m(sum(_f(r.get("amount")) for r in _active(claim)))


def cap_of(claim):
    a = claim.get("approved_value")
    return _m(a) if _f(a) > 0 else _m(claim.get("claim_value"))


def remaining_of(status, claim_val, approved_val, settled):
    if status in (REJECTED, GOODS, REVERSED):
        return 0.0
    base = _f(approved_val) if status in (APPROVED, PARTLY, SETTLED) and _f(approved_val) > 0 else _f(claim_val)
    return _m(max(0.0, base - _f(settled)))


def check_settlement(claim, doc):
    """doc: {doctype, name, supplier, company, amount, is_return, update_stock, stock_rows}. Raises ClaimError; nothing returned."""
    if int(_f(doc.get("update_stock"))) or int(_f(doc.get("stock_rows"))) or (doc.get("doctype") == INVOICE and not int(_f(doc.get("is_return")))):
        raise ClaimError("SHC_STOCK", "a shortage is settled by a debit note with Update Stock off or a journal entry, never by moving stock")
    st = claim.get("status")
    if st == REJECTED:
        raise ClaimError("SHC_REJECTED", "the supplier rejected this claim")
    if st in (DRAFT, SUBMITTED):
        raise ClaimError("SHC_NOT_APPROVED", "the supplier has not approved this claim")
    if st == SETTLED:
        raise ClaimError("SHC_DOUBLE", "this claim is settled already")
    if st not in SETTLEABLE:
        raise ClaimError("SHC_CLOSED", f"this claim is closed ({st})")
    if doc.get("supplier") != claim.get("supplier") or doc.get("company") != claim.get("company"):
        raise ClaimError("SHC_PARTY", "the deduction is of another supplier or company")
    if any(r.get("settlement_doctype") == doc.get("doctype") and r.get("settlement_name") == doc.get("name") for r in _active(claim)):
        raise ClaimError("SHC_DOUBLE", f"{doc.get('doctype')} {doc.get('name')} settles this claim already")
    amt = _m(doc.get("amount"))
    if amt <= 0:
        raise ClaimError("BAD_PAYLOAD", "the deduction amount is above 0")
    left = _m(cap_of(claim) - settled_of(claim))
    if amt > left + EPS:
        raise ClaimError("SHC_DOUBLE", f"the deduction {amt} is more than what remains of the claim ({left})")


def _result(claim, rows, status):
    settled = _m(sum(_f(r.get("amount")) for r in rows if r.get("state") == ACTIVE))
    return {"settlements": rows, "settled_value": settled, "remaining_value": remaining_of(status, claim.get("claim_value"), cap_of(claim), settled),
            "status": status}


def add_settlement(claim, doc, who=None, when=None):
    check_settlement(claim, doc)
    rows = [dict(r) for r in claim.get("settlements") or []]
    rows.append({"settlement_doctype": doc.get("doctype"), "settlement_name": doc.get("name"), "amount": _m(doc.get("amount")), "state": ACTIVE,
                 "posted_by": who, "posted_on": when, "reversed_by": None, "reversed_on": None})
    settled = sum(_f(r.get("amount")) for r in rows if r.get("state") == ACTIVE)
    status = SETTLED if cap_of(claim) - settled <= EPS else PARTLY
    return _result(claim, rows, status)


def reverse_settlement(claim, doctype, name, who=None, when=None):
    """The deduction cancelled: its row Reversed, the claim back to approved / partly settled. None when nothing active matches."""
    rows = [dict(r) for r in claim.get("settlements") or []]
    hit = [r for r in rows if r.get("state", ACTIVE) == ACTIVE and r.get("settlement_doctype") == doctype and r.get("settlement_name") == name]
    if not hit:
        return None
    for r in hit:
        r.update({"state": REVERSED_ROW, "reversed_by": who, "reversed_on": when})
    settled = sum(_f(r.get("amount")) for r in rows if r.get("state") == ACTIVE)
    return _result(claim, rows, PARTLY if settled > EPS else APPROVED)


def je_amount(rows, supplier):
    """The deduction a Journal Entry makes on the supplier: debit - credit of its rows on that supplier. Any other party refuses it."""
    amt, seen = 0.0, False
    for r in rows or []:
        if not (r.get("party_type") or r.get("party")):
            continue
        if r.get("party_type") != "Supplier" or r.get("party") != supplier:
            raise ClaimError("SHC_PARTY", "a shortage journal entry touches the claim's supplier only")
        seen = True
        amt += _f(r.get("debit")) - _f(r.get("credit"))
    if not seen:
        raise ClaimError("SHC_PARTY", "the journal entry has no row on the claim's supplier")
    return _m(amt)


# ---------------------------------------------------------------- the goods arrive later
def late_goods(claim, qty):
    """A receipt line linked to the claim brings qty of the short goods. Refused while a deduction stands (SHORT_CREDITED)."""
    if _active(claim):
        raise ClaimError("SHORT_CREDITED", "the value of these goods was deducted from the supplier; cancel the deduction first")
    st = claim.get("status")
    if st in (REVERSED, GOODS):
        raise ClaimError("SHC_CLOSED", f"this claim is closed ({st})")
    q = _f(qty)
    if q <= 1e-9:
        raise ClaimError("BAD_PAYLOAD", "a quantity above 0")
    short = _f(claim.get("short_qty"))
    got = _f(claim.get("received_later_qty")) + q
    open_q = short - got
    if open_q < -1e-9:
        raise ClaimError("SHC_TOO_MANY", f"more than the short quantity ({short}) received against the claim")
    if open_q <= 1e-9:
        return {"status": GOODS, "status_before_goods": st, "received_later_qty": _q(got), "claim_value": 0.0, "approved_value": 0.0,
                "remaining_value": 0.0}
    cap = _f(claim.get("rate")) * open_q
    cv = _m(min(_f(claim.get("claim_value")), cap))
    base = claim.get("supplier_approved_value") or claim.get("approved_value")
    av = _m(min(_f(base), cap)) if _f(base) > 0 else 0.0
    return {"status": st, "status_before_goods": claim.get("status_before_goods"), "received_later_qty": _q(got), "claim_value": cv,
            "approved_value": av, "remaining_value": remaining_of(st, cv, av, 0)}


def undo_late_goods(claim, qty):
    """The late receipt cancelled: the claim gets back what it had (at most the requested value for what is still short)."""
    got = max(0.0, _f(claim.get("received_later_qty")) - _f(qty))
    open_q = max(0.0, _f(claim.get("short_qty")) - got)
    st = claim.get("status")
    if st == GOODS:
        st = claim.get("status_before_goods") or DRAFT
    cap = _f(claim.get("rate")) * open_q
    req = claim.get("requested_value")
    cv = _m(min(_f(req) if _f(req) > 0 else cap, cap))
    base = claim.get("supplier_approved_value")
    av = _m(min(_f(base), cap)) if _f(base) > 0 and st in (APPROVED, PARTLY, SETTLED) else 0.0
    settled = settled_of(claim)
    if st in (PARTLY, SETTLED):
        st = SETTLED if (av or cv) - settled <= EPS else PARTLY
    return {"status": st, "status_before_goods": None if st != GOODS else claim.get("status_before_goods"), "received_later_qty": _q(got),
            "claim_value": cv, "approved_value": av, "remaining_value": remaining_of(st, cv, av, settled)}


# ---------------------------------------------------------------- the F14 pack
def pack_section(claims, season, suspects=()):
    """The claims of one supplier / company in the season, for the F14 pack (season_pack_logic.build_pack(shortage=...)).
    S = the remaining value of approved claims not yet settled (shown apart, not in P: B holds a deduction only once it is posted)."""
    lines, docs, open_claims = [], set(), []
    for c in claims or []:
        if c.get("season") != season:
            continue
        act = [r for r in c.get("settlements") or [] if r.get("state", ACTIVE) == ACTIVE]
        docs.update(r.get("settlement_name") for r in act)
        if c.get("status") in OPEN:
            open_claims.append(c.get("name"))
        lines.append({"name": c.get("name"), "status": c.get("status"), "item": c.get("item_code"), "purchase_invoice": c.get("purchase_invoice"),
                      "purchase_receipt": c.get("purchase_receipt"), "short_qty": _q(c.get("short_qty")), "rate": _m(c.get("rate")),
                      "claim_value": _m(c.get("claim_value")), "approved_value": _m(c.get("approved_value")),
                      "settled_value": _m(c.get("settled_value")), "remaining_value": _m(c.get("remaining_value")),
                      "received_later_qty": _q(c.get("received_later_qty")), "reason": c.get("reason"),
                      "settlement_docs": ", ".join(sorted(str(r.get("settlement_name")) for r in act))})
    return {"lines": lines,
            "claim_value": _m(sum(x["claim_value"] for x in lines)),
            "settled_value": _m(sum(x["settled_value"] for x in lines)),
            "open_value": _m(sum(x["remaining_value"] for x in lines if x["status"] in SETTLEABLE)),
            "unapproved_value": _m(sum(x["claim_value"] for x in lines if x["status"] in (DRAFT, SUBMITTED))),
            "settlement_docs": sorted(str(d) for d in docs if d),
            "open_claims": open_claims,
            "suspects": [dict(s) for s in suspects or ()]}


# ---------------------------------------------------------------- the supplier's approval document
def file_name(name, token, ext):
    if ext not in EVIDENCE_EXT:
        raise ValueError("ext")
    if not re.fullmatch(r"[0-9a-f]{32}", str(token or "")):
        raise ValueError("token must be 32 hex characters")
    slug = re.sub(r"[^a-z0-9-]+", "-", str(name or "").lower()).strip("-") or "claim"
    return f"{FILE_PREFIX}{slug}-{token}.{ext}"


def looks_like_claim_file(v):
    return bool(FILE_RE.match(SPL.file_basename(v)))
