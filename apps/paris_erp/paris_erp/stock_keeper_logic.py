"""D-075 part 1: the pure rules of the per-branch stock keeper (no Frappe: unit-tested in tests/paris/test_stock_keeper_logic.py).

A stock keeper is linked to ONE branch warehouse (PARIS Stock Keeper). He reads the Stock Entry / Material Request documents that touch his branch, and creates / submits only
those his branch sends or requests. Stock Reconciliation, ledger entries, buying documents: never. He holds no other role (D-057) and sees no cost."""
KEEPER_ROLE = "PARIS Stock Keeper"
KEEPER_DOCTYPES = ("Stock Entry", "Material Request")
KEEPER_ALLOWED_ROLES = frozenset({KEEPER_ROLE, "All", "Guest", "Desk User"})

# cost fields hidden from everybody outside COST_READERS (cost_guard.COST_FIELDS merges this): the keeper moves quantities, never values
COST_FIELDS_ADDED = {
    "Stock Entry Detail": ("basic_rate", "basic_amount", "valuation_rate", "amount", "additional_cost", "taxes_and_charges_deducted", "taxes_and_charges_added", "landed_cost_voucher_amount"),
    "Stock Entry": ("total_incoming_value", "total_outgoing_value", "value_difference", "total_additional_costs", "total_amount"),
    "Material Request Item": ("rate", "price_list_rate", "amount", "valuation_rate", "last_purchase_rate"),
    "Bin": ("valuation_rate", "stock_value"),
}


def may_read(doctype, warehouses, branch):
    """Any document of a keeper doctype that touches his branch (the receiver sees the transfer sent to him); nothing without a branch or without a warehouse."""
    return bool(branch) and doctype in KEEPER_DOCTYPES and branch in set(warehouses or ())


def may_write(doctype, sources, targets, branch, transfer=False, purpose=None):
    """Create / change / submit. `sources` / `targets`: the warehouses the document takes stock from / puts stock into.
    R1-M1: a Stock Entry is a Material Transfer and nothing else (no issue, receipt, repack: stock leaves or appears only through a sale, a return or a transfer the receiver confirms).
    A transfer may go to another branch, but every source must be his own branch. A Material Request: every warehouse is his own branch (the requesting one)."""
    if not branch or doctype not in KEEPER_DOCTYPES:
        return False
    sources, targets = set(sources or ()), set(targets or ())
    if not sources and not targets:
        return False
    if doctype == "Stock Entry":
        if not transfer or (purpose is not None and purpose != "Material Transfer"):
            return False
        return bool(sources) and sources == {branch} and bool(targets)
    return (sources | targets) == {branch}


def may_change(doctype, old, new, branch):
    """R1-M2: old / new = (sources, targets, transfer) of the stored and the incoming version (old None for a new document). Both must be his: a document that was another
    branch's is never taken over by rewriting its warehouses."""
    if new is None:
        return False
    if old is not None and not may_write(doctype, old[0], old[1], branch, old[2]):
        return False
    return may_write(doctype, new[0], new[1], branch, new[2])


RECEIPT_FIELDS = ("paris_receipt_status", "paris_received_by", "paris_received_at", "paris_receipt_note")
RECEIPT_ROW_FIELD = "paris_received_qty"


def _empty(v):
    return v in (None, "", 0, 0.0)


def forged_receipt_fields(stored, incoming, rows, is_new):
    """R1-B1: the receipt-confirmation fields are written by the server alone (stock_transfer.confirm_receipt, db.set_value). Any other value on insert / save is a forgery.
    stored: {field: value} of the saved document (None for a new one); incoming: the same of the document being saved; rows: incoming child rows (dicts)."""
    out = []
    for f in RECEIPT_FIELDS:
        if f not in incoming:
            continue
        new = incoming.get(f)
        old = None if is_new or stored is None else stored.get(f)
        if not (_empty(new) and _empty(old)) and str(new) != str(old):
            out.append(f)
    if any(not _empty(r.get(RECEIPT_ROW_FIELD)) for r in rows or ()):
        out.append(RECEIPT_ROW_FIELD)
    return out


def receipt_status_on_submit(sources, targets):
    """'Pending' for a transfer that leaves one branch for another (the receiving branch confirms it), else None."""
    sources, targets = set(sources or ()), set(targets or ())
    return "Pending" if sources and targets and not (targets <= sources) else None


def count_received(items):
    """Sum the received counts per item. Numbers only (a string, a list or a bool is refused, R1-m2: no 500 from a string)."""
    got = {}
    for r in items or ():
        v = r.get("received") if isinstance(r, dict) else None
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError("received quantity is not a number")
        got[r["item_code"]] = got.get(r["item_code"], 0) + v
    return got


_COST_KEYS = frozenset(k for fields in COST_FIELDS_ADDED.values() for k in fields) | {"incoming_rate", "last_purchase_rate", "total_value", "total_cost"}


def strip_cost(obj):
    """R1-M3: a copy of a JSON-like value without any cost / valuation key at any depth."""
    if isinstance(obj, dict):
        return {k: strip_cost(v) for k, v in obj.items() if k not in _COST_KEYS}
    if isinstance(obj, list):
        return [strip_cost(v) for v in obj]
    return obj


def may_confirm(sources, targets, branch, is_manager, is_keeper):
    """Receipt of an inter-branch transfer: the ONE receiving branch's manager or stock keeper; never the sender, never another branch."""
    targets, sources = set(targets or ()), set(sources or ())
    if not branch or len(targets) != 1 or targets != {branch} or branch in sources or not sources:
        return False
    return bool(is_manager or is_keeper)


def receipt_differences(rows):
    """rows: {item_code, qty (sent), received}. A difference is recorded when less arrived; more than sent, negative or non-numeric is refused."""
    out = []
    for r in rows:
        try:
            sent, got = float(r["qty"]), float(r["received"])
        except (TypeError, ValueError):
            raise ValueError("received quantity is not a number")
        if got < 0 or got > sent:
            raise ValueError("received quantity must be between 0 and the quantity sent")
        if got != sent:
            out.append({"item_code": r["item_code"], "sent": sent, "received": got, "difference": got - sent})
    return out


def keeper_forbidden_roles(roles):
    """The roles a stock keeper may not also hold (an allow-list: everything else is refused). Empty for a user who is not a keeper."""
    roles = set(roles)
    return roles - KEEPER_ALLOWED_ROLES if KEEPER_ROLE in roles else set()
