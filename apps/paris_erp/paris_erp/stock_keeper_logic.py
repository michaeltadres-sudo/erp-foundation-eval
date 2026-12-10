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


def may_write(doctype, sources, targets, branch, transfer=False):
    """Create / change / submit. `sources` / `targets`: the warehouses the document takes stock from / puts stock into.
    A transfer (Stock Entry, Material Transfer) may go to another branch, but every source must be his own branch. Everything else: every warehouse is his own branch."""
    if not branch or doctype not in KEEPER_DOCTYPES:
        return False
    sources, targets = set(sources or ()), set(targets or ())
    if not sources and not targets:
        return False
    if transfer and doctype == "Stock Entry":
        return bool(sources) and sources == {branch} and bool(targets)
    return (sources | targets) == {branch}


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
