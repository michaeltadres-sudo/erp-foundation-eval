"""D-075 part 1: inter-branch transfer. The SENDING branch's stock keeper creates and submits a Stock Entry (Material Transfer) out of his own branch (branch.guard_stock_document); the
RECEIVING branch's manager or stock keeper confirms receipt here and records any quantity difference. The stock itself moves when the sender submits (one step); the confirmation is
the receiving branch's record: who, when, what arrived. A shortfall is a recorded difference (PARIS Audit Log, in the owner's daily digest); correcting the books for it is not done here.

Server-set fields only (Stock Entry.paris_receipt_status / paris_received_*, Stock Entry Detail.paris_received_qty): the confirmation writes them with the server, not through a form."""
import frappe
from frappe import _
from frappe.utils import now_datetime

from paris_erp import branch as B
from paris_erp import stock_keeper_logic as K


def _refuse(msg):
    frappe.throw(_("[RECEIPT_REFUSED] {0}").format(msg), frappe.PermissionError, title=_("PARIS"))


@frappe.whitelist(methods=["POST"])
def confirm_receipt(stock_entry, items=None, note=None):
    """items: [{"item_code": .., "received": ..}] (omitted rows = the full quantity arrived). Quantities are in the line's UOM (R1-m3: counted as `qty`, the unit the sender wrote). Returns the differences recorded."""
    import json

    from paris_erp.audit_log import log

    user = frappe.session.user
    frappe.only_for((K.KEEPER_ROLE, "PARIS Branch Manager"))          # the role gate (the branch of the receiver is checked below)
    if isinstance(items, str):
        items = json.loads(items or "[]")
    se = frappe.get_doc("Stock Entry", stock_entry) if frappe.db.exists("Stock Entry", stock_entry) else None
    if se is None or se.docstatus != 1 or (se.get("purpose") or se.get("stock_entry_type")) != "Material Transfer":
        _refuse(_("Only a submitted Material Transfer is confirmed on receipt."))
    src, tgt, _t = B._doc_sources_targets(se)
    branch = next(iter(tgt)) if len(tgt) == 1 else None
    is_keeper = B.keeper_branch(user) == branch and bool(branch)
    if not K.may_confirm(src, tgt, branch if (is_keeper or B.manages_branch(branch, user)) else None, B.manages_branch(branch, user), is_keeper):
        _refuse(_("Receipt is confirmed only by the manager or the stock keeper of the receiving branch."))
    # R1-m1: lock the row, then look at the status: two concurrent confirmations cannot both pass
    locked = frappe.db.sql("select paris_receipt_status from `tabStock Entry` where name = %s for update", (se.name,))
    if (locked and locked[0][0]) in ("Received", "Received with difference"):
        _refuse(_("This transfer was already confirmed."))
    for r in items or []:
        if not isinstance(r, dict) or not r.get("item_code"):
            _refuse(_("Each received row needs an item_code."))
    try:
        got = K.count_received(items)          # R1-m2: numbers only (a string is refused, not a 500)
    except ValueError as e:
        _refuse(str(e))
    rows = []
    for r in se.items:
        rows.append({"name": r.name, "item_code": r.item_code, "qty": r.qty, "received": got.get(r.item_code, r.qty) if items else r.qty})
    seen = {r["item_code"] for r in rows}
    if set(got) - seen:
        _refuse(_("An item that is not on the transfer cannot be received."))
    # an item on two rows: the counted total is split over the rows in order, never more than each row sent
    left = dict(got)
    if items:
        for r in rows:
            take = min(left.get(r["item_code"], 0), r["qty"])
            r["received"] = take
            left[r["item_code"]] = left.get(r["item_code"], 0) - take
        if any(v > 0 for v in left.values()):
            _refuse(_("Received quantity is more than was sent."))
    try:
        diffs = K.receipt_differences(rows)
    except ValueError as e:
        _refuse(str(e))
    status = "Received with difference" if diffs else "Received"
    if diffs and len((note or "").strip()) < 5:
        _refuse(_("A quantity difference needs a note (at least 5 characters)."))
    for r in rows:
        frappe.db.set_value("Stock Entry Detail", r["name"], "paris_received_qty", r["received"], update_modified=False)
    frappe.db.set_value("Stock Entry", se.name, {"paris_receipt_status": status, "paris_received_by": user, "paris_received_at": now_datetime(),
                                                  "paris_receipt_note": (note or "")[:500]}, update_modified=False)
    if diffs:
        log("stock_receipt_difference", "Stock Entry", se.name, reason=note, branch=branch, details={"differences": diffs, "sent_from": sorted(src)})
    return {"stock_entry": se.name, "status": status, "differences": diffs}


# ---------------------------------------------------------------- D-084 (F18): a DRAFT transfer prepared for the sending branch
_SANCTIONED = set()       # id() of the Stock Entry objects make_draft_transfer is inserting right now (server code only; nothing in a request can name one)


def sanctioned(doc, method=None):
    """branch.guard_stock_document asks this first: True only for the very document object make_draft_transfer is inserting, as a draft, in its validate."""
    return (id(doc) in _SANCTIONED and doc.doctype == "Stock Entry" and method == "validate" and doc.is_new()
            and not doc.docstatus and (doc.get("purpose") or doc.get("stock_entry_type")) == "Material Transfer")


def make_draft_transfer(source, target, lines, remarks=None):
    """D-075's own way to prepare an inter-branch transfer as a DRAFT for the sending branch (F18 transfer suggestions, approved by the owner or a
    holder of the chain-wide stock grant). Nothing moves here: the draft is a Material Transfer from ONE branch to ONE other branch (K.may_write
    with the source as the branch), and the D-075 rules apply unchanged from here on: the SENDING branch's stock keeper checks and submits it
    (branch.guard_stock_document), the RECEIVING branch's manager or keeper confirms receipt (confirm_receipt). Not whitelisted: the caller has
    decided who may ask for it. lines: [{"item_code": .., "qty": whole number > 0}]. Returns the Stock Entry name."""
    def bad(msg):
        frappe.throw(_("[TRANSFER_REFUSED] {0}").format(msg), frappe.ValidationError, title=_("PARIS"))

    if not source or not target or source == target:
        bad(_("A transfer goes from one branch to another branch."))
    if not K.may_write("Stock Entry", {source}, {target}, source, transfer=True, purpose="Material Transfer"):
        bad(_("Not a transfer out of the sending branch."))
    whs = {w.name: w for w in frappe.get_all("Warehouse", filters={"name": ["in", [source, target]]}, fields=["name", "company", "is_group", "disabled"])}
    if set(whs) != {source, target} or any(w.is_group or w.disabled for w in whs.values()) or whs[source].company != whs[target].company:
        bad(_("Both branches must be active stock warehouses of the same company."))
    # Fable review: K.may_write above is given the source as the branch and so cannot fail on its own; this function itself requires both
    # warehouses to be BRANCHES (the warehouse of an enabled POS Profile, branch.py's definition) of that same company
    profiles = frappe.get_all("POS Profile", filters={"disabled": 0, "warehouse": ["in", [source, target]]}, fields=["warehouse", "company"])
    if {p.warehouse for p in profiles} != {source, target}:
        bad(_("Both warehouses must be branches (the warehouse of an active POS Profile)."))
    if any(p.company != whs[source].company for p in profiles):
        bad(_("Both branches must belong to the same company."))
    items = []
    for r in lines or ():
        q = r.get("qty") if isinstance(r, dict) else None
        if isinstance(q, bool) or not isinstance(q, (int, float)) or q <= 0 or q != int(q) or not frappe.db.exists("Item", r.get("item_code")):
            bad(_("Each line needs a known item and a whole quantity above 0."))
        items.append({"item_code": r["item_code"], "qty": int(q), "s_warehouse": source, "t_warehouse": target})
    if not items:
        bad(_("Nothing to transfer."))
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "purpose": "Material Transfer", "company": whs[source].company,
                         "from_warehouse": source, "to_warehouse": target, "remarks": (remarks or "")[:1000], "items": items})
    se.flags.ignore_permissions = True        # the approver may hold no Stock Entry right at all: the PARIS rules above decided
    _SANCTIONED.add(id(se))
    try:
        se.insert()
    finally:
        _SANCTIONED.discard(id(se))
    return se.name
